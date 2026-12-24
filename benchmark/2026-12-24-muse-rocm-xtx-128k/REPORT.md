# Muse-Glimmer ROCm Test Report — RX 7900 XTX · `0.1.0rc7-pr27286-pr27287`

**Date:** 2026-12-24 (run window **08:16–10:20 UTC**) · **Host:** home-ai `.101` · **Card:** AMD Radeon RX 7900 XTX (gfx1100, **24560 MiB**), backend container scoped to `/dev/kfd` + `/dev/dri/renderD129`.
**Backend:** `ghcr.io/snailium/muse-inference-rocm-container/muse-inference-rocm:0.1.0rc7-pr27286-pr27287`, pulled fresh by digest and served as container `muse-rocm-smoke` on port 18080.
**Image digest:** `sha256:de1dfb71e77cb038029be3b55cc251d5a9bf8537d1b673b581b632859fb12b27` (local image ID is also `de1dfb71e77c`).
**Base / patches:** `muse-inference-rocm:0.1.0rc7` + ExecuTorch `3c0b0e2a0cee5d5915c3f3c3ab3261b74d01d574` + PR #27286 + PR #27287 (`patches/` in the repo; both PRs are open upstream and not merged).
**Harness:** `ghcr.io/snailium/dsh-container/dsh@sha256:1be7c92ca4c39920e2fced4fbaab700e5497c0861dacaca93fe7bea3e7a73c44` (fresh pull of `:latest`, dsh **0.3.0-rc.4**), fresh `DSH_HOME`, route declared in the home-level `cordis.patch.yml`.
**Skill sha256:** `8af83da14abfa1408204e2eff762470c8dba0e8e4c5dae5893ee1656d1546a53`; prompts extracted at run time via `assets/prompt_source.py` (8/8 markers).
**Model:** `Muse-Glimmer-1.5-30B-ExecuTorch` native-int4 `model.ptn` (HF snapshot `e290bb1556dce9ffc4d90b19ee819ea3b5ad89f9`), `dflash2.ptn` draft and `vision.ptn` mounted from `/models` (not in the image).
**KV:** `q4_1` on **13/52** full-attention layers; **39/52** base layers and **5/5** draft layers use 4096-row FP16 ring buffers; `--prefix-cache-entries 0`; `--concurrency 1` (ring mode is single-session; do not raise concurrency).
**Spec decode:** DFlash2 active throughout, **K = 15** (`dflash_n_draft: 15`); every stats line satisfied `proposed ≈ 15 × verifies` (exact 15.0). Concurrency 1, prefix cache 0, no `--offgraph_initial_capacity` wrapper.
**Sampling:** inherited from the backend as deployed; direct requests sent only the two permitted fields — `chat_template_kwargs: {"enable_thinking": false}` and `max_tokens: 32768` (T1/T2 add `stream: true` only as transport; V1–V3 are non-stream per skill Step 6). No temperature/top-p/top-k/etc. was set.
**Config read back from the server's startup dump** (this engine has no `/props`): `context: 131072`, `concurrency: 1`, `prefix_cache_entries: 0`, `dflash: true`, `dflash_n_draft: 15`, `native_device: gpu`, `native_kv_storage: q4_1`, `native_dflash_stats: true`, `native_vision_ptn: /models/muse-glimmer-1.5-native/vision.ptn`, `default_max_tokens: 16384`, `reasoning_efforts: [low, medium, high, xhigh]`. Startup log confirms `q4_1 KV on 13 of 52 layers (full attention)`, `39 of 52 cell-cache layers use ring buffers (4096 rows)`, `5 of 5 cell-cache layers use ring buffers (4096 rows)`.
**Trim auto-tune:** **ON** (`DSH_TRIM_AUTO_TUNE=1`); smoke logged `auto compaction tune: Retuned compaction-basic …`; persisted profile row has `headroomTokens: 9831` = `(131072 − 16384) − floor(0.8 × 131072)` and `thresholdRatio: 0.8` (effective trigger **80 %** of window, vs stock 37.5 %). Persisted rows copied as `headless_lc.cordis.patch.yml` and `test-home.cordis.patch.yml`.
**Prompt-accounting diagnostics:** T1/T2 streams carry no usage; their prompt token counts (180 / 171) were read from a same-prompt `max_tokens: 1` non-stream diagnostic after the suite (sessions 97–98, 0 speculative tokens). See footnotes for completion-token derivation.

