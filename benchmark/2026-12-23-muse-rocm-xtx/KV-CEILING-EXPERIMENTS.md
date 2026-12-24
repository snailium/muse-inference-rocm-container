# KV cache ceiling experiments — RX 7900 XTX (gfx1100, 24 GB), 2026-12-23

Goal: determine whether the ~32.7k-token KV wall can be raised to >= 128K on the
24 GB XTX, and which lever achieves it. All runs on `.101`, container
`muse-rocm-smoke` on port 18080, model `Muse-Glimmer-1.5-30B-ExecuTorch`
native-int4 `.ptn` + `dflash2.ptn` + `vision.ptn`.

## Root cause recap (from pinned ExecuTorch 3c0b0e2a)

- `serve` uses the native batching executor → `cache::kind::kBatched` →
  `GgmlCellCache`.
- `GgmlCellCache` passes all-zero `ring_rows` (`GgmlCache.cpp:518-527`); the 39
  windowed-2048 layers grow flat like the 13 full-attention layers.
- `storage_for` keeps windowed layers FP16 (`cache.h:355-359`): only the 13
  `window==0` layers use Q4_1.
- Per token KV = 13×512×0.625 B + 39×512×2 B = **44,096 B**. Log line
  `1444990976 / 32769 = 44,096.5 B` matches.
- Growth doubles and checks `free − headroom >= new bytes`, with old storage alive
  during reallocation; `headroom = compute_buffer_peak + 512 MiB`
  (`GgmlExecutor.cpp:129,3143`). At 32,768 rows: old 1.445 GB, free 1.628 GB,
  headroom 1.046 GB; growing to 32,769 rows needs 1.445 GB new + 1.046 GB keep,
  so it is refused.

## Test 1 — `--prefix-cache-entries 0`

Command: base image `muse-inference-rocm:0.1.0rc7`, full config (`vision.ptn` +
DFlash + q4_1 + `--concurrency 1`), plus `--prefix-cache-entries 0`.

- Idle after model load: used 21,289,181,184 B, free 4,463,845,376 B.
- T1 streaming: 161.971 s, one error event:
  `capacity_error / device_memory_exhausted`.
- Server: `growing K/V storage to 32769 rows takes 1444990976 of the device's
  1629749248 free bytes, leaving less than the 1046147840 bytes it must keep`.
- **Result: wall unchanged (32,768 rows).** Prefix cache off only removes
  snapshot overhead / session-leak risk in multi-turn runs (upstream issue #94
  mitigation); it is not a ceiling lever for a single long sequence.

Evidence: `test1-prefix0/` in this directory (`t1_metrics.json`, `t1_raw.jsonl`).

## Test 2 — worker `--offgraph_initial_capacity=131072`

This is a worker gflag, not exposed by `muse-inference serve`. Wrapper:
`exec muse_glimmer_batching_worker.real --offgraph_initial_capacity=131072 "$@"`.

### 2a. Full stack (vision + DFlash)

Startup fails after the 5.78 GB pool reservation:
`ggml_backend_cuda_buffer_type_alloc_buffer: allocating 2196.04 MiB on device 0:
cudaMalloc failed: out of memory` → `NativeDFlashExecutor.cpp:423 ggml: failed to
allocate persistent tensors` → worker exited during startup.

### 2b. Vision on, DFlash off (`--no-dflash`), unpatched engine

- Startup OK; idle used 24,651,071,488 B, free 1,101,955,072 B.
- 108,483-token prompt: 200 in 257.93 s.
- **129,943-token prompt: 200 in 349.33 s** (usage: prompt 129,943, completion 4,
  total 129,947).
- `finish: length` (max_tokens=4).
- **Result: 128K context works with the stock engine if DFlash is disabled**, at
  the cost of 5.78 GB of flat KV (131,072 × 44,096 B).

### 2c. DFlash on, vision off, unpatched engine

No `--config`; `--native-kv-storage q4_1 --concurrency 1 --prefix-cache-entries 0`.
- Startup OK; idle used 25,122,701,312 B, free 630,325,248 B.
- 40,153-token prompt: 200 in 58.1 s.
- Not tested at 130K; memory headroom is only ~0.63 GB.

## Test 3 — engine patch: quantize the 39 windowed layers too

