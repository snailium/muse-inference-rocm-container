#!/bin/sh
# Build-time installer: venv + AMD ROCm 10.0 sdk wheels + muse-inference rocm wheel.
# Follows upstream docs/rocm.md: AMD wheels from stable.repo.amd.com wheel index,
# muse wheel from GitHub Releases with sha256 verification.
set -eu

: "${ROCM_SDK_VERSION:=10.0.0}"
: "${MUSE_VERSION:=0.1.0rc7}"
: "${MUSE_ROCM_WHEEL_SHA256:?set MUSE_ROCM_WHEEL_SHA256 from upstream SHA256SUMS}"
: "${ROCM_DEVICE_ARCHS:=gfx1100}"

HW=/opt/wheelhouse
mkdir -p "$HW"

python3 -m venv /opt/venv
/opt/venv/bin/pip install --no-cache-dir -U pip wheel

# --- AMD ROCm sdk wheels (core + libraries + per-arch device kernels) ---
INDEX=https://stable.repo.amd.com/rocm/whl-next
for pkg in rocm-sdk-core rocm-sdk-libraries; do
    url=$(curl -fsSL "$INDEX/$pkg/" | grep -o 'href="[^"]*"' | sed 's/href="//;s/"$//' | \
          grep -F "${pkg//-/_}-${ROCM_SDK_VERSION}" | grep manylinux | grep x86_64 | head -1)
    [ -n "$url" ] || { echo "FATAL: no $pkg $ROCM_SDK_VERSION manylinux wheel at $INDEX" >&2; exit 1; }
    curl -fsSL -o "$HW/$(basename "$url")" "$url"
done
for arch in $ROCM_DEVICE_ARCHS; do
    pkg="rocm-sdk-device-$arch"
    url=$(curl -fsSL "$INDEX/$pkg/" | grep -o 'href="[^"]*"' | sed 's/href="//;s/"$//' | \
          grep -F "rocm_sdk_device_${arch}-${ROCM_SDK_VERSION}" | grep manylinux | grep x86_64 | head -1)
    [ -n "$url" ] || { echo "FATAL: no $pkg $ROCM_SDK_VERSION wheel at $INDEX" >&2; exit 1; }
    curl -fsSL -o "$HW/$(basename "$url")" "$url"
done
/opt/venv/bin/pip install --no-cache-dir --no-index --no-deps "$HW"/*.whl

# --- muse-inference ROCm wheel (sha256-verified) ---
WHL="muse_inference-${MUSE_VERSION}+rocm10.0-py3-none-manylinux_2_34_x86_64.whl"
URL="https://github.com/meta-models/muse-inference/releases/download/v${MUSE_VERSION}/${WHL//+/%2B}"
curl -fsSL -o "$HW/$WHL" "$URL"
echo "${MUSE_ROCM_WHEEL_SHA256}  $HW/$WHL" | sha256sum -c -
/opt/venv/bin/pip install --no-cache-dir "$HW/$WHL"

# --- sanity: entrypoint present, importable (no GPU needed for these) ---
/opt/venv/bin/muse-inference --help >/dev/null
/opt/venv/bin/python -c "import muse_inference; print('muse_inference import OK')"
echo "install-muse-rocm: OK (sdk $ROCM_SDK_VERSION, muse $MUSE_VERSION, archs: $ROCM_DEVICE_ARCHS)"
