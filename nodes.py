"""Thin ComfyUI wrapper nodes over the compiled Rust/PyO3 backend (`_ace_music_core`).

Keeping DSP, MIDI parsing, ABC quantization, and DP lyric-to-melody matching in Rust keeps the
Python layer small, readable, and fast while staying natively compatible with ComfyUI AUDIO tensors
and JanRT ScoreRoll's `abc` / `plan` / `lyrics` string contracts.
"""

import json
import os
import re
import time

try:
    from . import native_stream as _native_stream
    from . import stream_client as _stream_client
except ImportError:
    import native_stream as _native_stream
    import stream_client as _stream_client

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")

try:
    from . import _ace_music_core as _core
except ImportError:
    try:
        import _ace_music_core as _core
    except ImportError as exc:
        _core = None
        _IMPORT_ERROR = exc
    else:
        _IMPORT_ERROR = None
else:
    _IMPORT_ERROR = None


def _require_core():
    if _core is None:
        raise RuntimeError(
            "Rust backend '_ace_music_core' is not built yet. "
            "Run './scripts/build_and_link.sh' (or 'maturin develop --release') inside "
            f"comfyui-ace-music-studio and restart ComfyUI. Original error: {_IMPORT_ERROR}"
        )
    return _core


def _audio_to_mono_f32_list(audio):
    """Convert ComfyUI AUDIO dict ({waveform: [B, C, N], sample_rate: int}) to mono float32 list."""
    waveform = audio["waveform"]
    sample_rate = int(audio["sample_rate"])
    # Support torch.Tensor (standard ComfyUI) without hard-importing torch at module load time.
    if hasattr(waveform, "detach"):
        w = waveform.detach().cpu().float()
        if w.ndim == 3:
            w = w[0]  # first item in batch -> [C, N]
        if w.ndim == 2:
            w = w.mean(dim=0)  # downmix stereo/multi-channel to mono -> [N]
        samples = w.reshape(-1).tolist()
    else:
        # Fallback for plain list/numpy inputs in unit tests.
        samples = list(waveform)
    return samples, sample_rate


def _resolve_midi_path(raw_path):
    """Resolve MIDI file paths safely inside ComfyUI's input/output folders when available."""
    path_str = (raw_path or "").strip().strip('"')
    if not path_str:
        raise ValueError("MIDI path is empty.")
    try:
        import folder_paths

        allowed_roots = []
        for kind in ("input", "output"):
            base = folder_paths.get_directory_by_type(kind)
            if base:
                allowed_roots.append(os.path.realpath(base))
        if not os.path.isabs(path_str) and allowed_roots:
            candidate = os.path.realpath(os.path.join(allowed_roots[0], path_str))
        else:
            candidate = os.path.realpath(path_str)
        if allowed_roots and not any(
            candidate.startswith(root + os.sep) for root in allowed_roots
        ):
            raise ValueError(
                "For safety, MIDI files must live inside ComfyUI's input/ or output/ folder "
                f"(got '{path_str}')."
            )
    except ImportError:
        candidate = os.path.realpath(path_str)
    if not os.path.isfile(candidate):
        raise ValueError(f"MIDI file not found: {candidate}")
    return candidate


