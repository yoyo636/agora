# 交接文档：Agora 编程内核 —— 从"能用"到"最大化设计优势"

> 给下一个接手这个项目的 Agent。读完这份文档，你应该能在 10 分钟内跑起项目、知道哪里是坑、知道下一步该往哪打。
> 项目根目录：`~/Projects/agora`（git 已 init，**未提交**；用户没有让提交，不要擅自 commit）。

---

## 1. 任务背景与最终目标

**产品是什么**

Agora：一个会复利、能自己长出新能力、最终长成社区的 agent。
核心主张：**上限不由出厂设定决定** —— 现有 agent 靠"接入更多"，Agora 靠"生成更多"：
遇到没做过的能力就自己造工具，造出来的要过自测和回归集才准上岗，每轮把成果沉淀成资产，资产被复用就产生资本。

**用户要什么（按时间顺序，越往后越新）**

1. 一个"新方向"的 agent，要成熟、能资金化（capitalization）、多轮之后比出厂更强，最终成为一个社区。
2. 设计一套古希腊神话风格的 UI 语言（Agora、Capitalization 等专有名词），参考 MiniMax M4 发布页与月之暗面官网的动效与设计。
3. **加强内核性能，使其能够匹敌 Claude Code**；同时**保留我们引以为傲的能力**（资本化、锻炉、试金石、共试、技能版本化与回滚、塔罗斯权限、议事台、城邦共享）。
4. 测试一律使用**本地模型**；工具要**自由流通**：不搞"大模型铸、小模型用"的分工，谁都可以铸、分享、安装、使用。
5. **最新（本轮）**："当前内核表现较为普通，未能充分凸显并最大化我们的设计优势，这是后续的目标。"

**所以你的任务不是再补几个工具，而是让内核真正长出 Agora 独有的东西：**

> 别人家的编程代理是"模型 + 工具 + 循环"；
> Agora 的编程内核应该是"模型 + 工具 + 循环 + **资本化**"——
> 这一次会话的失误变成下一次会话的戒律，这一次铸造的工具进入社区市场被任何 agent 安装复用，
> 破坏性操作必须过塔罗斯的赤铜印，每一轮都在账本上留下可验证的痕迹。

---

## 2. 当前状态快照（2026-12-29）

**测试**：`python3 -m unittest discover -s tests` → **117 项全部通过**（约 20 秒）。
**演示**：`demo/` 下 7 个脚本 + 1 个基准（`demo/code_benchmark.py`）。
**CLI**：`python3 -m agora.cli --home <dir> <subcommand>`，共 21 个子命令（见 `agora/cli.py:395-534`）。

### 2.1 目录结构

```
agora/
  cli.py              命令行入口（21 个子命令）
  core/
    agent.py          编排：run_task、资本化 cycle、mine_lessons、share_tool、install_capability、request_destructive（1020 行）
    kernel.py         编程内核：原生 tool-calling 循环（603 行）
    devtools.py       九个内置工具：Read/Write/Edit/Glob/Grep/Bash/TodoWrite/Forge/Talos（585 行）
    chat.py           OpenAIChatClient（原生 tool_calls + SSE）、ScriptedChatClient、pick_model（260 行）
    lessons.py        LessonMiner：6 条失误规则 → procedure 技能（173 行）
    tools.py          ToolRegistry + Toolsmith（熔炉：模板 / 模型编码器）（555 行）
    models.py         APIPlanner、APICoder、OpenAIClient、resolve_backend（504 行）
    loop.py           AgentLoop：观察→思考→行动→读回验证→停止（309 行，旧执行路径）
    trace.py          事件账本（哈希链）、friction()（99 行）
    capital.py        资本账本与指标（129 行）
    skills.py         技能版本 / 晋升 / 回滚（131 行）
    regression.py     回归集（83 行）
    community.py      社区层：市场 / 发布 / 安装 / 隔离 / 结算 / 声誉（361 行）
    grants.py         授权契约与审计链（154 行）
    identity.py       身份、可验证凭证、行动凭证链（299 行）
    briefing.py       劝退引擎、决策简报、议事台（343 行）
    goals.py          长周期目标（122 行）
    memory.py         可遗忘记忆（108 行）
    obligations.py    承诺账本（112 行）
    sandbox.py        沙箱执行（129 行）
    channels.py       渠道接入（167 行）
    systemtools.py    十个通用能力（249 行）
    llm.py            规则后端 / ShellBackend / ShellCoder（311 行）
    lexicon.py        希腊神话词汇表与设计 token（189 行）
    util.py           工具函数（78 行）
tests/               11 个测试文件，117 项
demo/                7 个演示 + code_benchmark.py + 基准脚本
docs/                COPY.md、UI_DESIGN_PROMPT.md、launch.html、studio.html（UI 设计交付物）
DESIGN.md / SPEC.md / README.md / ACCEPTANCE.md / COMPOUNDING.json
```

