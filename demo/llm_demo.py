"""Real-model demonstration: a model brain driving Agora's own hands and loop.

Run with AGORA_LLM=1 so the APIPlanner and APICoder are used. Without a
reachable model this script explains how to configure one.

    python3 demo/llm_demo.py
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.grants import Grant  # noqa: E402
from agora.core.models import APIPlanner  # noqa: E402


def banner(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def show(result: dict) -> None:
    print("ok=%s verified=%s iterations=%s" % (result.get("ok"), result.get("verified"), result.get("iterations")))
    for step in result.get("steps", []):
        print("  [%s] %s -> ok=%s verified=%s | %s" % (
            step["purpose"], step["capability"], step["ok"], step["verified"],
            (step["output"] or step["error"]).replace("\n", " ")[:90]))
    if result.get("error"):
        print("  说明: %s" % result["error"][:150])


def main() -> int:
    banner("准备：连接真实模型")
    probe = Agent(Path(tempfile.mkdtemp(prefix="agora-llm-")), name="llm-probe", use_llm=True)
    if not isinstance(probe.planner, APIPlanner):
        print("未发现可用的本地模型服务（WorkBuddy 127.0.0.1:50722 或 Ollama localhost:11434）。")
        print("可配置：AGORA_LLM=1 AGORA_LLM_PROVIDER=ollama 或 AGORA_LLM_PROVIDER=kimi-cli")
        return 1
    client = probe.planner.client
    print("模型后端: %s  model=%s" % (type(client).__name__, getattr(client, "model", "")))

    work = Path(tempfile.mkdtemp(prefix="agora-llm-work-"))

    banner("1. 自由表述的多步改动：不靠固定句式，模型自己拆步骤")
    notes = work / "notes.md"
    notes.write_text("# 会议记录\n- 下周二交付初稿\n- 负责人：小王\n", encoding="utf-8")
    result = probe.run_task("把 %s 里的负责人改成小李，并在文件末尾加一行「优先级：高」" % notes)
    show(result)
    content = notes.read_text(encoding="utf-8")
    print("文件实际内容:\n" + content)
    task1_ok = result["ok"] and result.get("verified") and "小李" in content and "优先级：高" in content

    banner("2. 它想用 shell 写 Python 算 MD5：默认被授权闸门拦下")
    lines_file = work / "lines.txt"
    lines_file.write_text("apple\nbanana\ncherry\n", encoding="utf-8")
    md5_out = work / "md5.txt"
    blocked = probe.run_task("把 %s 里每一行的 MD5 算出来，写进 %s" % (lines_file, md5_out))
    print("ok=%s blocked=%s deferred=%s 理由=%s" % (blocked.get("ok"), blocked.get("blocked"), blocked.get("deferred"), (blocked.get("error") or "")[:60]))

    banner("3. 给它一份显式破坏性授权：它自己写 Python、执行、再读回验证")
    probe.grants.add(Grant(id="grant-cli-test", scope=["*"], destructive_ok=True, notes="演示显式授权"))
    allowed = probe.run_task("把 %s 里每一行的 MD5 算出来（格式：原文=md5值），写进 %s" % (lines_file, md5_out))
    show(allowed)
    expected = "".join("%s=%s\n" % (w, hashlib.md5(w.encode()).hexdigest()) for w in ("apple", "banana", "cherry"))
    got = md5_out.read_text(encoding="utf-8") if md5_out.exists() else ""
    print("产物:\n%s与期望完全一致: %s" % (got, got == expected))
    task3_ok = got == expected

    banner("4. 现场锻造模板库里没有的新工具：DNA 互补链")
    dna = work / "dna.txt"
    dna.write_text("ATCGGCTA", encoding="utf-8")
    dna_out = work / "dna_out.txt"
    forged = probe.run_task("请用你专用的 DNA 互补链工具计算 %s 里序列的互补链（A↔T、C↔G），结果写到 %s" % (dna, dna_out))
    show(forged)
    caps_tools = [n for n in probe.tools.names() if n.startswith("cap_")]
    print("现场锻造的新工具: %s" % caps_tools)
    dna_content = dna_out.read_text(encoding="utf-8") if dna_out.exists() else ""
    print("互补链结果: %s（期望 TAGCCGAT）" % dna_content.strip())
    task4_ok = "TAGCCGAT" in dna_content and bool(caps_tools)

    banner("结果汇总")
    checks = {
        "多步改文件（模型拆解）": task1_ok,
        "未授权 shell 被拦": not blocked.get("ok"),
        "授权后写脚本并验证": task3_ok,
        "现场锻造新能力": task4_ok,
    }
    for k, v in checks.items():
        print("  %-24s %s" % (k, "PASS" if v else "FAIL"))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
