#!/bin/sh
# Build the ROCm image. Build-only: this script never starts a container.
set -eu
cd "$(dirname "$0")/.."

MUSE_VERSION="${MUSE_VERSION:-0.1.0rc7}"
ROCM_DEVICE_ARCHS="${ROCM_DEVICE_ARCHS:-gfx1100 gfx942}"
TAG="muse-inference-rocm:${MUSE_VERSION}"

docker build \
    -f .devops/muse-inference-rocm.Dockerfile \
    --build-arg MUSE_VERSION="$MUSE_VERSION" \
    --build-arg ROCM_DEVICE_ARCHS="$ROCM_DEVICE_ARCHS" \
    -t "$TAG" .
echo "built $TAG (not started; deploy is gated behind compose profile 'deploy')"
