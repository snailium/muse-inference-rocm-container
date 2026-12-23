# Muse-Glimmer muse-inference ROCm Container (Community)

**Goal**: A maintained Docker image for Meta's official `muse-inference` engine
(`github.com/meta-models/muse-inference`) with the AMD ROCm 10.0 backend, so the
Glimmer 1.5 native-int4 export (including the dedicated MP4 video decoder) can run
on AMD GPUs in a container on the homelab.

**Status: BUILD-ONLY.** The image is built and kept ready; it is deliberately NOT
deployed (no `docker compose up`, no Portainer stack). See `STATUS.md`.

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
OS). The 24.04-verified build is retained as tag `:0.1.0rc7-u2404` as a fallback.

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

## Upstream references

- Engine repo: https://github.com/meta-models/muse-inference
- ROCm platform doc: https://github.com/meta-models/muse-inference/blob/main/docs/rocm.md
- Model card: https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B
