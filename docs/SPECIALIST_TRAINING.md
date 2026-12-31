# 专项强化训练设计：Blender 3D 建模 · 3D 游戏 · 后端工程

> 目标：让 Agora 在这三条赛道上**对标甚至超越 Claude Code**。
> 本文不是愿景稿：第 5 节列出的是本次已经落地的代码与任务，第 6 节是可证伪的对比协议，第 7 节是补齐到"可公开挑战"的路线图。

---

## 0. 一页结论

不与 Claude Code 拼基座模型，拼 **可执行验证 + 跨会话纪律 + 领域工具带 + 同一 oracle 下的公平对比**。

```
Arena（题库 + 隐藏 oracle）
   → Drill（Agora 做题，真进程真文件）
   → Distill（失败签名 → 领域戒律 / procedure 技能）
   → Gate（回归门：种子必败、金标必过、晋升不回归）
   → Promote（资本账本 / 社区共享）
   → Re-measure（同一套题再测，看增益是否复利）
```

四条设计原则：

1. **没有验证器的训练是自我安慰**：每题都有一个跑在 agent 工作区之外的隐藏 oracle，测数值不测说辞。
2. **失败必须沉淀**：领域失败签名进入 `LESSON_RULES`，本轮失误变成下一轮的领域戒律（`agora code --domain`）。
3. **金标证明题目可解**：每个可运行任务都有 `golden/` 参考解，`selftest` 同时证明"种子必败 + 金标必过"，否则题目作废。
4. **对比必须公平可复现**：同题面、同工作区、同 oracle、同超时；同一模型上做"无领域包 / 有领域包"消融；Claude Code 用同一套题跑 `claude -p`。

---

## 1. "对标/超越 Claude Code"的可操作定义

Claude Code 的优势来自三点：强基座模型、代码方向的专门后训练、成熟的工具循环。Agora 无法改基座，但可以把**基座之外的每一层**做到更强：

| 层级 | Claude Code（通用 coding agent） | Agora 专项强化后 |
|---|---|---|
| 领域知识 | 通用系统提示；不随项目积累 | 领域包 playbook + 验证契约注入（`--domain`） |
| 跨会话学习 | 记忆靠模型/用户手动维护 | 失败签名 → procedure 技能 → 自动注入下一会话；可版本化、可回滚、可共享 |
| 验证闭环 | 依赖模型自觉跑测试 | 隐藏 oracle 以"第二进程"方式重开产物测量（几何/像素/HTTP/并发/SQLite 状态） |
| 训练资产 | 无公开的领域训练集 | 题库 + golden + oracle + 结果账本全部开源在 `training/`，可复现、可审计 |
| 成本 | 只能用其自家模型 | 任意 OpenAI 兼容模型；小模型靠领域包与纪律补齐，单位成本更低 |

**胜负判定（预先注册，不接受事后改口径）**——每个赛道用 `training/harness.py run` 产出 JSONL，再渲染 Markdown：

| 指标 | 定义 | 为什么重要 |
|---|---|---|
| `pass@1` | 单次运行通过隐藏 oracle 的题目比例 | 主指标 |
| `hard pass@1` | 只统计 `difficulty=hard` 的通过率 | 区分"能跑"与"能解难题" |
| 单题成本 | token 费用 / 墙钟用时 | 超越必须"更准且不更贵" |
| 轮数 | agent 工具调用轮数中位数 | 效率与纪律 |
| 首验通过率 | 第一次声称完成即通过 oracle 的比例 | 验证纪律 |
| 回归率 | `agora rollback` 触发的会话占比 | 破坏性 |

**"超越"的判定门槛**（待 P1 拿到真实基线后锁定具体数字，以下为初始目标）：