Patch (`kvq4-windowed.patch`): in
`examples/models/muse-glimmer/runtime/backend_factory.cpp` replace
`cache::full_attention_storage(*geometry, *config.kv_storage)` with
`layer_storage.assign(geometry->layers.size(), *config.kv_storage)`.
Build: pinned ExecuTorch `3c0b0e2a0cee5d5915c3f3c3ab3261b74d01d574` with
`MUSE_INFERENCE_NATIVE_BACKEND=rocm`, ROCm 10.0 devel SDK, torch 2.15.0+cpu,
`MUSE_INFERENCE_GPU_TARGETS=gfx1100`, `MUSE_INFERENCE_HOST_COMPILER=rocm-clang`,
static libzip 1.11.4, CMAKE_BUILD_PARALLEL_LEVEL=12. Build succeeded in ~4 min.

Per-token KV with 52 packed Q4_1 layers: 52×512×0.625 B = **16,640 B** (from 44,096).

### 3-alone (no initial-capacity wrapper), full stack

- Startup OK:
  `Muse Glimmer native: q4_1 KV on 52 of 52 layers (patched: windowed layers included)`
  and `ggml cache: 52 of 52 layers store packed quantized K/V`.
- Idle: used 21,276,610,560 B, free 4,476,416,000 B.
- 129,792-token prompt: failed after 116.17 s with `capacity_error`;
  `growing K/V storage to 65790 rows takes 1094778880 of the device's 1998848000
  free bytes, leaving less than the 1046147840 bytes it must keep`.
- **Result: ceiling rises from 32,768 to ~65,536 rows — still not 128K.** The
  geometric growth transient (old + new storage + headroom) is still binding.

### 3 + 2 hybrid (image `muse-inference-rocm:0.1.0rc7-kvq4-init128k`), full stack

Image construction:
- `muse-inference-rocm:0.1.0rc7-kvq4`: base image + staged `_native`/`_vendor`
  built from the patched ExecuTorch (build `sha256:aa5275c9e2c7…`).
- `muse-inference-rocm:0.1.0rc7-kvq4-init128k`: kvq4 + the worker wrapper
  (`sha256:4723a34b367d56ba7eaea4ed0d5f02d3b114a90fd589b825fd775e6064fdd920`).

Launched with full config (`vision.ptn`, DFlash, q4_1, concurrency 1,
prefix-cache-entries 0):
- Startup OK. Idle: used 23,689,900,032 B, free 2,063,126,528 B.
- PONG: `content: "PONG"`, DFlash stats session 1 proposed 75 / accepted 22 /
  verifies 5.
- 129,792-token prompt: **200, usage prompt 129,943, completion 4, total 129,947,
  wall 349.19 s, finish length**. (Pool pre-sized to 131,072 rows; no growth.)
- V1 vision check on the hybrid setup (identical worker + wrapper bits; the
  final image only bakes the wrapper at build time): PASS (莉拉, LV 700, 千律
  LV6, 减防 75%, 沉默; TTFT 36.225 s, wall 38.077 s).
- **DFlash caveat at 128K**: during the 130K request the draft's own cache could
  not grow:
  `NativeDFlashDrafter: observe failed: ggml cache: growing K/V storage to 34695
  rows takes 710553600 of the device's 1290010624 free bytes, leaving less than
  the 619452928 bytes it must keep`; its stats recorded `proposed 0`. The base
  model completed the request, but speculative decoding does not run at 128K in
  this full-stack configuration (only ~40 MB short of what the draft requested
  at first growth; freeing the vision tower would likely let it continue — not
  tested).

## Test 4 — SWA ring buffer (base) + Q4_1/pre-alloc (draft) + conditional host-staged growth

Patch (`test4-swa-dflashq4/swa-dflashq4-hoststage.patch`, 10 files, +247/−10
against ExecuTorch `3c0b0e2a0cee5d5915c3f3c3ab3261b74d01d574`):

1. **Plan 1 — DFlash draft Q4_1 KV + pre-allocation** (`DFlashDraft.{h,cpp}`,
   `NativeDFlashDrafter.{h,cpp}`, `NativeDFlashExecutor.cpp`): propagate the
   configured quantized KV storage (`q4_1`) and initial capacity to the draft's
   `GgmlCellCache` (expanding `initial_capacity` to `cells = max_session_tokens
   + block = 131088` when pre-allocating full context). Draft KV drops from
   20,480 B/token (FP16) to **6,400 B/token** (Q4_1, ~0.84 GB at 131,088 rows).
