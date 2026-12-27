"""Minimal Claude Messages API client.

Standard library only: 3ds Max ships its own Python, and asking a new user to
pip-install compiled packages into it is the step most likely to fail.
Keep the syntax compatible with Python 3.7 (3ds Max 2021).
"""
import http.client
import json
import time
import urllib.error
import urllib.request

URL = "https://api.anthropic.com/v1/messages"
RETRY_STATUS = (408, 429, 500, 502, 503, 504, 529)

# USD per million tokens: input, output, cache read. Cache writes are 1.25x input.
MODELS = {
    "claude-opus-5-6": ("Opus 5.6 (بهترین کیفیت)", 4.0, 20.0, 0.20),
    "claude-sonnet-5-6": ("Sonnet 5.6 (ارزان‌تر)", 2.0, 10.0, 0.10),
}


class ApiError(Exception):
    """An error whose message is ready to show to the user."""


def cost_usd(model, usage):
    _, inp, out, read = MODELS[model]
    return (
        (usage.get("input_tokens") or 0) * inp
        + (usage.get("cache_creation_input_tokens") or 0) * inp * 1.25
        + (usage.get("cache_read_input_tokens") or 0) * read
        + (usage.get("output_tokens") or 0) * out
    ) / 1e6


def _explain(status, raw):
    try:
        detail = json.loads(raw)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = raw[:300]
    hint = {
        400: "درخواست پذیرفته نشد. اگر موجودی حساب API تمام شده شارژش کنید؛ وگرنه «گفتگوی جدید» را بزنید.",
        401: "کلید API درست نیست. از دکمهٔ «کلید API» دوباره واردش کنید.",
        403: "دسترسی رد شد: این کلید اجازه ندارد یا سرویس در منطقهٔ شما ارائه نمی‌شود.",
        413: "گفتگو خیلی بزرگ شده است. «گفتگوی جدید» را بزنید؛ صحنه پاک نمی‌شود.",
        429: "به سقف مصرف رسیدید. کمی صبر کنید و بنویسید «ادامه بده».",
        529: "سرورها شلوغ‌اند. کمی بعد بنویسید «ادامه بده».",
    }.get(status, "خطای سرور. کمی بعد بنویسید «ادامه بده».")
    return "%s\n(%s: %s)" % (hint, status, detail)


def _read_stream(lines):
    """Rebuild one complete message from the server-sent events."""
    message, partial, finished = None, {}, False
    for raw in lines:
        if not raw.startswith(b"data:"):
            continue
        event = json.loads(raw[5:].decode("utf-8"))
        kind = event.get("type")
        if kind == "message_start":
            message = event["message"]
        elif kind == "content_block_start":
            message["content"].append(event["content_block"])
        elif kind == "content_block_delta":
            block, delta = message["content"][event["index"]], event["delta"]
            for delta_type, field in (("text_delta", "text"), ("thinking_delta", "thinking")):
                if delta["type"] == delta_type:
                    block[field] = block.get(field, "") + delta[field]
            if delta["type"] == "signature_delta":
                block["signature"] = delta["signature"]
            elif delta["type"] == "input_json_delta":
                partial[event["index"]] = partial.get(event["index"], "") + delta["partial_json"]
        elif kind == "message_delta":
            message.update(event["delta"])
            message["usage"].update({k: v for k, v in (event.get("usage") or {}).items() if v is not None})
        elif kind == "message_stop":
            finished = True
        elif kind == "error":
            raise OSError(event["error"].get("message", "stream error"))
    if not finished:
        raise OSError("the reply was cut off")
    for index, text in partial.items():
        try:
            message["content"][index]["input"] = json.loads(text or "{}")
        except ValueError:
            message["content"][index]["input"] = {}  # reported to the model as missing input
    return message


def send(key, body, opener=urllib.request.urlopen, sleep=time.sleep):
    """POST an encoded streaming request and return the complete message."""
    for attempt in range(4):
        request = urllib.request.Request(URL, data=body, headers={
            "content-type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2026-10-21",
            "anthropic-beta": "server-side-fallback-2026-07-01",
        })
        delay = 2 ** (attempt + 1)
        try:
            with opener(request, timeout=300) as response:
                return _read_stream(response)
        except urllib.error.HTTPError as e:
            error = ApiError(_explain(e.code, e.read().decode("utf-8", "replace")))
            if e.code not in RETRY_STATUS:
                raise error
            try:
                delay = min(60, float(e.headers.get("retry-after")))
            except (TypeError, ValueError, AttributeError):
                pass
        except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError) as e:
            error = ApiError("ارتباط با api.anthropic.com قطع شد. اینترنت را بررسی کنید "
                             "و بنویسید «ادامه بده».\n(%s)" % e)
        if attempt < 3:
            sleep(delay)
    raise error