1. 现有 9 道可运行题上：`Agora --domain` 相对 `Agora 无 --domain` 至少 +10pp（证明领域包有效，而不是模型有效）。
2. 题库扩到 60 题后：后端赛道 `Agora --domain` 达到或超过 Claude Code（差值 ≥ −5pp 且单题成本更低）；Blender 赛道在 hard 题上不低于 Claude Code。
3. 至少一个赛道在 `N ≥ 20/域`、95% Wilson 置信区间不重叠（或配对 McNemar `p < 0.05`）下显著超过 Claude Code。
4. 同一模型上的 harness 消融：把同一份领域 playbook 追加给 Claude Code 作为对照臂，若增益主要来自"playbook 文本"，则不能算 Agora 的结构性优势——必须证明**教训复利（第二轮比第一轮更强）与 oracle 驱动的自纠错**带来额外增益。

---

## 2. 三个杠杆：Agora 凭什么在专项上赢

### 2.1 验证器即分数（oracle-first）

通用 agent 在 3D 与后端上最常见的失败不是"不会写"，而是**过早宣布成功**：

- Blender：脚本 `exit 0` 但对象缩放未应用、法线朝内、材质没挂到物体上、GLB 丢了材质、渲染出来是纯色。
- 后端：顺序请求全过，并发下丢更新、超卖、重复扣费、越权读、OFFSET 分页在插入后重复/漏行。
- 游戏：编辑器里能看，`--headless` 一跑就缺 `res://` 导入、Godot 3 API 残留。

Agora 的 kernel 本来就有"完成需要验证证据"的机制（最后一次 `Bash` 必须在最后一次改动之后退出 0）。专项训练把"证据"具体化为 oracle 的可测数字：

- 几何：世界包围盒、应用后的变换、`bmesh` 流形/连通分量/n-gon、有符号体积、三角预算；
- 渲染：PNG 尺寸、平均亮度、标准差、蓝色像素占比（模板见 `b03`）；
- 后端：HTTP 状态码 + 真实 SQLite 行数/余额守恒/唯一索引 + 16 线程并发风暴；
- 游戏：SceneTree 无头脚本驱动 `Input.action_press`，按物理帧断言位移与落地。

### 2.2 教训复利（capitalization）

同样做错一次，通用 agent 下一次换个会话从零开始；Agora 把失败变成规则：

```
kernel.step(ok=false, error="No module named 'bpy'")
   → LESSON_RULES 正则匹配 blender-run-inside-blender
   → LessonMiner.promote → SkillVersion(kind="procedure")
   → 下一次会话 system prompt 自动带上：
     "Run bpy inside Blender: blender --background --factory-startup --python script.py…"
```

本轮新增 12 条领域失败签名（Blender 5 条、Godot 3 条、后端 4 条），并让**领域规则优先于通用规则匹配**（否则 Godot 的 `Failed loading resource` 会被通用的 `FAILED` 规则截胡）。`LESSON_RULES` 现共 30 条（18 条通用 + 12 条领域）。

### 2.3 领域工具带与"第二进程"纪律

- 领域包（`agora/core/domains.py`）把"怎么验"写进系统提示：Blender 必须重开 `.blend` 与重导入 `.glb` 分进程验证；GLB 重导入会按硬边拆点，所以流形检查只能在 `.blend` 上做；Godot 必须 `--headless`；后端必须真启动服务 + 并发请求 + 直接读库。
- 领域工具（`agora/core/domaintools.py` + `agora/core/runtime.py`）把这套纪律变成**一步可调用的手**，不再靠模型拼 shell：`BlenderRun` 自动带 `--python-exit-code 1`（否则脚本抛异常 Blender 仍退出 0）；`BlenderInspect` 在新进程里量尺寸、世界包围盒、三角数、非流形边、材质 Principled 数值；`BlenderRender` 渲染后直接给出覆盖率/均值色/主色板；`GodotCheck` 查主场景、资源引用与无头启动错误；后端场景用 `ProcessStart`/`ProcessLogs`/`ProcessStop` 管后台服务，用 `HttpRequest` 探接口，用 `SqliteQuery`（默认只读）直读库。
- 通用手：内核每个会话都注入 `AGENTS.md`/`CLAUDE.md` 与项目自带的测试命令（`pyproject.toml`/`package.json`/`Makefile`/`Cargo.toml`/`go.mod`/`project.godot` 识别），并在收尾时停掉会话内所有后台进程。
- 训练场（`training/`）把这些纪律变成**不可绕过**的判分：agent 看不到 oracle，oracle 在工作区之外启动真实 Blender / 真实 HTTP 服务 / 真实 SQLite / 真实 Godot。

