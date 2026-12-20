# comfyui-ace-music-studio

ComfyUI custom nodes for **ACE Music V1 Flash** audio-to-score, MIDI-to-ABC, and lyric-to-melody alignment — built with a **Rust (`PyO3`) backend** and a thin **Python wrapper**.

Designed to sit upstream of [ComfyUI-JanRT-ScoreRoll](https://github.com/JanRTstudio/ComfyUI-JanRT-ScoreRoll) and [ComfyUI-JanRT-Songwriter](https://github.com/JanRTstudio/ComfyUI-JanRT-Songwriter) so you can start from **your own song or vocal recording**, inspect and adjust the extracted score and lyric fit, and then render the finished track with ACE Music Flash (or YuE2).

## Architecture

```text
AUDIO (vocals / isolated stem) ──► Audio to ABC Score (Rust YIN F0) ──┬──► abc / plan ──► JanRT Score Roll (piano preview & edits) ──► ACE Music / YuE2
MIDI (.mid from Basic Pitch/DAW) ─► MIDI File to ABC Score (Rust SMF) ─┘         │
                                                                                  ├──► Score Origin & Structure Report (Rust)
                                                                                  └──► Lyric-to-Score Fit Checker (Rust DP)
                                                                                            ├──► mismatch report + annotated lyrics
                                                                                            └──► llm_rewrite_prompt ──► JanRT Songwriter
```

- **Rust core (`src/`)** — zero external DSP dependencies (only `pyo3` for Python bindings):
  - `audio.rs`: linear resample → YIN F0 pitch tracker → median smoothing → note segmentation → IOI BPM & Krumhansl-Schmuckler key estimation.
  - `midi.rs`: bounds-checked Standard MIDI File (SMF format 0 / 1) parser.
  - `abc.rs`: ACE-Music-Flash / JanRT ScoreRoll compatible ABC generator (`L:1/32`, `V:Vocal`, `% section`, bar ties) + matching YAML `plan` (`bpm`, `keyscale`, `duration`), plus full ABC parser and phrase segmenter.
  - `lyrics.rs`: syllable & stress estimator, DP phrase-to-line matcher, mismatch flags (`TOO_MANY_SYLLABLES`, `TOO_FEW_SYLLABLES`, `DENSE_PHRASE`, `OFFBEAT_STRESS`, `SECTION_COUNT_MISMATCH`), and targeted rewrite prompt generator.
  - `report.rs`: extraction diagnostics, structure report, and JSON note export.
- **Python wrapper (`nodes.py`, `__init__.py`)** — minimal ComfyUI node interface converting `AUDIO` tensors to mono `float32` and keeping MIDI file paths confined to ComfyUI's `input/` / `output/` directories.

## Nodes (`ACE Music Studio/*`)

| Node | Purpose |
|---|---|
| **Audio to ABC Score (Rust)** | Converts a vocal/melody `AUDIO` clip to `(abc, plan, seconds, report, notes_json)`. |
| **MIDI File to ABC Score (Rust)** | Converts a `.mid` file (e.g. from Basic Pitch, MuScriptor, or a DAW) to `(abc, plan, seconds, report, notes_json)`. |
| **Lyric-to-Score Fit Checker (Rust)** | Checks lyric lines against score phrases and outputs `(report, annotated_lyrics, fit_score, passed, llm_rewrite_prompt)`. |
| **Score Origin & Structure Report (Rust)** | Summarizes key, BPM, meter, voices, pitch range, and phrase-level target syllable counts. |

## Build & Install (macOS / Linux)

Requires Rust (`rustc`/`cargo`) and Python 3.10+.

```bash
chmod +x scripts/build_and_link.sh
./scripts/build_and_link.sh
```

This runs `cargo test --no-default-features`, builds the release PyO3 `cdylib` against `~/ComfyUI/.venv/bin/python` (override with `COMFY_DIR` or `PYTHON_BIN`), installs `_ace_music_core.abi3.so`, executes `tests/test_python_bridge.py`, and symlinks this repo into `~/ComfyUI/custom_nodes/comfyui-ace-music-studio`.

Restart ComfyUI afterwards; nodes appear under **ACE Music Studio**.

## Verification

```bash
# Pure Rust unit tests
cargo test --no-default-features

# End-to-end Python wrapper tests (after building _ace_music_core.abi3.so)
~/ComfyUI/.venv/bin/python tests/test_python_bridge.py
```

## Planned Next Additions

- Full-song **Demucs** vocal/bass separation node (or wiring `ComfyUI-Demucs-AudioSeparator`).
- Optional **Basic Pitch / RMVPE** neural vocal transcription feeding `AceStudioMidiToScore`.
- Full offline **CMUdict** pronunciation dictionary in Rust for exact English syllable and lexical stress lookup.
- Starter ComfyUI workflow JSON linking directly into `JanRTScoreRoll` and `AceMusicFlash` / `YuE2`.

## License

MIT — see [LICENSE](LICENSE).