class AceStudioAudioToScore:
    """Convert vocal/melody AUDIO into an ACE-compatible ABC score (L:1/32), YAML plan, and report."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "audio": ("AUDIO", {"tooltip": "Dry vocal stem or monophonic melody audio (use Demucs upstream for full songs)."}),
                "bpm_override": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 240.0, "step": 1.0,
                                           "tooltip": "0 = auto-estimate BPM from note onsets."}),
                "key_override": ("STRING", {"default": "auto",
                                            "tooltip": "'auto' uses Krumhansl-Schmuckler estimation, or pass e.g. 'C', 'Am', 'F#m'."}),
                "quantize_grid": (["1/16", "1/8", "1/32", "1/4"], {"default": "1/16"}),
                "min_note_ms": ("FLOAT", {"default": 80.0, "min": 20.0, "max": 500.0, "step": 5.0}),
                "voicing_threshold": ("FLOAT", {"default": 0.15, "min": 0.05, "max": 0.50, "step": 0.01,
                                                "tooltip": "YIN CMND threshold (lower = stricter pitch voicing)."}),
                "midi_transpose": ("INT", {"default": 0, "min": -24, "max": 24, "step": 1}),
            },
            "optional": {
                "title": ("STRING", {"default": "Extracted Melody"}),
                "section_names": ("STRING", {"default": "verse,chorus,verse,chorus",
                                             "tooltip": "Comma-separated labels placed at >=1-bar rest breaks."}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "FLOAT", "STRING", "STRING")
    RETURN_NAMES = ("abc", "plan", "seconds", "report", "notes_json")
    OUTPUT_TOOLTIPS = (
        "ACE/ScoreRoll-compatible ABC score (L:1/32, V:Vocal). Connect to Score Roll 'abc'.",
        "Matching YAML plan (bpm, keyscale, duration). Connect to Score Roll 'plan'.",
        "Quantized score duration in seconds.",
        "Extraction summary (method, BPM, key correlation, voiced %, note range, confidence).",
        "Raw detected notes as JSON for downstream visualization or tooling.",
    )
    FUNCTION = "extract"
    CATEGORY = "ACE Music Studio/audio"
    DESCRIPTION = (
        "Runs a Rust YIN pitch tracker, note segmenter, BPM/key estimator, and ABC writer to turn "
        "vocal audio directly into an editable score for JanRT Score Roll and ACE Music Flash."
    )

    def extract(
        self,
        audio,
        bpm_override,
        key_override,
        quantize_grid,
        min_note_ms,
        voicing_threshold,
        midi_transpose,
        title="Extracted Melody",
        section_names="verse,chorus,verse,chorus",
    ):
        core = _require_core()
        samples, sr = _audio_to_mono_f32_list(audio)
        denom = int(quantize_grid.split("/")[1])
        return core.audio_to_score(
            samples,
            sr,
            float(bpm_override),
            str(key_override),
            denom,
            float(min_note_ms),
            float(voicing_threshold),
            int(midi_transpose),
            str(title),
            str(section_names),
        )


class AceStudioMidiToScore:
    """Convert a Standard MIDI File (.mid, e.g. from Basic Pitch or a DAW) into ABC + YAML plan."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "midi_path": ("STRING", {"default": "", "tooltip": "Filename in ComfyUI/input/ (or path inside input/output)."}),
                "quantize_grid": (["1/16", "1/8", "1/32", "1/4"], {"default": "1/16"}),
                "bpm_override": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 240.0, "step": 1.0}),
                "key_override": ("STRING", {"default": "auto"}),
                "midi_transpose": ("INT", {"default": 0, "min": -24, "max": 24, "step": 1}),
            },
            "optional": {
                "title": ("STRING", {"default": "MIDI Melody"}),
                "section_names": ("STRING", {"default": "verse,chorus,verse,chorus"}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "FLOAT", "STRING", "STRING")
    RETURN_NAMES = ("abc", "plan", "seconds", "report", "notes_json")
    FUNCTION = "convert"
    CATEGORY = "ACE Music Studio/audio"
    DESCRIPTION = (
        "Parses SMF format 0/1 MIDI files in Rust and converts them to ACE/ScoreRoll-compatible "
        "ABC notation (L:1/32) plus a matching YAML plan."
    )

    def convert(
        self,
        midi_path,
        quantize_grid,
        bpm_override,
        key_override,
        midi_transpose,
        title="MIDI Melody",
        section_names="verse,chorus,verse,chorus",
    ):
        core = _require_core()
        safe_path = _resolve_midi_path(midi_path)
        denom = int(quantize_grid.split("/")[1])
        return core.midi_file_to_score(
            safe_path,
            denom,
            float(bpm_override),
            str(key_override),
            int(midi_transpose),
            str(title),
            str(section_names),
        )


class AceStudioLyricMatcher:
    """Align lyrics to an ABC score's phrases in Rust and flag syllable/stress/density mismatches."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "abc": ("STRING", {"forceInput": True, "tooltip": "ABC score from AudioToScore, MidiToScore, or Generate ABC."}),
                "lyrics": ("STRING", {"multiline": True, "default": "[Verse]\nWrite your lyrics here\n"}),
                "max_syllable_diff": ("INT", {"default": 0, "min": 0, "max": 8, "step": 1,
                                              "tooltip": "Allowed |syllables - notes| delta per phrase before flagging."}),
                "allow_melisma": ("BOOLEAN", {"default": True,
                                              "tooltip": "Allow up to 2 fewer syllables than notes (sustained vowel runs)."}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "FLOAT", "BOOLEAN", "STRING")
    RETURN_NAMES = ("report", "annotated_lyrics", "fit_score", "passed", "llm_rewrite_prompt")
    OUTPUT_TOOLTIPS = (
        "Line-by-line mismatch report with target counts and stress/density warnings.",
        "Lyrics annotated inline with [notes / syllables | status].",
        "0-100 alignment score.",
        "True when all sections and lines fall within tolerance.",
        "Targeted rewrite prompt you can pass to JanRT Songwriter to fix only flagged lines.",
    )
    FUNCTION = "check"
    CATEGORY = "ACE Music Studio/lyrics"
    DESCRIPTION = (
        "Checks how well your lyrics fit an ABC melody using DP phrase-to-line alignment in Rust. "
        "Flags syllable overflow/underflow, dense phrases, and offbeat stresses."
    )

    def check(self, abc, lyrics, max_syllable_diff, allow_melisma):
        core = _require_core()
        return core.match_lyrics_to_score(
            str(abc or ""),
            str(lyrics or ""),
            int(max_syllable_diff),
            bool(allow_melisma),
        )


class AceStudioAlignScoreToLyrics:
    """Adapt an ABC score (split/expand/merge notes, add w: syllables) to match user lyrics verbatim."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "abc": ("STRING", {"forceInput": True, "tooltip": "Extracted ABC score from AudioToScore or MidiToScore."}),
                "lyrics": ("STRING", {"forceInput": True, "tooltip": "User or Songwriter lyrics (English, IAST, or Indic Unicode)."}),
                "adjust_mode": (["split_and_merge", "split_only", "merge_only", "report_only"], {"default": "split_and_merge"}),
                "allow_melisma": ("BOOLEAN", {"default": True,
                                              "tooltip": "Keep gentle vowel runs instead of over-merging ornate phrases."}),
                "max_melisma_per_phrase": ("INT", {"default": 1, "min": 0, "max": 4, "step": 1,
                                                   "tooltip": "Extra notes allowed per phrase beyond syllable count when allow_melisma is on."}),
            },
            "optional": {
                "plan": ("STRING", {"forceInput": True}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "FLOAT", "FLOAT", "STRING")
    RETURN_NAMES = ("aligned_abc", "annotated_lyrics", "alignment_report", "fit_before", "fit_after", "plan")
    OUTPUT_TOOLTIPS = (
        "ABC score rewritten to match lyrics (with standard w: syllable lines). Connect to Score Roll 'abc'.",
        "Lyrics annotated inline with [notes / syllables | status] after adjustment.",
        "Before/after fit scores and phrase split/merge summary.",
        "Alignment score before adjustment (0-100).",
        "Alignment score after adjustment (0-100).",
        "Updated YAML plan preserving BPM/key and refreshed duration.",
    )
    FUNCTION = "align"
    CATEGORY = "ACE Music Studio/lyrics"
    DESCRIPTION = (
        "Expands, splits, or merges ABC melody notes (never altering your lyrics) to match English, "
        "IAST transliterated, or Indic Unicode syllable counts while keeping bar timing exact."
    )

    def align(
        self,
        abc,
        lyrics,
        adjust_mode="split_and_merge",
        allow_melisma=True,
        max_melisma_per_phrase=1,
        plan="",
    ):
        core = _require_core()
        return core.align_score_to_lyrics(
            str(abc or ""),
            str(lyrics or ""),
            str(plan or ""),
            str(adjust_mode),
            bool(allow_melisma),
            int(max_melisma_per_phrase),
        )


class AceStudioCompareScores:
    """Compare generated audio against the sample/aligned ABC score to audit melody fidelity."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "sample_abc": ("STRING", {"forceInput": True, "tooltip": "Reference ABC score sent to generation (or raw sample ABC)."}),
                "generated_audio": ("AUDIO", {"tooltip": "Generated AUDIO output from Stage 4."}),
                "voicing_threshold": ("FLOAT", {"default": 0.15, "min": 0.05, "max": 0.50, "step": 0.01}),
            },
            "optional": {
                "bpm_override": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 240.0, "step": 1.0}),
                "key_override": ("STRING", {"default": "auto"}),
                "generated_abc_override": ("STRING", {"forceInput": True}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "FLOAT", "BOOLEAN")
    RETURN_NAMES = ("compare_report", "output_abc", "fidelity_score", "passed")
    OUTPUT_TOOLTIPS = (
        "Key/transposition, pitch-class cosine, contour correlation, interval LCS, tempo & note density audit.",
        "ABC score extracted from the generated audio.",
        "0-100 overall tune fidelity score.",
        "True when fidelity_score >= 65.",
    )
    FUNCTION = "compare"
    CATEGORY = "ACE Music Studio/audio"
    DESCRIPTION = (
        "Transcribes generated audio back to ABC via the Rust YIN engine and grades how closely "
        "it follows your sample/aligned ABC score."
    )

    def compare(
        self,
        sample_abc,
        generated_audio,
        voicing_threshold=0.15,
        bpm_override=0.0,
        key_override="auto",
        generated_abc_override="",
    ):
        core = _require_core()
        override = str(generated_abc_override or "").strip()
        if override:
            out_abc = override
        else:
            samples, sr = _audio_to_mono_f32_list(generated_audio)
            out_abc, _, _, _, _ = core.audio_to_score(
                samples,
                sr,
                float(bpm_override),
                str(key_override),
                16,
                80.0,
                float(voicing_threshold),
                0,
                "Generated Output",
                "verse,chorus,verse,chorus",
            )
        report, fidelity, passed, _shift = core.compare_scores(str(sample_abc or ""), out_abc)
        return (report, out_abc, float(fidelity), bool(passed))


class AceStudioScoreReport:
    """Inspect any ABC score (+ optional YAML plan) and output its structure & phrase targets."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "abc": ("STRING", {"forceInput": True}),
            },
            "optional": {
                "plan": ("STRING", {"forceInput": True}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("report",)
    FUNCTION = "inspect"
    CATEGORY = "ACE Music Studio/audio"
    DESCRIPTION = "Summarizes key, BPM, meter, voices, pitch range, and phrase-by-phrase target syllable counts."

    def inspect(self, abc, plan=""):
        core = _require_core()
        return (core.analyze_score(str(abc or ""), str(plan or "")),)


def _load_allowed_output_dirs():
    """Return realpath list of allowed save roots: ComfyUI output/ plus local config.json allowlist."""
    roots = []
    try:
        import folder_paths

        out_dir = folder_paths.get_output_directory()
        if out_dir:
            roots.append(os.path.realpath(out_dir))
    except ImportError:
        pass
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        for entry in cfg.get("allowed_output_dirs", []):
            p = str(entry).strip()
            if p:
                roots.append(os.path.realpath(os.path.expanduser(p)))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError(f"Could not read config.json: {exc}")
    return roots


def _is_within(path, root):
    return path == root or path.startswith(root + os.sep)


def _resolve_output_folder(raw_folder):
    """Resolve destination folder safely inside ComfyUI/output/ or config.json allowed_output_dirs."""
    raw = (raw_folder or "").strip().strip('"')
    allowed_roots = _load_allowed_output_dirs()
    comfy_output = allowed_roots[0] if allowed_roots else None

    if not raw:
        if comfy_output:
            target = os.path.realpath(os.path.join(comfy_output, "audio"))
        else:
            raise ValueError("Specify output_folder when running outside ComfyUI.")
    elif os.path.isabs(os.path.expanduser(raw)):
        target = os.path.realpath(os.path.expanduser(raw))
        if allowed_roots and not any(_is_within(target, r) for r in allowed_roots):
            raise ValueError(
                f"Output folder '{raw}' is outside ComfyUI/output/ and not listed in config.json. "
                "Either enter a relative subfolder name (e.g. 'songs/my_album') or copy "
                "config.example.json to config.json and add that folder to 'allowed_output_dirs'."
            )
    else:
        if comfy_output:
            target = os.path.realpath(os.path.join(comfy_output, raw))
            if not _is_within(target, comfy_output):
                raise ValueError(f"Relative output_folder '{raw}' escapes ComfyUI/output/.")
        else:
            target = os.path.realpath(raw)

    os.makedirs(target, exist_ok=True)
    return target, comfy_output


def _audio_to_channels_f32(audio):
    """Return mono/stereo numpy float32 array shaped [C, N] and sample_rate."""
    import numpy as np

    waveform = audio["waveform"]
    sample_rate = int(audio["sample_rate"])
    if hasattr(waveform, "detach"):
        arr = waveform.detach().cpu().float().numpy()
    else:
        arr = np.asarray(waveform, dtype=np.float32)
    if arr.ndim == 3:
        arr = arr[0]  # [C, N]
    elif arr.ndim == 1:
        arr = arr[np.newaxis, :]  # [1, N]
    if arr.shape[0] > 2:
        arr = arr[:2]
    return np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32), sample_rate


def _next_output_file(folder, prefix, ext):
    safe_prefix = re.sub(r"[^A-Za-z0-9._-]+", "_", (prefix or "ace_studio").strip()).strip("._") or "ace_studio"
    idx = 1
    while True:
        candidate = os.path.join(folder, f"{safe_prefix}_{idx:05d}.{ext}")
        if not os.path.exists(candidate):
            return candidate
        idx += 1


def _write_audio_file(arr_cn, sample_rate, dst_path, fmt, mp3_bitrate_kbps=320):
    """Encode [C, N] float32 audio to mp3, wav, or flac via PyAV (built into ComfyUI)."""
    import av
    import numpy as np

    channels = arr_cn.shape[0]
    layout = "mono" if channels == 1 else "stereo"
    codec, sample_fmt = {
        "mp3": ("libmp3lame", "fltp"),
        "wav": ("pcm_s16le", "s16"),
        "flac": ("flac", "s16"),
    }[fmt]
    chunk_size = 4096
    total = arr_cn.shape[1]

    with av.open(dst_path, "w") as out:
        st = out.add_stream(codec, rate=sample_rate, layout=layout)
        cctx = getattr(st, "cctx", st)
        cctx.format = sample_fmt
        if fmt == "mp3":
            cctx.bit_rate = int(mp3_bitrate_kbps) * 1000
        for start in range(0, total, chunk_size):
            chunk = arr_cn[:, start:start + chunk_size]
            if sample_fmt == "fltp":
                frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(chunk), format="fltp", layout=layout)
            else:
                pcm_i16 = (chunk.T.reshape(1, -1) * 32767.0).astype(np.int16)
                frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(pcm_i16), format="s16", layout=layout)
            frame.sample_rate = sample_rate
            for pkt in st.encode(frame):
                out.mux(pkt)
        for pkt in st.encode(None):
            out.mux(pkt)