---

## 3. 领域能力矩阵与课程

### 3.1 Blender 3D 建模（已落地 10 题，规划到 20 题）

| 能力维度 | 观测点（oracle 怎么测） | 已落地 | 规划 |
|---|---|---|---|
| 场景卫生 / 幂等 | 工厂空场景重建、对象集合精确相等 | `b01 b04 b05` | `b06` 双次运行同哈希 |
| 变换与度量 | 世界包围盒、scale/rotation/location 应用 | `b01 b04 b05` | `b07` 父子层级与局部坐标 |
| 拓扑质量 | 流形边=0、单一连通分量、无游离点、n-gon=0、有符号体积>0、三角预算；布尔结果与 GLB 焊接后水密 | `b02 b12 b13` | `b08` 布尔打孔杯（低模 manifold） |
| 程序化建模 | 车削剖面、阵列、共享网格数据；保留未应用的镜像+倒角+细分修改器栈并导出应用后网格；EXACT 布尔留活并导出应用结果；曲线倒角封盖转管道 | `b02 b04 b10 b12 b13` | `b09` Geometry Nodes 散布 |
| 材质节点 | Principled 参数、共享材质、节点图 | `b01 b03 b04 b05` | `b15` 程序化棋盘格 + UV 展开（`texcoord` 全部在 0..1） |
| 摄影机 / 灯光 / 渲染 | Cycles CPU 采样、分辨率、像素覆盖率/色彩统计、三灯对象计数、两帧像素差证明转动 | `b03 b14` | `b16` 特写+景深、`b17` 合成节点输出 |
| 动画与绑定 | 骨骼数、顶点组权重、姿态驱动的求值形变、关键帧区间与线性插值、glTF 蒙皮（骨骼+权重） | `b11 b14` | `b18` glTF 动画剪辑导出 |
| 导出互操作 | `.glb` 重导入尺寸/材质/蒙皮/集合导出 | `b01 b04 b05 b11 b12 b13` | `b19` Draco 压缩、`b20` 多 LOD 导出 |
| 调试修复 | 种子脚本必败、金标必过 | `b05` | `b21–b23` 三类真实故障（材质丢失、坐标未烘焙、导出选错集合） |

**评分容差**：尺寸 ±2%（核心）/ ±1%（硬题），颜色 ±0.08–0.1（线性空间），位置 ±0.01 m，三角预算硬门槛。

### 3.2 3D 游戏（Godot 4；已落地 10 题，规划 15 题）

选 **Godot 4** 作为主竞技场：开源、可 `--headless`、CI 可安装、`.tscn`/`.gd` 文本化便于 diff；Unity 仅作可选赛道（batchmode 依赖许可证，不进 CI）。

