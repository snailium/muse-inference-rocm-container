# Muse-Glimmer ROCm Direct Rerun — RX 7900 XTX · `0.1.0rc7-pr27286-pr27287`

**Date:** 2026-12-25 (direct tests 06:23–06:26 UTC; preflight 06:23 UTC)
**Backend:** `ghcr.io/snailium/muse-inference-rocm-container/muse-inference-rocm:0.1.0rc7-pr27286-pr27287`, image digest `sha256:de1dfb71e77cb038029be3b55cc251d5a9bf8537d1b673b581b632859fb12b27`; existing resident container `muse-rocm-smoke` on `.101:18080` (RX 7900 XTX, gfx1100, 24560 MiB; started 2026-12-24T08:16:32Z, no restart during this run).
**Snapshot at start:** health 200; `/v1/models` `glimmer_1_5`, context 131072; model stack from the startup dump unchanged (q4_1 on 13/52 layers, ring buffers 39/52 + 5/5, DFlash2 K=15, concurrency 1, prefix cache 0, context 131072).
**Skills:** pinned copy `skill/SKILL.md` sha256 `ce213d7a612e11efee81f44e89658a91490738a1783a5979be11cfe3238762b1` (backend-test-suite 2.3.0); `thinking_preflight.py` sha256 `50a49196e1e50def9fb2d35805ea19836407c6140688b9ff46ace7c32af0bb87`.
**Prompts:** extracted at runtime from this run's `skill/SKILL.md` via `prompt_source.py` (8/8 prompts). Images verified before use: V1 `ed583e569d46…`, V2 `42172d37792d…`, V3 `f5b03befd044…` (same hashes as the suite table).
**Run type:** direct tasks only — T1, T2, V1, V2, V3. No agent/harness tasks were run; A1–A3 are not part of this rerun.

## Thinking-control preflight (new Step 0c)

`thinking-preflight.json` (in this directory) probed the live backend before any test request:

- baseline (no thinking field, template default `xhigh`): signal **144** reasoning tokens (`reasoning_tokens`; two baselines, max used);
- `chat_template_kwargs: {"enable_thinking": false}`: HTTP 200, signal **110** → **`false` effective = false** (accepted, silently ignored);
- top-level `enable_thinking: false`: HTTP 200, signal **110** → **effective = false**;
- `reasoning_effort: "none"`: HTTP 400; `reasoning_effort: "off"`: HTTP 400;
- `reasoning_effort: "low"`: HTTP 200, signal **20** → **effective = true, SELECTED**;
- `chat_template_kwargs.reasoning_effort: "low"`: HTTP 200, signal 20 → effective = true (not selected because top-level `reasoning_effort_low` has priority).

Selection: `reasoning_effort_low`, `true_off: false`, semantics **"lowest supported reasoning effort (no true off mode)"**; request fields `{"reasoning_effort": "low"}`. Muse's allowed values are `low`/`medium`/`high`/`xhigh`, default `xhigh`; `enable_thinking` is not supported.

**Sampling:** inherited from the backend as deployed. Direct requests carried only `max_tokens: 32768` plus the preflight-selected `reasoning_effort: "low"` (T1/T2 also `stream: true` as transport). No temperature/top-p/top-k/penalty was set, and **no `chat_template_kwargs` / `enable_thinking` was sent**.

## Results Summary

| Task | Status | prompt_tok | prefill tok/s | TTFT s | completion_tok | decode tok/s | accept % (K=15) | Notes |
|---|---|---|---|---|---|---|---|---|
| T1 | **PASS** | 180 | 596.03 | 0.302 | 3,142† | 61.84 | 18.66 (2,315 / 12,405) | `finish_reason=stop`; cleaned HTML 7,313 chars (raw content 7,325 chars, reasoning 512 chars); parses/balanced, `<html>/<head>/<body>`, ends `</html>`; content begins 3.178 s; wall 51.108 s |
| T2 | **PASS** | 171 | 557.00 | 0.307 | 3,732† | 128.85 | 46.95 (3,268 / 6,960) | `finish_reason=stop`; cleaned SVG 9,958 chars (raw content 9,969 chars, reasoning 184 chars); well-formed XML, single `<svg>` root, `viewBox`, ends `</svg>`; content begins 1.108 s; wall 29.271 s |
| V1 | **PASS** | 1,176 | N/A — non-stream (Step 6) | N/A — non-stream | 518 (usage) | N/A — non-stream | 23.10 (402 / 1,740) | 莉拉 / LV 700 / 「千律」LV6 / 达成XR2激活 / 850% / `[Lv.5防御力减少](8秒)` / 400% / 防御力减少75% / 沉默 — all ground-truth items present; wall 9.638 s |
| V2 | **FAIL** | 1,143 | N/A — non-stream (Step 6) | N/A — non-stream | 1,079 (usage) | N/A — non-stream | 13.28 (719 / 5,415) | 15/21 labels exact; misreads FCH→“PCH”, USB2_LAN→“USB2.1 LAN”, USB31A→“USB2.0A”, USB32A→“USB3.0A”; F_PANEL missing, F_AUDIO→“J_AUDIO”; extras CPU socket/MCU/L22/X2/J22; wall 24.645 s |
| V3 | **FAIL** | 1,220 | N/A — non-stream (Step 6) | N/A — non-stream | 705 (usage) | N/A — non-stream | 10.39 (430 / 4,140) | read **265/70R16** and **115S**; truth is **255/70R18** and **118S**; brand unreadable, M+S and three-peak snowflake correct; decoys not echoed; wall 19.916 s |

