# STATUS

| Item | State |
|---|---|
| Image definition | `.devops/muse-inference-rocm.Dockerfile` (ubuntu 24.04 + venv + ROCm 10.0 sdk wheels + muse rc7 rocm wheel) |
| Wheel pin | `muse_inference-0.1.0rc7+rocm10.0` from GitHub Releases tag `v0.1.0rc7`, sha256 `7f360e28…e6384b` (verified against upstream SHA256SUMS 2026-12-22) |
| Device kernels | ARG `ROCM_DEVICE_ARCHS`, default `gfx1100` only (XTX on .101); gfx942 pack dropped as dead weight (no CDNA 3 card on the box), restorable via build-arg |
| ROCm sdk wheels | runtime pinned `10.2.0` (10.0.0/10.1.0/10.2.0 all have Linux wheels; corrected 2026-12-23 — the earlier win-only claim came from a truncated index page); soname gate in install script proves `libamdhip64.so.7`/`libhipblas.so.3`/`librocblas.so.5` present. Source build used `rocm-sdk-{core,libraries,devel}==10.0.0` |
| Base image | **Ubuntu 26.04 default** (python 3.14.4, glibc 2.43; gates passed incl. import under 3.14). Upstream recommends no OS (floors: glibc 2.34, py 3.11). The `:0.1.0rc7-u2404` fallback image was removed 2026-12-23 to free disk for the ExecuTorch source build; rebuildable from `.devops/muse-inference-rocm.Dockerfile` with `BASE_IMAGE=docker.io/library/ubuntu:24.04` |
| ARG quirk | this BuildKit truncates space-containing ARG defaults at first space (probe-verified); `ROCM_DEVICE_ARCHS` is comma-separated for that reason |
| Build | **DONE** on .101: `muse-inference-rocm:0.1.0rc7` (slim gfx1100 base, 6.13 GB); patched images built from ExecuTorch `3c0b0e2a` + PR #27286 + PR #27287: `muse-inference-rocm:0.1.0rc7-pr27286-pr27287` (6.22 GB, GHCR candidate `sha256:de1dfb71…`); current local **`:latest`** is **`muse-inference-rocm:0.1.0rc7-pr27286-pr27287-video`** (`5543a2c80062`, 6.25 GB) adding Native MP4/H.264 video (FFmpeg 8.0.4), `--video-fps` / `--max-video-pixels`, and per-request dynamic `fps`. Remote `:latest` and the `-video` tag are not pushed yet (owner decision) |
| Deploy | **No compose/Portainer deployment** (compose service still gated behind `profiles: ["deploy"]`). Standalone test container `muse-rocm-smoke` runs on .101 port 18080 from **`muse-inference-rocm:latest`** |
| Model pull | runtime step, not in image (~19.8 GB) |

## Smoke test (2026-12-23, XTX / gfx1100)

| Item | Result |
|---|---|
| Container | `muse-rocm-smoke` on .101, host port **18080** -> 8000, `--device /dev/kfd --device /dev/dri/renderD129` (XTX), `/models:/models:ro` |
| Model | Flat real files in `/models/muse-glimmer-1.5-native/` (from `meta-models/Muse-Glimmer-1.5-30B-ExecuTorch` native-int4: `model.ptn` 15.68 GB, `dflash2.ptn` 2.31 GB, `vision.ptn` 1.80 GB; the HF download cache was migrated and removed 2026-12-26); `serve --model .../model.ptn` picks up sibling `dflash2.ptn` via DFLASH_DRAFTS fallback, zero config |
| Engine init | "AMD Radeon RX 7900 XTX, gfx1100, VRAM 24560 MiB"; ROCm backend from venv sdk wheels (`libggml-hip.so`); dflash draft shares 2/2 constants |
| VRAM | 19.1 GB used by the model (baseline 36 MB) — on-GPU confirmed, no CPU fallback |
| Auth | **no API key required** on this build (launch.py's `muse-inference` literal is for its bundled clients, not the server) |
| Chat smoke | `content: 'PONG'`, `finish: stop`, 34 completion tokens (23 reasoning), wall 0.44 s; `reasoning_effort: "low"` recommended for terse replies — with small max_tokens the reasoning budget eats the answer |
| Port note | host 18080 was free; **18090 belongs to `strata-b70-sycl`** (its auth error masqueraded as a muse auth failure during first bring-up) |

Known upstream caveats (evidence in `docs/ROCM-PLATFORM-NOTES.md`): gfx1100 (RX 7900
XTX) is in upstream's *untested* GPU-code list (validated: MI300X gfx942; user-reported:
Strix Halo gfx1151). First GPU run after any deploy must pass `--native-device gpu`
to rule out silent CPU fallback.

## Backend test suite

Full battery (T1/T2 + A1-A3 + V1-V3) run 2026-12-23 on stock XTX/gfx1100: see
`benchmark/2026-12-23-muse-rocm-xtx/REPORT.md`. Headline: not promotable as agent backend on 24 GB
(KV ceiling ~32.7k rows vs harness baseline prompt); viable as single-shot endpoint (T2/V1 pass).