## Backend-compatibility findings (context for the rows)

1. **`enable_thinking: false` is a no-op.** The glimmer chat template controls reasoning via `reasoning_strength` (default high); its effort list is `low, medium, high, xhigh` — there is no "off". Every generation carries a reasoning channel. T1's failure is the visible consequence: the model reasoned until the 32,768-token cap and never started HTML.
2. **Streaming responses carry no `usage` chunk** (T1/T2 were streamed for TTFT). V1–V3 are non-stream and do return exact `usage`.
3. **Vision works and no longer hits the KV wall.** V1–V3 all returned `finish_reason: stop` in 29–95 s; V2/V3 failures are content-quality (reading) failures, not capacity/transport errors. The stock image had failed V3 at the ~32.7k KV wall; with ring buffers and 128K it completes.
4. **Agent tasks now pass end-to-end.** On the stock `0.1.0rc7` image A1–A3 failed at the 32.7k KV wall; on this image all three completed, with 21–40 requests over 25–39.5 minutes per task.
5. **T1 cap bookkeeping:** the server's draft stats for T1 report `accepted 28,614 + verifies 4,166 = 32,780`, while `finish_reason=length` at `max_tokens=32768`; decoded reasoning text tokenizes to 32,766 tokens (68,750 chars). No content token was emitted.
6. **No capacity/OOM errors.** The backend served 98 request sessions over the run with 0 `capacity_error`, 0 `device_memory_exhausted`, 0 `growing K/V`, no OOM kill/restart, and no SIGSEGV/device-lost line.

## Results Summary

| Task | Status | prompt_tok | prefill tok/s | TTFT s | completion_tok | decode tok/s | accept % (K=15) | Notes |
|---|---|---|---|---|---|---|---|---|
| T1 | **FAIL** | 180 | N/A — first token not timestamped | N/A — first token not timestamped | 32,780† | N/A — no per-token timing | 45.79 (28,614 / 62,490) | `finish_reason=length`, **content empty**; 68,750 chars / 32,766 tokens of reasoning loop; HTML never started; thinking-off no-op (F1) |
| T2 | **PASS** | 171 | 560.66 | 0.305 | 10,187‡ | 80.69 | 27.11 (8,177 / 30,165) | SVG well-formed, single `<svg>` root, `viewBox`, ends `</svg>`, finish stop; content 11,443 chars after 17,259 reasoning chars; first content at 102.214 s; wall 126.551 s |
| A1 | **PASS** | 1,338,583 | 715.94 | 1,869.68 Σ (25 req; median 82.89, max 224.96) | 24,941 | 50.08 | 12.92 (16,994 / 131,535) | 15 concrete findings (4 high, 1 medium-high, 4 medium, 1 low-medium, 5 low), each with risk/reason/fix; final report delivered (14,995 chars); spot-checks matched source; 39.5 min wall |
| A2 | **PASS** | 1,407,271 | 736.78 | 1,910.02 Σ (21 req; median 96.42, max 154.39) | 19,423 | 70.86 | 27.04 (16,150 / 59,730) | JSON valid; host facts gathered and match; OS image Debian 12 + host kernel; full JSON 42,049 B + 5.9 KB final JSON; 37.4 min wall |
| A3 | **PASS** | 1,359,638 | 818.18 | 1,661.79 Σ (40 req; median 34.24, max 95.19) | 13,818 | 83.20 | 27.80 (11,677 / 42,000) | **275.8 cm** through 2026-12-23, unit/source/method and CSV shown; 8 future days blank; independently re-summed to 275.8 cm; 30.5 min wall |
| V1 | **PASS** | 1,176 | N/A — non-stream (Step 6) | N/A — non-stream | 1,839 | N/A — non-stream | 21.79 (1,409 / 6,465) | 莉拉 / LV 700 / 必杀技 千律 LV6 / XR2 激活 / 850% / [Lv.5防御力减少](8秒) / 400% / 减防75% / 沉默 all present; wall 29.426 s |
| V2 | **FAIL** | 1,143 | N/A — non-stream (Step 6) | N/A — non-stream | 4,646 | N/A — non-stream | 17.78 (3,380 / 19,005) | 14 exact labels + U65 only tentative (15/21 present); misreads FCH→PCH, USB2_LAN→USB2.1 LAN, USB31A→USB2A, USB32A→USB2B; F_PANEL/F_AUDIO missed; extras MCU/L22/X2/J22/CPU socket; wall 81.953 s |
| V3 | **FAIL** | 1,220 | N/A — non-stream (Step 6) | N/A — non-stream | 4,976 | N/A — non-stream | 15.98 (3,512 / 21,975) | read **265/70R18** and **110T** (truth **255/70R18**, **118S**); brand unreadable, M+S and 3PMSF correct; decoys not echoed; wall 95.070 s |