class AceStudioSaveAudio:
    """Save generated audio to a chosen subfolder (or allowlisted absolute folder) and output its exact path."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "audio": ("AUDIO",),
                "output_folder": ("STRING", {
                    "default": "audio",
                    "tooltip": "Subfolder inside ComfyUI/output/ (e.g. 'audio' or 'songs/demo'), or an absolute path "
                               "listed in config.json under allowed_output_dirs. Blank defaults to ComfyUI/output/audio.",
                }),
                "filename_prefix": ("STRING", {"default": "ace_studio"}),
                "format": (["mp3", "wav", "flac"], {"default": "mp3"}),
                "mp3_bitrate_kbps": ("INT", {"default": 320, "min": 128, "max": 320, "step": 32}),
            },
        }

    RETURN_TYPES = ("STRING", "AUDIO")
    RETURN_NAMES = ("saved_path", "audio")
    OUTPUT_TOOLTIPS = (
        "Exact absolute path where the audio file was saved.",
        "Passthrough AUDIO tensor for downstream nodes.",
    )
    FUNCTION = "save"
    OUTPUT_NODE = True
    CATEGORY = "ACE Music Studio/audio"
    DESCRIPTION = (
        "Saves AUDIO (mp3/wav/flac) via PyAV to a subfolder of ComfyUI/output/ or an allowlisted "
        "custom directory from local config.json, and returns the exact saved file path."
    )

    def save(self, audio, output_folder="audio", filename_prefix="ace_studio", format="mp3", mp3_bitrate_kbps=320):
        fmt = format.lower()
        if fmt not in ("mp3", "wav", "flac"):
            raise ValueError(f"Unsupported format: {format}")
        folder, comfy_output = _resolve_output_folder(output_folder)
        arr_cn, sr = _audio_to_channels_f32(audio)
        dst_path = _next_output_file(folder, filename_prefix, fmt)
        _write_audio_file(arr_cn, sr, dst_path, fmt, mp3_bitrate_kbps)

        ui_audio = []
        if comfy_output and _is_within(dst_path, comfy_output):
            rel = os.path.relpath(folder, comfy_output)
            subfolder = "" if rel == "." else rel.replace(os.sep, "/")
            ui_audio.append({
                "filename": os.path.basename(dst_path),
                "subfolder": subfolder,
                "type": "output",
            })
        return {"ui": {"audio": ui_audio, "text": [dst_path]}, "result": (dst_path, audio)}


def _register_stream_routes():
    """Register localhost-only streaming proxy routes on ComfyUI's server when available."""
    try:
        from aiohttp import web
        from server import PromptServer
    except ImportError:
        return

    inst = getattr(PromptServer, "instance", None)
    if inst is None:
        return
    routes = inst.routes

    @routes.get("/ace_studio/stream_pcm")
    async def _stream_pcm(request):
        try:
            sid = _stream_client.validate_session_id(request.query.get("session_id", ""))
            start = int(request.query.get("start", "0"))
            end = int(request.query.get("end", "0"))
            port = int(request.query.get("port", str(_stream_client.DEFAULT_PORT)))
            import asyncio

            raw, sr = await asyncio.get_running_loop().run_in_executor(
                None, lambda: _stream_client.fetch_pcm_bytes(sid, start, end, port=port)
            )
            return web.Response(
                body=raw,
                content_type="application/octet-stream",
                headers={"X-Sample-Rate": str(sr), "Cache-Control": "no-store"},
            )
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.get("/ace_studio/native_pcm")
    async def _native_pcm(request):
        try:
            sid = _stream_client.validate_session_id(request.query.get("session_id", ""))
            start = int(request.query.get("start", "0"))
            end = int(request.query.get("end", "0"))
            raw, sr = _native_stream.read_pcm_range(sid, start, end)
            return web.Response(
                body=raw,
                content_type="application/octet-stream",
                headers={"X-Sample-Rate": str(sr), "Cache-Control": "no-store"},
            )
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.post("/ace_studio/native_stop")
    async def _native_stop(request):
        try:
            body = await request.json()
            sid = _stream_client.validate_session_id(body.get("session_id", ""))
            ok = _native_stream.request_stop(sid)
            return web.json_response({"stopped": ok})
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.post("/ace_studio/stream_stop")
    async def _stream_stop(request):
        try:
            body = await request.json()
            sid = _stream_client.validate_session_id(body.get("session_id", ""))
            port = int(body.get("port", _stream_client.DEFAULT_PORT))
            import asyncio

            res = await asyncio.get_running_loop().run_in_executor(
                None, lambda: _stream_client.stop_session(sid, port=port)
            )
            return web.json_response(res)
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)