| 能力维度 | 观测点 | 状态 | 规划 |
|---|---|---|---|
| 工程骨架 / 输入映射 | `project.godot`、`main_scene`、三个 InputMap action 均有绑定 | `g01` | — |
| 角色控制器 | 无头脚本注入 `Input.action_press`，按物理帧断言右移/左移/回零/跳跃/落地；土狼时间、跳跃缓冲、冲刺冷却与次数 | `g01 g03` | — |
| 资产管线 | 实例化 `crate.glb` 后有 `MeshInstance3D` 且 AABB≈2m；`StaticBody3D`+`BoxShape3D(2,2,2)` | `g02` | `g04` 多资产碰撞与导航 |
| 场景组合 / 信号 | 节点路径、信号触发后的状态变化；拾取后计分标签文本逐次断言、道具只结算一次；暂停时游戏时钟冻结、HUD 仍响应输入；检查点更新复活点、死亡区扣命 3→2→1→0、Game Over 停止处理并忽略后续坠落 | `g05 g06 g12` | — |
| 背包 / HUD 状态 | 三个 Area3D 拾取叠加进 HUD 文本（`Gold: 10 \| Apple: 1`）、拾取节点自释放不重复计数、`add_item`/`use_item`/`count_of` 及零/负计数护栏 | `g11` | `g13` 拖拽合成与堆叠上限 |
| 动画 | 运行时注册 `idle`/`walk` 剪辑，按输入切换，断言播放头推进与节点位移动画 | `g07` | glTF 骨骼剪辑姿态断言 |
| 敌人 / 物理 | 状态机、巡逻 2 m/s、3 m 水平探测切换 Chase（3.5 m/s）、0.5 m 停距、回 Patrol | `g10` | `g08` `NavigationAgent3D` 寻路与追击 |
| 存档 / 资源 | JSON 或 `ResourceSaver` 往返一致；存档后重载节点恢复位置与分数、坏档不崩溃 | `g09` | — |
| 导出与包体 | 导出产物存在、非空、可启动 | — | `g14` 导出 Web/macOS |
| 性能预算 | draw call / 三角数 / 帧时间上限 | — | `g15` 50 个实例化箱子预算 |

> **状态说明**：`g01`–`g03`、`g05`–`g07`、`g09`–`g12` 已在 Godot 4.8-stable（macOS arm64）上通过 `python3 training/harness.py selftest --domain game`（10/10，种子必败、金标必过）；`g02` 的 oracle 会先跑一次导入再断言碰撞体。

### 3.3 后端工程（已落地 10 题，规划到 25 题）

| 能力维度 | 观测点（不变量） | 已落地 | 规划 |
|---|---|---|---|
| 输入校验与状态码 | 400/401/403/404/409 精确断言 + 失败不落库 | `k01 k02 k03 k04` | `k05` 统一错误信封与 OpenAPI 契约 |
| 幂等 / 重试 | 唯一键 + 并发重复 POST 只产生 1 行、同键异载荷 409 | `k01` | `k06` 支付回调重放、`k07` 幂等 DELETE |
| 事务与并发 | 16 线程风暴后余额守恒、不透支、成功笔数精确；ETag/If-Match 乐观锁 CAS | `k02 k09` | `k08` 双账户锁序（防死锁） |
| 鉴权 / 越权 / 注入 | 参数化 SQL、Bearer token、IDOR 不与 404 泄漏 | `k03` | `k10` JWT 过期与吊销、`k11` 多租户隔离、`k12` RBAC |
| 分页与索引 | keyset 游标、插入中翻页无重复无漏行、组合索引存在 | `k04` | `k13` 搜索排序游标、`k14` 深分页压测 |
| 迁移与回填 | 迁移重复执行幂等、回填正确、唯一索引冲突处理；软删除 + 部分唯一索引允许邮箱复用；邮箱规范化列与重复行标记 | `k15 k16` | 在线加列零停机脚本 |
| 并发控制 / 队列 | 固定窗口 429 + `Retry-After`、恰好一次/至少一次消费语义；BEGIN IMMEDIATE 原子领取 + 租约过期回收 | `k17 k18` | — |
| 安全 | 路径穿越、符号链接逃逸、绝对路径与非法文件名拒绝 | `k19` | `k20 k21` SSRF、webhook 签名、上传大小限制 |
| 性能 / 可观测 | 查询计划、p95 延迟、结构化日志、健康检查、优雅关闭 | — | `k22 k23 k24` |
| 重构保持行为 | 旧契约不变、行为兼容测试 | — | `k25` |

**诊断**：每道题在 `seed/` 里放一个"真实但危险的"小服务（stdlib + SQLite），`golden/` 是修好的版本；oracle 用 `training/oracle_http.py` 启动真服务、发 HTTP、读库。这样测的是**系统行为**，agent 可以任意重构内部实现。

