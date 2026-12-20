"""Thin ComfyUI wrapper nodes over the compiled Rust/PyO3 backend (`_ace_music_core`).

Keeping DSP, MIDI parsing, ABC quantization, and DP lyric-to-melody matching in Rust keeps the
Python layer small, readable, and fast while staying natively compatible with ComfyUI AUDIO tensors
and JanRT ScoreRoll's `abc` / `plan` / `lyrics` string contracts.
"""

import os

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


NODE_CLASS_MAPPINGS = {
    "AceStudioAudioToScore": AceStudioAudioToScore,
    "AceStudioMidiToScore": AceStudioMidiToScore,
    "AceStudioLyricMatcher": AceStudioLyricMatcher,
    "AceStudioScoreReport": AceStudioScoreReport,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "AceStudioAudioToScore": "Audio to ABC Score (Rust)",
    "AceStudioMidiToScore": "MIDI File to ABC Score (Rust)",
    "AceStudioLyricMatcher": "Lyric-to-Score Fit Checker (Rust)",
    "AceStudioScoreReport": "Score Origin & Structure Report (Rust)",
}