2. **Plan 2 — Base 39-layer SWA ring buffer (single-session mode)**
   (`cell_cache.{h,cpp}`, `native_executor.cpp`, `GgmlCache.cpp`,
   `GgmlExecutor.cpp`): enable ring buffers in `CellCache` when `max_seqs == 1`
   and `!dflash_block_size`, sizing each `window=2048` layer to
   `window + max(window, max_write) = 4096` rows (2048-token slack for prefill
   steps and speculative `rewind()`). Base keeps upstream
   `full_attention_storage`: 13 full-attention layers in Q4_1 (~0.55 GB at 128K),
   **39 windowed layers back at full FP16** (~163.6 MB total). Fixed
   `GgmlExecutor.cpp` `checked_offgraph_step()` to pass `used_end()` instead of
   layer 0's ringed `read_len`.
3. **Plan 4 — Conditional host-staged reallocation** (`GgmlCache.cpp`): in
   `GgmlKvPool::reserve()`, stage to host RAM, free the old GPU buffer, allocate
   the new buffer, and restore **only** when `free - headroom < target_bytes`
   (direct device-to-device growth stays the fast path whenever VRAM suffices).

Metadata note: `dflash2.ptn` also declares `get_windows: [2048, 2048, 2048, 2048, 2048]`
(`head_dim=128`, `kv_heads=8`, 5 layers). Ringing the draft itself is an
additional future lever if even more VRAM headroom is needed.

### 4a. Dynamic growth (`muse-inference-rocm:0.1.0rc7-swa-dflashq4`, NO wrapper)

Full stack (`vision.ptn` + DFlash2 + `q4_1` + `--concurrency 1 --prefix-cache-entries 0`):
- Startup OK: `q4_1 KV on 13 of 52 layers (full attention)`,
  `39 of 52 cell-cache layers use ring buffers (4096 rows)`,
  `dflash: draft KV config: storage=q4_1 initial_capacity=-1`,
  draft `5 of 5 layers store packed quantized K/V`, `2/2` constants shared.
- Idle VRAM: used **21,432,041,472 B**, free **4,320,985,088 B**.
- Short `PONG`: `200` in `0.89 s`, `content: "PONG"`, session 1
  `proposed 45 accepted 24 verifies 3` (53.3%).
- 129,917-token prompt (`max_tokens=32`): **`200` in `202.90 s`** (42% faster
  than Test 3+2's 349.19 s). Zero `capacity_error`, zero `observe failed`.
  Session 2 DFlash2 at 128K: `proposed 75 accepted 28 verifies 5` (37.3%,
  5.6 accepted/verify). Host staging did not need to trigger because direct
  growth fit with ~2.14 GB free.
- 128K streaming decode (256 tokens): `ttft=203.47 s`, `decode=4.77 s`
  (**~53.7 tok/s** at 128K!), session 5 `proposed 735 accepted 207 verifies 49`
  (4.22 accepted/verify).
- Vision check (`open-webui-demo.png`, 256 tokens): `ttft=2.46 s`, `decode=2.3 s`
  (`proposed 570 accepted 225 verifies 38`).
- Final VRAM after 128K + Vision: used **23,736,512,512 B**, free **2,016,514,048 B**.

### 4b. Pre-allocated 128K (`muse-inference-rocm:0.1.0rc7-swa-dflashq4-init128k`)

Same patched worker + `--offgraph_initial_capacity=131072` wrapper (now running
as `muse-rocm-smoke` on port 18080):
- Startup OK (~19 s): `dflash: draft KV config: storage=q4_1 initial_capacity=131072`.
  Both Base (131,072 flat / 4,096 ring) and Draft (131,088 rows Q4_1) are
  pre-allocated at startup.
- Idle VRAM: used **23,471,497,216 B**, free **2,281,529,344 B** (218 MB lower
  than Test 3+2 even with the full 128K draft cache pre-allocated and 39 base
  windowed layers in FP16).
- Short `PONG`: `200` in `0.85 s`, `content: "PONG"`, session 1
  `proposed 45 accepted 24 verifies 3`.
- Vision (`open-webui-demo.png`, `max_tokens=512`, `reasoning_effort="low"`):
  `200` in `5.41 s`, accurate 2-sentence description, session 2
  `proposed 570 accepted 213 verifies 38`.
- **128K 3-needle Needle-in-a-Haystack** (`prompt_tokens=129,077`,
  `completion_tokens=208`, `total_tokens=129,285`, `wall=208.53 s`,
  `finish=stop`):
  - `AMBER-7391` (start): **PASS**
  - `COBALT-4826` (middle): **PASS**
  - `JADE-9154` (end): **PASS**
  - DFlash2 at 128K (session 3): `proposed 690 accepted 162 verifies 46`
    (3.52 accepted/verify, zero errors).
- Final VRAM after 128K + Vision: used **23,856,877,568 B**, free **1,896,148,992 B**.

Evidence: `test4-swa-dflashq4/` (`swa-dflashq4-hoststage.patch`, `testb_server_logs.txt`).

## Test 5 — PR-ready split: Base + DFlash2 SWA ring buffers (NO Plan 4, NO wrapper)

Cleanly split into two independent patches against ExecuTorch `3c0b0e2a0cee5d5915c3f3c3ab3261b74d01d574`
(under `pr-patches/`):
- **PR #1** (`pr1-cellcache-swa-ring-dflash-kv.patch`, 10 files, +178/−10):
  single-session SWA ring buffers in `CellCache` for **both** base (39/52 layers,
  FP16, 4096 rows) and DFlash2 (5/5 layers, FP16, 4096 rows ≈ 80 MiB, allocated
  once at startup), `used_end()` fix, and `DFlashDraft` propagation of
  `max_seqs`/`full_attention_storage`/`initial_capacity`.
- **PR #2** (`pr2-ggml-kv-conditional-host-stage.patch`, 1 file, 4.7 KB):
  isolated conditional host-staged reallocation in `GgmlKvPool::reserve()` (Plan 4).
  Verified `git apply --check` clean on top of PR #1.

Built and tested **PR #1 alone** (`muse-inference-rocm:0.1.0rc7-swa-ring-both`,
no `--offgraph_initial_capacity` wrapper, no Plan 4; now running as
`muse-rocm-smoke` on port 18080):
- Startup OK (**13.5 s**): `q4_1 KV on 13 of 52 layers (full attention)`,
  `39 of 52 cell-cache layers use ring buffers (4096 rows)`,
  `5 of 5 cell-cache layers use ring buffers (4096 rows)` (draft FP16), `2/2`
  constants shared.
