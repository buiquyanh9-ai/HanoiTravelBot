"""Gọi LLM, luôn yêu cầu JSON để code kiểm được.

Chuỗi dự phòng: OpenRouter key 1 -> OpenRouter key 2 -> Gemini (endpoint tương thích OpenAI), Gemini thử
lần lượt GEMINI_MODEL rồi các model dự phòng (Google hay ngừng model cũ: 404).
Một nhà cung cấp lỗi/hết tiền thì tự chuyển sang nhà cung cấp kế tiếp. Lỗi chắc chắn lặp lại (key sai, hết hạn mức,
model ngừng: 401/402/403/404) thì bỏ qua nhà cung cấp đó DEAD_TTL giây để không tốn một lượt gọi mỗi câu hỏi.
"""
from __future__ import annotations

import json
import os
import re
import time

import httpx

from .config import OPENROUTER_API_KEY, OPENROUTER_MODEL


class LLMError(RuntimeError):
    pass


GEMINI_FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-flash-lite-latest")
DEAD_CODES = (401, 402, 403, 404)
DEAD_TTL = 600
_dead: dict[str, tuple[float, str]] = {}  # id nhà cung cấp -> (hết hạn bỏ qua, lý do)


def providers() -> list[dict]:
    out = []
    for i, key in enumerate((OPENROUTER_API_KEY, os.getenv("OPENROUTER_API_KEY_2", "")), 1):
        if key:
            out.append({"id": f"openrouter#{i}", "name": "openrouter", "url": "https://openrouter.ai/api/v1/chat/completions",
                        "key": key, "model": OPENROUTER_MODEL, "timeout": 45})
    if os.getenv("GEMINI_API_KEY"):
        models = [os.getenv("GEMINI_MODEL") or GEMINI_FALLBACK_MODELS[0], *GEMINI_FALLBACK_MODELS]
        for m in dict.fromkeys(models):  # bỏ trùng, giữ thứ tự
            out.append({"id": f"gemini:{m}", "name": "gemini",
                        "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                        "key": os.getenv("GEMINI_API_KEY"), "model": m, "timeout": 25})
    return out


def _reason(r: httpx.Response) -> str:
    """Lý do ngắn, không chứa key: hết hạn mức / key sai / model ngừng."""
    if r.status_code in (402, 403) and "limit" in r.text.lower():
        return "hết hạn mức"
    return {401: "key không hợp lệ", 402: "hết tiền", 403: "bị từ chối", 404: "model không còn"}.get(r.status_code, "")


def chat_json(system: str, user: str, model: str | None = None, temperature: float = 0.2,
              max_tokens: int = 1500, timeout: float | None = None) -> tuple[dict, dict]:
    """Trả (json_obj, meta). meta gồm latency_s, provider, model, usage."""
    provs = providers()
    if not provs:
        raise LLMError("Không có key LLM nào trong .env")
    errors = []
    t0 = time.perf_counter()
    now = time.monotonic()
    live = [p for p in provs if _dead.get(p["id"], (0, ""))[0] <= now]
    for p in provs:
        if p not in live:
            errors.append(f"{p['id']} bỏ qua ({_dead[p['id']][1]})")
    for prov in live or provs:  # tất cả đang bị bỏ qua thì vẫn thử lại, có thể đã nạp tiền/sửa key
        payload = {
            "model": model if (model and prov["name"] == "openrouter") else prov["model"],
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        for attempt in range(2):
            try:
                r = httpx.post(prov["url"], json=payload, timeout=timeout or prov["timeout"],
                               headers={"Authorization": f"Bearer {prov['key']}"})
                if r.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                    time.sleep(1.5)
                    continue
                if r.status_code >= 400:
                    why = _reason(r)
                    errors.append(f"{prov['id']} HTTP {r.status_code}" + (f" {why}" if why else ""))
                    if r.status_code in DEAD_CODES:
                        _dead[prov["id"]] = (time.monotonic() + DEAD_TTL, why or f"HTTP {r.status_code}")
                    break  # sang nhà cung cấp kế
                j = r.json()
                text = j["choices"][0]["message"]["content"] or ""
                _dead.pop(prov["id"], None)
                return _parse(text), {"latency_s": round(time.perf_counter() - t0, 2), "provider": prov["name"],
                                      "model": j.get("model", payload["model"]), "usage": j.get("usage", {}),
                                      "fallbacks": errors}
            except (httpx.HTTPError, KeyError, ValueError, IndexError) as e:
                errors.append(f"{prov['id']}: {type(e).__name__}")
                if attempt == 0 and isinstance(e, (httpx.TransportError,)):
                    continue
                break
    raise LLMError("Mọi nhà cung cấp LLM đều lỗi: " + "; ".join(errors))


def _parse(text: str) -> dict:
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise
