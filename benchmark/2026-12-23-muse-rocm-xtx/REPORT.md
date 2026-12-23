# muse-inference ROCm Test Report — RX 7900 XTX · muse-inference-rocm:0.1.0rc7

Date: 2026-12-23 (run window UTC 15:14–15:50)
Host / card: home-ai `.101` / AMD Radeon RX 7900 XTX (gfx1100, 24560 MiB); backend container scoped to `/dev/kfd` + renderD129 only
Backend: `muse-inference-rocm:0.1.0rc7` (built by `muse-inference-rocm-container`, git commit of that repo = the image), container `muse-rocm-smoke`, host port 18080
Model: `Muse-Glimmer-1.5-30B-ExecuTorch` native-int4 `.ptn`; sibling `dflash2.ptn` draft (DFLASH_DRAFTS fallback); `vision.ptn` wired via `--config`
KV: **q4_1** (`[backends.native] kv_cache`, the engine's documented default; first attempt at fp16 hit the wall earlier and was redeployed before grading began)
Spec decode: DFlash on, **K = 15** (`dflash_n_draft`; verified per stats line: verifies × 15 = proposed)
Concurrency: **1** (attempts 1–2 ran 4; concurrency was not the memory-wall lever; kept 1 for determinism)
Harness: `ghcr.io/snailium/dsh-container/dsh@sha256:1be7c92ca4c39920e2fced4fbaab700e5497c0861dacaca93fe7bea3e7a73c44` (pulled fresh, dsh 0.3.0-rc.4), fresh `DSH_HOME` per run, route declared in home-level `cordis.patch.yml`
Skill sha256: `8af83da14abfa1408204e2eff762470c8dba0e8e4c5dae5893ee1656d1546a53` (prompts extracted at run time via `assets/prompt_source.py`, 8/8 markers)
Sampling: inherited from the backend as deployed; direct tasks sent only the two permitted fields (`chat_template_kwargs {"enable_thinking": false}`, `max_tokens 32768`), `stream: true` as transport
Trim auto-tune: on (`DSH_TRIM_AUTO_TUNE=1`); persisted row verified `headroomTokens: 9831` = (131072 − 16384) − floor(0.8 × 131072), `thresholdRatio: 0.8`
Backend config read back from the server's own startup dump (`native_device: gpu`, `native_kv_storage: q4_1`, `native_vision_ptn: …/vision.ptn`, `native_dflash_stats: true`, `concurrency: 1`); this engine has no `/props` — the startup `Config:` dump is the server reporting itself.

## Backend-compatibility findings (context for the rows)

1. **`enable_thinking: false` is a no-op.** The glimmer chat template controls reasoning via
   `reasoning_strength` (default `high`); the effort list is `[low, medium, high, xhigh]` — no "off".
   Every generation task carries a reasoning channel.
2. **Streaming responses carry no `usage` chunk** (zero `"usage"` lines in complete streams), so
   token-count metrics (prefill rate, decode rate) are N/A for direct calls; TTFT/wall are measured.
3. **KV ceiling ≈ 32.7k rows on this card with the full weight stack.** Engine line
   (`native_executor.cpp:1115/1245`, 18 occurrences): `growing K/V storage to 32769 rows takes
   1444990976 of the device's 1627652096 free bytes, leaving less than the 1046147840 bytes it must
   keep`. Weights = model 15.7 GB + draft 2.3 GB + vision 1.8 GB = 19.8 GB; at refusal ~1.6 GB free
   vs a ~1.0 GB engine reserve and a ~1.44 GB grow step. Reproduced at fp16 KV/conc 4, q4_1/conc 4,
   q4_1/conc 1 (deterministic wall times for T1). Same family as the xtx-backend-test VRAM cliff.
4. **With concurrency 1, a refused/stuck request holds the only slot**: subsequent requests get
   `429 Too Many Requests` in a retry loop until the hung step dies; the harness then aborts
   silently (rc 1, no error line in its own log).
5. **Tool-call protocol fragility**: A3 died on `PI_AI_ERROR: Tool 'bash' arguments violate
   'required' at /` — the atem tool parser rejected model-produced bash arguments; no research output.
6. Host port 18090 belongs to `strata-b70-sycl`; an auth error seen there during bring-up was NOT
   from this backend (see STATUS.md).

## Results Summary

| Task | Status | prompt_tok | prefill tok/s | TTFT s | completion_tok | decode tok/s | accept % (K) | Notes |
|---|---|---|---|---|---|---|---|---|
| T1 | FAIL | N/A — stream killed | N/A — no first content token | N/A | N/A | N/A | 85.5 (K=15, s1) | 21.6k–23.9k reasoning chunks then `device_memory_exhausted`; thinking-off no-op (F1) + KV ceiling (F3); HTML never started |
| T2 | PASS | N/A — no usage in stream (F2) | N/A | 97.056 | N/A | N/A | 28.0 (K=15, s3) | SVG well-formed, single root, viewBox, ends `</svg>`, finish=stop; 13.9k chars content after 15.4k reasoning chars; cleaned output `t2_svg_clean.svg` |
| A1 | FAIL | N/A — run aborted | N/A | N/A | N/A | N/A | n/a — refused steps logged proposed 0 | Backend refused the agent workload at the KV ceiling (F3/F4); 3 attempts (one contaminated by concurrent T2 → 429 loop; two idle-server); no final report produced; coverage observation N/A (no report to measure) |
| A2 | FAIL | N/A — run aborted | N/A | N/A | N/A | N/A | n/a | Agent reached a GPU summary (two GPUs named via PCI enumeration — observation: container has no /dev GPU nodes but sees /sys PCI), then `RATE_LIMIT: 429 capacity_error` (F3/F4); rc=1, JSON not delivered |
| A3 | FAIL | N/A — run aborted | N/A | N/A | N/A | N/A | n/a | `PI_AI_ERROR: Tool 'bash' arguments violate 'required'` (F5) before any research output; network-research spec loading was attempted first |
| V1 | PASS | N/A — no usage in stream (F2) | N/A | 39.318 | N/A | N/A | 21.9 (K=15, s53) | 莉拉 / LV 700 / 千律 LV6 / XR2 激活 / 850% / [Lv.5防御力减少](8秒) / 正面直线 400% / 减防75% / 沉默 — all ground-truth items matched |
| V2 | FAIL | N/A — no usage in stream (F2) | N/A | 102.305 | N/A | N/A | 16.9 (K=15, s55) | 13/21 labels exact (M2_1, M2_2, DIMM1-4, PCIE16X, CODEC, AUDIO, L21, L23, U64, U65); misreads: FCH→"PCH", USB2_LAN→"USB2.1 LAN", USB31A/USB32A→USB2.0A/USB3.0A, F_AUDIO→"J_AUDIO"; F_PANEL missed; extras MCU/L22/J22/X2 |
| V3 | FAIL | N/A — stream killed | N/A — no first content token | N/A | N/A | N/A | 26.4 (K=15, s57) | 21.7k chars reasoning then `capacity_error` (vision tokens + reasoning crossed the ceiling); no answer |

Acceptance denominators: every stats line satisfies verifies × 15 = proposed (e.g. s53: 530×15=7950 ✓).

## Stability

- `strata-b70-sycl` RestartCount = 0, OOMKilled = false after the run. **Honesty note: the pre-run
  baseline was not captured**, so "unchanged" is inferred from 0-after plus the scoped device mount;
  the other card's production containers were never touched.
- `muse-rocm-smoke`: RestartCount 0, OOMKilled false; 18 NativeExecutor refusal lines (capacity),
  no SIGSEGV / device-lost / OOM-kill; refusals are clean worker-side errors, and the stuck-slot
  429 loop self-released after each harness abort (bounded probe 200 in 0.35 s afterwards).
- Post-failure VRAM read 24,308,658,176 B of 24,560 MiB — pool not fully reclaimed ("retry later").

## Verdict

**Not promotable as an agent backend on the 24 GB XTX as deployed.** The full Glimmer stack
(model 15.7 GB + draft 2.3 GB + vision 1.8 GB) plus the engine's ~1 GB reserve leaves ~1.6 GB free;
the KV grow step (~1.44 GB at 32.7k rows) does not fit, so any workload whose context crosses ≈32.7k
rows — which the dsh harness baseline prompt plus one tool round already does — is refused, and with
concurrency 1 the refused request also blocks the slot (429 loop, silent harness abort).

**Viable as a single-shot direct/vision endpoint inside the ceiling**: T2 and V1 pass cleanly with
spec-decode acceptance 16.9–85.5% at K=15; V3 shows even single-shot vision tasks can cross the
ceiling once reasoning runs long (thinking-off unsupported, F1).

What would change the decision:
- drop the draft and/or vision tower from serving (frees ~2.3–4.1 GB → ceiling ≈ 85–125k rows), at
  the cost of spec-decode and/or vision;
- a ≥32 GB card;
- engine-side reserve/grow-step tuning (the refusal names both numbers explicitly);
- a tool-parser fix for the A3-class argument violations;
- template support for a real thinking-off, without which the suite's T-task protocol cannot be
  honored on this backend.

## Artifacts

- `t1_raw.jsonl` / `t2_raw.jsonl` / `v*_raw.jsonl` — raw streams (evidence of the error events)
- `t*_result.json`, `v*_result.json`, `*_metrics.json` — assembled results + TTFT/wall metrics
- `t2_svg_clean.svg` — T2 output with the code fence stripped
- `sessions/` — A1–A3 dsh sessions in both forms (`.jsonl.zstd` byte-exact + decompressed), secret-scanned clean
- `a1_run.log`, `a2_run.log`, `a3_run.log`, `smoke.log` — harness stdout
- `skill/SKILL.md` + `prompts.json` — pinned skill copy and run-time prompt extraction

## Addendum (2026-12-23, later same day): KV ceiling work

The results above were measured on the stock `muse-inference-rocm:0.1.0rc7` image
with the default incremental KV growth. Subsequent experiments (separate document
`KV-CEILING-EXPERIMENTS.md`) showed:

- `--prefix-cache-entries 0` does not move the 32,768-row ceiling.
- `--offgraph_initial_capacity=131072` (worker wrapper) with `--no-dflash` lets the
  stock engine serve a 129,943-token prompt; full stack + initial capacity fails
  startup.
- A prototype engine patch (Q4_1 KV on all 52 layers instead of only 13) alone
  moves the ceiling to ~65,536 rows; patch + initial capacity serves 129,943 prompt
  tokens with the full stack loaded (image `muse-inference-rocm:0.1.0rc7-kvq4-init128k`).
  At 128K the DFlash draft's own cache cannot grow, so spec decoding falls back;
  short contexts use DFlash normally.

These changed capacity, not the other backend findings (thinking-off no-op, no
usage in streams, callable tool-parser fragility). The agent tasks A1–A3 have not
been rerun on the patched image yet.