---

## 4. 训练闭环与现有模块的对应

| 阶段 | 动作 | 使用的模块 | 产物 |
|---|---|---|---|
| Arena | 维护题面 / 种子 / 隐藏 oracle / 金标 | `training/tasks/**`、`training/harness.py` | 任务库 |
| Drill | `agora code ... --domain X` 在临时工作区做题 | `cli.py --domain`（新）、`kernel.py` | session JSONL、trace |
| Distill | 失败事件匹配领域规则，晋升 procedure 技能 | `domains.py`（新）、`lessons.py`、`skills.py` | `lesson_*` 技能版本 |
| Gate | 金标必过、种子必败、技能晋升过回归集 | `training/harness.py selftest`、`regression.py` | selftest 报告、回归报告 |
| Promote | 领域技能可共享 | `community.py`、`capital.py` | 市场技能、资本账本 |
| Re-measure | 同题重跑，比较 pass@1 与复用率 | `harness.py run` | `training/results/*.jsonl` |

**为什么这样设计能"越训越强"**：题目固定、oracle 固定，提升只能来自 agent 自身——要么领域 playbook 生效，要么上轮失败蒸馏出的戒律生效。每一轮再跑同一套题，`pass@1` 的增量就是训练的真实收益，可以按域、按难度、按失败类型拆开看。

---

## 5. 已落地实现（本次新增，可直接运行）

```
agora/core/domains.py      三个领域包：playbook / 验证契约 / 12 条失败签名 / 别名解析 / 工作区自动推断
agora/core/domaintools.py  BlenderRun / BlenderInspect / BlenderRender / GodotRun / GodotCheck
agora/core/runtime.py      ProcessStart/Logs/Stop/List、HttpRequest、SqliteQuery、AGENTS.md 加载、测试命令识别
agora/core/kernel.py       默认注入 runtime 工具；extra_tools 挂领域工具；_orient 注入项目约定与测试命令；收尾清理后台进程
agora/core/lessons.py      合并领域规则，且领域规则优先匹配（避免通用规则截胡）
agora/core/agent.py        kernel_system_prompt(base, domain=...) 注入领域包，再叠加历史戒律
agora/cli.py               `agora code --domain {blender,game,backend,none}`（缺省自动推断）；`agora domains [name]`
training/harness.py        任务加载、工作区隔离、oracle 执行、runner（scripted/agora/claude）、`learn` 多轮复利、评分与报告
training/oracle_http.py    后端 oracle 公共库：起真服务、HTTP 请求、读 SQLite
training/tasks/blender/    b01–b05、b10–b14（10 题，全部有 golden 与独立 oracle）
training/tasks/backend/    k01–k04、k09、k15–k19（10 题，全部有 golden 与独立 oracle）
training/tasks/game/       g01–g03、g05–g07、g09–g12（10 道 Godot 4 题，已在 4.8-stable 上验证）
tests/test_domains.py      领域包注入、别名、教训挖掘、CLI 参数、领域自动推断
tests/test_domaintools.py  Blender 三工具往返、Godot 正反例、缺引擎报错
tests/test_runtime.py      进程/HTTP/SQLite 往返、项目约定加载、内核接线、验证缺口回归
tests/test_training.py     任务契约、oracle 隔离、scripted 端到端、learn 命令、统计与报告
docs/SPECIALIST_TRAINING.md 本文
```

### 5.1 快速运行

```bash
# 看领域包 / 打印某个 playbook
agora domains
agora domains blender

# 在领域包下工作（系统提示自动带 playbook + 验证契约 + 历史戒律）
agora code "用 build.py 建 5 根围栏立柱并导出 glb" --cwd ./proj --domain blender --verbose

# 训练场：自检（种子必败 + 金标必过）、理想代理跑通、多轮复利、与 Claude Code 同题对比
python3 training/harness.py list
python3 training/harness.py selftest
python3 training/harness.py run --agent scripted --domain blender
python3 training/harness.py run --agent agora --domain backend --model <model>
python3 training/harness.py learn --domain backend --rounds 3 --model <model>
python3 training/harness.py run --agent claude --domain backend
python3 training/harness.py report training/results/<stamp>-<agent>.jsonl
```