### 2.2 内核当前已实现的能力

`agora/core/kernel.py`：

| 能力 | 位置 | 说明 |
|---|---|---|
| 原生 tool-calling 循环 | `Kernel.run` | 模型吐 tool_calls → 执行 → 结果回灌 → 继续，直到无调用或达上限 |
| 标准 tool 消息 | `run` 中 `role:"tool"` | 1:1 带 `tool_call_id`，与 assistant 的 tool_calls 一一对应 |
| 工作区导览 | `_orient` | 启动时把顶层文件清单写进 system prompt |
| 读后再改 | `_read_before_edit` | 未读过的文件 `Edit`/`Write` 被拒 |
| 测试保护 | `protect_tests`（`run` 里设置）+ `devtools._test_file_protected` | 任务是"让测试通过"时拒绝改写测试文件 |
| 催办 | `_nudge_for` | 只说不做 / 没改文件 / 改完不复跑 / 上条命令失败 → 推它继续（上限 `MAX_NUDGES=5`） |
| 单轮去重 + 上限 | `run` 内 | 相同参数只执行一次；每轮最多 `MAX_CALLS_PER_TURN=8` |
| 上下文压缩 | `_needs_compaction` / `_compact` / `_summarize` | 超 `compact_at=160000` 字符把旧回合压成摘要 |
| 会话落盘 | `_persist` | 每回合写入 `sessions/<id>.jsonl` |
| 已装能力可调 | `_expose_agent_tools` | 把 agent 已装的 forged/community 工具注册成 DevTool（上限 8） |
| 会话中铸工具 | `_absorb_forged` | `Forge` 造出的工具当轮即可调用 |
| 迭代上限 | `max_iterations=60` | 超出则 `reason="iteration limit reached"` |

`agora/core/devtools.py` 的工具：`Read`（行号、offset/limit）、`Write`、`Edit`（精确替换唯一匹配，或 `line_start`/`line_end` 整行替换）、`Glob`（无命中给目录线索）、`Grep`、`Bash`（工作目录、超时、破坏性检测）、`TodoWrite`、`Forge`、`Talos`。

`agora/core/lessons.py` 的 6 条规则：先读后改、改完自证、破坏性需印、路径先存在、命令先确认、超时先缩小。

### 2.3 与 Agora 既有机制的连接（这是"设计优势"的落点）

- **戒律**：`cmd_code` 跑完调用 `agent.mine_lessons()`（扫 trace 里的 `kernel.step` 失败）→ procedure 技能 → `agent.kernel_system_prompt()` 下次注入。
- **点金**：`cmd_code` 跑完调用 `agent.cycle()`。
- **共享**：`--share` 时把本次 `origin=="forged"` 的工具经 `agent.share_tool()` 发布到社区市场。
- **塔罗斯**：`Bash` 破坏性命令需赤铜印；`Talos` 工具调用 `agent.request_destructive()` 进议事台。
- **账本**：每个 `kernel.step` 写 `agent.trace`（`kernel.step` / `kernel.done` 事件）。

### 2.4 CLI 用法（与内核相关）

