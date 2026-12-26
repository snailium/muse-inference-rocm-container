# Patched ROCm Docker image for AMD RX 7900 XTX (gfx1100).
# Overlays _native, _vendor, and CLI/config overrides built from pinned
# ExecuTorch 3c0b0e2a with:
#   - pytorch/executorch#27286 (single-session SWA ring buffers in CellCache
#     for both base and DFlash2 + draft KV config propagation)
#   - pytorch/executorch#27287 (conditional host-staged KV pool growth fallback)
#   - native MP4 video (FFmpeg 8.0.4 + vision_video_encoder + multi-span bridge)
#     with configurable --video-fps and --max-video-pixels
#
# Built via scripts/build-rocm-image.sh (or build-patched-worker.sh + docker build).

ARG BASE_IMAGE=muse-inference-rocm:0.1.0rc7
FROM ${BASE_IMAGE}

COPY _native /opt/venv/lib/python3.14/site-packages/muse_inference/_native
COPY _vendor /opt/venv/lib/python3.14/site-packages/muse_inference/_vendor
COPY pkg_overrides/ /opt/venv/lib/python3.14/site-packages/muse_inference/

LABEL org.opencontainers.image.title="muse-inference-rocm" \
      org.opencontainers.image.description="Meta muse-inference ROCm (gfx1100) with PR #27286 + PR #27287 + native video & --video-fps" \
      org.opencontainers.image.version="0.1.0rc7-pr27286-pr27287-video" \
      io.muse-rocm.executorch-commit="3c0b0e2a0cee5d5915c3f3c3ab3261b74d01d574" \
      io.muse-rocm.patches="pr27286,pr27287,native-video-fps"