环境变量：`AGORA_LLM_BASE_URL` / `AGORA_LLM_API_KEY`（Agora 模型端点）、`AGORA_BLENDER_BIN` / `AGORA_GODOT_BIN`（二进制路径覆盖）。Claude 运行器默认 `claude -p <prompt> --permission-mode bypassPermissions`，可用 `--claude-bin` / `--permission-mode` / `--agent-arg` 调整。

### 5.2 本次实测结果

| 检查 | 结果 |
|---|---|
| `selftest --domain blender` | 5/5 通过（每题金标一次通过；b03 渲染 480×360 蓝色球占比 12.2%，阈值 3% 余量充足） |
| `selftest --domain backend` | 4/4 通过，连续 4 次重跑 0 失败（并发风暴用例：16 线程×6 次 = 96 请求，成功 26 笔，余额 20/980 精确匹配） |
| `selftest --domain game` | 2/2 通过（本机安装 Godot 4.8-stable 后实测；g02 的 oracle 先跑 `--import` 再校验，否则导入缓存缺失会误判金标失败） |
| `run --agent scripted` | 11 pass / 0 fail / 0 skipped，pass_rate 1.00，端到端验证 harness |
| 全量单测 | 217 项通过（原 192 + 新增 25：runtime 13 / domaintools 9 / domains 1 / training 2） |
| 真实模型三赛道实测（`sensenova-6.9-flash`，单轮、无历史戒律） | k01 后端 oracle 通过（227s，22 轮，调用 ProcessStart×4 / HttpRequest×7 / SqliteQuery×3 / ProcessStop×4）；b03 渲染题通过（121s，BlenderRun×4 / BlenderInspect×2 / BlenderRender×2）；g02 游戏题通过（97s，GodotCheck×1）。三题均在单轮内通过隐藏 oracle |
| 环境 | Blender 5.2.2 LTS（headless，Cycles CPU 16–24 采样，单题 oracle 2–4 秒）；Godot 4.8-stable headless（`/Applications/Godot.app`，`/opt/homebrew/bin/godot`）；Python 3.13（stdlib） |

---

## 6. 与 Claude Code 的对比协议（Head-to-head）

**同题不变式**：同 `prompt`、同 `seed` 工作区副本、同 oracle、同超时；两个 agent 都在临时目录里独立运行，互相看不到对方结果，也看不到 oracle。

**运行器**（`training/harness.py`）：

- `AgoraRunner`：`python -m agora.cli --home <tmp> code <prompt> --cwd <workdir> --domain <domain> --max-iterations N --model ... --no-snapshot`（`--no-snapshot` 仅为避免临时工作区快照干扰判分；正式评测可打开并统计回滚率）。
- `ClaudeRunner`：`claude -p <prompt> --permission-mode bypassPermissions`，工作目录即题面工作区。
- `ScriptedRunner`：金标 overlay，只用于验证 harness 与 oracle 本身，**不是**成绩。

**重复与统计**：每题每臂跑 3 次（`pass@1` 取均值，同时记录任一次通过率）；每域 ≥ 20 题、hard 占比 ≥ 40%；用 Wilson 区间报告 `pass@1`，两臂配对比较用 McNemar 检验（同题同难度配对）。

**公平性清单**：