```bash
cd ~/Projects/agora
python3 -m unittest discover -s tests              # 117 项
python3 demo/code_benchmark.py --scripted --verbose # 离线基准（通过）
python3 demo/code_benchmark.py --model qwen2.5:3b   # 真实本地模型基准
python3 -m agora.cli --home /tmp/bench-home code "项目里有失败的测试，请定位并修复，让全部测试通过。" \
  --cwd /tmp/bench-proj --model qwen2.5:3b --max-iterations 30 --verbose
```

`agora code` 的选项：`--cwd`、`--model`、`--forge-model`（可选，默认同 `--model`）、`--share`（显式开启才发布到社区）、`--max-iterations`、`--no-parallel`、`--verbose`。

---

## 3. 已验证的环境事实（别重复踩坑）

- **本地模型**：ollama 在 `http://localhost:11434/v1`，无需 key。可用：`qwen2.5:3b`、`qwen2.5:1.5b`、`qwen2.5:0.5b`。
  - `qwen2.5:3b` **支持原生 tool_calls**（已验证）。
  - `qwen3:4b` 出现在 `/api/tags` 里，但调用报 `model "qwen3:4b" not found`（陈旧 manifest），**不要用**。
  - ollama 的上下文长度是 **4096**，提示词 + 9 个工具 schema 约 1600 tokens，还有空间，但别再加太多工具。
- **默认后端已切到本地**：`chat.py` 的 `OpenAIChatClient` 默认 `http://localhost:11434/v1`、model `qwen2.5:3b`；`pick_model()` 也认本地模型列表。`AGORA_LLM_BASE_URL` / `AGORA_LLM_API_KEY` / `AGORA_LLM_MODEL` 可覆盖。
- **WorkBuddy 网关** `http://127.0.0.1:50722/v1`（Bearer `local-workbuddy`）：曾经支持原生 tool_calls（minimax-m4、kimi-k3.2-flash 验证过），后来全部返回 **401**。**不要打印或外泄任何 key**。
- **DeepSeek**：`DEEPSEEK_API_KEY` 存在但 **402 余额不足**。`codex exec` 连不上。`claude` CLI 模型配置有问题。`kimi` CLI 会**自己动手改文件**，除非隔离 cwd 否则别拿它当后端。
- **Python**：系统解释器 3.9，**没有 pytest**，一律用 `python3 -m unittest`。`cryptography` 46.0.5 可用（conda）。
- **基准沙盒**：`/tmp/bench-proj`（`stats.py` 的 `median` 对偶数长度取错中值 + `test_stats.py` 断言 2.5）与 `/tmp/bench-home`（会话、账本、技能）。跑坏后要重置（见第 7 节命令）。
- 项目没有 `AGENTS.md`；但用户全局 `~/.agents/AGENTS.md` 有一条规则：**外部文件下载必须走 `opendrain-dal` MCP 的 `download`**，不要用 curl/wget 取外部文件（本轮只用本地网关/ollama，无外部下载）。

---

## 4. 已知问题与差距（诚实清单，按优先级）

### 4.1 已确认未实现 / 有 bug

1. **并行只读没实现**：`KernelConfig.parallel_reads` 字段和 `ThreadPoolExecutor` import 都在，但 `run()` 里**没有用**，所有工具串行执行。README 里"只读工具并行"的说法与代码不符。
2. **`result.ok` 语义太弱**：只是 `bool(turn.content.strip())` —— 模型说"我改好了"就算 ok。基准里 12 轮没修对，`ok=True`。应改为"有验证证据"（最近一次 Bash 退出码为 0，且发生在最后一次 Edit 之后）。
3. **`kernel.step` 失败不进 `trace.friction()`**：`friction()` 只看 `tool.needed` / `tool.failed` / `task.failed`。所以 `cmd_code` 跑完 `agent.cycle()` 基本是 `noop`（实测输出 `点金: noop {'already_capitalized': [], 'unsupported': []}`）。**点金循环对编程会话是空转的** —— 这是"最大化设计优势"的最大缺口。
4. **本地模型下 `Forge` 未验证**：`cmd_code` 把 `agent.toolsmith.coder` 设为 `APICoder(OpenAIClient(model=...))`，但 `qwen2.5:3b` 能否按 `APICoder` 要求的 JSON 契约产出合格源码，**没测过**。
5. **上下文压缩用模型自身总结**（`_summarize` 调 `client.complete`），3b 的总结质量未知，可能丢关键状态；压缩只在 `len(json.dumps(messages)) > 160000` 触发，基准从未触发过。
6. **`Edit` 按行号替换后行号会漂移**（没有回写/提示），连续行号编辑容易错位。
7. **`devtools.TEST_FILE_RE` 与 `kernel.TEST_FILE_RE` 两份重复定义**，改一处容易漏另一处。

