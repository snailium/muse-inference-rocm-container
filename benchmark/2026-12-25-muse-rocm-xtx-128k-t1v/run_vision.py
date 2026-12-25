#!/usr/bin/env python3
"""Fresh V1-V3 non-stream runner for this run: prompts + preflight at runtime."""
import base64, json, sys, time, urllib.request

name, prompt_key, img = sys.argv[1], sys.argv[2], sys.argv[3]
P = json.load(open("prompts.json"))
pre = json.load(open("thinking-preflight.json"))
selected = pre["selected"]
assert selected is not None, "thinking preflight has no selected control"
ext = img.rsplit(".", 1)[1].lower()
fmt = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png"}[ext]
b64 = base64.b64encode(open(img, "rb").read()).decode()
body = {
    "model": "glimmer_1_5",
    "messages": [{"role": "user", "content": [
        {"type": "text", "text": P[prompt_key]},
        {"type": "image_url", "image_url": {"url": f"data:image/{fmt};base64,{b64}"}},
    ]}],
    "max_tokens": 32768,
}
body.update(selected["request_fields"])
json.dump(body, open(f"{name}_request.json", "w"), ensure_ascii=False, indent=1)
req = urllib.request.Request(
    "http://192.168.111.101:18080/v1/chat/completions",
    data=json.dumps(body).encode(),
    headers={"Content-Type": "application/json"},
)
t0 = time.time()
with urllib.request.urlopen(req, timeout=3600) as resp:
    d = json.loads(resp.read())
wall = time.time() - t0
json.dump(d, open(f"{name}_result.json", "w"), ensure_ascii=False)
ch = (d.get("choices") or [{}])[0]
m = ch.get("message") or {}
u = d.get("usage") or {}
metrics = {
    "task": name,
    "thinking_control": {
        "selected_id": selected["id"],
        "request_fields": selected["request_fields"],
        "true_off": selected["true_off"],
        "semantics": selected["semantics"],
    },
    "wall_s": round(wall, 3),
    "finish_reason": ch.get("finish_reason"),
    "prompt_tokens": u.get("prompt_tokens"),
    "completion_tokens": u.get("completion_tokens"),
    "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
    "content_chars": len(m.get("content") or ""),
    "reasoning_chars": len(m.get("reasoning_content") or ""),
}
json.dump(metrics, open(f"{name}_metrics.json", "w"), ensure_ascii=False, indent=1)
print(name, json.dumps(metrics, ensure_ascii=False))
