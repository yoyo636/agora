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
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional


class _StreamGuard:
    """Abort a streaming response that stops making content progress.

    The socket timeout only bounds a single read, and SSE streams keep sending
    keep-alive events while a generation is stuck server-side (some sandboxes
    also drop the socket timeout), so a stalled request can otherwise hang a
    session indefinitely. A watchdog closes the response once no content has
    arrived for ``idle_limit`` seconds or the whole request exceeds
    ``wall_limit`` (so a trickling never-ending stream also dies); the blocked
    read then fails, the guard reports ``fired`` and the caller turns it into a
    retryable TimeoutError.
    """

    def __init__(self, idle_limit: float):
        self.idle_limit = max(30.0, float(idle_limit or 0) or 300.0)
        self.last = time.monotonic()
        self.started = self.last
        self.wall_limit = max(120.0, min(1800.0, self.idle_limit * 4.0))
        self._reason = ""
        self._fired = threading.Event()
        self._stop = threading.Event()
        self._response: Any = None
        self._thread: Optional[threading.Thread] = None

    def _message(self, idle: float = 0.0, walled: float = 0.0) -> str:
        if self._reason:
            return self._reason
        if walled > self.wall_limit:
            return "LLM stream stalled: ran %.0fs without finishing (wall limit %.0fs)" % (walled, self.wall_limit)
        return "LLM stream stalled: no content for %.0fs (limit %.0fs)" % (idle or self.idle_limit, self.idle_limit)

    @property
    def fired(self) -> bool:
        return self._fired.is_set()

    def attach(self, response: Any) -> None:
        self._response = response
        self._thread = threading.Thread(target=self._watch, name="agora-stream-watch", daemon=True)
        self._thread.start()

    def _watch(self) -> None:
        interval = max(0.01, min(5.0, self.idle_limit / 2.0))
        while not self._stop.wait(interval):
            now = time.monotonic()
            idle = now - self.last
            walled = now - self.started
            if idle > self.idle_limit or walled > self.wall_limit:
                self._reason = self._message(idle, walled)
                self._fired.set()
                self._abort()
                return

    def _abort(self) -> None:
        # urllib wraps the transport differently per scheme: plain HTTP exposes a
        # SocketIO in ``fp.raw`` (the socket lives in ``._sock``), while HTTPS
        # exposes the SSLSocket itself (no ``_sock``), and an SSLSocket's
        # ``close`` alone does not interrupt a read blocked on another thread.
        raw = getattr(getattr(self._response, "fp", None), "raw", None) or self._response
        sock = raw if hasattr(raw, "shutdown") else getattr(raw, "_sock", None)
        try:
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            if sock is not None:
                sock.close()
        except OSError:
            pass
        try:
            if self._response is not None:
                self._response.close()
        except Exception:
            pass

    def progress(self) -> None:
        self.last = time.monotonic()

    def check(self) -> None:
        if self.fired:
            raise TimeoutError(self._message())
        now = time.monotonic()
        idle = now - self.last
        walled = now - self.started
        if idle > self.idle_limit or walled > self.wall_limit:
            self._reason = self._message(idle, walled)
            raise TimeoutError(self._reason)

    def stop(self) -> None:
        self._stop.set()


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


