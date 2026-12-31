import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent
from agora.core.chat import ScriptedChatClient
from agora.core.container import ContainerSandbox, SandboxUnavailable
from agora.core.kernel import Kernel, KernelConfig
from agora.core.runtime import tool_process_start
from agora.core.devtools import ToolContext


class ContainerSandboxTest(unittest.TestCase):
    def setUp(self):
        self.wd = Path(tempfile.mkdtemp(prefix="agora-sbx-wd-"))
        self.home = Path(tempfile.mkdtemp(prefix="agora-sbx-home-"))

    def _sandbox(self, **kw):
        kw.setdefault("binary", "/usr/bin/docker")
        kw.setdefault("user", "1000:1000")
        return ContainerSandbox(runtime="docker", workspace=self.wd, **kw)

    def test_build_command_locks_down_the_container(self):
        sbx = self._sandbox()
        argv = sbx.build_command("echo hi", name="agora-sbx-test")
        self.assertEqual(argv[0], "/usr/bin/docker")
        self.assertEqual(argv[1:5], ["run", "--rm", "-i", "--name"])
        self.assertEqual(argv[5], "agora-sbx-test")
        joined = " ".join(argv)
        self.assertIn("--workdir /work", joined)
        self.assertIn("--volume %s:/work" % self.wd.resolve(), joined)
        self.assertIn("--cap-drop=ALL", argv)
        self.assertIn("--security-opt=no-new-privileges", argv)
        self.assertEqual(argv[argv.index("--pids-limit") + 1], "256")
        self.assertEqual(argv[argv.index("--memory") + 1], "1g")
        self.assertEqual(argv[argv.index("--cpus") + 1], "2")
        self.assertEqual(argv[argv.index("--user") + 1], "1000:1000")
        self.assertEqual(argv[argv.index("--network") + 1], "none")
        self.assertIn("HOME=/tmp", argv)
        self.assertIn("TMPDIR=/tmp", argv)
        self.assertEqual(argv[-4:], ["python:3.12-slim", "sh", "-c", "echo hi"])

    def test_network_allowed_omits_the_none_flag(self):
        argv = self._sandbox(network=True, image="my/image:1").build_command("curl x")
        self.assertNotIn("--network", argv)
        self.assertNotIn("none", argv)
        self.assertEqual(argv[-4:], ["my/image:1", "sh", "-c", "curl x"])

    def test_unknown_runtime_and_missing_binary_fail_closed(self):
        with self.assertRaises(SandboxUnavailable):
            ContainerSandbox(runtime="lxc", workspace=self.wd, binary="/bin/true")
        with mock.patch("agora.core.container.shutil.which", return_value=None):
            with self.assertRaises(SandboxUnavailable) as ctx:
                ContainerSandbox(runtime="docker", workspace=self.wd)
        self.assertIn("refusing to run model commands unsandboxed", str(ctx.exception))
        self.assertIn("--sandbox", str(ctx.exception))

    def test_preflight_queries_the_daemon_and_fails_closed(self):
        sbx = self._sandbox()
        ok = SimpleNamespace(returncode=0, stdout="29.4.0\n", stderr="")
        with mock.patch("agora.core.container.subprocess.run", return_value=ok) as run:
            self.assertEqual(sbx.preflight(), "29.4.0")
        self.assertEqual(run.call_args[0][0], ["/usr/bin/docker", "info", "--format", "{{.ServerVersion}}"])
        self.assertEqual(run.call_args[1]["timeout"], 20.0)

        bad = SimpleNamespace(returncode=1, stdout="", stderr="Cannot connect to the Docker daemon\n")
        with mock.patch("agora.core.container.subprocess.run", return_value=bad):
            with self.assertRaises(SandboxUnavailable) as ctx:
                sbx.preflight()
        self.assertIn("Cannot connect to the Docker daemon", str(ctx.exception))
        self.assertIn("refusing to run model commands unsandboxed", str(ctx.exception))

        with mock.patch("agora.core.container.subprocess.run", side_effect=subprocess.TimeoutExpired("docker", 20)):
            with self.assertRaises(SandboxUnavailable):
                sbx.preflight()
        with mock.patch("agora.core.container.subprocess.run", side_effect=FileNotFoundError("nope")):
            with self.assertRaises(SandboxUnavailable):
                sbx.preflight()

    def test_run_uses_arg_list_without_a_shell_and_returns_output(self):
        sbx = self._sandbox()
        done = SimpleNamespace(returncode=7, stdout="out\n", stderr="err\n")
        with mock.patch("agora.core.container.subprocess.run", return_value=done) as run:
            res = sbx.run("exit 7", timeout=30)
        self.assertEqual((res.returncode, res.stdout, res.stderr, res.timed_out), (7, "out\n", "err\n", False))
        argv = run.call_args[0][0]
        self.assertEqual(argv[1:3], ["run", "--rm"])
        self.assertEqual(argv[-3:], ["sh", "-c", "exit 7"])
        self.assertNotIn("shell", run.call_args[1])
        self.assertEqual(run.call_args[1]["timeout"], 30)

    def test_timeout_removes_the_container_and_never_falls_back(self):
        sbx = self._sandbox()
        calls = []

        def fake_run(argv, **kw):
            calls.append(argv)
            if len(calls) == 1:
                raise subprocess.TimeoutExpired(argv, kw.get("timeout", 1))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch("agora.core.container.subprocess.run", side_effect=fake_run):
            res = sbx.run("sleep 99", timeout=2)
        self.assertTrue(res.timed_out)
        self.assertEqual(res.returncode, 124)
        self.assertIn("Command timed out after 2s", res.stderr)
        name = calls[0][calls[0].index("--name") + 1]
        self.assertTrue(name.startswith("agora-sbx-"))
        self.assertEqual(calls[1], ["/usr/bin/docker", "rm", "-f", name])
        self.assertEqual(len(calls), 2)

    def test_kernel_routes_bash_into_the_sandbox_runner(self):
        sbx = self._sandbox()
        script = [
            {"tools": [("Bash", {"command": "echo hi"})]},
            {"text": "done"},
        ]
        cfg = KernelConfig(working_dir=self.wd, model="qwen2.5:3b", model_tier="weak", sandbox_runner=sbx)
        kernel = Kernel(agent=Agent(self.home, name="sbx-test"), config=cfg, client=ScriptedChatClient(script))
        self.assertIs(kernel.ctx.state.get("container_runner"), sbx)
        self.assertIn("Sandbox:", kernel.system)
        self.assertIn("/work", kernel.system)
        done = SimpleNamespace(returncode=0, stdout="hi\n", stderr="")
        with mock.patch("agora.core.container.subprocess.run", return_value=done) as run:
            res = kernel.run("say hi")
        argv = run.call_args[0][0]
        self.assertEqual(argv[1:3], ["run", "--rm"])
        self.assertEqual(argv[-3:], ["sh", "-c", "echo hi"])
        self.assertIn("--network", argv)
        self.assertTrue(res.ok)
        self.assertIn("[exit 0]", res.steps[0].output)

    def test_kernel_without_sandbox_keeps_host_shell(self):
        script = [
            {"tools": [("Bash", {"command": "echo hi"})]},
            {"text": "done"},
        ]
        cfg = KernelConfig(working_dir=self.wd, model="qwen2.5:3b", model_tier="weak")
        kernel = Kernel(agent=Agent(self.home, name="host-test"), config=cfg, client=ScriptedChatClient(script))
        self.assertIsNone(kernel.ctx.state.get("container_runner"))
        done = subprocess.CompletedProcess(args="echo hi", returncode=0, stdout="hi\n", stderr="")
        with mock.patch("agora.core.devtools.subprocess.run", return_value=done) as run:
            kernel.run("say hi")
        self.assertTrue(run.call_args[1]["shell"])

    def test_process_start_is_refused_in_sandbox_mode(self):
        ctx = ToolContext(working_dir=self.wd)
        ctx.state["container_runner"] = object()
        out = tool_process_start({"name": "server", "command": "sleep 100"}, ctx)
        self.assertTrue(out.startswith("Error: ProcessStart is disabled in --sandbox mode"))
        self.assertEqual(ctx.state.get("processes"), None)

    def test_cli_parser_and_fail_closed_exit_code(self):
        from agora.cli import build_parser

        parser = build_parser()
        args = parser.parse_args(["code", "do it", "--sandbox", "docker", "--sandbox-image", "img:1", "--sandbox-network"])
        self.assertEqual((args.sandbox, args.sandbox_image, args.sandbox_network), ("docker", "img:1", True))
        self.assertEqual(parser.parse_args(["code", "do it"]).sandbox, "")
        with self.assertRaises(SystemExit):
            parser.parse_args(["code", "do it", "--sandbox", "lxc"])

        import shutil

        if shutil.which("podman") is None:
            proc = subprocess.run(
                [sys.executable, "-m", "agora.cli", "--home", str(self.home), "code", "hi", "--cwd", str(self.wd), "--sandbox", "podman", "--skip-preflight"],
                cwd=str(Path(__file__).resolve().parents[1]),
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("沙箱不可用", proc.stderr)
            self.assertIn("unsandboxed", proc.stderr)


if __name__ == "__main__":
    unittest.main()
