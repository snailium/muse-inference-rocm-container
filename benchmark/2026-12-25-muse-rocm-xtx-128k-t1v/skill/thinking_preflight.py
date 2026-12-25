#!/usr/bin/env python3
"""Probe which request field actually limits thinking on an OpenAI-compatible backend.

The probe must establish EFFECT, not just HTTP 200: some servers accept an unknown
thinking control and silently ignore it (Muse Glimmer 1.5 ignores
chat_template_kwargs.enable_thinking).  It sends a tiny non-stream prompt, compares
a baseline (no thinking field) with candidate controls, and writes a JSON verdict
that test scripts and the dsh harness route should be built from.

Stdlib only.  Exit codes: 0 = a control was selected (or none is needed),
2 = no effective control found (do not run a thinking-limited suite blindly).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

PROMPT = "Reply with exactly one word: OK"

# Ordered by preference: true-off mechanisms first, then lowest-effort mechanisms.
# Harness recipes are for dsh (pi-ai openai-completions); see backend-test-suite.
CANDIDATES = [
    {
        "id": "chat_template_kwargs.enable_thinking_false",
        "fields": {"chat_template_kwargs": {"enable_thinking": False}},
        "mechanism": "chat_template_kwargs.enable_thinking",
        "true_off": True,
        "semantics": "true off via chat_template_kwargs",
        "harness": {
            "compat": {"thinkingFormat": "qwen-chat-template"},
            "reasoningEfforts": {"off": None, "high": "high"},
            "agentDefaultReasoningEffort": None,
        },
    },
    {
        "id": "enable_thinking_false_top_level",
        "fields": {"enable_thinking": False},
        "mechanism": "enable_thinking (top-level)",
        "true_off": True,
        "semantics": "true off via top-level enable_thinking",
        "harness": {
            "compat": {"thinkingFormat": "qwen"},
            "reasoningEfforts": {"off": None, "high": "high"},
            "agentDefaultReasoningEffort": None,
        },
    },
    {
        "id": "reasoning_effort_none",
        "fields": {"reasoning_effort": "none"},
        "mechanism": "reasoning_effort",
        "true_off": True,
        "semantics": "true off via reasoning_effort=none",
        "harness": {
            "compat": {"thinkingFormat": "openai", "supportsReasoningEffort": True},
            "reasoningEfforts": {"off": "none", "high": "high"},
            "agentDefaultReasoningEffort": None,
        },
    },
    {
        "id": "reasoning_effort_off",
        "fields": {"reasoning_effort": "off"},
        "mechanism": "reasoning_effort",
        "true_off": True,
        "semantics": "true off via reasoning_effort=off",
        "harness": {
            "compat": {"thinkingFormat": "openai", "supportsReasoningEffort": True},
            "reasoningEfforts": {"off": "off", "high": "high"},
            "agentDefaultReasoningEffort": None,
        },
    },
    {
        "id": "reasoning_effort_low",
        "fields": {"reasoning_effort": "low"},
        "mechanism": "reasoning_effort",
        "true_off": False,
        "semantics": "lowest supported reasoning effort (no true off mode)",
        "harness": {
            "compat": {"thinkingFormat": "openai", "supportsReasoningEffort": True},
            "reasoningEfforts": {"low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh"},
            "agentDefaultReasoningEffort": "low",
        },
    },
    {
        "id": "chat_template_kwargs.reasoning_effort_low",
        "fields": {"chat_template_kwargs": {"reasoning_effort": "low"}},
        "mechanism": "chat_template_kwargs.reasoning_effort",
        "true_off": False,
        "semantics": "lowest supported reasoning effort via chat_template_kwargs (no true off mode)",
        "harness": None,
    },
]


def _str_content(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in value
        )
    return ""


def _post(base_url, body, api_key, timeout):
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    if api_key:
        req.add_header("Authorization", "Bearer " + api_key)
    t0 = time.time()
    status = 200
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status = response.status
            raw = response.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        raw = exc.read()
    except Exception as exc:  # connection/JSON issues are evidence, not a crash
        return {"status": None, "wall_s": round(time.time() - t0, 3), "error": repr(exc)}
    wall = round(time.time() - t0, 3)
    try:
        data = json.loads(raw.decode())
    except Exception:
        return {"status": status, "wall_s": wall, "error": "non-JSON response", "body_head": raw[:300].decode(errors="replace")}
    if status != 200 or not isinstance(data, dict) or "choices" not in data:
        return {"status": status, "wall_s": wall, "error": data}
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    usage = data.get("usage") or {}
    details = usage.get("completion_tokens_details") or {}
    reasoning_tokens = details.get("reasoning_tokens")
    reasoning_text = message.get("reasoning_content")
    if reasoning_text is None:
        reasoning_text = message.get("reasoning")
    content = _str_content(message.get("content"))
    reasoning = _str_content(reasoning_text)
    result = {
        "status": status,
        "wall_s": wall,
        "finish_reason": choice.get("finish_reason"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "reasoning_tokens": reasoning_tokens,
        "reasoning_chars": len(reasoning),
        "content_chars": len(content),
        "content_head": content[:80],
        "reasoning_head": reasoning[:120],
    }
    return result


def _signal(results):
    """Measured reasoning amount for a set of identical probe runs."""
    tokens = [r["reasoning_tokens"] for r in results if r.get("reasoning_tokens") is not None]
    chars = [r.get("reasoning_chars", 0) for r in results]
    completions = [r.get("completion_tokens") for r in results if r.get("completion_tokens") is not None]
    if tokens:
        return max(tokens), "reasoning_tokens"
    if any(chars):
        return max(chars), "reasoning_chars"
    if completions:
        return max(completions), "completion_tokens_proxy"
    return 0, "none"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="OpenAI-compatible base URL ending in /v1")
    parser.add_argument("--model", required=True, help="model id to probe")
    parser.add_argument("--api-key-env", default=None, help="env var holding a bearer token (default: none)")
    parser.add_argument("--timeout", type=float, default=300.0, help="seconds per probe request")
    parser.add_argument("--max-tokens", type=int, default=1024, help="probe max_tokens (must fit the context)")
    parser.add_argument("--out", default="thinking-preflight.json")
    parser.add_argument("--prompt", default=PROMPT)
    args = parser.parse_args()

    api_key = os.environ.get(args.api_key_env) if args.api_key_env else None
    base = {"model": args.model, "messages": [{"role": "user", "content": args.prompt}], "max_tokens": args.max_tokens, "stream": False}

    baseline = [_post(args.base_url, base, api_key, args.timeout) for _ in range(2)]
    base_signal, source = _signal(baseline)
    base_has_reasoning = any(
        (r.get("reasoning_tokens") or 0) > 0 or (r.get("reasoning_chars") or 0) > 0
        for r in baseline
    )
    # In a non-thinking model with no reasoning fields, tiny completion-token counts
    # are the normal answer, not hidden reasoning.
    no_limiter_needed = (
        all(r.get("status") == 200 and r.get("finish_reason") == "stop" for r in baseline)
        and not base_has_reasoning
        and (source != "completion_tokens_proxy" or base_signal <= 16)
    )

    probes = []
    for cand in CANDIDATES:
        body = dict(base)
        body.update(cand["fields"])
        result = _post(args.base_url, body, api_key, args.timeout)
        accepted = result.get("status") == 200
        signal = None
        effective = False
        if accepted:
            signal, signal_source = _signal([result])
            content_ok = (result.get("content_chars") or 0) > 0
            if signal_source != "none":
                if base_signal > 0:
                    effective = content_ok and signal is not None and signal <= max(0, base_signal * 0.5)
                else:
                    effective = content_ok and not base_has_reasoning
            if result.get("reasoning_tokens") is not None:
                result["signal"] = result["reasoning_tokens"]
                result["signal_source"] = "reasoning_tokens"
            elif result.get("reasoning_chars"):
                result["signal"] = result["reasoning_chars"]
                result["signal_source"] = "reasoning_chars"
            else:
                result["signal"] = result.get("completion_tokens")
                result["signal_source"] = "completion_tokens_proxy"
        probes.append({
            "id": cand["id"],
            "mechanism": cand["mechanism"],
            "true_off": cand["true_off"],
            "semantics": cand["semantics"],
            "fields": cand["fields"],
            "accepted": accepted,
            "effective": effective,
            "result": result,
        })

    selected = None
    if no_limiter_needed:
        selected = {
            "id": "none_needed",
            "mechanism": "none",
            "request_fields": {},
            "true_off": True,
            "semantics": "baseline already produces no observable reasoning; no limiter needed",
            "harness": None,
            "note": "Probe baseline was already non-reasoning; confirm against the intended model route.",
        }
    else:
        for want_true_off in (True, False):
            for cand, probe in zip(CANDIDATES, probes):
                if cand["true_off"] is want_true_off and probe["effective"]:
                    selected = {
                        "id": cand["id"],
                        "mechanism": cand["mechanism"],
                        "request_fields": cand["fields"],
                        "true_off": cand["true_off"],
                        "semantics": cand["semantics"],
                        "harness": cand["harness"],
                        "note": (
                            "Add request_fields to every direct test request."
                            + (" Glimmer/Muse has no off mode: low is the limiter; document it as lowest effort."
                               if cand["id"] == "reasoning_effort_low" else "")
                            + (" Harness recipe not derived for this variant; configure compat.chatTemplateKwargs manually."
                               if cand["harness"] is None else "")
                        ),
                    }
                    break
            if selected:
                break

    output = {
        "probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base_url": args.base_url,
        "model": args.model,
        "probe_prompt": args.prompt,
        "max_tokens": args.max_tokens,
        "baseline": baseline,
        "baseline_signal": base_signal,
        "baseline_signal_source": source,
        "baseline_has_reasoning": base_has_reasoning,
        "no_limiter_needed": no_limiter_needed,
        "probes": probes,
        "selected": selected,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(output, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    print(f"baseline: signal={base_signal} ({source}), has_reasoning={base_has_reasoning}")
    for probe in probes:
        r = probe["result"]
        print(f"  {probe['id']:<48} status={str(r.get('status')):<4} accepted={probe['accepted']!s:<5} effective={probe['effective']!s:<5} signal={r.get('signal')} finish={r.get('finish_reason')} content={r.get('content_chars')}")
    if selected:
        print("SELECTED:", json.dumps(selected, ensure_ascii=False))
        print("wrote", args.out)
        return 0
    print("NO EFFECTIVE THINKING CONTROL FOUND — stop and report the backend/protocol gap; do not run the battery with thinking on.", file=sys.stderr)
    print("wrote", args.out + " (selected=null)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
