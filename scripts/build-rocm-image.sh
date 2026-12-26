#!/bin/sh
# Build the ROCm image (base + optional ExecuTorch patch overlay) and tag :latest.
# Build-only: this script never starts a container.
#
# Usage:
#   ./scripts/build-rocm-image.sh                      # builds base image only
#   PAYLOAD_DIR=/home/gwang/mi/python/src/muse_inference \
#     ./scripts/build-rocm-image.sh                    # overlays patched _native/_vendor/overrides & tags :latest
set -eu
cd "$(dirname "$0")/.."

MUSE_VERSION="${MUSE_VERSION:-0.1.0rc7}"
ROCM_DEVICE_ARCHS="${ROCM_DEVICE_ARCHS:-gfx1100}"
BASE_TAG="muse-inference-rocm:${MUSE_VERSION}"
PATCH_SUFFIX="${PATCH_SUFFIX:-pr27286-pr27287-video}"
PATCHED_TAG="muse-inference-rocm:${MUSE_VERSION}-${PATCH_SUFFIX}"
LATEST_TAG="muse-inference-rocm:latest"

if [ "${SKIP_BASE:-0}" != "1" ]; then
    docker build \
        -f .devops/muse-inference-rocm.Dockerfile \
        --build-arg MUSE_VERSION="$MUSE_VERSION" \
        --build-arg ROCM_DEVICE_ARCHS="$ROCM_DEVICE_ARCHS" \
        -t "$BASE_TAG" .
    echo "built $BASE_TAG"
fi

if [ -n "${PAYLOAD_DIR:-}" ]; then
    [ -d "$PAYLOAD_DIR/_native" ] || { echo "FATAL: missing $PAYLOAD_DIR/_native" >&2; exit 1; }
    [ -d "$PAYLOAD_DIR/_vendor" ] || { echo "FATAL: missing $PAYLOAD_DIR/_vendor" >&2; exit 1; }
    CTX="$(mktemp -d)"
    trap 'rm -rf -- "$CTX"' EXIT
    cp -a "$PAYLOAD_DIR/_native" "$CTX/_native"
    cp -a "$PAYLOAD_DIR/_vendor" "$CTX/_vendor"
    mkdir -p "$CTX/pkg_overrides"
    for f in cli.py config.py glimmer.py; do
        [ -f "$PAYLOAD_DIR/$f" ] || { echo "FATAL: missing $PAYLOAD_DIR/$f" >&2; exit 1; }
        cp -a "$PAYLOAD_DIR/$f" "$CTX/pkg_overrides/$f"
    done
    MI_ROOT="${MI_DIR:-$(cd "$PAYLOAD_DIR/../../.." && pwd)}"
    if [ -f "$MI_ROOT/default_config.toml" ]; then
        cp -a "$MI_ROOT/default_config.toml" "$CTX/pkg_overrides/default_config.toml"
    fi
    docker build \
        -f .devops/muse-inference-rocm-patched.Dockerfile \
        --build-arg BASE_IMAGE="$BASE_TAG" \
        -t "$PATCHED_TAG" \
        -t "$LATEST_TAG" \
        "$CTX"
    echo "built $PATCHED_TAG and tagged $LATEST_TAG (not started; deploy is gated behind compose profile 'deploy')"
else
    echo "built $BASE_TAG (no PAYLOAD_DIR set; pass PAYLOAD_DIR=... to overlay patches and tag :latest)"
fi
