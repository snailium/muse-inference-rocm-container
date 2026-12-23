#!/bin/bash
# Build-time installer: venv + AMD ROCm sdk wheels + muse-inference rocm wheel.
# bash shebang is required: the script uses ${var//pat/rep} substitutions
# (dash on ubuntu would Bad-substitute and silently yield empty wheel URLs).
# Follows upstream docs/rocm.md: AMD wheels from stable.repo.amd.com wheel index,
# muse wheel from GitHub Releases with sha256 verification.
#
# Index quirks (verified 2026-12-22):
#  - package pages 301-redirect to /rocm/<product>/whl-next/<pkg>/ -> curl -L
#  - linux wheels are named *-linux_x86_64.whl (NOT manylinux)
#  - 10.0.0 has win_amd64 only; linux wheels start at 10.1.0
# The muse wheel stays +rocm10.0; the soname gate below proves the newer sdk
# wheels still provide the libraries serve() looks for, or the build fails.
set -eu

: "${ROCM_SDK_VERSION:=10.2.0}"
: "${MUSE_VERSION:=0.1.0rc7}"
: "${MUSE_ROCM_WHEEL_SHA256:?set MUSE_ROCM_WHEEL_SHA256 from upstream SHA256SUMS}"
: "${ROCM_DEVICE_ARCHS:=gfx1100}"
# accept comma-separated lists (Dockerfile ARGs cannot carry spaces here)
ROCM_DEVICE_ARCHS=$(printf '%s' "$ROCM_DEVICE_ARCHS" | tr ',' ' ')

HW=/opt/wheelhouse
mkdir -p "$HW"

python3 -m venv /opt/venv
/opt/venv/bin/pip install --no-cache-dir -U pip wheel

# --- AMD ROCm sdk wheels (core + libraries + per-arch device kernels) ---
INDEX=https://stable.repo.amd.com/rocm/whl-next
fetch_pkg() {
    pkg=$1
    # package pages 301-redirect; hrefs are relative to the FINAL url, so
    # resolve the effective url first and join (bare hrefs are not fetchable).
    eff=$(curl -fsSL -o /dev/null -w '%{url_effective}' "$INDEX/$pkg/")
    href=$(curl -fsSL "$INDEX/$pkg/" | grep -o 'href="[^"]*"' | sed 's/href="//;s/"$//' | \
           grep -F "${pkg//-/_}-${ROCM_SDK_VERSION}-" | grep linux_x86_64 | head -1)
    [ -n "$href" ] || { echo "FATAL: no $pkg $ROCM_SDK_VERSION linux wheel at $INDEX" >&2; exit 1; }
    case "$href" in
        http*) url=$href ;;
        *)     url="${eff%/*}/$href" ;;
    esac
    curl -fsSL -o "$HW/$(basename "$url")" "$url"
}
for pkg in rocm-sdk-core rocm-sdk-libraries; do
    fetch_pkg "$pkg"
done
for arch in $ROCM_DEVICE_ARCHS; do
    fetch_pkg "rocm-sdk-device-$arch"
done
/opt/venv/bin/pip install --no-cache-dir --no-index --no-deps "$HW"/*.whl

# --- soname gate: upstream docs/rocm.md requires these exact sonames ---
for so in libamdhip64.so.7 libhipblas.so.3 librocblas.so.5; do
    found=$(find /opt/venv -name "$so*" | head -1)
    [ -n "$found" ] || { echo "FATAL: rocm-sdk $ROCM_SDK_VERSION does not provide $so (serve() would silently miss it)" >&2; exit 1; }
    echo "soname gate OK: $found"
done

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