_register_stream_routes()


def _send_stream_event(event_name, payload):
    try:
        from server import PromptServer

        PromptServer.instance.send_sync(event_name, payload)
    except Exception:
        pass


class AceStudioStreamGenerate:
    """Stream real-time 48 kHz stereo audio from standalone ACE Music.app while it generates."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "caption": ("STRING", {"multiline": True, "forceInput": True}),
                "lyrics": ("STRING", {"multiline": True, "forceInput": True}),
                "duration": ("FLOAT", {"default": 120.0, "min": 1.0, "max": 600.0, "step": 1.0}),
                "seed": ("INT", {"default": 42, "min": -1, "max": 2147483647}),
                "streaming": ("BOOLEAN", {"default": True,
                                          "tooltip": "True: play live audio chunks in the browser as ACE Music.app writes them."}),
                "live_listen": ("BOOLEAN", {"default": True,
                                            "tooltip": "Uncheck to stream progress without playing audio in the browser."}),
                "port": ("INT", {"default": _stream_client.DEFAULT_PORT, "min": 1024, "max": 65535}),
            },
            "optional": {
                "abc": ("STRING", {"forceInput": True,
                                   "tooltip": "Optional edited ABC score from Score Roll or Audio to ABC Score."}),
                "steps": ("INT", {"default": 0, "min": 0, "max": 100,
                                  "tooltip": "0 = use ACE Music.app default recipe."}),
                "cfg_scale": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 10.0, "step": 0.1,
                                        "tooltip": "0 = use ACE Music.app default recipe."}),
            },
            "hidden": {"unique_id": "UNIQUE_ID"},
        }

    RETURN_TYPES = ("AUDIO", "STRING", "STRING")
    RETURN_NAMES = ("audio", "session_id", "status_report")
    OUTPUT_TOOLTIPS = (
        "Complete 48 kHz stereo AUDIO tensor once streaming finishes (connect to Save Audio to Folder).",
        "ACE Music.app session ID.",
        "Summary of generated length, session status, and elapsed time.",
    )
    FUNCTION = "generate"
    OUTPUT_NODE = True
    CATEGORY = "ACE Music Studio/audio"
    DESCRIPTION = (
        "Sends caption, lyrics, and optional ABC score to your local ACE Music.app service "
        "(127.0.0.1:23765) and streams 48 kHz stereo audio live while generating."
    )

    def generate(
        self,
        caption,
        lyrics,
        duration,
        seed,
        streaming=True,
        live_listen=True,
        port=_stream_client.DEFAULT_PORT,
        abc="",
        steps=0,
        cfg_scale=0.0,
        unique_id=None,
    ):
        import numpy as np
        import torch

        try:
            import comfy.model_management as mm

            # Free ComfyUI GPU/unified memory before ACE Music.app runs.
            mm.unload_all_models()
            mm.soft_empty_cache()
            interrupted = mm.throw_exception_if_processing_interrupted
        except ImportError:
            interrupted = lambda: None  # noqa: E731

        t0 = time.time()
        sid, _ = _stream_client.start_session(
            caption=caption,
            lyrics=lyrics,
            score=abc or "",
            duration=float(duration),
            seed=int(seed),
            steps=int(steps) if steps else None,
            cfg_scale=float(cfg_scale) if cfg_scale else None,
            streaming=bool(streaming),
            port=int(port),
        )
        node_id = str(unique_id) if unique_id is not None else ""
        _send_stream_event(
            "ace_studio.stream_start",
            {
                "node_id": node_id,
                "session_id": sid,
                "sample_rate": _stream_client.SAMPLE_RATE,
                "port": int(port),
                "live_listen": bool(streaming and live_listen),
            },
        )

        seen_seq = 0
        fetched_end = 0
        pcm_chunks = []
        sr = _stream_client.SAMPLE_RATE
        final_status = "running"

        try:
            while True:
                interrupted()
                page = _stream_client.poll_events(sid, since_seq=seen_seq, port=int(port))
                final_status = page.get("status", final_status)
                for ev in page.get("events") or []:
                    seen_seq = max(seen_seq, int(ev.get("seq", seen_seq)))
                    kind = ev.get("event")
                    if kind == "audio":
                        end = int(ev.get("end", 0))
                        sr = int(ev.get("sample_rate", sr))
                        while end > fetched_end:
                            chunk_end = min(end, fetched_end + _stream_client.MAX_PCM_FRAMES)
                            raw, sr = _stream_client.fetch_pcm_bytes(
                                sid, fetched_end, chunk_end, port=int(port)
                            )
                            chunk_f32 = np.frombuffer(raw, dtype="<f4")
                            frames = chunk_f32.size // 2
                            if frames > 0:
                                stereo = chunk_f32[: frames * 2].reshape(frames, 2).T.copy()
                                pcm_chunks.append(stereo)
                            _send_stream_event(
                                "ace_studio.stream_chunk",
                                {
                                    "node_id": node_id,
                                    "session_id": sid,
                                    "start": fetched_end,
                                    "end": chunk_end,
                                    "sample_rate": sr,
                                    "live_listen": bool(streaming and live_listen),
                                },
                            )
                            fetched_end = chunk_end
                    elif kind == "error":
                        msg = str(ev.get("message") or ev.get("error") or "ACE Music.app reported an error")
                        raise RuntimeError(msg)

                if final_status in ("complete", "stopped", "failed", "paused"):
                    break
                time.sleep(0.35)
        except BaseException as exc:
            _send_stream_event("ace_studio.stream_error", {"node_id": node_id, "message": str(exc)})
            try:
                _stream_client.stop_session(sid, port=int(port))
            except Exception:
                pass
            raise

        if final_status == "failed" or not pcm_chunks:
            msg = f"ACE Music.app session {sid} ended with status '{final_status}' and no audio."
            _send_stream_event("ace_studio.stream_error", {"node_id": node_id, "message": msg})
            raise RuntimeError(msg)

        full_stereo = np.concatenate(pcm_chunks, axis=1)  # [2, N]
        seconds = full_stereo.shape[1] / float(sr)
        elapsed = time.time() - t0
        _send_stream_event(
            "ace_studio.stream_done",
            {"node_id": node_id, "session_id": sid, "seconds": round(seconds, 2), "status": final_status},
        )
        waveform = torch.from_numpy(full_stereo).unsqueeze(0)  # [1, 2, N]
        report = (
            f"ACE Music.app Stream Complete\n"
            f"- Session: {sid} ({final_status})\n"
            f"- Audio: {seconds:.2f}s @ {sr} Hz stereo\n"
            f"- Wall time: {elapsed:.2f}s (streaming={'on' if streaming else 'off'})"
        )
        return ({"waveform": waveform, "sample_rate": sr}, sid, report)


class AceStudioNativeStream:
    """In-process live audio streaming directly inside ComfyUI using the loaded ACE Music Flash checkpoint."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "model": ("MODEL",),
                "clip": ("CLIP",),
                "vae": ("VAE",),
                "caption": ("STRING", {"multiline": True, "forceInput": True}),
                "lyrics": ("STRING", {"multiline": True, "forceInput": True}),
                "duration": ("FLOAT", {"default": 120.0, "min": 4.0, "max": 600.0, "step": 1.0}),
                "seed": ("INT", {"default": 42, "min": 0, "max": 0xffffffffffffffff, "control_after_generate": True}),
                "steps": ("INT", {"default": 8, "min": 1, "max": 50,
                                  "tooltip": "6-8 is fast and great for live streaming; 15 matches full recipe."}),
                "cfg": ("FLOAT", {"default": 1.0, "min": 0.5, "max": 10.0, "step": 0.1}),
                "sampler_name": (["ab3", "euler"], {"default": "ab3"}),
                "chunk_seconds": ("FLOAT", {"default": 8.0, "min": 4.0, "max": 32.0, "step": 1.0,
                                            "tooltip": "Seconds of music generated per streamed audio chunk."}),
                "streaming": ("BOOLEAN", {"default": True}),
                "live_listen": ("BOOLEAN", {"default": True}),
            },
            "optional": {
                "plan": ("STRING", {"forceInput": True}),
                "abc": ("STRING", {"forceInput": True}),
                "loop_depth": ("INT", {"default": 2, "min": 1, "max": 3}),
            },
            "hidden": {"unique_id": "UNIQUE_ID"},
        }

    RETURN_TYPES = ("AUDIO", "STRING", "STRING")
    RETURN_NAMES = ("audio", "session_id", "status_report")
    OUTPUT_TOOLTIPS = (
        "Complete 48 kHz stereo AUDIO tensor stitched across streamed chunks.",
        "Internal native stream session ID.",
        "Timing, chunk count, and engine summary.",
    )
    FUNCTION = "generate"
    OUTPUT_NODE = True
    CATEGORY = "ACE Music Studio/audio"
    DESCRIPTION = (
        "Streams 48 kHz stereo audio live directly inside ComfyUI from the single loaded "
        "ACE Music V1 Flash checkpoint — zero external ACE Music.app required."
    )

    def generate(
        self,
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
        streaming=True,
        live_listen=True,
        plan="",
        abc="",
        loop_depth=2,
        unique_id=None,
    ):
        node_id = str(unique_id) if unique_id is not None else ""

        def _on_start(sid, sr):
            _send_stream_event(
                "ace_studio.stream_start",
                {
                    "node_id": node_id,
                    "session_id": sid,
                    "sample_rate": sr,
                    "source": "native",
                    "live_listen": bool(streaming and live_listen),
                },
            )

        def _on_chunk(sid, start, end, sr):
            _send_stream_event(
                "ace_studio.stream_chunk",
                {
                    "node_id": node_id,
                    "session_id": sid,
                    "start": start,
                    "end": end,
                    "sample_rate": sr,
                    "source": "native",
                    "live_listen": bool(streaming and live_listen),
                },
            )

        try:
            audio, sid, report = _native_stream.generate_native_stream(
                model=model,
                clip=clip,
                vae=vae,
                caption=caption,
                lyrics=lyrics,
                duration=duration,
                seed=seed,
                steps=steps,
                cfg=cfg,
                sampler_name=sampler_name,
                chunk_seconds=chunk_seconds,
                loop_depth=loop_depth,
                plan=plan,
                abc=abc,
                streaming=bool(streaming),
                on_start=_on_start,
                on_chunk=_on_chunk,
            )
        except BaseException as exc:
            _send_stream_event("ace_studio.stream_error", {"node_id": node_id, "message": str(exc)})
            raise

        seconds = audio["waveform"].shape[-1] / float(audio["sample_rate"])
        _send_stream_event(
            "ace_studio.stream_done",
            {"node_id": node_id, "session_id": sid, "seconds": round(seconds, 2), "source": "native"},
        )
        return (audio, sid, report)


