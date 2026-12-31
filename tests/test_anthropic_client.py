"""AnthropicChatClient: message conversion, payload, SSE and blocking parsing."""
import json
import unittest
from unittest import mock

from agora.core.chat import AnthropicChatClient, AssistantTurn, ChatError


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        for line in self.payload.splitlines():
            yield (line + "\n").encode("utf-8")

    def read(self):
        return self.payload.encode("utf-8")


class AnthropicClientTest(unittest.TestCase):
    def test_url_resolution(self):
        self.assertEqual(AnthropicChatClient(base_url="https://token.sensenova.cn").url, "https://token.sensenova.cn/v1/messages")
        self.assertEqual(AnthropicChatClient(base_url="https://api.anthropic.com/v1").url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(AnthropicChatClient(base_url="https://x.test/v1/messages").url, "https://x.test/v1/messages")

    def test_convert_messages_groups_tool_results_into_user_blocks(self):
        msgs = [
            {"role": "user", "content": "do it"},
            {"role": "assistant", "content": "ok", "tool_calls": [
                {"id": "t1", "function": {"name": "Read", "arguments": '{"file_path": "a.py"}'}},
                {"id": "t2", "function": {"name": "Bash", "arguments": "{broken"}},
            ]},
            {"role": "tool", "tool_call_id": "t1", "content": "file body"},
            {"role": "tool", "tool_call_id": "t2", "content": "ran"},
            {"role": "user", "content": "continue"},
        ]
        out = AnthropicChatClient.convert_messages(msgs)
        self.assertEqual([m["role"] for m in out], ["user", "assistant", "user"])
        self.assertEqual(out[0]["content"], [{"type": "text", "text": "do it"}])
        asst = out[1]["content"]
        self.assertEqual([b["type"] for b in asst], ["text", "tool_use", "tool_use"])
        self.assertEqual(asst[1]["input"], {"file_path": "a.py"})
        self.assertEqual(asst[2]["input"], {})
        last = out[2]["content"]
        self.assertEqual([b["type"] for b in last], ["tool_result", "tool_result", "text"])
        self.assertEqual(last[0]["tool_use_id"], "t1")
        self.assertEqual(last[2]["text"], "continue")
        for m in out:
            self.assertNotIn("_tool_batch", m)

    def test_convert_tools_uses_input_schema(self):
        tools = [{"type": "function", "function": {"name": "Grep", "description": "search", "parameters": {"type": "object"}}}]
        out = AnthropicChatClient.convert_tools(tools)
        self.assertEqual(out[0]["name"], "Grep")
        self.assertEqual(out[0]["input_schema"], {"type": "object"})
        self.assertNotIn("function", out[0])

    def test_payload_thinking_budget_and_max_tokens(self):
        c = AnthropicChatClient(base_url="https://x.test", model="m", thinking_budget=8000, prompt_cache=False)
        p = c._payload([{"role": "user", "content": "hi"}], None, "sys", 4096, 0.2, False)
        self.assertEqual(p["thinking"], {"type": "enabled", "budget_tokens": 8000})
        self.assertGreaterEqual(p["max_tokens"], 8000 + 1024)
        self.assertEqual(p["system"], "sys")
        self.assertNotIn("stream", p)
        c.thinking_budget = 0
        self.assertEqual(c._payload([{"role": "user", "content": "hi"}], None, "", 4096, 0.2, False)["thinking"], {"type": "disabled"})

    def test_prompt_cache_marks_system_tools_and_tail(self):
        c = AnthropicChatClient(base_url="https://x.test", model="m", prompt_cache=True)
        tools = [
            {"type": "function", "function": {"name": "Read", "parameters": {"type": "object"}}},
            {"type": "function", "function": {"name": "Bash", "parameters": {"type": "object"}}},
        ]
        msgs = [
            {"role": "user", "content": "fix it"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "t1", "function": {"name": "Read", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "t1", "content": "body"},
        ]
        p = c._payload(msgs, tools, "sys prompt", 4096, 0.2, True)
        self.assertEqual(
            p["system"],
            [{"type": "text", "text": "sys prompt", "cache_control": {"type": "ephemeral"}}],
        )
        self.assertNotIn("cache_control", p["tools"][0])
        self.assertEqual(p["tools"][-1]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(p["messages"][-1]["content"][-1]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("cache_control", p["messages"][0]["content"][0])

    def test_prompt_cache_string_last_message_is_wrapped(self):
        c = AnthropicChatClient(base_url="https://x.test", model="m", prompt_cache=True)
        p = c._payload([{"role": "user", "content": "hi"}], None, "", 256, 0.2, False)
        self.assertEqual(
            p["messages"][-1]["content"],
            [{"type": "text", "text": "hi", "cache_control": {"type": "ephemeral"}}],
        )

    def test_prompt_cache_disabled_by_env_and_flag(self):
        with mock.patch.dict("os.environ", {"AGORA_PROMPT_CACHE": "0"}):
            c = AnthropicChatClient(base_url="https://x.test", model="m")
        self.assertFalse(c.prompt_cache)
        p = c._payload([{"role": "user", "content": "hi"}], None, "sys", 256, 0.2, False)
        self.assertEqual(p["system"], "sys")
        self.assertEqual(p["messages"][-1]["content"], [{"type": "text", "text": "hi"}])
        self.assertFalse(AnthropicChatClient(base_url="https://x.test", model="m", prompt_cache=False).prompt_cache)

    def test_gateway_rejecting_cache_markers_falls_back_once(self):
        c = AnthropicChatClient(base_url="https://x.test", model="m", prompt_cache=True, max_retries=0)
        seen = []

        def fake_stream(payload):
            seen.append(payload)
            if "cache_control" in json.dumps(payload):
                raise ChatError("HTTP 400: unknown field cache_control", status=400)
            return AssistantTurn(content="ok")

        with mock.patch.object(c, "_stream", side_effect=fake_stream):
            turn = c.complete([{"role": "user", "content": "hi"}], None, "sys", 256, 0.2, True)
        self.assertEqual(turn.content, "ok")
        self.assertFalse(c.prompt_cache)
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0]["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(seen[1]["system"], "sys")

    def test_streaming_sse_assembles_thinking_text_and_tool_calls(self):
        events = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 120, "output_tokens": 1}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "let me "}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "think"}},
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Calling"}},
            {"type": "content_block_stop", "index": 1},
            {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "id": "call_1", "name": "Read"}},
            {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"file'}},
            {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '_path": "a.py"}'}},
            {"type": "content_block_stop", "index": 2},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 64}},
        ]
        sse = "".join("event: x\ndata: %s\n\n" % json.dumps(e) for e in events)
        c = AnthropicChatClient(base_url="https://x.test", model="m")
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(sse)):
            turn = c.complete([{"role": "user", "content": "hi"}], tools=[], system="", max_tokens=1024, stream=True)
        self.assertEqual(turn.content, "Calling")
        self.assertEqual(turn.reasoning, "let me think")
        self.assertEqual(len(turn.tool_calls), 1)
        self.assertEqual(turn.tool_calls[0].name, "Read")
        self.assertEqual(turn.tool_calls[0].arguments, {"file_path": "a.py"})
        self.assertEqual(turn.finish_reason, "tool_use")
        self.assertEqual(turn.usage.get("input_tokens"), 120)
        self.assertEqual(turn.usage.get("output_tokens"), 64)


