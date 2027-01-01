<p align="center">
  <a href="https://yoyo636.github.io/agora/"><img src="assets/agora-logo.svg" alt="agora — Ἀγορά τοῦ Λόγου · Assembly of Logos" width="720"></a>
</p>

<h1 align="center">Agora</h1>

<p align="center"><i>Ἀγορά τοῦ Λόγου</i> · <span>Assembly of Logos</span></p>

<p align="center">
  <a href="https://github.com/yoyo636/agora/actions/workflows/tests.yml"><img src="https://github.com/yoyo636/agora/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <a href="https://github.com/yoyo636/agora/releases"><img src="https://img.shields.io/github/v/release/yoyo636/agora?color=b3432e" alt="release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-1b1310" alt="license"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B-3a6ea5" alt="python">
  <a href="https://github.com/yoyo636/agora/stargazers"><img src="https://img.shields.io/github/stars/yoyo636/agora?style=social" alt="stars"></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b> · <a href="https://yoyo636.github.io/agora/">官网</a> · <a href="docs/BENCHMARKS.md">基准报告</a> · <a href="https://github.com/yoyo636/agora/discussions">讨论区</a>
</p>

**Agora 是一个 MIT 开源的终端编码 Agent**（Python 3.9+，核心零第三方依赖）：遇到不会的事**现场锻造新工具**，过自测与回归后沉淀为可复用技能；按模型算力强弱（`--model-tier auto`）**自动调整工具挂载量与纠偏策略**。支持本地 Ollama 和任意 OpenAI 兼容端点，专项强化后端代码、Blender 建模与 Godot 游戏。

```bash
uv tool install "git+https://github.com/yoyo636/agora"   # 或 pipx install "git+https://github.com/yoyo636/agora"
```

![Agora 终端演示：失败测试 → 修改 → 复跑通过 → Verified](assets/demo.gif)

### 同模型配对 A/B 对比 Claude Code `2.1.178`（每题 n=1，方向性证据）

完全相同的模型（`sensenova-6.9-flash`）、thinking budget（`8000`）、上下文（`200k`）、最大输出（`16384`），独立工作区 + 隐藏 oracle，输赢和原始数据全部公开在 [docs/BENCHMARKS.md](docs/BENCHMARKS.md)。

| 指标 | Agora（优化前） | Agora（开启三档画像） | Claude Code |
|---|---|---|---|
| 干净交卷（已验证且未撞上限/超时） | 5/6 | **6/6** | 6/6 |
| 工具调用总次数（6 题） | 236 | 79 | 76 |
| 单题耗时求和 | 1321.1s | **748.7s** | 1616.4s |
| 隐藏 oracle 通过 | 6/6 | 5/6* | 6/6 |
| 估算 token 费用（按 ¥1 / ¥0.1 / ¥4 每百万） | — | **¥0.474** | ¥2.654 |

\* 配对当时 `b03` 因 Blender playbook 误导把位移烘进了顶点（oracle 未过）；修正 playbook 后 `b03` 单独复测 **88.4s / 9 轮通过**（见[基准报告](docs/BENCHMARKS.md)）。费用按该网关刊例价估算，Claude 侧该端点 `cache_read_input_tokens=0`，¥ 数值仅作同端点量级参考而非通用倍率。**每题 n=1，是方向性证据而非统计显著证明。**

**多样本配对统计（2027-01-02，5 题 24 组同种子配对）：** 除上表外，仓库新增配对统计工具（`benchmarks/paired_sign_test.py`）并累积了 24 组同种子配对（`k20`、`b15`、`g13`×12、`b16`、`k22`），精确符号检验结果：Oracle 通过 24/24 vs 23/24（Fisher p=1.0），干净交卷 24/24 vs 20/24（p=0.109），**墙钟在 23/24 对更快（p=5.7e-06）**，**成本在 21/24 对更省（p=1.5e-03；总 ¥3.19 vs ¥14.48，4.54×）**——速度与成本已具备统计显著性，通过率优势仍是支持性证据而非证明（见 [§20](docs/BENCHMARKS.md)）。

**Harness 开销（离线实测，`benchmarks/harness_perf.py`，见 [§21](docs/BENCHMARKS.md)）：** 每轮固定开销（系统提示词 + 工具 schema）默认 `medium` 档 3.1k token，三档 × 三域在 2.4–3.8k 之间；分档挂载为 strong 24/2、medium 17/9、weak 12/14（激活/延迟工具）。`import agora.cli` 约 36–60ms。2027-01-02 的专项优化让锻造流水线在同等保证下开销更低：`ToolRegistry` 查询 2.17ms → 0.18ms（12.4×）、4 例资本化周期 304ms → 253ms（1.20×），Ollama 自动探测优先选择已驻留内存的模型。

