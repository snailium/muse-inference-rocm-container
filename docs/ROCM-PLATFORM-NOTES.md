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
  gates; 26.04 is the default. Note the README's ROCm section tells users to
  download **10.0.0** rocm-sdk wheels, but the AMD index carries linux wheels
  only from 10.1.0 — upstream's own instruction is stale against its index.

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
  wheels are named `*-linux_x86_64.whl` (not manylinux); **10.0.0 has win_amd64
  only — linux wheels start at 10.1.0**. This project pins `ROCM_SDK_VERSION=10.2.0`
  for core/libraries/device packs while the muse wheel stays `+rocm10.0`, and the
  install script gates on the presence of `libamdhip64.so.7`, `libhipblas.so.3`,
  `librocblas.so.5` inside the venv so an ABI mismatch fails the build loudly
  instead of letting serve() fall back silently.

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
