<p align="center">
  <img src="docs/images/hero-banner.jpg" alt="ComfyUI-ACE-Music-Workflow — 6 steps from vocal or MIDI input to audited song: Input, Extract, Align, Edit, Stream, Audit" width="100%" />
</p>

<h1 align="center">ComfyUI-ACE-Music-Workflow</h1>

<p align="center"><b>Your melody in. Every language aligned. 100% local.</b></p>

<p align="center">
  A self-contained, Rust-accelerated song workflow for ComfyUI and ACE Music V1 Flash.<br />
  Extract a score from your vocals or MIDI, align multilingual lyrics verbatim, edit every note, gap, and meter in Score Roll, stream live in-process, and audit tune fidelity — <b>with zero external apps and zero duplicate models competing for RAM.</b>
</p>

<p align="center">
  <a href="https://www.rust-lang.org/"><img src="https://img.shields.io/badge/backend-Rust%20%2B%20PyO3%200.30-orange?logo=rust" alt="Rust + PyO3 0.30" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/wrapper-Python%203.10%2B%20(abi3)-3776AB?logo=python&logoColor=white" alt="Python 3.10+ abi3" /></a>
  <a href="https://github.com/comfyanonymous/ComfyUI"><img src="https://img.shields.io/badge/ComfyUI-v0.49.0%2B-14b8a6" alt="ComfyUI v0.49.0+" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/status-live%20verified%20(M5%20Max)-brightgreen" alt="Live Verified M5 Max" />
  <a href="https://github.com/babureddy-h/ComfyUI-ACE-Music-Workflow/releases/tag/v0.2.2"><img src="https://img.shields.io/badge/release-v0.2.2%20(macOS%20%7C%20Linux%20%7C%20Windows)-0ea5e9" alt="Release v0.2.2" /></a>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> ·
  <a href="#why-use-this-over-stock-ace-music-v1-flash">Why This Pack</a> ·
  <a href="#system-architecture">Architecture</a> ·
  <a href="#node-graph--wiring-structure">Node Graph</a> ·
  <a href="#enhanced-score-roll-editor-updated-vs-upstream-janrt-v020">Score Roll</a> ·
  <a href="#node-reference-ace-music-studio">Node Reference</a> ·
  <a href="#verification-status">Verification</a>
</p>

<table>
<tr>
<td width="33%" valign="top"><h3>🎙️ Melody in, not blind prompts</h3>Start from a vocal recording or <code>.mid</code> file. The Rust <code>PyO3</code> core extracts key, BPM, meter, and an ACE-ready ABC score while keeping your lyrics untouched across scripts worldwide.</td>
<td width="33%" valign="top"><h3>🎹 Edit every note before render</h3>Enhanced <b>Score Roll</b> is built right in — drag pitch, resize note length (right edge), adjust rest gaps (left edge), box-select <code>Close gaps</code>, and re-bar time signatures before spending a second rendering.</td>
<td width="33%" valign="top"><h3>📡 Stream live &amp; audit fidelity</h3>Listen to 48 kHz chunks directly inside ComfyUI using one loaded checkpoint (no external app), save MP3/WAV/FLAC to your chosen folder, and get an automatic <b>0–100 Tune Match Report</b>.</td>
</tr>
</table>

### ⚡ 60-Second Install

```bash
# macOS (Apple Silicon) / Linux (x86_64)
curl -fsSL https://raw.githubusercontent.com/babureddy-h/ComfyUI-ACE-Music-Workflow/main/scripts/install.sh | bash
```

```powershell
# Windows (PowerShell)
irm https://raw.githubusercontent.com/babureddy-h/ComfyUI-ACE-Music-Workflow/main/scripts/install.ps1 | iex
```

