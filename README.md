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

## 128K full-stack image on a 24 GB XTX (`:latest`)

Stock rc7 on this card has a ~32.7k-token KV ceiling (`device_memory_exhausted`).
The current image `muse-inference-rocm:latest` (`0.1.0rc7-pr27286-pr27287`)
overlays a source-built ExecuTorch `3c0b0e2a` worker with two upstream PRs:

- **`patches/pr27286-swa-ring-cell-cache.patch`**
  (https://github.com/pytorch/executorch/pull/27286): single-session SWA ring
  buffers in `CellCache` for **both** base (39/52 layers, FP16, 4096 rows) and
  DFlash2 (5/5 layers, FP16, 4096 rows ≈ 80 MiB), `used_end()` fix, and draft KV
  config propagation.
- **`patches/pr27287-kv-conditional-host-stage.patch`**
  (https://github.com/pytorch/executorch/pull/27287): conditional host-staged KV
  pool growth fallback (`plan_kv_growth`) triggered only when direct
  device-to-device doubling does not fit within `free - headroom`.

No `--offgraph_initial_capacity` wrapper is required. Rebuild from source with
`scripts/build-patched-worker.sh` followed by
`SKIP_BASE=1 PAYLOAD_DIR=/path/to/mi/python/src/muse_inference ./scripts/build-rocm-image.sh`.

```bash
docker run -d --name muse-rocm-smoke \
  --device /dev/kfd --device /dev/dri/renderD129 \
  -v /models:/models:ro -p 18080:8000 \
  muse-inference-rocm:latest serve \
  --native-device gpu \
  --model /models/muse-glimmer-1.5-native/model.ptn \
  --host 0.0.0.0 --port 8000 \
  --config /models/muse-glimmer-1.5-native/smoke-config.toml \
  --native-dflash-stats --concurrency 1 --prefix-cache-entries 0
```

Measured on RX 7900 XTX 24 GiB (`--concurrency 1 --prefix-cache-entries 0`,
`--native-kv-storage q4_1`): startup **12.3 s** (idle 21.51 GB used / **4.24 GB
free**), Vision (`open-webui-demo.png`) **4.74 s** PASS, 128K 3-needle NIAH
(`129,077` prompt / `129,284` total) **203.65 s** with **3/3 PASS**, DFlash2
active at 128K (`proposed 750 accepted 157 verifies 50`, zero errors), and
**3.30 GB VRAM free** after 129.3K + Vision + DFlash2. Full experiment history
(including earlier `kvq4-init128k` prototype runs) is in
`benchmark/2026-12-23-muse-rocm-xtx/KV-CEILING-EXPERIMENTS.md`.

**Full backend test suite (2026-12-24): 5/8 PASS.** T2, A1–A3 and V1 pass; T1 still
fails because this engine's chat template has no real thinking-off (`enable_thinking`
is a no-op, so the model's reasoning fills the 32,768-token cap before HTML); V2/V3
are vision-reading misses, not capacity. No capacity/OOM/restart errors across 98
requests; full report and evidence in
`benchmark/2026-12-24-muse-rocm-xtx-128k/REPORT.md`. The candidate tag is pushed to
GHCR (`ghcr.io/snailium/muse-inference-rocm-container/muse-inference-rocm:0.1.0rc7-pr27286-pr27287`);
remote `:latest` promotion awaits owner decision.

**Direct rerun with the corrected thinking control (2026-12-25): 3/5 direct tasks PASS.** The suite's new thinking preflight selected `reasoning_effort: "low"` (Muse supports `low`/`medium`/`high`/`xhigh`, default `xhigh`, no off; `enable_thinking` is ignored). T1 now PASS (51.1 s, valid 7,313-char HTML; previously 270.5 s with empty content), T2 PASS (29.3 s), V1 PASS (9.6 s); V2/V3 remain FAIL on vision reading (15/21 PCB labels; tyre read as 265/70R16 115S vs 255/70R18 118S). 0 errors/restarts, 3.13 GiB VRAM free after the run. Report and evidence: `benchmark/2026-12-25-muse-rocm-xtx-128k-t1v/REPORT.md`. A1–A3 were not rerun in this direct-only check.

## API notes: reasoning control

- **Use `reasoning_effort`.** Per upstream `meta-models/muse-inference` docs
  (`README.md`, `tokenizers/glimmer_1_5/README.md`) and the
  `Muse-Glimmer-1.5-30B` model card, control reasoning depth via the top-level
  `"reasoning_effort"` request field (or
  `chat_template_kwargs: {"reasoning_effort": "..."}`), with allowed values
  `"low"`, `"medium"`, `"high"`, or `"xhigh"` (default: `"xhigh"`).
- **`enable_thinking` is not supported.**
  `chat_template_kwargs: {"enable_thinking": false}` is not documented or
  supported by `muse-inference` or the Glimmer 1.5 chat template and is
  silently ignored (leaving the default `"xhigh"` active). There is no
  thinking-off mode (`"off"` / `"none"` returns HTTP 400); use
  `"reasoning_effort": "low"` for minimal thinking.

```json
{
  "model": "glimmer_1_5",
  "messages": [{"role": "user", "content": "Say hello."}],
  "max_tokens": 500,
  "reasoning_effort": "low"
}
```

## Upstream references

- Engine repo: https://github.com/meta-models/muse-inference
- ROCm platform doc: https://github.com/meta-models/muse-inference/blob/main/docs/rocm.md
- Model card: https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B