class StreamStallTest(unittest.TestCase):
    def _clock(self, base, step):
        state = {"n": 0}

        def fake_monotonic():
            state["n"] += 1
            return base + state["n"] * step

        return fake_monotonic

    def test_guard_raises_once_progress_stops(self):
        from agora.core.chat import _StreamGuard

        guard = _StreamGuard(30.0)
        start = guard.last
        with mock.patch("agora.core.chat.time.monotonic", return_value=start + 29.0):
            guard.check()  # within the limit
        with mock.patch("agora.core.chat.time.monotonic", return_value=start + 31.0):
            with self.assertRaises(TimeoutError):
                guard.check()
        with mock.patch("agora.core.chat.time.monotonic", return_value=start + 31.0):
            guard.progress()  # content arrived: clock resets
            guard.check()

    def test_anthropic_stream_aborts_on_endless_pings(self):
        import time as _time

        sse = 'event: ping\ndata: {"type": "ping"}\n' * 4
        client = AnthropicChatClient(base_url="https://x.test", api_key="k", model="m", timeout=30)
        with mock.patch("agora.core.chat.time.monotonic", side_effect=self._clock(_time.monotonic(), 20.0)):
            with mock.patch.object(client, "_open", return_value=FakeResponse(sse)):
                with self.assertRaises(TimeoutError):
                    client._stream({})

    def test_anthropic_stream_completes_when_content_keeps_flowing(self):
        import time as _time

        events = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "ok"}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
        ]
        sse = "".join("event: x\ndata: %s\n" % json.dumps(e) for e in events)
        client = AnthropicChatClient(base_url="https://x.test", api_key="k", model="m", timeout=30)
        with mock.patch("agora.core.chat.time.monotonic", side_effect=self._clock(_time.monotonic(), 8.0)):
            with mock.patch.object(client, "_open", return_value=FakeResponse(sse)):
                turn = client._stream({})
        self.assertEqual(turn.content, "ok")
        self.assertEqual(turn.finish_reason, "end_turn")

    def test_openai_stream_aborts_on_keepalive_comments(self):
        import time as _time
        from agora.core.chat import OpenAIChatClient

        client = OpenAIChatClient(base_url="http://127.0.0.1:9/v1", api_key="k", model="m", timeout=30)
        with mock.patch("agora.core.chat.time.monotonic", side_effect=self._clock(_time.monotonic(), 20.0)):
            with mock.patch.object(client, "_request", return_value=FakeResponse(": keep-alive\n" * 4)):
                with self.assertRaises(TimeoutError):
                    client._stream({})

    def test_anthropic_stream_aborts_on_empty_deltas(self):
        """Non-ping events that carry no content must not reset the idle clock."""
        import time as _time

        ev = {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": ""}}
        sse = "".join("data: %s\n" % json.dumps(ev) for _ in range(4))
        client = AnthropicChatClient(base_url="https://x.test", api_key="k", model="m", timeout=30)
        with mock.patch("agora.core.chat.time.monotonic", side_effect=self._clock(_time.monotonic(), 20.0)):
            with mock.patch.object(client, "_open", return_value=FakeResponse(sse)):
                with self.assertRaises(TimeoutError):
                    client._stream({})

    def test_openai_stream_aborts_on_empty_delta_chunks(self):
        import time as _time
        from agora.core.chat import OpenAIChatClient

        client = OpenAIChatClient(base_url="http://127.0.0.1:9/v1", api_key="k", model="m", timeout=30)
        line = 'data: {"choices": [{"delta": {}}]}\n'
        with mock.patch("agora.core.chat.time.monotonic", side_effect=self._clock(_time.monotonic(), 20.0)):
            with mock.patch.object(client, "_request", return_value=FakeResponse(line * 4)):
                with self.assertRaises(TimeoutError):
                    client._stream({})


class HangingResponse:
    """A response whose iterator blocks forever until the guard closes it."""

    def __init__(self):
        import threading

        self.closed = threading.Event()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        self.closed.wait(5.0)
        raise OSError("connection aborted")

    def close(self):
        self.closed.set()


class StreamWatchdogTest(unittest.TestCase):
    def test_watchdog_closes_a_response_that_never_sends_a_line(self):
        import threading
        import time
        from agora.core import chat as chat_mod

        guard = chat_mod._StreamGuard(30.0)
        guard.idle_limit = 0.05
        resp = HangingResponse()
        guard.attach(resp)
        started = time.monotonic()
        while not guard.fired and time.monotonic() - started < 3.0:
            time.sleep(0.01)
        closed = resp.closed.wait(1.0)
        guard.stop()
        self.assertTrue(guard.fired)
        self.assertTrue(closed)
        with self.assertRaises(TimeoutError):
            guard.check()

    def test_stream_turns_a_watchdog_abort_into_timeout(self):
        from agora.core import chat as chat_mod

        real_guard = chat_mod._StreamGuard

        def fast_guard(limit):
            guard = real_guard(limit)
            guard.idle_limit = 0.05
            return guard

        client = AnthropicChatClient(base_url="https://x.test", api_key="k", model="m", timeout=30)
        with mock.patch("agora.core.chat._StreamGuard", side_effect=fast_guard):
            with mock.patch.object(client, "_open", return_value=HangingResponse()):
                with self.assertRaises(TimeoutError) as ctx:
                    client._stream({})
        self.assertIn("stalled", str(ctx.exception))

    def test_progress_keeps_the_watchdog_quiet(self):
        import time
        from agora.core import chat as chat_mod

        guard = chat_mod._StreamGuard(30.0)
        guard.idle_limit = 0.1
        resp = HangingResponse()
        guard.attach(resp)
        for _ in range(4):
            time.sleep(0.04)
            guard.progress()
        guard.stop()
        self.assertFalse(guard.fired)
        self.assertFalse(resp.closed.is_set())

    def test_watchdog_fires_when_stream_exceeds_wall_limit(self):
        """Endless content that never finishes still has to die eventually."""
        import time
        from agora.core import chat as chat_mod

        guard = chat_mod._StreamGuard(30.0)
        guard.idle_limit = 0.2
        guard.wall_limit = 0.1
        resp = HangingResponse()
        guard.attach(resp)
        started = time.monotonic()
        while not guard.fired and time.monotonic() - started < 3.0:
            guard.progress()
            time.sleep(0.01)
        guard.stop()
        self.assertTrue(guard.fired)
        self.assertIn("without finishing", guard._message())


class StreamTerminationTest(unittest.TestCase):
    """The transport must end on the protocol terminator, not on EOF.

    Gateways using HTTP keep-alive can hold the connection open after the last
    SSE event; waiting for EOF then hangs the session forever.
    """

    def test_anthropic_stops_at_message_stop_without_eof(self):
        from agora.core import chat as chat_mod

        events = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "done"}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
            {"type": "message_stop"},
        ]
        sse = "".join("event: x\ndata: %s\n" % json.dumps(e) for e in events)

        class OpenEnded(FakeResponse):
            def __iter__(self):
                yield from super().__iter__()
                raise AssertionError("stream read past message_stop")

        client = AnthropicChatClient(base_url="https://x.test", api_key="k", model="m", timeout=30)
        with mock.patch.object(client, "_open", return_value=OpenEnded(sse)):
            turn = client._stream({})
        self.assertEqual(turn.content, "done")
        self.assertEqual(turn.finish_reason, "end_turn")

    def test_openai_stops_at_done_marker_without_eof(self):
        from agora.core.chat import OpenAIChatClient

        lines = [
            'data: {"choices": [{"delta": {"content": "hi"}}]}',
            'data: {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"total_tokens": 3}}',
            "data: [DONE]",
        ]

        class OpenEnded(FakeResponse):
            def __iter__(self):
                yield from super().__iter__()
                raise AssertionError("stream read past [DONE]")

        client = OpenAIChatClient(base_url="http://127.0.0.1:9/v1", api_key="k", model="m", timeout=30)
        with mock.patch.object(client, "_request", return_value=OpenEnded("\n".join(lines) + "\n")):
            turn = client._stream({})
        self.assertEqual(turn.content, "hi")
        self.assertEqual(turn.finish_reason, "stop")