**5 / 8 PASS.**

**Metric footnotes**
- Agent rows aggregate every request in the task: prompt/completion tokens are Σ `usage.inputTokens/outputTokens` from the dsh session; TTFT is Σ per-request TTFT (`step/start` → first stream chunk), prefill = Σ input tokens / Σ TTFT; decode = Σ output tokens / (last stream chunk − first stream chunk); accept % is Σ accepted / Σ proposed from the backend stats lines in the task's time window.
- † T1 completion count is the server's DFlash accepted + verifies (28,614 + 4,166 = 32,780); the stream had no usage and the response stopped at the 32,768-token cap. T1's runner did not record first-token time (runner v1 measured first content token, which never arrived), so TTFT/prefill/decode are N/A.
- ‡ T2 completion count is tokenizer-derived: decoded reasoning+content tokenizes to 10,178 tokens; all V1–V3 non-stream responses show `usage.completion_tokens = tokenized text + 9` (1,839/1,830, 4,646/4,637, 4,976/4,967), giving 10,187; server stats are 10,188 (in V1–V3 stats = usage + 1).
- V1–V3 follow skill Step 6's non-stream form; token counts are exact response `usage`, while TTFT/prefill/decode are not observable without a per-token stream (N/A).
- Direct-task acceptance denominators: T1 session 3, T2 session 4, V1/V2/V3 sessions 94/95/96. Agent sessions: A1 5–30, A2 31–52, A3 53–93. All K=15.

**A1 review coverage (observation — reported, never gating):**

```
files touched / inventory : 21 / 27  (78 %)
read calls               : 16 distinct files, plus 5 more read through bash cat
                           (.github/workflows/ci.yml, .github/workflows/release.yml,
                            scripts/mqtt2ha_sqlite2yaml.py, .gitignore, .dockerignore)
missed                   : bridge_test.go, fakeclient_test.go, uniqueid_test.go,
                           yamlstore_test.go, go.sum, LICENSE
notable                  : all 9 production Go files + README + Dockerfile + go.mod +
                           config.example.yaml + 3 of 7 test files read; the other 4 test
                           files and LICENSE/go.sum were not read. Scope choice, not scored.
```

## Per-task evidence

### T1 — FAIL (HTML never produced)

The request reached the server and ran to the generation cap: `finish_reason=length`, response content empty, 68,750 chars of reasoning. The reasoning is a degenerate counting loop (repeating "In Africa/In Americas, 1001…1024" lines) — see `t1_result.json`. The HTML grader therefore has no document to parse. This is not a KV failure: `device_memory_exhausted` never appeared and the backend stayed healthy. The suite protocol cannot turn thinking off on this template (finding 1).

### T2 — PASS

`t2_output.svg` (12,200 B) parses as XML, has a single `<svg>` root, `viewBox`, and ends with `</svg>`; `finish_reason=stop`. Assistant content arrived at 102.214 s after 17,259 chars of reasoning; completion 10,187 tokens.

### A1 — PASS