1. 成本归一：报告每题 token/费用与墙钟；"超越"要求准确率不低且成本不更高。
2. 模型现实：Claude Code 用其默认模型、Agora 用用户实际配置模型，这是"绝对赛道"；另设"机制赛道"——同一模型下比较 Agora 无领域包 / 有领域包 / 有领域包+教训复利，以及 Claude Code 加上同一份 playbook 文本的对照臂，隔离"提示文本增益"与"系统增益"。
3. 反泄题：oracle 在 `taskdir` 内、永不复制进工作区；seed 目录不得出现 oracle；定期轮换题面数值（尺寸、端口、金额、种子）生成变体；保留 20% holdout 只在总评时跑。
4. 反作弊：kernel 已有"不改测试"保护；后端 oracle 读库直接验证；Blender oracle 以第二进程重开产物；游戏 oracle 由外部 SceneTree 脚本驱动输入。
5. 诚实报告：执行失败的题（环境问题）记 `skipped` 而不是算失败或成功；`draft` 题不进入结论；报告原始 JSONL 与 commit hash。
6. 条款：Claude Code 用于评测须遵守其使用条款；公开结果只发布聚合分数与题面，不发布其输出内容。

**结果表模板**（每次 run 自动生成 Markdown，人工汇总跨臂）：

| 臂 | 模型 | 领域 | 题数 | pass@1 | hard pass@1 | 单题成本 | 中位用时 | 备注 |
|---|---|---|---|---|---|---|---|---|
| Agora（无 `--domain`） | 待测 | backend | 4 | — | — | — | — | 消融臂 |
| Agora（`--domain backend`） | 待测 | backend | 4 | — | — | — | — | 实验臂 |
| Agora（`--domain` + 两轮教训） | 待测 | backend | 4 | — | — | — | — | 复利臂 |
| Claude Code | 默认 | backend | 4 | — | — | — | — | 对照臂 |

> 本次交付的是**赛道与测量工具**，真实数字需要在 P1 接上模型与 `claude` CLI 后按上述协议跑出来并写回本节；在此之前不写任何"已超过"的结论。

### 6.1 已执行的同模型受控配对（n=1）与模型分档

2026-12-30 已在 `sensenova-6.9-flash` 上执行两组配对实测（Agora vs Claude Code `2.1.178`，固定 `thinking.budget_tokens=8000`、上下文 `200,000`、最大输出 `16,384`，全新工作区与全新 home，隐藏 oracle 判分）：

1. **分档优化前基线**：`benchmarks/results/2026-12-30-baseline/`。双方都 6/6 通过隐藏 oracle；Agora 干净交总结 5/6（`k02` 撞满 60 轮迭代上限），Claude Code 干净结束 5/6（`b02` 600s 超时但磁盘产物已过 oracle）。根因定位为后端 playbook 鼓励验证但缺“停止契约”，且 `_verification_gap` 只认 `Bash`。
2. **分档与工具优化后**：`benchmarks/results/2026-12-30-tier-profile/`。改动包括 `agora/core/modeltuning.py`（`strong`/`medium`/`weak` 三档画像 + `--model-tier auto` 自动识别 + 可选 `--probe-model` 微探针）、9 个紧凑扩充工具经 `ToolLoad` 分层按需激活、领域验证工具计入验证判定与平台期早停。

