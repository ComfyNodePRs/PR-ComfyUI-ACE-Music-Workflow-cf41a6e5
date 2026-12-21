"""Render with YuE2: turn the music codes ACE Music Flash wrote into sound with YuE2's model instead of ACE's.

Both models use the same 32768-code audio codec, so YuE2's flow model can play ACE's codes (idea: Reddit
u/alwaysbeblepping, 2026-12-16). The words and the performance are in the codes: in our tests YuE2 sang 98-100% of
the lyric words and kept the same notes (chroma match 0.98 with ACE's own render), with less of the 8-12 kHz fizz
ACE puts on sung vowels.

Written against ComfyUI core only. It calls one internal YuE2 step (`_acoustic_conditioning`, the same one YuE2
Generate Music uses after writing its own codes), so a ComfyUI update can change it: then this node stops with a
clear message instead of making a wrong song."""
import logging

import torch
import comfy.model_management as mm

LOG = "[JanRT ScoreRoll]"
MADE_ON = "ComfyUI master of 2026-12-16 (v0.49)"


def _yue2():
    try:
        from comfy.text_encoders import yue2
        for name in ("CODEC_OFFSET", "CODEC_SIZE", "FRAMES_PER_SECOND", "ABC_END", "MUSIC_START"):
            getattr(yue2, name)
        return yue2
    except (ImportError, AttributeError) as e:
        raise RuntimeError(f"Render with YuE2 needs YuE2 in ComfyUI core (made on {MADE_ON}). Update ComfyUI. ({e})")


class JanRTRenderWithYuE2:
    """ACE Music codes in, YuE2 conditioning out. Then the usual YuE2 sampling: Empty YuE2 Latent Audio, KSampler,
    VAE Decode Audio with the YuE2 checkpoint."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "ace_conditioning": ("CONDITIONING", {"tooltip": "Connect the CONDITIONING output of ACE Music Flash "
                                                      "Generate Music. Its music codes are what YuE2 plays."}),
                "yue2_clip": ("CLIP", {"tooltip": "The CLIP output of the YuE2 checkpoint loader."}),
                "style": ("STRING", {"forceInput": True,
                                     "tooltip": "The same caption you gave ACE Music: the genre, voice and instruments."}),
            },
            "optional": {
                "lyrics": ("STRING", {"forceInput": True,
                                      "tooltip": "Optional: the same lyrics you gave ACE Music. The words are in the codes: "
                                                 "in our tests the song came out the same without them."}),
            },
        }

    RETURN_TYPES = ("CONDITIONING", "FLOAT")
    RETURN_NAMES = ("conditioning", "seconds")
    OUTPUT_TOOLTIPS = ("For the KSampler with the YuE2 model (positive; ConditioningZeroOut of it for negative).",
                       "Length of the song in the codes. Connect it to Empty YuE2 Latent Audio's seconds.")
    FUNCTION = "run"
    CATEGORY = "JanRT/audio"
    DESCRIPTION = ("Play ACE Music Flash's music codes with YuE2's sound model instead of ACE's: same words, same notes, "
                   "less fizz on the voice. Needs the YuE2 checkpoint (CC-BY-NC-4.0: non-commercial).")

    def run(self, ace_conditioning, yue2_clip, style, lyrics=""):
        yue2 = _yue2()
        codes = ace_conditioning[0][1].get("audio_codes") if ace_conditioning else None
        if codes is None or codes.numel() == 0:
            raise ValueError("No music codes in this conditioning. Connect ACE Music Flash Generate Music's CONDITIONING "
                             "output (TextEncodeAceMusicFlash), not a YuE2 or other conditioning.")
        codes = codes.flatten().tolist()
        if min(codes) < 0 or max(codes) >= yue2.CODEC_SIZE:
            raise ValueError(f"Music codes outside 0..{yue2.CODEC_SIZE - 1} ({min(codes)}..{max(codes)}): "
                             "not ACE Music Flash codes.")
        csm = yue2_clip.cond_stage_model
        if not hasattr(csm, "_acoustic_conditioning"):
            raise RuntimeError(f"yue2_clip is not the YuE2 checkpoint's CLIP, or this ComfyUI changed YuE2 (node made on "
                               f"{MADE_ON}). Check the loader, then update this pack.")

        # As YuE2TEModel.encode_token_weights with cot "off", but the music tokens are ACE's codes, not sampled.
        tok = yue2_clip.tokenize(style, lyrics=lyrics or "", cot="off", max_tokens=len(codes), cfg_scale=1.0)
        prefix = tok["prefix"] + [yue2.ABC_END, yue2.MUSIC_START]
        if len(prefix) + 5 > csm.config.max_position_embeddings:
            raise ValueError("The caption and lyrics are too long for YuE2's context. Shorten them, or leave lyrics empty.")
        semantic = [yue2.CODEC_OFFSET + c for c in codes]

        csm.reset_clip_options()  # as CLIP.encode_from_tokens
        yue2_clip.load_model(tok)
        device = yue2_clip.patcher.load_device
        csm.set_clip_options({"execution_device": device})
        dtype = torch.bfloat16 if mm.should_use_bf16(device) else torch.float32
        with mm.cuda_device_context(device):
            cond, chunks = csm._acoustic_conditioning(prefix, semantic, dtype)
        meta = {"yue2_chunks": chunks, "yue2_abc_ids": [], "yue2_frames": len(semantic), "yue2_truncated": False}
        seconds = len(codes) / yue2.FRAMES_PER_SECOND
        logging.info("%s Render with YuE2: %d codes (%.2fs), %d chunk(s)", LOG, len(codes), seconds, len(chunks))
        return ([[cond, meta]], seconds)
