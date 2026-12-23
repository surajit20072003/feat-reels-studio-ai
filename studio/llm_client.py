import base64
import json
import re
from pathlib import Path
import requests
from studio.config import MODEL_MATRIX


def _get_provider(mode: str):
    key = mode if mode in MODEL_MATRIX else "free"
    return MODEL_MATRIX[key]


def chat_completion(
    messages: list,
    role: str = "reasoning",
    mode: str = "free",
    temperature: float = 0.3,
    max_tokens: int = 8192,
    cost_acc: list | None = None,
) -> str:
    cfg = _get_provider(mode)
    model = cfg[role]
    url = f"{cfg['base_url']}/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=180)
    if resp.status_code >= 400:
        raise RuntimeError(f"LLM {mode}/{model} failed ({resp.status_code}): {resp.text[:400]}")
    data = resp.json()
    if cost_acc is not None and mode == "paid":
        u = data.get("usage") or {}
        c = u.get("cost")
        if c is not None:
            cost_acc.append(float(c))
    return data["choices"][0]["message"]["content"]


def vision_analyze_image(
    image_path: Path,
    prompt: str,
    mode: str = "free",
) -> str:
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ],
        }
    ]
    return chat_completion(messages, role="vision", mode=mode, temperature=0.2, max_tokens=4096)


def generate_image(
    prompt: str,
    out_path: Path,
    mode: str = "free",
    cost_acc: list | None = None,
) -> Path:
    cfg = _get_provider(mode)
    model = cfg["image"]
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }

    if mode == "free":
        url = f"{cfg['base_url']}/images/generations"
        payload = {
            "model": model,
            "prompt": prompt,
            "n": 1,
            "size": "1024x1024",
            "response_format": "b64_json",
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=35)
        if resp.status_code >= 400:
            raise RuntimeError(f"Image gen {mode}/{model} failed ({resp.status_code}): {resp.text[:400]}")
        data = resp.json()
        item = (data.get("data") or [{}])[0]
        if item.get("b64_json"):
            out_path.write_bytes(base64.b64decode(item["b64_json"]))
            return out_path
        if item.get("url"):
            u = item["url"]
            if u.startswith("data:image") and "," in u:
                out_path.write_bytes(base64.b64decode(u.split(",", 1)[1]))
                return out_path
            img_r = requests.get(u, timeout=60)
            img_r.raise_for_status()
            out_path.write_bytes(img_r.content)
            return out_path
        raise RuntimeError(f"No image data returned by {model}: {str(data)[:300]}")

    url = f"{cfg['base_url']}/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "modalities": ["image", "text"],
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=180)
    if resp.status_code >= 400:
        raise RuntimeError(f"Image gen {mode}/{model} failed ({resp.status_code}): {resp.text[:400]}")
    data = resp.json()
    if cost_acc is not None and mode == "paid":
        u = data.get("usage") or {}
        c = u.get("cost")
        if c is not None:
            cost_acc.append(float(c))
    msg = data["choices"][0]["message"]

    # OpenRouter / Gemini image response formats:
    # 1) msg.get("images") -> [{"image_url": {"url": "data:image/...;base64,..."}}]
    images = msg.get("images") or []
    for item in images:
        u = (item.get("image_url") or {}).get("url", "")
        if u.startswith("data:image") and "," in u:
            raw = base64.b64decode(u.split(",", 1)[1])
            out_path.write_bytes(raw)
            return out_path

    # 2) content list or markdown data URL
    content = msg.get("content")
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "image_url":
                u = (part.get("image_url") or {}).get("url", "")
                if u.startswith("data:image") and "," in u:
                    out_path.write_bytes(base64.b64decode(u.split(",", 1)[1]))
                    return out_path
    if isinstance(content, str):
        m = re.search(r"data:image/[a-zA-Z+]+;base64,([A-Za-z0-9+/=]+)", content)
        if m:
            out_path.write_bytes(base64.b64decode(m.group(1)))
            return out_path

    raise RuntimeError(f"No image bytes returned by {model}: {str(msg)[:300]}")


def extract_json_block(text: str) -> dict:
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if m:
        cleaned = m.group(1).strip()
    return json.loads(cleaned)

