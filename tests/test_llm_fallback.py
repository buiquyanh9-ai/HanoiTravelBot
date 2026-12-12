"""Chuỗi dự phòng LLM: key hết hạn mức/sai, model Gemini bị ngừng -> chuyển tiếp và nhớ để bỏ qua."""
import httpx
import pytest

from hanoibot import llm


class Resp:
    def __init__(self, code, text="", content=None):
        self.status_code, self.text, self._content = code, text, content

    def json(self):
        return {"choices": [{"message": {"content": self._content}}], "model": "m"}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(llm, "OPENROUTER_API_KEY", "k1")
    monkeypatch.setenv("OPENROUTER_API_KEY_2", "k2")
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-old")
    monkeypatch.setattr(llm, "_dead", {})
    calls = []

    def post(url, json, timeout, headers):
        calls.append(json["model"] if "googleapis" in url else headers["Authorization"][-2:])
        if headers["Authorization"].endswith("k1"):
            return Resp(403, '{"error":{"message":"Key limit exceeded (total limit)"}}')
        if headers["Authorization"].endswith("k2"):
            return Resp(401, '{"error":{"message":"User not found."}}')
        if json["model"] == "gemini-old":
            return Resp(404, "no longer available")
        return Resp(200, content='{"intent": "info"}')

    monkeypatch.setattr(httpx, "post", post)
    return calls


def test_gemini_model_list_dedup_and_order(env):
    ids = [p["id"] for p in llm.providers()]
    assert ids == ["openrouter#1", "openrouter#2", "gemini:gemini-old", "gemini:gemini-3.5-flash-lite",
                   "gemini:gemini-flash-lite-latest"]


def test_falls_through_to_working_gemini_and_skips_dead_next_time(env):
    obj, meta = llm.chat_json("s", "u")
    assert obj == {"intent": "info"} and meta["provider"] == "gemini"
    assert env == ["k1", "k2", "gemini-old", "gemini-3.5-flash-lite"]
    assert "openrouter#1 HTTP 403 hết hạn mức" in meta["fallbacks"]
    assert "openrouter#2 HTTP 401 key không hợp lệ" in meta["fallbacks"]
    env.clear()
    llm.chat_json("s", "u")
    assert env == ["gemini-3.5-flash-lite"]  # 3 nhà cung cấp hỏng bị bỏ qua, không gọi lại


def test_all_dead_still_retries(env, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: Resp(401, "bad"))
    with pytest.raises(llm.LLMError):
        llm.chat_json("s", "u")
    env.clear()
    monkeypatch.setattr(httpx, "post", lambda url, json, timeout, headers: env.append(1) or Resp(200, content="{}"))
    assert llm.chat_json("s", "u")[0] == {}  # đã sửa key/nạp tiền thì dùng lại được ngay
