#!/usr/bin/env bash
set -euo pipefail

# One-command installer for ComfyUI ACE Music Studio (macOS / Linux).
# Enhanced Score Roll is now built right in — no separate Score Roll install required!
# Installs:
#   1. ComfyUI ACE Music Studio (prebuilt abi3-py310 binary + built-in enhanced Score Roll, SHA-256 verified)
#   2. Optional companion ComfyUI-JanRT-Songwriter (v0.2.1) for local LLM lyric rewriting
#   3. Starter workflows into ComfyUI/user/default/workflows/

REPO="babureddy-h/ComfyUI-ACE-Music-Workflow"
COMFY_DIR="${1:-${COMFY_DIR:-$HOME/ComfyUI}}"
CUSTOM_NODES="$COMFY_DIR/custom_nodes"
WORKFLOWS_DIR="$COMFY_DIR/user/default/workflows"
VERSION="${ACE_STUDIO_VERSION:-latest}"

if [[ ! -d "$CUSTOM_NODES" ]]; then
  echo "ComfyUI custom_nodes folder not found at: $CUSTOM_NODES" >&2
  echo "Pass your ComfyUI path explicitly: COMFY_DIR=/path/to/ComfyUI $0" >&2
  exit 1
fi

OS="$(uname -s)"
ARCH="$(uname -m)"
case "${OS}-${ARCH}" in
  Darwin-arm64)  PLATFORM="macos-arm64" ;;
  Linux-x86_64)  PLATFORM="linux-x86_64" ;;
  *)
    echo "No prebuilt archive for ${OS}-${ARCH}. Clone the repo and run ./scripts/build_and_link.sh (requires Rust)." >&2
    exit 1
    ;;
esac

sha256_check() {
  local file="$1" expected="$2" actual
  if command -v sha256sum >/dev/null 2>&1; then
    actual="$(sha256sum "$file" | awk '{print $1}')"
  else
    actual="$(shasum -a 256 "$file" | awk '{print $1}')"
  fi
  if [[ "$actual" != "$expected" ]]; then
    echo "SHA-256 mismatch for $file (expected $expected, got $actual)" >&2
    exit 1
  fi
}

echo "==> Installing ComfyUI ACE Music Studio into $COMFY_DIR ($PLATFORM)..."

# 1. Resolve release version & download prebuilt bundle (includes enhanced Score Roll!)
if [[ "$VERSION" == "latest" ]]; then
  TAG="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')"
else
  TAG="$VERSION"
fi
ARCHIVE="comfyui-ace-music-studio-${TAG}-${PLATFORM}.tar.gz"
BASE_URL="https://github.com/${REPO}/releases/download/${TAG}"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "==> Downloading ${ARCHIVE} (${TAG})..."
curl -fsSL -o "$TMP_DIR/$ARCHIVE" "${BASE_URL}/${ARCHIVE}"
curl -fsSL -o "$TMP_DIR/SHA256SUMS.txt" "${BASE_URL}/SHA256SUMS.txt"

EXPECTED="$(awk -v f="$ARCHIVE" '$2 == f || $2 == "*"f {print $1}' "$TMP_DIR/SHA256SUMS.txt")"
if [[ -z "$EXPECTED" ]]; then
  echo "Could not find checksum for ${ARCHIVE} in SHA256SUMS.txt" >&2
  exit 1
fi
sha256_check "$TMP_DIR/$ARCHIVE" "$EXPECTED"
echo "==> Checksum verified."

# Extract safely (preserve existing local config.json if present)
DST_NODE="$CUSTOM_NODES/comfyui-ace-music-studio"
BAK_CFG=""
if [[ -f "$DST_NODE/config.json" ]]; then
  BAK_CFG="$TMP_DIR/config.json.bak"
  cp "$DST_NODE/config.json" "$BAK_CFG"
fi

tar -xzf "$TMP_DIR/$ARCHIVE" -C "$TMP_DIR"
if [[ -L "$DST_NODE" ]]; then
  echo "==> Note: $DST_NODE is a symlink (dev checkout); leaving it intact."
else
  rm -rf "$DST_NODE"
  mv "$TMP_DIR/comfyui-ace-music-studio-${TAG}-${PLATFORM}" "$DST_NODE"
  if [[ -n "$BAK_CFG" ]]; then
    cp "$BAK_CFG" "$DST_NODE/config.json"
  fi
fi

# 2. Optional companion JanRT Songwriter (v0.2.1)
SW_DIR="$CUSTOM_NODES/ComfyUI-JanRT-Songwriter"
if [[ ! -d "$SW_DIR" ]]; then
  echo "==> Installing companion ComfyUI-JanRT-Songwriter (v0.2.1)..."
  git clone --branch v0.2.1 --depth 1 https://github.com/JanRTstudio/ComfyUI-JanRT-Songwriter.git "$SW_DIR"
else
  echo "==> ComfyUI-JanRT-Songwriter already installed at $SW_DIR"
fi

# 3. Copy starter workflows
mkdir -p "$WORKFLOWS_DIR"
WF_SRC="$DST_NODE/workflows"
[[ -d "$WF_SRC" ]] || WF_SRC="$TMP_DIR/comfyui-ace-music-studio-${TAG}-${PLATFORM}/workflows"
for wf in ace_audio_to_score_native_stream.json ace_audio_to_score_pipeline.json; do
  if [[ -f "$WF_SRC/$wf" ]]; then
    cp "$WF_SRC/$wf" "$WORKFLOWS_DIR/$wf"
    echo "==> Installed workflow: $wf"
  fi
done

echo ""
echo "==> All done! Restart ComfyUI, press Cmd+R (or Ctrl+R), and open:"
echo "    Workflows -> ace_audio_to_score_native_stream.json"
echo "    (Enhanced Score Roll is bundled directly — no separate Score Roll install needed.)"