### 4.2 真实基准结果（12 轮实测，必须知道）

- 离线脚本化基准（`demo/code_benchmark.py --scripted`）：**通过**。定位 → 跑测试 → 读 → 改 → 复跑，`iterations=6 tool_calls=5`，`tests_pass_after=true`。
- 真实 `qwen2.5:3b`：**12 轮未通过**。行为轨迹：
  - 第 1 轮：找到文件了，但去 `tests/` 目录找测试（测试在根目录）→ 已用工作区导览修复。
  - 第 2 轮：读到了 `FAIL: test_median_even`，但输出"I will now fix it"就停了 → 已用催办修复。
  - 第 3-4 轮：一轮吐 26 个重复工具调用 → 已用去重 + 上限修复。
  - 第 5-7 轮：改测试断言（2.5→2.0→3.5）、把测试体改成 `pass` → 已用测试保护修复。
  - 第 8-12 轮：坚持"测试写错了"、编造 `old_string`、在测试文件和错误的 `old_string` 上打转 → 内核护栏全部生效，但 **3b 模型就是没理解"偶数长度取两个中值平均"**。
- 结论：**内核机制是对的，3b 模型是瓶颈**。换更强的 OpenAI 兼容模型（只要支持原生 tool_calls）即可直接用同一套内核，代码里没有写死任何模型。

### 4.3 内核"没吃到的" Agora 能力

| 能力 | 模块 | 内核现在用了吗 |
|---|---|---|
| 记忆（可遗忘） | `memory.py` | 没有 |
| 承诺账本 | `obligations.py` | 没有 |
| 决策简报 / 议事台 | `briefing.py` | 只有 Talos 用了 `request_destructive` |
| 身份 / 凭证 / 收据 | `identity.py` | 没有（kernel.step 不进收据） |
| 长周期目标 | `goals.py` | 没有 |
| 回归集 / 共试 | `regression.py` | 没有（forge 的冒烟测试有，但 kernel 产出的修复不会成为回归用例） |
| 社区安装 | `community.py` | 有（`_expose_agent_tools` 暴露已装工具），但没有"内核内主动去市场找能力"的路径 |
| 资本账本 | `capital.py` | 只有 `cycle()` 里间接碰，且因 4.1-3 空转 |

---

## 5. 下一阶段目标：最大化设计优势

**总命题**：把内核从"Claude Code 的仿制品"变成"Claude Code 做不到的东西"。
Claude Code 没有资本化、没有锻炉、没有社区市场、没有赤铜印、没有共同回归。
**这些就是你的弹药，但前提是它们真的在内核循环里运转。**

### P0 —— 让资本化在内核里真的转起来（最高优先）

1. **失败进摩擦账本 → 点金能挖到缺口**
   - 在 `kernel._run_tool` / `run` 失败时写 `tool.failed` 或 `task.failed` 事件（带 `capability` 推断，如 `repair.<tool>`）。
   - 验收：跑一次 `agora code`（失败会话）后 `agora cycle` 能报出非 noop 的 `gaps_found`；能铸造/晋升至少一个 `repair.*` 能力；再跑一次同一任务，账本里出现"复用"。
   - 注意：`cycle()` 里 `gaps` 的 key 是 `item.get("capability") or ("repair.%s" % tool)`，`toolsmith.supports(key)` 要求 key 在 `TEMPLATES` 或有 coder —— 需要你决定"repair.*"这类缺口怎么处理（铸工具 / 只是记录 / 生成 procedure 技能）。

