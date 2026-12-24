#!/bin/sh
# Build the ROCm image (base + optional ExecuTorch patch overlay) and tag :latest.
# Build-only: this script never starts a container.
#
# Usage:
#   ./scripts/build-rocm-image.sh                      # builds base image only
#   PAYLOAD_DIR=/home/gwang/mi/python/src/muse_inference \
#     ./scripts/build-rocm-image.sh                    # overlays patched _native/_vendor & tags :latest
set -eu
cd "$(dirname "$0")/.."

MUSE_VERSION="${MUSE_VERSION:-0.1.0rc7}"
ROCM_DEVICE_ARCHS="${ROCM_DEVICE_ARCHS:-gfx1100}"
BASE_TAG="muse-inference-rocm:${MUSE_VERSION}"
PATCH_SUFFIX="${PATCH_SUFFIX:-pr27286-pr27287}"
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
    docker build \
        -f .devops/muse-inference-rocm-patched.Dockerfile \
        --build-arg BASE_IMAGE="$BASE_TAG" \
        -t "$PATCHED_TAG" \
        -t "$LATEST_TAG" \
        "$CTX"
    echo "built $PATCHED_TAG and tagged $LATEST_TAG (not started; deploy is gated behind compose profile 'deploy')"
else
    echo "built $BASE_TAG (no PAYLOAD_DIR set; pass PAYLOAD_DIR=... to overlay PR #27286 + #27287 and tag :latest)"
fi