- Idle VRAM: used **21,511,643,136 B**, free **4,241,383,424 B**.
- Short `PONG`: `200` in `0.76 s`, `content: "PONG"`, session 1
  `proposed 45 accepted 24 verifies 3`.
- Vision (`open-webui-demo.png`, `max_tokens=512`, `reasoning_effort="low"`):
  `200` in **`4.76 s`**, accurate 2-sentence description, session 2
  `proposed 570 accepted 213 verifies 38`.
- **128K 3-needle Needle-in-a-Haystack** (`prompt_tokens=129,077`,
  `completion_tokens=207`, `total_tokens=129,284`, `wall=203.77 s`,
  `finish=stop`):
  - `AMBER-7391` (start): **PASS**
  - `COBALT-4826` (middle): **PASS**
  - `JADE-9154` (end): **PASS**
  - DFlash2 at 128K (session 3): `proposed 750 accepted 157 verifies 50`
    (zero errors, zero `observe failed`).
- Flush `OK`: `200` in `0.54 s` (`proposed 75 accepted 17 verifies 5`).
- **Final VRAM after 129.3K + Vision + DFlash2**: used **22,448,967,680 B**,
  free **3,304,058,880 B** (**3.30 GB free**, +1.41 GB over Test 4b!).

Evidence: `pr-patches/` (`pr1-cellcache-swa-ring-dflash-kv.patch`,
`pr2-ggml-kv-conditional-host-stage.patch`, `test5_server_logs.txt`).

## Summary

