"""Stability tests: what a daily-driver tool must survive.

These tests pin down behaviour that turns a demo into something a developer
can leave running on a real repository: transient network failures must not
kill a run, compaction must never produce an API-invalid message list, an
interrupted session must resume cleanly, and workspace edits must be undoable.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.agent import Agent  # noqa: E402
from agora.core.chat import AssistantTurn, ChatError, OpenAIChatClient, ToolCall  # noqa: E402
from agora.core.kernel import Kernel, KernelConfig  # noqa: E402


def temp_dir(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FlakyChatClient:
    num_ctx = 0

    def __init__(self, errors, turn=None):
        self.errors = list(errors)
        self.turn = turn or AssistantTurn(content="ok")

    def complete(self, *args, **kwargs):
        if self.errors:
            raise self.errors.pop(0)
        return self.turn


NON_LOCAL_URL = "http://localhost:8000/v1"


class ChatTransportTest(unittest.TestCase):
    def test_retries_transient_chat_errors_then_succeeds(self):
        client = OpenAIChatClient(base_url=NON_LOCAL_URL, model="m", num_ctx=0, max_retries=3, retry_sleep=0)
        fake = FlakyChatClient([ChatError("HTTP 503", retryable=True), ChatError("HTTP 502", retryable=True)])
        with mock.patch.object(client, "_stream", side_effect=lambda payload: fake.complete()):
            turn = client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(turn.content, "ok")
        self.assertEqual(fake.errors, [])

    def test_rate_limit_429_uses_long_backoff_and_retry_after(self):
        import io
        import urllib.error
        from unittest.mock import patch
        client = OpenAIChatClient(base_url=NON_LOCAL_URL, model="m", num_ctx=0, max_retries=2, retry_sleep=0.5)

        def make_http_error(headers=None):
            err = urllib.error.HTTPError("https://example.invalid/v1/chat/completions", 429, "Too Many", headers or {}, io.BytesIO(b'{"error":"tpm"}'))
            return err

        sleeps = []
        with patch("urllib.request.urlopen", side_effect=[make_http_error(), make_http_error({"Retry-After": "12"}), make_http_error()]) as m, \
             patch("time.sleep", side_effect=lambda s: sleeps.append(s)):
            with self.assertRaises(ChatError):
                client.complete([{"role": "user", "content": "hi"}], stream=False)
        self.assertEqual(m.call_count, 3)
        self.assertGreaterEqual(sleeps[0], 8.0)   # long TPM backoff, not 0.5s
        self.assertGreaterEqual(sleeps[1], 12.0)  # honours Retry-After
        self.assertLess(sleeps[1], 13.5)

    def test_non_retryable_401_fails_immediately(self):
        client = OpenAIChatClient(base_url=NON_LOCAL_URL, model="m", num_ctx=0, max_retries=3, retry_sleep=0)
        err = ChatError("HTTP 401", retryable=False)
        with mock.patch.object(client, "_stream", side_effect=err) as m:
            with self.assertRaises(ChatError):
                client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(m.call_count, 1)

    def test_retries_exhausted_raises_chat_error(self):
        client = OpenAIChatClient(base_url=NON_LOCAL_URL, model="m", num_ctx=0, max_retries=2, retry_sleep=0)
        with mock.patch.object(client, "_stream", side_effect=TimeoutError("slow")) as m:
            with self.assertRaises(ChatError):
                client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(m.call_count, 3)

    def test_local_ollama_uses_native_context_and_dict_arguments(self):
        client = OpenAIChatClient(base_url="http://127.0.0.1:11434/v1", model="qwen2.5:3b", num_ctx=12288)
        self.assertTrue(client.native_ollama)
        payload = client._native_payload(
            [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "Read", "arguments": '{"file_path": "a.py"}'}}],
                },
                {"role": "tool", "tool_call_id": "c1", "content": "hi"},
            ],
            None,
            "sys",
            1024,
            0.2,
            False,
        )
        self.assertEqual(payload["options"]["num_ctx"], 12288)
        self.assertEqual(payload["messages"][1]["tool_calls"][0]["function"]["arguments"], {"file_path": "a.py"})

    def test_native_ndjson_stream_assembles_tool_calls(self):
        client = OpenAIChatClient(base_url="http://localhost:11434/v1", model="m", num_ctx=8192)
        lines = [
            json.dumps({"message": {"content": ""}}),
            json.dumps({"message": {"tool_calls": [{"id": "x1", "function": {"index": 0, "name": "Read", "arguments": {"file_path": "a.py"}}}]}}),
            json.dumps({"done": True, "done_reason": "stop", "prompt_eval_count": 10, "eval_count": 4, "message": {}}),
        ]
        with mock.patch.object(client, "_request", return_value=FakeResponse(("\n".join(lines)).encode())):
            turn = client.complete([{"role": "user", "content": "read"}], stream=True)
        self.assertEqual(len(turn.tool_calls), 1)
        self.assertEqual(turn.tool_calls[0].arguments, {"file_path": "a.py"})
        self.assertEqual(turn.usage["prompt_tokens"], 10)

    def test_check_model_catches_missing_model(self):
        client = OpenAIChatClient(base_url="http://localhost:11434/v1", model="missing:9b", num_ctx=0)
        body = json.dumps({"data": [{"id": "qwen2.5:3b"}]}).encode()
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(body)):
            check = client.check_model()
        self.assertFalse(check["ok"])
        self.assertIn("missing:9b", check["error"])


class KernelStabilityTest(unittest.TestCase):
    def setUp(self):
        self.project = temp_dir("agora-stab-proj-")
        self.home = temp_dir("agora-stab-home-")
        self.agent = Agent(self.home, name="stab")

    def kernel(self, script, **cfg):
        config = KernelConfig(working_dir=self.project, **cfg)
        from agora.core.chat import ScriptedChatClient

        return Kernel(agent=self.agent, config=config, client=ScriptedChatClient(script))

    @staticmethod
    def assert_protocol_valid(testcase: unittest.TestCase, messages):
        for i, msg in enumerate(messages):
            if msg.get("role") == "tool":
                # walk back to find an assistant owning this tool_call_id
                tid = msg.get("tool_call_id")
                found = False
                j = i - 1
                while j >= 0 and messages[j].get("role") in ("assistant", "tool"):
                    if messages[j].get("role") == "assistant" and any(
                        tc.get("id") == tid for tc in (messages[j].get("tool_calls") or [])
                    ):
                        found = True
                        break
                    if messages[j].get("role") == "assistant":
                        break
                    j -= 1
                testcase.assertTrue(found, "orphan tool message at index %d" % i)

    def test_compaction_never_splits_tool_calls_from_results(self):
        (self.project / "a.txt").write_text("hello\n", encoding="utf-8")
        script = []
        for turn in range(6):
            script.append({"tools": [("Read", {"file_path": "a.txt", "limit": 50 + turn})]})
        script.append({"text": "finished"})
        script.insert(0, {"text": "summary of earlier turns"})
        kernel = self.kernel(script, compact_at=300)
        result = kernel.run("read the file several times")
        self.assertGreaterEqual(result.compactions, 1)
        self.assert_protocol_valid(self, kernel.messages)
        # summary turn is scripted once; verify remaining structure has no leading orphan tools
        non_tool_tail = [i for i, m in enumerate(kernel.messages) if m["role"] != "tool"]
        self.assertTrue(kernel.messages)

    def test_token_budget_triggers_compaction_before_context_overflow(self):
        (self.project / "a.txt").write_text("word " * 4000, encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "a.txt"})]},
            {"text": "summary"},
            {"text": "done"},
        ]
        kernel = self.kernel(script, compact_at=10_000_000, context_tokens=4096, max_output_tokens=1024)
        result = kernel.run("read it")
        self.assertGreaterEqual(result.compactions, 1)
        self.assert_protocol_valid(self, kernel.messages)

    def test_session_persists_tool_messages_and_resumes(self):
        (self.project / "a.txt").write_text("value = 42\n", encoding="utf-8")
        k1 = self.kernel(
            [{"tools": [("Read", {"file_path": "a.txt"})]}, {"text": "value is 42"}]
        )
        r1 = k1.run("read the value")
        self.assertTrue(r1.ok)

        k2 = self.kernel([{"text": "the value is still 42"}], session_id=k1.session_id)
        k2.session_file = k1.session_file
        count = k2.load_session(k1.session_file)
        self.assertGreaterEqual(count, 3)
        self.assertTrue(any(m.get("role") == "tool" and "42" in str(m.get("content")) for m in k2.messages))
        r2 = k2.run("what was the value?")
        self.assertTrue(r2.ok)

    def test_resume_repairs_dangling_tool_calls(self):
        sf = self.home / "sessions" / "broken.jsonl"
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text(
            json.dumps({"type": "message", "message": {"role": "user", "content": "go"}}) + "\n"
            + json.dumps({
                "type": "message",
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"id": "tc1", "type": "function", "function": {"name": "Bash", "arguments": "{}"}}],
                },
            }) + "\n",
            encoding="utf-8",
        )
        k = self.kernel([{"text": "recovered"}], session_id="broken")
        k.session_file = sf
        k.load_session(sf)
        self.assert_protocol_valid(self, k.messages)
        self.assertTrue(k.messages[-1].get("role") == "tool")

    def test_ctrl_c_during_tool_returns_cleanly_and_closes_tool_calls(self):
        def interrupting(args, ctx):
            raise KeyboardInterrupt

        script = [{"tools": [("Bash", {"command": "sleep 5"})]}, {"text": "should not be needed"}]
        kernel = self.kernel(script)
        for i, t in enumerate(kernel.tools):
            if t.name == "Bash":
                from agora.core.devtools import DevTool

                kernel.tools[i] = DevTool(name="Bash", description=t.description, schema=t.schema, handler=interrupting, destructive=True)
        kernel.by_name = {t.name: t for t in kernel.tools}
        result = kernel.run("run a long command")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "interrupted by user")
        self.assert_protocol_valid(self, kernel.messages)
        self.assertTrue(self.agent.trace.events("kernel.done"))

    def test_llm_chat_error_ends_run_without_traceback(self):
        kernel = self.kernel([])
        kernel.client = FlakyChatClient([ChatError("endpoint unreachable")])
        result = kernel.run("do work")
        self.assertFalse(result.ok)
        self.assertIn("llm_error:", result.reason)
        self.assertTrue(self.agent.trace.events("kernel.done"))

    def test_malformed_tool_json_arguments_are_not_executed(self):
        from agora.core.chat import ScriptedChatClient
        from agora.core.kernel import Kernel as K

        class RawArgsClient(ScriptedChatClient):
            def complete(self, *a, **kw):
                return AssistantTurn(tool_calls=[ToolCall(id="bad1", name="Bash", arguments={"__raw": "{broken"})])

        kernel = Kernel(agent=self.agent, config=KernelConfig(working_dir=self.project, max_iterations=2), client=RawArgsClient([]))
        result = kernel.run("run command")
        self.assertFalse(result.steps[0].ok)
        self.assertIn("valid JSON", result.steps[0].error)

    def test_snapshot_rollback_restores_edit_write_and_bash_changes(self):
        target = self.project / "app.py"
        target.write_text("old\n", encoding="utf-8")
        victim = self.project / "sub"
        victim.mkdir()
        (victim / "data.txt").write_text("keep me\n", encoding="utf-8")
        git_cfg = self.project / ".git"
        git_cfg.mkdir()
        (git_cfg / "config").write_text("original-git\n", encoding="utf-8")

        script = [
            {"tools": [("Read", {"file_path": "app.py"})]},
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "old", "new_string": "changed"})]},
            {
                "tools": [
                    ("Write", {"file_path": "new_file.txt", "content": "brand new"}),
                    ("Bash", {"command": "rm sub/data.txt; printf new >> .git/config; printf bash > bash_created.txt"}),
                ]
            },
            {"text": "done"},
        ]
        kernel = self.kernel(script, snapshot=True, max_iterations=4)
        kernel.run("clean up things")
        self.assertEqual(target.read_text(), "changed\n")
        self.assertFalse((victim / "data.txt").exists())
        self.assertTrue((self.project / "new_file.txt").exists())
        self.assertEqual((git_cfg / "config").read_text(), "original-git\nnew")

        rb = kernel.rollback()
        self.assertTrue(rb["ok"], rb)
        self.assertEqual(target.read_text(), "old\n")
        self.assertEqual((victim / "data.txt").read_text(), "keep me\n")
        self.assertFalse((self.project / "new_file.txt").exists())
        self.assertFalse((self.project / "bash_created.txt").exists())
        # .git internals are never touched by snapshot/rollback
        self.assertEqual((git_cfg / "config").read_text(), "original-git\nnew")
        self.assertTrue(self.agent.trace.events("workspace.rollback"))

    def test_fresh_snapshot_object_from_disk_restores_instead_of_deleting(self):
        from agora.core.checkpoint import WorkspaceSnapshot

        f = self.project / "keep.py"
        f.write_text("before\n", encoding="utf-8")
        store = self.home / "checkpoints" / "s-disk"
        original = WorkspaceSnapshot(self.project, store)
        original.capture()

        f.write_text("after\n", encoding="utf-8")
        (self.project / "created.py").write_text("tmp", encoding="utf-8")

        # Simulate a separate `agora rollback` process constructing a new object.
        fresh = WorkspaceSnapshot(self.project, store)
        before = fresh.diff()
        self.assertEqual(before["modified"], ["keep.py"])
        self.assertEqual(before["created"], ["created.py"])
        res = fresh.restore()
        self.assertTrue(res["clean"], res)
        self.assertEqual(f.read_text(), "before\n")
        self.assertFalse((self.project / "created.py").exists())

    def test_missing_manifest_refuses_destructive_restore(self):
        from agora.core.checkpoint import WorkspaceSnapshot

        f = self.project / "untouched.py"
        f.write_text("stay\n", encoding="utf-8")
        snap = WorkspaceSnapshot(self.project, self.home / "checkpoints" / "nonexistent")
        res = snap.restore()
        self.assertFalse(res["clean"])
        self.assertEqual(f.read_text(), "stay\n")

    def test_on_retry_callback_fires_on_transient_failures(self):
        calls = []
        client = OpenAIChatClient(
            base_url=NON_LOCAL_URL,
            model="m",
            num_ctx=0,
            max_retries=2,
            retry_sleep=0,
            on_retry=lambda a, t, e: calls.append((a, t)),
        )
        with mock.patch.object(client, "_stream", side_effect=[ChatError("503", retryable=True), AssistantTurn(content="ok")]):
            turn = client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(turn.content, "ok")
        self.assertEqual(calls, [(1, 2)])

    def test_on_step_callback_streams_in_order(self):
        (self.project / "a.txt").write_text("hello\n", encoding="utf-8")
        kernel = self.kernel([{"tools": [("Read", {"file_path": "a.txt"})]}, {"text": "done"}])
        seen = []
        kernel.on_step = lambda s: seen.append((s.index, s.tool))
        kernel.run("read")
        self.assertEqual(seen, [(1, "Read")])

    def test_repeated_identical_failures_circuit_broken(self):
        (self.project / "a.txt").write_text("abc\n", encoding="utf-8")
        bad_edit = {"tools": [("Edit", {"file_path": "a.txt", "old_string": "zzz_missing", "new_string": "q"})]}
        script = [{"tools": [("Read", {"file_path": "a.txt"})]}] + [bad_edit for _ in range(5)] + [{"text": "stopped"}] * 8
        result = self.kernel(script, max_iterations=8).run("edit the file")
        blocked = [s for s in result.steps if "[blocked]" in s.error]
        self.assertGreaterEqual(len(blocked), 2)

    def test_all_lesson_rules_produce_titles_without_keyerror(self):
        from agora.core.lessons import LESSON_RULES, LessonMiner

        class FakeEvent:
            kind = "kernel.step"

            def __init__(self, text):
                self.payload = {"ok": False, "error": text, "output": ""}

        samples = [
            "old_string not found",
            "Traceback AssertionError FAILED",
            "destructive and was not authorised",
            "No such file or directory",
            "exit 127 command not found",
            "Command timed out",
        ]
        lessons = LessonMiner(self.agent.skills).mine([FakeEvent(t) for t in samples])
        self.assertGreaterEqual(len(lessons), 5)
        self.assertTrue(all(l.title for l in lessons))
        promoted = LessonMiner(self.agent.skills).promote(lessons)
        self.assertEqual(len(promoted), len(lessons))
        # ensure every rule definition itself carries a title
        self.assertTrue(all(rule.get("title") for rule in LESSON_RULES))

    def test_edit_by_line_reports_new_length_and_context(self):
        target = self.project / "lines.py"
        target.write_text("".join("line%d\n" % i for i in range(1, 11)), encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "lines.py"})]},
            {"tools": [("Edit", {"file_path": "lines.py", "line_start": 5, "new_string": "line5_new\nline5_extra"})]},
            {"text": "ok"},
        ]
        result = self.kernel(script).run("edit lines")
        self.assertIn("file now has 11 lines", result.steps[1].output)
        self.assertIn("4\tline4", result.steps[1].output)
        self.assertIn("8\tline7", result.steps[1].output)


class CliParserTest(unittest.TestCase):
    def test_code_and_rollback_flags_parse(self):
        from agora.cli import build_parser

        parser = build_parser()
        args = parser.parse_args(["code", "--resume", "sess_x", "--no-snapshot", "--num-ctx", "8192", "--cwd", "/tmp"])
        self.assertEqual(args.cmd, "code")
        self.assertEqual(args.task, "")
        self.assertEqual(args.resume, "sess_x")
        self.assertTrue(args.no_snapshot)
        self.assertEqual(args.num_ctx, 8192)

        rb = parser.parse_args(["rollback", "sess_x", "--cwd", "/tmp/proj"])
        self.assertEqual(rb.cmd, "rollback")
        self.assertEqual(rb.session_id, "sess_x")

    def test_question_about_past_edit_is_not_treated_as_change_task(self):
        from agora.core.kernel import CHANGE_RE

        self.assertFalse(bool(CHANGE_RE.search("刚才你改了哪个函数？只回答函数名。")))
        self.assertTrue(bool(CHANGE_RE.search("请修改 add 函数让它返回两数之和")))


if __name__ == "__main__":
    unittest.main()