如果 Agora 对你有用或有趣，欢迎点一颗 ⭐ 让更多开发者看到；也非常欢迎按 [Benchmark 模板](https://github.com/yoyo636/agora/issues/new?template=benchmark.yml) 提交复测结果（无论输赢）。

一个会复利、能自己长出新能力、最终长成社区的 agent。

**主张：上限不由出厂设定决定。**

现有 agent 的能力是"接入更多"——更多渠道、更多集成、更多 app。Agora 的轴是"生成更多"：
遇到没做过的事，它自己造工具；造出来的东西要过自测和回归集才准上岗；每一轮把成果
沉淀成资产，资产被复用就产生资本；多轮之后，它比出厂时强得多。

## 它有三样东西

**一个循环**（`core/loop.py`）

```
观察 → 思考 → 行动 → 读回验证 → 继续 / 停止
```

- 动手前先看：读文件、查记忆、列能力、回顾刚做过什么
- 不相信自己的动作报告：改完文件**读回来比对**，查询结果**检查是否为空**
- 停下来必有理由：验证通过 / 需要人 / 步数用尽 / 同一动作重复（无进展）
- 空结果不算成功，"报告成功但实际没改"也不算

**一双手**（`core/systemtools.py`，随身自带）

`fs.read` `fs.write` `fs.edit` `fs.list` `fs.search` `fs.exists` `fs.move` `fs.delete`
`shell.run` `git.run`

每只手都声明它对世界做什么：`read` 只观察，`write` 改文件，`destructive` 删除或跑任意命令。
**默认授权只覆盖前两级**，破坏性动作需要一份显式带 `destructive` 权限的授权，否则被拦下并进你的简报。
每次写操作留下路径与前后哈希，可以回答"它到底改了什么"。

**一个会长的技能库**（资本化循环）

领域能力（CSV 聚合、日志分析、JSON 查询……）不是自带的，是遇到缺口时现场造出来、
过自测和回归集才晋升为可复用资产的。

## 编程内核（`agora code`）

对标 Claude Code 的那一半：模型自己决定，内核负责执行、把结果原样送回模型的上下文、一路跑到事情真的做完。

**工具**（`core/devtools.py`，与 Claude Code 同一套契约）

`Read`（带行号，支持 offset/limit）`Write` `Edit`（原文必须唯一，歧义时报错并给出当前内容；也支持按行号整行替换）`Glob` `Grep`
`Bash`（在项目目录执行，破坏性命令需赤铜印）`TodoWrite` `Forge`（会话中铸新工具）`Talos`（呈请议事台）

**扩充工具目录，但不把 schema 塞满**（`core/extratools.py`、`core/modeltuning.py`）
在基础工具、运行时工具（`ProcessStart`、`HttpRequest`、`SqliteQuery` 等）与领域工具之上，新增 **10 个高价值紧凑工具**：
`MultiEdit`（内存中先全部校验再一次性写盘的批量替换，失败不留半改状态）`TestRun`（自动识别并运行项目测试，回灌精简 `PASS`/`FAIL [exit N]` 摘要）
`SyntaxCheck`（Python `ast.parse` / JS `node --check` 语法检查）`HttpBatch`（并发批量 HTTP 请求，返回状态码直方图）`GitDiff`（status/diff/staged/stat/log）
`WebFetch`（抓取网页并剥离脚本标签转纯文本）`JsonQuery`（按点路径查询 JSON 字段）`FindSymbol`（函数/类等定义正则定位）`ImageStats`（纯标准库解析 PNG，返回尺寸、平均色、亮度标准差与目标色覆盖率/bbox）
`ViewImage`（把 PNG/JPEG/WebP 渲染图附到下一条消息里，让多模态模型直接“看”；大 PNG 用纯标准库自动缩小，`weak` 档与 `--vision off` 默认禁用）。

**目录里有 ≠ 默认全挂载**：内核按模型档位只激活子集，其余工具通过 `ToolLoad` 按需启用；如果模型没先调 `ToolLoad` 就直接调用某个延迟工具，内核也会**自动加载并在当轮执行**，不会报“工具不存在”。

**内核做的事**（`core/kernel.py`）

- **原生 tool-calling**：模型直接吐 tool calls，不需要它写 JSON 等我们解析
- **工具结果标准回灌**：每个调用对应一条 `role:"tool"` 消息（1:1 带 `tool_call_id`），全文进上下文
- **工作区导览**：启动时把项目顶层文件清单写进 system prompt，省掉小模型瞎猜路径的那一步
- **读后再改**：文件没读过就 `Edit` 会被拒绝；`old_string` 找不到时直接返回当前内容
- **防作弊**：任务是"让测试通过"时，拒绝改写测试文件
- **催办**：只说不做、没改文件、改完不复跑、上一条命令失败——内核把失败的输出片段喂回去让它继续（按模型档位限制上限：`strong` 2 次、`medium` 4 次、`weak` 6 次；关闭分档画像时的旧默认行为为 5 次）
- **单轮调用去重与上限**：一轮里相同的调用只执行一次，最多执行 8 个
- **只读工具并行**：连续成批的 `Read`/`Glob`/`Grep` 用 `ThreadPoolExecutor` 并发执行，写入与 `Bash` 保持串行；结果严格按原调用顺序回灌；`--no-parallel` 可关闭
- **完成须有验证证据**：`Edit`/`Write`/`MultiEdit` 成功后，最后一次修改之后必须有通过的验证（`Bash` 退出码 0、`TestRun` 通过，或领域验证工具 `BlenderRun`/`BlenderInspect`/`BlenderRender`/`GodotRun`/`GodotCheck` 通过）才判 `result.ok=True`（未复跑或失败会在 `reason` 写明原因）。**验证平台期早停**：验证已通过且连续多轮只做重复检查不再产生新修改时，按 `plateau_grace` 阈值干净总结退出，不再空转到 60 轮上限；若迭代上限耗尽但修改已通过验证，也判 `ok=True`，不再误写 `task.failed` 污染点金学习。
- **失误进摩擦账本 → 点金 → 戒律复用**：工具失败（含 `Bash` 非零退出）写 `tool.failed`（`capability=repair.<Tool>`），会话未通过验证写 `task.failed`。`cycle()` 对 `repair.*` 缺口不再硬铸代码工具，而是经回归门晋升 `kind="procedure"` 的戒律技能并登记资本资产；下一次内核会话自动注入该戒律，会话结束写 `skill.reused` 事件并用 `capital.record_use` 记复用账
- **上下文压缩**：超出预算就把旧回合压成工作摘要，任务陈述保留
- **会话落盘**：每回合写入 `sessions/<id>.jsonl`
- **戒律**：编程中的失误也会被 `lessons.py` 沉淀为 procedure 技能，下一次会话自动注入 system prompt（内核独立使用时也会自动补上未注入的戒律）
- **已证明的能力直接可调**：agent 自己铸的或从社区装的能力，初始化时注册为可调用工具；内核中调用它们的成败会写 `tool.ok`/`tool.failed` 并记入资本账本

**日常主力稳定性保障**（`core/chat.py` / `core/kernel.py` / `core/checkpoint.py`）

- **本地 Ollama 原生大上下文通道**：`/v1/chat/completions` 会忽略 `num_ctx` 并固定在 4096 token 静默截掉左侧 system 规则和早期工具结果；本地 Ollama 默认自动切到原生 `/api/chat` 并设 `num_ctx=16384`（`--num-ctx` 或 `AGORA_LLM_NUM_CTX` 可调），`ollama ps` 实测 CONTEXT 变为 16384
- **网络重试与优雅收尾**：对 HTTP 408/409/425/429/5xx 与连接超时做指数退避重试（默认 3 次，`ChatError.retryable` 区分可重试与 401/404 等致命错误）；重试耗尽或模型报错时内核不抛栈，而是返回 `ok=False`、写 `kernel.error`/`kernel.done` 并落盘当前进度
- **按 token 预算防截断**：按 CJK/拉丁比例估算 token，压缩阈值预留输出与工具 schema 空间；每次请求动态下调 `max_tokens` 保证“输入 + 输出”不超过上下文窗口
- **不破坏协议结构的压缩**：切割点绝不拆开 `assistant.tool_calls` 与其 `role:"tool"` 回复；无可压缩的旧回合时对超大工具输出做保留首尾的中段折叠，避免单条大文件输出撑爆上下文
- **会话完整落盘与断点续跑**：每条真实消息（含完整 `tool` 输出与 tool_call）即时写入 `sessions/<id>.jsonl`；`--resume <session_id>` 恢复上下文（自动补齐中断产生的悬空 `tool_calls` 再续跑）；Ctrl-C 不抛栈，收尾退出码 `130`
- **工作区快照与一键回滚**：`agora code` 默认在运行前把项目源码文件快照到 `<home>/checkpoints/<session_id>/`（跳过 `.git`、虚拟环境、构建目录和超大二进制）。无论改动来自 `Edit`/`Write` 还是 `Bash`（改/删/新建文件），`agora rollback <session_id>` 都能精确恢复与清除；缺失 manifest 时拒绝动任何文件；`--no-snapshot` 可关闭
- **可选容器沙箱**（`--sandbox docker|podman`）：每条 `Bash`（以及经 `Bash` 运行的 `TestRun`）命令都在一次性容器里执行——工作区挂到 `/work`，`--cap-drop=ALL`、`no-new-privileges`、pids/内存/CPU 限额、`--user <uid>:<gid>`，默认 `--network none`（要联网需显式传 `--sandbox-network`）；每条命令结束和超时都会删除容器。运行时或守护进程不可用会**失败闭合**（任何模型调用之前以退出码 2 退出），绝不静默回退到宿主机执行；沙箱模式下 `ProcessStart` 被拒绝。默认镜像 `python:3.12-slim`（`--sandbox-image` 换你的工具链）。已在 Docker 29.4 上实测：工作区写入保留、容器内网络不可达、`CapEff 0000000000000000`、超时后容器已清理。哪些工具仍在宿主机见 `SECURITY.md`。
- **模型预检**：运行前先核对服务端 `/models` 列表，模型名打错立即退出（退出码 2）并列出可用模型；陈旧 manifest 导致的生成 404 在首轮以 `llm_error` 干净退出
- **参数与编辑护栏**：模型吐出非法 JSON 参数时不执行工具、直接回传纠正提示；`Edit` 行号替换后回显当前上下文行与新总行数，避免连续行号编辑错位
- **跨轮重复失败熔断**：同一 `(tool, args)` 在本会话连续失败 2 次后，第三次起直接拦截执行并回传换思路提示，阻断小模型对同一组错参数死磕几十轮的死循环
- **实时进度与后处理隔离**：`--verbose` 在工具每步完成时立即流式打印（`flush=True`），网络重试在 stderr 即时提示退避进度；会话结束后的戒律挖掘、点金与 `--share` 整体有异常隔离，后处理出错只打印告警，绝不吞掉主任务结果与回滚命令

**用法**

```bash
# 默认用本地 ollama（qwen2.5:3b），可用 AGORA_LLM_* 覆盖
python3 -m agora.cli --home ~/.agora code "项目里有失败的测试，请定位并修复，让全部测试通过。" --cwd ~/myproj --verbose

# 指定模型；Forge 可以另用一个模型；--share 把本次铸造的工具放进社区市场
python3 -m agora.cli --home ~/.agora code "..." --cwd . --model qwen2.5:3b --forge-model qwen2.5:3b --share

# 跨 --home 共享市场：两个 agent 使用同一个 AGORA_COMMUNITY_HOME 指向的市场目录
AGORA_COMMUNITY_HOME=/tmp/agora-market python3 -m agora.cli --home /tmp/a1 code "..." --share --model qwen2.5:3b
AGORA_COMMUNITY_HOME=/tmp/agora-market python3 -m agora.cli --home /tmp/a2 community install --skill skill_cap_xxx
AGORA_COMMUNITY_HOME=/tmp/agora-market python3 -m agora.cli --home /tmp/a2 code "..." --model qwen2.5:3b

# 日常主力相关：续跑中断会话、回滚某次会话的工作区改动、指定上下文窗口
python3 -m agora.cli --home ~/.agora code "接着刚才的改完" --cwd . --model qwen2.5:3b --resume <session_id>
python3 -m agora.cli --home ~/.agora rollback <session_id> --cwd .
python3 -m agora.cli --home ~/.agora code "..." --cwd . --num-ctx 32768

# 换机器先自查：Python、home 可写、模型档位、凭证、可选工具，加 --probe 再探一次模型端点
python3 -m agora.cli --home ~/.agora doctor --model qwen2.5:3b --probe

# 不可信模型 / 防提示注入：Bash 在一次性容器里跑（Docker/Podman 不可用会直接失败，不会退回宿主机）
python3 -m agora.cli --home ~/.agora code "修复失败的测试" --cwd ~/myproj --sandbox docker --sandbox-image python:3.12-slim

# 基准：临时项目 + 真实失败测试，报告是否自己跑测试/读代码/改对/复跑
python3 demo/code_benchmark.py --model qwen2.5:3b
python3 demo/code_benchmark.py --scripted   # 离线确定性版本
```

### 模型三档专项优化（`--model-tier auto`，`agora code` 默认开启）

`agora/core/modeltuning.py` 按型号规则把模型分为三档：`strong`（算力/推理旗舰编码模型，如 Opus、Sonnet 5、GPT-5 Pro、DeepSeek R1、≥64B 本地模型）、`medium`（Flash / Haiku 级快模型，编码能力够但容易陷入过度验证循环）、`weak`（≤14B 小参数本地模型或指令遵循偏弱端点）。无需调 API 即可用 `agora model-tier <型号> --domain backend --json` 查看分档理由、参数与工具 schema 估算 token 数。

| 档位 | 适用模型 | 温度 | 最大催办 | 平台期宽限 | 单条工具输出上限 | 后端域：激活 / 延迟工具数（schema 估算 token） |
|---|---|---|---|---|---|---|
| `strong` | 旗舰编码模型，少干预、宽工具面 | 0.2 | 2 | 3 | 12,000 字符 | 24 / 2（仅 Forge、Talos 延迟；约 3,633 token；启用视觉） |
| `medium` | Flash / Haiku / SenseNova 6.9 类快模型；收敛契约 + 验证平台期早停 | 0.15 | 4 | 2 | 8,000 字符 | 18 / 8（约 2,895 token；启用视觉） |
| `weak` | 1B–14B 小模型；最小工具面 + 具体验证步骤指引 | 0.1 | 6 | 2 | 5,000 字符 | 13 / 13（约 1,993 token；视觉关闭） |

三档系统提示词都拼接了**停止契约（stop contract）**：要求模型忽略与当前任务无关的 playbook 条目（比如任务没要求分页/幂等时不要硬加），并在一次干净端到端验证通过后立即总结停止，不自行发明新压测或反复美化。

- `--model-tier auto|strong|medium|weak|off`：CLI 默认 `auto`；传 `--model-tier off` 恢复未引入分档画像前的内核旧行为（不延迟挂载工具、温度 0.2、无平台期早停）。你显式传入的 `--temperature` 与 `--max-iterations` 始终优先于画像默认值。
- `--probe-model`：可选的实测微探针（两道无需工具的小题：严格 JSON 格式 + 修复 `first([])` 空列表异常，探测时临时关闭 thinking budget）。得分 <50 降一档；结果缓存 24 小时于 `<home>/model_tiers.json`。
- `--prices input,cache_read,output` / `--max-cost CNY`：费用纪律。`--prices` 按每 100 万 token 的 CNY 单价（输入、缓存读、输出）计；`agora code` 跨轮累计 token 用量，结束时打印 `usage: input=… cache_read=… output=… est_cost=¥…`（终端 UI 与 `/status` 同步显示）。`--max-cost` 是硬上限：在开始任何新工具工作前，估算费用达到该值即以 `reason=cost budget reached` 停止（需配合 `--prices`）。
- Anthropic 协议的提示缓存：`--protocol anthropic` 下自动在 system、工具定义与对话尾部各打一个 ephemeral cache 断点，多轮工具循环从第二次请求起按缓存读计费（实测兼容网关 `input=3002 cache_read=2560`）；网关不接受该字段时自动去标重试一次，`AGORA_PROMPT_CACHE=0` 可手动关闭。
- `--vision auto|on|off`：`ViewImage` 的图片附件开关。`auto` 随档位画像（`strong`/`medium` 开、`weak` 关），`on`/`off` 强制开关。图片按 `--protocol` 分别编码为 Anthropic `image` 块或 OpenAI `image_url` data URL；关闭视觉时 `ViewImage` 返回错误，零成本的 `ImageStats` 仍是默认选择。

```bash
agora model-tier sensenova-6.9-flash --domain backend --json
agora code "修复失败测试" --cwd . --model sensenova-6.9-flash --model-tier auto
agora code "建一个可水密 3D 打印的杯子" --cwd . --domain blender --model claude-sonnet-5   # 自动识别为 strong
```

**本地 3B 铸造与共享实测**（`qwen2.5:3b`，`AGORA_COMMUNITY_HOME` 共享市场）

- `APICoder` 已改为容错契约：接受 Python 代码块直出（不再强迫 3B 把多行源码转义进 JSON），自动补 `AGORA_RESULT` 入口（自带 `sys`/`json` 导入），AST 校验失败带原因重试最多 3 次。`text.count_words` 实测约 2.6 秒过自测与冒烟。
- 端到端实测：agent A 在内核第 1 轮调用 `Forge` 铸出 `cap_text_count_words`，第 2 轮当轮调用返回正确词数；`share_tool` 发布后，另一个 `--home` 的 agent B `install_capability` 装上（`origin="community"`），在内核中自动暴露并由 `qwen2.5:3b` 成功调用，`tool.ok` 与复用计入 agent B 账本。

**基准结果**（临时项目，`median` 对偶数长度取错中值，4 个测试里 1 个失败）

- 离线脚本化：定位 → 跑测试 → 读源码 → 改对 → 复跑通过，`iterations=6 tool_calls=5`，`tests_pass_after=true`
- 真实本地 `qwen2.5:3b`：能定位测试、跑测试、读源码，但始终没有理解"偶数长度要取两个中值的平均"，
  会去改测试断言、编造 `old_string`，12 轮后仍未修对。内核的护栏（测试保护、读后再改、催办）全部按预期生效，
  瓶颈在 3b 模型的推理能力。换成更强的 OpenAI 兼容模型即可直接使用同一套内核。

## 快速开始

**安装**（Python 3.9+；核心包零第三方依赖）：

```bash
# 一条命令安装 `agora` 命令（推荐；安装全屏 TUI 附加依赖用 "agora-agent[tui]"）
uv tool install "git+https://github.com/yoyo636/agora"
# 或
pipx install "git+https://github.com/yoyo636/agora"

agora --help
agora ui --plain        # 纯行模式，零额外依赖
agora status
```

**平台支持**：macOS/Linux 与 Windows 均可运行。Windows 下 Bash 工具优先使用 Git Bash（装了 Git for Windows 就有），没有时退回 cmd.exe；系统提示词会告知模型当前 shell 类型，Python 以 `python` 调用。全屏 TUI 基于 Textual（建议在 Windows Terminal 中使用）；`agora ui --plain` 全平台可用。密钥文件权限（`~/.agora`）在 macOS/Linux 上依赖 POSIX 位——Windows 上请把用户主目录当作用户私有（暂无 ACL 加固）。

macOS / Linux 用 Homebrew 也可以（formula 见 [`Formula/agora.rb`](Formula/agora.rb)，已发布到 tap 仓库 [`yoyo636/homebrew-agora`](https://github.com/yoyo636/homebrew-agora)，固定到 v0.2.1 的 sdist 与其 sha256）：

```bash
brew install yoyo636/agora/agora
agora --help
```

也可以不安装，直接 clone 仓库运行（此时把下面的 `agora` 换成 `python3 -m agora.cli`）：

```bash
git clone https://github.com/yoyo636/agora.git
cd agora

# 六个端到端演示 + 一个验收 + 一个对照实验
python3 demo/loop_demo.py             # 循环：观察 → 行动 → 读回验证
python3 demo/hands_demo.py            # 手：读、改、搜、写、删除被拦、补授权后放行
python3 demo/capitalization_demo.py   # 冷启动造工具 → 复用 → 资本化晋升 → 自主产出
python3 demo/attention_demo.py        # 代理身份、行动凭证、劝退、决策简报
python3 demo/community_demo.py        # 两个 agent 共享一个能力市场
python3 demo/compounding_experiment.py # 复利对照实验（有对照组）
python3 demo/acceptance.py            # A1–A10 + 社区共享验收，生成 ACCEPTANCE.md

# 单元测试（424 项）
python3 -m unittest discover -s tests -v

# 命令行
python3 -m agora.cli --home ~/.agora status
python3 -m agora.cli --home ~/.agora task "统计 ~/Projects/agora/demo/sales.csv 各地区销售额"
python3 -m agora.cli --home ~/.agora fs read <path>
python3 -m agora.cli --home ~/.agora fs edit <path> --old "旧" --new "新"
python3 -m agora.cli --home ~/.agora fs search <pattern> --path .
python3 -m agora.cli --home ~/.agora fs write <path> --content "内容"
python3 -m agora.cli --home ~/.agora grants add --scope "*" --destructive   # 打开破坏性操作
python3 -m agora.cli --home ~/.agora cycle        # 跑一轮资本化
python3 -m agora.cli --home ~/.agora autonomous   # 资本化 + 自主行动
python3 -m agora.cli --home ~/.agora capital      # 资本账本
python3 -m agora.cli --home ~/.agora identity     # 代理身份与凭证
python3 -m agora.cli --home ~/.agora receipts verify
python3 -m agora.cli --home ~/.agora brief        # 需要你拍板的几件事
python3 -m agora.cli --home ~/.agora respond <item_id> reject --note "先别做"
python3 -m agora.cli --home ~/.agora goals add --title "每周复盘" --milestone "统计 demo/sales.csv 各地区销售额"
python3 -m agora.cli --home ~/.agora goals advance <goal_id>
python3 -m agora.cli --home ~/.agora community members
python3 -m agora.cli --home ~/.agora community health
python3 -m agora.cli --home ~/.agora channel poll --inbox in.jsonl --outbox out.jsonl
```

### 终端交互界面（`agora ui`，全屏 TUI + 纯行模式）

界面只跑在终端里，不需要浏览器或图形界面；文案为**纯英文 + 希腊神话词汇**（不懂术语输入 `/help`）。

**品牌标志（Flame Signature · 手写签名 × 熔炉渐变）**：白色手写笔刷签名 `agora`（SignPainter 轮廓转曲为纯路径）叠在玫红/珊瑚/琥珀/紫罗兰色的弥散“锻炉火焰”渐变上；下方希腊标语 `Ἀγορά τοῦ Λόγου` 与英文 `ASSEMBLY OF LOGOS` 使用 Didot-Bold 高对比衬线体、加宽字距并全部转曲，不依赖系统默认字体。所有资产由 `agora/ui/brand.py` 统一色场输出：全屏 TUI HeroCard 把 64×9 字符网格按同一火焰色场逐格上背景色，中行叠白色 Unicode 数学粗手写体 `𝓪 𝓰 𝓸 𝓻 𝓪`，标语希腊文斜体金色 + 英文大理石白；纯行模式用 24-bit ANSI 输出同一横幅（无色彩时退为文本边框版）；矢量资产为 `assets/agora-signature.svg`（透明底白色签名）与 `assets/agora-logo.svg`（1600×1000 火焰渐变 + 签名 + 双行标语，README 顶部居中展示）。

**启动方式**（两种模式共用同一内核桥与全部斜杠命令，自动选择或显式指定）：

```bash
# 1) 全屏 TUI（需要 Textual 与真实 TTY；`uv tool install "agora-agent[tui]"` 或仓库 .venv）
agora ui --cwd . --model qwen2.5:3b
# 2) 纯行模式（标准库即可，无需安装任何依赖；管道/脚本/无 TTY 也自动回退到它）
python3 -m agora.cli ui --plain --cwd . --model sensenova-6.9-flash
# 3) 查看完整启动说明、按键与命令手册（不启动界面）
python3 -m agora.cli ui --help
# 常用参数：--cwd --home --model --base-url --api-key --num-ctx --resume --no-snapshot --no-color
```

选择规则：`--plain` 强制纯行模式；`--tui` 强制全屏（缺 Textual 或非 TTY 时给出明确报错并以退出码 2 结束）；不带参数时，有 Textual 且 stdin/stdout 都是 TTY 走全屏 TUI，否则自动回退纯行模式并在 stderr 提示一行原因。凭证可走环境变量 `AGORA_LLM_BASE_URL` / `AGORA_LLM_API_KEY`。

**全屏 TUI 输入提示、输出与错误反馈**
- 底部固定多行输入框提示 `Speak to the Oracle, Archon… (/ for commands, /help for myth terms)`，左侧金色 `Ω` 符；`Enter` 发送，`Ctrl+J`/`Shift+Enter` 换行，`/` 弹出内联命令补全（`↑/↓` 选择、`Tab` 补全、`Enter` 执行），`Esc` 打断运行中的回合，`Ctrl+C` 运行中打断/空闲退出，`Ctrl+Q` 退出。
- 输出：顶部神殿状态栏（模型 + 折叠后的项目路径）、实时状态栏（神谕阶段短语与旋转符）、流式渲染的 `Δελφικὴ Πυθία · DELPHIC ORACLE` 回复、`ThoughtBlock` 推理折叠、可点击展开的 `ToolCard`（`✓` 月桂绿成功 / `✗` 陶土红失败，`Bash` 以非零退出判定失败）。
- 错误反馈：模型重试显示 `Oracle storm — retry n/N` 金框；模型/工具错误红框面板；回合结束行明确 `✓ Verified` / `✗ Unverified`（下一行附 `reason`）/ `◌ Interrupted`；未知斜杠命令返回 `Unknown command` 红框并提示 `/help`。
- Talos 青铜印章弹窗：破坏性命令暂停工作线程并弹窗，`Y` 单次放行、`A` 本会话放行、`N`/`Esc` 拒绝；模型/会话选择器支持输入过滤、`Enter` 确认。

**纯行模式（`agora ui --plain`）输入提示、输出与错误反馈**
- 启动横幅打印模型、接口地址、项目路径（快照开关）与会话 id；提示符为金色 `Ω › `。
- 行内事件：`  consulting the oracle… (Ctrl+C interrupts)` → 流式正文 → `  → Tool  preview` → `  ✓/✗ Tool  preview  0.02s  摘要`（`Bash` 退出码非 0 显示 `✗`）；结果行 `  ✓ Verified / ✗ Unverified / ◌ Interrupted  elapsed · turns · calls · Modified:N`，未验证时下一行红字 `reason: ...`，并提示 `session sess_xxx · /diff to inspect · /rollback to restore`。
- 错误反馈：面板统一为 `── Title ──`（`error` 红色、`gold` 金色、普通青铜色），如 `Models error`、`Resume failed`、`Rollback failed`、`Unknown command`；重试 `  ! Oracle storm — retry n/N`；中断提示 `  ! Hermes' caduceus raised — cancelling the running turn…`；离开时打印 `Leaving the Agora. Session sess_xxx saved.` 与 `Resume with: agora ui --resume sess_xxx`。
- 交互菜单：`/model`（列出模型编号，输入数字或模型名，`Enter` 取消）、`/resume`（列出会话编号/时间/首句，输入数字或会话 id）、`/rollback` 需 `[y/N]` 确认、Talos 询问 `Seal? [y] once  [a] rest of session  [N] refuse › `；`Ctrl+C` 打断当前回合，`Ctrl+D` 或 `/quit` 退出。
- 事件循环：工作线程跑 `kernel.run`，主线程轮询队列实时打印；`permission` 事件在主线程同步提问并 `answer_permission`，全程纯键盘完成。

**斜杠命令结构**（两种模式一致，输入 `/` 可浏览、`/help` 看手册与神话词表）：`/help`、`/model [name]`、`/models`、`/resume [id]`、`/sessions`、`/diff`、`/rollback [id]`、`/clear`、`/status`、`/tools`、`/skills`、`/capital`、`/gild`（点金）、`/touchstone [cmd]`（试金石）、`/cancel`、`/quit`。

**UI 与内核解耦**：`agora/ui/bridge.py` 纯 Python 零 Textual 依赖，通过内核只读回调（`on_delta`、`on_reasoning`、`on_tool_start`、`on_step`）与 `cancel_event` 驱动界面；`agora/ui/launcher.py` 负责模式选择与 `--help`；内核业务逻辑未改动（戒律文本已统一为英文以免中文泄漏进界面）。

## 专项强化训练场（Blender · 3D 游戏 · 后端）

通用 agent 在脚本化 3D 与后端并发上翻车的原因相同：没人量过产物。Agora 为此提供三个领域包与一套公开训练场：

- **领域包**（`agora/core/domains.py`）：`agora code --domain blender|game|backend ...` 会把该领域的 playbook 与验证契约注入内核提示词；`agora domains [blender]` 可单独打印。每个包还带失败签名，`LessonMiner` 会把它们蒸馏成下一会话的 procedure 技能（领域规则 12 条，总计 30 条）。未传 `--domain` 时会按工作区自动推断（`project.godot`、含 `import bpy` 的 `build.py`、`.blend`）。
- **领域工具**（`agora/core/domaintools.py`、`agora/core/runtime.py`）：每个会话自带 `ProcessStart` / `ProcessLogs` / `ProcessStop` / `ProcessList`（真正后台运行的服务与日志）、`HttpRequest`（直接返回状态码与响应体，不用解析 curl）、`SqliteQuery`（默认只读，`write=true` 才可写）。`--domain blender` 追加 `BlenderRun`、`BlenderInspect`（新进程重开 `.blend`/`.glb`，报告实测尺寸、拓扑、材质数值）、`BlenderRender`（Cycles 渲染并报告覆盖率、均值色与主色板）；`--domain game` 追加 `GodotRun` 与 `GodotCheck`（场景引用、无头启动、首条 SCRIPT ERROR）。内核还会在首轮前读取 `AGENTS.md`/`CLAUDE.md` 并识别项目自带的测试命令。
- **训练场**（`training/`）：30 道题，隐藏 oracle 在 agent 工作区之外运行并测真实状态——Blender 10 题（无头重开产物，量几何、材质、渲染像素、绑定权重、布尔打孔、曲线管道、关键帧转台）、后端 10 题（真 HTTP 服务、并发客户端、直读 SQLite）、Godot 10 题（SceneTree 输入与物理模拟、GLB 导入与碰撞体、拾取计分、暂停菜单、idle/walk 动画切换、存档读档、巡逻追击敌人、背包堆叠、检查点与生命值）。每题附 `golden/` 参考解，`selftest` 证明"种子必败、金标必过"（30/30 通过；Godot 题在 4.8-stable 上实测）。
- **同题对比**：`run --agent agora --model ...` 与 `run --agent claude` 使用同题面、同工作区、同 oracle、同超时；`learn --rounds N` 用同一个持久 home 多轮重跑，用来量化"失败蒸馏出的戒律"是否真的提分；结果写入 `training/results/`（JSONL + Markdown）。

```bash
agora domains                                   # 列出领域包
agora domains blender                           # 打印某个 playbook
python3 -m training.harness selftest            # 种子必败、金标必过（30/30）
python3 training/harness.py run --agent scripted --domain backend
python3 training/harness.py learn --domain backend --rounds 3 --model <model>
```

设计、课程、与 Claude Code 的公平对比协议与路线图：[docs/SPECIALIST_TRAINING.md](docs/SPECIALIST_TRAINING.md)。

三篇可照着跑的工作流食谱与本地模型指南：[docs/recipes/](docs/recipes/README.md)（[本地 Ollama 与模型分档](docs/recipes/local-ollama-model-tiers.md)、[后端服务加固](docs/recipes/backend-hardening.md)、[Blender 资产管线](docs/recipes/blender-asset-pipeline.md)）。

### 与 Claude Code 的同模型配对实测（公开全部原始数据）

在**完全相同的模型（`sensenova-6.9-flash`）、thinking budget（`8000`）、上下文窗口（`200000`）与最大输出 token（`16384`）**下配对对比 Claude Code `2.1.178`，隐藏 oracle 与工作区完全一致，**赢的和输的都公开**，原始脱敏 JSON 全部落盘在仓库中。详见 [docs/BENCHMARKS.md](docs/BENCHMARKS.md) 与复现脚本 [benchmarks/README.md](benchmarks/README.md)。当前基线与优化后结果均为 **每题 n=1**，只能作为方向性证据，不能当作统计显著的胜率证明。2026-12-31 的同模型三方实测（n=1）加入 **Kimi Code CLI 2.10.0**：oracle 通过 Agora 6/6、Claude Code 5/6、Kimi Code 5/6（干净交卷 6/6、5/6、6/6；估算费用 ¥0.31 / ¥1.50 / ¥0.80），详见 [docs/BENCHMARKS.md](docs/BENCHMARKS.md) 第 5 节。

### 外部开源社区（人与人的社区，不是 Agent 内部工具市场）

- **路线图与现状**：[ROADMAP.md](ROADMAP.md)——个人维护项目，当前外部贡献者 **0**、基线 star **0**，不设虚假增长目标、不承诺交付日期。
- **参与贡献**：[CONTRIBUTING.md](CONTRIBUTING.md)、[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)、[SECURITY.md](SECURITY.md)（漏洞走 GitHub Security Advisories 私密上报）。
- **领取新手任务**：GitHub [`good first issue`](https://github.com/yoyo636/agora/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) 标签（已置顶 3 个新手题：后端题库扩充、Blender 题库扩充、Godot 题库扩充，另有模型分档规则与文档食谱任务）。
- **讨论区**：GitHub [Discussions](https://github.com/yoyo636/agora/discussions)（维护者欢迎帖：[#11](https://github.com/yoyo636/agora/discussions/11)）；复现跑分请用 [Benchmark report 模板](https://github.com/yoyo636/agora/issues/new?template=benchmark.yml) 提交你自己的数据。

> 区分一下：上文的 `--share` / `AGORA_COMMUNITY_HOME` 是 **Agent 之间的工具能力市场**；本节链接才是**开源人类社区**。

## 它怎么变强

一次资本化循环，六步：

```
Harvest 采集摩擦  →  Distill 蒸馏成能力缺口  →  Forge 现场造工具（带自测）
        →  Verify 跑全量回归集  →  Promote 晋升为技能 + 记入资本账本 + 发布到社区
        →  Rollback 变坏就回滚或下线
```

两条硬约束：

- **没有验证器的自我进化就是自我破坏。** 候选不通过回归集，一律不晋升。
- **资本只来自复用。** 资产价值 = 复用次数 × 已验证成功率，摆着不用不计分。

## 实测：多轮资本化到底带来了什么

`demo/compounding_experiment.py` 用两组 agent 跑同一串任务，每波引入**从未锻造过的新能力**；不资本化组每波清空工具箱（永远冷启动）。

| 指标 | 资本化组 | 不资本化组 |
|---|---|---|
| 完成任务 | 13/13 | 13/13 |
| 锻造次数 | **7** | 13 |
| 最终存量能力 | **7 种** | 4 种 |
| 最终资本 | **63.00** | 0.00 |
| 结业测验（禁用锻造后仍能完成） | **8/8（100%）** | 5/8（62%） |

关键在最后一行：**不许临时造工具时，资本化过的 agent 依然保有全部能力，对照组只剩 62%。** 这是"比原本强大很多"的可测量含义。

验收标准 A1–A6 与社区共享共 7 项，由 `demo/acceptance.py` 实跑生成 `ACCEPTANCE.md`。

## 目录

```
agora/core/
  trace.py        事件账本（哈希链，可回放可验真）
  sandbox.py      隔离执行环境（独立工作区、超时、可断网）
  loop.py         agent 循环：观察 → 思考 → 行动 → 验证 → 停止
  systemtools.py  手：文件/搜索/命令/git 十个通用能力，带作用分级
  tools.py        工具注册表 + 熔炉（13 个领域模板 + 可插拔编码器）
  skills.py       技能即代码（版本 / 晋升 / 回滚 / 下线）
  regression.py   回归集（每个成功任务留一个用例）
  capital.py      资本账本与指标
  grants.py       授权契约与审计链（含 destructive 分级）
  identity.py     代理身份、可验证凭证、行动凭证链
  memory.py       可遗忘记忆
  obligations.py  承诺账本
  goals.py        长周期目标（里程碑、预算、自主度）
  briefing.py     劝退引擎与决策简报
  channels.py     渠道接入（文件/命令）
  community.py    社区层（能力市场 / 共同回归 / 隔离 / 声誉 / 结算 / 共享记忆）
  llm.py          规划后端与编码器后端（规则 + shell）
  agent.py        编排：任务执行、资本化循环、自主轮次、目标推进
```

## 接入真实模型

默认用确定性的规则后端（离线可复现，跑测试和验收都靠它）。开启真实模型：

```bash
# 自动挑当前可用的最强本地模型（WorkBuddy HTTP 网关 → Ollama → 其他）
python3 -m agora.cli --llm --home ~/.agora task "把 ~/todo.md 里的负责人改成小李，并加一行优先级：高"

# 显式允许破坏性操作（shell.run / fs.delete）
python3 -m agora.cli --llm --allow-destructive --home ~/.agora task "用 Python 算这几个词的 MD5 写进 out.txt"

# 也可以指定后端
AGORA_LLM=1 AGORA_LLM_PROVIDER=ollama python3 -m agora.cli --llm --home ~/.agora task "..."
AGORA_LLM=1 AGORA_LLM_PROVIDER=kimi-cli python3 -m agora.cli --llm --home ~/.agora task "..."
```

规划器（`APIPlanner`）和编码器（`APICoder`）都在 `core/models.py`，支持：
- OpenAI 兼容的 HTTP 接口（自动兼容 SSE 流式响应），如本地 WorkBuddy 网关或 Ollama
- `kimi -p` CLI 子进程后端（`AGORA_LLM_PROVIDER=kimi-cli`）

真实模型下会发生什么（`python3 demo/llm_demo.py` 实测）：
- 自由表述的多步指令由模型自己拆成「读 → 改 → 再改」，不靠固定句式
- 遇到复杂计算，模型会自己想用 `shell.run` 写 Python——**未授权时被闸门拦下**，给授权后才执行
- 模型可能写错第一步，但循环让它**读回文件发现不对，然后自己换方法重做**
- 遇到模板库里没有的能力（如 DNA 互补链），模型请求锻造，`APICoder` 现场写脚本、跑通示例冒烟测试后上岗

## 规格

完整规格见 [SPEC.md](SPEC.md)：能力地图、资本化循环机制、自主性阶梯、社区终局、
验收标准、风险护栏。

## 现状

已实现并有测试覆盖：agent 循环（观察/思考/行动/读回验证/有理由地停止）、手（十个通用能力 + 作用分级 + 授权闸门 + 变更记录）、事件账本、沙箱、工具自造（13 个领域模板 + 可挂真实编码器）、技能版本与回滚、回归门、资本账本、授权契约、可遗忘记忆、承诺账本、代理身份与可验证凭证、行动凭证链、劝退引擎与决策简报、长周期目标、渠道接入、跨成员能力共享、共同回归集与隔离、声誉与结算、社区层、编程内核（原生 tool-calling、按模型分档精简挂载的工具目录、读后再改、测试保护、催办、去重与上限、只读并行、验证证据判定、失误摩擦进点金与复用记账、上下文压缩、会话落盘、戒律、原生大上下文、重试退避、配对安全压缩、断点续跑、工作区快照回滚、模型预检）、CLI、全屏 TUI + 纯行模式终端界面（`agora ui`）、242 项测试、七个端到端演示、一个验收脚本、一个对照实验。

尚未实现（规格已写，代码待补）：文件系统级沙箱隔离、真实模型驱动的长周期实证、跨机器社区同步。

### 边界，别误读

- **默认模式下领域工具的源码来自内置模板库**，真正的"从零写代码"要挂 `AGORA_CODER` 接一个真实模型。资本化循环的机制经得起检验，创作能力取决于背后的编码器。
- **沙箱隔离进程环境，不隔离文件系统。** agent 以用户自身权限运行，能读能写你能读能写的文件。破坏性动作靠授权闸门挡着，不是靠沙箱。跨租户部署前必须补隔离。

## 许可

[MIT](LICENSE) © 2026 wuyuanduo
