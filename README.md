# Muse-Glimmer muse-inference ROCm Container (Community)

**Goal**: A maintained Docker image for Meta's official `muse-inference` engine
(`github.com/meta-models/muse-inference`) with the AMD ROCm 10.0 backend, so the
Glimmer 1.5 native-int4 export (including the dedicated MP4 video decoder) can run
on AMD GPUs in a container on the homelab.

**Status: build + standalone test container only.** The compose service is
deliberately NOT deployed (gated behind the `deploy` profile, no Portainer
stack); a standalone test container (`muse-rocm-smoke`) runs on .101:18080.
See `STATUS.md` and `benchmark/2026-12-23-muse-rocm-xtx/`.

## Why this project exists

- The official engine ships AMD ROCm support **only as a `+rocm10.0` wheel on
  GitHub Releases** (not PyPI, and there is no official Docker image or OCI
  artifact anywhere; verified 2026-12-22 against the releases API, ghcr.io and
  Docker Hub).
- The ROCm build is a release *platform* on `main`, not a branch
  (`.github/release-platforms.json` → `linux-x86_64-rocm-10_0`).
- Upstream `docs/rocm.md` requires a ROCm **10.0** runtime providing
  `libamdhip64.so.7`, `libhipblas.so.3`, `librocblas.so.5`; ROCm 6/7 installs are
  ignored. AMD's `rocm-sdk-*` pip wheels satisfy this inside the image.
- MP4 video decoding uses **private shared FFmpeg 8.0.4 libraries bundled in the
  wheel** (`packaging/ffmpeg.py`, rpath `$ORIGIN`) — no system FFmpeg needed.

## Layout

```
.devops/muse-inference-rocm.Dockerfile   image definition (venv + ROCm sdk wheels + muse wheel)
scripts/install-muse-rocm.sh             wheel-house download + sha256 verify + venv install
scripts/build-rocm-image.sh              docker build wrapper
scripts/worker-initial-capacity-wrapper.sh  prototype worker wrapper (KV pool pre-sizing)
docker-compose.yml                       deploy-ready service, gated behind profile "deploy"
docs/ROCM-PLATFORM-NOTES.md              upstream platform matrix + gotchas (evidence)
```

## Build

```bash
./scripts/build-rocm-image.sh
# or manually:
docker build -f .devops/muse-inference-rocm.Dockerfile \
  --build-arg MUSE_VERSION=0.1.0rc7 \
  --build-arg ROCM_DEVICE_ARCHS="gfx1100 gfx942" \
  -t muse-inference-rocm:rc7 .
```

`ROCM_DEVICE_ARCHS` installs one AMD `rocm-sdk-device-<arch>` wheel package per
entry (kernels per GPU arch, ~1.6 GB each), **comma-separated** (this BuildKit
truncates space-containing ARG defaults at the first space). Default covers the
RX 7900 XTX (gfx1100) on .101. The box carries no CDNA 3 card, so the upstream-
validated MI300X/MI325X (gfx942) pack is NOT in the default; add it back with
`--build-arg ROCM_DEVICE_ARCHS=gfx1100,gfx942` when a target needs it.

Base image defaults to **Ubuntu 26.04** (python 3.14, glibc 2.43 — both above
the upstream floors of python 3.11 / glibc 2.34; upstream recommends no specific
OS). A 24.04-verified build existed earlier as `:0.1.0rc7-u2404`; that image was
removed on 2026-12-23 to free disk for the ExecuTorch source build and can be
rebuilt from this Dockerfile with `BASE_IMAGE=docker.io/library/ubuntu:24.04`.

## Run (NOT done yet — deploy gate)

The compose service exists but is behind `profiles: ["deploy"]`, so a plain
`docker compose up` cannot start it. When deployment is authorized:

```bash
docker compose --profile deploy up -d
```

The runtime also needs a one-time model pull inside the container
(`muse-inference pull glimmer`, ~19.8 GB: model + DFlash2 draft + vision encoder);
that download is runtime state, not image content. Mount a volume for it (see
compose `MUSE_INFERENCE_HOME` / cache notes in `docs/ROCM-PLATFORM-NOTES.md`).

Two deployment routes for the model artifacts (the image NEVER contains them):

1. **External mount (recommended, zero pull in the serving container).** The
   engine is path-driven: `serve --model <file-or-dir>` (cli.py), `--tokenizer DIR`,
   and config keys `dflash_draft` / `native_vision_ptn` (glimmer.py) point at
   pre-placed artifacts. Obtain them once by running `pull glimmer` in a
   throwaway container with a volume mounted (or copying from its cache), then
   mount that directory read-only into the serving container.
2. **Pull into a mounted volume.** Point the engine cache at a writable volume so
   the pull persists across container recreation. NOTE: the pull cache location
   is still unmeasured (download.py uses HF-style `scan_cache_dir`); measure it
   in the throwaway container before relying on this route.

## 128K KV prototype on a 24 GB XTX

Stock rc7 on this card has a ~32.7k-token KV ceiling (`device_memory_exhausted`).
The prototype image `muse-inference-rocm:0.1.0rc7-kvq4-init128k` combines:

- a source-built ExecuTorch worker with Q4_1 KV on **all 52 layers** (the 39
  windowed-2048 layers previously stayed FP16; see
  `benchmark/2026-12-23-muse-rocm-xtx/test3-patch/kvq4-windowed.patch`), and
- a worker wrapper that passes `--offgraph_initial_capacity=131072` so the pool
  is pre-sized instead of hitting the geometric-growth reallocation cliff.

```bash
docker run -d --name muse-rocm-smoke \
  --device /dev/kfd --device /dev/dri/renderD129 \
  -v /models:/models:ro -p 18080:8000 \
  muse-inference-rocm:0.1.0rc7-kvq4-init128k serve \
  --native-device gpu \
  --model /models/muse-glimmer-1.5-native/model.ptn \
  --host 0.0.0.0 --port 8000 \
  --config /models/muse-glimmer-1.5-native/smoke-config.toml \
  --native-dflash-stats --concurrency 1 --prefix-cache-entries 0
```

Measured: full stack starts (idle ~23.69 GB VRAM), a 129,943-token prompt
returns HTTP 200 (total 129,947; 349 s), and the V1 image task still passes.
At that length the DFlash draft's own cache cannot grow, so speculative decoding
falls back to non-DFlash for 128K requests; short contexts keep DFlash. Details,
all numbers and the simpler stock alternatives (e.g. stock + initial capacity
with `--no-dflash`, which also serves 129,943 tokens) are in
`benchmark/2026-12-23-muse-rocm-xtx/KV-CEILING-EXPERIMENTS.md`.

## Upstream references

- Engine repo: https://github.com/meta-models/muse-inference
- ROCm platform doc: https://github.com/meta-models/muse-inference/blob/main/docs/rocm.md
- Model card: https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B