| Config | Ceiling (rows) | 128K? | Notes |
|---|---|---|---|
| Stock full stack | 32,768 | no | 44,096 B/token |
| Stock + prefix-cache 0 | 32,768 | no | only removes snapshot overhead |
| Stock + initial 131072, no DFlash | 131,072 | **yes** | 5.78 GB KV; 129,943 prompt OK |
| Stock + initial 131072, no vision, DFlash | 131,072 | untested at 130K | 0.63 GB free idle |
| Patched 52/52 Q4_1, no initial knob | ~65,536 | no | 16,640 B/token; growth transient |
| Patched 52/52 Q4_1 + initial 131072 | 131,072 | **yes** | 2.18 GB KV; 129,947 total OK; DFlash draft fails at 128K |
| Patched SWA ring (base FP16/Q4_1) + Draft Q4_1 + host-stage (dynamic) | 131,072 | **yes (full stack)** | **202.9 s prefill, ~53.7 tok/s decode, DFlash2 active at 128K**, 2.02 GB free after 128K+vision |
| Patched SWA ring (base FP16/Q4_1) + Draft Q4_1 + host-stage + init 131072 | 131,072 | **yes (full stack)** | **3/3 NIAH PASS at 129K, Vision PASS, DFlash2 active (3.52 acc/verify)**, 2.28 GB free idle / 1.90 GB free after 128K+vision |
| **PR #1: SWA ring (base + DFlash2, FP16), no wrapper, no Plan 4** | 131,072 | **yes (full stack)** | **13.5 s startup, 203.8 s prefill, 3/3 NIAH PASS, Vision PASS, DFlash2 active**, 4.24 GB free idle / **3.30 GB free** after 129.3K+vision |
| **`:latest` (`0.1.0rc7-pr27286-pr27287`: PR #27286 + PR #27287)** | 131,072 | **yes (full stack)** | **12.3 s startup, 203.65 s prefill, 3/3 NIAH PASS, Vision PASS (4.74 s), DFlash2 active**, 4.24 GB free idle / **3.30 GB free** after 129.3K+vision |

Upstream PRs:
- **PR #27286**: https://github.com/pytorch/executorch/pull/27286 (`patches/pr27286-swa-ring-cell-cache.patch`)
- **PR #27287**: https://github.com/pytorch/executorch/pull/27287 (`patches/pr27287-kv-conditional-host-stage.patch`)

Reproduce (`:latest`): run `scripts/build-patched-worker.sh` against an
ExecuTorch `3c0b0e2a…` checkout (applies `patches/*.patch`), then run
`SKIP_BASE=1 PAYLOAD_DIR=/path/to/mi/python/src/muse_inference ./scripts/build-rocm-image.sh`
(uses `.devops/muse-inference-rocm-patched.Dockerfile`). Container
`muse-rocm-smoke` is currently running from `muse-inference-rocm:latest` on
port 18080. (Earlier `test3-patch/kvq4-windowed.patch` +
`scripts/worker-initial-capacity-wrapper.sh` are retained as historical
prototype artifacts.)

### Build recipe (as run)

- Ubuntu 24.04 container (python 3.12, gcc 13, cmake 3.28), apt:
  `build-essential cmake git python3 python3-venv python3-pip curl ca-certificates
  zlib1g-dev patchelf binutils make ninja-build pkg-config unzip xz-utils`.
- venv: `torch==2.15.0+cpu` (PyTorch CPU wheel URL), `pyyaml`, `uv`;
  AMD wheels 10.0.0 installed from https://stable.repo.amd.com/rocm/whl-next/:
  `rocm`, `rocm-sdk-core`, `rocm-sdk-libraries`, `rocm-sdk-devel`.
  Note: `uv pip install rocm-sdk-core==10.0.0` fails entry-point validation
  (`Invalid entry point name in [console_scripts]: "amdclang++"`); installing
  that wheel with `pip --no-deps` works. `rocm-sdk init` then
  `rocm-sdk path --root` ->
  `/work/venv/lib/python3.12/site-packages/_rocm_sdk_devel`.
- `git clone` ExecuTorch at `3c0b0e2a…` with the required submodules
  (`backends/xnnpack/third-party/{FP16,FXdiv,cpuinfo,pthreadpool}`,
  `extension/llm/tokenizers` (+ nested), `kernels/optimized/third-party/eigen`,
  `third-party/{flatbuffers,flatcc,gflags,json,pocketfft}`,
  `backends/native/third-party/llama.cpp`), placed at
  `mi/third-party/executorch` with `third-party/executorch-source.json`.
- `build-libzip.sh /work/libzip` (static libzip 1.11.4) + zlib license from
  `/usr/include/zlib.h`.
- Env: `MUSE_INFERENCE_NATIVE_BACKEND=rocm`,
  `MUSE_INFERENCE_HOST_COMPILER=rocm-clang`, `ROCM_PATH`/`HIP_PATH` = root above,
  `MUSE_INFERENCE_GPU_TARGETS=gfx1100`,
  `MUSE_INFERENCE_LIBZIP_DIR=/work/libzip/lib64/cmake/libzip`,
  `MUSE_INFERENCE_LIBZIP_LICENSE=/work/libzip/share/licenses/libzip/LICENSE`,
  `MUSE_INFERENCE_ZLIB_LICENSE=/work/zlib-LICENSE.txt`, build cache under
  `/work/muse-cache`, `CMAKE_BUILD_PARALLEL_LEVEL=12`.
- Run `build_native.main(editable=True)` (editable=True is required so
  `packaging/source.py` permits the patched (dirty) ExecuTorch checkout).
  Output staged into `mi/python/src/muse_inference/{_native,_vendor}`, then
  copied into a derivative image.
- Note: the runtime image still carries the 10.2.0 `rocm-sdk-core`/`rocm-sdk-libraries`
  wheels (release line 10, same `libamdhip64.so.7` / `libhipblas.so.3` /
  `librocblas.so.5` sonames); the worker built against the 10.0 toolchain runs
  on them.
