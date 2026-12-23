"""Streaming runner: sends the two permitted request fields (+stream as transport),
records TTFT / decode metrics, saves raw jsonl + assembled result."""
import json, sys, time, urllib.request

name, prompt_key, img = sys.argv[1], sys.argv[2], (sys.argv[3] if len(sys.argv) > 3 else None)
P = json.load(open("prompts.json"))
content = [{"type": "text", "text": P[prompt_key]}]
if img:
    import base64
    fmt, path = img.rsplit(".", 1)[0], None
    path = img
    fmt = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png"}[img.rsplit(".", 1)[1]]
    b64 = base64.b64encode(open(path, "rb").read()).decode()
    content.append({"type": "image_url", "image_url": {"url": f"data:image/{fmt};base64,{b64}"}})
body = json.dumps({
    "model": "glimmer_1_5",
    "messages": [{"role": "user", "content": content}],
    "max_tokens": 32768,
    "stream": True,
    "chat_template_kwargs": {"enable_thinking": False},
}).encode()
req = urllib.request.Request("http://192.168.111.101:18080/v1/chat/completions",
                             data=body, headers={"Content-Type": "application/json"})
t0 = time.time(); ttft = None; text = []; reasoning = []; finish = None; usage = None
lines = []
with urllib.request.urlopen(req, timeout=3600) as r:
    for raw in r:
        line = raw.decode().strip()
        if not line.startswith("data:"): continue
        lines.append(line)
        payload = line[5:].strip()
        if payload == "[DONE]": break
        d = json.loads(payload)
        ch = (d.get("choices") or [{}])[0]
        delta = ch.get("delta") or {}
        if delta.get("content"):
            if ttft is None: ttft = time.time() - t0
            text.append(delta["content"])
        if delta.get("reasoning_content"):
            reasoning.append(delta["reasoning_content"])
        if ch.get("finish_reason"): finish = ch["finish_reason"]
        if d.get("usage"): usage = d["usage"]
t1 = time.time()
open(f"{name}_raw.jsonl", "w").write("\n".join(lines))
res = {"choices": [{"message": {"content": "".join(text),
                               "reasoning_content": "".join(reasoning)},
                    "finish_reason": finish}], "usage": usage}
json.dump(res, open(f"{name}_result.json", "w"), ensure_ascii=False)
m = {"ttft_s": round(ttft, 3) if ttft else None,
     "wall_s": round(t1 - t0, 3),
     "completion_tokens": usage.get("completion_tokens") if usage else None,
     "prompt_tokens": usage.get("prompt_tokens") if usage else None,
     "reasoning_tokens": (usage or {}).get("completion_tokens_details", {}).get("reasoning_tokens"),
     "decode_s": round(t1 - t0 - ttft, 3) if ttft else None}
json.dump(m, open(f"{name}_metrics.json", "w"))
print(name, json.dumps(m))
