"""Vision task runner (skill Step 6): non-stream, only max_tokens + chat_template_kwargs."""
import base64, json, sys, time, urllib.request

name, prompt_key, img = sys.argv[1], sys.argv[2], sys.argv[3]
P = json.load(open("prompts.json"))
ext = img.rsplit(".", 1)[1].lower()
fmt = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png"}[ext]
b64 = base64.b64encode(open(img, "rb").read()).decode()
body = json.dumps({
    "model": "glimmer_1_5",
    "messages": [{"role": "user", "content": [
        {"type": "text", "text": P[prompt_key]},
        {"type": "image_url", "image_url": {"url": f"data:image/{fmt};base64,{b64}"}}]}],
    "max_tokens": 32768,
    "chat_template_kwargs": {"enable_thinking": False},
}).encode()
req = urllib.request.Request("http://192.168.111.101:18080/v1/chat/completions",
                             data=body, headers={"Content-Type": "application/json"})
t0 = time.time()
with urllib.request.urlopen(req, timeout=3600) as r:
    raw = r.read()
t1 = time.time()
d = json.loads(raw)
json.dump(d, open(f"{name}_result.json", "w"), ensure_ascii=False)
ch = (d.get("choices") or [{}])[0]
m = ch.get("message") or {}
u = d.get("usage") or {}
print(name, json.dumps({
    "wall_s": round(t1 - t0, 3),
    "finish_reason": ch.get("finish_reason"),
    "prompt_tokens": u.get("prompt_tokens"),
    "completion_tokens": u.get("completion_tokens"),
    "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
    "content_chars": len(m.get("content") or ""),
    "reasoning_chars": len(m.get("reasoning_content") or ""),
}, ensure_ascii=False))
