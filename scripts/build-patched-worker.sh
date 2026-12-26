#!/usr/bin/env bash
# Build the patched native ROCm worker payload (_native and _vendor) from a
# pinned ExecuTorch 3c0b0e2a checkout inside an ubuntu:24.04 container.
#
# Usage:
#   MI_DIR=/home/gwang/mi WORK_DIR=/tmp/muse-build-work \
#     ./scripts/build-patched-worker.sh
#
# Environment variables:
#   MI_DIR          Path to muse-inference checkout containing third-party/executorch (default: /home/gwang/mi)
#   WORK_DIR        Scratch directory for venv/libzip/cache (default: /tmp/muse-build-work)
#   GPU_TARGETS     HIP target archs (default: gfx1100)
#   BUILD_JOBS      Parallel build jobs (default: 12)
#   APPLY_PATCHES   1 to reset ExecuTorch and apply patches/*.patch (default: 1)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MI_DIR="${MI_DIR:-/home/gwang/mi}"
WORK_DIR="${WORK_DIR:-/tmp/muse-build-work}"
GPU_TARGETS="${GPU_TARGETS:-gfx1100}"
BUILD_JOBS="${BUILD_JOBS:-12}"
APPLY_PATCHES="${APPLY_PATCHES:-1}"
ET_DIR="$MI_DIR/third-party/executorch"

if [ ! -d "$ET_DIR/.git" ]; then
  echo "FATAL: ExecuTorch checkout not found at $ET_DIR" >&2
  exit 1
fi

if [ "$APPLY_PATCHES" = "1" ]; then
  echo "=== Applying muse-inference patches to $MI_DIR ==="
  for patch in "$REPO_ROOT"/patches/muse-inference-*.patch; do
    [ -e "$patch" ] || continue
    if patch -d "$MI_DIR" -p1 -R --dry-run --silent < "$patch" >/dev/null 2>&1; then
      echo "Already applied: $(basename "$patch")"
    else
      echo "Applying $(basename "$patch")"
      patch -d "$MI_DIR" -p1 --dry-run < "$patch"
      patch -d "$MI_DIR" -p1 < "$patch"
    fi
  done

  echo "=== Resetting ExecuTorch and applying ExecuTorch patches ==="
  git -C "$ET_DIR" checkout -- .
  rm -f "$ET_DIR"/exir/_serialize/*.fbs
  for patch in "$REPO_ROOT"/patches/*.patch; do
    [ -e "$patch" ] || continue
    case "$(basename "$patch")" in
      muse-inference-*) continue ;;
    esac
    echo "Applying $(basename "$patch")"
    git -C "$ET_DIR" apply --check "$patch"
    git -C "$ET_DIR" apply "$patch"
  done
  git -C "$ET_DIR" diff --stat
fi

mkdir -p "$WORK_DIR"
cat > "$WORK_DIR/run_build.sh" << 'EOS'
#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export PIP_CACHE_DIR=/work/pip-cache
export TMPDIR=/work/tmp
mkdir -p "$PIP_CACHE_DIR" "$TMPDIR"

echo "=== [1/4] apt install ==="
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  build-essential cmake git python3 python3-venv python3-pip curl ca-certificates \
  zlib1g-dev patchelf binutils make ninja-build pkg-config unzip xz-utils >/dev/null

echo "=== [2/4] python venv + torch + ROCm 10.0.0 SDK ==="
if [ ! -d /work/venv ]; then
  python3 -m venv /work/venv
fi
source /work/venv/bin/activate
if ! python3 -c "import torch, yaml" 2>/dev/null; then
  pip install --no-cache-dir -q --upgrade pip
  pip install --no-cache-dir -q pyyaml uv
  pip install --no-cache-dir -q --index-url https://download.pytorch.org/whl/cpu torch==2.15.0+cpu
fi
ROCM_INDEX="https://stable.repo.amd.com/rocm/whl-next/"
# rocm-sdk-core 10.0.0 fails uv entry-point validation ("amdclang++"); install via pip --no-deps first.
if ! python3 -c "import rocm_sdk_core" 2>/dev/null; then
  pip install --no-cache-dir -q --no-deps --index-url "$ROCM_INDEX" rocm-sdk-core==10.0.0
fi
if ! python3 -c "import rocm_sdk_devel" 2>/dev/null; then
  pip install --no-cache-dir -q --index-url "$ROCM_INDEX" rocm==10.0.0 rocm-sdk-libraries==10.0.0 rocm-sdk-devel==10.0.0
fi
rocm-sdk init
ROCM_ROOT="$(rocm-sdk path --root)"
echo "ROCM_ROOT=$ROCM_ROOT"
git config --global --add safe.directory "*"

echo "=== [3/4] static libzip + zlib license ==="
if [ ! -f /work/libzip/lib64/cmake/libzip/libzip-config.cmake ]; then
  bash /mi/.github/scripts/build-libzip.sh /work/libzip
fi
sed -n "1,25p" /usr/include/zlib.h > /work/zlib-LICENSE.txt

echo "=== [4/4] build_native.main(editable=True) ==="
export MUSE_INFERENCE_NATIVE_BACKEND=rocm
export MUSE_INFERENCE_HOST_COMPILER=rocm-clang
export ROCM_PATH="$ROCM_ROOT"
export HIP_PATH="$ROCM_ROOT"
export MUSE_INFERENCE_GPU_TARGETS="${GPU_TARGETS:-gfx1100}"
export MUSE_INFERENCE_LIBZIP_DIR=/work/libzip/lib64/cmake/libzip
export MUSE_INFERENCE_LIBZIP_LICENSE=/work/libzip/share/licenses/libzip/LICENSE
export MUSE_INFERENCE_ZLIB_LICENSE=/work/zlib-LICENSE.txt
export MUSE_INFERENCE_NATIVE_BUILD_CACHE=/work/muse-cache
export CMAKE_BUILD_PARALLEL_LEVEL="${BUILD_JOBS:-12}"
mkdir -p /work/muse-cache

cd /mi
python3 -c 'import sys; sys.path.insert(0, "/mi/packaging"); import build_native; build_native.main(editable=True)'
ls -la /mi/python/src/muse_inference/_native/
EOS
chmod +x "$WORK_DIR/run_build.sh"

docker run --rm --name muse-rocm-builder \
  -e GPU_TARGETS="$GPU_TARGETS" \
  -e BUILD_JOBS="$BUILD_JOBS" \
  -v "$WORK_DIR:/work" \
  -v "$MI_DIR:/mi" \
  ubuntu:24.04 bash /work/run_build.sh
