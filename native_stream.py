"""Native in-process chunked audio streaming for ComfyUI ACE Music V1 Flash.

Runs entirely inside ComfyUI using the already-loaded single checkpoint
(`ace_music_v1_flash_int8_convrot.safetensors`) — zero external ACE Music.app required,
zero duplicate models in memory.

Every `chunk_seconds` of newly generated music codes (at 25 codes/sec), it renders that
window (with a 1-second look-behind context overlap for smooth crossfading) through the
DiT flow sampler and VAE decoder, appends 48 kHz stereo float32 PCM to a bounded in-memory
session buffer, and notifies the browser player to stream it immediately while the next
chunk generates from the same live KV cache.
"""

import collections
import math
import re
import threading
import time
import uuid

import numpy as np

SAMPLE_RATE = 48_000
MAX_PCM_FRAMES = 1_536_000  # 32 s @ 48 kHz
MAX_SESSIONS = 4

_LOCK = threading.Lock()
_SESSIONS = collections.OrderedDict()


def create_session():
    sid = uuid.uuid4().hex
    with _LOCK:
        while len(_SESSIONS) >= MAX_SESSIONS:
            _SESSIONS.popitem(last=False)
        _SESSIONS[sid] = {
            "chunks": [],       # list of bytes (float32 LE stereo interleaved)
            "chunk_bounds": [], # list of (start_frame, end_frame)
            "total_frames": 0,
            "sample_rate": SAMPLE_RATE,
            "stop": False,
            "done": False,
        }
    return sid


def append_pcm_chunk(sid, stereo_cn):
    """Append [2, N] float32 numpy array into session store; returns (start_frame, end_frame)."""
    interleaved = np.ascontiguousarray(stereo_cn.T, dtype="<f4").tobytes()
    n_frames = int(stereo_cn.shape[1])
    with _LOCK:
        sess = _SESSIONS.get(sid)
        if sess is None:
            return (0, 0)
        start = sess["total_frames"]
        end = start + n_frames
        sess["chunks"].append(interleaved)
        sess["chunk_bounds"].append((start, end))
        sess["total_frames"] = end
        return (start, end)


def read_pcm_range(sid, start, end):
    """Return raw float32 LE stereo interleaved bytes covering [start, end)."""
    s = int(start)
    e = int(end)
    if s < 0 or e <= s or (e - s) > MAX_PCM_FRAMES:
        raise ValueError(f"Invalid PCM frame range: {s}..{e}")
    with _LOCK:
        sess = _SESSIONS.get(sid)
        if sess is None:
            raise KeyError(f"Unknown or expired stream session: {sid}")
        sr = sess["sample_rate"]
        out_parts = []
        for raw, (cs, ce) in zip(sess["chunks"], sess["chunk_bounds"]):
            if ce <= s or cs >= e:
                continue
            lo = max(s, cs) - cs
            hi = min(e, ce) - cs
            out_parts.append(raw[lo * 8 : hi * 8])
    return b"".join(out_parts), sr


def should_stop(sid):
    with _LOCK:
        sess = _SESSIONS.get(sid)
        return bool(sess["stop"]) if sess is not None else True


def request_stop(sid):
    with _LOCK:
        sess = _SESSIONS.get(sid)
        if sess is None:
            return False
        sess["stop"] = True
        return True


def finish_session(sid):
    with _LOCK:
        sess = _SESSIONS.get(sid)
        if sess is not None:
            sess["done"] = True


