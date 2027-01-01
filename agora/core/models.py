"""Real model backends over HTTP.

Any OpenAI-compatible chat completions endpoint works: DeepSeek, OpenAI,
Moonshot, a local vLLM or Ollama server. Nothing is downloaded; requests are
made with urllib from the standard library.

Two roles:

* ``APIPlanner`` decides the next step of the agent loop, given the task, the
  capabilities the agent already has, and what has happened so far.
* ``APICoder`` writes the actual source code for a capability the agent does
  not have yet. The output is verified by running it in the sandbox and
  passing its self-test before it is ever used.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import urllib.request
from typing import Any, Dict, List, Optional

from .proc import text_run


def _extract_json(text: str) -> Dict[str, Any]:
    """Pull one JSON object out of a model response."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except ValueError:
        pass
    start = text.find("{")
    if start < 0:
        return {}
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    value = json.loads(text[start:i + 1])
                    return value if isinstance(value, dict) else {}
                except ValueError:
                    return {}
    return {}


def _extract_code(text: str) -> str:
    text = (text or "").strip()
    match = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    if match:
        return match.group(1).strip() + "\n"
    return text + "\n"


class KimiCLIClient:
    """Uses the `kimi` CLI as a model backend via `kimi -p`."""

    def __init__(self, model: str = "", timeout: float = 120.0):
        self.command = "kimi"
        self.model = model or "kimi-cli"
        self.timeout = timeout

    def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        prompt = (
            system
            + "\n\n【重要】不要调用任何工具、不要读写文件、不要执行命令——你自己没有权限做事。"
            "你只负责思考并输出文本。需要的数据都在下面的内容里。\n\n"
            "---\n\n"
            + user
            + "\n\n只输出要求的 JSON 或代码，不要多余解释。"
        )
        cmd = [self.command, "--plan", "-p", prompt]
        if model_flag := (os.environ.get("AGORA_KIMI_MODEL") or ""):
            cmd = [self.command, "-m", model_flag, "--plan", "-p", prompt]
        proc = text_run(cmd, capture_output=True, text=True, timeout=self.timeout)
        if proc.returncode != 0:
            raise RuntimeError("kimi CLI failed: %s" % (proc.stderr or proc.stdout or "")[-300:])
        out = (proc.stdout or "").strip()
        # The CLI prints a short preamble / resume footer around the answer.
        lines = []
        for line in out.splitlines():
            stripped = line.strip()
            if stripped.startswith("kimi version") or stripped.startswith("To resume this session"):
                continue
            if stripped == "•":
                continue
            if stripped.startswith("• "):
                stripped = stripped[2:]
            lines.append(stripped)
        return "\n".join(lines).strip()


class OpenAIClient:
    def __init__(
        self,
        base_url: str = "",
        api_key: str = "",
        model: str = "",
        timeout: float = 90.0,
    ):
        explicit_base = base_url or os.environ.get("AGORA_LLM_BASE_URL")
        if explicit_base:
            self.base_url = explicit_base.rstrip("/")
            default_key = api_key or os.environ.get("AGORA_LLM_API_KEY") or ""
            default_model = model or os.environ.get("AGORA_LLM_MODEL") or "llama3"
        else:
            # With no explicit base URL, prefer a local Ollama server so the
            # agent works without API keys or billing balance.
            self.base_url = "http://localhost:11434/v1"
            default_key = ""
            default_model = model or os.environ.get("AGORA_LLM_MODEL") or detect_ollama_model() or "qwen2.5:3b"

        if not self.base_url.endswith("/v1"):
            self.base_url = self.base_url + "/v1"
        self.api_key = api_key or os.environ.get("AGORA_LLM_API_KEY") or default_key
        self.model = model or os.environ.get("AGORA_LLM_MODEL") or default_model
        self.timeout = timeout

    def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
        }
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                **({"Authorization": "Bearer %s" % self.api_key} if self.api_key else {}),
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode("utf-8")

        # Some gateways (e.g. local WorkBuddy) always stream SSE chunks.
        if raw.lstrip().startswith(":") or "\ndata:" in raw or raw.lstrip().startswith("data:"):
            parts: List[str] = []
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
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    piece = delta.get("content") or ""
                    if piece:
                        parts.append(piece)
            if parts:
                return "".join(parts)
            raise RuntimeError("empty SSE response from model")

        body = json.loads(raw)
        choices = body.get("choices") or []
        if not choices:
            raise RuntimeError("empty response from model")
        message = choices[0].get("message") or {}
        return message.get("content") or ""


