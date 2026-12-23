# STATUS

| Item | State |
|---|---|
| Image definition | `.devops/muse-inference-rocm.Dockerfile` (ubuntu 24.04 + venv + ROCm 10.0 sdk wheels + muse rc7 rocm wheel) |
| Wheel pin | `muse_inference-0.1.0rc7+rocm10.0` from GitHub Releases tag `v0.1.0rc7`, sha256 `7f360e28…e6384b` (verified against upstream SHA256SUMS 2026-12-22) |
| Device kernels | ARG `ROCM_DEVICE_ARCHS`, default `gfx1100` only (XTX on .101); gfx942 pack dropped as dead weight (no CDNA 3 card on the box), restorable via build-arg |
| ROCm sdk wheels | runtime pinned `10.2.0` (10.0.0/10.1.0/10.2.0 all have Linux wheels; corrected 2026-12-23 — the earlier win-only claim came from a truncated index page); soname gate in install script proves `libamdhip64.so.7`/`libhipblas.so.3`/`librocblas.so.5` present. Source build used `rocm-sdk-{core,libraries,devel}==10.0.0` |
| Base image | **Ubuntu 26.04 default** (python 3.14.4, glibc 2.43; gates passed incl. import under 3.14). Upstream recommends no OS (floors: glibc 2.34, py 3.11). The `:0.1.0rc7-u2404` fallback image was removed 2026-12-23 to free disk for the ExecuTorch source build; rebuildable from `.devops/muse-inference-rocm.Dockerfile` with `BASE_IMAGE=docker.io/library/ubuntu:24.04` |
| ARG quirk | this BuildKit truncates space-containing ARG defaults at first space (probe-verified); `ROCM_DEVICE_ARCHS` is comma-separated for that reason |
| Build | **DONE** on .101: `muse-inference-rocm:0.1.0rc7` (slim gfx1100 build, 6.13 GB; soname gate passed). Prototype images built 2026-12-23 from source: `muse-inference-rocm:0.1.0rc7-kvq4` and `muse-inference-rocm:0.1.0rc7-kvq4-init128k` |
| Deploy | **No compose/Portainer deployment** (compose service still gated behind `profiles: ["deploy"]`). Standalone test container `muse-rocm-smoke` runs on .101 port 18080 (currently from `:0.1.0rc7-kvq4-init128k`) |
| Model pull | runtime step, not in image (~19.8 GB) |

## Smoke test (2026-12-23, XTX / gfx1100)

| Item | Result |
|---|---|
| Container | `muse-rocm-smoke` on .101, host port **18080** -> 8000, `--device /dev/kfd --device /dev/dri/renderD129` (XTX), `/models:/models:ro` |
| Model | `.ptn` pulled via `HF_HOME=/models/hf-cache` (repo `meta-models/Muse-Glimmer-1.5-30B-ExecuTorch`, native-int4, 3 files); flat symlink dir `/models/muse-glimmer-1.5-native/`; `serve --model .../model.ptn` picks up sibling `dflash2.ptn` via DFLASH_DRAFTS fallback, zero config |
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

Full battery (T1/T2 + A1-A3 + V1-V3) run 2026-12-23 on XTX/gfx1100: see
`benchmark/2026-12-23-muse-rocm-xtx/REPORT.md`. Headline: not promotable as agent backend on 24 GB
(KV ceiling ~32.7k rows vs harness baseline prompt); viable as single-shot endpoint (T2/V1 pass).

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
- Current container: `muse-rocm-smoke` from `muse-inference-rocm:0.1.0rc7-kvq4-init128k`,
  full config (`smoke-config.toml` + `--native-kv-storage q4_1` in config,
  `--concurrency 1 --prefix-cache-entries 0`), port 18080, idle ~23.69 GB used
  (131,072-row pool preallocated).