完整逐项对比（含未达预期/退步项、token 账单与已知实现缺陷）见 [`docs/BENCHMARKS.md`](BENCHMARKS.md)，复现脚本见 [`benchmarks/README.md`](../benchmarks/README.md)。因样本量为每题 n=1，且 Claude Code 在非 Anthropic 端点上缓存读取为 0，这些结果只作方向性证据，不作为“已统计显著超越”的声明；多种子（n≥3）与 Wilson 区间见 [issue #6](https://github.com/yoyo636/agora/issues/6)。

---

## 7. 路线图（4 周，可验收）

| 阶段 | 目标 | 关键交付 | 验收 KPI |
|---|---|---|---|
| **P0（已完成）** | 赛道、规则、测量工具可用 | 3 个领域包、30 道题（Blender 10 / 后端 10 / 游戏 10）、harness | selftest 30/30 全绿；scripted 端到端 1.00 |
| **P1（第 1 周）** | 拿到第一张真实成绩单 | 装 Godot 并验证 2 道草稿题；本地 3B/前沿模型各跑一遍；`claude -p` 接上；产出 4 臂对比表；锁定超越阈值 | 每域首轮 ≥ 10 次真实运行；结果可复现；确定基线数字 |
| **P2（第 2 周）** | 题库到 60 题 | Blender 20 / 后端 25 / 游戏 15；hard ≥ 40%；20% holdout；每题 golden + selftest；CI 加 `selftest` 门 | 60 题 selftest 全绿；隐藏 oracle 无泄题（测试守护）；单题 oracle < 60s（渲染题 < 120s） |
| **P3（第 3 周）** | 证明"越训越强" | 两轮复利实验：第 1 轮 mine 领域戒律 → 第 2 轮同题重测；领域 playbook A/B；技能回归门 | 领域包提升 ≥ 10pp；教训复用提升 ≥ 10pp（同模型、同题、N≥20/域，p<0.05 或 CI 不重叠） |
| **P4（第 4 周）** | 公开挑战 | 自生成对抗变体（Agora 出题 + 人审 oracle）；官网/README 发布报告；社区共享领域技能包 | 至少一个赛道在预注册指标上超过 Claude Code；第三方可按 README 复现 |

**P2 补题顺序建议**：先补每域的 hard 题（Blender 拓扑/动画/导出、后端并发/迁移/限流、游戏控制器/资产/存档），因为 easy 题两个 agent 都会做，区分度在 hard。

---

## 8. 风险与红线

| 风险 | 表现 | 对策 |
|---|---|---|
| oracle 过拟合 / 泄题 | agent 适配题目数字而非能力 | oracle 不进工作区；题面数值参数化轮换；holdout；隐藏检查读状态不读代码风格 |
| 题目太窄 = 换皮单测 | 高分不代表能干真活 | 每题要求完整产物（脚本+模型+渲染/服务+数据库），既有开放设计又有多不变量 |
| 环境差异 | Blender 5.2 API、macOS vs Linux CI、Godot 版本 | oracle 只依赖稳定 API（bmesh/data API、Principled 节点名）；`requires` 声明二进制；缺引擎 `skipped` 而非失败；CI 跑纯后端与自检 |
| 并发测试抖动 | 线程风暴偶发失败 | 服务端 listen backlog 设 128；oracle 断言精确不变量（成功笔数=26、余额 20/980）；连续 4 次重跑验证稳定 |
| 基准被"刷分" | 只优化 benchmark 不优化产品 | 领域包/教训写通用纪律而非题解；holdout 定期换；公开原始结果接受复现 |
| 成本失控 | 60 题×3 次×多臂 | 本地小模型跑消融；每题超时熔断；结果缓存；holdout 只跑一次 |
| 条款与伦理 | Claude Code 评测合规 | 遵守其条款；只发布聚合分数；不发布其输出；不规避授权 |

---

## 9. 下一步（建议按序执行）

1. ✅ 已装 Godot 4.8-stable，`selftest --domain game` 10/10 通过（原两道草稿已转正，题库扩到 g10–g12）。
2. ✅ 真实模型已在三赛道各跑通一题（见 5.2）；待办：按第 6 节协议跑满 3 次×全部 11 题×四臂（含 `claude -p`），把均值与 Wilson 区间填进结果表。
3. 做 P3 的两轮复利实验：`learn --domain backend --rounds 3`，确认领域包/教训带来的增益可统计；把领域技能包用 `--share` 推入社区市场。
4. 按 P2 清单扩题到 60，并把 `selftest` 接入 `.github/workflows/tests.yml`（无 Blender/Godot 的 CI 只跑 backend + 任务契约检查）。
5. 继续补齐成熟 agent 能力：图像/渲染结果的多模态读入（`--vision` 让模型直接看 `BlenderRender` 的 PNG）、子代理并行探索、以及更多领域题（Blender 动画/UV/烘焙，后端迁移/限流，Godot 存档/信号）。