def crossfade_append(held_tail, new_audio, overlap_samples):
    """Smoothly splice `new_audio` ([2, N]) onto `held_tail` ([2, M] or None).

    Returns `(emit_now, next_tail)` where `emit_now` is safe to play immediately and
    `next_tail` (length `<= overlap_samples`) is held for crossfading the next window.
    """
    if overlap_samples <= 0:
        return new_audio, None
    if held_tail is None:
        if new_audio.shape[1] <= overlap_samples:
            return np.zeros((2, 0), dtype=np.float32), new_audio
        return new_audio[:, :-overlap_samples], new_audio[:, -overlap_samples:]

    ov = min(overlap_samples, held_tail.shape[1], new_audio.shape[1])
    if ov > 0:
        fade_in = np.linspace(0.0, 1.0, ov, dtype=np.float32)[np.newaxis, :]
        fade_out = 1.0 - fade_in
        blended = held_tail[:, -ov:] * fade_out + new_audio[:, :ov] * fade_in
        prefix = held_tail[:, :-ov] if held_tail.shape[1] > ov else np.zeros((2, 0), dtype=np.float32)
        combined = np.concatenate([prefix, blended, new_audio[:, ov:]], axis=1)
    else:
        combined = np.concatenate([held_tail, new_audio], axis=1)

    if combined.shape[1] <= overlap_samples:
        return np.zeros((2, 0), dtype=np.float32), combined
    return combined[:, :-overlap_samples], combined[:, -overlap_samples:]


def _same_device(a, b):
    return a.type == b.type and (a.index or 0) == (b.index or 0)


def _ensure_cache_on_device(caches, device):
    """Verify every KV cache buffer matches `device` (guards against partial CPU offload)."""
    import torch

    target = torch.device(device)
    for kv in caches:
        storage = getattr(kv, "storage", None)
        if storage is not None:
            for key in storage:
                weight = storage[key].weight
                if not _same_device(weight.device, target):
                    storage[key].weight.data = weight.data.to(target)
        for attr in ("ctl", "g_decay", "dt_bias", "norm_weight"):
            t = getattr(kv, attr, None)
            if isinstance(t, torch.Tensor) and not _same_device(t.device, target):
                setattr(kv, attr, t.to(target))


def _decode_window(model, vae, prompt_cond, lyrics_cond, codes_slice, seed, sampler_name, steps, cfg):
    import comfy.sample
    import comfy.samplers
    import torch

    frames = len(codes_slice)
    cond = [[
        prompt_cond,
        {
            "lyrics": lyrics_cond,
            "audio_codes": torch.tensor([codes_slice], dtype=torch.long),
        },
    ]]
    latent = torch.zeros((1, 128, frames), dtype=torch.float32)
    noise = comfy.sample.prepare_noise(latent, seed)
    sigmas = comfy.samplers.calculate_sigmas(model.get_model_object("model_sampling"), "simple", int(steps))
    samples = comfy.sample.sample_custom(
        model,
        noise,
        float(cfg),
        comfy.samplers.sampler_object(sampler_name),
        sigmas,
        cond,
        [],
        latent,
        seed=seed,
    )
    decoded = vae.decode(samples).movedim(-1, 1)  # [1, C, N]
    arr = decoded[0].detach().cpu().float().numpy()
    if arr.shape[0] == 1:
        arr = np.repeat(arr, 2, axis=0)
    elif arr.shape[0] > 2:
        arr = arr[:2]
    # Gentle consistent soft limit instead of per-chunk RMS normalization (prevents volume jumps).
    return np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32)


