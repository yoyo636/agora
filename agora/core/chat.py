"""Native tool-calling chat client.

The kernel talks to the model the way Claude Code talks to Claude: the model
emits tool calls, we execute them, we send the results back, and the model
decides what to do next. Nothing in the loop requires the model to write JSON
that we have to parse by hand.

Supports any OpenAI-compatible endpoint. Streaming is assembled here, because
gated and local gateways commonly force SSE even when you ask for JSON.
"""

from __future__ import annotations

import http.client
import json
import os
import random
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    raw_arguments: str = ""

    def as_message(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.raw_arguments or json.dumps(self.arguments, ensure_ascii=False)},
        }


@dataclass
class AssistantTurn:
    content: str = ""
    reasoning: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    finish_reason: str = ""
    usage: Dict[str, Any] = field(default_factory=dict)

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


class ChatError(RuntimeError):
    def __init__(self, message: str, retryable: bool = False, status: int = 0, retry_after: float = 0.0):
        super().__init__(message)
        self.retryable = retryable
        self.status = status
        self.retry_after = retry_after


def _is_rate_limit(err: Optional[Exception]) -> bool:
    if not isinstance(err, ChatError):
        return False
    if err.status == 429:
        return True
    text = str(err).lower()
    return "tpm" in text or "rpm" in text or "resource pool" in text or "rate limit" in text or "rate_limit" in text


class ChatClient:
    """Base interface: one request, one assistant turn."""

    def complete(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        system: str = "",
        max_tokens: int = 4096,
        temperature: float = 0.2,
        stream: bool = True,
    ) -> AssistantTurn:
        raise NotImplementedError


RETRYABLE_HTTP = {408, 409, 425, 429, 500, 502, 503, 504}