2. **`result.ok` 要有验证证据**
   - 规则：最后一次 `Edit`/`Write` 之后必须有 `Bash` 且退出码为 0，才允许 `ok=True`；否则 `ok=False` 并在 `reason` 里说明。
   - 验收：新增测试（`tests/test_kernel.py`）覆盖"模型说 Done 但没复跑 → ok=False"。

3. **实现并行只读**
   - `Read`/`Glob`/`Grep` 用 `ThreadPoolExecutor` 并发，写入与 `Bash` 保持串行；结果仍按 `tool_call_id` 顺序回灌。
   - 验收：测试里构造 3 个只读调用，断言它们并发（可用耗时或线程 id 断言）；`--no-parallel` 关闭。

4. **本地模型下验证 Forge 闭环**
   - 验收：在 `/tmp` 造一个小项目，让 `agora code` 铸一个模板库里没有的工具（例如 `text.count_words` 或 `csv.dedupe`），铸完当轮调用成功；`--share` 后另一个 `--home` 的 agent `community install` 能装上并在内核里调用成功。
   - 如果 3b 写不出合格源码：要么把 `APICoder` 的提示词/校验做得更宽容（重试、抽取代码块、放宽 schema 推断），要么在文档里如实记录"本地 3b 铸不了，需更强模型"。

### P1 —— 把 Agora 的差异化能力接进内核

5. **编辑后自动回读（读回验证）**：`Edit`/`Write` 成功后自动回读改动处，把 diff 片段附在工具结果里；连续失败 2 次则触发一次"读回比对"提示。这是 `loop.py` 已有的思想，搬进内核。
6. **戒律升级 + 重犯率度量**：现在 `LessonMiner` 只是正则匹配 + 固定文案。目标：能从失败轨迹里生成更具体的 procedure（带文件/命令上下文），并有一个"两次会话对比"实验证明第二次重犯更少。
7. **内核用 memory**：把项目约定（测试命令、目录结构、构建命令）写进 `memory`，下次会话注入 system prompt；用 `memory` 的"可遗忘"机制避免无限膨胀。
8. **内核用议事台**：遇到需要人拍板（破坏性、越权、跨仓库）时，Talos 把条目送进 `briefing`，会话暂停并给出可恢复点；`agora respond` 后能继续。
9. **内核产物进回归集**：一次成功的修复 → 自动生成一个回归用例（`_add_case` 已有），下次 `cycle` 用它做回归门。

### P2 —— 追平 Claude Code 的工程深度

10. **子代理 / 委派**：探索、测试、代码审查各一个受限子内核（共享 trace 与账本，但工具集受限）。
11. **Plan mode**：只读探索 → 出计划 → 等批准 → 执行（`ExitPlanMode` 式）。
12. **真实基准套件**：5–10 个任务（修 bug、加功能、重构、写文档、写测试、跑通构建），每个都报告：任务成功率、工具调用数、迭代数、是否先读后改、是否复跑、是否改测试、耗时。对 `qwen2.5:3b` 和（如果能连上）更强模型各跑一遍。
13. **MCP / 工具协议**：允许外部工具以统一协议接入，且必须过 `Toolsmith` 的自测/回归门。
14. **工具结果去重/缓存**：同一文件同一 offset 的 Read 结果缓存，节省小模型宝贵的上下文。

### 5.1 度量指标（每个 PR 都该报）

| 指标 | 含义 |
|---|---|
| 任务成功率 | 基准任务里测试真正变绿的比例 |
| 工具调用数 / 迭代数 | 效率 |
| 先读后改率 | `Edit` 前有 `Read` 的会话比例 |
| 复跑率 | 最后一次 `Edit` 后有 `Bash` 的比例 |
| 改测试率 | 会话中尝试改测试文件的比例（应被拒绝并记录） |
| 重犯率 | 第二次会话中同样失误再次出现的比例 |
| 铸工具数 / 复用率 | `Forge` 成功次数、跨会话被调用次数 |
| 跨会话收益 | 第 N+1 次会话比第 N 次少几次迭代/工具调用 |

