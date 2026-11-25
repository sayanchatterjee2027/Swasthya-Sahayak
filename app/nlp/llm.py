"""Thin wrapper around the OpenAI API. Nothing here runs unless an API key is configured."""
import base64
import json
import re

from ..config import settings


class AIUnavailable(Exception):
    """The AI service cannot be used right now (no key, network problem, bad reply)."""


def provider() -> str:
    """'openai' when an API key is set (or forced), otherwise the offline 'demo' mode."""
    p = (settings.AI_PROVIDER or "auto").lower()
    if p in ("demo", "openai"):
        return p
    return "openai" if settings.OPENAI_API_KEY else "demo"


def _chat(messages: list, json_mode: bool) -> str:
    if not settings.OPENAI_API_KEY:
        raise AIUnavailable("OPENAI_API_KEY is not set in the .env file.")
    import httpx

    body = {"model": settings.OPENAI_MODEL, "messages": messages}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    try:
        r = httpx.post(
            settings.OPENAI_BASE_URL.rstrip("/") + "/chat/completions",
            headers={"Authorization": "Bearer " + settings.OPENAI_API_KEY},
            json=body,
            timeout=90,
        )
    except httpx.HTTPError as e:
        raise AIUnavailable("Could not reach the AI service (" + e.__class__.__name__ + ").")
    if r.status_code >= 400:
        raise AIUnavailable(f"The AI service returned error {r.status_code}. Check the API key and the model name.")
    try:
        return r.json()["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, ValueError):
        raise AIUnavailable("Unexpected reply from the AI service.")


def chat_json(system: str, user: str) -> dict:
    text = _chat([{"role": "system", "content": system}, {"role": "user", "content": user}], True)
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        data = json.loads(text)
    except ValueError:
        raise AIUnavailable("The AI reply was not valid JSON.")
    if not isinstance(data, dict):
        raise AIUnavailable("The AI reply had an unexpected shape.")
    return data


def chat_text(system: str, user: str) -> str:
    return _chat([{"role": "system", "content": system}, {"role": "user", "content": user}], False).strip()


def vision_text(data: bytes, mime: str, prompt: str) -> str:
    url = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    content = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]
    return _chat([{"role": "user", "content": content}], False).strip()
