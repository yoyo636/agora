"""Fixed per-turn prompt footprint: parser and component accounting of captured requests."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))

import prompt_footprint  # noqa: E402


class FootprintAccountingTest(unittest.TestCase):
    def test_anthropic_request_is_split_into_system_tools_and_conversation(self):
        payload = {
            "model": "m",
            "system": [{"type": "text", "text": "be brief", "cache_control": {"type": "ephemeral"}}],
            "tools": [{"name": "Read", "description": "read a file", "input_schema": {"type": "object"}}],
            "messages": [{"role": "user", "content": "do the thing"}],
        }
        raw = json.dumps(payload).encode("utf-8")
        summary = prompt_footprint.summarize_request(payload, len(raw))
        self.assertEqual(summary["protocol"], "anthropic")
        self.assertEqual(summary["system_chars"], len("be brief"))
        self.assertEqual(summary["tools_count"], 1)
        self.assertEqual(summary["tool_names"], ["Read"])
        self.assertEqual(summary["conversation_messages"], 1)
        self.assertEqual(summary["conversation_chars"], len("do the thing"))
        self.assertEqual(summary["cache_control_markers"], 1)
        self.assertEqual(
            summary["est_fixed_tokens"],
            prompt_footprint.token_estimate("be brief")
            + prompt_footprint.token_estimate(json.dumps(payload["tools"], ensure_ascii=False)),
        )
        self.assertEqual(summary["request_bytes"], len(raw))

    def test_openai_system_message_is_not_counted_as_conversation(self):
        payload = {
            "model": "m",
            "messages": [
                {"role": "system", "content": "rules"},
                {"role": "user", "content": "task"},
            ],
        }
        raw = json.dumps(payload).encode("utf-8")
        summary = prompt_footprint.summarize_request(payload, len(raw))
        self.assertEqual(summary["tool_names"], [])
        self.assertEqual(summary["conversation_messages"], 1)
        self.assertEqual(summary["conversation_chars"], len("task"))

    def test_parse_request_survives_non_json_bodies(self):
        summary = prompt_footprint.parse_request(b"not json")
        self.assertEqual(summary, {"protocol": "unparsed", "request_bytes": 8})

    def test_sanitize_redacts_tokens_and_local_paths(self):
        cleaned = prompt_footprint.sanitize({"k": "sk-abcdef123456", "workdir": "/Users/someone/x"})
        self.assertNotIn("sk-abcdef", cleaned["k"])
        self.assertIn("/Users/<user>", cleaned["workdir"])
        self.assertEqual(cleaned["workdir"], cleaned["workdir"])


if __name__ == "__main__":
    unittest.main()
