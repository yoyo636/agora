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


if __name__ == "__main__":
    unittest.main()
