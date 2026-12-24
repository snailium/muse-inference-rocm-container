# ROCm platform notes (evidence, checked 2026-12-22)

## Distribution shape

- `git ls-remote --heads` on meta-models/muse-inference: branches are `main` plus
  four personal feature branches — **no rocm branch**. ROCm is a release platform:
  `.github/release-platforms.json` entry `linux-x86_64-rocm-10_0` (self-hosted
  runner, `rocm_wheel.yml`, local version `rocm10.0`).
- GitHub Releases assets (v0.1.0rc7): wheels only — macosx arm64, manylinux
  x86_64, manylinux x86_64 `+rocm10.0` — plus SHA256SUMS. **No container/OCI
  artifacts.**
- No Dockerfile / container reference anywhere in the tree (README, docs,
  workflows grep for docker|ghcr|oci|container: zero hits).
- ghcr.io `meta-models/muse-inference`: DENIED (repo absent); Docker Hub
  `meta-models/muse-inference`: "object not found". **No official image.**
- Upstream recommends **no specific OS**: docs/rocm.md and README only state
  x86-64 Linux with glibc 2.34+ and Python 3.11+ (README's `uv venv --python 3.12`
  is an example, not a floor). This project verified both Ubuntu 24.04 (py 3.12,
  glibc 2.39) and 26.04 (py 3.14.4, glibc 2.43) end-to-end through the build
  gates; 26.04 is the default.

## Runtime requirements (upstream docs/rocm.md)

- x86-64 Linux, glibc 2.34+, AMD driver, **ROCm 10.0** runtime providing
  `libamdhip64.so.7`, `libhipblas.so.3`, `librocblas.so.5`. ROCm 6/7 or
  versionless installs are ignored by `serve`.
- Runtime lookup order: AMD ROCm packages installed for the same Python
  (incl. user site) → `$ROCM_PATH/lib` → `/opt/rocm/lib`. The venv pip install of
  AMD's `rocm-sdk-core` / `rocm-sdk-libraries` / `rocm-sdk-device-<arch>` wheels
  satisfies slot 1; this is the container's self-containment strategy.
- AMD wheel index: https://stable.repo.amd.com/rocm/whl-next/ (device pack
  ~1.6 GB for gfx942). Index quirks verified 2026-12-22: package pages
  301-redirect to `/rocm/<product>/whl-next/<pkg>/` (curl needs `-L`); linux
  wheels are named `*-linux_x86_64.whl` (not manylinux). **Correction
  (2026-12-23):** the earlier note that 10.0.0 was win_amd64-only came from a
  truncated page listing; `rocm-sdk-core`, `rocm-sdk-libraries`,
  `rocm-sdk-devel` and `rocm` **10.0.0 are all available for Linux x86-64 and
  were used to build the patched worker from source**. This project pins
  `ROCM_SDK_VERSION=10.2.0` for the runtime core/libraries/device packs while the
  muse wheel stays `+rocm10.0`, and the install script gates on the presence of
  `libamdhip64.so.7`, `libhipblas.so.3`, `librocblas.so.5` inside the venv so an
  ABI mismatch fails the build loudly instead of letting serve() fall back
  silently.

## GPU support matrix (upstream claims)

- Validated: AMD Instinct MI300X (gfx942).
- User-reported working: Ryzen AI Max+ 395 / Radeon 8060S (Strix Halo gfx1151,
  not CI-covered).
- **Untested GPU code shipped**: gfx908, gfx90a, gfx950, gfx1010–1012,
  gfx1030–1036, gfx1100–1103, gfx1150, gfx1152, gfx1200, gfx1201.
- The homelab RX 7900 XTX is **gfx1100** → untested target. Docs name
  `rocm-sdk-device-gfx1100` for it. First GPU run must use `--native-device gpu`
  so a silent CPU fallback is impossible.

## Video path

- The engine ships a dedicated Glimmer video decoder
  (`examples/models/muse-glimmer/runtime/engine/muse_glimmer_video_ffmpeg.cpp`)
  linked against **private FFmpeg 8.0.4 shared libraries built at wheel-build
  time** (`packaging/ffmpeg.py`, rpath `$ORIGIN`, h264/mov only). No system
  FFmpeg is required in the image.
- Client API: `video_part()` emits an OpenAI-style `video_url` part; the engine
  decodes and samples frames internally. This is the "official complement" that
  llama.cpp's Glimmer route lacks (see GAMESHEET method note 10).

## Model artifacts (runtime, not image)

