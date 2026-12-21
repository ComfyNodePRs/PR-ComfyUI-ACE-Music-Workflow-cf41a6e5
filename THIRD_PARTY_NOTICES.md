# Third-Party Notices

## Bundled Enhanced Score Roll (`scoreroll/`, `web/scoreroll.js`, `web/scoreroll_node.js`)
Derived from **[ComfyUI-JanRT-ScoreRoll](https://github.com/JanRTstudio/ComfyUI-JanRT-ScoreRoll)** (`v0.2.0`), licensed under the MIT License:
- Copyright (c) 2026 JanRT Studio
- Full license text preserved in [`scoreroll/LICENSE`](scoreroll/LICENSE) and upstream notices in [`scoreroll/NOTICE.md`](scoreroll/NOTICE.md).
- Modifications by ComfyUI ACE Music Studio (Babu Reddy):
  - Added **Meter / Time Signature (`M:`)** selector, beat steppers, custom `N/D` input, YAML `plan` `timesignature:` syncing, and safe monophonic barline re-barring with ties preserving `w:` lyrics.
  - Added **right-edge horizontal note-bar duration resizing** (`1/16` snap, `Shift` for `1/32` fine snap) with live ghost bar.
  - Added **left-edge preceding gap (rest) editing** to shrink/remove single or multi-bar silence down to flush `0` or insert/widen rests.
  - Added **marquee rectangle note selection** and **`Close gaps (N)`** toolbar action.
  - Added stable `(voice, note_index)` source-key tracking across timing edits, double-click full note reset, and duplicate route / extension guards.
  - See [`patches/janrt-scoreroll-v0.2.0-enhanced.patch`](patches/janrt-scoreroll-v0.2.0-enhanced.patch) for the exact diff vs. upstream `v0.2.0`.

## Model Weights (Not Bundled)
- **ACE Music V1 Flash:** ACE Music V1 Flash Community License
- **YuE2** (optional via `Render with YuE2`): CC-BY-NC-4.0 (non-commercial)
