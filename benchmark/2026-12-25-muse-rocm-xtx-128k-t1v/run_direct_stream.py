#!/usr/bin/env python3
"""Fresh T1/T2 runner for this run: prompts at runtime + Step 0c thinking preflight output."""
import json, sys, time, urllib.request

name, prompt_key = sys.argv[1], sys.argv[2]
P = json.load(open("prompts.json"))
pre = json.load(open("thinking-preflight.json"))
selected = pre["selected"]
assert selected is not None, "thinking preflight has no selected control"
body = {
    "model": "glimmer_1_5",
    "messages": [{"role": "user", "content": P[prompt_key]}],
    "max_tokens": 32768,
    "stream": True,
}
body.update(selected["request_fields"])
json.dump(body, open(f"{name}_request.json", "w"), ensure_ascii=False, indent=1)
req = urllib.request.Request(
    "http://192.168.111.101:18080/v1/chat/completions",
    data=json.dumps(body).encode(),
    headers={"Content-Type": "application/json"},
)
t0 = time.time()
first_any = None
first_content = None
content, reasoning, finish, usage = [], [], None, None
lines = []
with urllib.request.urlopen(req, timeout=3600) as resp:
    for raw in resp:
        line = raw.decode(errors="replace").strip()
        if not line.startswith("data:"):
            continue
        lines.append(line)
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        d = json.loads(payload)
        ch = (d.get("choices") or [{}])[0]
        delta = ch.get("delta") or {}
        if delta.get("content") or delta.get("reasoning_content"):
            if first_any is None:
                first_any = time.time() - t0
        if delta.get("content"):
            if first_content is None:
                first_content = time.time() - t0
            content.append(delta["content"])
        if delta.get("reasoning_content"):
            reasoning.append(delta["reasoning_content"])
        if ch.get("finish_reason"):
            finish = ch["finish_reason"]
        if d.get("usage"):
            usage = d["usage"]
t1 = time.time()
open(f"{name}_raw.jsonl", "w").write("\n".join(lines))
result = {
    "choices": [{
        "message": {
            "content": "".join(content),
            "reasoning_content": "".join(reasoning),
        },
        "finish_reason": finish,
    }],
    "usage": usage,
}
json.dump(result, open(f"{name}_result.json", "w"), ensure_ascii=False)
metrics = {
    "task": name,
    "thinking_control": {
        "selected_id": selected["id"],
        "request_fields": selected["request_fields"],
        "true_off": selected["true_off"],
        "semantics": selected["semantics"],
    },
    "ttft_s": round(first_any, 3) if first_any is not None else None,
    "ttft_content_s": round(first_content, 3) if first_content is not None else None,
    "wall_s": round(t1 - t0, 3),
    "finish_reason": finish,
    "content_chars": len("".join(content)),
    "reasoning_chars": len("".join(reasoning)),
    "usage": usage,
    "raw_lines": len(lines),
    "reasoning_chunks": sum("reasoning_content" in l for l in lines),
    "content_chunks": sum('"content"' in l for l in lines),
    "error_lines": sum('"error"' in l for l in lines),
}
json.dump(metrics, open(f"{name}_metrics.json", "w"), ensure_ascii=False, indent=1)
print(name, json.dumps({k: metrics[k] for k in ("thinking_control", "ttft_s", "ttft_content_s", "wall_s", "finish_reason", "content_chars", "reasoning_chars", "usage", "raw_lines")}, ensure_ascii=False))