def generate_native_stream(
    model,
    clip,
    vae,
    caption,
    lyrics,
    duration,
    seed,
    steps=8,
    cfg=1.0,
    sampler_name="ab3",
    chunk_seconds=8.0,
    loop_depth=2,
    plan="",
    abc="",
    streaming=True,
    on_start=None,
    on_chunk=None,
):
    """Run ACE Music Flash token generation + windowed DiT/VAE decode inside ComfyUI."""
    from contextlib import nullcontext

    import comfy.model_management as mm
    import comfy.model_prefetch as prefetch
    import comfy.utils
    import torch
    import torch.nn.functional as F
    from comfy.text_encoders import ace_music_flash as amf

    csm = clip.cond_stage_model
    if not hasattr(csm, "lm") or not hasattr(csm, "_plan") or not hasattr(csm, "prompt_encoder"):
        raise RuntimeError(
            "Native Stream Generate requires the ACE Music V1 Flash checkpoint CLIP "
            "(ace_music_v1_flash_int8_convrot.safetensors)."
        )

    t0 = time.time()
    sid = create_session()
    if on_start:
        on_start(sid, SAMPLE_RATE)

    tok = clip.tokenize(
        str(caption or ""),
        lyrics=str(lyrics or ""),
        duration=float(duration),
        seed=int(seed),
        plan=str(plan or ""),
        use_abc=False,
        abc=str(abc or ""),
        loop_depth=int(loop_depth),
    )
    csm.reset_clip_options()
    clip.load_model(tok)
    device = clip.patcher.load_device
    csm.set_clip_options({"execution_device": device})
    dtype = torch.bfloat16 if mm.should_use_bf16(device) else torch.float32

    plan_text, meta = csm._plan(tok)
    prefix_text = tok["chat"] + plan_text
    abc_text = str(abc or "").strip()
    if abc_text:
        prefix_text += "\n<abc>\n" + abc_text + "\n</abc>"
    prefix_text = prefix_text.replace("use_abc: false<|im_end|>", "use_abc: true<|im_end|>") if abc_text else prefix_text
    if not abc_text:
        prefix_text = prefix_text.replace("use_abc: true<|im_end|>", "use_abc: false<|im_end|>")

    # Build DiT prompt/lyrics embeddings once and reuse for every streamed window.
    words = re.sub(r"\[[^\]]*\]", " ", str(lyrics or "")).strip()
    language = str(meta.get("language") or "").split(",")[0].strip() if words else "zxx"
    if words and language.lower() in ("", "unknown", "und", "zxx", "none", "null", "n/a"):
        language = "en"
    cap_out = meta.get("caption")
    if not isinstance(cap_out, str) or cap_out.strip().lower() in ("", "n/a", "none", "null"):
        cap_out = tok["caption"]
    meter = str(meta.get("timesignature") or "N/A").replace("time signature", "").strip()
    prompt_str = (
        f"# Instruction\n{amf.INSTRUCTION}\n\n# Caption\n{cap_out}\n\n# Metas\n"
        f"- bpm: {meta.get('bpm') or 'N/A'}\n- timesignature: {meter}\n- keyscale: {meta.get('keyscale') or 'N/A'}\n"
        f"- duration: {math.ceil(float(duration))} seconds\n<|endoftext|>\n"
    )
    lyric_str = f"# Languages\n{language}\n\n# Lyric\n{lyrics}<|endoftext|>\n"

    def _encode_tower(tower, text, limit):
        ids = tok["tokenizer"].dit.encode(text, add_special_tokens=False).ids[:limit]
        return tower(torch.tensor([ids], device=device), dtype=dtype)[0]

    prompt_cond = _encode_tower(csm.prompt_encoder, prompt_str, 512)
    lyrics_cond = _encode_tower(csm.lyrics_encoder, lyric_str, 2048)

    fps = amf.FRAMES_PER_SECOND
    sr = getattr(vae, "audio_sample_rate_output", getattr(vae, "audio_sample_rate", SAMPLE_RATE))
    with _LOCK:
        if sid in _SESSIONS:
            _SESSIONS[sid]["sample_rate"] = int(sr)

    chunk_frames = max(fps * 4, int(round(float(chunk_seconds) * fps)))
    overlap_frames = fps  # 1 s look-behind context for smooth seam crossfade
    overlap_samples = int(round(overlap_frames * (sr / float(fps))))

    lm = csm.lm
    tokenizer = tok["tokenizer"].lm
    prefix_ids = tokenizer.encode(prefix_text + "\n\n", add_special_tokens=False).ids
    limit = max(1, math.floor(float(duration) * fps))
    k, p, temperature, window, penalty = tok.get("sampling", {}).get("music") or amf.SAMPLING_DEFAULTS["music"]
    k = k if k > 0 else amf.VOCAB
    p = p if p > 0 else 1.0
    layers = list(lm.layers[:8]) + list(lm.layers[8:16]) * int(loop_depth) + list(lm.layers[16:])
    capacity = min(len(prefix_ids) + limit, lm.initial_state.num_embeddings)
    if len(prefix_ids) >= capacity:
        raise ValueError("ACE Music Flash prompt exceeds the loop position table.")

    emitted_frames = 0
    window_index = 0
    held_tail = None
    all_emitted = []
    history = []

    def _render_ready(end_frame, is_final=False):
        nonlocal emitted_frames, window_index, held_tail
        if end_frame <= emitted_frames:
            return
        win_start = max(0, emitted_frames - overlap_frames) if emitted_frames > 0 else 0
        codes_slice = [v - len(amf.STOPS) for v in history[win_start:end_frame]]
        if not codes_slice:
            return
        if any(c < 0 or c >= 32768 for c in codes_slice):
            bad = next(c for c in codes_slice if c < 0 or c >= 32768)
            raise ValueError(
                f"Generated music code {bad} is outside valid codebook range [0, 32767]."
            )
        win_audio = _decode_window(
            model, vae, prompt_cond, lyrics_cond, codes_slice,
            int(seed) + window_index,
            sampler_name, steps, cfg,
        )
        window_index += 1
        if not is_final:
            # DiT/VAE decode calls load_models_gpu(), which can partially offload clip.patcher
            # and KVCacheModel (leaving WritableWeight storage on CPU while kv.ctl stays on GPU)
            # under tight memory headroom. Restore both before resuming lm.step().
            restore = [p for p in (clip.patcher, state.patcher) if p is not None]
            if restore:
                mm.load_models_gpu(restore, force_full_load=True)
            _ensure_cache_on_device(cache.caches, device)
        if win_start < emitted_frames:
            # Drop already-committed audio before the overlap region; keep 1 s overlap for crossfade.
            emit_now, held_tail = crossfade_append(held_tail, win_audio, overlap_samples)
        else:
            emit_now, held_tail = crossfade_append(None, win_audio, overlap_samples)

        if is_final and held_tail is not None and held_tail.shape[1] > 0:
            emit_now = np.concatenate([emit_now, held_tail], axis=1) if emit_now.shape[1] > 0 else held_tail
            held_tail = None

        if emit_now.shape[1] > 0:
            all_emitted.append(emit_now)
            s_f, e_f = append_pcm_chunk(sid, emit_now)
            if on_chunk and streaming:
                on_chunk(sid, s_f, e_f, int(sr))
        emitted_frames = end_frame

    state = amf.ModelState()
    cache = amf.KVCacheModel(
        amf.Qwen35.init_layer_caches(lm.config, layers, 1, capacity, device, dtype)
    ).load(state, device)
    bar = comfy.utils.ProgressBar(limit)
    stopped_early = False
    try:
        with mm.cuda_device_context(device):
            positions = torch.arange(capacity, device=device)[None]
            rotary = amf.rope_matrix(lm.compute_freqs_cis(positions, device))
            buffers = lm.init_decode_buffers(1, device, dtype, len(layers))
            tokens_t = torch.tensor([prefix_ids], dtype=torch.long, device=device)
            generator = torch.Generator(device=device).manual_seed((int(seed) + 1) % (2**64))
            ids = torch.cat((tokens_t.new_tensor(amf.STOPS), torch.arange(amf.MUSIC_START, amf.VOCAB, device=device)))
            head = lm.embed_tokens(ids, out_dtype=dtype)
            logits = torch.empty((len(ids),), device=device, dtype=torch.float32)
            limit = min(limit, capacity - len(prefix_ids))
            generated = torch.empty((limit,), device=device, dtype=torch.long)
            step_index = torch.zeros((1,), device=device, dtype=torch.long)
            next_token = torch.empty((1, 1), device=device, dtype=torch.long)
            head_input = torch.empty_like(buffers[0])
            penalize = window > 0 and penalty != 1.0
            if penalize:
                window = min(window, limit)
                recent = torch.full((window,), logits.numel(), device=device, dtype=torch.long)
                counts = torch.zeros((logits.numel() + 1,), device=device, dtype=torch.long)
                scales = logits.new_tensor([
                    penalty ** count if penalty <= 1.0 or count * math.log2(penalty) < 128 else math.inf
                    for count in range(window + 1)
                ])
                one = torch.ones((1,), device=device, dtype=torch.long)

            def sample_step():
                logits.copy_(F.linear(head_input, head).flatten())
                if penalize:
                    scale = scales[counts[:-1]]
                    logits.copy_(torch.where(logits < 0, logits * scale, logits / scale))
                if temperature > 0:
                    probs = (logits / temperature).softmax(-1)
                    values, order = probs.sort(descending=True, stable=True)
                    keep = values.cumsum(0)[:k] - values[:k] < p * values.sum()
                    values = values[:k] * keep
                    dist = probs.new_zeros(amf.VOCAB)
                    dist.scatter_(0, ids[order[:k]], values / values.sum())
                    next_token.copy_(torch.multinomial(dist, 1, generator=generator).view(1, 1))
                else:
                    next_token.copy_(ids[logits.argmax()].view(1, 1))
                generated.index_copy_(0, step_index, next_token.flatten())
                if penalize:
                    slot = step_index % window
                    counts.scatter_add_(0, recent.gather(0, slot), -one)
                    row = torch.where(
                        next_token >= amf.MUSIC_START,
                        next_token - amf.MUSIC_START + len(amf.STOPS),
                        (next_token == amf.STOPS[1]).long(),
                    )
                    recent.scatter_(0, slot, row.flatten())
                    counts.scatter_add_(0, row.flatten(), one)
                step_index.add_(1)

            for i in range(limit):
                mm.throw_exception_if_processing_interrupted()
                if should_stop(sid):
                    stopped_early = True
                    break
                with prefetch.malloc_graph_scope(device) if i and prefetch.malloc_graph_enabled(device) else nullcontext():
                    head_input.copy_(lm.step(tokens_t, layers, cache.caches, rotary, buffers))
                    queue = prefetch.make_prefetch_queue([lm.embed_tokens], device, {"prefetch_dynamic_vbars": True})
                    prefetch.prefetch_queue_pop(
                        queue, device, lm.embed_tokens, dtype, core=sample_step, enable_graph=True, generator=generator, malloc_scope="head"
                    )
                    prefetch.prefetch_queue_pop(queue, device, None, malloc_scope="head")
                tokens_t = next_token

                if (i + 1) % 8 == 0 or i + 1 == limit:
                    hit_stop = False
                    for token in generated[len(history) : i + 1].tolist():
                        bar.update(1)
                        if token in amf.STOPS:
                            hit_stop = True
                            break
                        history.append(token - amf.MUSIC_START + len(amf.STOPS))
                    if streaming and (len(history) - emitted_frames) >= chunk_frames:
                        _render_ready(len(history), is_final=(hit_stop or i + 1 == limit))
                    if hit_stop:
                        break
    finally:
        prefetch.cleanup_prefetch_queues()
        state.release()

    if not history:
        finish_session(sid)
        raise ValueError("ACE Music Flash stopped before generating any audio codes.")

    _render_ready(len(history), is_final=True)
    finish_session(sid)

    if not all_emitted:
        raise ValueError("Native stream produced no audio samples.")
    full_stereo = np.concatenate(all_emitted, axis=1)
    seconds = full_stereo.shape[1] / float(sr)
    elapsed = time.time() - t0
    status = "stopped" if stopped_early else "complete"
    report = (
        f"Native ComfyUI Stream ({status})\n"
        f"- Engine: in-process ACE Music V1 Flash (no external app)\n"
        f"- Audio: {seconds:.2f}s @ {sr} Hz stereo | chunks: {len(all_emitted)} (~{chunk_seconds:.1f}s)\n"
        f"- Steps: {steps} | Sampler: {sampler_name} | Wall time: {elapsed:.2f}s"
    )
    return {"waveform": torch.from_numpy(full_stereo).unsqueeze(0), "sample_rate": int(sr)}, sid, report