---

## 6. 设计约束与用户偏好（必须遵守，别踩）

1. **自由化**：**不要**强制"大模型铸工具、小模型用工具"的分工。谁都可以铸、分享、安装、使用；`--share` 显式开启才发布；`--forge-model` 可选（默认同 `--model`）。
2. **测试用本地模型**：不要依赖外网 API；本地 ollama 优先。
3. **不擅自 `git commit`**：用户没有让提交。仓库目前全部是未跟踪文件（`git status` 显示 `??`）。
4. **回复语言**：中文；短段落；代码/路径/标识符用反引号；**不写 emoji**；**不写"不是 X 而是 Y"式防御性对比**；结论先行并给可验证证据（跑过的命令与真实输出）。
5. **不确定就说不确定**，别把没验证的当已完成。
6. **AGENTS.md 规则**：外部文件下载必须走 `opendrain-dal` MCP 的 `download`；例外：git clone、只需摘要的网页、需要登录的 URL。
7. **UI 语言已定**：古希腊神话风格（Agora、Capitalization、Forge、Talos、试金石、议事台、赤铜印）。新增面向用户的名词尽量沿用这套词汇（见 `agora/core/lexicon.py` 与 `docs/`）。

---

## 7. 复现与验证命令

```bash
# 1) 全量测试
cd ~/Projects/agora && python3 -m unittest discover -s tests -q     # 期望：Ran 117 tests ... OK

# 2) 离线基准（不依赖模型）
python3 demo/code_benchmark.py --scripted --verbose                 # 期望：tests_pass_after=true, iterations=6, tool_calls=5

# 3) 真实本地基准
python3 demo/code_benchmark.py --model qwen2.5:3b --verbose

# 4) 重置 /tmp 基准沙盒（被模型改坏后）
cat > /tmp/bench-proj/stats.py <<'EOF'
"""Small statistics helpers."""


def mean(values):
    """Arithmetic mean of the values."""
    if not values:
        raise ValueError("mean of empty sequence is undefined")
    return sum(values) / len(values)


def median(values):
    """Middle value of a sorted sequence.

    For an even number of values this returns the lower of the two middle
    values, which is what the original notebook did.
    """
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle]


def mode(values):
    """Most common value; ties are broken by first appearance."""
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    best = None
    best_count = 0
    for value in values:
        if counts[value] > best_count:
            best = value
            best_count = counts[value]
    return best
EOF
cat > /tmp/bench-proj/test_stats.py <<'EOF'
import unittest
from stats import mean, median, mode


class StatsTest(unittest.TestCase):
    def test_mean(self):
        self.assertAlmostEqual(mean([1, 2, 3, 4]), 2.5)

    def test_median_odd(self):
        self.assertEqual(median([3, 1, 2]), 2)

    def test_median_even(self):
        # An even-length sequence should average the two middle values.
        self.assertEqual(median([1, 2, 3, 4]), 2.5)

    def test_mode(self):
        self.assertEqual(mode([1, 2, 2, 3]), 2)
EOF
cd /tmp/bench-proj && python3 -m unittest discover   # 期望：FAILED (failures=1)
```

> 跑真实模型时每次调用约 10–30 秒，25 轮可能超过 10 分钟。建议后台运行并盯 `sessions/<id>.jsonl`（每回合落盘），不要干等。

---

## 8. 接手第一步清单

1. 读 `README.md` 的"编程内核"一节、`SPEC.md` 第 9 节、`agora/core/kernel.py` 的 `run()` / `_nudge_for()` / `_run_tool()`。
2. 跑一遍上面第 7 节的 1) 2) 两条命令，确认基线全绿。
3. 先做 **P0-2（`result.ok` 要有验证证据）** 和 **P0-1（失败进摩擦账本 → 点金不空转）** —— 这两条决定"设计优势"是否真的被内核用上。
4. 每做一条都加测试、跑全量、在 `README.md` / `SPEC.md` 对应处更新说明（保持文档与代码同步）。
5. 不要改 `docs/` 下的 UI 交付物，除非用户另说。