NODE_CLASS_MAPPINGS = {
    "AceStudioAudioToScore": AceStudioAudioToScore,
    "AceStudioMidiToScore": AceStudioMidiToScore,
    "AceStudioLyricMatcher": AceStudioLyricMatcher,
    "AceStudioAlignScoreToLyrics": AceStudioAlignScoreToLyrics,
    "AceStudioScoreReport": AceStudioScoreReport,
    "AceStudioCompareScores": AceStudioCompareScores,
    "AceStudioSaveAudio": AceStudioSaveAudio,
    "AceStudioStreamGenerate": AceStudioStreamGenerate,
    "AceStudioNativeStream": AceStudioNativeStream,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "AceStudioAudioToScore": "Audio to ABC Score (Rust)",
    "AceStudioMidiToScore": "MIDI File to ABC Score (Rust)",
    "AceStudioLyricMatcher": "Lyric-to-Score Fit Checker (Rust)",
    "AceStudioAlignScoreToLyrics": "Align ABC Score to Lyrics (Rust)",
    "AceStudioScoreReport": "Score Origin & Structure Report (Rust)",
    "AceStudioCompareScores": "Compare Generated Audio vs Sample Score (Rust)",
    "AceStudioSaveAudio": "Save Audio to Folder (ACE Music Studio)",
    "AceStudioStreamGenerate": "Stream Generate (ACE Music App)",
    "AceStudioNativeStream": "Native Stream Generate (ComfyUI Only)",
}
