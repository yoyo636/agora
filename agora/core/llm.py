"""Planner backends.

The core never talks to a model directly; it asks a backend for a plan. Two
backends ship: a deterministic rule planner (offline demos, tests, and the
CI-grade reproducibility guarantee) and a shell backend that pipes the prompt
to whatever CLI model is configured.
"""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any, Dict, List, Optional

PATH_RE = re.compile(r"([~\w./\-]+\.[A-Za-z0-9]{1,8})")
QUOTED_RE = re.compile(r"[“\"'《「](.+?)[”\"'》」]")
DIR_RE = re.compile(r"(?:目录|文件夹)\s*[“\"'《]?([~\w./\-]+)")


class RuleBackend:
    """Maps a task onto a capability, then onto a tool call.

    Its job in this architecture is narrow but load-bearing: it detects the
    *capability* a task needs, so the agent can notice when no tool provides
    that capability and forge one.
    """

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []

    def plan(self, task: str, available: Dict[str, List[str]], context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Decide the next single step.

        The planner is called once per loop iteration, so it sees what has
        already happened and can report "done" when the goal is met.
        """
        self.calls.append({"task": task})
        context = context or {}
        history = [h if isinstance(h, str) else h.get("capability") for h in (context.get("history") or [])]
        capability, args = self._detect(task)
        if capability is None:
            return {"steps": [], "narrative": "无法识别任务所需的能力。", "needs_tool": None}
        tools = available.get(capability, [])
        if not tools:
            return {
                "steps": [],
                "narrative": "缺少能力 %s。" % capability,
                "needs_tool": {"capability": capability, "description": task, "args": args},
            }
        tool = sorted(tools)[0]

        # Changing the world needs a look before and a look after.
        if capability in ("fs.edit", "fs.write"):
            path = args.get("path")
            # Editing needs to see the file; writing only needs to know
            # whether it already exists.
            probe = "fs.read" if capability == "fs.edit" else "fs.exists"
            probe_tool = sorted(available.get(probe, []))
            if probe_tool and probe not in history:
                return {
                    "steps": [
                        {
                            "op": "tool",
                            "tool": probe_tool[0],
                            "args": {"path": path},
                            "capability": probe,
                            "purpose": "observe",
                        }
                    ],
                    "needs_tool": None,
                }
            if capability not in history:
                return {
                    "steps": [
                        {
                            "op": "tool",
                            "tool": tool,
                            "args": args,
                            "capability": capability,
                            "purpose": "act",
                        }
                    ],
                    "needs_tool": None,
                }
            return {
                "steps": [],
                "done": True,
                "verification": "改动已读回确认",
                "needs_tool": None,
            }

        if capability in history:
            return {"steps": [], "done": True, "verification": "该能力已执行过", "needs_tool": None}

        return {
            "steps": [
                {
                    "op": "tool",
                    "tool": tool,
                    "args": args,
                    "capability": capability,
                    "purpose": "act",
                }
            ],
            "narrative": "",
            "needs_tool": None,
        }

    def _detect(self, task: str) -> Any:
        lower = task.lower()
        path_match = PATH_RE.search(task)
        path = path_match.group(1) if path_match else None
        quoted = QUOTED_RE.findall(task)
        num_match = re.search(r"\d+(?:\.\d+)?", task)

        # --- hands: act on the world -------------------------------------
        if any(k in task for k in ("改成", "替换成", "替换为", "编辑", "改为")) and len(quoted) >= 2:
            if len(quoted) >= 3:
                return "fs.edit", {"path": quoted[0], "old": quoted[1], "new": quoted[2]}
            if path:
                return "fs.edit", {"path": path, "old": quoted[0], "new": quoted[1]}
        if any(k in task for k in ("写入", "写到", "保存到", "创建文件", "生成文件")) and path:
            content = quoted[0] if quoted else ""
            return "fs.write", {"path": path, "content": content}
        if any(k in task for k in ("读取", "读一下", "看看文件", "打开", "显示文件", "看下")) and path:
            return "fs.read", {"path": path}
        if any(k in task for k in ("搜索", "查找", "grep", "找出")) and path is None:
            pattern = quoted[0] if quoted else self._pattern_from(task)
            return "fs.search", {"path": ".", "pattern": pattern}
        if any(k in task for k in ("列出", "列一下", "有哪些文件", "目录")) and not path:
            return "fs.list", {"path": "."}
        if any(k in task for k in ("删除", "删掉", "移除文件", "rm ")) and path:
            return "fs.delete", {"path": path}
        if any(k in task for k in ("移动", "重命名", "mv ")) and len(quoted) >= 2:
            return "fs.move", {"src": quoted[0], "dst": quoted[1]}
        if lower.startswith("git ") or "git " in lower[:12]:
            return "git.run", {"args": task.split()[1:]}
        if any(k in task for k in ("运行命令", "执行命令", "跑一下命令", "shell")):
            command = quoted[0] if quoted else task.split("：")[-1].split(":")[-1].strip()
            return "shell.run", {"command": command}

        # --- forged capabilities -----------------------------------------
        if "json" in lower and any(k in task for k in ("提取", "查", "取")):
            return "json.query", {"path": path, "query": self._query(task)}
        if any(k in task for k in ("字数", "词数", "行数", "字数统计")):
            return "text.wordcount", {"path": path}
        if any(k in task for k in ("哈希", "hash", "sha256", "校验和")):
            return "data.hash", {"path": path}
        if "日志" in task or ".log" in lower or "ERROR" in task:
            return "log.errors", {"path": path}
        if any(k in task for k in ("去重", "排序", "整理")) and path:
            return "text.normalize", {"path": path}
        if "反转" in task or "倒序" in task:
            return "text.reverse", {"path": path}
        if "均值" in task or "平均" in task or "中位数" in task:
            numbers = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", task)]
            return "math.stats", {"numbers": numbers}
        if "天数" in task and task.count("202") >= 2:
            dates = re.findall(r"(\d{4}-\d{2}-\d{2})", task)
            if len(dates) >= 2:
                return "time.diff", {"start": dates[0], "end": dates[1]}
        if ".csv" in lower or "表格" in task or "统计" in task:
            return "csv.aggregate", {"path": path}
        if any(k in task for k in ("http://", "https://", "抓取", "接口", "api")):
            url_match = re.search(r"(https?://[^\s，,。]+)", task)
            return "http.fetch", {"url": url_match.group(1) if url_match else None}
        if any(k in task for k in ("提取", "正则", "regex", "抽取")):
            pattern = quoted[0] if quoted else self._pattern_from(task)
            return "text.extract", {"path": path, "pattern": pattern}
        if path:
            return "text.extract", {"path": path, "pattern": task}
        return None, None

    def _pattern_from(self, task: str) -> str:
        quoted = QUOTED_RE.search(task)
        if quoted:
            return quoted.group(1)
        if "order-" in task:
            return r"order-\d+"
        if "数字" in task:
            return r"\d+"
        return r"[\w-]+"

    def _query(self, task: str) -> str:
        quoted = QUOTED_RE.search(task)
        if quoted:
            return quoted.group(1)
        return ""

    def summarize(self, tool: str, value: Any) -> str:
        if not isinstance(value, dict):
            return str(value)
        if "content" in value:
            content = value["content"]
            head = "\n".join(content.splitlines()[:8])
            return "读取 %s（共 %s 行）：\n%s" % (value.get("path", ""), value.get("total_lines", "?"), head)
        if "entries" in value:
            names = ["%s%s" % (e.get("name"), "/" if e.get("is_dir") else "") for e in value["entries"][:20]]
            return "%s 下有 %s 项：%s" % (value.get("path", ""), value.get("count", len(names)), ", ".join(names))
        if "stdout" in value:
            out = (value.get("stdout") or "").strip()
            tail = (value.get("stderr") or "").strip()
            parts = []
            if out:
                parts.append(out[:400])
            if tail:
                parts.append("[stderr] " + tail[:200])
            if value.get("returncode"):
                parts.append("[exit %s]" % value.get("returncode"))
            return " ".join(parts) or "(无输出)"
        if "digest" in value and "replacements" in value:
            return "已修改 %s（替换 %s 处）" % (value.get("path", ""), value.get("replacements"))
        if "digest" in value and "bytes" in value:
            return "已写入 %s（%s 字节）" % (value.get("path", ""), value.get("bytes"))
        if "deleted" in value:
            return "已删除 %s" % value.get("path", "")
        if "rows" in value:
            rows = value["rows"][:10]
            parts = ["%s=%s" % (r.get("key"), r.get("value")) for r in rows]
            return "共 %s 行记录；%s" % (value.get("count", len(rows)), "，".join(parts))
        if "matches" in value:
            matches = value.get("matches") or []
            if matches and isinstance(matches[0], dict):
                lines = ["%s:%s %s" % (m.get("file"), m.get("line"), m.get("text")) for m in matches[:10]]
                return "命中 %s 处：\n%s" % (value.get("count", len(lines)), "\n".join(lines))
            return "命中 %s 条" % value.get("count", len(matches))
        if "status" in value:
            return "状态 %s，%s" % (value.get("status"), str(value.get("body", ""))[:200])
        return json.dumps(value, ensure_ascii=False)[:400]


class ShellBackend:
    """Delegates planning to an external command (any CLI model).

    The command receives the JSON request on stdin and must print one JSON
    object on stdout with the same shape RuleBackend.plan returns.
    """

    def __init__(self, command: str, timeout: float = 120.0):
        self.command = command
        self.timeout = timeout

    def plan(self, task: str, available: Dict[str, List[str]], context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        request = {"task": task, "available": available, "context": context or {}}
        proc = subprocess.run(
            self.command,
            shell=True,
            input=json.dumps(request, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )
        if proc.returncode != 0:
            raise RuntimeError("planner failed: %s" % (proc.stderr or "")[-800:])
        return json.loads(proc.stdout)


def default_backend() -> Any:
    import os

    cmd = os.environ.get("AGORA_PLANNER")
    if cmd:
        return ShellBackend(cmd)
    return RuleBackend()


class ShellCoder:
    """Asks an external command to write the code for a capability.

    The command receives the request as JSON on stdin and must answer with
    either plain Python source or a JSON object of the form
    ``{"source": "...", "selftest": {...}}``.
    """

    def __init__(self, command: str, timeout: float = 120.0):
        self.command = command
        self.timeout = timeout

    def __call__(self, capability: str, description: str) -> str:
        request = {"capability": capability, "description": description}
        proc = subprocess.run(
            self.command,
            shell=True,
            input=json.dumps(request, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )
        if proc.returncode != 0:
            raise RuntimeError("coder failed: %s" % (proc.stderr or "")[-800:])
        out = (proc.stdout or "").strip()
        if not out:
            raise RuntimeError("coder returned empty source")
        if out.startswith("{"):
            try:
                payload = json.loads(out)
            except ValueError:
                return out
            if isinstance(payload, dict) and payload.get("source"):
                return payload["source"]
        return out


def default_coder() -> Any:
    import os

    cmd = os.environ.get("AGORA_CODER")
    if cmd:
        return ShellCoder(cmd)
    return None
