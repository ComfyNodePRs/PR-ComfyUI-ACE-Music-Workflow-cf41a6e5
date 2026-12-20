# ComfyUI ACE Music Studio

[![Rust](https://img.shields.io/badge/backend-Rust%20%2B%20PyO3%200.30-orange?logo=rust)](https://www.rust-lang.org/)
[![Python](https://img.shields.io/badge/wrapper-Python%203.10%2B%20(abi3)-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![ComfyUI](https://img.shields.io/badge/ComfyUI-v0.49.0%2B-4fc3f7)](https://github.com/comfyanonymous/ComfyUI)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/status-beta%20%2F%20live%20testing-yellow)]()

**Audio-to-score, MIDI-to-ABC, and lyric-to-melody alignment nodes for [ComfyUI](https://github.com/comfyanonymous/ComfyUI) and ACE Music V1 Flash** — powered by a zero-DSP-dependency **Rust (`PyO3` abi3)** core with a thin **Python** node wrapper.

Turn your own vocal take or MIDI melody into an editable ABC score (`L:1/32`) with a matching YAML plan, check how well your lyrics fit every melodic phrase before spending GPU time, iterate on flagged lines with an optional local LLM, and hand the verified score straight to **JanRT Score Roll** and **ACE Music V1 Flash** (or **YuE2**).

> **Note:** Active beta — Rust DSP, MIDI parsing, ABC compatibility, and Python bridge tests are passing. End-to-end audio generation testing with downloaded checkpoints is next.

---

## System Architecture

![ComfyUI ACE Music Studio Architecture](docs/images/architecture.svg)

Why split Rust and Python?
- **Rust core (`src/`, compiled to `_ace_music_core.abi3.so`)** handles CPU-intensive DSP, pitch tracking, SMF binary MIDI parsing, ABC quantization/parsing, Krumhansl-Schmuckler key estimation, and dynamic-programming lyric alignment — memory-safe, fast, and free of extra Python DSP dependencies.
- **Python wrapper (`nodes.py`, `__init__.py`)** handles only ComfyUI graph registration, `AUDIO` tensor downmixing to mono `float32`, and safe MIDI path confinement (`input/` / `output/`).
- **Upstream ML models stay modular:** For full mixed songs (vocals + drums + instruments), run **Demucs** upstream to isolate vocals and optionally **Basic Pitch / RMVPE** to export a `.mid` file straight into **MIDI File to ABC Score**.

---

## Node Graph & Wiring Structure

![Node Graph and Wiring Diagram](docs/images/node-structure.svg)

*Vector schematic of the included starter workflow [`workflows/ace_audio_to_score_pipeline.json`](workflows/ace_audio_to_score_pipeline.json), showing exact socket names, types, and connections into JanRT Score Roll, JanRT Songwriter, and ComfyUI's native ACE Music V1 Flash nodes.*

---

## Node Reference (`ACE Music Studio/*`)

### 1. `Audio to ABC Score (Rust)` — `AceStudioAudioToScore`
**Category:** `ACE Music Studio/audio`

Converts a monophonic vocal recording or dry melody `AUDIO` tensor directly into an ACE-Music-Flash / JanRT ScoreRoll compatible ABC score (`L:1/32`, `V:Vocal`, `% verse`/`% chorus` markers, bar-crossing ties `-`) plus a synchronized YAML `plan`.

- **Pipeline inside `src/audio.rs` → `src/abc.rs`:** Linear resample to 16 kHz mono → YIN F0 pitch tracking with parabolic interpolation → adaptive RMS voicing gate → 5-frame median smoothing → hysteresis note segmentation → IOI tempo voting + Krumhansl-Schmuckler key correlation → grid quantization & ABC writer.

| Direction | Socket | Type | Default / Details |
|---|---|---|---|
| Input | `audio` | `AUDIO` | Dry vocal stem or monophonic melody (isolate full mixes with Demucs first). |
| Input | `bpm_override` | `FLOAT` | `0.0` (`0` = auto-estimate BPM; range `40–240`). |
| Input | `key_override` | `STRING` | `"auto"` (or explicit key such as `"C"`, `"Am"`, `"F#m"`, `"Bb"`). |
| Input | `quantize_grid` | `COMBO` | `"1/16"` (options: `1/4`, `1/8`, `1/16`, `1/32`). |
| Input | `min_note_ms` | `FLOAT` | `80.0` (drops pitch blips shorter than this threshold). |
| Input | `voicing_threshold` | `FLOAT` | `0.15` (YIN CMND threshold; lower = stricter voicing). |
| Input | `midi_transpose` | `INT` | `0` (`-24` to `+24` semitones). |
| Input (opt) | `title` | `STRING` | `"Extracted Melody"` (written to ABC `T:` header). |
| Input (opt) | `section_names` | `STRING` | `"verse,chorus,verse,chorus"` (placed at ≥1-bar rests). |
| Output | `abc` | `STRING` | Connect to **Score Roll** `abc`, **Lyric Matcher** `abc`, and **Score Report** `abc`. |
| Output | `plan` | `STRING` | YAML plan (`bpm`, `keyscale`, `duration`, `timesignature`). Connect to **Score Roll** `plan`. |
| Output | `seconds` | `FLOAT` | Quantized score duration in seconds. |
| Output | `report` | `STRING` | Method summary, voiced frame %, note range, BPM, key correlation, mean confidence. |
| Output | `notes_json` | `STRING` | Raw detected notes (`start_s`, `dur_s`, `midi`, `note`, `confidence`). |

---

### 2. `MIDI File to ABC Score (Rust)` — `AceStudioMidiToScore`
**Category:** `ACE Music Studio/audio`

Alternative input path for `.mid` files exported from **Basic Pitch**, **MuScriptor**, or a DAW. Uses a bounds-checked Standard MIDI File (SMF format 0 / 1) parser in `src/midi.rs` with tempo-map support, running status, meter/key meta-events, and a 16 MiB file-size cap. For safety, Python confines `midi_path` to ComfyUI's `input/` or `output/` directory.

| Direction | Socket | Type | Default / Details |
|---|---|---|---|
| Input | `midi_path` | `STRING` | Filename inside `ComfyUI/input/` (or path inside `input/` / `output/`). |
| Input | `quantize_grid` | `COMBO` | `"1/16"` (`1/4`, `1/8`, `1/16`, `1/32`). |
| Input | `bpm_override` | `FLOAT` | `0.0` (`0` = use MIDI tempo map or IOI estimate). |
| Input | `key_override` | `STRING` | `"auto"` (uses MIDI key meta-event, then Krumhansl-Schmuckler fallback). |
| Input | `midi_transpose` | `INT` | `0` (`-24` to `+24` semitones). |
| Input (opt) | `title`, `section_names` | `STRING` | Same ABC header and section labeling as `Audio to ABC Score`. |
| Output | `abc`, `plan`, `seconds`, `report`, `notes_json` | — | Identical contract to `Audio to ABC Score`, drop-in interchangeable. |

*Tip:* In the starter workflow, this node is included bypassed (`mode: 4`). Press **Ctrl+B** (or right-click → Bypass) to toggle between audio and MIDI input.

---

### 3. `Score Origin & Structure Report (Rust)` — `AceStudioScoreReport`
**Category:** `ACE Music Studio/audio`

Inspects **any** ABC score (extracted from audio, imported from MIDI, or generated by `AceMusicFlashGenerateABC`) alongside its optional YAML `plan`, and emits a human-readable structural breakdown so you can see exactly what the tune looks like before fitting lyrics or rendering audio.

| Direction | Socket | Type | Details |
|---|---|---|---|
| Input | `abc` | `STRING` | Forced link from any ABC source. |
| Input (opt) | `plan` | `STRING` | Optional YAML plan printed at the bottom of the report. |
| Output | `report` | `STRING` | Title, key, BPM, meter, voices, pitch range, total length, and phrase-by-phrase target syllable counts (`#01 [verse] bar 1 — 8 notes (3.50s)`). |

---

### 4. `Lyric-to-Score Fit Checker (Rust)` — `AceStudioLyricMatcher`
**Category:** `ACE Music Studio/lyrics`

Parses both the ABC melody (grouped into phrases split on rests ≥ eighth rest or `% section` comments) and your tagged lyrics (`[Verse]`, `[Chorus]`, `[Bridge]`), counts syllables with lexical stress heuristics, and runs **dynamic-programming alignment** (`src/lyrics.rs`) to pinpoint mismatches before you render.

| Direction | Socket | Type | Default / Details |
|---|---|---|---|
| Input | `abc` | `STRING` | Melody score to check against. |
| Input | `lyrics` | `STRING` | Tagged lyrics (connect from **JanRT Songwriter** `lyrics` or type directly). |
| Input | `max_syllable_diff` | `INT` | `0` (allowed `|syllables - notes|` delta per phrase before flagging). |
| Input | `allow_melisma` | `BOOLEAN` | `true` (allows up to 2 fewer syllables than notes for sustained vowels). |
| Output | `report` | `STRING` | Line-by-line mismatch report with bar numbers, counts, and diagnostic codes. |
| Output | `annotated_lyrics` | `STRING` | Original lyrics annotated inline with `[notes / syllables \| STATUS]`. |
| Output | `fit_score` | `FLOAT` | Overall alignment score (`0.0–100.0`). |
| Output | `passed` | `BOOLEAN` | `true` when zero hard issues remain across all checked sections. |
| Output | `llm_rewrite_prompt` | `STRING` | Targeted prompt instructing an LLM (e.g. **JanRT Songwriter**) to rewrite *only* the flagged lines to exact target syllable counts. |

#### Diagnostic Flags
| Flag | Meaning | Recommended Fix |
|---|---|---|
| `TOO_MANY_SYLLABLES (+N)` | Phrase has more syllables than melody notes (ACE will rush/slur). | Trim filler words or use `llm_rewrite_prompt`. |
| `TOO_FEW_SYLLABLES (-N)` | Phrase falls well short of the note count. | Add imagery or enable `allow_melisma` for small gaps (`≤ 2`). |
| `DENSE_PHRASE (>4.2 syl/s)` | Delivery speed exceeds comfortable sung phrasing. | Shorten the line or lower tempo slightly on Score Roll. |
| `OFFBEAT_STRESS (N)` | Stressed non-initial syllable lands on a weak subdivision. | Swap word order so stressed syllables land on beats 1 / 3. |
| `SECTION_COUNT_MISMATCH` | Lyric section tag count differs from score `% section` markers. | Align `[Verse]`/`[Chorus]` tags or `section_names`. |

---

### 5. `Save Audio to Folder (ACE Music Studio)` — `AceStudioSaveAudio`
**Category:** `ACE Music Studio/audio`

Saves generated `AUDIO` (`mp3`, `wav`, or `flac`) using ComfyUI's built-in PyAV encoder without overwriting previous takes (auto-increments `prefix_00001.ext`). Displays and returns the exact saved file path so you always know where the output landed.

- **Default:** any relative subfolder inside `ComfyUI/output/` (e.g. `audio`, `songs/my_album`) works immediately and supports inline playback + Score Roll `Sound: Song` sync.
- **Custom external folders:** copy `config.example.json` to `config.json` (gitignored) and list allowed roots under `"allowed_output_dirs"`. Paths outside `ComfyUI/output/` and that allowlist are refused to protect against untrusted shared workflows writing to arbitrary locations.

| Direction | Socket | Type | Default / Details |
|---|---|---|---|
| Input | `audio` | `AUDIO` | Generated audio from `VAEDecodeAudio`. |
| Input | `output_folder` | `STRING` | `"audio"` (subfolder of `ComfyUI/output/`, or an allowlisted absolute folder). |
| Input | `filename_prefix` | `STRING` | `"ace_studio"` (auto-numbered). |
| Input | `format` | `COMBO` | `"mp3"` (`mp3`, `wav`, `flac`). |
| Input | `mp3_bitrate_kbps` | `INT` | `320` (`128–320`, step `32`). |
| Output | `saved_path` | `STRING` | Exact absolute path written (connect to **Preview as Text**). |
| Output | `audio` | `AUDIO` | Passthrough audio tensor. |

---

### 6. `Stream Generate (ACE Music App)` — `AceStudioStreamGenerate`
**Category:** `ACE Music Studio/audio`

ComfyUI's built-in `AceMusicFlash` nodes run in batch mode (`TextEncodeAceMusicFlash` → `KSampler` → `VAEDecodeAudio`), so they only emit audio once the whole track finishes. This node bridges to the local **ACE Music.app** HTTP API (`http://127.0.0.1:23765`, loopback only) so you can **hear 48 kHz stereo audio streaming live in your browser while the song is still generating** — then hands the full `AUDIO` tensor to `Save Audio to Folder`.

- **Security:** `stream_client.py` hardcodes `127.0.0.1`, bypasses HTTP proxies, validates `session_id` strictly as hex, and caps PCM fetches at `1,536,000` frames (32 s).
- **Starter workflow:** [`workflows/ace_audio_to_score_streaming.json`](workflows/ace_audio_to_score_streaming.json).
- **Requirement:** Open **ACE Music.app** (or run `acemusic serve`) before clicking Run.

| Direction | Socket | Type | Default / Details |
|---|---|---|---|
| Input | `caption`, `lyrics` | `STRING` | Required prompt & tagged lyrics. |
| Input | `duration` | `FLOAT` | `120.0` (max `600`). |
| Input | `seed` | `INT` | `42` (`-1` = random). |
| Input | `streaming` | `BOOLEAN` | `true` (stream chunks as generated). |
| Input | `live_listen` | `BOOLEAN` | `true` (play chunks live via Web Audio). |
| Input | `port` | `INT` | `23765` (local `acemusic` port on `127.0.0.1`). |
| Input (opt) | `abc` | `STRING` | Optional edited ABC score from `Score Roll`. |
| Input (opt) | `steps`, `cfg_scale` | `INT`, `FLOAT` | `0` = use ACE Music.app defaults. |
| Output | `audio` | `AUDIO` | Complete 48 kHz stereo tensor once finished. |
| Output | `session_id`, `status_report` | `STRING` | Session ID and timing/length summary. |

---

### 7. `Native Stream Generate (ComfyUI Only)` — `AceStudioNativeStream`
**Category:** `ACE Music Studio/audio`

Streams 48 kHz stereo audio **directly inside ComfyUI** using your already-loaded single `ace_music_v1_flash_int8_convrot.safetensors` checkpoint — **no external `ACE Music.app` required** and no duplicate models in RAM.

As the LM emits music codes (25 tokens/sec), each `chunk_seconds` window (with a 1-second look-behind overlap crossfade for smooth seams) is rendered through the DiT flow sampler and VAE decoder, buffered in a bounded in-memory ring store (`/ace_studio/native_pcm`), and played live in the browser via Web Audio while the next window generates from the same live KV cache.

- **Workflow:** [`workflows/ace_audio_to_score_native_stream.json`](workflows/ace_audio_to_score_native_stream.json).
- **Recommended settings:** `steps = 6–8`, `chunk_seconds = 8.0`, run ComfyUI with `--gpu-only` on Apple Silicon so the text encoder stays on GPU.

---

### 8. `Align ABC Score to Lyrics (Rust)` — `AceStudioAlignScoreToLyrics`
**Category:** `ACE Music Studio/lyrics`

Adapts the **ABC score** (never altering your lyrics) to match English, **IAST transliterated**, or **Indic Unicode** syllable counts phrase-by-phrase while preserving melody contour and exact `L:1/32` bar timing. Splits long notes (and stretches ultra-dense phrases past `1/32`), merges tiny stutter notes while honoring optional melisma runs, splits Carnatic/bhajan `|` phrase breaks, skips spoken/unsung sections, and writes standard ABC `w:` syllable lines (ignored cleanly by JanRT Score Roll).

| Direction | Socket | Type | Default / Details |
|---|---|---|---|
| Input | `abc` | `STRING` | Extracted ABC score from Stage 1. |
| Input | `lyrics` | `STRING` | User or Songwriter lyrics (verbatim). |
| Input (opt) | `plan` | `STRING` | Optional YAML plan to keep BPM/key and refresh `duration`. |
| Input | `adjust_mode` | `COMBO` | `"split_and_merge"` (`split_only`, `merge_only`, `report_only`). |
| Input | `allow_melisma` | `BOOLEAN` | `true` (retains gentle sustained vowel runs). |
| Input | `max_melisma_per_phrase` | `INT` | `1` (`0–4`). |
| Output | `aligned_abc` | `STRING` | Adapted ABC score with `w:` lines — connect to Score Roll `abc`. |
| Output | `annotated_lyrics` | `STRING` | Post-alignment inline check. |
| Output | `alignment_report` | `STRING` | Before/after fit score and split/merge counts. |
| Output | `fit_before`, `fit_after` | `FLOAT` | Alignment scores (`0–100`). |
| Output | `plan` | `STRING` | Updated YAML plan. |

---

### 9. `Compare Generated Audio vs Sample Score (Rust)` — `AceStudioCompareScores`
**Category:** `ACE Music Studio/audio`

Transcribes the generated audio back to ABC with the Rust YIN engine and compares it against the sample/aligned ABC score handed to generation. Reports exact/transposed pitch-class cosine similarity, melodic contour correlation, interval direction LCS match, tempo ratio (allowing half/double-time), duration, and note density.

| Direction | Socket | Type | Default / Details |
|---|---|---|---|
| Input | `sample_abc` | `STRING` | Reference ABC score from Stage 3 (or Stage 1). |
| Input | `generated_audio` | `AUDIO` | Output audio from Stage 4. |
| Input | `voicing_threshold` | `FLOAT` | `0.15`. |
| Input (opt) | `bpm_override`, `key_override` | `FLOAT`, `STRING` | `0.0`, `"auto"`. |
| Input (opt) | `generated_abc_override` | `STRING` | Optional pre-extracted ABC to skip YIN. |
| Output | `compare_report` | `STRING` | Full fidelity breakdown + verdict (`STRONG MATCH` / `PARTIAL MATCH` / `OFF-TUNE / DIVERGED`). |
| Output | `output_abc` | `STRING` | Extracted ABC score of the generated track. |
| Output | `fidelity_score` | `FLOAT` | Overall tune fidelity (`0–100`). |
| Output | `passed` | `BOOLEAN` | `true` when `fidelity_score >= 65`. |

---

## Quick Start

### Prerequisites
- **ComfyUI `v0.49.0+`** (ACE Music V1 Flash core support)
- **Rust toolchain** (`rustc` / `cargo`) and **Python `3.10+`**
- Companion custom nodes (for piano-roll preview, editing, and optional LLM rewriting):
  - [ComfyUI-JanRT-ScoreRoll](https://github.com/JanRTstudio/ComfyUI-JanRT-ScoreRoll) (`v0.2.0`)
  - [ComfyUI-JanRT-Songwriter](https://github.com/JanRTstudio/ComfyUI-JanRT-Songwriter) (`v0.2.1`)
- Model checkpoint in `models/checkpoints/`:
  - `ace_music_v1_flash_int8_convrot.safetensors` (6.92 GB) — [Comfy-Org/ACE-Music-V1-Flash](https://huggingface.co/Comfy-Org/ACE-Music-V1-Flash)
  - *(Optional, non-commercial CC-BY-NC-4.0)* `yue2_3b_int8_convrot.safetensors` (3.96 GB) — [Comfy-Org/YuE2](https://huggingface.co/Comfy-Org/YuE2)

### Build, Test & Install (macOS / Linux)

```bash
git clone https://github.com/babureddy-h/ComfyUI-ACE-Music-Workflow.git
cd ComfyUI-ACE-Music-Workflow
chmod +x scripts/build_and_link.sh
./scripts/build_and_link.sh
```

The build script:
1. Runs pure-Rust unit tests (`cargo test --no-default-features`).
2. Compiles the release PyO3 `abi3` shared library against `~/ComfyUI/.venv/bin/python` (override via `COMFY_DIR` or `PYTHON_BIN`).
3. Installs `_ace_music_core.abi3.so` (uses `.cargo/config.toml` `-undefined dynamic_lookup` on macOS).
4. Runs end-to-end Python wrapper tests (`tests/test_python_bridge.py`).
5. Symlinks the repo into `~/ComfyUI/custom_nodes/comfyui-ace-music-studio`.

Restart ComfyUI and drag [`workflows/ace_audio_to_score_pipeline.json`](workflows/ace_audio_to_score_pipeline.json) onto the canvas.

---

## Step-by-Step Workflow Usage

1. **Stage 1 — Extract or import the score:** Load a dry vocal take in **Load Audio** (or un-bypass **MIDI File to ABC Score** and enter a `.mid` file placed in `ComfyUI/input/`).
2. **Stage 2 — Inspect origin & check lyric fit:** Leave **JanRT Score Roll** set to `stop_at_this_node = yes` and press **Run**. Read:
   - **Extraction Report** (detected BPM, key correlation, voiced %, confidence)
   - **Score Structure & Phrase Targets** (exact note count per phrase)
   - **Lyric Fit & Mismatch Report** (flagged bars + `fit_score`)
3. **Stage 3 — Adjust lyrics & tune:** Edit mismatched lines directly in **JanRT Songwriter** (or paste **LLM Rewrite Prompt** with `write_with_llm = yes` if you have `llama.cpp` configured). Audition the melody on piano inside **Score Roll** — shift key, tempo, section major/minor, or drag individual notes.
4. **Stage 4 — Render the track:** Flip `stop_at_this_node = no` on **Score Roll** and press **Run**. ACE Music V1 Flash synthesizes 48 kHz stereo audio (`audio/ace_studio.mp3`), and **Score Roll** plays it back synced to the piano roll (`Sound: Song`).

---

## Repository Structure

```text
ComfyUI-ACE-Music-Workflow/
├── .cargo/config.toml                       # macOS dynamic_lookup linker flags for PyO3
├── Cargo.toml / Cargo.lock                  # Rust cdylib crate (pyo3 0.30, abi3-py310)
├── pyproject.toml                           # maturin / Python package metadata
├── __init__.py                              # ComfyUI node entrypoint
├── nodes.py                                 # Thin Python ComfyUI node wrappers
├── src/
│   ├── lib.rs                               # PyO3 module (_ace_music_core)
│   ├── types.rs                             # Shared structs & key-signature helpers
│   ├── audio.rs                             # YIN F0 pitch tracker, note seg, BPM & key
│   ├── midi.rs                              # Bounds-checked SMF 0/1 MIDI parser
│   ├── abc.rs                               # L:1/32 ABC writer/parser & YAML plan emitter
│   ├── lyrics.rs                            # Syllable/stress rules, DP aligner & flags
│   └── report.rs                            # Reports & JSON note serializer
├── scripts/build_and_link.sh                # Test, release build, and ComfyUI symlink
├── tests/test_python_bridge.py              # End-to-end Python bridge tests
├── workflows/ace_audio_to_score_pipeline.json  # Ready-to-load ComfyUI starter graph
└── docs/images/
    ├── architecture.svg                     # System architecture diagram
    └── node-structure.svg                   # Node graph & wiring schematic
```

---

## Verification Status

| Check | Status |
|---|---|
| Rust unit tests (`cargo test --no-default-features`) | **5 / 5 passed** (zero warnings) |
| Release PyO3 extension (`rustc 1.100.1`, `pyo3 0.30.1`, macOS arm64) | Built cleanly (`_ace_music_core.abi3.so`) |
| Python bridge tests (`tests/test_python_bridge.py`, Python `3.12.15`) | **Passed** (audio → ABC/plan, MIDI → ABC, score report, lyric matcher) |
| JanRT Score Roll interop (`abc_tools.score_info` / `apply_edits` / `edit_plan`) | **Verified** (`C → D`, `120 → 100 BPM`, plan synced) |
| ComfyUI `v0.49.0` node registration | **Verified** (all 4 nodes register cleanly) |
| Live vocal + ACE Music checkpoint audio generation | *Pending checkpoint download* |

---

## Current Limitations & Roadmap

- **Monophonic extraction (`audio.rs`):** YIN tracks a single dominant pitch line. Full songs with drums/chords need vocal stem isolation first (planned: **Demucs** node integration).
- **Syllable dictionary (`lyrics.rs`):** Uses a compact built-in exception table plus English vowel-group rules (planned: bundled offline **CMUdict** for exact lexical syllable & stress counts).
- **Singing nuance on vibrato/breathy vocals:** Planned optional **Basic Pitch / RMVPE** neural transcription path feeding `AceStudioMidiToScore`.
- **Optional YuE2 workflow:** Add `workflows/ace_audio_to_score_yue2.json` mirroring the ACE graph with `JanRTRenderWithYuE2` for reduced vocal fizz (non-commercial license).
- **End-to-end validation:** Complete live testing with real vocal takes and downloaded ACE Music / YuE2 checkpoints, then add sample output media and a metadata-embedded workflow PNG.

## License

MIT — see [LICENSE](LICENSE). Upstream model weights and third-party custom nodes carry their own licenses (ACE Music V1 Flash Community License; YuE2 CC-BY-NC-4.0 non-commercial; JanRT nodes MIT).