TOOL_ARG_HINTS: Dict[str, Dict[str, Any]] = {
    "fs.read": {"path": "文件路径"},
    "fs.write": {"path": "文件路径", "content": "完整文件内容"},
    "fs.edit": {"path": "文件路径", "old": "要替换的原文", "new": "替换后的文本"},
    "fs.list": {"path": "目录路径", "pattern": "可选的通配符如 *.py"},
    "fs.search": {"path": "目录路径", "pattern": "正则表达式"},
    "fs.exists": {"path": "路径"},
    "fs.move": {"src": "源路径", "dst": "目标路径"},
    "fs.delete": {"path": "要删除的路径（破坏性，默认需人工授权）"},
    "shell.run": {"command": "要执行的 shell 命令（破坏性，默认需人工授权）"},
    "git.run": {"args": "git 子命令与参数列表，如 ['status']", "path": "仓库路径"},
    "csv.aggregate": {"path": "csv 路径", "group_by": "分组列名", "value_by": "求和列名"},
    "json.query": {"path": "json 路径", "query": "点分路径如 user.name"},
    "log.errors": {"path": "日志路径"},
    "text.extract": {"path": "文本路径", "pattern": "正则表达式"},
    "text.wordcount": {"path": "文本路径"},
    "text.normalize": {"path": "文本路径"},
    "data.hash": {"path": "文件路径"},
    "text.reverse": {"path": "文件路径"},
    "http.fetch": {"url": "http(s) URL"},
}


