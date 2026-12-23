# STATUS

| Item | State |
|---|---|
| Image definition | `.devops/muse-inference-rocm.Dockerfile` (ubuntu 24.04 + venv + ROCm 10.0 sdk wheels + muse rc7 rocm wheel) |
| Wheel pin | `muse_inference-0.1.0rc7+rocm10.0` from GitHub Releases tag `v0.1.0rc7`, sha256 `7f360e28…e6384b` (verified against upstream SHA256SUMS 2026-12-22) |
| Device kernels | ARG `ROCM_DEVICE_ARCHS`, default `gfx1100` only (XTX on .101); gfx942 pack dropped as dead weight (no CDNA 3 card on the box), restorable via build-arg |
| ROCm sdk wheels | pinned `10.2.0` (index has linux wheels only from 10.1.0; 10.0.0 is win-only); soname gate in install script proves `libamdhip64.so.7`/`libhipblas.so.3`/`librocblas.so.5` present |
| Base image | **Ubuntu 26.04 default** (python 3.14.4, glibc 2.43; gates passed incl. import under 3.14). 24.04-verified build kept as tag `:0.1.0rc7-u2404`. Upstream recommends no OS (floors: glibc 2.34, py 3.11) |
| ARG quirk | this BuildKit truncates space-containing ARG defaults at first space (probe-verified); `ROCM_DEVICE_ARCHS` is comma-separated for that reason |
| Build | **DONE 2026-12-22** on .101: `muse-inference-rocm:0.1.0rc7` (id 0f6c22dfba1c, 10.9 GB); soname gate passed; log `/home/gwang/mi-build.log` |
| Deploy | **NOT deployed** — compose gated behind `profiles: ["deploy"]`; no Portainer stack; container never started |
| Model pull | runtime step, not in image (~19.8 GB) |

Known upstream caveats (evidence in `docs/ROCM-PLATFORM-NOTES.md`): gfx1100 (RX 7900
XTX) is in upstream's *untested* GPU-code list (validated: MI300X gfx942; user-reported:
Strix Halo gfx1151). First GPU run after any deploy must pass `--native-device gpu`
to rule out silent CPU fallback.