Full battery **rerun 2026-12-24** on patched `0.1.0rc7-pr27286-pr27287` (image digest
`sha256:de1dfb71…`, harness `sha256:1be7c92c…`, fresh home): see
`benchmark/2026-12-24-muse-rocm-xtx-128k/REPORT.md` and GitHub issue
https://github.com/snailium/muse-inference-rocm-container/issues/1. Headline: **5/8 PASS** —
T2, A1, A2, A3 and V1 pass; T1 fails because `enable_thinking:false` is a no-op and the
model's reasoning loop fills the 32,768-token cap; V2/V3 fail on vision reading (wrong PCB
labels / tyre size). 0 capacity/OOM/restart errors across 98 requests; A1-A3 all complete
with `--concurrency 1`; 3.13 GiB VRAM free after the suite (4.24 GiB idle after load).

Direct-task rerun **2026-12-25** after the suite's thinking-control preflight: `reasoning_effort: "low"`
was selected (Muse has `low`/`medium`/`high`/`xhigh`, default `xhigh`, no off; `enable_thinking` is
ignored). Report: `benchmark/2026-12-25-muse-rocm-xtx-128k-t1v/REPORT.md`. Headline: **T1 PASS**
(51.1 s, valid HTML), **T2 PASS** (29.3 s), **V1 PASS** (9.6 s); **V2/V3 still FAIL** (vision
reading: 15/21 PCB labels; tyre 265/70R16 115S vs 255/70R18 118S). 0 capacity/OOM/restart errors;
3.13 GiB VRAM free after the run. A1–A3 were not rerun.

## KV ceiling experiments (2026-12-23)

See `benchmark/2026-12-23-muse-rocm-xtx/KV-CEILING-EXPERIMENTS.md`. Summary:

- Test 1 `--prefix-cache-entries 0`: ceiling unchanged at 32,768 rows.
- Test 2 `--offgraph_initial_capacity=131072` wrapper: with **no DFlash** + vision,
  a 129,943-token prompt succeeded on the stock engine; full stack (vision +
  DFlash) fails startup; DFlash + no vision starts and served 40,153 tokens.
- Test 3 prototype patch (all 52 layers Q4_1 instead of only 13): alone ceiling
  ~65,536 rows; **combined with test 2** the full stack served a 129,943-token
  prompt (200, total 129,947) and passed the V1 vision check. At 130K the DFlash
  draft cache cannot grow (speculation falls back to 0 proposals); short contexts
  keep DFlash.
- Current image/container: `muse-rocm-smoke` from **`muse-inference-rocm:latest`** (`0.1.0rc7-pr27286-pr27287`, patches in `patches/`),
  full config (`smoke-config.toml`, `--native-kv-storage q4_1`, `--concurrency 1 --prefix-cache-entries 0`, no `--offgraph_initial_capacity` wrapper), port 18080.

## Upstream PRs / patches merged into `:latest` (2026-12-25)

- **PR #27286** (`patches/pr27286-swa-ring-cell-cache.patch`): https://github.com/pytorch/executorch/pull/27286 — single-session SWA ring buffers in `CellCache` (base 39/52 + DFlash2 5/5 layers in FP16, 4096 rows) + draft KV config propagation.
- **PR #27287** (`patches/pr27287-kv-conditional-host-stage.patch`): https://github.com/pytorch/executorch/pull/27287 — conditional host-staged KV pool growth fallback (`plan_kv_growth`).
- **Native MP4 video + `--video-fps` + per-request `fps`** (`patches/z-rocm-native-video-and-fps.patch` + `patches/muse-inference-rocm-video-and-fps.patch`): private shared FFmpeg 8.0.4 H.264/MP4 decoder + `vision_video_encoder` export (`scripts/export-native-vision-video.sh`) + multi-span `NativeVisionBridge` + server `--video-fps` / `--max-video-pixels` + per-request `video_url.fps` / `part.fps` override (`(0, 120]`, HTTP 400 on invalid).
- **Live GPU check (2026-12-25, XTX / `muse-rocm-smoke:18080`, `vision-video.ptn`):**
  - Export parity: `0.000000e+00` against `vision_tower.py` and HF `pixel_shuffle`; `program.safetensors` identical `1,802,768,832` bytes (100% deduplicated).
  - Idle VRAM: `21.30 GB used / 4.45 GB free`.
  - Still image (`open-webui-demo.png`): 4.23 s PASS; real 4 s MP4 (`demo_clip.mp4`, 2 fps): 3.79 s (`463` prompt tokens) PASS.
  - Zero-restart per-request `fps` test on `flash_30fps.mp4` (0.13 s red `"GOAL 77"` flash at `0.233–0.333 s`): default `2.0` fps missed flash (`317` tokens, 3.83 s); `part.fps=15` detected `"GOAL 77"` (`1,253` tokens, 6.33 s); `video_url.fps=30` detected `"GOAL 77"` at `approx. 0.2s to 0.35s` (`2,333` tokens, 10.85 s); invalid `0` / `200` / `true` / both returned HTTP 400.
- Rebuild scripts: `scripts/export-native-vision-video.sh`, `scripts/build-patched-worker.sh`, and `scripts/build-rocm-image.sh` (`.devops/muse-inference-rocm-patched.Dockerfile`).

## TODO

- [x] 把 DFlash2 的 5 个 `window=2048` 层（`head_dim=128`, `kv_heads=8`）也做成 SWA 环形缓存（已合入 `pytorch/executorch#27286` 并打包进 `muse-inference-rocm:latest`）