Restart ComfyUI, place `ace_music_v1_flash_int8_convrot.safetensors` in `models/checkpoints/`, open **`ace_audio_to_score_native_stream.json`**, and click **Run**. *(Prebuilt binaries + bundled Score Roll included — no Rust compiler needed. Full options in [Quick Start](#quick-start).)*

---

## Why Use This Over Stock ACE Music V1 Flash?

![Why ComfyUI-ACE-Music-Workflow vs Stock ACE Music V1 Flash](docs/images/benefits-comparison.svg)

*One self-contained ComfyUI pack (`v0.2.2`) replacing black-box text-to-music generation with your own melody in, multilingual lyrics aligned verbatim, full interactive Score Roll editing (meter, duration, gaps, box-select `Close gaps`), native in-process live streaming, custom MP3/WAV/FLAC saving, and automatic tune-fidelity auditing.*

---

## System Architecture

![ComfyUI-ACE-Music-Workflow Architecture](docs/images/architecture.svg)

Why split Rust and Python?
- **Rust core (`src/`, compiled to `_ace_music_core.abi3.so`)** handles CPU-intensive DSP, pitch tracking, SMF binary MIDI parsing, ABC quantization/parsing, Krumhansl-Schmuckler key estimation, and dynamic-programming lyric alignment — memory-safe, fast, and free of extra Python DSP dependencies.
- **Python wrapper (`nodes.py`, `__init__.py`)** handles only ComfyUI graph registration, `AUDIO` tensor downmixing to mono `float32`, and safe MIDI path confinement (`input/` / `output/`).
- **Upstream ML models stay modular:** For full mixed songs (vocals + drums + instruments), run **Demucs** upstream to isolate vocals and optionally **Basic Pitch / RMVPE** to export a `.mid` file straight into **MIDI File to ABC Score**.

---

## Node Graph & Wiring Structure

[![Node Graph and Wiring Structure](docs/images/node-structure.jpg)](docs/images/node-structure.jpg)

*Live ComfyUI screenshot (`2000×1191` — click to view full size) of [`workflows/ace_audio_to_score_native_stream.json`](workflows/ace_audio_to_score_native_stream.json) showing all 4 stages in the real canvas.*

### Readable Schematic (Zoom-Friendly Vector Diagram)

![Node Graph and Wiring Schematic](docs/images/node-structure.svg)

*High-resolution vector companion (`2240×2200`) mapping the exact node names, sockets, and ComfyUI data types across Stages 1–4, including **Align ABC Score to Lyrics**, bundled **Enhanced Score Roll**, **Native Stream Generate**, **Save Audio to Folder**, and **Compare Output vs Sample Score** (`ace_audio_to_score_pipeline.json` uses the same front-end with a batch KSampler + optional YuE2 path).*

---

## Enhanced Score Roll Editor (Updated vs. Upstream JanRT `v0.2.0`)

This repository includes a clean MIT-attributed patch ([`patches/janrt-scoreroll-v0.2.0-enhanced.patch`](patches/janrt-scoreroll-v0.2.0-enhanced.patch)) that upgrades upstream [ComfyUI-JanRT-ScoreRoll `v0.2.0`](https://github.com/JanRTstudio/ComfyUI-JanRT-ScoreRoll) from basic pitch-only dragging into a full melodic timing, gap, and meter editor.

| Feature | Upstream JanRT `v0.2.0` | **Updated in This Repo** |
|---|---|---|
| Transpose whole key (`Key − / +`) | Included | Included |
| Tempo (`Tempo − / +`, BPM scaled in `plan`) | Included | Included |
| Section major / minor flip | Included | Included |
| Drag note body up / down (pitch) | Included | Included |
| **Meter / Time Signature (`M:` + `plan` `timesignature:`)** | Not available | **Added** — presets (`2/4`, `3/4`, `4/4`, `5/4`, `6/4`, `7/4`, `3/8`, `5/8`, `6/8`, `7/8`, `9/8`, `10/8`, `12/8`, **Custom…**), `− / +` beat steppers, live grid redraw, and safe monophonic re-barring with barline ties while keeping `w:` lyrics 1:1 |
| **Resize note duration (right edge)** | Not available | **Added** — drag a note's **right edge** left/right (`ew-resize`), live `s → s (+u)` ghost bar, `1/16` snap (`Shift` = fine `1/32`), safe clamp, teal right tick |
| **Adjust gap / silence before a note (left edge)** | Not available | **Added** — drag a note's **left edge** left to shrink/remove rests (even multi-bar `z32` silence down to flush `0`), or right to insert/widen a rest; live amber preview & tick |
| **Box-select notes + `Close gaps` button** | Not available | **Added** — drag a rectangle across empty space around 2+ notes, then click **`Close gaps (N)`** to collapse every rest gap between them in one click (`Esc` clears selection) |
| **Stable note keys after timing edits** | Time-only keys | **Added** — tracks source note keys by `(voice, note_index)` so later pitch, duration, and gap edits never drift |
| **Reset controls** | Pitch only | **Updated** — double-click resets pitch + duration + gap for that note; **Reset** reverts the entire score |

### Enhanced Score Roll Is Built Right In

Our modified Score Roll (`scoreroll/`, `web/scoreroll.js`, `web/scoreroll_node.js`) is **bundled directly inside this repository** with full MIT attribution ([`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md), [`scoreroll/LICENSE`](scoreroll/LICENSE)), so you do **not** need to install upstream `ComfyUI-JanRT-ScoreRoll` separately. *(If you still have an existing upstream install, duplicate route/extension guards keep ComfyUI clean, and [`scripts/apply_scoreroll_patch.sh`](scripts/apply_scoreroll_patch.sh) remains available if you want to patch it directly.)*

*(Note: Scores containing tuplets, grace notes, broken rhythms, or bracket chords still update `M:` and `timesignature:` cleanly without rewriting barlines.)*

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

Adapts the **ABC score** (never altering your lyrics) to match **multilingual** syllable counts (Latin, accented/transliterated, and non-Latin Unicode scripts) phrase-by-phrase while preserving melody contour and exact `L:1/32` bar timing. Splits long notes (and stretches ultra-dense phrases past `1/32`), merges tiny stutter notes while honoring optional melisma runs, splits `|` phrase breaks, skips spoken/unsung sections, and writes standard ABC `w:` syllable lines (ignored cleanly by JanRT Score Roll).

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
- **ComfyUI `v0.49.0+`** (ACE Music V1 Flash core support) and **Python `3.10+`**
- *(Source builds only)* **Rust toolchain** (`rustc` / `cargo`) — not required when using the one-command installer or prebuilt release archives
- **Enhanced Score Roll** is **already built in** (no separate `ComfyUI-JanRT-ScoreRoll` install required)
- *(Optional companion)* [ComfyUI-JanRT-Songwriter](https://github.com/JanRTstudio/ComfyUI-JanRT-Songwriter) (`v0.2.1`) for local LLM lyrics/captions (installed automatically by the one-command script)
- Model checkpoint in `models/checkpoints/`:
  - `ace_music_v1_flash_int8_convrot.safetensors` (6.92 GB) — [Comfy-Org/ACE-Music-V1-Flash](https://huggingface.co/Comfy-Org/ACE-Music-V1-Flash)
  - *(Optional, non-commercial CC-BY-NC-4.0)* `yue2_3b_int8_convrot.safetensors` (3.96 GB) — [Comfy-Org/YuE2](https://huggingface.co/Comfy-Org/YuE2)

### One-Command Installer (Recommended — Zero Manual Setup)

**Enhanced Score Roll is built directly into this package** — no separate Score Roll install and no Rust compiler needed. The installer downloads the SHA-256-verified prebuilt `abi3-py310` bundle for your OS, adds optional companion `ComfyUI-JanRT-Songwriter` (`v0.2.1`), and copies the starter workflows into `ComfyUI/user/default/workflows/`:

**macOS (Apple Silicon) / Linux (x86_64):**
```bash
curl -fsSL https://raw.githubusercontent.com/babureddy-h/ComfyUI-ACE-Music-Workflow/main/scripts/install.sh | bash
```
*(Custom ComfyUI path? Pass `COMFY_DIR=/path/to/ComfyUI` before `bash`.)*

**Windows (PowerShell):**
```powershell
irm https://raw.githubusercontent.com/babureddy-h/ComfyUI-ACE-Music-Workflow/main/scripts/install.ps1 | iex
```

### Prebuilt Releases (Manual Install)

Download the prebuilt `abi3-py310` bundle for **macOS (arm64)**, **Linux (x86_64)**, or **Windows (x86_64)** from [Releases](https://github.com/babureddy-h/ComfyUI-ACE-Music-Workflow/releases), extract it into `ComfyUI/custom_nodes/comfyui-ace-music-studio/`, and restart ComfyUI. (Works on Python 3.10–3.14; Score Roll is already inside.)

> **Comfy Registry (`@babureddy`):** Comfy Registry distributes repo source rather than GitHub Release binaries. If installing via ComfyUI Manager, run `./scripts/build_and_link.sh` (requires Rust), or use the one-command installer above for prebuilt zero-build setup.

### Build, Test & Install (macOS / Linux)

```bash
git clone https://github.com/babureddy-h/ComfyUI-ACE-Music-Workflow.git
cd ComfyUI-ACE-Music-Workflow
chmod +x scripts/build_and_link.sh scripts/apply_scoreroll_patch.sh
./scripts/build_and_link.sh
./scripts/apply_scoreroll_patch.sh   # optional but recommended: upgrades JanRT Score Roll
```

The build script:
1. Runs pure-Rust unit tests (`cargo test --no-default-features`).
2. Compiles the release PyO3 `abi3` shared library against `~/ComfyUI/.venv/bin/python` (override via `COMFY_DIR` or `PYTHON_BIN`).
3. Replaces `_ace_music_core.abi3.so` cleanly (`rm -f` before `cp` so macOS Apple Silicon code-signing stays valid).
4. Runs end-to-end Python wrapper tests (`tests/test_python_bridge.py`).
5. Symlinks the repo into `~/ComfyUI/custom_nodes/comfyui-ace-music-studio`.

Restart ComfyUI and load one of the workflows:
- **Recommended (live streaming, no external app):** [`workflows/ace_audio_to_score_native_stream.json`](workflows/ace_audio_to_score_native_stream.json)
- **Batch rendering (native ComfyUI nodes):** [`workflows/ace_audio_to_score_pipeline.json`](workflows/ace_audio_to_score_pipeline.json)

---

## Detailed Step-by-Step Guide (Novice-Friendly)

### 1. Choose & Load Your Workflow
1. Launch ComfyUI and open it in your browser.
2. Open the **Workflows** menu on the left sidebar (or drag a `.json` file from `workflows/` onto the canvas).
3. Pick **`ace_audio_to_score_native_stream.json`** to hear live audio chunks while ComfyUI generates using your single loaded checkpoint (**no `ACE Music.app` required**).

### 2. Stage 1 — Load Your Song & Extract the Score
1. In the blue **Stage 1** box, click **Load Audio** → choose a **vocal-only** WAV/FLAC/MP3 file (full orchestral/band mixes make monophonic YIN pitch tracking hop between instruments).
   - *Tip:* Already have a `.mid` file from Basic Pitch or a DAW? Select **MIDI File to ABC Score (Rust)**, press **Ctrl+B** (un-bypass), and enter its filename inside `ComfyUI/input/`.
2. Leave `bpm_override = 0.0` and `key_override = auto` unless you already know the exact BPM/key.
3. For a preview-only pass first, set **Score Roll → `stop_at_this_node` = `yes: preview only`** and click **Run**. Check:
   - **Extraction Report** — look for a healthy `voiced frames %` and `mean pitch confidence`.
   - **Score Structure & Phrase Targets** — shows detected key, BPM, meter, and phrase lengths.

### 3. Stage 2 — Add Lyrics & Auto-Align the Score
1. In the teal **Stage 2** box (**JanRT Songwriter**):
   - Paste your **caption** (musical style, instruments, vocal gender/mood, tempo cues — e.g. *warm acoustic ballad, expressive lead vocal, soft guitar and brushed snare*).
   - Paste your **lyrics** in **any language** using plain section tags like `[Verse 1]`, `[Chorus]`, `[Bridge]`. Latin, accented/transliterated, and non-Latin Unicode scripts are all supported; `|` splits musical phrases and spoken/stage-direction lines are skipped.
   - Make sure your lyrics cover **all sung sections** detected in Stage 1 so extra phrases aren't collapsed onto one line.
2. **Lyric-to-Score Fit Checker** reports raw mismatches before adjustment.
3. **Align ABC Score to Lyrics (Rust)** automatically adapts the **ABC score** — **without changing a single word of your lyrics**:
   - `split_and_merge` (default): splits long notes (and stretches past `1/32` if a line is denser than the melody) and merges stutter fragments while keeping up to `max_melisma_per_phrase` sustained vowel notes.
   - `split_only`: expands notes only, never merges.
   - `report_only`: passes the raw score through unchanged.
   - Check **Score Alignment Report** to confirm `fit_before → fit_after` improved. The aligned score (with standard `w:` syllable lines) flows straight into **Stage 3 (Score Roll)**.

### 4. Stage 3 — Edit & Preview in the Updated Score Roll
Inside the purple **Score Roll** card, press **Play** to audition the piano preview, then fine-tune anything using these exact controls:

| Goal | Exact Action | Visual Indicator |
|---|---|---|
| **Change pitch of one note** | Drag the note's **middle body** up or down (you hear each semitone live) | White tick on left edge |
| **Make a note longer or shorter** | Drag the note's **right edge** right (longer) or left (shorter); snaps to `1/16`, hold **`Shift`** for `1/32` | Teal right-edge tick + `0.50s → 0.75s (+4u)` ghost bar |
| **Shrink, remove, or add a gap before a note** | Drag the note's **left edge** left (shrink/close rest down to flush `0`, even across multi-bar `z32` rests) or right (add/widen silence); hold **`Shift`** for `1/32` | Amber left-edge tick + `Gap 0.50s → 0.00s (flush)` preview |
| **Remove all gaps between several notes** | Drag a **rectangle** over empty space around 2+ notes, then click **`Close gaps (N)`** in the toolbar (`Esc` cancels selection) | Lavender outline around selected notes |
| **Change time signature / meter** | Use the **Meter** dropdown (`2/4`, `3/4`, `4/4`, `5/4`, `6/4`, `7/4`, `3/8`, `5/8`, `6/8`, `7/8`, `9/8`, `10/8`, `12/8`, or **Custom…**) or `− / +` buttons | Amber meter readout, instant grid redraw, re-barred ABC + synced `plan` `timesignature:` |
| **Transpose whole song** | Click **Key `−` / `+`** (semitones) | Amber `Ab → Bb` readout |
| **Change tempo** | Click **Tempo `−` / `+`** (±5 BPM; updates `plan` too) | Amber BPM readout |
| **Flip a section major ↔ minor** | Click a section pill below the canvas | Colored section button |
| **Undo one note** | **Double-click** that note (resets its pitch, length, and gap) | Ticks disappear |
| **Undo everything** | Click **Reset** in the toolbar | Reverts to Stage 2 score |

*Tip:* Click empty space (without dragging) to jump the playhead; scroll the mouse wheel over the roll to pan horizontally.

### 5. Stage 4 — Generate (Live Stream), Save & Auto-Verify Tune Match
1. Flip **Score Roll → `stop_at_this_node` = `no: make the song`**.
2. In **Native Stream Generate (ComfyUI Only)**:
   - Turn **`streaming = true`** and **`live_listen = true`** to hear 48 kHz stereo chunks play in the node right as they decode.
   - Start with `steps = 6–8` and `chunk_seconds = 8.0` for fast streaming.
   - *Note on seeds:* ACE Music V1 Flash does **not** derive a matching seed from your audio — seeds simply control variation; tune adherence comes from your aligned ABC score, `plan`, and lyrics.
3. In **Save Audio to Folder**:
   - Enter a subfolder name (e.g. `my_songs`) inside ComfyUI's output folder, or an absolute path allowlisted in your gitignored local `config.json`.
   - Choose `mp3` (with bitrate), `wav`, or `flac`. Check **Saved Audio Path** for the exact file written (auto-numbered so past takes aren't overwritten).
4. Click **Run**. When generation finishes:
   - **Tune Match Report (Sample vs Output)** automatically transcribes your generated audio back to ABC and grades it against Stage 3's score (`STRONG MATCH` ≥ 75, `PARTIAL MATCH` 50–75, `OFF-TUNE / DIVERGED` < 50), reporting key shift, pitch-class similarity, contour correlation, interval LCS match, tempo ratio, and duration.
   - Click **Sound: Song** inside **Score Roll** to play the finished track synced with the piano roll.

> **Apple Silicon tip:** Launch ComfyUI with `--gpu-only` so `AceMusicFlashTextEncoder` stays on Metal (`mps`) instead of falling back to CPU.

---

## Repository Structure

```text
ComfyUI-ACE-Music-Workflow/
├── .cargo/config.toml                             # macOS dynamic_lookup linker flags for PyO3
├── Cargo.toml / Cargo.lock                        # Rust cdylib crate (pyo3 0.30, abi3-py310)
├── pyproject.toml                                 # maturin / Python package metadata
├── config.example.json                            # Allowlist template for external save folders
├── __init__.py                                    # ComfyUI node entrypoint & web assets
├── nodes.py                                       # 9 Python ComfyUI node wrappers & stream routes
├── native_stream.py                               # In-process chunked streaming (no external app)
├── stream_client.py                               # Optional loopback bridge for ACE Music.app
├── web/stream_player.js                           # Live Web Audio PCM streaming widget
├── src/
│   ├── lib.rs                                     # PyO3 module (_ace_music_core)
│   ├── types.rs                                   # Shared structs & key-signature helpers
│   ├── audio.rs                                   # YIN F0 pitch tracker, note seg, BPM & key
│   ├── midi.rs                                    # Bounds-checked SMF 0/1 MIDI parser
│   ├── abc.rs                                     # L:1/32 ABC writer/parser & YAML plan emitter
│   ├── lyrics.rs                                  # Multilingual syllables, `|` split, DP fit
│   ├── align.rs                                   # ABC score splitter/expander/merger + `w:` writer
│   ├── compare.rs                                 # Sample-vs-output melody fidelity comparator
│   └── report.rs                                  # Reports & JSON note serializer
├── patches/
│   └── janrt-scoreroll-v0.2.0-enhanced.patch      # Meter, duration resize, gaps, marquee Close gaps
├── scripts/
│   ├── build_and_link.sh                          # Test, release build, safe replace & symlink
│   └── apply_scoreroll_patch.sh                   # Idempotent Score Roll upgrade patcher
├── tests/
│   ├── test_python_bridge.py                      # End-to-end Rust/Python node tests
│   ├── test_native_stream.py                      # Ring buffer, crossfade & device-guard tests
│   └── test_stream_client.py                      # Mock tests for ACE Music.app bridge
├── workflows/
│   ├── ace_audio_to_score_native_stream.json      # Primary workflow (native in-process streaming)
│   ├── ace_audio_to_score_pipeline.json           # Batch ComfyUI workflow
│   └── ace_audio_to_score_streaming.json          # Legacy ACE Music.app bridge workflow
└── docs/images/
    ├── hero-banner.jpg                            # Top hero banner (6-step workflow overview)
    ├── benefits-comparison.svg                    # Pictorial benefits vs. stock ACE Music
    ├── architecture.svg                           # System architecture diagram
    ├── node-structure.jpg                         # Full-resolution live ComfyUI node graph screenshot
    └── node-structure.svg                         # Vector node graph & wiring schematic
```

---

## Verification Status

| Check | Status |
|---|---|
| Rust unit tests (`cargo test --no-default-features`) | **11 / 11 passed** (DSP, MIDI, ABC, multilingual lyrics, align/expand, compare) |
| Release PyO3 extension (`rustc 1.100.1`, `pyo3 0.30.1`, macOS arm64) | Built cleanly (`_ace_music_core.abi3.so`) |
| Python test suites (`test_python_bridge.py`, `test_native_stream.py`, `test_stream_client.py`) | **All passed** |
| ComfyUI `v0.49.0` node registration | **11 / 11 nodes registered live** (9 core + bundled Score Roll & YuE2) |
| Live native in-process streaming (M5 Max MPS, no `ACE Music.app`) | **Verified** — 10s cold (`39.72s`), 10s warm (`32.60s`), 16s 4-chunk (`34.18s`), `/ace_studio/native_pcm` HTTP `200` |
| Live `AlignScoreToLyrics` + `CompareScores` execution | **Verified** (`4.78s`, `STRONG MATCH 92.1/100` self-check; real full-mix audit `61.7/100 PARTIAL MATCH`) |
| Enhanced Score Roll patch (`test_plan.py`, meter/re-bar, duration, gaps, `jsc` syntax, live `/janrt/scoreroll/apply`) | **Verified** (`4/4 → 7/8` ties + `w:`, `5.0s → 2.5s` gap collapse, HTTP `200`) |

---

## Current Limitations & Roadmap

- **Monophonic extraction (`audio.rs`):** YIN tracks a single dominant pitch line. Full mixed songs drop voiced frames (e.g. ~26% on dense full-band mixes); isolate vocals with **Demucs** first (planned: optional **SheetSage2** integration in Stage 1).
- **Token speed on Apple Silicon MPS:** ACE Music Flash generates ~15.5 tokens/sec (`25` tokens = 1s of audio), so streaming lets you hear chunk 1 while later chunks generate, though wall time is still slower than real time.
- **Syllable counting (`lyrics.rs`):** Uses vowel-group rules + a compact exception table for Latin/transliterated lyrics and cluster/character grouping for Unicode scripts worldwide (planned: optional offline pronunciation dictionary for finer stress accuracy).
- **Score Roll re-barring:** Runs cleanly on monophonic scores; polyphonic scores with chords, tuplets, or grace notes still update `M:` and `timesignature:` without rewriting existing barlines.
- **Optional YuE2 workflow:** Add `workflows/ace_audio_to_score_yue2.json` mirroring the ACE graph with `JanRTRenderWithYuE2` (non-commercial license).

## License

MIT — see [LICENSE](LICENSE). Upstream model weights and third-party custom nodes carry their own licenses (ACE Music V1 Flash Community License; YuE2 CC-BY-NC-4.0 non-commercial; JanRT Score Roll & Songwriter MIT — Score Roll patch derived from `JanRTstudio/ComfyUI-JanRT-ScoreRoll` `v0.2.0`).
