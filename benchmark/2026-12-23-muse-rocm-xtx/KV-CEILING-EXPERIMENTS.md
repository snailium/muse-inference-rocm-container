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

## Summary

| Config | Ceiling (rows) | 128K? | Notes |
|---|---|---|---|
| Stock full stack | 32,768 | no | 44,096 B/token |
| Stock + prefix-cache 0 | 32,768 | no | only removes snapshot overhead |
| Stock + initial 131072, no DFlash | 131,072 | **yes** | 5.78 GB KV; 129,943 prompt OK |
| Stock + initial 131072, no vision, DFlash | 131,072 | untested at 130K | 0.63 GB free idle |
| Patched 52/52 Q4_1, no initial knob | ~65,536 | no | 16,640 B/token; growth transient |
| Patched 52/52 Q4_1 + initial 131072 | 131,072 | **yes** | 2.18 GB KV; 129,947 total OK; DFlash draft fails at 128K |

Reproduce: use the saved patch `test3-patch/kvq4-windowed.patch`, wrapper
`scripts/worker-initial-capacity-wrapper.sh`, and build the image from a source
checkout of ExecuTorch `3c0b0e2a…` with the ROCm 10.0 devel SDK. The final image
is tagged `muse-inference-rocm:0.1.0rc7-kvq4-init128k`; container
`muse-rocm-smoke` is currently running from it on port 18080.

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
