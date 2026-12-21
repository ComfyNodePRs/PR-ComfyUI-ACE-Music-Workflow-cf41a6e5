#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
COMFY_DIR="${COMFY_DIR:-$HOME/ComfyUI}"
TARGET_DIR="${SCOREROLL_DIR:-$COMFY_DIR/custom_nodes/ComfyUI-JanRT-ScoreRoll}"
PATCH_FILE="$REPO_DIR/patches/janrt-scoreroll-v0.2.0-enhanced.patch"

if [[ ! -d "$TARGET_DIR" ]]; then
  echo "ComfyUI-JanRT-ScoreRoll not found at: $TARGET_DIR" >&2
  echo "Install it first: git clone https://github.com/JanRTstudio/ComfyUI-JanRT-ScoreRoll.git \"$TARGET_DIR\"" >&2
  exit 1
fi

if [[ ! -f "$PATCH_FILE" ]]; then
  echo "Patch file not found: $PATCH_FILE" >&2
  exit 1
fi

cd "$TARGET_DIR"
if git apply --reverse --check "$PATCH_FILE" >/dev/null 2>&1; then
  echo "==> Enhanced Score Roll patch is already applied in $TARGET_DIR."
  exit 0
fi

git apply --check "$PATCH_FILE"
git apply "$PATCH_FILE"
echo "==> Applied enhanced Score Roll patch (meter, duration resize, left-edge gaps, marquee Close gaps)."
echo "==> Restart ComfyUI and press Cmd+R (or Ctrl+R) in your browser."
