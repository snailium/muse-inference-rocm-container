# Community ROCm Docker for Meta muse-inference (Muse-Glimmer engine).
# Build-only by project policy; deployment is gated outside this file.
#
# Upstream facts encoded here (evidence: docs/ROCM-PLATFORM-NOTES.md):
#  - ROCm backend ships only as a +rocm10.0 wheel on GitHub Releases.
#  - Needs ROCm 10.0 runtime libs (libamdhip64.so.7, libhipblas.so.3,
#    librocblas.so.5); AMD rocm-sdk pip wheels satisfy serve()'s lookup order
#    ("AMD's ROCm runtime packages installed for the same Python" first).
#  - MP4 video = private FFmpeg 8.0.4 shared libs bundled in the wheel.

ARG BASE_IMAGE=docker.io/library/ubuntu:26.04
ARG ROCM_SDK_VERSION=10.2.0
ARG MUSE_VERSION=0.1.0rc7
ARG MUSE_ROCM_WHEEL_SHA256=7f360e28d7d145bf1393e78abe6f02a0098b5ac18a89dbc31d3503cae2e6384b
# one rocm-sdk-device-<arch> wheel per entry (GPU kernel packs, ~1.6 GB each).
# COMMA-separated on purpose: this BuildKit truncates ARG defaults at the
# first space (verified 2026-12-22 with a minimal probe), so a space-separated
# default would silently drop every arch after the first.
# Homelab default is gfx1100 only (RX 7900 XTX on .101); the box carries no
# CDNA 3 card, so gfx942 packs are dead weight here. Add archs back via
# --build-arg ROCM_DEVICE_ARCHS=gfx1100,gfx942 when a target needs them.
ARG ROCM_DEVICE_ARCHS=gfx1100

FROM ${BASE_IMAGE}

ARG ROCM_SDK_VERSION
ARG MUSE_VERSION
ARG MUSE_ROCM_WHEEL_SHA256
ARG ROCM_DEVICE_ARCHS

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        python3 python3-venv python3-pip curl ca-certificates && \
    rm -rf /var/lib/apt/lists/*

COPY scripts/install-muse-rocm.sh /opt/install-muse-rocm.sh
RUN chmod +x /opt/install-muse-rocm.sh && \
    ROCM_SDK_VERSION=${ROCM_SDK_VERSION} \
    MUSE_VERSION=${MUSE_VERSION} \
    MUSE_ROCM_WHEEL_SHA256=${MUSE_ROCM_WHEEL_SHA256} \
    ROCM_DEVICE_ARCHS="${ROCM_DEVICE_ARCHS}" \
    /opt/install-muse-rocm.sh && \
    rm -rf /opt/wheelhouse

# serve() looks for the ROCm runtime in: python site-packages first, then
# $ROCM_PATH/lib, then /opt/rocm/lib. The venv pip install covers slot 1.
ENV PATH=/opt/venv/bin:$PATH
ENV VIRTUAL_ENV=/opt/venv

ENTRYPOINT ["muse-inference"]
CMD ["serve"]