- `muse-inference pull glimmer` downloads ~19.8 GB: `model.ptn` (native-int4),
  DFlash2 draft `dflash2.ptn`, `vision/vision.ptn`. Defaults: Q4_1 KV cache,
  131,072-token context; 1,048,576-token context experimental.
- Mount a volume for the cache (compose maps
  `/mnt/models/muse-inference:/root/.cache/muse-inference`; adjust to the engine's
  actual cache dir once verified at first run).
- The engine is path-driven, so artifacts can also be mounted instead of pulled
  (code refs in muse-inference main, checked 2026-12-23): `serve --model` takes a
  local `.pte`/`.ptn` file or a directory (cli.py), `--tokenizer DIR` overrides the
  tokenizer folder (cli.py), and the DFlash draft / vision encoder resolve from
  config keys `dflash_draft` / `native_vision_ptn` (glimmer.py). The pull cache
  location itself is still unmeasured: download.py resolves snapshots via
  HF-style `scan_cache_dir`, so measure the landing dir in a throwaway
  container-with-volume before relying on route 2.

## KV cache ceiling on 24 GB (measured 2026-12-23)

Full write-up and evidence: `benchmark/2026-12-23-muse-rocm-xtx/KV-CEILING-EXPERIMENTS.md`.

- Stock rc7 full stack (vision + DFlash + `--native-kv-storage q4_1`, concurrency
  1) stops at **32,768 rows** with `device_memory_exhausted`. `--prefix-cache-entries 0`
  does not move this ceiling.
- Reason (pinned ExecuTorch `3c0b0e2a`): the batching path (`GgmlCellCache`) gives
  every layer flat rows (the 39 windowed-2048 layers are not ringed), and only
  the 13 full-attention layers are Q4_1 → 44,096 B/token. Growth doubles and
  reallocates while the old storage is still alive, with headroom = compute
  buffer peak + 512 MiB.
- Worker-only `--offgraph_initial_capacity=131072` (wrapper script) pre-sizes the
  pool. With vision and **`--no-dflash`**, the stock engine served a 129,943-token
  prompt (200 in 349 s). With DFlash on, the full stack fails at startup
  (persistent draft allocation OOM); DFlash + no vision starts and served a
  40,153-token prompt.
- Engine patch (prototype): make the 39 windowed layers Q4_1 too
  (`backend_factory.cpp`: `layer_storage.assign(geometry->layers.size(), *kv_storage)`).
  KV drops to 16,640 B/token. Alone this raises the ceiling only to ~65,536 rows
  (growth transient). Combined with `--offgraph_initial_capacity=131072`, the
  full stack (vision + DFlash loaded) serves a 129,943-token prompt (200 in 349 s)
  and passes the V1 vision check. Caveat: at 130K the DFlash draft's own cache
  cannot grow (`NativeDFlashDrafter: observe failed`), so speculation falls back
  to 0 proposed tokens; short contexts still use DFlash normally.
- Resulting prototype images: `muse-inference-rocm:0.1.0rc7-kvq4` (patched payload) and
  `muse-inference-rocm:0.1.0rc7-kvq4-init128k` (patched payload + wrapper).
- **Resolved in `:latest` (2026-12-24, ExecuTorch PR #27286 + PR #27287):**
  - https://github.com/pytorch/executorch/pull/27286 (`patches/pr27286-swa-ring-cell-cache.patch`):
    single-session SWA ring buffers in `CellCache` for both base (39/52 layers,
    FP16, 4096 rows) and DFlash2 (5/5 layers, FP16, 4096 rows ≈ 80 MiB;
    `dflash2.ptn` also declares `get_windows: [2048]*5`), `used_end()` fix, and
    draft KV config propagation.
  - https://github.com/pytorch/executorch/pull/27287 (`patches/pr27287-kv-conditional-host-stage.patch`):
    conditional host-staged KV pool growth fallback (`plan_kv_growth`) triggered
    only when direct device-to-device doubling cannot fit within `free - headroom`.
  - Combined image `muse-inference-rocm:0.1.0rc7-pr27286-pr27287` / `:latest`
    (no `--offgraph_initial_capacity` wrapper): startup 12.3 s, idle 21.51 GB
    used / **4.24 GB free**, 128K 3-needle NIAH (`129,077` / `129,284`) **203.65 s**
    with **3/3 PASS**, Vision PASS (4.74 s), DFlash2 active at 128K
    (`proposed 750 accepted 157 verifies 50`), and **3.30 GB VRAM free** after
    129.3K + Vision + DFlash2.