Final answer is in `a1_final.md` (14,995 chars). It reports 15 issues across 4 high / 1 medium-high / 4 medium / 1 low-medium / 5 low, with file:line, reason and concrete fix. Spot-checks against the cloned repository confirmed finding #1 (`valueTemplateFor` interpolates an unvalidated MQTT field name into Jinja), #3 (`main.go` falls back to `DefaultConfig()` on config errors) and #12 (`Store.UpdateEntity` SQL omits `component`); the report also lists verified-safe areas (parameterized SQL, html/template, etc.). No fabricated finding was observed. A1 noted it could not run `go test -race`/`govulncheck` because the toolchain was unavailable; that limitation is stated in its report.

### A2 — PASS

`a2_result.json` is the compact JSON returned in the final answer; the complete 42,049-byte collector output is `evidence/a2/host_info.json` plus `evidence/a2/collect_host_info.py`. Values gathered with shell tools match the host: AMD Ryzen 7 5700X (8 cores / 16 threads), 65,177,120,768 B RAM, kernel `7.0.0-48-generic`, ASUS Pro WS X570-ACE, NVMe 465.76 GiB + 476.94 GiB, root filesystem overlay (93 % used). The OS string is the container image's Debian 12 (bookworm), as the skill expects, while the kernel is the host's. Container status is correct (`/.dockerenv` present, overlay root). **GPU note:** the generic A2 grading table expects "GPU absent"; this task asks for the *host's* configuration, and the container can see host PCI devices through `/sys/bus/pci`. The agent reported both GPUs from their PCI IDs (8086:e223 Arc Pro B70, 1002:744c RX 7900 XTX), cross-checked the names via web sources, and explicitly recorded `/dev/dri_present: false`, `/dev/nvidia_present: false` and "Host GPUs visible via /sys/bus/pci, but not passed into this container." The identifiers and names were gathered, not invented — PASS with this explicit caveat.

### A3 — PASS

Final answer is in `a3_final.md`. It gives **275.8 cm** for 2025-11-01 → 2026-12-23 (426 calendar days requested; 418 valid + 8 future blank days for 2026-12-24..31), using ECCC daily CSV data for station **OTTAWA MACDONALD-CARTIER INTL**, Climate ID **6106001**, and the **`Total Snow (cm)`** column (not snow-on-ground). Monthly subtotals and two source URLs are shown; the scripts and both raw CSVs are archived under `evidence/a3/`. Re-summing those CSVs independently reproduced 275.8 cm with 418 valid days and 8 blank days. The agent correctly states that the full 2026-12-31 total cannot yet be known because the final 8 days are unobserved.

### V1–V3 — V1 PASS; V2/V3 FAIL

- **V1 PASS:** the response matches every ground-truth item (莉拉, LV 700, 必杀技「千律」LV6, 达成XR2阶级时激活, 850%伤害, `[Lv.5防御力减少](8秒)`, 正面直线400%伤害, 防御力减少75%, 沉默 / 目标将无法使用技能). Extra UI text it mentions (EP etc.) does not contradict the ground truth.
- **V2 FAIL:** 14 ground-truth labels identified exactly, U65 only as “U6x … 疑似 U65”; misses/misreads: FCH→“PCH”, USB2_LAN→“USB2.1 LAN”, USB31A→“USB2A”, USB32A→“USB2B”, F_PANEL and F_AUDIO missing. It also lists extra items not in the 21-label ground truth (CPU socket, MCU, L22, X2, J22). The task requires the labels to match; this does not.
- **V3 FAIL:** read the size as **265/70R18** and the load/speed as **110T**, against the ground truth **255/70R18 / 118S**. It did not echo the prompt's decoys (245/60R17, 104T, All-Terran), and correctly said the brand is unreadable, M+S and the three-peak snowflake are visible. Two key readings are still wrong, so FAIL.

## Stability