class StreamAbortTransportTest(unittest.TestCase):
    """The watchdog must reach the raw socket for every urllib response shape."""

    def test_abort_shuts_down_an_sslsocket_like_raw(self):
        import time
        from agora.core import chat as chat_mod

        class TlsSock:
            def __init__(self):
                self.shutdown_calls = 0
                self.closed = False

            def shutdown(self, how):
                self.shutdown_calls += 1

            def close(self):
                self.closed = True

        class TlsResponse:
            """Mimics HTTPSResponse: fp.raw is the socket itself, no _sock."""

            def __init__(self):
                self.fp = type("FP", (), {"raw": TlsSock()})()
                self.closed = False

            def close(self):
                self.closed = True

        guard = chat_mod._StreamGuard(30.0)
        guard.idle_limit = 0.05
        resp = TlsResponse()
        guard.attach(resp)
        started = time.monotonic()
        while not guard.fired and time.monotonic() - started < 3.0:
            time.sleep(0.01)
        guard.stop()
        self.assertTrue(guard.fired)
        self.assertEqual(resp.fp.raw.shutdown_calls, 1)
        self.assertTrue(resp.fp.raw.closed)
        self.assertTrue(resp.closed)


class StallRetryCapTest(unittest.TestCase):
    def test_anthropic_stalled_stream_is_retried_once(self):
        from agora.core.chat import ChatError as ArenaChatError

        client = AnthropicChatClient(
            base_url="https://x.test", api_key="k", model="m", timeout=30, max_retries=5, retry_sleep=0
        )
        calls = []

        def stalled(payload):
            calls.append(1)
            raise TimeoutError("LLM stream stalled: no content for 30s (limit 30s)")

        with mock.patch.object(client, "_stream", side_effect=stalled):
            with self.assertRaises(ArenaChatError) as ctx:
                client.complete([{"role": "user", "content": "hi"}], max_tokens=16)
        self.assertEqual(len(calls), 2)
        self.assertIn("2 attempts", str(ctx.exception))

    def test_openai_stalled_stream_is_retried_once(self):
        from agora.core.chat import ChatError as ArenaChatError
        from agora.core.chat import OpenAIChatClient

        client = OpenAIChatClient(
            base_url="http://127.0.0.1:9/v1", api_key="k", model="m", timeout=30, max_retries=5, retry_sleep=0
        )
        calls = []

        def stalled(payload):
            calls.append(1)
            raise TimeoutError("LLM stream stalled: no content for 30s (limit 30s)")

        with mock.patch.object(client, "_stream", side_effect=stalled):
            with self.assertRaises(ArenaChatError) as ctx:
                client.complete([{"role": "user", "content": "hi"}], max_tokens=16)
        self.assertEqual(len(calls), 2)
        self.assertIn("2 attempts", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
