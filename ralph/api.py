"""OpenAI-compatible API access: raw requests, model resolution, chat."""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request

from tools.core import api_spec
from tools.loop_registry import TOOLS


def api_request(
    base_url: str,
    path: str,
    api_key: str,
    payload: dict | None = None,
    timeout: float = 600,
) -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    last_error: Exception | None = None

    for attempt in range(4):
        request = urllib.request.Request(
            base_url.rstrip("/") + path,
            data=body,
            method="POST" if body is not None else "GET",
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {api_key}"} if api_key else {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:2000]
            last_error = RuntimeError(f"HTTP {exc.code} from {path}: {detail}")
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                break
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
            last_error = exc
            if attempt == 3:
                break
        time.sleep(2**attempt)

    raise RuntimeError(f"request to {base_url.rstrip('/')}{path} failed: {last_error}")


def resolve_model(base_url: str, api_key: str, requested: str) -> str:
    if requested:
        return requested
    response = api_request(base_url, "/models", api_key)
    models = response.get("data") or response.get("models") or []
    if not models:
        raise SystemExit("no models returned by /v1/models; pass --model")
    return str(models[0]["id"])


#: Response token cap. Large file writes (a full test module, say) can
#: easily exceed 4096 tokens; a cap that low truncates the model
#: mid-tool-call and the loop sees an unparseable message. 16384 leaves
#: room for whole-file writes in one response.
DEFAULT_MAX_TOKENS = 16384

#: ``temperature`` and ``tool_choice`` are deliberately NOT settings:
#: the loop needs deterministic tool use (temperature 0) and lets the
#: model decide when to call a tool ("auto"). Exposing them would let a
#: misconfiguration break tool calling entirely, so they stay fixed.
DEFAULT_TEMPERATURE = 0
DEFAULT_TOOL_CHOICE = "auto"


def chat(base_url: str, api_key: str, model: str, messages: list[dict],
         max_tokens: int = DEFAULT_MAX_TOKENS,
         temperature: float = DEFAULT_TEMPERATURE,
         tool_choice: str = DEFAULT_TOOL_CHOICE) -> dict:
    response = api_request(
        base_url,
        "/chat/completions",
        api_key,
        {
            "model": model,
            "messages": messages,
            "tools": [api_spec(spec) for spec in TOOLS],
            "tool_choice": tool_choice,
            "temperature": temperature,
            "max_tokens": max_tokens,
        },
    )
    choices = response.get("choices") or []
    if not choices:
        raise RuntimeError(f"no choices in response: {response}")
    message = choices[0].get("message") or {}
    # Surface the response's ``usage`` object (prompt/completion/total
    # tokens) on the message, mirroring ``shared/api_client.py``: the
    # loop's ``assistant`` JSONL event records it and the
    # Runs view sums it per iteration. None when the endpoint omits it.
    message["usage"] = response.get("usage")
    return message
