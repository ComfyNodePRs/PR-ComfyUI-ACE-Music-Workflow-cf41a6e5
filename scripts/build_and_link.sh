#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
COMFY_DIR="${COMFY_DIR:-$HOME/ComfyUI}"
PYTHON_BIN="${PYTHON_BIN:-$COMFY_DIR/.venv/bin/python}"

cd "$REPO_DIR"

echo "==> Running Rust unit tests..."
cargo test --no-default-features

echo "==> Building release PyO3 extension (_ace_music_core)..."
PYO3_PYTHON="$PYTHON_BIN" cargo build --release --features python

# Copy the compiled cdylib to the Python extension filename expected on this OS.
if [[ "$(uname -s)" == "Darwin" ]]; then
  SRC_LIB="$REPO_DIR/target/release/lib_ace_music_core.dylib"
  DST_EXT="$REPO_DIR/_ace_music_core.abi3.so"
elif [[ "$(uname -s)" == "Linux" ]]; then
  SRC_LIB="$REPO_DIR/target/release/lib_ace_music_core.so"
  DST_EXT="$REPO_DIR/_ace_music_core.abi3.so"
else
  echo "Use 'maturin develop --release' directly on Windows." >&2
  exit 1
fi

rm -f "$DST_EXT"
cp "$SRC_LIB" "$DST_EXT"
echo "==> Installed $DST_EXT"

echo "==> Running Python bridge tests..."
"$PYTHON_BIN" "$REPO_DIR/tests/test_python_bridge.py"

if [[ -d "$COMFY_DIR/custom_nodes" ]]; then
  LINK_PATH="$COMFY_DIR/custom_nodes/comfyui-ace-music-studio"
  if [[ -L "$LINK_PATH" || ! -e "$LINK_PATH" ]]; then
    ln -sfn "$REPO_DIR" "$LINK_PATH"
    echo "==> Linked $LINK_PATH -> $REPO_DIR"
  else
    echo "==> Note: $LINK_PATH already exists and is not a symlink; leaving untouched."
  fi
fi

echo "==> Done. Restart ComfyUI to load ACE Music Studio nodes."
