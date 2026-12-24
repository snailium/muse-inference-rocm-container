"""Streaming runner: sends the two permitted request fields (+stream as transport),
records first-token TTFT / first-content TTFT / wall and draft-relevant output sizes.
Streaming usage is absent on this backend; usage fields stay N/A."""
import json, sys, time, urllib.request

name, prompt_key, img = sys.argv[1], sys.argv[2], (sys.argv[3] if len(sys.argv) > 3 else None)
P = json.load(open("prompts.json"))
content = [{"type": "text", "text": P[prompt_key]}]
if img:
    import base64
    ext = img.rsplit(".", 1)[1].lower()
    fmt = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png"}[ext]
    b64 = base64.b64encode(open(img, "rb").read()).decode()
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
t0 = time.time(); first_any = None; first_content = None; text = []; reasoning = []
finish = None; usage = None; lines = []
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
        if delta.get("content") or delta.get("reasoning_content"):
            if first_any is None: first_any = time.time() - t0
        if delta.get("content"):
            if first_content is None: first_content = time.time() - t0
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
m = {"ttft_s": round(first_any, 3) if first_any is not None else None,
     "ttft_content_s": round(first_content, 3) if first_content is not None else None,
     "wall_s": round(t1 - t0, 3),
     "completion_tokens": usage.get("completion_tokens") if usage else None,
     "prompt_tokens": usage.get("prompt_tokens") if usage else None,
     "reasoning_tokens": (usage or {}).get("completion_tokens_details", {}).get("reasoning_tokens"),
     "decode_s": round(t1 - t0 - first_any, 3) if first_any is not None else None,
     "content_chars": len("".join(text)), "reasoning_chars": len("".join(reasoning)),
     "finish_reason": finish}
json.dump(m, open(f"{name}_metrics.json", "w"))
print(name, json.dumps(m))