class OpenAIChatClient(ChatClient):
    def __init__(
        self,
        base_url: str = "",
        api_key: str = "",
        model: str = "",
        timeout: float = 300.0,
        extra_headers: Optional[Dict[str, str]] = None,
        num_ctx: int = 0,
        max_retries: int = 5,
        retry_sleep: float = 0.5,
        on_retry: Any = None,
        on_delta: Optional[Any] = None,
        on_reasoning: Optional[Any] = None,
    ):
        self.base_url = (base_url or os.environ.get("AGORA_LLM_BASE_URL") or "http://localhost:11434/v1").rstrip("/")
        if not self.base_url.endswith("/v1"):
            self.base_url += "/v1"
        self.api_key = api_key or os.environ.get("AGORA_LLM_API_KEY") or "ollama"
        self.model = model or os.environ.get("AGORA_LLM_MODEL") or "qwen2.5:3b"
        self.timeout = timeout
        self.extra_headers = extra_headers or {}
        self.max_retries = max(0, max_retries)
        self.retry_sleep = max(0.0, retry_sleep)
        self.on_retry = on_retry
        self.on_delta = on_delta
        self.on_reasoning = on_reasoning

        parsed = urllib.parse.urlparse(self.base_url)
        is_local_ollama = parsed.hostname in ("localhost", "127.0.0.1", "::1") and (parsed.port in (None, 11434))
        env_ctx = int(os.environ.get("AGORA_LLM_NUM_CTX") or 0)
        default_ctx = 16384 if is_local_ollama else 0
        self.num_ctx = num_ctx or env_ctx or default_ctx
        # Ollama's OpenAI-compatible /v1 endpoint ignores num_ctx and silently
        # truncates prompts to 4096 tokens. The native /api/chat endpoint honours
        # it, so use it automatically for local Ollama with a context budget.
        self.native_ollama = bool(is_local_ollama and self.num_ctx > 0)
        self.native_url = (self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url) + "/api/chat"

    # -- public ---------------------------------------------------------
    def complete(self, messages, tools=None, system="", max_tokens=4096, temperature=0.2, stream=True) -> AssistantTurn:
        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                if self.native_ollama:
                    return self._native_complete(list(messages), tools, system, max_tokens, temperature, stream)
                payload: Dict[str, Any] = {
                    "model": self.model,
                    "messages": ([{"role": "system", "content": system}] if system else []) + list(messages),
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                }
                if tools:
                    payload["tools"] = tools
                    payload["tool_choice"] = "auto"
                return self._stream(payload) if stream else self._blocking(payload)
            except ChatError as exc:
                last_error = exc
                if not exc.retryable:
                    raise
            except (urllib.error.URLError, TimeoutError, socket.timeout, http.client.HTTPException, ConnectionError, OSError) as exc:
                last_error = exc
            if attempt < self.max_retries and self.on_retry is not None:
                try:
                    self.on_retry(attempt + 1, self.max_retries, last_error)
                except Exception:
                    pass
            if attempt < self.max_retries and self.retry_sleep:
                if _is_rate_limit(last_error):
                    # Per-minute TPM pools need waits spanning tens of seconds,
                    # not sub-second jitter. Honour Retry-After when present.
                    retry_after = getattr(last_error, "retry_after", 0.0)
                    base = max(8.0, self.retry_sleep * 16)
                    delay = retry_after if retry_after > 0 else min(45.0, base * (2 ** attempt))
                    time.sleep(min(90.0, delay) + random.uniform(0, 1.0))
                else:
                    time.sleep(min(8.0, self.retry_sleep * (2 ** attempt)) + random.uniform(0, self.retry_sleep * 0.2))
        if isinstance(last_error, ChatError):
            raise last_error
        raise ChatError("LLM request failed after %d attempts: %s" % (self.max_retries + 1, last_error))

    def check_model(self, timeout: float = 10.0) -> Dict[str, Any]:
        """Preflight: confirm the endpoint is reachable and lists our model."""
        headers = {"Authorization": "Bearer %s" % self.api_key}
        req = urllib.request.Request(self.base_url + "/models", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 405, 501):
                return {"ok": True, "unchecked": True, "models": []}
            return {"ok": False, "error": "模型服务预检返回 HTTP %d" % exc.code, "models": []}
        except Exception as exc:
            return {"ok": False, "error": "无法连接模型服务 %s：%s" % (self.base_url, exc), "models": []}
        models = [m.get("id", "") for m in data.get("data") or [] if m.get("id")]
        if models and self.model not in models:
            return {"ok": False, "error": "模型 %r 不在服务端可用列表中。可用：%s" % (self.model, ", ".join(models)), "models": models}
        return {"ok": True, "models": models}

    # -- transport ------------------------------------------------------
    def _request(self, payload: Dict[str, Any], url: str = "") -> Any:
        headers = {"Content-Type": "application/json", "Authorization": "Bearer %s" % self.api_key}
        headers.update(self.extra_headers)
        req = urllib.request.Request(
            url or (self.base_url + "/chat/completions"),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            return urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:600]
            except Exception:
                pass
            retry_after = 0.0
            try:
                raw_after = (exc.headers or {}).get("Retry-After", "")
                retry_after = float(raw_after) if raw_after else 0.0
            except (TypeError, ValueError):
                retry_after = 0.0
            raise ChatError(
                "LLM HTTP %d: %s" % (exc.code, detail or exc.reason),
                retryable=exc.code in RETRYABLE_HTTP,
                status=exc.code,
                retry_after=retry_after,
            ) from None

    def _native_payload(self, messages, tools, system, max_tokens, temperature, stream: bool) -> Dict[str, Any]:
        native_msgs: List[Dict[str, Any]] = []
        if system:
            native_msgs.append({"role": "system", "content": system})
        for msg in messages:
            m = dict(msg)
            if m.get("role") == "assistant" and m.get("tool_calls"):
                tcs = []
                for tc in m["tool_calls"]:
                    fn = dict(tc.get("function") or {})
                    args = fn.get("arguments")
                    if isinstance(args, str):
                        try:
                            fn["arguments"] = json.loads(args)
                        except ValueError:
                            fn["arguments"] = {}
                    tcs.append({"id": tc.get("id") or "", "type": "function", "function": fn})
                m["tool_calls"] = tcs
            native_msgs.append(m)
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": native_msgs,
            "stream": stream,
            "keep_alive": "15m",
            "options": {"temperature": temperature, "num_ctx": self.num_ctx, "num_predict": max_tokens},
        }
        if tools:
            payload["tools"] = tools
        return payload

    def _native_complete(self, messages, tools, system, max_tokens, temperature, stream: bool) -> AssistantTurn:
        payload = self._native_payload(messages, tools, system, max_tokens, temperature, stream)
        with self._request(payload, url=self.native_url) as resp:
            if not stream:
                raw = resp.read().decode("utf-8")
            else:
                raw_lines: List[str] = []
                for raw_line in resp:
                    line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else str(raw_line)
                    line = line.strip()
                    if not line:
                        continue
                    raw_lines.append(line)
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    msg_ev = ev.get("message") or {}
                    if self.on_reasoning is not None and (msg_ev.get("thinking") or msg_ev.get("reasoning_content")):
                        self.on_reasoning(msg_ev.get("thinking") or msg_ev.get("reasoning_content"))
                    if self.on_delta is not None and msg_ev.get("content"):
                        self.on_delta(msg_ev["content"])
                raw = "\n".join(raw_lines)
        if not stream:
            body = json.loads(raw)
            if body.get("error"):
                raise ChatError("Ollama error: %s" % body["error"])
            msg = body.get("message") or {}
            calls = [self._native_call(i, tc) for i, tc in enumerate(msg.get("tool_calls") or [])]
            return AssistantTurn(
                content=msg.get("content") or "",
                reasoning=msg.get("reasoning_content") or msg.get("thinking") or "",
                tool_calls=calls,
                finish_reason=body.get("done_reason") or "",
                usage={"prompt_tokens": body.get("prompt_eval_count", 0), "completion_tokens": body.get("eval_count", 0)},
            )

        content: List[str] = []
        calls: Dict[int, Dict[str, Any]] = {}
        finish = ""
        usage: Dict[str, Any] = {}
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                chunk = json.loads(line)
            except ValueError:
                continue
            if chunk.get("error"):
                raise ChatError("Ollama error: %s" % chunk["error"])
            msg = chunk.get("message") or {}
            if msg.get("content"):
                content.append(msg["content"])
            for i, tc in enumerate(msg.get("tool_calls") or []):
                fn = tc.get("function") or {}
                idx = fn.get("index", tc.get("index", i))
                slot = calls.setdefault(idx, {"id": tc.get("id") or "", "name": "", "arguments": {}})
                if tc.get("id") and not slot["id"]:
                    slot["id"] = tc["id"]
                if fn.get("name") and slot["name"] != fn["name"]:
                    slot["name"] += fn["name"] if not slot["name"] else ""
                args = fn.get("arguments")
                if isinstance(args, dict):
                    slot["arguments"].update(args)
                elif isinstance(args, str) and args:
                    existing = slot["arguments"] if isinstance(slot["arguments"], str) else ""
                    slot["arguments"] = existing + args
            if chunk.get("done"):
                finish = chunk.get("done_reason") or ""
                usage = {"prompt_tokens": chunk.get("prompt_eval_count", 0), "completion_tokens": chunk.get("eval_count", 0)}
        tool_calls = []
        for idx in sorted(calls):
            slot = calls[idx]
            tool_calls.append(self._make_call(idx, slot["name"], slot["arguments"], slot["id"]))
        return AssistantTurn(content="".join(content), tool_calls=tool_calls, finish_reason=finish, usage=usage)

    @staticmethod
    def _native_call(index: int, tc: Dict[str, Any]) -> ToolCall:
        fn = tc.get("function") or {}
        return OpenAIChatClient._make_call(index, fn.get("name", ""), fn.get("arguments", {}), tc.get("id") or "")

    def _blocking(self, payload: Dict[str, Any]) -> AssistantTurn:
        with self._request(payload) as resp:
            raw = resp.read().decode("utf-8")
        if raw.lstrip().startswith("data:") or "\ndata:" in raw:
            return self._assemble_sse(raw)
        return self._parse_blocking_json(raw)

    def _parse_blocking_json(self, raw: str) -> AssistantTurn:
        body = json.loads(raw)
        choice = (body.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        calls = []
        for i, tc in enumerate(message.get("tool_calls") or []):
            function = tc.get("function") or {}
            calls.append(self._make_call(i, function.get("name", ""), function.get("arguments", ""), tc.get("id")))
        return AssistantTurn(
            content=message.get("content") or "",
            reasoning=message.get("reasoning_content") or "",
            tool_calls=calls,
            finish_reason=choice.get("finish_reason") or "",
            usage=body.get("usage") or {},
        )

    def _stream(self, payload: Dict[str, Any]) -> AssistantTurn:
        payload = dict(payload)
        payload["stream"] = True
        with self._request(payload) as resp:
            lines: List[str] = []
            for raw_line in resp:
                line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else str(raw_line)
                line = line.strip()
                if not line:
                    continue
                lines.append(line)
                if self.on_delta is not None or self.on_reasoning is not None:
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data_str)
                    except ValueError:
                        continue
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if self.on_reasoning is not None and delta.get("reasoning_content"):
                            self.on_reasoning(delta["reasoning_content"])
                        if self.on_delta is not None and delta.get("content"):
                            self.on_delta(delta["content"])
        raw = "\n".join(lines)
        if raw.lstrip().startswith("{") and "data:" not in raw:
            return self._parse_blocking_json(raw)
        return self._assemble_sse(raw)

    def _assemble_sse(self, raw: str) -> AssistantTurn:
        content: List[str] = []
        reasoning: List[str] = []
        calls: Dict[int, Dict[str, Any]] = {}
        finish = ""
        usage: Dict[str, Any] = {}
        for line in raw.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                chunk = json.loads(data_str)
            except ValueError:
                continue
            if chunk.get("usage"):
                usage = chunk["usage"]
            for choice in chunk.get("choices") or []:
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    content.append(delta["content"])
                if delta.get("reasoning_content"):
                    reasoning.append(delta["reasoning_content"])
                for tc in delta.get("tool_calls") or []:
                    idx = tc.get("index", 0)
                    slot = calls.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        slot["id"] += tc["id"]
                    function = tc.get("function") or {}
                    if function.get("name"):
                        slot["name"] += function["name"]
                    if function.get("arguments"):
                        slot["arguments"] += function["arguments"]
        tool_calls = []
        for i, slot in sorted(calls.items()):
            tool_calls.append(self._make_call(i, slot["name"], slot["arguments"], slot["id"]))
        return AssistantTurn(
            content="".join(content),
            reasoning="".join(reasoning),
            tool_calls=tool_calls,
            finish_reason=finish,
            usage=usage,
        )

    @staticmethod
    def _make_call(index: int, name: str, arguments: Any, call_id: str = "") -> ToolCall:
        parsed: Any = {}
        text = ""
        if isinstance(arguments, dict):
            parsed = dict(arguments)
            text = json.dumps(parsed, ensure_ascii=False)
        else:
            text = str(arguments or "").strip()
            parsed = {}
            if text:
                try:
                    parsed = json.loads(text)
                except ValueError:
                    parsed = {"__raw": text}
        if not isinstance(parsed, dict):
            parsed = {"__raw": parsed}
        return ToolCall(
            id=call_id or "call_%d_%s" % (index, name),
            name=name,
            arguments=parsed,
            raw_arguments=text,
        )


