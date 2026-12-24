# T1 Failure Report — Muse Glimmer 1.5 / `muse_inference` ROCm

**Date:** 2026-12-24  
**Backend under test:** `muse-inference-rocm:0.1.0rc7-pr27286-pr27287` (ExecuTorch `3c0b0e2a` + PR #27286 + PR #27287), GHCR candidate digest `sha256:de1dfb71e77cb038029be3b55cc251d5a9bf8537d1b673b581b632859fb12b27`, container `muse-rocm-smoke` on `.101:18080`, AMD RX 7900 XTX (gfx1100, 24 GB).  
**Test:** standard backend-suite T1 (direct, streaming), canonical prompt, request fields limited to `max_tokens: 32768`, `stream: true`, `chat_template_kwargs: {"enable_thinking": false}`.  
**Official suite result:** **T1 FAIL**; T2/A1/A2/A3/V1 PASS, V2/V3 FAIL (vision-reading). The failure and all evidence below are from that run.  
**Purpose of this brief:** explain the failure precisely and point to the inference/template layer for investigation/fix. A short diagnostic at the end shows T1 succeeds when `reasoning_effort: "low"` is added.

---

## TL;DR

1. The official T1 request **did not fail from KV memory, OOM, a crash, or a timeout**. The server returned HTTP 200 after 270.5 s with `finish_reason: "length"`, **empty visible content**, and 68,750 chars of private reasoning.
2. The model burned the entire 32,768-token cap in a degenerate reasoning loop: it tried to enumerate events 996–1024, filled the text with `???` placeholders (2,739 occurrences), and repeatedly restarted year lists for Africa / Americas / Europe; it never emitted visible HTML.
3. **The request's `chat_template_kwargs: {"enable_thinking": false}` is silently ignored by `muse_inference`'s Glimmer template.** The template has no `enable_thinking` variable; its reasoning control is `reasoning_effort` (`low`, `medium`, `high`, `xhigh`), and its default is **`xhigh`**. The rendered T1 prompt contains **`Reasoning strength: 512.`**.
4. The actual inference/template code shows why:
   - `muse_inference/_glimmer_chat.py:18-36` (`SelectedTemplateChat._normalize_reasoning`) looks only at `reasoning_effort`, `reasoning.effort`, `chat_template_kwargs.reasoning_effort` and `chat_template_kwargs.reasoning_strength`. Unknown kwargs (including `enable_thinking`) are passed through without validation, and the template ignores them.
   - `muse_inference/tokenizers/glimmer_1_5/chat_template.jinja:3` sets `reasoning_effort = reasoning_effort | default('xhigh', true)`; line 6 maps `low: 8, medium: 32, high: 256, xhigh: 512`; lines 208–209 append `Reasoning strength: <N>.` to the system message. `enable_thinking` occurs nowhere in the template.
   - `off` is not a valid level: a request with `reasoning_effort: "off"` returns HTTP 400 (`Expected reasoning effort low, medium, high or xhigh`).
5. **Diagnostic (not an official suite result):** the same T1 prompt with `reasoning_effort: "low"` added returns HTTP 200 in **62.655 s**, `finish_reason: stop`, 3,770 completion tokens (277 reasoning), 8,601 chars of HTML, and passes the HTML structure checks. No capacity error occurs. So the T1 failure is controlled by the reasoning default/control gap, not by an inability of the 128K stack to serve the prompt.

**Ask for inference investigation:** decide and implement how `enable_thinking: false` should be handled, whether the default effort should really be `xhigh` for this template, and why this prompt degenerates under `xhigh`. Also check the separate `max_tokens`/draft-stats accounting note (32,780 stats tokens vs the 32,768 cap) and the streaming-usage gap.

---

## 1. Environment and exact request

Container (freshly started from the GHCR digest before the suite):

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

Startup readback relevant to this run (`backend_logs_full.log`):

```
"model_id": "glimmer_1_5", "tokenizer": "tokenizers/glimmer_1_5",
"reasoning_efforts": ["low", "medium", "high", "xhigh"],
"context": 131072, "concurrency": 1, "prefix_cache_entries": 0,
"dflash": true, "dflash_n_draft": 15,
"native_device": "gpu", "native_kv_storage": "q4_1", "native_dflash_stats": true,
"native_vision_ptn": "/models/muse-glimmer-1.5-native/vision.ptn",
"default_max_tokens": 16384
```

The server reports greedy decoding (`speculative stats: ... greedy ...`), and no sampling fields were sent; the code default for a missing request temperature is `0.0` (`_vendor/llm_server/serving_chat.py:810`). Request temperature/top-p/etc. were not set by the test.

**Canonical T1 prompt** (verbatim, stored in `prompts.json`):

> 制作一个网页，列出从公元996年到公元1024年间世界上发生的大事件。请输出完整的HTML代码，用中文。

**Exact request** (saved as `t1-evidence/t1_request.json`):

```json
{
  "model": "glimmer_1_5",
  "messages": [
    {"role": "user", "content": "制作一个网页，列出从公元996年到公元1024年间世界上发生的大事件。请输出完整的HTML代码，用中文。"}
  ],
  "max_tokens": 32768,
  "stream": true,
  "chat_template_kwargs": {"enable_thinking": false}
}
```

The HTTP request was the 3rd request session after container start (sessions 1–2 were the harness smoke probes; session 3 = T1). It was sent from the control host over the backend port with `prefix-cache-entries 0` and concurrency 1; no other request was in flight.

---

## 2. Official T1 result (evidence)

### Timing and response

- HTTP **200**, `finish_reason: "length"`, **content = 0 chars**, reasoning = **68,750 chars**.
- Wall **270.535 s**; no TTFT/first-token timestamp was captured by the first runner, but the stream is complete and the server log's DFlash stats line follows the finished generation.
- Stream: **26,803** `reasoning_content` delta chunks, **0** `content` chunks, **1** `finish_reason: "length"` chunk, then `[DONE]`; **0** `usage` chunks, **0** `error` lines.
- Output files: `t1_result.json`, `t1_raw.jsonl`, `t1_metrics.json`; the reasoning is also in `t1_result.json.choices[0].message.reasoning_content`.

### DFlash stats and memory context

Server log for T1 (session 3):

```
speculative stats: session 3 greedy proposed 62490 accepted 28614 verifies 4166; totals proposed 62520 accepted 28628 verifies 4168
```

- K = 15; `62,490 = 4,166 × 15` exactly. `accepted + verifies = 28,614 + 4,166 = 32,780`.
- The tokenizer counts the 68,750-char reasoning text to **32,766 tokens**; the request cap was 32,768. (See accounting caveat in §5.)
- No `device_memory_exhausted`, `capacity_error`, `growing K/V`, OOM, SIGSEGV, or device-lost line occurred. Idle VRAM after load was 4.24 GB free; T1 was a 180-token prompt and never approached a capacity failure.

### What the reasoning text did

- The reasoning begins as a genuine attempt to plan the 996–1024 timeline in Chinese, but immediately replaces most facts with `???`.
- Counts over the 68,750-char reasoning: **3,867 non-empty lines, 727 unique lines, 2,739 occurrences of `???`**, 89 occurrences of `1024`. Later sections are repeated lists such as `- 1000: In Africa, ???`, `- 1000: In Americas, ???`, and year-by-year `- 100x: ???` sequences; `In Africa` appears 7 times, `In Americas` 7 times, `In Europe` 16 times.
- The last 600 chars are still a year/region `???` list (`- 1022: ???` is the final line); no HTML was ever started.
- The first visible output token never appeared. The finished response ends exactly at the generation cap: `finish_reason: "length"`.

Representative tail (full text in `t1_result.json`):

```
- 1014: ???
- 1015: ???
...
- 1024: ???

- 1000: In Africa, ???
- 1001: ???
...
```

The full raw stream and result are archived; there are zero content chunks, so this was not an HTML document truncated at the end.

### Same-run comparison

- **T2** (SVG task) used the same request fields and passed: 171 prompt tokens, TTFT 0.305 s, completion 10,187 tokens (17,259 chars reasoning at strength default), content 11,443 chars, `finish_reason: stop`, ~126.6 s wall.
- **A1–A3** all passed under the same backend; those agent sessions had DSH request-header `reasoningEffort: "off"` (route metadata) but the engine rejects literal `off`; in practice agent requests still reasoned and completed.
- Therefore T1's failure is prompt/effort-specific, not a global server hang or KV ceiling on this image.

---

## 3. Root-cause trace in the installed `muse_inference` package

Paths below are inside the test image under `/opt/venv/lib/python3.14/site-packages/muse_inference/`.

### 3.1 Which template/chat class serves `glimmer_1_5`

`glimmer.py:671-693` (`build_app`) routes `glimmer_1_5` (not the legacy `glimmer_1_0` tokenizer) through:

```python
from ._glimmer_chat import SelectedTemplate, SelectedTemplateChat
return serving.build_app_from_args(
    args, template_factory=SelectedTemplate, chat_factory=SelectedTemplateChat, worker_env=worker_env
)
```

`_glimmer_chat.py:11-15` (`SelectedTemplate`) intentionally selects the tokenizer's Jinja template (`chat_template=None`), i.e. `tokenizers/glimmer_1_5/chat_template.jinja`.

### 3.2 Reasoning normalization ignores `enable_thinking`

`_glimmer_chat.py:18-36`, verbatim:

```python
class SelectedTemplateChat(MuseGlimmerServingChat):
    def _normalize_reasoning(self, req):
        reasoning = req.reasoning or {}
        self._validate_reasoning_options(reasoning)
        kwargs = dict(req.chat_template_kwargs or {})
        # Accept OpenAI, OpenRouter, and direct template kwargs without allowing
        # one control to silently override another. No override: keep Jinja's default.
        controls = [v for v in (req.reasoning_effort, reasoning.get("effort"),
                                kwargs.get("reasoning_effort"), kwargs.get("reasoning_strength")) if v is not None]
        if controls:
            effort = controls[0]
            if any(value != effort for value in controls[1:]):
                raise APIError(400, "Conflicting reasoning effort controls", "invalid_request_error", "invalid_value")
            if effort not in ("low", "medium", "high", "xhigh"):
                raise APIError(400, "Expected reasoning effort low, medium, high or xhigh",
                               "invalid_request_error", "invalid_value")
            kwargs["reasoning_effort"] = effort  # Glimmer 1.5
            kwargs["reasoning_strength"] = effort  # external templates using the older keyword
        return req.model_copy(update={"reasoning": None, "reasoning_effort": None, "chat_template_kwargs": kwargs})
```

Consequences for the T1 request:

- `enable_thinking` is **not one of the four control keys** and is not checked or rejected. It remains in `chat_template_kwargs` and is passed to Jinja as an extra variable.
- With no reasoning control present, no effort is injected; the comment explicitly says "No override: keep Jinja's default."
- The allowed values contain no `off`; `enable_thinking: false` cannot turn reasoning off through this code path.
- Unknown `chat_template_kwargs` are not rejected here (only reserved template keys are checked elsewhere); `enable_thinking` silently becomes a no-op.

### 3.3 Glimmer 1.5 Jinja template defaults to `xhigh`, no `enable_thinking`

`tokenizers/glimmer_1_5/chat_template.jinja` lines 1–9 and 208–210:

```jinja
{%- set reasoning_effort = reasoning_effort | default('xhigh', true) -%}
...
{%- set reasoning_effort_map = {'low': 8, 'medium': 32, 'high': 256, 'xhigh': 512} -%}
{%- if not (reasoning_effort is string and reasoning_effort in reasoning_effort_map) -%}
    {{- raise_exception('Unsupported reasoning_effort: ' ~ reasoning_effort ~ '. Expected one of: low, medium, high, xhigh.') -}}
{%- endif -%}
...
{%- if 'reasoning strength:' not in ((ns.instructions if ns.instructions else '') | lower) -%}
    {%- set sys.parts = sys.parts + ['Reasoning strength: ' ~ reasoning_effort_map[reasoning_effort] ~ '.'] -%}
{%- endif -%}
```

- Default is `xhigh` (map value 512), not `low`.
- The string `enable_thinking` appears **zero times** in the template; an extra Jinja variable does nothing.
- When the request omits `reasoning_effort` (as T1 did), the rendered system message gets `Reasoning strength: 512.`.

### 3.4 Rendered-prompt verification

Rendering the exact T1 prompt with the image's tokenizer (`AutoTokenizer.from_pretrained(...glimmer_1_5)` / the installed `chat_template.jinja`) reproduces:

- **180 prompt tokens** — matching the server's `usage.prompt_tokens: 180` for a same-prompt `max_tokens: 1` diagnostic.
- The system block contains **`Reasoning strength: 512.`** (default xhigh). With `reasoning_effort='low'`, the same render contains **`Reasoning strength: 8.`** (also 180 tokens).
- `t1-evidence/rendered_prompt_default.txt` holds the full rendered default prompt; `rendered_prompt_low.txt` holds the low variant.

This closes the loop: official T1 + `enable_thinking:false` produces the xhigh prompt and no way to disable reasoning through that field.

### 3.5 Startup config also advertises `xhigh`

The server's own startup dump lists `reasoning_efforts: ["low","medium","high","xhigh"]`, so the template and CLI agree that `xhigh` is supported. The default effort, however, comes from the Jinja default (`xhigh`); the request did not select one.

---

## 4. Live parameter probes (same running container)

All probes use the same endpoint, non-stream, `model: glimmer_1_5`, prompt `Reply with exactly one word: OK`, `max_tokens: 1024`, and no sampling overrides. Saved under `t1-reasoning-probes/` (JSON responses + `summary.json`).

| Probe | Extra request field | HTTP | Finish | Wall s | completion tok | reasoning tok | Reasoning chars | Content |
|---|---|---|---:|---|---:|---:|---:|---:|---|
| A | `chat_template_kwargs:{"enable_thinking":false}` only (matches T1's control fields) | 200 | stop | 1.706 | 123 | 113 | 477 | `OK` |
| B | `reasoning_effort: "low"` | 200 | stop | 0.538 | 30 | 20 | 86 | `OK` |
| C | `reasoning_effort: "medium"` | 200 | stop | 1.820 | 118 | 108 | 494 | `OK` |
| D | `reasoning_effort: "high"` | 200 | stop | 3.406 | 215 | 205 | 895 | `OK` |
| E | `reasoning_effort: "xhigh"` | 200 | stop | 1.644 | 125 | 115 | 509 | `OK` |
| F | `reasoning_effort: "off"` | **400** | — | 0.002 | — | — | — | Error: `Expected reasoning effort low, medium, high or xhigh` (`invalid_value`) |
| G | `chat_template_kwargs:{"enable_thinking":false,"reasoning_effort":"low"}` | 200 | stop | 0.662 | 40 | 30 | 123 | `OK` |
| H | `chat_template_kwargs:{"enable_thinking":false,"reasoning_strength":"low"}` | 200 | stop | 0.532 | 30 | 20 | 86 | `OK` |

Notes:

- A and E both use the default/template `xhigh`; their reasoning token counts are close (113 vs 115 on this tiny prompt). On full T1 this default produced 32k tokens of looping reasoning.
- Low effort is effective via top-level `reasoning_effort`, `chat_template_kwargs.reasoning_effort`, or the older `chat_template_kwargs.reasoning_strength`.
- `enable_thinking: false` has no effect by itself (A); `off` is rejected (F). This is an API/template semantics gap, not a transient error or memory limit.

---

## 5. Diagnostic: the same T1 prompt with `reasoning_effort: "low"`

**Important:** this is an out-of-protocol diagnostic, not an official suite result. It added one field (`reasoning_effort: "low"`) beyond the suite's two permitted fields to isolate the cause.

Request fields: model `glimmer_1_5`, canonical T1 prompt, `max_tokens: 32768`, `reasoning_effort: "low"`, `chat_template_kwargs: {"enable_thinking": false}` (non-stream). Artifacts: `t1-reasoning-probes/t1_prompt_reasoning_effort_low.json` and `t1_prompt_reasoning_effort_low_output.html`.

Result:

- HTTP 200, **wall 62.655 s**, `finish_reason: "stop"`.
- Usage: prompt 180, completion **3,770** tokens, reasoning **277** tokens, total 3,950.
- Visible content: **8,601 chars** (starts with an HTML code fence; stripped document 8,589 chars).
- Mechanical T1 HTML checks: **PASS** — balanced parse, `<html>`, `<head>`, `<body>` present, ends with `</html>`, `finish_reason == stop`.
- No errors/capacity failures.

This isolates the failure to the reasoning control/default: when the same model, prompt, KV state and server serve the task at `low`, it produces a complete HTML answer about 4× faster than the degenerate `xhigh` run. The official T1 result remains FAIL because the suite's request cannot select low or a real thinking-off state on this backend.

### `max_tokens` / stats accounting note

- T1 official: draft stats `accepted + verifies = 28,614 + 4,166 = 32,780`, while `max_tokens` is 32,768, the tokenizer counts 32,766 reasoning tokens in the decoded text, and `finish_reason=length`.
- Across V1–V3 non-stream responses, `usage.completion_tokens = tokenized(response text) + 9`, and DFlash stats are `usage.completion_tokens + 1` (e.g. V1: 1409 + 431 = 1840 vs usage 1839).
- For T1 the difference between stats (32,780) and the cap (32,768) is 12; reported for Antigravity to check whether DFlash verification overshoots the token budget or whether stats counting includes extra verified tokens not counted in the request budget. This is separate from the loop itself.

---

## 6. Findings and questions for Antigravity / `muse_inference`

1. **Silent no-op for `enable_thinking` (primary compatibility issue).**
   The standard suite (and likely other OpenAI-compatible clients) sends `chat_template_kwargs: {"enable_thinking": false}` to turn thinking off. This build accepts the field, ignores it, and defaults to `xhigh`. Decide whether `muse_inference` should:
   - map `enable_thinking: false` to `low` (or whatever product wants) for Glimmer 1.5;
   - reject unsupported `chat_template_kwargs` keys instead of silently ignoring them; and/or
   - advertise/document that Glimmer 1.5 has only `low/medium/high/xhigh` and no `off`.

2. **Default reasoning effort `xhigh` is doing the opposite of "concise direct answer" on T1.**
   The Jinja default is `xhigh` (`Reasoning strength: 512`) and the server advertises all four levels. Confirm whether `xhigh` is the intended default for chat-completions requests with no `reasoning_effort`; the suite's T1/T2 protocol assumes a no-thinking mode. A server-side default or explicit client field can change this; the current default sent T1 into the 32k-token loop.

3. **T1 degenerates under `xhigh` reasoning (model/decoding behavior).**
   With `Reasoning strength: 512`, the model's private reasoning fills with `???` (2,739 occurrences) and restarts year lists; with `reasoning_effort: "low"` (`Reasoning strength: 8`) the same prompt yields a valid HTML page in 62.7 s. Investigate whether this is known model behavior at xhigh, whether the template/prompt (reasoning strength marker) is being applied as intended, and whether a reasoning budget or stop condition is appropriate. The server has no working `thinking_token_budget` (it is modeled as an unsupported output-contract field in this build; not sent by the suite).

4. **Sampling context:** the request did not override temperature; logs say `greedy`; code defaults missing temperature to 0.0. Do not attribute the loop to test-supplied sampling settings.

5. **`max_tokens` vs draft-stats accounting (secondary).**
   Check the 32,780 vs 32,768 discrepancy and DFlash stats semantics; make `max_tokens` behavior exact if verifier batches can exceed the cap.

6. **Streaming usage gap (enabling follow-up metrics).**
   Streaming chat completions emit no `usage` chunk; T1/T2 official runs have no server-reported prompt/completion token counts (we used a same-prompt `max_tokens: 1` probe for prompt tokens and tokenizer/DFlash stats for completion). Adding a final usage chunk (or documenting/using a supported stream option) would let the suite report T1/T2 metrics without diagnostics.

7. **A1–A3 context (not a T1 cause).**
   Agent tasks passed with the harness's route metadata `reasoningEffort: "off"`; since literal `off` returns 400, the adapter must omit the field (or send null), so those requests also use the template default. They nevertheless completed in 25–40 min with reasoning. This is further evidence the server only understands the explicit four-level effort control.

---

## 7. Reproduction and artifacts

Container command: see §1. Official T1 request: `t1-evidence/t1_request.json`.

```bash
# Official T1 request (stream) — exact body saved in t1-evidence/t1_request.json
curl -sN http://192.168.111.101:18080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  --data-binary @t1-evidence/t1_request.json > t1_reproduction.jsonl

# Diagnostic low-effort request (adds the field that makes T1 succeed)
curl -s http://192.168.111.101:18080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  --data-binary @t1-evidence/t1_diagnostic_low_request.json
```

Artifacts relative to this directory (`benchmark/2026-12-24-muse-rocm-xtx-128k/`):

- `T1-FAILURE-REPORT.md` — this report
- `t1-evidence/t1_request.json`, `t1_diagnostic_low_request.json` — exact request bodies
- `t1-evidence/rendered_prompt_default.txt`, `rendered_prompt_low.txt` — tokenizer-rendered prompts
- `t1_result.json`, `t1_raw.jsonl`, `t1_metrics.json` — official T1 response/stream/metrics
- `t2_result.json`, `t2_metrics.json`, `t2_output.svg` — same-run passing T2 for contrast
- `t1-reasoning-probes/summary.json` + `*.json` — parameter probes A–H
- `t1-reasoning-probes/t1_prompt_reasoning_effort_low.json` + `_output.html` — low-effort T1 diagnostic (not an official result)
- `backend_logs_full.log` — container log with startup config, request lines and DFlash stats
- `sessions/a1|a2|a3/` — agent sessions (official A1–A3 passes)
- `REPORT.md` — full 8-task report

No backend inference settings were changed for these probes; the only new input was the per-request fields shown above. The backend remains running as `muse-rocm-smoke` on `.101:18080` at the same image digest.
