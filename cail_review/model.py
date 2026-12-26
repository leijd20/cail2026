"""Self-hosted DeepSeek adapter. Never log credentials, contracts, responses or URLs."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def config():
    base = os.environ.get("SELF_DEEPSEEK_BASE_URL", "").rstrip("/")
    key = os.environ.get("SELF_DEEPSEEK_API_KEY", "")
    model = os.environ.get("SELF_DEEPSEEK_MODEL") or DEFAULT_MODEL
    url = urlsplit(base)
    if (
        not key
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.scheme not in ("http", "https")
    ):
        raise ValueError(
            "Configure SELF_DEEPSEEK_BASE_URL and SELF_DEEPSEEK_API_KEY in the environment"
        )
    return base.removesuffix("/chat/completions") + "/chat/completions", key, model


def complete(messages, limit, timeout=180, *, retry=False, thinking=False):
    url, key, model = config()
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": limit,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": thinking},
    }
    if retry:
        body["frequency_penalty"] = 0.5
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    for attempt in range(3):
        try:
            with opener.open(req, timeout=timeout) as res:
                choice = json.load(res)["choices"][0]
            return {"text": choice["message"]["content"], "finish_reason": choice["finish_reason"]}
        except urllib.error.HTTPError as exc:
            if attempt == 2 or exc.code not in {429, 500, 502, 503, 504}:
                raise RuntimeError(f"DeepSeek request failed (HTTP {exc.code})") from None
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            if attempt == 2:
                raise RuntimeError("DeepSeek unavailable or returned an invalid response") from None
        time.sleep(2**attempt)


def extract_json(text):
    if not isinstance(text, str):
        raise ValueError("Expected JSON text")
    payload = text.strip()
    if payload.startswith("```") and payload.endswith("```"):
        payload = payload[3:-3].removeprefix("json").strip()
    obj = json.loads(payload)
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object")
    return obj


def request_json(
    prompt,
    payload,
    stage="review",
    timeout=180,
    max_tokens=1700,
    *,
    provider="self-deepseek",
    deadline=None,
    thinking=False,
):
    if provider != "self-deepseek" or deadline is not None:
        raise ValueError("Only offline DeepSeek review is supported")
    for retry in (False, True):
        system = prompt + (
            "\n保持所需 JSON 格式，避免重复抄写填空点阵或表格边框。" if retry else ""
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        reply = complete(messages, max_tokens, timeout, retry=retry, thinking=thinking)
        if reply["finish_reason"] == "stop":
            return extract_json(reply["text"])
        if reply["finish_reason"] != "length":
            break
    raise RuntimeError(f"Incomplete {stage} response")


def ask(prompt, payload):
    return request_json(prompt, payload)


def cached(system, payload, kind=None, folder=None, *, max_tokens=1400, thinking=False):
    # Compatibility with the two proofreading call signatures. In this distribution
    # every vote is independent and no prompt or reply is written to disk.
    return request_json(
        system, payload, kind or "verification", max_tokens=max_tokens, thinking=thinking
    )