**3 / 5 PASS.** Footnotes:

- † Streaming T1/T2 responses carry no `usage`. `completion_tok` is the server's DFlash `accepted + verifies` count: T1 `2,315 + 827 = 3,142`; T2 `3,268 + 464 = 3,732`. Tokenizing the generated reasoning+content with the image's Glimmer tokenizer gives 3,132 / 3,722 text tokens (the remaining tokens are framing controls; see `tokenizer_counts.txt`). Prompt tokens (180 / 171) are exact `usage.prompt_tokens` from same-prompt `max_tokens: 1` non-stream diagnostics run after the tests (sessions 130–131, zero speculative tokens). Prefill = prompt_tokens / TTFT; decode = completion_tokens / (wall − TTFT).
- V1–V3 follow skill Step 6 (non-stream): prompt/completion/reasoning tokens are exact response `usage`; TTFT/prefill/decode are not observable in non-stream mode.
- Acceptance percentages and K=15 are from the server's `speculative stats` lines: sessions **125 (T1), 126 (T2), 127 (V1), 128 (V2), 129 (V3)**. Every line satisfies `proposed = 15 × verifies`.

## Comparison with the 2026-12-24 run on the same image

The 2026-12-24 run used the old suite protocol (`chat_template_kwargs: {"enable_thinking": false}`, silently ignored by Muse), so every request ran at the template default **xhigh**. This rerun uses the Step 0c-selected **`reasoning_effort: "low"`**.

| Task | Old (xhigh/no-op control) | New (`reasoning_effort: low`) | Result change |
|---|---|---|---|
| T1 | FAIL, 270.535 s, content 0 chars, 68,750 reasoning chars, finish length | **PASS**, 51.108 s, HTML 7,325 content chars, 512 reasoning chars, finish stop | **FAIL → PASS**, 5.3× faster |
| T2 | PASS, 126.551 s, content 11,443 chars, 10,187 completion tok | **PASS**, 29.271 s, content 9,969 chars, 3,732 completion tok | pass, 4.3× faster |
| V1 | PASS, 29.426 s, content 408 chars, completion 1,839 | **PASS**, 9.638 s, content 498 chars, completion 518 | pass, 3.1× faster |
| V2 | FAIL, 81.953 s, 14 exact + U65 tentative, completion 4,646 | **FAIL**, 24.645 s, 15 exact, completion 1,079 | fail, 3.3× faster |
| V3 | FAIL, 95.070 s, content 453 chars, completion 4,976 | **FAIL**, 19.916 s, content 725 chars, completion 705 | fail, 4.8× faster |

The corrected protocol converts T1 from a 270 s zero-content reasoning-loop failure to a 51 s structurally valid HTML pass. T2 and V1 remain passes and run 3–4× faster. V2 and V3 remain model vision-reading failures: V2 now gets 15/21 labels exactly but still misreads six; V3 reads 265/70R16 and 115S instead of 255/70R18 and 118S. No backend errors caused any of these rows.

## Stability

- `muse-rocm-smoke`: `RestartCount=0`, `OOMKilled=false`, status `running`, image ID `sha256:de1dfb71e77cb038029be3b55cc251d5a9bf8537d1b673b581b632859fb12b27`; health 200 after the run; `/v1/models` context 131072.
- Full container log scan: **0** `capacity_error`, `device_memory_exhausted`, OOM, SIGSEGV, device-lost, traceback, HTTP 500 or `growing K/V` lines. The only notable messages are the known harmless startup tokenizer regex warning and the startup `initial_capacity=-1` config line.
- VRAM after the run (card2): used **22,391,865,344 B** / total **25,753,026,560 B**, free **3,361,161,216 B (3.13 GiB)**.
- Backend was the same long-running container (no restart); sessions 119–124 were the preflight probes, 125–129 the five test requests, 130–131 the prompt-accounting diagnostics.

## Verdict

**T1/T2 direct protocol: FIXED / 3 of 5 direct tasks PASS.** Using the preflight-selected `reasoning_effort: "low"` makes T1 pass and cuts latency by 3.1–5.3× across all five direct tasks. V1 passes; **V2 and V3 remain FAIL due to model vision-reading errors**, not capacity or transport. The three agent tasks (A1–A3) were not rerun in this direct-only rerun.

For promotion decisions, this is a protocol correction/rerun on the same existing image, not a new image build; no `:latest` tag was touched. The direct-task evidence now supports the conclusion that the earlier T1 failure was the unsupported `enable_thinking` control/default `xhigh`, not a capacity or serving defect.

## Artifacts (this directory)

- `thinking-preflight.json`, `thinking-preflight.stdout.txt` — Step 0c selection evidence
- `t1_request.json`, `t1_raw.jsonl`, `t1_result.json`, `t1_metrics.json`, `t1_output.html`
- `t2_request.json`, `t2_raw.jsonl`, `t2_result.json`, `t2_metrics.json`, `t2_output.svg`
- `v1_request.json`, `v1_result.json`, `v1_metrics.json`, and likewise `v2_*`, `v3_*`
- `diag_t1_prompt.json`, `diag_t2_prompt.json`, `tokenizer_counts.txt`
- `run_direct_stream.py`, `run_vision.py`, `prompts.json`, `skill/` (pinned skill + extractor + preflight)
- `backend_logs_full.log` — container log including startup, preflight, sessions 125–129 and diagnostics
- `REPORT.md` — this report