class APIPlanner:
    """Decides the next single step using a real model."""

    def __init__(self, client: Optional[OpenAIClient] = None, auto_forge_missing: bool = True, registry: Any = None):
        self.client = client or OpenAIClient()
        self.auto_forge_missing = auto_forge_missing
        self.registry = registry

    def plan(self, task: str, available: Dict[str, List[str]], context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        context = context or {}
        tool_rows = []
        for capability in sorted(available.keys()):
            schema = TOOL_ARG_HINTS.get(capability, {})
            if not schema and self.registry is not None:
                names_for_cap = available.get(capability) or []
                if names_for_cap:
                    tool_obj = self.registry.get(names_for_cap[0])
                    if tool_obj is not None:
                        schema = tool_obj.args_schema or {}
            tool_rows.append("- %s  参数: %s" % (capability, json.dumps(schema, ensure_ascii=False)))

        user = {
            "任务": task,
            "可用能力": "\n".join(tool_rows),
            "已知背景": {
                "记忆": context.get("memory") or [],
                "已做过的动作": [
                    {"capability": o.get("capability"), "ok": o.get("ok"), "结果或错误": o.get("result") or o.get("error")}
                    for o in (context.get("observations") or [])
                    if isinstance(o, dict)
                ] or (context.get("history") or []),
            },
        }
        system = (
            "你是一个正在执行任务的 agent，在观察-思考-行动-验证的循环里，每次只决定【下一步】要做什么。\n"
            "规则：\n"
            "1. 只从'可用能力'里挑；不要编造不存在的能力。仔细看'已做过的动作'里每一步的结果和错误，"
            "不要重复做已经成功的观察；上一步报错时，根据错误原因换参数或换工具。\n"
            "【重要】完成任务前先列清单：把用户的指令拆成所有必须完成的小目标（MUST 全部列出，不要遗漏任何一个）。\n"
            "  每轮从'已做过的动作'里核对：哪些小目标已经有 verified/成功的证据？哪些还没做？\n"
            "  只有当【每一个小目标】都已完成时，才允许返回 done=true；如果还有任何一个没做，就先做下一个没做的。\n"
            "  purpose 字段只能填 \"observe\"（观察）或 \"act\"（行动），不要填中文说明。\n"
            "3. 如果任务需要的能力不在列表里，不要硬凑：返回 needs_tool 字段说明需要什么能力。\n"
            "4. 只输出一个 JSON 对象，不要任何解释文字。三种形态：\n"
            '  继续行动：{"steps":[{"capability":"fs.read","args":{"path":"..."},"purpose":"observe"}], "done": false}\n'
            '  目标完成：{"steps":[], "done": true, "narrative":"简述你完成了什么"}\n'
            '  缺能力：{"steps":[], "done": false, "needs_tool": {"capability":"领域.能力名", "description":"这个能力要做什么"}}'
        )
        raw = self.client.complete(system, json.dumps(user, ensure_ascii=False))
        data = _extract_json(raw)
        if not data:
            raise RuntimeError("planner returned non-JSON: %s" % raw[:200])

        needs = data.get("needs_tool")
        if needs and not self.auto_forge_missing:
            needs = None

        steps: List[Dict[str, Any]] = []
        for item in data.get("steps") or []:
            capability = item.get("capability") or ""
            names = available.get(capability) or []
            if not names:
                continue
            purpose_raw = (item.get("purpose") or "").lower()
            if purpose_raw in ("observe", "read", "看", "观察"):
                purpose = "observe"
            else:
                purpose = "observe" if capability in ("fs.read", "fs.list", "fs.exists", "fs.search") else "act"
            steps.append(
                {
                    "op": "tool",
                    "tool": names[0],
                    "capability": capability,
                    "args": item.get("args") or {},
                    "purpose": purpose,
                }
            )

        if not steps and not needs and not data.get("done"):
            # Never hand back an empty, non-terminal plan: it would stop the loop.
            data["done"] = True
            data["narrative"] = data.get("narrative") or "没有更多可执行步骤"

        return {
            "steps": steps,
            "done": bool(data.get("done")),
            "narrative": data.get("narrative") or "",
            "needs_tool": needs,
        }

    def summarize(self, tool: str, value: Any) -> str:
        return _fallback_summary(value)


class APICoder:
    """Writes the source code for a missing capability.

    Every script it writes must define run(args) -> dict, read arguments from
    sys.argv[1], and print one line starting with "AGORA_RESULT ".
    """

    BOILERPLATE = '''import json, sys


def run(args):
    # implement here
    raise NotImplementedError


if __name__ == "__main__":
    args = json.load(open(sys.argv[1], encoding="utf-8"))
    try:
        out = run(args)
    except Exception as exc:
        print("AGORA_RESULT " + json.dumps({"error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
    else:
        print("AGORA_RESULT " + json.dumps(out, ensure_ascii=False))
'''

    def __init__(self, client: Optional[OpenAIClient] = None):
        self.client = client or OpenAIClient()

    def __call__(self, capability: str, description: str) -> str:
        payload = self.generate(capability, description)
        return payload["source"]

    def generate(self, capability: str, description: str, attempts: int = 3) -> Dict[str, Any]:
        system = (
            "你为 agent 编写一个 Python 工具脚本。要求：\n"
            "1. 只使用 Python 标准库，函数内不得依赖当前沙盒之外预先存在的本地文件或网络。\n"
            "2. 定义函数 run(args)，接收一个 dict，返回 dict（可 JSON 序列化）。"
            "不要抛异常给正常输入；用 args.get(...) 读取参数。\n"
            "3. 只输出两个代码块，不要多余解释：\n"
            "   一个 ```python 代码块：只包含 import 和 run 函数定义（不需要写 if __name__，入口会自动补上）。\n"
            '   一个 ```json 代码块：{"example_args": {能直接离线跑通 run 的参数}, "description": "一句话说明"}'
        )
        base_user = "能力名称: %s\n需求描述: %s\n请按要求输出代码块。" % (capability, description)
        wrapper_tail = (
            '\n\nif __name__ == "__main__":\n'
            "    import sys as _sys, json as _json\n"
            "    _args = _json.load(open(_sys.argv[1], encoding='utf-8'))\n"
            "    try:\n"
            "        _out = run(_args)\n"
            "    except Exception as _exc:\n"
            '        print("AGORA_RESULT " + _json.dumps({"error": "%s: %s" % (type(_exc).__name__, _exc)}, ensure_ascii=False))\n'
            "    else:\n"
            '        print("AGORA_RESULT " + _json.dumps(_out, ensure_ascii=False))\n'
        )
        user = base_user
        last_error = ""

        for _ in range(max(1, attempts)):
            raw = self.client.complete(system, user)
            data = _extract_json(raw)
            example_args: Dict[str, Any] = {}
            desc = description
            if data.get("source"):
                source = str(data["source"])
                example_args = data.get("example_args") if isinstance(data.get("example_args"), dict) else {}
                desc = str(data.get("description") or description)
            else:
                source = _extract_code(raw)
                json_match = re.search(r"```json\s*(.*?)```", raw or "", re.S)
                if json_match:
                    extra = _extract_json(json_match.group(1))
                    if isinstance(extra.get("example_args"), dict):
                        example_args = extra["example_args"]
                    if extra.get("description"):
                        desc = str(extra["description"])

            source = (source or "").strip() + "\n"
            if "AGORA_RESULT" not in source:
                source = source + wrapper_tail

            problem = ""
            try:
                ast.parse(source)
            except SyntaxError as exc:
                problem = "Python 语法错误: %s" % exc
            if not problem and not re.search(r"def\s+run\s*\(", source):
                problem = "缺少 def run(args) 函数"
            if not problem:
                return {"source": source, "example_args": example_args, "description": desc}

            last_error = problem
            user = (
                base_user
                + "\n\n上一次输出不合格（%s）。你的上一次输出开头是：\n%s\n请修正后重新只输出规定的两个代码块。"
                % (problem, (raw or "")[:800])
            )
        raise RuntimeError("model did not produce the required tool contract after retries: %s" % last_error)


def _fallback_summary(value: Any) -> str:
    if not isinstance(value, dict):
        return str(value)
    for key in ("content", "stdout", "matches", "rows"):
        if key in value and value[key]:
            data = value[key]
            if isinstance(data, str):
                return data[:300]
            return json.dumps(data[:5] if isinstance(data, list) else data, ensure_ascii=False)[:300]
    return json.dumps(value, ensure_ascii=False)[:300]


_OLLAMA_MODEL_CACHE: Optional[str] = None


def detect_ollama_model(base_url: str = "http://localhost:11434/v1") -> str:
    """Find a model on a local Ollama server that can actually answer.

    A model can appear in /v1/models and still fail to load (stale manifests,
    or two Ollama instances running with different model directories), so we
    test-generate one token rather than trusting the listing. Models already
    resident in VRAM (GET /api/ps) are tried first: loading a cold model just
    to send "hi" costs seconds of startup latency before the first real turn.
    """
    global _OLLAMA_MODEL_CACHE
    if _OLLAMA_MODEL_CACHE:
        return _OLLAMA_MODEL_CACHE
    try:
        req = urllib.request.Request(base_url.rstrip("/") + "/models")
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        ids = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
    except Exception:
        return ""

    ordered = []
    for prefer in ("qwen2.5:3b", "qwen2.5:7b", "llama3", "qwen", "gemma"):
        for model_id in ids:
            if model_id.startswith(prefer) and model_id not in ordered:
                ordered.append(model_id)
    ordered += [m for m in ids if m not in ordered]

    resident = _resident_ollama_models(base_url)
    if resident:
        ordered.sort(key=lambda m: m not in resident)

    for model_id in ordered:
        try:
            payload = {
                "model": model_id,
                "messages": [{"role": "user", "content": "hi"}],
                "max_tokens": 1,
                "temperature": 0,
            }
            req = urllib.request.Request(
                base_url.rstrip("/") + "/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            if body.get("choices"):
                _OLLAMA_MODEL_CACHE = model_id
                return model_id
        except Exception:
            continue
    return ""


def _resident_ollama_models(base_url: str) -> set:
    """Names currently loaded in VRAM per Ollama's /api/ps; empty for non-Ollama servers."""
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    names = set()
    try:
        with urllib.request.urlopen(root + "/api/ps", timeout=1) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return names
    for model in data.get("models") or []:
        for key in ("name", "model"):
            if model.get(key):
                names.add(str(model[key]))
    return names


def resolve_backend(prefer: str = "", explicit: bool = False) -> Any:
    """Pick a planner backend.

    Default is the deterministic local RuleBackend so tests, replays and
    offline runs never depend on a network call. A real model is opted into
    with AGORA_LLM=1 (auto-pick the strongest reachable model), or with an
    explicit AGORA_LLM_PROVIDER / AGORA_PLANNER setting.
    """
    cmd = os.environ.get("AGORA_PLANNER")
    if cmd:
        from .llm import ShellBackend

        return ShellBackend(cmd)

    provider = prefer or os.environ.get("AGORA_LLM_PROVIDER", "")
    enabled = explicit or os.environ.get("AGORA_LLM") == "1" or bool(provider)
    if not enabled:
        return RuleBackend()

    if provider == "rule":
        return RuleBackend()

    if provider == "kimi-cli":
        return APIPlanner(client=KimiCLIClient())

    if provider in ("", "workbuddy") and _workbuddy_up():
        return APIPlanner(
            client=OpenAIClient(
                base_url="http://127.0.0.1:50722/v1",
                api_key="local-workbuddy",
                model=os.environ.get("AGORA_LLM_MODEL") or "kimi-k3.2-flash",
            )
        )

    if provider in ("ollama", "local"):
        model = detect_ollama_model()
        if model:
            return APIPlanner(client=OpenAIClient(base_url="http://localhost:11434/v1", model=model))
        if provider in ("ollama", "local"):
            raise RuntimeError("Ollama is not running or has no models")

    if provider in ("openai", "deepseek", "moonshot"):
        base = {"deepseek": "https://api.deepseek.com/v1", "moonshot": "https://api.moonshot.cn/v1"}.get(provider, "")
        return APIPlanner(client=OpenAIClient(base_url=base, api_key=os.environ.get("AGORA_LLM_API_KEY") or os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""))

    if provider == "" or prefer == "auto":
        model = detect_ollama_model()
        if model:
            return APIPlanner(client=OpenAIClient(base_url="http://localhost:11434/v1", model=model))

    return RuleBackend()


def _workbuddy_up(base_url: str = "http://127.0.0.1:50722/v1") -> bool:
    try:
        req = urllib.request.Request(
            base_url + "/models",
            headers={"Authorization": "Bearer local-workbuddy"},
        )
        with urllib.request.urlopen(req, timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return bool(data.get("data"))
    except Exception:
        return False


from .llm import RuleBackend  # noqa: E402  (import after class to avoid cycle)