class ScriptedChatClient(ChatClient):
    """Deterministic client for tests and offline rehearsals.

    Each scripted turn is either text or a list of (name, arguments) pairs.
    """

    def __init__(self, script: List[Dict[str, Any]]):
        self.script = list(script)
        self.calls: List[List[Dict[str, Any]]] = []

    def complete(self, messages, tools=None, system="", max_tokens=4096, temperature=0.2, stream=True) -> AssistantTurn:
        self.calls.append(list(messages))
        if not self.script:
            return AssistantTurn(content="(no more scripted turns)")
        turn = self.script.pop(0)
        if "text" in turn:
            return AssistantTurn(content=turn["text"], finish_reason="stop")
        calls = []
        for i, (name, args) in enumerate(turn.get("tools", [])):
            calls.append(ToolCall(id="call_%d" % i, name=name, arguments=args, raw_arguments=json.dumps(args)))
        return AssistantTurn(content=turn.get("text", ""), tool_calls=calls, finish_reason="tool_calls")


def discover_models(base_url: str = "http://localhost:11434/v1", api_key: str = "ollama") -> List[str]:
    try:
        headers = {"Authorization": "Bearer %s" % api_key} if api_key else {}
        req = urllib.request.Request(base_url.rstrip("/") + "/models", headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [m.get("id", "") for m in data.get("data", []) if m.get("id")]
    except Exception:
        return []


# Models that are known to work well as coding agents with native tool calls.
PREFERRED_MODELS = [
    "qwen2.5:3b",
    "qwen3:4b",
    "qwen2.5:1.5b",
    "qwen2.5:0.5b",
]


def pick_model(preferred: str = "", base_url: str = "http://localhost:11434/v1") -> str:
    if preferred:
        return preferred
    env = os.environ.get("AGORA_LLM_MODEL")
    if env:
        return env
    available = set(discover_models(base_url))
    for name in PREFERRED_MODELS:
        if name in available:
            return name
    return "qwen2.5:3b"