def _to_openai_wire(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Convert neutral ``{"type": "image", "data": ...}`` blocks to OpenAI content parts."""
    out: List[Dict[str, Any]] = []
    for m in messages:
        content = m.get("content")
        if not isinstance(content, list):
            out.append(m)
            continue
        parts: List[Dict[str, Any]] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "image":
                parts.append(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:%s;base64,%s"
                            % (block.get("media_type", "image/png"), block.get("data", ""))
                        },
                    }
                )
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append({"type": "text", "text": str(block.get("text", ""))})
            elif isinstance(block, dict):
                parts.append(block)
            else:
                parts.append({"type": "text", "text": str(block)})
        converted = dict(m)
        converted["content"] = parts
        out.append(converted)
    return out


def _is_rate_limit(err: Optional[Exception]) -> bool:
    if not isinstance(err, ChatError):
        return False
    if err.status == 429:
        return True
    text = str(err).lower()
    return "tpm" in text or "rpm" in text or "resource pool" in text or "rate limit" in text or "rate_limit" in text


def _is_stream_stall(err: Optional[Exception]) -> bool:
    """A stalled stream already waited a full idle window; retry it once, not six times."""
    return isinstance(err, TimeoutError) and "stalled" in str(err)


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
                    "messages": ([{"role": "system", "content": system}] if system else []) + _to_openai_wire(list(messages)),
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
            if _is_stream_stall(last_error) and attempt >= 1:
                break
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
        raise ChatError("LLM request failed after %d attempts: %s" % (attempt + 1, last_error))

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
            content = m.get("content")
            if isinstance(content, list):
                texts: List[str] = []
                images: List[str] = []
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "image":
                        images.append(str(block.get("data", "")))
                    elif isinstance(block, dict) and block.get("type") == "text":
                        texts.append(str(block.get("text", "")))
                    else:
                        texts.append(str(block))
                m["content"] = "\n".join(texts)
                if images:
                    m["images"] = images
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
                guard = _StreamGuard(self.timeout)
                guard.attach(resp)
                try:
                    for raw_line in resp:
                        guard.check()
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
                        if msg_ev.get("content") or msg_ev.get("thinking") or msg_ev.get("tool_calls"):
                            guard.progress()
                        if self.on_reasoning is not None and (msg_ev.get("thinking") or msg_ev.get("reasoning_content")):
                            self.on_reasoning(msg_ev.get("thinking") or msg_ev.get("reasoning_content"))
                        if self.on_delta is not None and msg_ev.get("content"):
                            self.on_delta(msg_ev["content"])
                        if ev.get("done"):
                            break
                except TimeoutError:
                    raise
                except Exception:
                    if guard.fired:
                        raise TimeoutError(guard._message()) from None
                    raise
                finally:
                    guard.stop()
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
            guard = _StreamGuard(self.timeout)
            guard.attach(resp)
            try:
                for raw_line in resp:
                    guard.check()
                    line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else str(raw_line)
                    line = line.strip()
                    if not line:
                        continue
                    lines.append(line)
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except ValueError:
                        continue
                    choices = chunk.get("choices") or []
                    if chunk.get("usage"):
                        guard.progress()
                    for choice in choices:
                        delta = choice.get("delta") or {}
                        if (
                            delta.get("content")
                            or delta.get("reasoning_content")
                            or delta.get("tool_calls")
                            or choice.get("finish_reason")
                        ):
                            guard.progress()
                        if self.on_reasoning is not None and delta.get("reasoning_content"):
                            self.on_reasoning(delta["reasoning_content"])
                        if self.on_delta is not None and delta.get("content"):
                            self.on_delta(delta["content"])
            except TimeoutError:
                raise
            except Exception:
                if guard.fired:
                    raise TimeoutError(guard._message()) from None
                raise
            finally:
                guard.stop()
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
        usage = dict(turn.get("usage") or {})
        if "text" in turn:
            return AssistantTurn(content=turn["text"], finish_reason="stop", usage=usage)
        calls = []
        for i, (name, args) in enumerate(turn.get("tools", [])):
            calls.append(ToolCall(id="call_%d" % i, name=name, arguments=args, raw_arguments=json.dumps(args)))
        return AssistantTurn(content=turn.get("text", ""), tool_calls=calls, finish_reason="tool_calls", usage=usage)


class AnthropicChatClient(ChatClient):
    """Native Anthropic Messages client (/v1/messages), OpenAI-shaped on the outside.

    The kernel stores messages in OpenAI form (assistant tool_calls + tool roles).
    This client converts them to Anthropic content blocks per request so the
    harness can be benchmarked against an Anthropic-native endpoint with the exact
    same thinking budget, context window and max_tokens as Claude Code.
    """

    def __init__(
        self,
        base_url: str = "",
        api_key: str = "",
        model: str = "",
        timeout: float = 600.0,
        num_ctx: int = 0,
        thinking_budget: int = 0,
        max_retries: int = 5,
        retry_sleep: float = 0.5,
        on_retry: Any = None,
        on_delta: Optional[Any] = None,
        on_reasoning: Optional[Any] = None,
        prompt_cache: Optional[bool] = None,
    ):
        raw_base = (base_url or os.environ.get("AGORA_ANTHROPIC_BASE_URL") or os.environ.get("AGORA_LLM_BASE_URL") or "https://api.anthropic.com").rstrip("/")
        if raw_base.endswith("/messages"):
            self.url = raw_base
            self.base_url = raw_base[: -len("/messages")]
        elif raw_base.endswith("/v1"):
            self.url = raw_base + "/messages"
            self.base_url = raw_base
        else:
            self.url = raw_base + "/v1/messages"
            self.base_url = raw_base + "/v1"
        self.api_key = api_key or os.environ.get("AGORA_LLM_API_KEY") or os.environ.get("ANTHROPIC_API_KEY") or ""
        self.model = model or os.environ.get("AGORA_LLM_MODEL") or ""
        self.timeout = timeout
        self.num_ctx = num_ctx
        self.thinking_budget = max(0, int(thinking_budget or 0))
        self.max_retries = max(0, max_retries)
        self.retry_sleep = max(0.0, retry_sleep)
        self.on_retry = on_retry
        self.on_delta = on_delta
        self.on_reasoning = on_reasoning
        if prompt_cache is None:
            prompt_cache = os.environ.get("AGORA_PROMPT_CACHE", "1").strip().lower() not in ("0", "false", "no", "off")
        self.prompt_cache = bool(prompt_cache)

    def check_model(self, timeout: float = 15.0) -> Dict[str, Any]:
        payload = {
            "model": self.model,
            "max_tokens": 16,
            "messages": [{"role": "user", "content": "ping"}],
            "thinking": {"type": "disabled"},
        }
        try:
            req = urllib.request.Request(self.url, data=json.dumps(payload).encode("utf-8"), headers=self._headers())
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return {"ok": True, "model": self.model, "raw": data}
        except urllib.error.HTTPError as exc:
            return {"ok": False, "error": "HTTP %d: %s" % (exc.code, exc.read()[:160].decode("utf-8", errors="replace"))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
            "x-api-key": self.api_key,
            "Authorization": "Bearer " + self.api_key,
        }

    @staticmethod
    def convert_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for m in messages:
            role = m.get("role")
            if role == "system":
                continue  # kernel passes system separately
            if role == "tool":
                content = m.get("content")
                block = {
                    "type": "tool_result",
                    "tool_use_id": m.get("tool_call_id", ""),
                    "content": content if isinstance(content, str) else json.dumps(content, ensure_ascii=False),
                }
                if out and out[-1].get("role") == "user" and out[-1].get("_tool_batch"):
                    out[-1]["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block], "_tool_batch": True})
                continue
            if role == "assistant":
                blocks: List[Dict[str, Any]] = []
                content = m.get("content")
                if isinstance(content, str) and content:
                    blocks.append({"type": "text", "text": content})
                for tc in m.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    raw_args = fn.get("arguments") or "{}"
                    try:
                        parsed = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                    except ValueError:
                        parsed = {}
                    if not isinstance(parsed, dict):
                        parsed = {"value": parsed}
                    blocks.append({
                        "type": "tool_use",
                        "id": tc.get("id") or "",
                        "name": fn.get("name") or "",
                        "input": parsed,
                    })
                out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "(empty)"}]})
                continue
            # user
            content = m.get("content")
            if isinstance(content, list):
                blocks = []
                for c in content:
                    if isinstance(c, dict) and c.get("type") == "text":
                        blocks.append({"type": "text", "text": c.get("text", "")})
                    elif isinstance(c, dict) and c.get("type") == "image":
                        blocks.append(
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": c.get("media_type", "image/png"),
                                    "data": c.get("data", ""),
                                },
                            }
                        )
                    else:
                        blocks.append({"type": "text", "text": str(c)})
            else:
                blocks = [{"type": "text", "text": str(content or "")}]
            if out and out[-1].get("role") == "user":
                out[-1]["content"].extend(blocks)
            else:
                out.append({"role": "user", "content": blocks})
        for item in out:
            item.pop("_tool_batch", None)
        return out

    @staticmethod
    def convert_tools(tools: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        out = []
        for t in tools or []:
            fn = t.get("function") or t
            schema = fn.get("parameters") or {"type": "object", "properties": {}}
            out.append({
                "name": fn.get("name", ""),
                "description": fn.get("description", ""),
                "input_schema": schema,
            })
        return out

    def _payload(self, messages, tools, system, max_tokens, temperature, stream) -> Dict[str, Any]:
        budget = self.thinking_budget
        max_out = max(256, int(max_tokens))
        if budget and budget >= max_out:
            max_out = budget + 1024
        payload: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_out,
            "temperature": temperature,
            "messages": self.convert_messages(messages),
        }
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = self.convert_tools(tools)
        if budget > 0:
            payload["thinking"] = {"type": "enabled", "budget_tokens": budget}
        else:
            payload["thinking"] = {"type": "disabled"}
        if stream:
            payload["stream"] = True
        if self.prompt_cache:
            self._apply_prompt_cache(payload)
        return payload

    @staticmethod
    def _apply_prompt_cache(payload: Dict[str, Any]) -> None:
        """Mark the stable prefix as an ephemeral prompt cache breakpoint.

        System prompt + tool schemas + the rolling conversation tail are the
        three breakpoints Claude Code uses, so multi-turn tool loops re-read
        the prefix at ~10% of the input price instead of re-prefilling it.
        """
        system = payload.get("system")
        if isinstance(system, str) and system:
            payload["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        tools = payload.get("tools")
        if isinstance(tools, list) and tools and isinstance(tools[-1], dict):
            tools[-1]["cache_control"] = {"type": "ephemeral"}
        messages = payload.get("messages") or []
        if not messages:
            return
        last = messages[-1]
        content = last.get("content")
        if isinstance(content, str) and content:
            last["content"] = [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]
        elif isinstance(content, list) and content and isinstance(content[-1], dict):
            content[-1]["cache_control"] = {"type": "ephemeral"}

    def complete(self, messages, tools=None, system="", max_tokens=4096, temperature=0.2, stream=True) -> AssistantTurn:
        payload = self._payload(messages, tools, system, max_tokens, temperature, stream)
        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                try:
                    if stream:
                        return self._stream(payload)
                    return self._blocking(payload)
                except ChatError as exc:
                    if not (self.prompt_cache and exc.status == 400 and "cache_control" in str(exc).lower()):
                        raise
                    # Gateway rejects cache markers: strip them and resend once.
                    self.prompt_cache = False
                    payload = self._payload(messages, tools, system, max_tokens, temperature, stream)
                    if stream:
                        return self._stream(payload)
                    return self._blocking(payload)
            except ChatError as exc:
                last_error = exc
                if not exc.retryable:
                    raise
            except (urllib.error.URLError, TimeoutError, socket.timeout, http.client.HTTPException, ConnectionError, OSError) as exc:
                last_error = exc
            if _is_stream_stall(last_error) and attempt >= 1:
                break
            if attempt < self.max_retries and self.on_retry is not None:
                try:
                    self.on_retry(attempt + 1, self.max_retries, last_error)
                except Exception:
                    pass
            if attempt < self.max_retries and self.retry_sleep:
                if _is_rate_limit(last_error):
                    raw_after = getattr(last_error, "retry_after", 0.0) if last_error else 0.0
                    base = max(8.0, self.retry_sleep * 16)
                    delay = raw_after if raw_after else min(45.0, base * (2 ** attempt))
                    time.sleep(min(90.0, delay) + random.uniform(0, 1.0))
                else:
                    time.sleep(min(8.0, self.retry_sleep * (2 ** attempt)) + random.uniform(0, self.retry_sleep * 0.2))
        if isinstance(last_error, ChatError):
            raise last_error
        raise ChatError("LLM request failed after %d attempts: %s" % (attempt + 1, last_error))

    def _open(self, payload: Dict[str, Any]):
        req = urllib.request.Request(self.url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=self._headers())
        try:
            return urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            raw = exc.read()[:500].decode("utf-8", errors="replace")
            retry_after = 0.0
            try:
                retry_after = float(exc.headers.get("Retry-After") or 0)
            except (TypeError, ValueError):
                retry_after = 0.0
            raise ChatError("HTTP %d: %s" % (exc.code, raw), retryable=exc.code in RETRYABLE_HTTP, status=exc.code, retry_after=retry_after)

    def _blocking(self, payload: Dict[str, Any]) -> AssistantTurn:
        with self._open(payload) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict) and data.get("type") == "error":
            err = data.get("error") or {}
            raise ChatError("API error: %s" % (err.get("message") or str(data)[:200]), retryable=err.get("type") in ("overloaded_error", "api_error"))
        return self._turn_from_blocks(data.get("content") or [], data.get("stop_reason") or "", data.get("usage") or {})

    def _stream(self, payload: Dict[str, Any]) -> AssistantTurn:
        with self._open(payload) as resp:
            guard = _StreamGuard(self.timeout)
            guard.attach(resp)
            try:
                return self._read_stream(resp, guard)
            finally:
                guard.stop()

    def _read_stream(self, resp: Any, guard: _StreamGuard) -> AssistantTurn:
        text_parts: List[str] = []
        think_parts: List[str] = []
        blocks: Dict[int, Dict[str, Any]] = {}
        finish = ""
        usage: Dict[str, Any] = {}
        try:
            for raw_line in resp:
                guard.check()
                line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else str(raw_line)
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                body = line[5:].strip()
                if not body:
                    continue
                try:
                    ev = json.loads(body)
                except ValueError:
                    continue
                etype = ev.get("type")
                if etype == "message_start":
                    guard.progress()
                    mu = (ev.get("message") or {}).get("usage") or {}
                    usage.update(mu)
                elif etype == "content_block_start":
                    guard.progress()
                    idx = int(ev.get("index", 0))
                    cb = ev.get("content_block") or {}
                    entry = {"type": cb.get("type", "text"), "text": cb.get("text") or "", "thinking": cb.get("thinking") or "", "id": cb.get("id") or "", "name": cb.get("name") or "", "json": ""}
                    blocks[idx] = entry
                    if entry["type"] == "text" and entry["text"] and self.on_delta is not None:
                        self.on_delta(entry["text"])
                elif etype == "content_block_delta":
                    idx = int(ev.get("index", 0))
                    entry = blocks.setdefault(idx, {"type": "text", "text": "", "thinking": "", "id": "", "name": "", "json": ""})
                    d = ev.get("delta") or {}
                    dt = d.get("type")
                    if dt == "text_delta":
                        t = d.get("text") or ""
                        entry["text"] += t
                        text_parts.append(t)
                        if t:
                            guard.progress()
                        if self.on_delta is not None:
                            self.on_delta(t)
                    elif dt == "thinking_delta":
                        t = d.get("thinking") or ""
                        entry["thinking"] += t
                        think_parts.append(t)
                        if t:
                            guard.progress()
                        if self.on_reasoning is not None and t:
                            self.on_reasoning(t)
                    elif dt == "input_json_delta":
                        partial = d.get("partial_json") or ""
                        if partial:
                            entry["json"] += partial
                            guard.progress()
                elif etype == "content_block_stop":
                    guard.progress()
                    idx = int(ev.get("index", 0))
                    entry = blocks.get(idx)
                    if entry and entry.get("type") == "tool_use":
                        raw_json = entry.get("json") or "{}"
                        try:
                            args = json.loads(raw_json)
                        except ValueError:
                            args = {}
                        if not isinstance(args, dict):
                            args = {"value": args}
                        entry["_call"] = ToolCall(id=entry["id"], name=entry["name"], arguments=args, raw_arguments=raw_json)
                elif etype == "message_delta":
                    guard.progress()
                    d = ev.get("delta") or {}
                    if d.get("stop_reason"):
                        finish = d["stop_reason"]
                    if ev.get("usage"):
                        usage.update(ev["usage"])
                elif etype == "error":
                    err = ev.get("error") or {}
                    raise ChatError("stream error: %s" % (err.get("message") or str(err)[:200]), retryable=err.get("type") in ("overloaded_error", "api_error"))
                elif etype == "message_stop":
                    break
        except TimeoutError:
            raise
        except Exception:
            if guard.fired:
                raise TimeoutError(guard._message()) from None
            raise
        content = "".join(e.get("text") or "" for k, e in sorted(blocks.items()) if e.get("type") == "text") or "".join(text_parts)
        reasoning = "".join(e.get("thinking") or "" for k, e in sorted(blocks.items()) if e.get("type") == "thinking") or "".join(think_parts)
        calls = [e["_call"] for k, e in sorted(blocks.items()) if e.get("_call")]
        return AssistantTurn(content=content, reasoning=reasoning, tool_calls=calls, finish_reason=finish, usage=usage)

    @staticmethod
    def _turn_from_blocks(blocks: List[Dict[str, Any]], stop_reason: str, usage: Dict[str, Any]) -> AssistantTurn:
        texts, thinks, calls = [], [], []
        for b in blocks:
            t = b.get("type")
            if t == "text":
                texts.append(b.get("text") or "")
            elif t == "thinking":
                thinks.append(b.get("thinking") or "")
            elif t == "tool_use":
                inp = b.get("input")
                args = inp if isinstance(inp, dict) else {}
                calls.append(ToolCall(id=b.get("id") or "", name=b.get("name") or "", arguments=args, raw_arguments=json.dumps(args, ensure_ascii=False)))
        return AssistantTurn(content="".join(texts), reasoning="".join(thinks), tool_calls=calls, finish_reason=stop_reason, usage=usage)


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