- `muse-rocm-smoke`: created fresh at 08:16:32 UTC from the GHCR digest; after the run `RestartCount=0`, `OOMKilled=false`, status `running`, health `{"status":"ok"}`, `/v1/models` reports `glimmer_1_5` with `context_length=131072`.
- Host sibling `strata-b70-sycl`: `RestartCount=0`, `OOMKilled=false`, status `running`; its GPU (B70) was not touched.
- Log scan over the full run: **98 request sessions, 0** `capacity_error`, `device_memory_exhausted`, `growing K/V`, OOM-kill, SIGSEGV, device-lost or Python traceback lines. The only `error` match is the harmless startup `re2.cc` tokenizer-regex warning; there is no inference error.
- VRAM on card2 after the suite: used **22,391,693,312 B** / total **25,753,026,560 B**, free **3,361,333,248 B (3.13 GiB)**; idle after load (health time) was 4.24 GiB free. No allocation failure at any point.
- Host disk: 32 GB free (93 % used); no images/containers removed except replacing the prior smoke container with the fresh-digest one.

## Verdict

**Backend health: healthy — PASS on capacity, stability and all three agent tasks; 5/8 tasks PASS.** The two PRs deliver what they claim on the full 24 GB stack: full model + vision + DFlash2 at `--concurrency 1` serves 128K context without `growing K/V` or host-staged fallback messages, and all A1–A3 agent workloads completed.

The remaining failures are not capacity or infrastructure failures:
- **T1** still fails because `enable_thinking: false` is a no-op in this engine's chat template; the model burns all 32,768 tokens in a reasoning loop and emits no HTML. Fixing real thinking-off (or adapting the task protocol) is what would change T1.
- **V2/V3** now complete cleanly (the old image could not finish V3) but the model misreads PCB labels and tyre sidewall text. Better vision handling/model capability or prompt-only constraints (not part of this backend) would be needed.

**Promotion recommendation:** the candidate is **ready for the owner's `:latest` promotion decision** — the 128K KV fix and backend stability are verified; the remaining failures are model/template behavior, not memory or backend crashes. I did **not** change the remote `:latest` tag. Open items for the owner: decide on promotion, and flip the GHCR package visibility to public (the new package was created private by the PAT push; anonymous pull returned 401; authenticated pull works).

## Artifacts (this directory)

- `REPORT.md`, `metrics_summary.json`, `*_metrics.json`
- `t1_result.json`, `t1_output.html` (empty, as generated), `t1_raw.jsonl`; `t2_result.json`, `t2_output.svg`, `t2_raw.jsonl`
- `a1_final.md`, `a2_final.md`, `a2_result.json`, `a3_final.md`; `a1_run.log`, `a2_run.log`, `a3_run.log`, `smoke.log`
- `sessions/a1|a2|a3/session.jsonl` and `session.jsonl.zstd` (byte-exact `.zstd` + decompressed)
- `backend_logs_full.log` — complete `docker logs -t muse-rocm-smoke 2>&1` with all DFlash stats lines
- `v1_result.json`, `v2_result.json`, `v3_result.json`, `diag_t1_prompt.json`, `diag_t2_prompt.json`
- `evidence/a2/` (`host_info.json`, `collect_host_info.py`), `evidence/a3/` (`calculate_yow_snowfall.py`, `bulk_2025.csv`, `bulk_2026.csv`)
- `skill/SKILL.md`, `prompts.json`, `run_stream.py`, `run_v.py`, `test-home.cordis.patch.yml`, `headless_lc.cordis.patch.yml`

Reproduction container command (image by digest; model mount read-only):

```bash
docker run -d --name muse-rocm-smoke \
  --device /dev/kfd --device /dev/dri/renderD129 \
  -v /models:/models:ro -p 18080:8000 \
  ghcr.io/snailium/muse-inference-rocm-container/muse-inference-rocm@sha256:de1dfb71e77cb038029be3b55cc251d5a9bf8537d1b673b581b632859fb12b27 \
  serve --native-device gpu \
    --model /models/muse-glimmer-1.5-native/model.ptn \
    --host 0.0.0.0 --port 8000 \
    --config /models/muse-glimmer-1.5-native/smoke-config.toml \
    --native-dflash-stats --concurrency 1 --prefix-cache-entries 0
```
