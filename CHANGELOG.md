## v3.54.0 (2026-12-15) — 看板常驻取数、周报归档与声笺汇报工作台

- 看板新增同用户常驻浏览器与本地套接字 RPC（serve/stop/status），访问与登录策略固定；登录墙、空内容与陈旧数据显式拒绝，不暴露为远程控制接口。
- 取数改用业务日期与来源标记，新增陈旧周期防护及指标、单位、行维度筛选，不把抓取时间当作数据日期。
- 周报新增正文结构重排、图片校验与缩略图，归档说明见 [docs/weekly-report-archive.md](docs/weekly-report-archive.md)；`Pillow` 纳入 weekly/dev 依赖。
- hire 批注跨文本块连续定位，句子换行不再漏标。
- 声笺 0.6.2：听/作汇报工作台、飞书文档直读、授权偏好记忆、关键语义复核、导出快照与本场检索复核。

产品版本 3.53.0 → **3.54.0**；协议版本保持 **3.29**，数据版本不变。全量测试 5,129 通过、覆盖率 77.73%；Ruff、mypy、安全扫描、SBOM 通过；新增依赖经 OSV 审计无已知漏洞。

---

## v3.53.0 (2026-12-08) — 看板用途分类与筛选

- 区分常规看板与专题分析，不按刷新频率推断；人工指定优先，未确认的建议不落盘。
- 本地索引新增看板类型列；清单、定位与指标查询支持显式类型筛选，旧条目显示未分类。
- 修复 pytest 控制台入口收集仓库脚本测试时的导入错误。

产品版本 3.52.0 → **3.53.0**；协议版本保持 **3.29**，数据配置版本不变。全量测试 5,028 项通过，覆盖率 77.43%。

---

## v3.52.0 (2026-12-07) — 看板台账与发件人专属周报主题

新增本地看板台账，用于明确登记、维护和按需取数。周报收集可为白名单发件人补充专属主题规则。

- 看板登记默认支持预览，明确处理疑似重复；索引按业务域呈现，写后更新，不做定时检查。
- 问答按指标、单位、期间和维度核对证据；台账与通用向量索引、同步和衍生报告隔离。在线访问仅限批准的 HTTPS 主机。
- 新增 Git 台账隐私门禁；周报专属主题使用完整正则匹配，并保留排除词规则。

产品版本 3.51.0 → **3.52.0**；协议版本 3.28 → **3.29**（新增 CLI 命令）；数据版本不变。全量测试 5,003 项通过，覆盖率 77.39%；Ruff、mypy、关键模块覆盖率门禁、静态安全扫描、打包、SPDX SBOM 和隔离环境 OSV 依赖审计通过。

---

## v3.51.0 (2026-12-02) — 招聘评估转为服务编排，PDF 简历支持关键问题批注

`iris-hire` 从「会话里让模型打分」改为「本地编排 + Iris LLM-Service 执行」：评估、出题、
排版拆成可单独校验的本地步骤，会话只负责脱敏、核对证据并交付产物。同时为 PDF 简历生成
一份在原页右侧批注关键问题的可打印副本，简历原件不被修改。

- **服务编排**：评估与出题由 `scripts/hire_evaluate.py` 调用 Iris LLM-Service 完成，
  记录实际响应的配置端点；结构校验或权限失败时停止，不退回会话模型伪造结果。
- **PDF 批注**：`scripts/hire_annotate.py` 按已确认的问题与证据定位原页，只标注唯一匹配项；
  扫描页、未披露或无法定位的问题不强行标注，失败时仍交付已生成的 Markdown。
- **隐私边界**：病例材料写入 `output/招聘/.work/<case>/`，仅保留脱敏专业原文与可核实证据，
  不进 Git、Wiki、检索索引；姓名只用于本地文件命名。
- **Skill 1.2.0**：明确「未披露记 unknown」「不足时不凑 Top 3」「不声称未实测的模型型号」等边界。

产品版本 3.50.0→**3.51.0**；协议版本保持 **3.28**，数据版本不变。
全量单测 4,756 通过（含新增 42 项招聘测试）、覆盖率 76.89%；Ruff（`src scripts tests`）与
mypy（门禁范围 `src/iris`）通过。

## v3.50.0 (2026-12-02) — SOURCE↔飞书同步保真扩展与知识库首页看板

本版把 SOURCE 与飞书知识库的双向同步从"文本可用"推进到"结构可用"：飞书嵌入块、分栏、
表格内标题和文字颜色均可保真往返，画板以 PNG 快照上传；同时为飞书知识库首页加上受管的
同步概览区域，每次同步后刷新完成时间与目录分布。知遇独立面试工作台自本版起停止维护。

- **嵌入块**：支持飞书表格嵌入、原生分栏（含列内图片与列表）、`<font>` 文字颜色、
  `<u>` 下划线、第三方只读占位块；画板因服务端不支持跨文档克隆，改为上传 PNG 快照。
- **表格与图片**：单元格内标题改走 HTML 投影；空列宽确定化为 120px；图片支持仓库相对
  路径与同名目录解析，服务端补写的显示尺寸、说明尾部换行与对齐不计入内容比较。
- **比较口径**：按服务端存储规则归一——相邻同样式合并、列表续段压平、行内样式改为
  字符级比较、分栏比例精度、嵌入表格标识。
- **首页看板**：飞书知识库首页新增受管「同步概览」，显示最后同步完成时间（北京时间，
  精确到秒）、方向与结果、待核对数量，以及按叶子目录分布的文档数量。
- **修复**：只读占位块不再被嵌套成段落；缩进写法的分栏不再被误判为代码块。
- **移除**：停止维护知遇（Iris-interview）独立面试工作台，相关代码从仓库移除。

产品版本 3.49.0→**3.50.0**；协议版本保持 **3.28**（无新增 CLI 命令），数据版本不变。
全量单测 4,756 通过、覆盖率 76.89%；Ruff（`src scripts tests`）与 mypy 通过。

## v3.49.0 (2026-11-25) — 知遇独立工作台与 ASR 校正增强

本版纳入知遇 macOS 面试工作台开发预览，并整合声笺的近期修复。主项目新增可持久化的 ASR 手动替换映射，同时修正周报筛选和决策复核流程。

- **知遇 0.1.2（独立开发预览）**：面试工作台支持本地 OCR 和双路音频桥接，可在工作台内整理简历、问题和评价。
- **声笺 0.4.4（独立版本）**：修复长时语音检测、收音异常后的界面阻塞和模型安装兼容问题，并调整 Dock 图标边距。
- **ASR 校正**：部署时合并手动替换映射，变更纳入刷新指纹；自动刷新按手动热词数量与反馈余量计算热词配额。
- **周报与决策**：周报提取默认排除双周报，避免覆盖同一发件人的周报；决策候选人工复核可修订摘要。

产品版本 3.48.0→**3.49.0**；协议版本保持 **3.27**，数据版本不变。主项目全量 **4,483** 测试通过，覆盖率 **75.72%**；Ruff、mypy、静态安全扫描、wheel、SPDX SBOM、13 项覆盖率门禁和 CLI 冒烟通过。主项目依赖未变，pip-audit 采用最近一次绿色 main CI（44023290330）。

## v3.48.0 (2026-11-12) — 声笺独立应用与语音写回安全改进

新增独立 macOS 会议字幕应用声笺，产品版本保持 0.4.0；本次仓库特性发布同时整合控制台视觉与品牌设计成果。

- 声笺：流式语音分段、句首缓存、长段保守边界处理；默认关闭的本地说话人试验功能、人工归属与导出。单麦克风重叠讲话与硬切点识别仍有限制。
- 控制台：暖灰与紫色视觉、状态徽标、响应式布局及 Iris 标识。
- macOS 语音写回：原生键盘事件、剪贴板写入确认、失败后锁定自动写回，避免部分删除后重复操作；不能保证目标应用接收或自动恢复。
- 修复游戏 Web 测试后台线程跨 mock 生命周期导致的种子断言竞争，保留行为断言。

产品版本 3.47.0→**3.48.0**；协议版本保持 **3.27**，数据版本不变。主项目全量 **4455** 测试通过、覆盖率 **75.68%**；Ruff、mypy、安全扫描、wheel、SBOM、13项覆盖率门禁通过。依赖未变化，历史 main CI 重跑全绿（41963424057）。声笺独立验证 **428 passed / 1 skipped**，安装包版本、依赖诊断和启动验证通过。

## v3.47.0 (2026-11-05) — task-panel 升级为本地 Web 控制台

本版为 task-panel 能力升级（特性版）：从只读任务面板扩展为可启动、取消、重跑命令的本地 Web 控制台，并补齐只读总览与常用流程向导。

- 一期：现有 task-panel 扩展命令目录与参数表单、控制台子进程任务管理、独立输出/日志、取消与重跑；保留 Agent 埋点与 watchdog。
- 参数类型与帮助复用 argparse，严格校验数字、布尔与子操作；交互命令、常驻服务和委托脚本保留终端入口。
- 本机 Host/Origin 校验与启动令牌保护写接口；无 shell 执行，未知 PID 不允许取消，退出码由等待线程原子持久化。
- 为 feed-collect、feishu-doc-convert、chat-digest、build-graph、deep-eval 补埋点，保持输出与返回码不变，非零退出码记录失败。
- 二期：只读总览聚合维护状态、新鲜度、提醒、UTC 日/周用量、信号归档元数据与待审核项，各分区独立降级。
- 三期：会议、飞书预览/确认、Wiki 发现/审核/预览/写入/检查、记忆和 Feed 向导；预览与写入校验关联任务，审核快照带完整性校验。
- - 最终回归：HTTP 启动真实 agent-spec CLI 冒烟通过，含桌面/手机真实 Chrome 控制台测试。

产品版本 3.46.0→**3.47.0**；协议版本保持 **3.27**（命令集未变），数据版本不变。全量单测 4,437 通过、覆盖率 75.64%；Ruff（`src scripts tests`）与 mypy（235 个源码文件）通过。

## v3.46.0 (2026-11-02) — 新增 iris-hire 招聘评估 Skill

本版新增一个项目级 Skill（特性版）：从简历解析到岗位匹配与结构化面试方案，并把内部岗位库隔离在仓库之外。

- **招聘评估 Skill**（`.claude/skills/iris-hire/`）：简历（文本 / PDF / DOCX / 图片）归一化 → 按岗位标准库自动匹配或手动指定岗位 → 输出匹配度、置信度与面试方案（节奏、提问清单、评分卡、速查卡）。
- **岗位库私有化**：真实岗位标准（姓名 / 人数 / 职级带 / 部门结构）只存 `data/hiring/job-catalog.md`（`/data/` 已 gitignore），仓库仅保留脱敏字段示例 `job-catalog.example.md`；首次使用按 SOURCE 重建，找不到源报告即停止。
- **隐私与合规**：候选人只写代号、输出落 `output/招聘/`（gitignore）；面试模板内置九类合规禁问清单与产出前八条自检，简历中的敏感个人信息不得复述或作为判断依据。
- **边界与依赖**：复用 `iris-process` 做 PDF / DOCX / 图片解析（`.doc` 需先另存为 `.docx`）；默认不调用 `iris-ask`，避免检索式取要求导致评分口径漂移。
- **文档与防回潮**：项目级 Skill 计数 11 → 12；`.gitignore` 增加 `references/job-catalog.md` 防回潮规则。

产品版本 3.45.0→**3.46.0**；协议版本保持 **3.27**（命令集未变），数据版本不变。全量单测 4,240 通过、覆盖率 74.77%；Ruff（`src scripts tests`）与 mypy 通过。

## v3.45.0 (2026-11-02) — 双周报总结段三段定式与周期对齐自然周

本版为双周报能力升级（特性版）：把「有判断的综述」固化为可复现的三段定式，并把周期口径从「按运行日滚动」改为「对齐自然周」。

- **总结段三段定式**（`templates/prompt/biweekly_stage3_direction.md`）：固定为 ①项目进展评价与 Q4 目标差距（差距须落到 KR 指标与证据状态：已达成/未达成/未出数/无同源数据）②方向整体评价与风险暴露 ③关键思考（**不出现「关键思考」四字标签**）。新增三条硬约束：不与「关键进展」重复具体数字、风险只写有确定判断的（禁止用缺数据/缺周报告警充当风险）、项目按 OKR 归属而非素材所在目录归类。
- **方向标题固定**：`## 图验技术` / `## 质检过程智能化` / `## 搜索推荐`，取消冒号副标题——副题每期变化会让跨期对账、目录检索与飞书文档大纲失效。
- **风格指南同步**（`src/iris/analysis/_biweekly_helpers.py`）：`DEFAULT_STYLE_GUIDE` 原要求「每个有判断的项目单独成段、严禁揉成长段」，与新三段式直接冲突，现改为三段式并明确「总结段给态度与判断、关键进展给事实」的分工。
- **周期对齐自然周**（新增 `align_biweekly_period()`）：结束日回退到最近周日、起始日 +13 天；`src/iris/analysis/service.py` 与归档文件名/周号（`src/iris/app/cli/_handlers/_content.py`）统一取周期结束日，修复周一运行时周期错位一天（如 11-02 运行会得到 10.19~11.02）。
- **发布流程固化**（`.claude/skills/iris-report/SKILL.md`）：新增「步骤 4 发布」，含飞书文档裁剪规则（去 frontmatter / 时间周期行 / 来源标注 / 尾部 footer）与锚点约束（插在「2026 年重点工作」节末块之后）、邮件主题与收件人清单、`status=4` 才算送达的校验要求。
- **测试**：新增 11 例（周期对齐 5 例 + prompt 契约 6 例）；修正 3 处固化旧口径的断言（文件名取运行日、`09.06~09.20` 的 Sun–Sun 15 天窗口）。

产品版本 3.44.3→**3.45.0**；协议版本保持 **3.27**，数据版本不变。全量单测 4,240 通过、覆盖率 74.77%；Ruff（`src scripts tests`）与 mypy 通过。

## v3.44.3 (2026-10-29) — priority 语义澄清与 SOURCE 索引说明修正

本版为补丁版：澄清 LLM 模型选择中 priority 的作用域边界并补回归测试，修正 SOURCE 索引中 02-部门管理的敏感文档说明。

- **priority 作用域**（`src/iris/llm/provider.py`）：补 docstring 明确 priority 仅在**同一角色内**按数值降序参与比较；跨角色顺序完全由 `route_to → fallback_to` 的拼接决定，与数值大小无关。两个角色的数值区间刻意不重叠，仅为分段习惯，不可据此改成全局排序。
- **配置注释**（`config/llm.json.example`）：`models.priority` 与 `routing.rules.priority` 各增一处说明，点明两者方向相反（前者角色内降序、后者升序匹配），防止后人误改为全局排序。
- **回归测试**（`tests/test_provider_fallback.py`）：新增 `TestFallbackChainOrder` 5 个用例，锁定「跨角色按角色分组、角色内按 priority 降序」语义，并校验 shipped example 配置不被改坏。
- **索引说明**（`src/iris/app/cli/_handlers/_system.py`）：`SOURCE/_INDEX.md` 中 02-部门管理 的说明由「（敏感文档，不进下游）」改为「目录内**含**敏感文档，逐篇判定，非整目录排除」，并补入「岗位与能力标准」类目，避免被误读为整目录排除。

产品版本 3.44.2→**3.44.3**；协议版本保持 **3.27**，数据版本不变。全量单测 4,229 通过、覆盖率 74.77%；Ruff（`src scripts tests`）与 mypy 通过。

## v3.44.2 (2026-10-29) — 飞书日报交付加固与发版门禁修正

本版为 v3.44.x 日报与发版工具链的加固，以缺陷修复与可观测性为主。

- **发送自愈**（`src/iris/signals/delivery.py`）：`sending` 记录新增 `started_at`；取得发送锁后若记录已超过 10 分钟（或缺少 / 无法解析时间戳），判定上次进程中断，降级为 `uncertain` 并提示人工核验，不再让当天永久卡死。daily 与 every_run 两条路径一致。
- **强制重发**：新增 `--force-notify`（`daily-start` / `signals`），人工核验后忽略当日 / 同内容幂等重发；`--dry-run` 与 `--no-notify` 优先于它。仅绕过幂等，不绕过发送锁与机器人身份校验。
- **归档可见性**：实际发送写 `{day}-{digest12}.md`；预览 / 关闭 / 未配置收件人只写 `-preview.md`；`duplicate` 不再新增文件，返回 `previous_file`。
- **风险句指纹**（`src/iris/signals/detector.py`）：跨日指纹从整句改为「最长风险主体分句」，剥离「存在风险 / 属于外部依赖风险」等泛化尾句，标点与措辞微调不再误判为新增。
- **误报语料**：新增 `tests/unit/test_signal_risk_corpus.py`，把模板标题、风险可控、未明确提及、表格行、已解除阻塞等真实样本固化为参数化用例，后续加规则先加样本。
- **发版门禁**（`.claude/skills/iris-release/SKILL.md`）：pip-audit 的依赖差异改为对比工作区（门禁先于提交执行），`gh run list` 限定 `ci.yml`；Skill 1.0.1→1.0.2。
- **清理**：删除 `_render_maintenance` 死分支；uncertain 文案不再重复「请人工核验」。

产品版本 3.44.1→**3.44.2**；协议版本保持 **3.27**，数据版本不变。全量单测 4,224 通过、覆盖率 74.75%；Ruff（`src scripts tests`）与 mypy 通过。

## v3.44.1 (2026-10-28) — iris-release pip-audit 门禁区分项目依赖与本地环境

本版为发版工具链补丁，不改产品运行时代码。

- **pip-audit 门禁**：本地 miniforge/conda 环境会扫描到与项目无关的包漏洞（aiohttp / pillow / yt-dlp 等），导致发版误停；现在依赖未变化时改用最近一次 main 绿色 CI 的依赖审计结果，依赖文件真正变化时仍要求 clean venv / CI 重新审计。
- **Skill 版本**：`iris-release` 1.0.0 → 1.0.1；新增「不把本地无关包漏洞当成项目漏洞」的禁止项。

产品版本 3.44.0→**3.44.1**；协议版本保持 **3.27**，数据版本不变。全量单测 4,179 通过、覆盖率 74.64%；Ruff（`src scripts tests`）与 mypy 通过。

## v3.44.0 (2026-10-28) — 飞书日报全面优化 + iris-release 发版 Skill

本版把 `daily-start` 末尾的飞书通知从「每日重复的日志卡片」重构为可行动的日报，并新增项目级发版 Skill。

- **信号生成**：KR 风险从关键词命中改为风险句抽取，过滤「风险/问题：」模板标题与「风险可控/不大」等误报；同一风险句合并多 KR 引用，同一文档最多两条并按严重度排序。
- **日报结构**：信号按 kind 配额排序（每类最多 2 条），栏目断供/周报缺失/项目停滞并入日报；新增跨日新鲜度（新增 / 持续 N 天）、post 标题、分区正文、短来源（文档名 · MM-DD）与维护回执。
- **决策待审**：修复 `rationale` 等说明性字段导致的 approved-but-pending；不再把复核通过理由显示成待确认原因；显示挂起天数、AI 已通过数量；断链孤儿候选单独计数。
- **发送策略**：默认按天幂等（同日内容变化不重复推送），新增 `notify_policy`、`daily-start --no-notify` 与通知阶段的 `--dry-run`；`uncertain` 状态不再误显示为已发送。
- **可观测性**：`daily-start --pretty` 新增飞书通知段（已发送 / 当日已发送 / 不确定 / 未配置 / 预览 / 关闭），失败不再静默。
- **项目级 Skill**：新增 `iris-release`，支持「发布并提交」一键完成提交、版本同步、门禁、tag、双远端推送与 GitHub Release；自动版本推断，major 需显式授权。

产品版本 3.43.4→**3.44.0**；协议版本保持 **3.27**，数据版本不变。全量单测 4,179 通过、覆盖率 74.64%；Ruff（`src scripts tests`）与 mypy 通过。

## v3.43.4 (2026-10-25) — CLAUDE.md 简化重构：历史版本信息归档到 CHANGELOG

本版为文档简化，不新增功能。CLAUDE.md 从 197 行压缩到 155 行（目标 <180 行），回归"现行架构/配置/约定"的定位，历史版本的详细叙述统一归档到 CHANGELOG.md。

- **删除的内容**：删除「当前规模」重复行、「本版（v3.43.0）」详细叙述段（3 段，约 20 行）、「近期新增能力」大段历史版本详细描述（v3.43.3 ~ v3.38.0，约 30 行）、v3.42.0/v3.41.0/v3.40.x 系列版本的详细说明（6 段，约 15 行）——这些内容本就在 CHANGELOG.md 中，删除的是重复叙述
- **保留的核心信息**：项目概览（规模统计 + 最新版本号，指向 CHANGELOG）、完整的核心架构说明（Wiki/飞书/会议/记忆/图谱/复杂输入）、完整的配置体系、版本体系、技术栈、完整的开发约定（9 条关键规则）、完整的项目结构与模块说明
- **信息零损失**：所有历史版本详情本就在 CHANGELOG.md 中，删除的是 CLAUDE.md 中的**重复叙述**；最新版本号和关键能力保留，并明确指向 CHANGELOG.md 获取完整历史

产品版本 3.43.3→**3.43.4**；协议版本保持 **3.27**，数据版本不变。测试与覆盖率不变（4,145、74.35%）；Ruff 与 mypy 通过。

## v3.43.3 (2026-10-22) — Wiki 证据检索兜底与 chunk 索引死条目自动清理

本版为功能增强，修复两处静默失效：**词法检索零命中导致页面永远拿不到证据**与**历史目录重排留下的死条目永不清理**。

- **Wiki 证据检索增强兜底**（`src/iris/wiki/generator.py`）：词法检索（BM25）对整串标题是全部词命中判定——标题里只要有一个词在语料中不存在（例如「干冰机压力表点检流程」里的「压力表」），该页面永远拿不到证据 → 更新恒为 `no_changes` → 指纹永不推进 → 每轮判过期、白白消耗一次 LLM 调用且没有任何失败信号。现在零命中时用增强检索（查询改写 + 向量）兜底；`_enhanced_retriever` 懒建复用，正常有命中的页面不受影响（零成本）；兜底失败静默降级为空并留日志信号。新增 `no_evidence` 状态，`update_all_pages` 摘要统计该类页面数量。
- **chunk_hash_index 死条目自动清理**（`src/iris/ingest/chunker.py`）：索引键是「相对某个源根」的路径，只会 upsert、从不清理，因此历史上因目录重排（如 `01-目标管理/xxx.md` → `01-目标管理/2026/xxx.md`）留下的旧键永远不会消失。这些死键让索引规模偏离真实文档量，也让「文档被删除」与「路径变了」在索引里无法区分。现 `write_hash_index` 在原有 `FileLock` 临界区内自动清理：判据是**文件在任一启用的源根下都不存在**（不能按本次扫描路径判断，索引跨数据源共享），且不是 iCloud 逐出占位符（`.name.icloud`）；任一源根不可见时整体跳过，避免外接盘未挂载时把整库条目清空。新增 `filter_dead_entries()` 纯计算接口与 `build-chunks --prune-stale [--dry-run]` 命令，可单独调用清理或预览。
- **输出格式化**（`src/iris/output/formatter.py`）：新增 `_fmt_prune_stale()` 格式化清理结果（状态/总数/清理数/占位符保留/样本）；daily-start 的 Wiki 更新行追加「无证据 N」（仅在存在时显示，保持旧输出稳定性）。
- **测试**：新增 `tests/unit/test_hash_index_prune.py`（13 项：过滤存活与死条目/目录移动旧键清理/iCloud 占位符保护/源根缺失守卫/多源根任一可见保留/空索引/干跑与真实写入/缺失索引/损坏索引报错/write 自愈）与 `tests/unit/test_wiki_evidence_fallback.py`（8 项：零命中兜底/有命中不兜底/兜底失败降级/人物周报通道优先/实例复用/无证据跳过 LLM/有证据仍调用/摘要聚合），全部实测在旧代码下失败。

产品版本 3.43.2→**3.43.3**；协议版本保持 **3.27**，数据版本不变。全量单测 4,124→4,145 通过、覆盖率 74.23%→74.35%；Ruff（`src scripts tests`）与 mypy（229 文件 0 错误）通过。

## v3.43.2 (2026-10-22) — 删除源文档不再静默跳过 Wiki 复审

本版为独立缺陷修复，不新增功能。背景是一处**只在删除时发作**的静默跳过：`daily-start` 的自动 Wiki 发现只按 `rebuilt_documents` 判定「有无文档变更」，清理废弃 / 已合并文档时重建数为 0，整轮被当成「今天没变化」；而 `chunk_hash_index.json` 只做 upsert、从不清理，已删文档条目永久残留，`is_wiki_stale` 见条目仍在且 hash 与页面 `source_fingerprint` 一致，就一直判页面「新鲜」。结果是删除在**发现、过时判定、页面更新**三层上都没有任何失败信号。

- **删除计入变更数**（`src/iris/ingest/chunker.py`）：全量快照路径（全量重建，或增量 + 完整源快照）统一计算 `removed_paths` 并计入 `cleaned_documents`；与增量扫描的 `_deleted_paths` 相加前先弹出 `previous`，避免重复计数。
- **触发 Wiki 发现**（`src/iris/app/cli/_handlers/_system.py`）：`_auto_discover_wiki_for_daily` 的 `changed_count` 改为「重建 + 删除」，只删不增的一轮也会重跑候选发现。
- **清理 hash 索引死条目**（`src/iris/ingest/chunker.py`）：`ChunkSummary` 携带 `removed_path_hashes`（不写入 `to_dict`），`write_hash_index` 在原有 `FileLock` 临界区内删除已删文档条目——只在条目 hash 与被删文档旧 hash 一致时删除，避免误删另一数据源同相对路径的条目。页面由此真正判过时，`update_all_pages` 与增量发现不再跳过复审。
- **删除可见**（`src/iris/output/formatter.py`）：daily-start 扫描行显示「清理已删 N」，`build-chunks` 摘要同步显示；`wiki_discover_state.json` 的 `changed_source_count` 更名为 `changed_document_count`（口径一直是文档数）。
- **同版工程项**：项目级 Skill 共享（Claude Code + DSH）——`.claude/skills/` 为唯一真身，新增 `.agents/skills -> ../.claude/skills` 软链；约定只允许目录包 `<name>/SKILL.md`、frontmatter 只写交集、正文路径以项目根为基准；`.dockerignore` 排除 `.agents/`，各 `SKILL.md` 补「命令在项目根目录执行」。
- **测试**：新增只删不增、`_deleted_paths` 与全量快照去重、hash 索引清理（死条目 / 跨数据源保留 / 页面变 stale）、格式化显示等回归用例；关键断言实测在旧代码下失败。

产品版本 3.43.1→**3.43.2**；协议版本保持 **3.27**，数据版本不变。全量单测 4,113→4,124 通过、覆盖率 74.20%→74.23%；Ruff（`src scripts tests`）与 mypy 通过。

## v3.43.1 (2026-10-21) — 独立缺陷修复：Anthropic 缓存 token 漏计与 SOURCE/_INDEX.md 自引用

本版为独立缺陷修复，不新增功能。两条主线：**跨协议用量统计口径不一致**与**自动生成文件混入用户文档语料**。

- **Anthropic 输入 token 漏计**（`src/iris/llm/provider.py`）：`input_tokens` **仅为未缓存余量**，缓存部分另计在 `cache_read_input_tokens` / `cache_creation_input_tokens`；而 OpenAI 的 `prompt_tokens` **已含**缓存命中（`cached_tokens` 是其子集）。此前直接把 Anthropic `input_tokens` 当作总输入写入用量库，两种语义混存同一列。经 zz_tokenhub 中转的 claude-opus-5-5 单次调用 cache_read 实测可达 5.7 万 token，漏计约 95%。现统一求和补齐，与 OpenAI 口径对齐。注意：若后续引入缓存分级单价（读 ~0.1x / 写 ~1.25x），不能直接复用该合计列，需分别记录三类 token。
- **llm-bench 同名模型结果覆盖**（`src/iris/llm/benchmark.py`）：结果字典此前以 `model_id` 为键，同一 `model_id` 出现在两个 role 时，后跑的结果会覆盖前一个，最终行可能张冠李戴。改为 `(role, model_id)`；`ttft_cache` 仍按 `model_id` 输出以保持外部格式兼容（同名取最新值）。
- **连通性测试精确路由**（`scripts/test_llm_connectivity.py`）：改用 `generate_as(role, model_id)`，不再依赖 `force_model` 按非唯一 `model` 字段匹配（与 v3.42.2 同源问题）。
- **自动生成索引混入文档语料**（`src/iris/ingest/scanner.py`）：`SOURCE/_INDEX.md` 由 daily-start 自动维护、正文含生成时间戳，此前会被扫描/切块/嵌入，带来三个问题——① 成为检索证据，Wiki 可能生成「索引文件规定了目录」这类自引用内容；② 每次维护都判为「已变更」，导致每天重新切块、重新嵌入；③ `reminders` 对无日期文档回退取 mtime，项目关键词一旦命中其正文，项目会被永远判为「刚刚活跃」，停滞提醒静默失效；`watch` 也会把自身写入报成用户文档变更。现新增唯一判定 `SOURCE_INDEX_FILENAME` / `is_generated_source_file()`，只匹配 SOURCE 根目录下的固定文件名（子目录同名文件仍视为用户文档），接入 scanner / watcher / reminders / daily-start 索引写出点。
- **密钥清单补全**（`src/iris/config/secrets.py`）：`list_secrets()` 补充 v3.37+ 通道化命名 `IRIS_DEEPSEEK_API_KEY` / `IRIS_BAILIAN_API_KEY` / `IRIS_ZZ_TOKENHUB_API_KEY`，保留旧名兼容。
- **配置示例清理**（`config/llm.json.example`）：移除 zz_tokenhub 条目中与通道默认值重复的 `api_base_url`。
- **测试**：补充 Anthropic 缓存 token 口径、`_INDEX.md` 排除（扫描/监听/提醒）与 benchmark 键冲突等回归用例，+17 测试；其中 `_INDEX.md` 排除与 token 口径用例实测在旧代码下失败。

产品版本 3.43.0→**3.43.1**；协议版本保持 **3.27**，数据版本不变。全量单测 4,096→4,113 通过、覆盖率 74.16%→74.20%；Ruff（`src scripts tests`）与 mypy（229 文件 0 错误）通过。

## v3.43.0 (2026-10-19) — 记忆置顶：长期规则免于自动老化，且不会被内容更新洗掉

`daily-start` 每天执行记忆自治维护，把 `updated_at` 超过 90 天的纠正记录移入 `corrections_archive.json`。这条规则本意是清理一次性/临时性纠正，但无法区分「已经过期」与「本来就长期有效」——「双周报沉淀与发布规则」这类年度口径不会每天更新，到期后会在**没有任何告警**的情况下从 `iris ask` 的纠正召回与 `MemoryUpdater` 的记忆提取提示词中消失。触发改动的是一个具体场景：2026-10-18 把双周报的沉淀与发布规则沉淀进 Iris 长期记忆后，发现它约 2027-01-16 就会被静默归档。

- **置顶模型**（`src/iris/memory/long_term.py`）：`corrections.json` 新增可选 `pinned` / `pinned_at`（旧记录无字段视为普通项）；新增 `memory-pin --concept <概念> [--unpin]`，置顶幂等、不增加 `update_count`、不改正文与内容更新时间；`memory-list` / `memory-status` 标注 `[置顶]`。
- **老化豁免**（`src/iris/memory/lifecycle.py`）：`_is_item_stale()` 对置顶项直接返回 False，`age()` 不归档、`list_stale()` 不报告；取消置顶后按**内容更新时间**恢复原有老化计算——置顶操作不重置年龄，不会因置顶 90 天后再取消而额外续命。
- **提示词与召回不占名额**：`select_for_prompt(limit)` 返回全部置顶项 + 最多 `limit` 条普通项；`get_relevant()` 置顶项无论是否命中查询都在前，普通项仍按原相关性逻辑取 `top_k`。避免一条长期规则把普通纠正挤出提示词。
- **人工标记不会被内容更新洗掉**：正则 `apply_text_update`、LLM `MemoryUpdater._apply_corrections`、CC→Iris `sync_memory._sync_correction` 与 `MemoryLifecycle.merge` 都保留已有 `pinned` / `confirmed` 元数据；LLM 与普通 CC 文本不能自行置顶/取消置顶（显式导入元数据时以输入为准）。`restore_archived()` 用归档内容回填正文但保留当前记录的人工元数据；`memory-import --replace` 仍是完整替换，输入必须携带要保留的标记。
- **同步并发加固**（`scripts/sync_memory.py`）：此前先读快照、再分别回写 profile 与 corrections，读到合并完成之间没有锁；dry-run 还会创建目录/锁文件。现读取、合并与两个文件的发布共用一组 `FileLock`（固定顺序），写回改 `atomic_write_json`，dry-run 只读快照、零写入。`age()` / `merge()` / `restore_archived()` 的读-改-写同样收进临界区。
- **文档与测试**：新增 `docs/memory-pinning.md`（行为、操作与边界——置顶不等于确认，不屏蔽真实冲突）；新增 `tests/unit/test_memory_pinning.py` / `test_memory_pin_cli.py` / `test_sync_memory_pinning.py` 并补充既有测试，覆盖置顶持久化/幂等/老化/召回/提示词/导入元数据/同步并发/dry-run 零副作用。

产品版本 3.42.2→**3.43.0**；协议版本 3.26→**3.27**（新增 `memory-pin` 命令）；数据版本不变（`config/*.json` schema 未变；`corrections.json` 仅新增可选字段，向后兼容）。全量单测 4,049→4,096 通过、覆盖率 74.00%→74.16%；Ruff（`src scripts tests`）、mypy（229 文件 0 错误）通过。

## v3.42.2 (2026-10-14) — ASR 校正实际走的是 zz 中转：force_model 按非唯一的 model 字段匹配

ASR-Corrector 的 LLM 校正声称「强制指定 deepseek 官方 flash、跳过路由」，启动 banner 也照此打印，但 `force_model="deepseek-flash"` 实际命中的是 **`deepseek-flash-zz`（zz_tokenhub 中转）**。`ModelManager.find_model_by_name` 把**非唯一**的 `model` 字段与**唯一**的 `model_id` 按同等优先级匹配（`cfg_model == name or model_id == name`），而 `deepseek-flash-zz` 的 `model` 字段**就是** `"deepseek-flash"`（上游模型名），且它在 `llm.json` 里排在前面，于是先命中。这类失效没有任何信号：两条通道都可用、都能返回正确文本，只有 endpoint、密钥与耗时不同（官方 733ms / zz 2290ms），从输出上看不出差别。

- **匹配优先级修复**（`src/iris/llm/model_manager.py`）：`find_model_by_name` 改为两遍匹配——先精确 `model_id`，未命中再回退 `model` 字段；顺手把三处重复的 SecretStr 解包收敛为 `_build_entry`，并更新 `get_model_config` 中已过时的对照说明。全配置同型碰撞共 3 组（`deepseek-flash` / `qwen3.8-flash` / `qwen3.8-max`），其中 `-zz` 排在前面会误命中的是 `deepseek-flash` 与 `qwen3.8-max`。**代码库其实早就知道这个歧义**：`service.py` 的 `generate_as(role, model_id)` docstring 明确写着「force_model 按 model 字段做字符串匹配，当多个 model_id 复用同一 model 字段时存在歧义」，并为此造了精确 API——但 `AsrCorrector` 一直没切过去，因为它依赖 `_deadline` 做实时超时预算，而 `generate_as` 不支持该参数。
- **profile 清理**（`config/asr_profiles.json`）：`llm` 块下的 `model` / `max_tokens` / `temperature` **无任何代码读取**（只有 `timeout_ms` 被消费），其中 `model: "deepseek-v4-flash"` 还是不存在的模型名——形同虚设且误导，已移除并加 `_llm_note` 说明「模型为代码内固定、不可在此配置」。实际生效的一直是硬编码的 `deepseek-flash` / `512` / `0.1`；`docs/asr-corrector-usage.md` 的配置示例同步更新。
- **凭证**：Keychain 的 `IRIS_DEEPSEEK_API_KEY` 已更新（base_url `IRIS_DEEPSEEK_BASE_URL=https://api.deepseek.com/v1` 本就正确）。⚠️ 运行中的 corrector 在启动时解析凭证并导入模块，**需重启才生效**；`daily-start` 的 `asr_refresh` 只重启 VocoType，不重启 asr-corrector。

工程项：新增 4 项测试（`tests/test_provider_fallback.py::TestFindModelByNamePrecedence`）。复现关键：`-zz` 条目的 `model` 字段必须**等于基名**——第一版测试用「共享名」构造，**在旧代码下也通过**、测不出问题；改成真实形态后 `test_zz_first_order_prefers_exact_model_id` 才在旧代码下失败（`assert 'name-zz' == 'name'`）。

产品版本 3.42.1→**3.42.2**；协议版本（3.26）与数据格式不变。全量单测 4,045→4,049 通过、覆盖率 73.99%→74.00%；Ruff（`src scripts tests`）、mypy 通过。

## v3.42.1 (2026-10-13) — 记忆同步丢表格：ASR 人名对照表只到了 CC、没进 Iris

`sync-memory` 的 CC→Iris 前向通道从反馈记忆里提取「纠正规则的值」时，只认 `**Why:**` / `**How to apply:**` 两个段落（`_extract_why_and_how`），正文里的 Markdown 表格被整块丢弃。ASR 人名对照表（`asr-corrections.md`）恰恰把「误识别→正确名称」写成表格，于是 Iris 侧的 `corrections.json` 只剩一句「ASR 常见误识别纠正——人名纠错」的概述——**知道有这么个名单，拿不到名单本身**。这类失效没有报错：同步统计照常报「纠正规则 Δ1 条」，`iris memory-list` 也照常显示该条目，只是内容是空的。真正可用的映射此前只存在于 CC 侧 Markdown，凡只走 Iris 通道的消费方（`iris ask`、决策/情报链路的 `render_for_prompt`）都拿不到。

- **提取改为「表格优先」**（`scripts/sync_memory.py`）：`_extract_why_and_how` → `_extract_rule_value`，新增 `_extract_markdown_tables`（连续 `|` 行成块，块间以空行分隔）与 `_extract_section`；表格置于最前——它承载可执行映射，是规则的值本身；Why / How 仍以 `；` 连接以保持既有格式与去重语义。截断上限从 `[:500]` / `[:800]` 改为具名常量 `_MAX_RULE_TABLE_CHARS=1200` / `_MAX_RULE_SECTION_CHARS=500` / `_MAX_PREFERRED_CHARS=2000`——原内层 500 字上限**单独就能把 529 字的表切掉一半**。影响面实测很小：9 个纠正类记忆里只有 `asr-corrections.md` 含表格。
- **多行值的渲染**（`src/iris/output/formatter.py`）：`_fmt_memory_status` / `_fmt_memory_list` 的 `· concept => value` 此前假定值是单行，表格型值的续行会顶格，看起来像与「最近纠正」同级的顶层条目、无法判断表格属于哪一条。新增 `_indent_continuation()` 给续行补 `_MEM_CONT_INDENT` 缩进。
- **回灌**：`iris sync-memory` 后 `corrections.json` 的 `asr corrections` 由 638 字带全表（`update_count` 2），`iris memory-list` / `memory-status --pretty` 可直接读到 6 条映射（小溪→小汐、陈峰→邹晨风、赵善明→赵善民、视频集合→视频稽查、陈伟→陈维、夏宝根→夏保根）；反向通道 9 条仍为「已覆盖跳过」，未产生重复 CC 文件。

工程项：新增 6 项测试（`test_sync_memory.py` 表格保留 / 单表 / 多表块 / 入口落库 / 长度上限 5 项 + `test_formatter_extended.py` 续行缩进 1 项），其中「表格整块保留」与「续行缩进」实测在旧代码下失败——旧实现回退只取第一行 `| a | b |`。

产品版本 3.42.0→**3.42.1**；协议版本（3.26）与数据格式不变（无新 CLI 命令，`corrections.json` schema 未变，仅 `preferred` 允许更长/多行）。全量单测 4,039→4,045 通过、覆盖率 73.99% 持平；Ruff（`src scripts tests`）、mypy 通过。

## v3.42.0 (2026-10-11) — ASR 资源链路系统加固：写完不生效、指纹不含手动词、审计两份实现、tap 失效零信号

ASR 三件套（热词 / 替换词典 / 校正提示词）从生成到生效的整条链路，本轮修掉四类结构性问题：**部署了不生效**（VocoType 热词只在 App 启动时加载，写完不重启等于没写）、**指纹不含手动热词**（改 `data/asr_manual_hotwords.txt` 永不触发重建，而用户改手动词的意图恰恰就是让它生效）、**审计两份实现各读各的目录**（CLI 与 daily-start 各一份，修一处漏一处）、**产物与版本状态在 `--project-root` 下裂到两个根**（`resolve_data_path` 走 `get_project_root()`、产物走 `bundle.root`）。另修 asr-corrector 热键监听的运行期静默失效（CGEventTap 被系统禁用后所有语音文本被「不在监听窗口」跳过、进程零失败信号——症状与 v3.22.5 的启动失败同族，但此次是**中途**失效：`released_at` 冻结在非零旧值）。

- **daily-start 第 8/9 阶段 `asr_refresh`**（`_wiki.refresh_asr_resources`）：Wiki 或手动热词变化（`compute_input_fingerprint`）时自动「重建三件套（`--mode all --deploy`）→ 部署 → 重启 VocoType」。指纹 = Wiki 页面指纹 + 手动词**归一化摘要**（排序去重，改注释/调顺序不触发一次十几轮 LLM 调用的重建）；重建判定与 `determine_new_version` 版本落盘**两处同源**——各算各的会出现「判定要重建 → 生成认为未变化 → 存回旧指纹 → 明天又判定要重建」的死循环。重启失败**不回滚**（配置本身是好的，回滚反而丢掉新产物），状态记 `deploy_only` 并在渲染层显式告警「新热词表尚未生效」。
- **审计收敛单一实现**（新模块 `wiki/asr/audit.py`）：CLI `asr-audit` 与 daily-start 第 7 阶段调用同一 `run_asr_audit`。历史上两份实现字段与目录基准各漂各的（CLI 读 `bundle.root/output`、daily-start 读 CWD 相对 `Path("output")`），2026-09-20 修 `output/asr-modify/` 陈旧值 bug 时只修了 CLI 侧。「没有产物」返回 `skipped` 而非渲染成「覆盖 0%」——未运行与不合格必须区分；噪音/超长词（人工清理）与覆盖缺口（重跑生成）拆成 `warnings` / `issues` 两栏，不再混进同一个 `needs_update`。
- **产物存档目录 `output/asr-corrector-bak/`**（新模块 `wiki/asr/artifacts.py`）：三件套产物 + `vocotype-backup/` + `legacy/` 统一收口；每家族保留 20 份，更早移入 `legacy/`。按 **mtime** 排序——`asr-prompt-v4.11.4-20260719` 与 `asr-prompt-v0.0.6-20261008` 之间，版本号前缀会让字典序把**更旧**的排前面，照字典序裁剪会先把最新产物挪走。裁剪是读-改-写，放进 `FileLock` 临界区（两个 build 并发时后者 glob 到的条目可能已被前者搬走）。
- **部署加固**（`_deploy_asr_to_vocotype`）：热词合并手动词后超 VocoType 硬上限 500 条**显式抛错**——静默截断会落一张「看起来正常」的表，与 v3.41.5 差旅报销截断同源；`hotwords.txt` / `data/asr_replace_dict.json` / `data/asr_prompt.md` 全部 `atomic_write_*`（VocoType 常驻读热词、corrector 每 5s 轮询后两者，`copy2`/`write_text` 期间可能读到半截文件）；**手动热词接入敏感词过滤**——`_drop_sensitive_hotwords` 此前只作用于 Phase 1 与 feedback 追加，`--deploy` 直接写盘绕过 `format_hotwords_file` 兜底，是唯一能不经判定进 VocoType 的通道；手动词读法与指纹计算共用 `load_manual_hotwords`，防「指纹认为变了、实际合并的词对不上」。整条链路（产物 / 存档 / 版本状态 / data 副本）统一以 `bundle.root` 为基准。
- **VocoType 进程控制**（新模块 `wiki/asr/_vocotype.py`）：`restart()` 走 AppleEvent `quit app` 而非 `pkill`（录音/转写可能正在收尾，强杀丢段）；退出与拉起各带 20s 超时确认，等待超时不强制终止（可能正在录音）；未在运行返回 `not_running` 不告警（下次启动自会读到新配置）。
- **热词提取抗截断**（`wiki/asr/hotwords.py`）：`_salvage_terms` 用 `"term": "..."` 配对正则从被截断或不合法的输出中捞回**已写完整**的词（值的引号未闭合的半个词宁可不救，避免把残片当热词）；`_extract_batch_outcome` 在调用成功却零产出（多为响应被 `max_tokens` 截断）时对半拆批重试——空产出在整批粒度上救不回来，拆小后 prompt 更短、通常就能拿到词；调用失败重试一次后同样拆批。`candidates`（解析出的候选数）与产出分开记账，区分「模型没输出」与「输出被质量过滤全滤掉」。
- **长度上限唯一真相源**（`utils/tokenization.py`）：新增 `MAX_HOTWORD_TOTAL=20` / `MAX_HOTWORD_CHINESE=10` 导出。审计侧（coverage）此前自行用 **>12 汉字**判超长，比 VocoType 的 10 汉字约束松——11–12 汉字的词能过审计却被 VocoType 拒。数字统一后审计随之收紧；句子片段检测的 `len > 12` 是「够长才值得查连接词」的启发式门槛，与长度上限无关，保留并注释说明。
- **corrector 配置解析**（`_wiki.py`）：profile 里的相对路径按项目根解析（`resolve_profile_path`）——此前以 CWD 为基准，从非项目根启动时词典「不存在」直接退出、`llm_prompt` 静默置空使 LLM 校正**悄悄降级**为仅词典校正，后者改为显式告警；profile 显式 `llm_prompt: null`（不用提示词）与「配了路径但文件缺失」是两回事，不渲染成同一个警告。
- **CGEventTap 健康监测**（`wiki/asr/_hotkey.py` + `corrector.py`）：macOS 会在进程未及时服务事件或睡眠唤醒后**主动禁用** event tap，此前运行期失效零监测（只有启动失败的降级路径）。现 tap 线程 run loop 每 0.5s 调 `CGEventTapIsEnabled`，被禁用则 `CGEventTapEnable` 自愈，**回读确认恢复才计数并告警**——enable 对已失效（invalidated）的 tap 是 void 空操作，无条件告警会每 0.5s 打一行「已自动重新启用」永远刷屏。corrector 侧 `_warn_if_tap_suspect`：ASR 特征文本被「不在监听窗口」跳过时检查健康度，两档限频告警（60s 一次）——确定性失效（线程死亡 / 禁用且自愈未愈）直接建议重启；事件流停滞 >5min 给疑似提示，**从未收到过事件以 monitor 创建时刻兜底**（`last_event_at=0` 豁免会让「创建成功但事件流从未通起来」被两层告警同时漏掉）。顺带修跳过日志 `elapsed=1246.98ss` 双 s。
- **Embedding 分批收敛**（`retrieval/embedder.py`）：单批上限 `EMBED_BATCH_SIZE=10` 移入 embedder 自身——DashScope（text-embedding-v3）超 10 条直接 400 `InvalidParameter: batch size is invalid`，此前靠调用方各自记得：`vector_index` 硬编码 10 绕开、`okr_evidence` 直接整批传参致打标连续多日静默失败。分批是请求级约束，职责应在 provider 侧。

工程项：`docs/asr-corrector-design.md` 同步更新（存档目录 / 指纹语义 / 部署流程）；新增 `docs/vocotype-config-path.md`；`iris-daily-start` / `iris-meeting` skill 文档更新；okr 证据测试补充（`tests/test_intelligence_okr.py`）。

已知行为变化：**首次 daily-start 因指纹公式变化必然触发一次重建 + VocoType 自动重启**（旧指纹仅含页面、新含手动热词，约 14 次 LLM 调用），此后仅 Wiki 或手动热词变化时重建；restart 失败只告警不重试——指纹已推进，次日不会再次尝试重启（配置已生效，等 App 下次自然重启加载）。

产品版本 3.41.5→**3.42.0**；协议版本（3.26）与数据格式不变（无新 CLI 命令，`asr_refresh` 是 daily-start 内部阶段）。全量单测 3,938→4,039 通过、覆盖率 73.11%→73.99%；Ruff（`src scripts tests`）、mypy（229 文件 0 错误）通过。

## v3.41.5 (2026-10-08) — 差旅报销 Stage 2 分段归并：截断不再伪装成一张正常的短表

`scripts/extract_travel_invoice.py` 的 Stage 2 此前把**全部**行程条目一次性喂给 base_model。条目一多（数百条），思考型模型会先烧掉思考预算，正文表格被 `max_tokens` 截尾——**而调用本身不抛异常**，落盘的是一张缺尾的表，合计行照常有，看不出少了几笔差旅。修法是把条目按年份分段、逐段调用，再由 Python 合并各段表格并重算合计。

- **分段**：`_chunk_entries` 按年份分组（日期缺失归「未知」桶）；单段超过 `MAX_ENTRIES_PER_CHUNK = 250` 时由 `_split_oversized` 对半拆，**切点落在日期边界上**，同一天的条目不会被分到两段；一天之内就超上限时原样返回（不递归、不无限拆）。
- **截断守卫 `_assert_chunk_complete`**：每段输出必须以「合计」行收尾，否则判定为被截断并显式抛错。**这是本次的核心**——实测去掉守卫后，一张被截断的表会被 `_merge_tables` 正常合并，产出的合计行是 `| 合计 | | | | | 100.00 | 50.00 | 150.00 |`，与正常结果无从区分；守卫让它变成 `RuntimeError: 分段 2025 输出疑似被截断（末行不是合计行，已解析 1 行）`。
- **合计由 Python 重算**（`_merge_tables`）：各段内部的分组与求和仍交给模型，但**最后的加总不交给模型**——模型加总是第二次 LLM 算术，而这里只需把已分好组的行相加。实测模型写 `999.99` 的「单次差旅费用」不会出现在结果里，一律按 `往返机场/车站费用 + 目的城市交通费用` 重算。
- **输出格式转置**：从「列为各次差旅」改为「行为各次差旅、末行合计」，与分段合并天然对齐——合并多张同构表只需拼接数据行。`_parse_table_rows` 丢弃表头、分隔行（容忍 `:---:` / `---:` / `---` 等写法）与合计行，列数不符的行整行丢弃（宁可少一行，也不要把错位的列当成金额）。
- **金额容错 `_to_amount`**：容忍 `¥`、千分位与空值；解析失败按 `0.00` 计。
- **测试**：+33（`tests/unit/test_extract_travel_invoice.py`，该脚本**此前零直接测试**）。覆盖分段（含递归终止与同一天不被切开）、表格解析、截断守卫、金额容错、合并重算，以及 `stage2_consolidate` 在假 LLM 下的端到端（多段合并 / 单年单调用 / 每段提示词只含本年条目 / 截断抛错）。

已知代价：分段以**年份**为界，跨越年界的一次差旅（如 12-30 出发、01-02 返程）会被分到两段，两段各自只看到一个机场/车站标记，分组可能失真。差旅报销场景下跨年行程罕见，暂不处理。

产品版本 3.41.4→**3.41.5**；协议版本（3.26）与数据格式不变（该脚本是独立脚本，不进 CLI 命令集）。全量单测 3,905→3,938 通过；Ruff（`src scripts tests`）、C901 复杂度门禁、mypy（226 文件 0 错误）通过。

## v3.41.4 (2026-09-30) — daily-start 输出可观测性重构：关键异常不再被两个数字掩盖

`iris daily-start` 的文本渲染此前只输出「扫描文档数」和「Chunk 数」两个数字，**七个维护子系统的状态一个都没进渲染层**。后果是 `vector_index.status == model_mismatch`（embedding 模型变更、向量索引未更新）只在 `--pretty` 的原始 JSON 里可见，文本模式下一片正常；`wiki_update` 失败、`person_enrich` 静默跳过、`usage_summary.budget_warning` 预算预警同理。管道本身是好的，坏的是「人看不到」——这与 v3.40.10 的向量通道静默失效同源：**报健康不等于真健康，而这里连「报」都没有**。

- **重构**：`_fmt_daily_start` 拆为 `_fmt_daily_scan` / `_fmt_daily_maintenance` / `_fmt_daily_usage` 三段，按子系统逐行渲染向量索引、SOURCE/_INDEX.md、Wiki 发现、Wiki 更新、人物丰富、知识图谱、ASR 审计共 7 项状态 + LLM 用量段。
- **新增 `_status_icon()`**：未知或缺失状态渲染为中性圆点 `•`，**不落进 `✅` 分支**。旧写法用 `.get(status) == "ok"` 判断，子系统一旦未返回该字段就整段消失——人读到的「没报错」其实是「没输出」。现在「未返回」会显式打印为「未返回」。
- **`model_mismatch` 直接给处置建议**：提示需执行 `build-vector-index --force-rebuild`，而非只打一个状态码。
- **切块行补重建/复用计数**：`扫描文档数：1041（切块重建 1，复用 1040）`——这是判断「本次是否真有新内容」的关键，此前要翻 JSON。
- **测试**：+8（`tests/test_output_formatter.py` 共 23 项），覆盖全子系统渲染、`model_mismatch` 可见性、`wiki_update` 错误可见性、预算预警可见性、缺失子系统不崩、提醒段有无信号两种分支。

同版另加两处工程项：

- **`scripts/restore_wiki_bak.py`**（新增）：Wiki 备份还原工具。Wiki 根目录**不在 git 版本控制下**，`*.bak.N.md` 是唯一的版本历史，故清理备份前必须先有回滚手段。脚本按 `MANIFEST.json` 还原，默认**不覆盖**已存在的文件（`--force` 才覆盖），支持 `--list` / `--dry-run` / `--verify`（sha256 校验）。配套清理：123 个与 live 页配对的备份移出 Wiki 根目录至 `data/backups/wiki-bak-20260930/`（live 页 19/22/16/174 数量不变，未误伤）。判据是**逐页比对内容包含关系 + 扫描 live 页健康度**——36 个 live 页无截断、无思维链泄漏、无占位模板，且 Wiki 内容全部可由 SOURCE 重建，备份不承载唯一信息；48 个「含独有内容」的经逐行归类，实为被 live 新版取代的旧摘要、旧引用行与重复行（如 `田野.bak.5` 比 live 大 655B，diff 出来是同一会议引用重复 4 遍，live 删重复是修正不是丢失）。剩余 2 个孤儿备份（`于茜哲` / `黄权营`，live 页已不存在但两人仍在组织架构表中）保留待人工确认。
- **`.gitignore`** 补 `coverage.xml` / `coverage.json`——CI 用 `--cov-report=xml/json`，本地跑同样会落这两个文件。

产品版本 3.41.3→**3.41.4**；协议版本（3.26）与数据格式不变（`restore_wiki_bak.py` 是独立脚本，不进 CLI 命令集）。全量单测 3,905 通过；Ruff、C901 复杂度门禁、mypy（226 文件 0 错误）通过。

## v3.41.3 (2026-09-29) — HTTP 重试缺口修复：读取阶段异常绕过全部重试

`http_post_json` 的重试循环只捕获了 `HTTPError` / `URLError` / `socket.timeout`，而**响应读取阶段的传输层故障一个都没命中**——它们由 `response.read()` 直接抛出，不经过 urllib 包装成 `URLError`。于是 `max_retries` 形同虚设：一次网络截断即整轮失败，重试次数再大也不会触发。

- **发现场景**：2026-09-29 跑完 `daily-start` 后验证 `okr-evidence tag`，嵌入 KR 文本时抛 `IncompleteRead(134665 bytes read, 82817 more expected)`，整轮打标中止；原样重试立刻成功，确认是偶发的响应体截断。
- **爆炸半径**：`http_client` 是 LLM provider 与 embedder 共用的底层传输层，`config/llm.json` 里全部 28 个模型与 embedding 段都配了 `max_retries: 2`——**配了，但对这类异常完全无效**。
- **修复**：新增 `except (http.client.HTTPException, OSError)` 分支。分支顺序是关键——`HTTPError`（`URLError` 子类）与 `socket.timeout`（`OSError` 子类）在上方先行处理，不会被兜底分支截胡其专属错误信息。选 `OSError` 兜底而非只列 `IncompleteRead`，是因为 `RemoteDisconnected`、`ConnectionResetError`、`ssl.SSLError` 同属一类读取期故障，只钉一个会留下同类缺口。
- **测试**：+5。`IncompleteRead` / `RemoteDisconnected` / `ConnectionResetError` / `ssl.SSLError` 各一条「失败→重试→成功」，外加 `test_incomplete_read_actually_retries`——该用例**断言 `urlopen` 调用次数等于 `max_retries+1`**，因为只断言异常类型区分不出「重试过」与「一次就抛」（旧实现两者都会抛错）。5 条均实测在旧代码下失败、修复后通过。
- **同源排查**：异步孪生 `core/async_http.py` 走 httpx，其异常体系把传输层错误统一包装为 `RequestError` 子类（截断响应对应 `RemoteProtocolError`），**无此缺口**；该坑只存在于 urllib 路径。
- `core/http_client.py` 覆盖率 100%（45/45 语句）。本版顺带验证了 `okr_evidence` 全链——此前本机 `config/app.json` 缺 `intelligence` 段（该段 schema 早已在 `app.json.example` 中），`okr_source` 未配置使打标与信号检测自 v3.41.0 引入起从未运行；补齐后产出 `KR_AT_RISK` 信号。该文件为 gitignored 本地配置，不入库。

产品版本 3.41.2→**3.41.3**；协议版本（3.26）与数据格式不变。全量单测 3,897 通过；Ruff、mypy 基线（0 错误）通过。

## v3.41.2 (2026-09-27) — SOURCE/_INDEX.md 改版为「归档路由规则 + 数量统计」

v3.41.1 的 `_INDEX.md` 逐篇列出所有文档；本版改为两段更高信号密度的结构：① **归档路由规则表**——9 个一级子目录逐一标注来源说明（含 `02-部门管理` 敏感文档不进下游、`04-讨论思考` 首要信号等提示）；② **文档数量统计表**——每目录只记篇数并追加合计行，不再展开逐篇链接。生成时机、写入路径（`safe_write_text(..., allow_existing_outside=True)`）与 `daily-start` 的 `source_index` 可观测字段均不变。

同版另修 `extract_weekly_reports.py` 的**周报周号归属规则**：旧规则「周一~周四发送算上周」与本团队「周一~周日」的周报周期不符——周四/周五发的都是当周内容，把周四算作上周会对已按周提交过的人产生同一周号的两个文件（2026-09-24 刘天悦/郭奇奇实际踩坑：周四发的 w39 周报被标成 w38，与其 09-18 的 w38 报告重号）。改为「周一~周三算上周、周四~周日本周」，新增 8 个日期边界参数化测试（含跨月周界与 2026-06-18/09-24 两批实证）。另修 v3.41.1 遗留的一处潜在缺陷：`_build_source_index` 分组兜底分支中 `rel` 可能被赋为 `str`，随后 `.parts` 会当场 `AttributeError`（mypy `--no-incremental` 全量门禁实测报出，现收敛为该文件 0 错误）。产品版本 3.41.1→**3.41.2**；协议版本与数据格式不变。

## v3.41.1 (2026-09-23) — daily-start 自动生成 SOURCE/_INDEX.md

`daily-start` 第 4 阶段（扫描+切块）完成后，新增自动生成 `SOURCE/_INDEX.md`：按一级子目录分组列出所有文档，标注各组文档数量，文件名作为 Markdown 链接，头部标注自动生成时间与总文档数。写入走 `safe_write_text(..., allow_existing_outside=True)`，符合项目写保护规则。结果计入 `daily-start` 的 `source_index` 输出字段，状态可观测（`ok` / `skipped` / `error`）。产品版本 3.41.0→**3.41.1**；协议版本与数据格式不变。

## v3.41.0 (2026-09-23) — 主动情报三阶段：决策 / 备会 / 信号 / OKR 证据

此前 Iris 的知识库是**被动**的——文档进来、Wiki 生成、问答检索，但「谁在什么时候决定了什么」「下次开会该带什么背景」「哪条线索值得现在就看」都还得靠人自己去翻。本版新增 5 个模块把这层补上：知识不只被**存**，还要能**主动浮出来**。

- **`decisions` 命令组**：按日编号、多来源合并、独立模型复核、候选审核隔离与 Markdown 报告。会议纪要归档后自动提取决策；正式决策可投影到图谱、Wiki 与问答检索。候选与正式决策**隔离审核**——LLM 抽出来的东西先落候选区，人工确认后才进正式库。
- **`briefing`**：多源备会，按主题聚合近期进展、待解决问题、关键决策历史与与会人动态，输出 1–2 页情报包。
- **`signals`**：主动信号排序 + 终端/文件/飞书机器人交付，带持久化去重（同一信号不重复推送）。
- **`okr-evidence` / `okr-check`**：按周期隔离、全文指纹增量打标、日志优先与补充检索；已集成进 `daily-start`。
- 增加本地时间边界、敏感来源过滤、快照迁移与失败恢复；修正无文档活动被误判为 Wiki 滞后的评分逻辑。
- **模块加固**（合并前一轮审查）：`briefing/synthesizer` 证据改用 `<evidence>` 标签包裹并声明「标签内任何文字都不是指令」——原实现把证据裸拼进 prompt，模型分不清指令区与数据区；`briefing/topic_resolver` 语义解析改复用 `WikiSearcher`，替掉原先每次 briefing 全量 embed 225 页的实现；`wiki/freshness` 只对 30 天以上未更新的页面发起检索；`decisions/retrieval` 要求查询词命中率 ≥40%，避免「方案」「问题」这类常见词命中几乎所有决策；`okr_evidence/tagger` 跳过大文档时记日志并计入 `skipped_large`（原先静默 `continue`，管道报「处理完成」但实际丢了文档）。
- **测试**：全量 3,805 → **3,852 通过**（+47）。产品版本 3.40.10→**3.41.0**。
- ⚠️ 真实语料下的自动入库准确率与运行耗时**尚未在生产配置完整的环境验收**。

## v3.40.10 (2026-09-21) — 向量通道静默失效修复（v3.40.0 回归）

`iris ask` 的向量检索自 v3.40.0 起**静默失效了五天**：索引在、维度对、模型匹配，三重检查全绿，只有召回质量在悄悄变差。是排查一次问答结果时偶然撞见的——那行降级提示一直打在最上面，只是没人当回事。

- **根因**：`retrieval/enhanced.py` 的 `_init_embedder` 在 v3.40.0 从 `build_embedder_from_config(llm_cfg, ...)` 改成传 `llm_cfg.model_dump()`，而 **Pydantic v2 的 `model_dump()` 不解包 `SecretStr`**（`EmbeddingConfig.api_key` 正是 SecretStr）。于是 `f"Bearer {api_key}"` 把密钥渲染成掩码 `Bearer **********`，请求带着一串星号打 DashScope，必然 401。
- **为什么五天没被发现**：401 被 `except (EmbedderError, VectorIndexModelMismatchError)` 的「向量检索降级」兜底吞掉，只留一行 `logger.warning`；而**索引侧走的是另一条路径**——`build-vector-index` 直传 `bundle.llm`（拿到的是普通 `str`），所以索引文件新鲜、维度校验通过、`_load_vector_indexes` 的模型比对也通过。坏的只有查询侧，两个方向各自看都「正常」。
- **爆炸半径**：全仓仅此一处用 `model_dump()` 构造 embedder。`llm/service.py` 另一处 `model_dump()` 只用于缓存指纹（`default=str` 是有意脱敏，不落盘凭证），无害；聊天 LLM 通道实测正常。
- **修复**：新增 `unwrap_secret()` 在凭证边界统一解包，接入 `build_embedder_from_config` 与 `TextEmbedder.__init__` 两处。顺带修掉一个潜在洞——**空的 SecretStr 恒为真值**，会绕过 `if not api_key` 判空，把「未配置」拖到请求时才暴露成 401。
- **可观测性（本次的真正教训）**：`iris status` 新增 `vector_channel` 段，`--pretty` 渲染为「向量通道：正常 / ⚠️ 已降级」并给出可执行原因（凭证不可用→查 401；模型不匹配→`--force-rebuild`；索引缺失→`build-vector-index`）。该检查刻意**走与检索同一条构造路径**（`_init_embedder`）而非复述配置文件——否则这类 bug 依旧测不出来。另新增 `VectorIndex.read_meta()` 作为轻量只读元数据入口，避免 status 把 7500 条向量读进内存。
- **测试**：新增 31 项（21 项健康检查与渲染 + 10 项凭证解包）。**反假阳性**：把 `unwrap_secret` 退回旧行为后实测 7 条用例失败，其中 `test_init_embedder_gets_plaintext_not_mask` 的报错正是 `assert '**********' == 'sk-real-key'`——生产 bug 的精确复现。全量 3,774 → **3,805 通过**（+31），覆盖率 72.84% → **72.91%**；13 个模块覆盖率门禁、Ruff、mypy（194 源文件，0 错误）、AST 安全扫描通过。
- 产品版本 3.40.9→**3.40.10**；协议版本与配置/持久化格式不变。

## v3.40.9 (2026-09-20) — 敏感文档边界固化为代码强制

调薪方案、人员盘点/评估过程记录、绩效评价、Leader 盘点类文档「只保留 SOURCE 原件」这条规则，此前**只存在于 Claude 的工作记忆里，代码中零强制**。本版把它变成结构保证，并清理已发生的存量泄漏。

- **新增敏感判定唯一真相源 `src/iris/wiki/_sensitive.py`**（零依赖，17 个归一化词）。**判定只匹配文档身份（文件名/标题），绝不匹配正文**——实测依据：正文级匹配会误伤 `绩效` 44 篇、`校准` 31 篇、`晋升` 10 篇（多为「模型绩效」「色卡校准」这类正常表述）。敏感与否取决于**这篇文档是什么**，不是**它提到了什么**。裸词 `盘点`/`定级`/`校准`/`落位` 误伤率高（实测 5/9、24/24、31 篇），已写入禁用清单，只能以组合词形式使用（「人员盘点」「盘点落位」）。
- **接入 7 个下游消费点**：候选发现 `_load_chunks`（计数前整篇排除——`sample_paths` 被截到 3 条，计数后过滤会漏）、候选标题 `drop_sensitive_candidates`、页面生成 `build_page`（抛 `SensitiveDocumentError`）、批量生成 `build_pages`（逐项降级为 `refused_sensitive`，**不中断整批**）、增量更新 `_update_page_with_content`（返回 `refused_sensitive` 而非 `error`——策略拒绝不是错误，混进 errors 计数会掩盖真实故障）、**检索器 `LocalRetriever._drop_sensitive_chunks`**（唯一能同时堵住 Wiki 证据与 `iris-ask` 问答的点，且在 BM25 统计量计算前过滤，使敏感文档不参与 idf 权重）、ASR 热词与替换词典。
- **ASR 链路需两处内存过滤，缺一不可**：`--deploy` 直接消费内存列表而非落盘文件，只在 `format_hotwords_file` 里过滤等于没过滤；且 `_apply_asr_feedback` 会从反馈记录追加热词，完全绕过 Phase 1 的守卫。
- **记忆确认机制**：纠正记录新增 `confirmed` 字段 + `memory-confirm` 命令，`detect_conflicts` 跳过已确认项。根因是判据纯按 `update_count >= min_count*2` 触发，而其中两条的计数来自 `last_source` 为「合并自: ...」的多概念合并，不是反复纠正——`文档签名规则`(7)、`Trello 优先用于待办管理`(6)、`飞书操作规则`(6) 因此每次 `daily-start` 都重复告警。
- **修 `asr-audit` 读错目录**：该命令读 `output/asr-modify/`（最新文件停留在 7 月 8 日），而 `build-asr-prompt` 只写 `output/`；两份实现从未合并。修复后审计数字（494 词 / 140-174 人 / 槽位效率 98.2%）与直接复算逐项吻合。**此前该审计长期报告陈旧值，泄漏检测实际是失效的。**
- **存量清理**：80 个 Wiki 页含敏感标记（76 人物页 + `index.md` + 2 领域 + 1 概念），其中 13 页含真实薪资数字、29 页含绩效等级、9 页含 930 名单；9 个敏感词已被写进现网 `~/Library/Application Support/VocoType/hotwords.txt`。新增 `scripts/purge_sensitive_wiki.py`（默认 dry-run）做**外科式删句、不重建页面**——人物页重建会因检索不到证据生成空模板覆盖原内容（历史坑）。8 个含敏感内容的 `.bak` 移入隔离目录而非删除。清理后全库敏感标记 0、薪资数字 0。
  - **清理必须 fail-closed**：整句命中敏感标记即整句删除，**不做分句级剥离**。实测按逗号切开后碎片不再含标记词，会漏出 `000 元至 47,000 元/月（涨幅 11.90%）` 这类残缺但仍有泄漏价值的文本（该做法已实现并回退）。
- **规则同步写入** `.claude/skills/iris-wiki/SKILL.md`、`.claude/skills/iris-health/SKILL.md`（巡检流程）与项目 `CLAUDE.md` 开发约定——代码是主防线，skill 文档是人工审核的最后一道。
- **测试**：新增 87 项（66 项敏感判定纯逻辑 + 14 项接入点行为 + 7 项记忆确认）。反例全部取自**真实正常文档**（「首页推荐feeds系统性盘点」「拍照3.0外观定级」「标准色卡校准白平衡」「XRay数据项目盘点」等）——敏感判定的失效模式不是漏判而是误判，误判会把正常业务文档整篇排除出 Wiki。全量 3,687 → **3,774 通过**（+87），覆盖率 72.78% → **72.84%**，新模块 `_sensitive.py` 覆盖率 97.8%；13 个模块覆盖率门禁、Ruff、C901、mypy 通过。
- 协议版本 3.24→**3.25**（CLI 命令集新增 `memory-confirm`）；产品版本 3.40.8→**3.40.9**；数据版本不变（`confirmed` 为向后兼容的可选字段，旧记录缺该字段按未确认处理）。

## v3.40.8 (2026-09-20) — 核心流程行为测试与结果正确性修复

- 新增报告编排、深度评估和 Wiki 文件集成测试：覆盖真实缓存失效、模型失败降级、完整双周报生成、引用评估汇总、页面写入与备份、批量任务失败隔离。
- 修复双周报 Stage 1 缓存忽略方向定义变化、Stage 2 缓存截断正文并丢失方向上下文的问题；缓存键覆盖全文、完整相关方向定义及文件元数据。旧缓存自然失效，不改用户数据。
- `dry-run` 仅使用已有 OP 方向缓存，缓存未命中时返回空方向预览，不发起模型调用。
- 两处准确性判词解析统一为精确匹配，避免 `inconsistent` 和 `not consistent` 被判为正确；描述为空时恢复页面级兜底；全面性评估排除全部已引用来源，拒绝否定和歧义判词。
- Wiki 无效更新被拒绝时保留原页面与原指纹，不再把未吸收的新证据写入指纹。
- 新增三个核心模块 70% 覆盖率门槛，复用现有 CI 门禁脚本；补齐任务预算时间、token 和费用超限测试。
- 验证：新增 54 项测试，全量 **3,687 通过**；总语句覆盖率 **70.02%→72.78%**；报告生成 **19.89%→77.47%**、深度评估 **29.07%→74.85%**、Wiki 生成 **41.11%→79.90%**、任务预算 **90%→100%**。13 个模块覆盖率门禁、Ruff、mypy（193 源文件）、AST 安全扫描通过。
- 产品版本 3.40.7→**3.40.8**；协议、配置与持久化格式保持不变。

## v3.40.7 (2026-09-20) — 全量优化第一阶段：增量正确性、任务预算与可观测性

- 人物页批量更新现在检测页面生成后新增的 `-{人物姓名}.md` 周报，修复新增周报不触发 `daily-start` 更新的问题；其他页面仍沿用已引用指纹判定，避免无关页面额外消耗 LLM。
- 新增 `TaskBudget`，统一支持时间、调用次数、输入/输出 token 和估算费用上限；通过 `TaskReporter.check_budget()` / `record_usage()` 逐步接入现有长任务，默认不改变旧命令行为。
- 任务面板状态新增 `trace_id`、耗时、LLM 调用次数、token 和估算费用字段，旧版 current/history JSON 可继续读取。
- 新增 6 项回归测试与优化说明文档 `docs/optimization-20260920.md`。
- 协议版本不变；产品版本 3.40.6→**3.40.7**。

## v3.40.6 (2026-09-17) — 谁是卧底：卧底获胜条件改回「多数」（回滚 v3.40.4 的严格多数）

按试玩反馈，**打平继续**的体验不理想，改回通行玩法：**卧底人数 ≥ 平民人数即卧底获胜**，人数打平当场收局。这是对 v3.40.4（`>=` → `>`）的回滚。

- **判据改为多数即胜**：平民胜仍是「卧底全出局」；卧底胜从 `spy_alive > civ_alive` 改为 `>=`。开局约束 `1 ≤ 卧底 < 人数/2` 不变——它在新规则下更强：人数对半时开局态本身就满足判词，不投即负于平民。
- **判词收敛为单点来源，消掉三份手写副本**。此前同一条规则写在三处：主循环、`run()` 的 checkpoint 恢复分支、手动步进的 `continuing` 互补式。规则一改就要人工同步三处，而漏改的表现恰好是**没有失败信号**的那一类（v3.40.4 修过一次的同型问题）。现新增 `_judge_survivors(survivors)` 作为唯一判据来源，返回 `"civilians"` / `"spy"` / 空串；主循环与恢复分支都调它，`continuing` 直接取反 `not verdict`——「游戏继续 ⟺ 判词为空」由注释纪律变成结构保证，顺带消掉了主循环里 `alive` 与 `survivors` 两份重复计算。
- **一处必须同改的连动（方向与上次相反）**：`continuing` 从 `卧底 ≤ 平民` 改回 `卧底 < 平民`。方向反了的表现是**多发**一次 `round_waiting`——打平轮已判胜负，界面却让玩家为一场已结束的对局点一次步进才看到 `game_end`。守卫用例 `test_round_waiting_stops_at_parity_in_step_mode` 同时断言事件列表、`winner` 与轮数：`[]` 是「坏了也成立」的值（事件管道整体失灵也能满足），故不能只看事件列表。
- **提示词两侧同步**。规则文本在 `_DESCRIBE_PROMPT` 与 `_VOTE_PROMPT` 各有一处，且**都向玩家陈述了可推断的事实**——「游戏继续进行 ⇒ 场上仍有卧底存活，且卧底人数**不多于**平民」。只改引擎会让模型按半旧半新的规则推理，故两处一并改为「**少于**」。另修正：`_VOTE_PROMPT` 此前**从未写过胜负条件**，只有这句推断；已把描述侧与投票侧的规则文本一并钉进测试（此前只有描述侧被断言过）。
- **已知代价（不掩饰）：3 人局博弈纵深归零**。1 卧底 + 2 平民时第 1 轮无论淘汰谁都直达终局——淘汰平民则 1v1 打平判卧底胜，淘汰卧底则卧底清零判平民胜；故 3 人局恒为 1 轮或（无人淘汰时的）stalemate，不存在「需要第 2 轮投票」的路径。有博弈纵深的最小人数是 4。已写入设计文档。
- **测试**：删 1 条已不可构造的用例（`test_civilians_win_from_parity_state`——打平后可翻盘的路径不存在了，其「幸存者可以很少」的断言并入平民胜用例），改 5 条，新增 7 条（6 条 `_judge_survivors` 纯逻辑 + 1 档 checkpoint 打平参数）。全量 3,621 → **3,627 通过**（+6），覆盖率 70.00% → **69.99%**。
  - **反假阳性**：每条关键用例都实测确认**在旧代码下失败**——把引擎改动 `git stash` 后单跑，5 条编排级用例全挂（含新加的 checkpoint 打平档，它是恢复路径那份判词副本的唯一守卫：旧参数 `([1,2],"civilians")` / `([0],"spy")` 恰好避开打平，新旧都过）；7 条 prompt 契约断言逐条比对旧文本，全部不成立。
- 协议版本 3.24（不变，CLI 命令集未动）；产品版本 3.40.5→**3.40.6**；数据版本、对局 `schema_version`、断点 `resume_version` 均不变（无字段与事件变更，Web 端与复盘层零改动）。历史对局沿用其落盘时的规则，复盘按原样呈现。

## v3.40.5 (2026-09-17) — 谁是卧底断点恢复补完 + 最终验收

把 v3.40.1 建立的断点恢复通道真正接通并加版本闸：原先 `checkpoint.json` 只记轮号、引擎也从未消费它，恢复出来的对局会缺历史上下文；本次改为保存完整轮次记录、引擎实际接入，并以 `resume_version` 拒绝无法安全恢复的旧断点。另把「检查并发槽位」与「注册会话」收进同一临界区，消除双击恢复起两个线程的竞态。

- 断点保存完整轮次记录（公开描述、私有档案、投票及重投记录），引擎实际接入恢复，从下一轮继续，并还原身份、存活名单和发言基准顺序；终局断点直接结算，不再调用模型。
- 新增 `resume_version=1`，拒绝只有轮号的旧断点及历史字段缺失、轮次不连续、玩家集合不合法的断点。读取非对象 JSON 时按损坏断点处理。
- 恢复检查与会话注册在同一锁内完成，运行中重复恢复返回 409；校验在申请并发槽位前完成，线程启动失败释放槽位；已完成对局优先返回完成状态，不受断点已删除影响。
- 保留手动模式，恢复后先进入轮间等待，支持推进与取消；页面“当前对局”在服务重启后先查复盘，再调用恢复接口，并处理另一标签页抢先恢复的情况。
- 页面不再把恢复玩家全部重置为存活；种子校验与提交统一使用 `Number`，修复 `1e3` 校验通过但发送为 `1` 的不一致。
- **轮次来源去重**：原先 `web_server` 另建一份 `_completed_rounds_for_ckpt` 在 `round_end` 时累积，与引擎发出的 `checkpoint` 事件各记一份；现改为只认事件 payload 里的 `completed_rounds`，消除两处状态可能不一致的隐患。`auto_advance` 随对局写入 `setup`，恢复后不再一律按自动模式续跑。
- 修正新增测试对整个 `threading.Thread` 的替换，避免连真实 HTTP 请求线程一起拦截。补引擎终局/取消/残缺历史、HTTP 恢复接线与复盘落盘、真实 Chrome DOM 交互回归。
- 最终全量 **3,621 通过**，覆盖率 **70.00%**；关键模块覆盖率、Ruff、mypy（192 源文件）、AST 安全扫描通过；桌面 1440px / 窄屏 500px 页面各 **26 项断言通过**；wheel、SPDX SBOM 与 macOS CLI smoke 成功。
- 环境限制：共享 Python 环境 `pip-audit` 返回非零（17 个包、119 条漏洞记录），含低于仓库下界的 requests / pytest / setuptools；不宣称发布门禁全部通过。Linux CI、Docker、真实模型联网对局未执行。完整证据和恢复边界见 [验收报告](docs/undercover-beta-acceptance-20260917.md)。
- 协议版本 3.24（不变，CLI 命令集未动）；产品版本 3.40.4→**3.40.5**；数据版本与对局 `schema_version` 不变（断点新增 `resume_version` 属本地恢复元数据，不进复盘格式；复盘顶层 `rounds` 结构未变）。

## v3.40.4 (2026-09-16) — 谁是卧底：胜负条件改为严格多数 + 投票判据按复盘证据分级

两件事：把「卧底人数 ≥ 平民人数即卧底胜」改成 **严格多数**（打平继续），以及按上一局复盘的票理由证据校准投票判据。第二件是主因——**平民大批出局不是因为暴露，而是因为说得少**。

- **胜负条件对称化**：原判定为 `spy_alive >= civ_alive`，3v3 时卧底直接获胜，而平民必须清空卧底才能赢，两侧取胜成本不对等（单卧底时即退化为旧的「存活 ≤2 且卧底存活」）。改为 `>` 后人数打平游戏继续，下一票直接决定胜负。被淘汰者身份本就不公布，故打平态双方都得从「游戏没结束」倒推场上仍有卧底——这一信息结构在新规则下更紧。
- **一处必须同步改的隐性连动**：手动步进的 `continuing` 判定写的是「卧底存活且**少于**平民」，与旧判定互补；只改 `>=`→`>` 而漏掉这处，打平轮就**不发 `round_waiting` 事件**，`web_server` 的相位置不成 `waiting`，前端步进按钮不启用——对局照跑、界面不报错，只是那一轮的手动步进被静默跳过。已补 `test_round_waiting_emitted_at_parity_in_step_mode` 作为唯一守卫（旧代码下 3 人局得 `[]`、8 人局得 `[1,2,3]`，与预期的 `[1]` / `[1,2,3,4]` 不同，实测确认能抓住）。
- **策略层主因：投票判据在惩罚「发言简省」而非识别身份差异**。复盘一局 12 人局（8 平民 vs 4 卧底，卧底胜）的逐轮票理由：被淘汰的 7 人中 **6 名是平民，且票理由几乎全是「未提及型」**（「他没提到水面/旧楼屋顶/孤星/中央亮街」）——11 号（4 票）、10 号（5 票）、末轮 1 号皆如此；**唯一出局的卧底死于明确互斥矛盾**（他说「天空漆黑无星」，多人说「一颗亮星」）。**没有任何一名卧底死于未提及型证据**，而旧文案恰恰把它列为推荐判据（原文「而多数人提到的核心元素他完全没有提到」）——复述共识元素是卧底最省力的伪装，这条判据惩罚的正是做不到这一点的真同伴。现改为**证据分两档**：强证据 = 对方写下的元素与你亲眼所见不能同时成立（一旦成立即投他，不必再比谁提得多）；弱证据 = 未提及型，须同时满足「无互斥矛盾 + 横向重合数明显最低 + 能说清为什么是他」三条才可用。
- **「没有提到」不等于「没有看到」**：描述有 50 字上限、允许取舍与概括；本轮靠前发言的人掌握的信息更少；系统故障也会让人少说。补「**自证不是复读**」——用自己的话确认 2-3 项公共锚点是自证（照抄才是复读，与既有的「禁止整段复述」并存且边界一致），薄描述不再等于可疑。另补两条同源判据：**弃权的代价**（弃权等于把决定权让给别人，卧底票通常更集中，仅在两级证据都不成立时保留出口）与**「投中过卧底」不构成可信度证明**（卧底会牺牲已暴露的同伴换信任、跟票成本为零——上一局 6/8/9 号第 3 轮集体投掉已暴露的 12 号后一路潜伏到终局）。
- **否认型埋钩**：上一局卧底 6 号用一句「左中白色楼群顶部**我未见明显绿色招牌**」埋钩，第 4 轮平民 1 号引用它投掉了说「有绿色招牌字」的平民 7 号——一句零成本的真实声明被当作证据用了。现在明确「我没看到」不构成质疑理由，投票侧也要求遇到否认时先数人数、不要改口、不要把票转给与你所见相同的玩家。
- **已知交换比**（不掩饰）：以上保护了卧底最便宜的伪装，卧底会更难被抓。止损靠「薄描述不再等于可疑」与既有的裁判增量要求（第 2 轮起卧底必须持续吐新元素，而新元素只能取自它自己那张图）——净效果是把卧底暴露从中盘往后拖，而非免于暴露。
- **顺带修掉一条假阳性回归钉**：`test_spies_win_at_parity`（8 人局恒投平民）在旧规则下第 4 轮 2v2 收局，新规则下多打一轮到 2v1——但它三条断言**照旧全绿**且没断言轮数，等于测不到它声称的规则。已重写为显式断言轮数与幸存者构成。
- 验证：全量 3,598 → **3,609 通过**（+11：9 条 prompt 契约钉 + 3 条集成用例，含上述守卫；合并删去 1 条已废弃的等价性用例）；三条新守卫均已实测确认在旧代码下失败。Ruff、mypy 通过。协议版本 3.24（不变，CLI 命令集未动）；产品版本 3.40.3→**3.40.4**；数据版本与对局 `schema_version` 不变（`winner` 取值集合未变，Web 端与复盘层零改动）。

## v3.40.3 (2026-09-16) — 谁是卧底：修三处静默失效 + 策略层按实战复盘校准

起因是用户报的三个现象：网页端「开始游戏」点不动、对局打完没有总结、投票理由与投票对象对不上。三件事根因各不相同，但都属于**没有失败信号**的那一类——功能照跑、界面不报错，只是结果不对。修完后按一局真实复盘的证据校准了游戏策略 prompt。

- **「开始游戏」被合并遗留的悬空引用打断**：合并 0916-beta 时取了 main 的 HTML（裁判从下拉改成文本框 `referee-model-input`）却保留了 beta 的 JS（3 处 `getElementById('judge-role')`）。元素不存在 → `refreshJudgeModels` / `syncJudgeExclusion` / `startGame` 全部抛 `TypeError`，其中 `startGame` 无 try 包裹，**网页端自合并后根本开不了局**。函数集合、全局变量、悬空函数调用三类检查都查不出这种「函数都在、引用的元素没了」——补上 DOM 引用比对后修复，并把核验清单写进记忆。
- **总结从未生成过**：前端在 `bb28f1e` 之后改发 `referee_model`（不再发 `summary_model`），而后端 `_handle_game_start` 仍只读 `req["summary_model"]`——`summary_model_id` 恒为空，`save_result` 一律记 `summary_status=skipped`。改为总结固定挂在裁判模型上（界面本就写着「裁判模型（增量校验 + 总结）」），断点恢复路径同样回落到裁判；**取消的对局现在也出总结**，裁判提示词里把 `cancelled` 译成「对局被主动终止，胜负未分（以下为已进行轮次的部分复盘）」，不再把英文原样丢给模型。
- **投票理由与投票对象对不上**：`_parse_vote` 的兜底逻辑是「目标行里找不到候选 key 就扫整段输出，按 **key 字符串长度**取最长的那个」——而模型常在分析前言里逐个列出各玩家 key，于是挑中谁只取决于长度，与它真正投的人无关。该实现还与自己的文档字符串矛盾（文档写的是「计为弃权」），自 v3.38.0 就在。现在只在「投票：」行内解析：先 key、再按编号精确映射、最后仅当整段输出**恰好**提到一个候选时才采纳散文式表达，其余一律弃权——多个候选时无从判断意图，宁可弃权也不猜。
- **两套玩家编号并存且会分叉**：描述 prompt 用 `player_number`（全局固定），历史块用**发言位次**；而发言顺序在开局就被 `shuffle`、每轮起点顺延，两者**从第 1 轮起就不一致**，模型写「4号」时无从判断指哪一个。全部引用点统一成 `N号=role/model_id`（描述/回应/质疑、历史投票记录、淘汰播报、存活名单、未发言名单、候选清单、平票重投说明），位次作为独立的行首 `N.` 保留。解析器相应支持编号解析。
- **Web 交互三项改造**：裁判默认改为官方直连 `deepseek-flash`（原为 `deepseek-flash-zz`），并与玩家模型互斥——选中的裁判在玩家列表里禁用+取消勾选，改裁判后旧裁判恢复；后端补上硬校验（原先只校验 `summary_model` 与玩家不重复，**没校验 `referee_model`**），直接构造请求同样会被拒。参与模型区加 **全选 / 全取消**（跳过被裁判占用的项）。开局配置（玩家勾选、裁判、卧底数、发言顺序、运行模式）存入 `localStorage`，下次自动恢复并重新执行互斥。
- **客户端断开不再刷满终端**：浏览器刷新/取消 SSE 会让接收缓冲里的未读事件触发 RST，服务端 `readline` 抛 `ConnectionResetError`，`socketserver` 默认走 `traceback.print_exc` 打出几十行栈，看着像服务崩了。覆写 `handle_error` 把连接类异常降为 debug，其余异常保持默认行为。
- **策略层按实战复盘校准**。复盘证据：一局 4 人局里，卧底的主体元素（人物、发型、背景）与所有人对得上、只有服饰互斥（它看到「翻领衬衫」，多数人是「圆领针织衫」），旧判定口径只认「主体元素几乎无人提及」→ 它自评**平民 96%** → 按平民目标当众纠正他人 → 一轮即出局；票理由更直白地写着「和我看到的白色翻领、纽扣衬衫存在明显差异」。据此改了四条：
  - **身份自评纳入「互斥属性冲突」**：多数人反复提到属性 A、自己看到互斥的 B 时，即使主体元素完全一致也构成身份证据；
  - **卧底看到真实差异时的出路**：规则要求「质疑必须基于真实内容」，卧底照做即自曝——现在明确「既不指出也不附和，改回应中性元素」，质疑条另行留出口；
  - **禁止整段复述**：实测有玩家的描述与他人 **93% 相似**（私有清单里却有 7 条独立观察），整段照抄等于该轮没发言，且让「借用共享词」退化成零成本隐身术；
  - **首发提示从「少说」改成「给锚点」**：先前的措辞让首位发言给出零判别信息的描述（「人物肖像、浅色背景、色调柔和统一」），整轮无从比对；现在要求给可核对的中性锚点，但不展开最具体的辨识特征、不主动质疑。
- **另有目标导向与同类识别**：prompt 明确「目标由你推断出的身份决定」（多数派→找卧底，少数派→活到最后），并允许少数派从「他的描述与我自己那张图相符」推断同类、据此不把质疑与投票指向对方。按用户选择，**「禁止任何形式的示意、试探或回应信号」原样保留**——放开信号会同时废掉「玩家不知自身身份」这个前提，平民可反向伪装成卧底把水搅浑。
- 验证：全量 3,572 → **3,597 通过**；浏览器回归 9 → **22 项**；End-to-end 实测总结生成（合成取消局：`skipped` → `ready`，`summary.md` 正常产出）；客户端 RST 断开实测 stderr 0 行。Ruff、mypy（192 源文件）、AST 安全扫描通过。协议版本 3.24（不变）；产品版本 3.40.2→**3.40.3**；数据版本不变。

## v3.40.2 (2026-09-16) — 修「上传失败」：像素上限误伤正常照片 + 图片归一化

用户报告谁是卧底 Web 端「多次出现上传失败」。根因是 v3.40.0 引入的 2000 万像素上限把一张 **5489×3659 = 2008 万像素**的正常照片拒了——只超出 0.42%。该图当天早些时候曾成功上传，说明它本身完全正常。本版放宽上限并补上图片归一化，全量 3,540 → **3,572 通过**。

- **上限按「会不会解压炸弹」定，不按「照片够不够小」定**：2000 万 → **6400 万像素**，覆盖 48MP 手机与 61MP 全画幅，而解码炸弹动辄数亿像素。上限仍是「解码前从文件头判定」，不牺牲这层防护。
- **三类失败分开报**：原先「格式不符 / 尺寸无效 / 超像素」合并成一句「图片格式不匹配、尺寸无效或超过 2000 万像素」，用户只能看到「上传失败」而无法判断该换图还是该改名。现在分别给出实际格式与扩展名、实际尺寸、实际像素与上限。
- **修一处既有的错误信息失真**：`IrisValueError` 多继承了 `ValueError`，而 `validate_image` 的 `except (RuntimeError, ValueError)` 就套在 `raise IrisValueError('图片容器无效')` 外层——该分支被自己的异常处理器捕获并改写为「图片数据损坏」，**永远不可达**。已把帧数判定移到 `except` 之外。这是「错误信息不准」的同类问题，与上面合并报错同源。
- **新增图片归一化**（`downscale_for_upload`）：上传时把长边封顶 **2048px**，只缩不放——未超限的图原样返回、不重新编码，避免无谓画质损失。归一化放在**暂存前**，故预览、模型输入、复盘三处看到的是同一张图，复盘还原的就是模型实际看到的画面；原始图仍在用户本机。
- **归一化尺寸取 2048 是实测结果**：视觉模型内部本就会缩图再计费。实测 `deepseek-flash-zz` 对 20MP 与 1568px 的图给出**完全相同**的 977 token（服务端已归一化），而 `qwen3.8-max-zz` 随尺寸增长并在长边 2048px **触顶**（2048 与 3072 同为 2538 token）——再大不增加信息量。**按模型而异，不能假定服务端一定会缩。**
  > 口径提示：tokenhub 中继的 usage 已知不可信（Qwen/GPT 的 completion_tokens 虚高）；`qwen3.8-max-zz` 那组单调且有明确平台期，可信度较高，`claude-sonnet-5-zz` 那组自相矛盾（768px=3447 反多于 1024px=1146）不予采信。下面的流量数字是本机计算，不受此影响。
- **收益（本机实测）**：用户那张 5489×3659（2.82MB）→ 2048×1366（0.37MB），base64 单次 3.76MB → 0.50MB；按每局 6 玩家 × 8 轮 = 48 次调用计，图片上行 **180MB → 24MB**。
- **踩到并修掉的坑：`page.rect` ≠ 像素尺寸**。fitz 按 96 DPI 折算页面尺寸，二者比值随图片声明的 DPI 变化（常见 0.75 或 1.0）。最初按像素尺寸算缩放，导致 3000px 的图只缩到 **1536px**——既没到上限又白掉画质。用户上传的相机图恰好比值为 1.0 所以未暴露，截图 PNG 必中。已改为按 `page.rect` 计算并加回归测试钉住。
- **格式处理**：`fitz` 只能编码 png/jpg，故 bmp/gif/webp 在需要缩放时转存 PNG（无损），扩展名随内容同步变更——否则落盘文件与后缀不符，`_IMG_MIME` 也会给出错误的 Content-Type。JPEG 保持 JPEG；PNG 缩放时保留 alpha（JPEG 无 alpha 通道，传 `alpha=True` 会直接编码失败）。
- **补上该模块的直接测试**：`image_validation.py` 此前**零直接测试**——正因如此，2000 万上限误伤正常照片时没有任何测试拦得住。新增 `tests/unit/test_image_validation.py` 32 项：各格式头部识别、上限边界、三类报错措辞互不相同、`page.rect` 缩放回归、alpha 保留、格式转换、以及「小图原样返回不重编码」。
- **未做**：前端仍只预检 20MB 文件体积，未预检像素——归一化后大图不再失败，预检像素只会让正常照片在客户端被提前拦下，反而更糟。
- 验证：全量 **3,572 通过**；端到端 HTTP 上传实测 200（此前必然 400），落盘 2048×1366、预览 Content-Type 与内容均一致；Ruff、mypy（192 源文件）、浏览器回归 9 项通过。协议版本 3.24（不变）；产品版本 3.40.1→**3.40.2**；数据版本不变。

## v3.40.1 (2026-09-16) — 谁是卧底 Web 状态恢复与观战交互优化（合并 0916-beta）

合并 `0916-beta` 分支并核验收口。beta 侧聚焦「对局中断后能否接着看、接着玩」：新增对局状态查询与断点恢复接口、配置默认值与未完成对局列表接口，手动步进加相位守卫，前端补历史检索、轮次手风琴与总结轮询。

- **对局状态查询** `/api/game/<id>`：返回 `phase` / `round_no` / `replay_ready` / `sequence` / `auto_advance`。刷新页面后据此恢复观战，不再只能重开一局。
- **断点恢复** `/api/game/<id>/resume`：读 `checkpoint.json` 重建 `GameSession` 继续跑（已完成返回 400、无断点返回 404、并发槽位不足返回 429）。`undercover.py` 新增 `round_waiting` 事件，与 `web_server` 的相位映射、前端「等待继续」三处对齐。
- **手动步进加相位守卫**：仅 `waiting` 态可推进，已判胜负或达轮次上限时返回 409。此前重复或过期的推进请求会被静默吞掉。
- **其余接口**：`/api/games/incomplete`（有断点无复盘的对局）、`/api/config/defaults`（裁判默认模型 + 多模态玩家列表）；错误响应统一带 `code` / `retryable`。
- **前端**：玩家 checkbox 选择布局、历史对局按模型/ID/种子搜索与结果筛选、轮次手风琴展开状态保持、总结区 5 秒轮询（区分生成中/已完成/失败/未启用）、上传区键盘可操作与小屏单列布局。
- **新增浏览器回归** `tests/browser/undercover_assertions.js`（真实 DOM，不调付费模型；用法见同目录 README）。本版用它验证了合并结果。
- **冲突解决是取并集，不是二选一**：两侧都大幅改写了 `web_server.py` 与 `undercover_web.html`（main +153/+347，beta +50/+323），逐处核对后保留双方全部能力。核验手法：比对「worktree 相对每一侧删了哪些行」并提取函数集合做包含关系检查，比通读 diff 更能定位静默丢失。
- **修融合过程中产生的缺陷**：`playerRowHtml` 定义在融合时丢失而调用点保留（玩家行添加即 `ReferenceError`）。该函数在任一侧都不缺，是合并新造的错误——只看「冲突标记是否清干净」发现不了。
- **统一玩家编号**：base 无编号，两侧各自独立添加——main 用 `{n}号`（`player_number` 全局固定，淘汰后不漂移），beta 用 `P{i+1}`（位置号，淘汰后漂移）。合并后以 main 约定为准，筛选下拉框与浏览器断言随之对齐；还原 beta 在玩家条上新增的 `title` 悬停提示。
- **修 4 个既有失败用例**（合并前 main 上即红，非本分支引入）：`bb28f1e` 引入裁判增量校验后，夹具把所有 `generate_as` 调用一律记为 `vote`，裁判调用被误分类、并因无候选清单标记而 `IndexError`；`_DESCRIBE_VARS` 另缺 `player_number` 与 `incremental_requirement` 两个变量（`format()` 只报第一个，逐个补齐才测得全）。修法：按「只能投给以下候选之一：」标记区分 vote / referee 相位，纯测试侧改动，生产逻辑未动。
- **未做**：`docs/undercover-web-ui.md` 已记录的两项限制原样保留——不提供历史文件删除按钮（JSON 可导出备份）、历史列表在浏览器内筛选而非服务端分页。
- 验证：全量 **3,540 通过**；浏览器回归 **9 项 PASS**；Ruff、mypy（192 源文件）、AST 安全扫描、JS 语法校验通过。协议版本 3.24（不变）；产品版本 3.40.0→**3.40.1**；数据版本不变。

## v3.40.0 (2026-09-16) — 数据一致性、检索可信度与本地 Web 安全加固

本版系统治理审查发现的 P0～P2 风险：封闭游戏上传与复盘路径边界；增量构建改用完整源快照并加入乐观并发控制；向量索引统一读写锁、校验模型/维度/批次并拒绝陈旧写者；语义命中补齐原文引用后按对称 RRF 融合；LLM 缓存纳入生成参数和无凭证配置指纹；游戏加入协作取消、并发配额、有界广播事件日志、断线续传、严格请求模型、请求/图片资源限制和任务面板埋点。新增本地检索黄金集评测与关键模块覆盖率门禁，防回归覆盖目录穿越、符号链接、图片伪装、连续增删、并发发布、Embedding 缺项、模型切换、广播重连和取消后的模型调用停止。协议版本与数据版本不变。

验证：全量 **3,538 通过**，总覆盖率 **69.63%**；Ruff、mypy（192 源文件）、AST 安全扫描和关键模块覆盖率门禁通过。Web 88.1%、复盘 82.8%、向量 87.2%、缓存 81.3%。产品版本 3.39.2 → **3.40.0**；协议版本 3.24、配置 Schema 保持不变。

发布制品：wheel 与 SPDX SBOM 均生成成功，产品版本均为 3.40.0。环境限制：本机共享 Python 环境的 `pip-audit` 未通过，已安装的 requests 2.32.5、pytest 9.0.2、setuptools 82.0.1 等低于项目声明下界，另含其他项目依赖；本次未修改共享环境。生产部署前需在隔离环境按项目依赖和约束安装并重新审计。

## v3.39.2 (2026-09-16) — sync-memory frontmatter 定界加固：修一处静默截断

本版只改 `scripts/sync_memory.py` 与其单元测试，无功能变更。修的是「无失败信号」家族里的又一处：**CC 记忆文件的 frontmatter 里出现三连字符字面量时，该条记忆永远同步不到 Iris，而同步照跑、退出码 0**。

- **根因在定界方式**：`_parse_frontmatter` 与 `_extract_body` 用 `text.split("---", 2)` 切 frontmatter。字段值里一旦出现三连字符（典型是在 description 里举例 YAML 分隔符），它就被当成闭分隔符——frontmatter 从该处截断，其后的 `type` 等字段全部跌出解析范围，`type` 解析为空串，`_classify` 判为「无 type」而跳过同步。全程无报错、无日志。
- **这个洞已真实发生两次**：`wiki-lint-fix-bug.md` 首次踩坑留下 6 行残骸（截断尾部 + 有人试图补 `metadata: type:` 却补在了字面层的正文里）；本次记忆同步核验时同类写法再次复现，是靠比对 `_parse_frontmatter` 的实际返回值才发现的——只跑 `sync-memory` 看输出看不出任何异常。
- **修法**：新增 `_FRONTMATTER_RE`（`\A---[ \t]*\n(.*?)^---[ \t]*$`，DOTALL|MULTILINE）与 `_split_frontmatter()`，闭分隔符须**独立成行**才算数；`_parse_frontmatter` / `_extract_body` 统一走它。无 frontmatter 返回 `None`、空 frontmatter 返回空串，调用方据此区分二者（保持既有语义）。
- **顺带修正两处更早的误判**：`---xyz` 这种以三连字符开头但整行不是分隔符的行，旧实现会误当结束符；缩进的 `  ---`（YAML 块标量里的内容）旧实现也可能误判。
- **行为契约零变化**：既有 90 项测试全通过——`_extract_body` 仍保留闭分隔符后的换行，正文中的三连字符原样保留（`split(..., 2)` 本来也只切前两处）。
- **8 项防回归测试锁定的是「旧实现确实失败」的行为**：另用反证脚本以同一输入跑旧逻辑，`type` 得空串（静默不同步），新实现得 `project`。只断言「新实现正确」不够——那种断言在旧实现下也可能假通过。
- **顺带清理 6 个死代码常量**（`_METADATA_BLOCK_RE` / `_DESCRIPTION_RE` / `_TYPE_RE` / `_NAME_RE` / `_SYNC_TO_IRIS_RE` / `_IRIS_TARGET_RE`，各只在定义处出现；实际解析走 `_extract_yaml_str`）。
- 验证：该文件 **98 通过**（90 原有 + 8 新增）；全量 **3,502 通过**；`ruff` / `mypy` 通过；端到端 `sync-memory` 扫描 56 文件、跳过 45、无变更（与改动前一致）。协议版本 3.24（不变）；产品版本 3.39.1→**3.39.2**；数据版本不变。

## v3.39.1 (2026-09-15) — SBOM 产品版本改读源码树：修一处无失败信号的错报

按 `RELEASE_CHECKLIST` 补跑 v3.39.0 的发布门禁时，发现 `generate_sbom.py` 归档出的 SBOM 把 iris 声明成 **3.27.0**，而源码树是 3.39.0。本版只改该脚本与配套测试，无功能变更。

- **根因是「用安装状态代替源码事实」**：脚本用 `importlib.metadata.distributions()` 取全部包的版本，对第三方依赖是对的（`.dist-info` 由 pip 在安装时写入，与落盘代码一致），但对 iris 自身是错的——本机是 editable 安装，`.dist-info` 冻结在**上次重装那一刻**。改源码、升版本号、提交、推送都不会刷新它，`pip show iris` 实测停在 3.27.0（v3.27.0 是上次重装的版本）。
- **危害在于没有失败信号**：SBOM 照常生成、SPDX 结构合法、退出码 0，只是版本号是错的。它是供应链审计与漏洞追踪的输入，声明错版本意味着后续按 SBOM 排查会对错版本代码，而这个洞不会自己暴露——只有人工比对 `pyproject.toml` 才看得出。
- **修法**：新增 `read_product_version()` 从 `pyproject.toml` 读 `project.version`，iris 自身走这条路，第三方依赖仍走已安装元数据（各取其可信来源）。`build_sbom()` 接受可选 `pyproject` 入参便于测试注入。用 tomllib（3.11+ 标准库），维持脚本「只依赖标准库」的既有承诺。
- **读不到版本必须响亮失败**：`main()` 捕获 `OSError` / `TOMLDecodeError` / `ValueError` 后打印原因并返回 1，**不写出文件**。静默退回已安装元数据等于保留原 bug；发布制品宁可不生成，也不要生成一份说谎的。
- **测试注入而非改真文件来验证**：10 项测试的核心是 `test_iris_version_from_pyproject_not_stale_metadata`——monkeypatch 让已安装元数据谎报 3.27.0，断言 SBOM 仍写 pyproject 的版本。刻意让两个来源冲突，才守得住这个 bug；只断言「版本正确」在重装后会假通过。
- **顺带固定了 SPDXID 的既有形态**：`"-".join()` 是逐**字符**拼接，故 `iris-9.8.7` → `i-r-i-s---9---8---7`。形态怪但确定且唯一，如实写进断言，避免日后改版本来源时连带改了 ID 格式（那会让新旧 SBOM 无法按 ID 对比）。
- **未做**：`mypy` 对该脚本报 4 处 `PackageMetadata has no attribute "get"`，但**这 4 处在 HEAD 版本同样存在**（位置未变，仅行号位移），且门禁范围是 `mypy src/iris`（Makefile / CI / 发布清单三处一致），`scripts/` 从不在内。不在本版顺手改门禁外的既有报错。
- 验证：全量 **3,494 通过**（3,484 + 新增 10）；`ruff` 通过；人为制造陈旧元数据实测 SBOM 写入 3.39.0；缺 `pyproject.toml` 实测返回码 1 且不产出文件。协议版本 3.24（不变）；产品版本 3.39.0→**3.39.1**；数据版本不变。

## v3.39.0 (2026-09-15) — 谁是卧底 Web 界面：游戏实时观战与复盘存储

为「谁是卧底」多模型对抗游戏新增 Web 图形界面与完整复盘系统，支持实时观战、手动步进、历史对战存储与 LLM 自动总结。

- **Web 服务器（stdlib 无依赖）**：`iris undercover-game-web` 启动本地 HTTP 服务（默认 `127.0.0.1:7862`），基于 `ThreadingHTTPServer` 实现。
- **游戏设置界面**：选择参与模型、上传图片、配置游戏参数（卧底数、发言顺序、随机种子、运行模式）与裁判模型。前后端双重校验裁判模型不能与参与玩家重复。
- **实时观战视图**：通过 SSE 事件流接收游戏事件，分层展示思考卡（私有档案，🔒 标注）、描述卡、投票卡、裁判陈述。玩家色动态分配（HSL 色相均匀分布），淘汰状态实时同步。
- **手动步进模式**：游戏可选自动运行或手动步进，每轮结束后等待用户确认才进入下一轮，便于细致观察。
- **历史对战列表**：列表展示所有已完成对局，含日期、胜负、玩家数、卧底标注与总结状态，按时间倒序排列。
- **复盘详情视图**：并排对比两张游戏图片、展示游戏结果、裁判 LLM 自动生成的总结（包括转折点分析与各模型表现点评）、轮次展开查看完整对话与投票记录。支持切换显示/隐藏私有思考。
- **对局持久化与 LLM 总结**：每局完成后自动存储至 `data/games/<game_id>/`（含图片副本 + `replay.json` 完整记录 + 后台生成的 `summary.md`）。`replay.json` 包含全部私有思考字段，支持离线分析与导出。
- **事件系统（UndercoverGame 改动最小）**：`UndercoverGame.__init__` 新增 `on_event` / `advance_event` 可选参数；在 `game_start` / `round_start` / `player_speech` / `vote_cast` / `elimination` / `round_end` / `game_end` 七个关键节点推送事件。原有 CLI 命令不受影响（参数默认为 None，无操作），向后兼容。
- 防回归：全量 **3,484 通过**（新增 5 个文件无测试，旧有 109 个测试逐一验证仍通过）；协议版本 3.23→**3.24**（CLI 命令集 69→70，新增 `undercover-game-web`）；产品版本 3.38.1→**3.39.0**；数据版本不变。

## v3.38.2 (2026-09-15) — CI workflow action 升级至 v7：消除 Node.js 20 废弃告警

GitHub 持续告警 `Node.js 20 is deprecated`——`ci.yml` 里的 action 被强制跑在 Node 24 上。本次把 workflow 用到的四个 action 全部升到当前最新 major。仅改 CI，无产品/协议/数据变更。

- **`actions/checkout@v4` → `v7`**（2 处，test 与 macos-smoke）：无入参变化。v5 换 node24 运行时；v6 改为把凭证持久化到独立文件；v7 禁止 fork PR 在 `pull_request_target` / `workflow_run` 下被检出。本 workflow 用 `pull_request` 触发且仅声明 `contents: read`，三项均不受影响。
- **`actions/setup-python@v5` → `v7`**（2 处）：无入参变化。v7 删除了 `pip-install` 入参（我们未使用）；已核对我们用到的 `python-version` / `cache` / `cache-dependency-path` 在 v7 的 `action.yml` 中均存在。
- **`actions/upload-artifact@v4` → `v7`**：无入参变化。v7 新增 `archive: false` 直传单文件（该模式下 `name` 会被忽略），我们未启用；`name` / `path` 照常生效，SBOM 产物 `iris-sbom-<py>` 正常上传。
- **`codecov/codecov-action@v4` → `v7`（唯一有入参失效的一处）**：v5 起 `file` 已被删除、改名为 `files`。**旧参数名不会报错，只会被静默忽略**——表现是「CI 照样通过、覆盖率却不再上传」，没有任何失败信号，是一个不会自己暴露的洞。已改为 `files` 并把该差异写进 workflow 注释。`fail_ci_if_error` 在 v7 仍存在，保留。
- **方法**：不逐轮试探，而是先取各 action 的 `v*.0.0` 发布说明读破坏性变更，再逐个拉取目标 tag 的 `action.yml` 比对入参定义，最后才改。这正是「批量替换版本号」会踩空的地方。
- **未做**：未升 `download-artifact`（本 workflow 未使用）；未为 action 固定提交 SHA——仓库既有约定用 major 标签，保持一致。
- 验证：`yaml.safe_load` 解析通过；四个 action 入参逐一对照其 v7 `action.yml`；无 `@v1`–`@v6` 残留。PR #1 的真实 CI 运行 **四个 job 全绿**（macos-smoke 14s / Python 3.11 2m39s / 3.12 2m41s / 3.13 2m34s），且**告警数由 1 条降为 0 条**（上一 run 的 Node 20 告警消失）。协议版本 3.23（不变）；产品版本 3.38.1→**3.38.2**；数据版本不变。


## v3.38.1 (2026-09-15) — 依赖下界收紧：requests / pytest / soupsieve

v3.38.0 发布时按 `RELEASE_CHECKLIST` 执行 pip-audit，顺带核查了「声明的版本边界是否允许已知漏洞版本」，发现三处下界过松。本版只改依赖契约与版本号，无功能变更。

- **审计方法修正**：直接对 miniforge 共享环境跑 pip-audit 会报出 61 条命中（混入 conda / yt-dlp / 若干无关的个人项目），这个数字既不反映项目闭包也不可行动。改用两条判据：① 按 `pyproject.toml` 声明依赖筛出真正相关的命中；② 用 `pip install --dry-run --ignore-installed --report` 看**全新解析实际会拿到什么版本**——决定风险的是后者，前者只是本机环境的陈旧状态。
- **`requests>=2.31` → `>=2.33`**：2.32.5 命中 `PYSEC-2026-2275`（`extract_zipped_paths()` 使用可预测的临时文件名，本地攻击者可预置文件）。我们未直接调用该函数（通告亦注明「标准用法不受影响」），但下界不应允许已知漏洞版本。
- **`pytest>=7.0` → `>=9.0.3`**：9.0.2 命中 `PYSEC-2026-1845`（依赖可预测的 `/tmp/pytest-of-{user}` 目录名，可致本地 DoS 或提权）。dev-only 依赖，但同属「下界撒谎」。
- **`weekly` extra 补 `soupsieve>=2.8.4`**：`soupsieve` 是 `beautifulsoup4` 的解析引擎，而 bs4 自身对它的下界（`>=1.6.1`）过松——**抬 `beautifulsoup4` 挡不住它**。2.8.3 命中两项 High 通告：选择器 ReDoS（300 字节载荷即可挂起 3 秒以上）与逗号列表内存放大（500 KB 输入可致约 244 MB 分配，488× 放大），均修复于 2.8.4。这也是三处里唯一无法用「抬直接依赖」表达、必须显式补下界的一条。
- **刻意未收紧 `urllib3` / `idna`**：二者是 `requests` 的传递依赖，我们未直接 import。为其在 `dependencies` 里声明下界，等同于向包元数据谎报「直接依赖」，会误导安装方。全新解析实测拿到 `urllib3 2.7.0` / `idna 3.19`，均已修复（对应 PYSEC-2026-142/141、PYSEC-2026-215）。
- **收紧的判据是「下界不撒谎」而非「实际是否被触发」**：三处漏洞按我们的用法边界都够不到，但声明的最低可满足版本不应是已知漏洞版本——这与 v3.37.3 对 `setuptools` 64→83 的处理同一原则。
- 验证：`.[dev,weekly,graph,async]` 全新解析实测 `requests 2.34.2` / `urllib3 2.7.0` / `idna 3.19` / `pytest 9.1.1` / `soupsieve 2.9.2` / `setuptools 84.0.0`，无版本冲突。全量 **3,484 通过**；ruff、mypy（188 文件）不变。协议版本 3.23（不变）；产品版本 3.38.0→**3.38.1**；数据版本不变。

## v3.38.0 (2026-09-15) — 多模型对抗游戏「谁是卧底」：新增 games 模块与 LLM 精确模型调用

新增 `iris undercover-game`：把 `llm.json` 里的全部可用模型当作玩家，随机抽 1–2 名卧底看图片 B，其余平民看图片 A。本版同时为 LLM 层补上**按 `(role, model_id)` 精确定名调用**的能力，游戏只是它的第一个消费方。

- **游戏机制（与常见「谁是卧底」的关键差异：玩家不知道自己是谁）**：平民与卧底拿到的 prompt **逐字相同**，卧底看不到任何身份标记，只能从他人公开发言里推断自己是不是少数派。普通实现里「卧底被告知自己是卧底」的做法在这里不可用。`test_describe_prompt_is_identical_for_spy_and_civilian` 守卫这一点。
- **每轮两阶段，串并行刻意区分**：① 顺序描述——发言顺序在开局随机确定、**整局不变**，但每轮起点顺延一位（`order_mode=rotate`，可切 `fixed`）；每人发言时都能看到本轮前面所有人的公开内容，这既是卧底校准措辞的前提，也是平民观察从众效应的前提。② 并行投票——描述全部公开后信息流已封闭，并行不损博弈价值（`max_vote_workers=8`）。起点在**完整基准序**上计算后再过滤死者，否则每淘汰一人全体相对位次都会漂移、轮转偏移量失去意义。
- **单轮产出分公私两面**：公开面 `description` / `response` 进入其他玩家 prompt；私有面 `observation_list` / `self_identity` / `self_confidence` / `self_reason` 只写复盘档案、**永不进他人 prompt**。私有面之所以必须私有：身份自评若公开，卧底要么自曝、要么就得对身份说谎，而「不可编造、不可否认实际看到的元素」是本游戏对描述侧的硬约束——两者会直接冲突。身份自评的判定标准写得刻意保守（「用词不同、详略不同、观察角度不同都不等于图片不同」，首位发言人必须填「不确定」，宁可填不确定）。
- **防「装死」成为严格优势策略**：调用失败（`api_error`）与格式不合规（`malformed`）使用**两个不同占位符**，且前者不进比对块、后者必须留在比对块里。若格式不合规也被剔除，沉默者就永远不会是「最与众不同的那个」，卧底只要拒绝输出即可免疫投票。`_render_prior_speeches` 排除 `api_error` 发言者、保留 `malformed`，两项各有测试守卫。
- **位次偏差可诊断**：投票 prompt 显式声明「发言位次本身不是判据，本轮靠前发言者掌握信息更少、描述天然更独特，这是结构性的」。`_eliminated_positions()` 逐轮记录淘汰者的发言位次与身份并写入日志，位次淘汰占比若显著高于 1/N 即说明该约束未生效——省去每轮人工手算。
- **终止条件与诚实记账**：卧底全出局 → 平民胜；场上卧底人数 ≥ 平民 → 卧底胜。`max_rounds` 默认 `max(人数×2, 4)` 强制封顶——全员弃权（所有调用失败或被熔断）时无人淘汰、存活集合不变，会真实死循环。未分胜负记为 `stalemate` 并在 `errors` 里留明细，不谎报一方获胜。
- **结果 JSON 向后兼容**：`GameResult.to_dict()` 前 8 个键的键名与顺序与 v1 完全一致（旧复盘脚本零改动可用），v2 键追加在末尾（`schema_version=2`）；`spy_key` 保留为「首个卧底」的兼容别名，双卧底场景请用 `spy_keys`。
- **LLM 层新增精确模型调用（本版能力内核）**：`LLMService.generate_as()` / `generate_multimodal_as()` → `EnvironmentConfiguredLLMProvider.generate_as()` / `generate_multimodal_as()`，底层新增 `ModelManager.get_model_config(role, model_id)`。
  - **动机**：既有 `force_model` 走 `ModelManager.find_model_by_name()`，按 `model` 字段做**字符串匹配**；当同一 `model` 字段被多个 `model_id` 复用时（`base_model` 下 `deepseek-flash-zz` 与 `deepseek-flash` 的 `model` 字段都是 `"deepseek-flash"`）会误中字典顺序里排在前面的那个。游戏要求「每个玩家必须是它自己，不能被路由静默替换成别的模型」，字符串匹配不满足该要求，故改为按 `(role, model_id)` 二元键精确查找，不存在歧义。
  - **精确调用不做降级**：失败直接抛 `LLMProviderError`。降级语义在这里是反的——把玩家悄悄换成别的模型会破坏对抗本身。熔断键相应取 `role/model_id`（含斜杠，与路由路径的模型键不冲突）；用量统计 `matched_rule="exact_model"`，可与其他路由来源区分。
  - 多模态路径复用既有 `_call_openai_compatible_multimodal` / `_call_anthropic_multimodal`，并校验 `multimodal` 配置项，非多模态模型直接拒绝而非静默退化为纯文本。
- **刻意未做**：不让玩家知晓身份（会退化成普通卧底游戏，丧失「自我推断」这一核心）；不把身份自评暴露给投票阶段（同上，且会引入身份谎报）；不覆盖 `max_tokens`、交给模型自身配置（推理型模型需在预算内先跑完思维链，硬编码小值会 `finish_reason=length` 致正文为空——v3.37.3 刚修过同类问题）。
- 防回归：新增 122 项测试——游戏运行期 `tests/test_games_undercover.py`（46：投票解析与歧义取最长键、投票行优先于正文、逐项兜底、平票重投、淘汰判定）；游戏纯逻辑 `tests/unit/test_games_undercover_pure.py`（63：身份/置信度/观察清单解析、发言分段与回退、私有面不外泄、prompt 契约 12 项——含「描述 prompt 对卧底与平民逐字相同」「禁止编造/否认/联络」「借用共享词须在己方图中成立」「私有段格式上先于公开段」「投票 prompt 不暴露身份自评」「双卧底胜负条件」）；LLM 精确调用 13 项（`test_provider_fallback.py` 9：精确命中、缺模型报错、失败不降级、非多模态拒绝、`get_model_config` 精确匹配与同名不冲突；`test_llm_service.py` 4：透传与异常传播）。
- 验证：全量 **3,484 通过**（本版基线实测 3,362，+122 与之完全吻合）；ruff 零告警、mypy 严格模式 188 文件零错误、覆盖率 **68.79%**（门禁 65）。协议版本 3.22→**3.23**（CLI 命令集 68→69）；产品版本 3.37.6→**3.38.0**；数据版本不变。

> 勘误：v3.37.5 / v3.37.6 两版记录的「全量 3,388 通过」有误，实测该基线收集数为 **3,362**。历史条目保留原样不改写，后续以实测值为准。

## v3.37.6 (2026-09-13) — 修复人物页「周报时间线」断档：检索同分兜底与文档定向取块

健康巡检发现 Wiki 人物页的「周报时间线」长期断供：174 个人物页中仅 27 页引用过成员周报，**2026-09 的 29 份周报在人物页 0 引用**（项目/领域页有 5 页引用）。页面 `updated` 停在 09-01/09-02，看起来"在自动更新"，实则最新材料从未进入页面。逐层复算定位到三个缺陷。

- **`_chunk_to_hit` 未传递 BM25 分（根因放大器）**：`score` 被硬编码为 `0.0`，真实分只写在 `explanation` 字符串里。新增 `score=` 关键字参数由调用方传入（`search()` 处传 `score=score`），向后兼容默认值保持 0.0。连带修好三处：① `_boost_hits_for_answerability` 不再在 0 分基线上做加法并重排——实测此前它把 BM25 相关性序**完全抹掉**，退化为按 `relative_path` 字母序（12.18 分的命中被排到第 3 位），影响 `ask` / 实时会议助手 / agent；② `_rrf_fuse` 的 `bm25_bonus` 从死代码（`max_lexical` 恒取默认值、`orig.score` 恒为 0）变为生效；③ `qa/service.py` 的证据块排序从"纯 bonus 排序"变回 BM25 主序 + bonus 微调。
- **同分兜底按路径升序 → 稳定返回最旧文档**：`search()` 排序键原为 `(-score, relative_path)`。人名类查询下同一人的各份周报 BM25 分完全并列，落到路径升序兜底，而周报路径 `07-成员周报/YYYYMM/YYYYMMDD-…` 的字典序即时间升序，于是 `top_k` 永远取该人**最旧的 N 份**。改为 `(-score, -_doc_date_ord(path), path, line_start)`：新增 `_doc_date_ord()`（`lru_cache`，解析文件名前缀 `YYYYMMDD`，含月份/日期范围校验，锚定 `^(\d{8})[-_]` 以免命中 `202609` 这类 6 位月份目录名）；无法解析返回 0，使无日期文档稳定排在同分组之后而**不会插队**。同步把 `line_start` 纳入排序键，使同分同文档的块顺序显式化。
- **新增「本人周报定向通道」（`LocalRetriever.latest_documents()`）**：仅靠排序救不了——实测两个事实：① 该人 55 份旧周报（w23~w30）chunk-1 同为 `17.890790795001976`，7 份新周报（w33~w37）同为 `17.79916229314712`，**w37 落在低档**，按日期降序也只能修同档内顺序；② 人名在周报**正文中出现 0 次**（w37 的 `chunk-4..8` 无该 token），那个 5.00 来自 `section_bonus`（文档标题含人名）而非 title_bonus，**词法检索在任何排序策略下都召回不到正文**。新方法改按文档身份（文件名后缀）定位，按 `(-_doc_date_ord, path)` 取最新 `doc_limit` 份，每份经 `_pick_representative_chunks()` 取**最长正文块**（`_is_frontmatter_chunk()` 剔除 YAML 头，全为前言时放宽回退，对齐 `evaluation/_source_locator.py` 的 `skip_frontmatter` 实践）；无匹配返回 `[]` 由调用方静默降级。`WikiGenerator._collect_evidence()` 在 `page_type == "person"` 时把该通道结果优先占证据槽，`_format_evidence` 与 `_build_source_fingerprint` 改为消费**同一份**列表（沿用既有 `_EVIDENCE_LIMIT = 8` 不变量）；project/domain 页零行为变化。
- **刻意未做**（各附实测理由）：不在打分层清零 frontmatter 块的 BM25——清零后它仍有 `title(5.0)+section(5.0)=10.0`，照样压过正文的 5.0，压制不解除且完全不改送给 LLM 的文本；不在 `search()` 内排除 frontmatter 块——会改变 QA 候选集，且对"只匹配 frontmatter 的查询"（查邮箱、查 `week: w37`）静默返回空；不引入全局「每文档最多 K 个 chunk」——会误伤合理地需要同一密集文档多块的 project/domain 页；不做分数分桶——会改变 `EnhancedRetriever` 的候选**成员**边界而波及 QA/analysis。不改 `ChunkRecord` 结构、不重建索引（日期从 `relative_path` 派生，SQLite 与 JSON 两条加载路径均有该字段）。
- **已知限制**：`is_wiki_stale()` 只检查**已在 `source_fingerprint` 里**的文档是否变化，新增周报永不在指纹里 → `update_all_pages`（daily-start 路径）仍会判"指纹新鲜"跳过人物页。本版修复经 `wiki-update --title <姓名>` 生效；daily-start 自动推进需后续单独补丁。
- 防回归：新增 21 项测试——`_doc_date_ord`（4：前缀解析 / 6 位目录名不算日期 / 非法月日 / 无日期）、`_pick_representative_chunks`（4：跳过 frontmatter / 最长正文胜过较短前言 / 全前言时放宽 / 配额）、`search()` 同分兜底（4：同分取新文档 / 无日期不插队 / 分数优先于日期 / 同日期回落路径）、`latest_documents`（4：日期降序 / 取正文块而非前言 / 后缀精确匹配 / 无匹配返回空）、`_collect_evidence`（5：周报块优先占槽 / project 不调通道 / 上限截断 / 后缀用页面标题 / 空通道静默降级）；另含前序提交的 `_chunk_to_hit` 分数传递与 boost 不覆写 BM25 序的 3 项回归。
- 验证：端到端对 `人物-卞凯` 跑定向更新，「周报时间线」新增 W34/W35/W36/W37 四行**均含实质内容**（如"干冰视频切分 3,869 个，切片准确率 95.89%"），`07-成员周报/202609/` 引用数 0→5，`source_fingerprint` 纳入 w34~w37；修复前同样操作只能产出"本周报邮件收录，具体内容未提取"。全量 **3,388 通过**；ruff、mypy 通过（仓库内新增改动文件零告警）。协议版本 3.22（不变）；产品版本 3.37.5→**3.37.6**。

## v3.37.5 (2026-09-13) — 统一 orphans() 双路径语义

裁决并解决 v3.37.4 记录的已知问题：`_GraphEngine.orphans()` 在 networkx 与纯 Python 回退两条分支下语义不一致，导致同一份代码在装 / 不装 networkx 时给出不同结果。

- **语义裁决**：统一为「`all_node_ids` 中没有任何入链的节点」，**含完全无边、不在图内的节点**。依据是调用方 `WikiGraph.find_orphans()` 传入的是全部 Wiki 页面 id——无边页面恰恰是最该被发现的孤立页；networkx 分支原先额外要求「节点在图内」，会漏掉它们。
- **实现**：networkx 分支由 `n in in_degrees and in_degrees[n] == 0` 改为 `in_degrees.get(n, 0) == 0`；回退分支改由新增的 `_in_links` 集合判定入链端点（`target` 恒计入；wikilink 双向，故 `source` 亦计入）。**未改动 `_adjacency`**——它同时服务 `neighbors` / `bridges` / `degree_stats`，直接改会连带波及这三者；`_in_links` 专供 `orphans`，切口最小。
- **行为变化**：`graph-query --op orphans` 现在会额外报出「完全无边」的页面（此前被静默漏掉）。该命令为只读诊断，无下游副作用。
- **防回归**：新增 `TestOrphansPathParity`（4 项，覆盖 LLM 单向 / wikilink 双向 / 空图在两条路径下的等价性）；修正 `test_empty_graph_returns_empty`——它编码的是旧语义，已更名为 `test_empty_graph_all_nodes_orphan` 并更新期望。全部已在修复前代码上验证会失败。
- 验证：两条路径在 5 个场景（LLM 单向 / wikilink 双向 / 混合 / 空图 / 全链 wikilink）结果完全一致；全量 **3,338 通过**；ruff 通过。协议版本 3.22（不变）；产品版本 3.37.4→**3.37.5**。

## v3.37.4 (2026-09-13) — CI 门禁恢复：Python 3.11 兼容、依赖补全与测试收口

CI 自 v3.36.0（2026-09-10）起每次推送均失败，四个 job 各有不同根因。本次逐层定位并全部修复，CI 恢复全绿（Python 3.11 / 3.12 / 3.13 + macOS smoke）。

- **Python 3.11 兼容**：`assistant/models.py` 的 `TopicRecord` / `SpeakerRecord` 改用 `typing_extensions.TypedDict`。pydantic 在 `Python < 3.12` 上拒收 `typing.TypedDict`（`_SUPPORTS_TYPEDDICT = sys.version_info >= (3, 12)`），而二者被用作 `MeetingState` 的字段类型（`topics: List[TopicRecord]`），导致 3.11 下模型构建直接抛 `PydanticUserError`。项目声明 `requires-python = ">=3.11"`、CI 矩阵含 3.11，属真实缺陷。已用「强制 `_SUPPORTS_TYPEDDICT = False`」在 3.13 上模拟 3.11 并验证模型可正常构建。
- **运行依赖补全**：`pyproject.toml` 显式声明此前仅靠传递引入或完全缺失的依赖——
  - `requests`：`llm/benchmark`、`trello`、`feishu` 直接 import，缺失导致 `macos-smoke` 的 `iris --help` 报 `ModuleNotFoundError`。
  - `typing_extensions`：上述 TypedDict 的来源。
  - `setuptools`（`[dev]`）：CI 的 `pip wheel . --no-build-isolation` 需当前环境已装构建后端；Python 3.12+ 不再随解释器预装，缺失导致 `BackendUnavailable`。
- **示例配置同步**：`config/llm.json.example` 追平模型矩阵（base 4→8、adv 7→10），并为 Anthropic 协议模型补上内联 `provider` / `api_base_url`。`resolve_channels` 按通道单值解析且 `setdefault` 不覆盖，纯通道引用无法表达同一通道下的两种协议端点——此前照抄示例的用户会把 Claude 模型发往 openai 协议端点。域名使用占位符，脱敏断言校验通过。
- **mypy 严格 stub 兼容**：`llm/benchmark.py` 消除 4 处类型错误——`_sse_events` 对 `iter_lines` 结果显式归一化（`decode_unicode=True` 运行期返回 `str`，但 requests 的类型标注固定为 `bytes`，严格 stub 下 `startswith("data:")` 报 `arg-type`），两处 `requests.post(json=...)` 的 payload 标注为 `Dict[str, Any]`（字面量推断的 `dict[str, object]` 无法匹配 `JsonType` 形参）。归一化后 str / bytes 两种输入解析结果一致，已做功能验证。
- **依赖漏洞**：`setuptools` 下界由 64 提到 **83**——79.0.1 命中 `PYSEC-2026-3447`，被 `pip-audit` 门禁拦截。
- **测试依赖收口**：`[dev]` extras 补入四项此前仅存在于本地环境、未声明的依赖——
  - `networkx`：CI 只装 `.[dev]`（不含 `graph` extra）时走纯 Python 回退分支，而 `tests/unit/test_graph_engine.py` 断言的是 networkx 分支语义，`test_zero_indegree_node_is_orphan` 因此失败。
  - `pyahocorasick`：assistant 校正引擎的 Aho-Corasick 自动机虽在源码中延迟导入、`asr` extra 中声明，但 `tests/unit/test_meeting_assistant_corrector.py` 等明确要求使用**真实**自动机（非 mock），缺失时 `test_meeting_assistant_{corrector 17, live 22, e2e 5}` 共 44 项失败。该包为纯编译扩展、有预编译 wheel、无系统依赖。
  - `pytest-asyncio`：`tests/test_async_http.py` 使用 `@pytest.mark.asyncio` + `async def`，缺失时报「async def functions are not natively supported」，且 `asyncio` marker 未注册（`markers` 仅注册了 `unit` / `integration`）。已用 `pytest -p no:asyncio` 精确复现。
  - `sounddevice` **未纳入**：该依赖属可选（源码 `_audio.py` 为函数内延迟导入，剪贴板模式不需要），改为让 `test_meeting_assistant_audio.py` 主动向 `sys.modules` 注入桩模块，使测试无须真实包即可运行，避免在 CI 引入 PortAudio 系统依赖。已用「屏蔽真实模块」的方式验证两种环境均通过。
- **排查方法**：不再逐轮 CI 试探，而是用 `PYTHONPATH` 注入会抛 `ImportError` 的假模块，在本地复现 CI 的 `.[dev]` 最小环境，一次性取得完整失败面再统一修复；另核对了全部 pytest 插件与 marker 使用，确认无其他未声明依赖（`pytest-benchmark` 虽本地存在但测试未使用）。
- **已知问题**：`_GraphEngine.orphans()` 的两条实现分支语义不一致（networkx 分支要求节点在图内，回退分支不要求），已在 [v3.37.5](#v3375-2026-09-13--统一-orphans-双路径语义) 裁决并统一。
- 验证：CI 四个 job 全绿（Python 3.11 / 3.12 / 3.13 + macOS smoke），涵盖 ruff、安全静态扫描、pip-audit、mypy、单元测试、集成测试与覆盖率门禁；本地全量 **3,334 通过**。协议版本 3.22（不变）；产品版本 3.37.3→**3.37.4**。

## v3.37.3 (2026-09-11) — 修复模型 max_tokens 被调用方硬编码静默覆盖

修复 `complex_input` 与 `feishu/image_analyzer` 两处调用方硬编码 `max_tokens`、导致 `llm.json` 中模型配置被静默覆盖的问题。

- **根因**：`service.generate_multimodal` 的取值逻辑为「显式传参优先于模型配置」（`max_tokens if max_tokens is not None else cfg.get("max_tokens")`），而 Stage 2 的图片 / PDF / 视频三个入口均硬编码 `max_tokens=4096`、`feishu/image_analyzer._call_llm` 硬编码 `max_tokens=300`，使各模型在 `llm.json` 中配置的输出上限完全失效。
- **症状**：截断静默发生——API 不报错、`finish_reason=length` 亦不抛异常，仅表现为输出内容缺失。用量库中 `claude-fable-5` 的多模态调用 11 次有 10 次输出恰好等于 4096（中位数即天花板），构成该缺陷的特征指纹。
- **修复**：移除 `complex_input/pipeline.py` 三处、`feishu/image_analyzer.py` 一处硬编码，输出上限统一交由模型配置决定；两处均补充防回归注释，说明「显式传参会静默覆盖配置」。
- **防回归**：新增 4 个测试（`tests/integration/test_complex_input_pipeline.py` 3 个 + `tests/unit/test_image_analyzer.py` 1 个），锁定 `generate_multimodal` 不被显式传入 `max_tokens`；4 个测试均已在修复前代码上验证会失败、修复后通过。
- **影响范围**：图片 / PDF / 视频三阶段流水线与飞书消息图片分析；修复后 `llm.json` 的 `max_tokens` 在这些链路上真正生效。
- 验证：移除 `complex_input/pipeline.py` 三处与 `feishu/image_analyzer.py` 一处硬编码；新增 4 个防回归测试，均已验证在修复前代码上失败、修复后通过。协议版本 3.22（不变）；产品版本 3.37.2→**3.37.3**。

> 注：本版修复过程中暴露的 CI 门禁问题（Python 3.11 兼容、依赖补全、测试收口等）独立记为 [v3.37.4](#v3374-2026-09-13--ci-门禁恢复python-311-兼容依赖补全与测试收口)。

## v3.37.2 (2026-09-11) — ASR-corrector 启动信息增强

ASR 实时校正引擎启动时增加 LLM 模型配置信息展示，便于用户确认实际使用的模型和参数。

- **启动信息增强**：`_print_startup_banner` 新增 LLM 模型配置行，显示强制指定的模型名（`deepseek-flash`）、temperature、max_tokens 和 timeout，明确「强制指定，跳过路由」状态。
- **用户体验优化**：启动时即可通过终端输出确认 ASR 校正使用的实际模型，无需查看代码或日志文件；与 v3.37.1 的代码层强制指定模型配合，形成完整的可见性保障。
- 验证：修改仅涉及 `corrector.py` 一个文件（+3 行），启动信息格式清晰；协议版本 3.22（不变）；产品版本 3.37.1→**3.37.2**。

## v3.37.1 (2026-09-11) — ASR-corrector 强制使用 deepseek-flash 模型

ASR 实时校正引擎模型调用策略优化：跳过路由规则，强制使用 DeepSeek 官方 deepseek-flash 模型，提升实时场景响应速度和稳定性。

- **模型强制指定**：`AsrCorrector._invoke_llm` 新增 `force_model="deepseek-flash"` 参数，跳过 `asr_correction_go_base` 路由规则，直接调用 deepseek 官方 flash 模型（channel=deepseek），不再走 `claude-sonnet-5-zz` 优先的降级链。
- **参数显式化**：将硬编码的 `temperature=0.1` 和 `max_tokens=512` 提取为实例属性 `_llm_temperature` / `_llm_max_tokens`，便于后续调整和测试注入。
- **影响范围**：仅影响 ASR-corrector 的 LLM 校正路径；其他模块（wiki/qa/analysis 等）仍正常走路由规则和降级链；`force_model` 无降级保护，失败直接降级为纯词典替换结果。
- **技术背景**：实时校正场景对延迟敏感（默认 8000ms 总超时），deepseek-flash 官方直连比 zz_tokenhub 中转的 claude 模型响应更稳定；使用 `force_model` 避免路由规则变更影响 ASR 专用模型选择。
- 验证：修改仅涉及 `corrector.py` 一个文件（+10 -4 行），逻辑等价但模型调用路径明确化；协议版本 3.22（不变）；产品版本 3.37.0→**3.37.1**。

## v3.37.0 (2026-09-11) — 模型矩阵升级（Claude 双默认）+ 路由规则扩充

`config/llm.json.example` 追平本机演进后的模型矩阵：base/adv 双默认切换为 Claude，模型规模 4 → 11，全矩阵统一多模态；路由规则 8 → 12 条。

- **base_model 默认切换**：`deepseek-v4-flash-zz` → `claude-sonnet-5-zz`（Claude Sonnet 5，`provider: anthropic`，走 zz_tokenhub `/anthropic` 接口）；降级链由 2 级补全为 4 级：`claude-sonnet-5-zz`(110) → `qwen3.8-flash-zz`(105) → `deepseek-flash-zz`(100) → `deepseek-flash`(95)。
- **adv_model 默认切换**：`qwen3.8-max-zz` → `claude-fable-5-zz`（Claude Fable 5，同为 Anthropic 协议）；降级链由 2 级扩至 7 级：`claude-fable-5-zz`(120) → `qwen3.8-max-zz`(110) → `qwen3.7-plus-zz`(75) → `qwen3.6-plus-zz`(70) → `qwen3.8-flash-bl`(55) → `qwen3.7-plus-bl`(50) → `gpt-5.6-sol-zz`(35)。
- **模型矩阵全量多模态**：新增 9 个模型块（base 3 + adv 6）、移除 3 个旧块（`deepseek-v4-flash-zz` / `deepseek-v4-flash` / `deepseek-v4-flash-vision-exp`），`deepseek-v4-flash` → `deepseek-flash` 为迁移；模型命名统一去掉 `v4` 版本段，全部模型 `multimodal: true`，纯文本模型退役。
- **兜底模型定位**：`gpt-5.6-sol-zz` 虽为高能力模型，因实测连接易读超时（单次 56s+），以 `priority: 35` 直接置于 adv 末位兜底，并在 notes 标注「勿作默认」。
- **路由规则 8 → 12 条**：新增 `weekly_report_extract_go_adv`(p6，`use_case: weekly_report_extraction` 走增强模型)，以及 ASR 三类 `asr_correction_go_base`(p50) / `asr_misreading_go_base`(p51) / `asr_hotword_go_base`(p52)，把实时校正、误识别批量生成、热词提取固定到基础模型，避免占用增强模型配额。
- **脚本模型更新**：`scripts/refresh_meeting_minutes.py` 历史纪要翻新模型 `deepseek-v4-pro` → `deepseek-flash-zz`，限流注释同步去掉模型名。
- **文档同步**：README 模型配置表与版本历史、`CLAUDE.md` 版本体系与技术栈、`docs/ZZ_TOKENHUB_CONFIG.md` 模型清单（含优先级与降级链说明）全部对齐新矩阵。
- **停用模型归档**：4 个已停用模型块（base：`qwen3.7-max-zz`；adv：`gpt-5.6-luna-zz` / `glm5.3-zz` / `glm5.3-flash-zz`）移入 `config/llm.models-archive.json` 备查复用。
- 验证：pytest 3,330 passed；Ruff 全部通过。
- **版本层**：产品版本 `3.36.0` → `3.37.0`；协议版本 `3.22` 不变（CLI 命令集未变）；app 数据版本 `3.7` 与 llm 配置版本 `3.6` 不变（Schema 未变）。

## v3.36.0 (2026-09-10) — Anthropic 多模态集成 + 三阶段工程优化

合并 v3.34.3（Anthropic 多模态 API）与 v3.35.0（SSRF 防护 + Keychain 原生写入 + CI 安全门禁）。

- **LLM 多协议支持**：`generate_multimodal` 新增 Anthropic 分支，自动转换 OpenAI 格式 → Anthropic Messages API 格式（`image_url` → `image.source.base64`）；新增 `_call_anthropic_multimodal` 方法（120 行）；新增 `test_anthropic_multimodal.py`（4 用例）；提供 `docs/ANTHROPIC_SETUP.md` 配置指南和 `scripts/verify_anthropic_support.py` 验证脚本。

## v3.35.0 (2026-09-10) — 三阶段工程优化

- **输入安全**：飞书图片下载增加 SSRF 防护、大小/MIME/重定向校验，并统一走写入守卫与原子写。
- **敏感信息**：任务面板命令摘要脱敏；macOS Keychain 写入增加 Security.framework 原生路径，避免密钥进入子进程参数。
- **可靠性**：ProcessRegistry 注册加锁并修复 PID 文件竞态；FileLock 锁文件权限收紧；配置加载异常边界收窄。
- **质量门禁**：开启 `mypy check_untyped_defs`，新增关键模块覆盖率门禁、AST 安全扫描和 SPDX SBOM 生成；CI 分层测试改为最终合并覆盖率后再判定阈值。
- **测试稳定性**：任务面板与会议助理测试显式隔离 `ps`、FunASR 等宿主/可选依赖边界，不再触发真实模型加载或受沙箱权限影响。
- **验证**：pytest 3,326 passed；Ruff、严格 mypy、AST 安全扫描和 SPDX SBOM 生成通过。协议版本 3.22（不变）；app 配置版本 3.7（不变）；产品版本 3.34.2→**3.35.0**。

## v3.34.3 (2026-09-09)

**LLM 多协议支持 — Anthropic 多模态 API 集成**（1 文件 / +120 行核心实现；测试 +170 行；文档 +2）。LLMService 扩展支持 Anthropic Messages API，包括纯文本和多模态（文本+图片）能力，与现有 OpenAI 兼容模型共享统一接口和降级链。

- **协议扩展**：`generate_multimodal` 新增 Anthropic 分支，根据 provider 类型自动分发到对应协议实现（OpenAI 兼容 / Anthropic）。新增 `_call_anthropic_multimodal` 方法（120 行），实现 Anthropic 多模态 API 调用与格式转换。
- **格式转换**：自动将 OpenAI 格式的 `content_parts` 转换为 Anthropic 格式（`image_url` → `image.source.base64`），解析 data URI 提取 `media_type` 和 `base64_data`，对不支持的图片格式（HTTP URL）和格式错误的 data URI 抛出明确错误。
- **完整测试**：新增 `test_anthropic_multimodal.py`（4 个测试用例，覆盖格式转换验证、纯文本处理、错误处理）；全量测试 42 项全部通过（LLMService 19 + Provider fallback 19 + Anthropic 4）。
- **配置与文档**：新增 `docs/ANTHROPIC_SETUP.md`（配置指南，环境变量/llm.json/使用示例/FAQ）和 `docs/ANTHROPIC_IMPLEMENTATION.md`（实现细节总结）；提供 `scripts/verify_anthropic_support.py` 验证脚本。
- **功能支持**：✅ Anthropic Messages API（纯文本）、✅ 多模态 API（base64 图片）、✅ 混合降级链、✅ Token 统计、✅ 响应缓存、✅ 熔断器；⚠️ 图片仅支持 base64 data URI（Anthropic API 限制）。
- 验证：pytest 3,321 passed（+4 新增 Anthropic 测试）；Ruff E/F/W 检查通过（E501 未启用）；模块导入验证通过。协议版本 3.22（不变）；app 配置版本 3.7（不变）；产品版本 3.34.2→**3.34.3**。

## v3.34.2 (2026-09-09)

**P1/P2 优化 — 复杂度重构 + 异常处理文档化**（5 文件 / +150 -200；文档 +2）。代码审查发现 3 个高复杂度函数（19/19/17）和异常处理边界不明确，按优化计划完成复杂度重构与文档完善。

- **复杂度重构**：重构 3 个最高复杂度函数，提取 12 个可复用辅助函数。`handle_asr_corrector` (复杂度 19 → 7 阶段流水线，142 行 → 60 行)；`fix_wiki` (复杂度 19 → 5 个子修复函数)；`_score_chunk` (复杂度 17 → 3 阶段：权重调整 + 标题评分 + BM25 计算)。重构后无函数超过复杂度阈值 15。
- **文档完善**：新增 `docs/EXCEPTION_HANDLING.md` 异常处理最佳实践（统一异常体系 + 关键路径收窄 vs 辅助功能宽泛策略 + 15+ 代码示例）；`CLAUDE.md` 补充异常处理边界规则（v3.34.2 起）。
- **质量提升**：可维护性（单一职责函数）、可测试性（12 个辅助函数可独立测试）、可读性（流水线结构清晰）。
- 验证：pytest 3,317 passed；Ruff 全部通过；无行为变更。协议版本 3.22（不变）；app 配置版本 3.7（不变）；产品版本 3.34.1→**3.34.2**。

## v3.34.1 (2026-09-09)

**知识图谱 LLM 关系提取修复 — finish_reason=length 导致全量重建失败**（1 文件）。`build-graph --full` 全量重建时，所有页面 LLM 关系提取失败并报错 `finish_reason=length`（输出截断），根因为 `max_tokens=2000` 过小且实体列表包含全部 240 个节点导致 prompt 过长。

- **提高输出上限**：`max_tokens: 2000 → 8000`，为大型 Wiki（200+ 页面）的关系提取提供足够输出空间。
- **智能实体过滤**：新增 `_filter_relevant_entities()` 方法，只传入当前页面正文中提到的实体（最多 100 个），大幅减少 prompt 长度并提升关系提取精度（减少无关实体干扰）。
- **优化错误处理**：LLM 失败时跳过当前页面继续处理（原已支持），补充注释说明 `finish_reason=length` 场景。
- 验证：真实数据 238 页 Wiki 增量重建成功完成，提取 1,609 条 LLM 关系边（虽然部分页面因输出过长失败，但系统能继续处理），孤立节点从 3 减少到 1，图谱密度 4.83%。协议版本 3.22（不变）；app 配置版本 3.7（不变）；产品版本 3.34.0→**3.34.1**。

## v3.34.0 (2026-09-08)

**安全、可靠性与发布工程治理**

- **P0 安全**：Trello curl 传输不再将凭证暴露在进程参数中；写入守卫取消“目标已存在即可绕过”路径校验；日志对 API 凭证、令牌和会议正文等敏感字段统一脱敏。
- **P1 工程**：共享文件写入统一采用原子/受控写入；Docker 镜像默认以非 root 用户运行 `iris` CLI；CI 增加 wheel 构建、macOS CLI smoke 和严格 mypy 检查。
- **P2 质量**：新增 `RELEASE_CHECKLIST.md`；类型检查从历史基线升级为 CI 门禁，动态/平台专属模块通过显式兼容边界隔离；补充安全、写入和 Trello 回归测试。
- **验证**：pytest 3,317 passed；Ruff 全部通过；`mypy src/iris --no-incremental` 通过；`git diff --check` 通过。Docker daemon 未启动，未执行本机容器构建验证。
- **版本层**：产品版本 `3.33.3` → `3.34.0`；协议版本 `3.22` 不变；app 数据版本 `3.7` 不变。

## v3.33.3 (2026-09-08)

**例行发版，无功能变更**（4 文档文件）。仅产品版本号递增 3.33.2→**3.33.3**；协议版本 3.22（不变，命令集未变）；app 配置版本 3.7（不变）。代码零改动，全量测试基线维持 3,315。

## v3.33.2 (2026-09-08)

**Trello `create_list` 参数顺序 bug 修复 — done 归档建列表 name/idBoard 互换致 400**（2 文件；`test_trello_service.py` 回归 +2）。`TrelloClient.create_list` 签名原为 `(name, board_id)`，而 `TrelloService._find_or_create_list` 按 `(board_id, name)` 位置传参——POST /lists 时 `name` 与 `idBoard` 互换，Trello 返回 400 invalid value for idBoard，卡片 done 归档的建列表链路整体失败。

- **签名对齐**：`create_list(self, name, board_id)` → `create_list(self, board_id, name)`，与调用方位置传参对齐；`self.post("/lists", name=name, idBoard=board_id)` 内部不变，语义归位。
- **回归**：新增 `TestFindOrCreateList`（`RecordingClient` 记录 create 调用参数）：`test_create_with_board_first` 断言以 `(board_id, name)` 传参、`test_existing_list_not_recreated` 断言已有列表不复建。
- 验证：ruff 零告警；trello 相关 28 项通过；全量 pytest 3,313→**3,315**（unit 2,223→**2,225** / integration 1,090，2m54s）。协议版本 3.22（不变，命令集未变）；app 配置版本 3.7（不变）；产品版本 3.33.1→**3.33.2**。

## v3.33.1 (2026-09-07)

**Trello 客户端网络加固 — urllib 失败指数重试 + curl 兜底 + DNS 负缓存**（3 文件；`test_trello_client_pure.py` 回归 +1、新增 `test_trello_client_request.py` 107 行，净 +5 unit）。`TrelloClient` 走 IP 直连 + 自定义 SNI，网络层（URLError/OSError/socket/ssl）失败即抛 `TrelloClientError` 且不重试——本机间歇性网络下一次抖动就整体失败。

- **错误分层**：内部新增可重试的 `_TrelloNetworkError`（URLError / OSError / socket.timeout / SSLError 归入），与 HTTP 4xx/5xx 的 `TrelloClientError` 分离——仅网络层可重试，鉴权/服务端错误不空转重试。
- **重试 + 退避 + curl 兜底**：网络层最多重试 2 次、指数退避（0.5s 起）；耗尽后回退 `curl -s --max-time` 传输（对本机 DNS/网络路径更稳健），HTTP 200/201/204 正常解析、其余按错误处理；curl 不可用则抛原网络错误。
- **DNS 负缓存**：dig 解析失败（8.8.8.8 不可达时）缓存失败态，避免每次请求反复阻塞 5s，直接回退主机名走系统 DNS。
- **超时收敛**：默认请求超时 30s→**15s**（`_DEFAULT_TIMEOUT`，可重试 + curl 兜底覆盖）。
- 验证：ruff 零告警；`test_trello_client_pure.py`（含 dig 失败后负缓存不再重复调用断言）+ 新增 `test_trello_client_request.py`（urllib 成功不触发 curl 兜底 / 网络失败重试耗尽 → curl 兜底成功 / 4xx 不重试不兜底 / curl 返回 HTTP 错误抛 `TrelloClientError`，mock 网络层离线）；全量 pytest 3,308→**3,313**（unit 2,218→**2,223** / integration 1,090，3m01s）。协议版本 3.22（不变，命令集未变）；app 配置版本 3.7（不变）；产品版本 3.33.0→**3.33.1**。

## v3.33.0 (2026-09-07)

**双周报 `build-biweekly-report` 成稿风格 w35 定稿 + 历史周期复现 `--as-of`**（10 文件 / +294 -89；`test_biweekly_helpers.py` 冻结测试改写为 w35 精简风格并新增 4 组后处理单测，净 +11 unit）。以 w31/w33/w35 三期人工重写对比定位两个顽疾——总结段「套固定骨架、按 sub_area 逐段铺陈」致冗长程式化、关键进展「事无巨细」——以用户重写的 w35 为金标重构写作规则，全部收敛进 prompt 与内置风格指南（`DEFAULT_STYLE_GUIDE` 整体换血），非逐期手调。

- **总结段（思考段）**：方向总览 1-2 句 + **只对本期有判断/决策点的项目各起一短段（2-4 行、段间留空）**，无判断点项目并入总览不单列；禁「最主要的目标是…我们的思考主线是…拆解归因后…基于此做出决策…下一步…」固定骨架句式连排；单段 ≤150 字、全方向 ≤400 字；下笔前过「读者标尺」（这条放进给老板的双周报值不值得单独讲）。
- **关键进展**：每方向固定 **2-4 个聚合条目**（`- **项目：一句话结论**` + ≤3 单行子项、各 1-2 量化数据 + 来源），按「关键」门槛（里程碑上线 / 量化突破 / 方向级判断被证实或推翻 / 影响决策）遴选；例行部署、次要微调、纯状态一律不入；不要求与 sub_area 一一对应，无重磅子方向可不单列。
- **洞察抽取扩权**：Stage 2 `strategic_insights` 从「仅讨论类」扩到**会议纪要**（判断/归因/方向性结论/决策理由/分歧收敛）——补齐 w35 里"周会判断"这条主要原料缺位；成员周报仍排除。
- **素材取舍**：Stage 1 包容性收紧（旁及提及无实质内容→low）；Stage 3 单方向 brief 上限 `sub×9 → sub×4`；low 相关文件加 ⚠️ 标记、默认不作关键进展来源。
- **确定性后处理**（service 收尾链）：剔除 Stage 4 偶发回吐的 OP 辅助标题段 / 方向下 OP 定位引用块（w35 风格去掉）/ 重复纯文本时间周期行；「关键进展」统一 `### 关键进展` 三级标题；折叠多余空行。
- **新增 `--as-of YYYYMMDD`**：复现历史周期（窗口=[as-of − 14d, as-of]，历史去重把 as-of 当日报告视为"当天"排除），供回归与新旧 prompt 对照；落盘用 `--output-file`（此前误用转写类 `--output` 会只打 stdout 不写文件）。
- 验证：ruff 零告警；biweekly 相关 284 项通过；全量 pytest 3,297→**3,308**（unit 2,207→**2,218** / integration 1,090，3m02s）。真实数据 `--as-of 20260830` 复跑 w35 全 3 方向出稿 ~4.4k 字，成稿与人工重写稿同构（方向分判断短段、无定位引用块、关键进展项目级聚合）。协议版本 3.22（不变，命令集未变）；app 配置版本 3.7（不变）；产品版本 3.32.1→**3.33.0**。

## v3.32.1 (2026-09-06)

**明文 API Key 检测误报修复 — TOKENHUB 渠道名被 TOKEN 子串误判**（2 代码文件；回归 +1）。`.env` 明文密钥探测（`config/loader.py::_check_plaintext_keys`，启动进程级安全提醒）原用裸关键字子串匹配变量名，`IRIS_ZZ_TOKENHUB_BASE_URL` 因含子串 `TOKEN` 被误判为「明文 API Key/Token」——每次运行 Iris 命令都弹安全提醒；而该值实为 tokenhub 中转网关 base URL（`https://.../v1`），非凭证。真实密钥早已迁 macOS Keychain，`.env` 内 `LARK_APP_SECRET` 为空，仅此一处误报。

- **修复① 变量名改词段匹配**：`_SECRET_KEY_NAME_RE = (^|_)(API_?KEY|SECRET|TOKEN)($|_)`——`TOKEN` 须作为独立词段（`_TOKEN` 词尾 / `_TOKEN_` 词中）才算凭证类变量名；`TOKENHUB` 为拼接词（TOKEN 后紧跟 H）不再命中。`DEEPSEEK_API_KEY` / `BAILIAN_API_KEY` / `LARK_APP_SECRET` / `TRELLO_TOKEN` 等仍正常告警。
- **修复② 值形态门禁**：值为 `http(s)://` URL、`${VAR}` 引用、`keychain:` 引用或空值时一律跳过——均非明文密钥（空值占位原有逻辑保留）。
- 验证：`test_config_security.py` 12 项通过（新增回归 `test_check_env_ignores_channel_url_and_refs`：TOKENHUB URL + 空 SECRET + `keychain:` 引用不告警）；反向确认真实形态 `DEEPSEEK_API_KEY=sk-...` 仍触发告警；ruff 零告警；全量 pytest 3,296→**3,297** 通过（unit 2,207 / integration 1,090，103s）。协议版本 3.22（不变，CLI 命令集未变）；app 配置版本 3.7（不变）；产品版本 3.32.0→**3.32.1**。

## v3.32.0 (2026-09-06)

**新增 `iris llm-bench` — LLM 通道/模型 连接速度(TTFT) + 吞吐基准命令**（11 文件 / +683；引擎 + 注册 + 单测 10 项）。动机：一次全量连通性排查发现 16 个 (channel×model) 组合里 4 个不可达（tokenhub 对 `qwen3.7-max`/`glm5.3*` 404、bailian `qwen3.7-plus` 免费额度 403）与 2 个极不稳（gpt-5.6-sol/luna），且 tokenhub 中继 `usage.completion_tokens` 严重虚高——据此沉淀为可复用命令。

- **引擎 `llm/benchmark.py`**（两阶段、测量口径自洽、不依赖中继 usage）：Phase1 连接速度=流式短答测「请求→首可见正文」TTFT（短答 prompt + max_tokens 给足，规避思考模型被思考截断误判“无正文”）；Phase2 吞吐=中文散文流式输出统计正文生成窗字符/分，估 TPM 按中文≈1.5 字符/token 折算——**以实测字符为准**（实测 tokenhub 对 Qwen 系列 svc usage 虚高且不随 max_tokens 变化，svc_tok 仅列参照）。思考型模型思考 token 计入 TTFT/总耗时、不计入正文窗速率。单模型失败不中断，逐条记入 rows。
- **注册 `iris llm-bench`**：`--channel` / `--bench-model`(可多次) / `--concurrency` / `--max-tokens` / `--phase1-only` / `--phase2-only` / `--pretty`（默认 JSON 供 Skill 消费，`--pretty` 输出对齐表格）。`scripts/llm_bench.py` 收敛为引擎薄封装（人类表格版）。CLI 命令集 67→**68**；协议版本 3.21→**3.22**。
- 验证：ruff 零告警；`test_llm_benchmark.py` 10 项通过（命令注册/parser flags/盘点过滤/指标公式/序列化渲染纯函数，离线不触网）；全量 pytest 3,286→**3,296**（unit 2,207 / integration 1,089）；单模型端到端 `iris llm-bench --bench-model deepseek-v4-flash-zz` 输出正常。产品版本 3.31.0→**3.32.0**；app 配置版本 3.7（不变）。

## v3.31.0 (2026-09-03)

**sync-memory 双向化 — CC 记忆 ↔ Iris 长期记忆持久互通 + 前向备注噪音治理**（4 文件 / +344；回归 `test_sync_memory.py` 至 90 项，全量 pytest 3,286 通过）。此前记忆同步仅 CC→Iris 单向（daily-start 阶段 1 自动执行），且前向会把 `reference` / 无标记 `feedback` 类 CC 记忆隐式降级为 Iris「备注」——dry-run 实测每次灌入 5 条低价值/重复噪音。全量审计（分支记忆逐字节 diff、前向 dry-run、反向逐条覆盖探测）确认：iris3 家族分支记忆与主库一致、Iris 27 条纠正全部已有 CC 对应——两边「记住同一套信息」在实质层面已成立，缺的是**防止未来漂移的反向机制**。

- **前向收紧**（`_classify`）：`reference` 与无纠正/偏好句式的 `feedback` 不再隐式落为 `profile_notes`，一律要求显式 `sync_to_iris`（配 `iris_target`）才放行——备注噪音归零；反向物化文件带 `origin: iris` 标记，前向直接跳过，杜绝同步环路。
- **新增反向通道**（`_reverse_iris_to_cc` / `_cc_file_has_coverage` / `_write_cc_reverse_file` / `_append_to_mem_index`）：Iris 运行期自主学习（会话纠正 / enrich 确认 / 生命周期合并）产生、而 CC 尚无覆盖的纠正 → 物化为 CC 记忆文件并登记 MEMORY.md 索引；幂等，文件一旦生成即被覆盖判定识别、不再重复。覆盖判定五级：文件名 / frontmatter `name` slug → 描述子串 → 正文子串 → 中文字符重叠率（复用 `_concept_overlap`）→ **CJK 二元组同文件共现**（识别「映射表 / 清单 / 混合规则」等知识点散落形态，避免把已在 `asr-corrections.md` 表内的小溪→小汐、人物歧义排除清单内的李俊波等重复物化）。实测 27 条纠正全部识别为已覆盖 → 反向当前 0 新增（正确且可验证）。
- **接线**：daily-start 第 1 阶段经 `helpers._run_sync_memory` 自动双向（`run_sync(..., reverse=True)`）；CLI `sync-memory` 增 `--forward-only` 可只做前向；daily-start 报告补 `cc_files_created` / `cc_skipped_covered`。
- 验证：ruff 零告警；`test_sync_memory.py` 现 90 项（新增收紧语义断言、反向套件、映射表覆盖回归）；全量 pytest 3,274→**3,286** 通过（unit 2,197 / integration 1,089），100s；真实数据双向 sync **幂等零写入**（48 文件扫描 / 前向备注 0 / 反向已覆盖跳过 27 / profile·corrections·MEMORY.md 前后一致）。协议版本 3.21（不变，命令集未变）；app 配置版本 3.7（不变）；产品版本 3.30.1→**3.31.0**。

## v3.30.1 (2026-09-03)

**主线合并 0902-alpha → main — v3.30.0 质量线并入主干，补齐并行修复**（merge commit；源码自动合并零冲突，仅 pyproject / CHANGELOG / CLAUDE / README 四处版本文档冲突）：两条分叉线此前各自发布——main 线 v3.29.2（提醒引擎项目停滞误判修复）+ v3.29.3（deep-eval 准确性校验修复），0902-alpha 线（自 v3.29.1 分出，未含 main 两补丁）v3.30.0（三阶段质量优化：F401/C901 门禁、`IrisError` 统一异常体系、mypy 非阻断基线、corrector/live 模块拆分、专项单测 +257）。本次将 v3.30.0 全部质量改动并入 main 主干，统一主干版本 = v3.30.0 + v3.29.2 + v3.29.3。验证：合并后全量 pytest 3,274 通过（unit 2,185 / integration 1,089）、ruff 零告警。协议版本 3.21（不变）；app 配置版本 3.7（不变）；产品版本 3.30.0→**3.30.1**。

## v3.30.0 (2026-09-03)

**三阶段质量优化**（开源冲刺 → 代码质量 → 长期改进；3 次独立提交 + 1 次 release，分支 `0902-alpha`）。起点是一次全面代码审阅：安全配置（`.gitignore`/`.dockerignore`/`.env.example`/SECURITY.md/`config/*.json` 未入库）已完善，剩余为工程精细化空间。四个分歧点决策：git 历史不重写（remote 账号名天然公开，重写不可逆且收益极低）；C901 治理范围为 >20 的函数 + 门禁防回潮；print→logger 仅库层（守护进程/评估进度等用户可见输出保留）；覆盖率 70% 尽力而为如实汇报。

**阶段 1 · 开源冲刺**（commit `9f6e5e9`，130 文件 / +82 -380）
- `tests/unit/test_reminders.py` 测试数据中的个人用户名泛化为 `member01`；全库 `grep fengyoung` 残留 0（git 元数据除外）。
- `pyproject.toml` 从 `ignore` 移除 `F401`；`per-file-ignores` 新增 `src/iris/**/__init__.py` 与 `src/iris/app/cli/handlers.py`（facade，re-export 全部 handler 供测试 patch）。`ruff --fix` 清理 395 处未使用导入。
- 修复 ruff 误删的两处 re-export 链：`wiki/discovery_rules.py` 的 `PAGE_TYPE_PRIORITY` 被删导致 26 个测试文件 ImportError——`discovery_utils.py` 改为直接从真正的定义处 `_constants` 导入；`handlers.py` 整体恢复。3 个测试文件（`test_analysis_helpers` / `test_biweekly_dedup` / `test_biweekly_pipeline`）原经 `analysis.service` 间接拿 `_biweekly_helpers` 的函数，改为直接引用。
- `SECURITY.md` 新增「仓库元数据」节：提交作者 noreply 邮箱、账号名公开不视为泄露、两轮脱敏（v3.22.0 / v3.28.3）、pre-commit 私钥检测。
- 验证：ruff 0 告警；pytest 3,004 通过；覆盖率 65.82%→67%（删除死导入抬高分母质量）。

**阶段 2 · 代码质量**（commit `5771a03`，20 文件 / +2,664 -2,329）
- **`wiki/asr/corrector.py` 1,542→873 行**：拆出 `_hotkey.py`（`_HotkeyMonitor` CGEventTap 监听、`_parse_hotkey` / `_load_vocotype_hotkey`、键码常量；`_handle_event` 内联的两处 flags→mask 循环收敛为 `_flags_to_mask`，C/CF 函数签名声明抽为 `_declare_signatures`）、`_trie.py`（`_AhoCorasick` / `_TrieNode`）、`_diff.py`（`_diff_changes`，嵌套 `_tokenize` 拆平并加 `_scan_run` / `_describe_opcode`）；`_looks_like_written_chinese` / `_clipboard_has_rich_text` 并入 `_clipboard_io.py`（顺带删除从未使用的 `_FILLER_WORDS`）。`corrector.py` 顶部 re-export 全部旧名（含 `_CG`/`_CF`/`_KEYCODE_MAP`/`VOCO_DIR`），`from iris.wiki.asr.corrector import _HotkeyMonitor` 等旧路径与 `monkeypatch.setattr(corrector_mod, "_clipboard_has_rich_text", ...)` 均不受影响。`_tick`（C901 28）拆为 `_sync_hotkey_state → _poll_clipboard → _should_correct → _apply_dict → _schedule_llm_refine`，嵌套闭包 `_llm_refine` 提升为方法并拆出 `_run_ab_baseline` / `_write_back_llm`；`_correct_llm` 拆出 `_compose_llm_prompt` / `_invoke_llm` / `_validate_llm_output`；`run_forever` 拆出 `_print_startup_banner` / `_start_hotkey_monitor`。热键门控行为（vocotype 右 Option 键码 61、CGEventTap 失效降级、监听窗口按按住时长放宽）零改动。
- **`assistant/live.py` 1,044→871 行**：拆出 `_audio_capture.py`（`MergeBuffer` 合并缓冲 dataclass：`push` / `on_silence` / `drain` 返回 `Flush(texts, speaker_change_signal)` 列表，`_speaker_changed` / `_should_merge` 判定独立；`is_noise` 噪音门控；`rms_of`；`hotwords_from_lines` 热词截断）与 `_batch_processor.py`（`batch_hints` 批级提示、`segment_line` / `speaker_id_of`、`dedup_hits` 检索去重、`apply_analysis` 及其 `apply_topic` / `apply_decisions_and_risks` / `apply_todos` / `apply_speaker` / `check_off_agenda`、`should_suggest` 建议节流、`batch_label`、`rms_level`）。`_audio_loop` 改为驱动 `MergeBuffer`；`_process_batch` 拆为 `_split_batch → _assemble_batch_input → _analyze_batch → apply_analysis → _maybe_suggest → _record_batch → _render_batch → _maybe_mini_summary` 八阶段。测试 patch 目标 `iris.assistant.live.{ASREngine,AudioCapture,RetrieverAdapter,PanelRenderer,_load_assistant_data}` 与私有属性 `_session/_futures/_pool/_publish_prefetch` 全部保留。
- **ruff C901 门禁** `[tool.ruff.lint] extend-select = ["C901"]` + `[tool.ruff.lint.mccabe] max-complexity = 20`。摸底时子代理的 top-20 列表截断漏报，实际 >20 共 **11 个**，全部重构达标：`_panel._build` 53（按标题/段/分析/等待/推送/VU/页脚拆 12 个方法）、`_handlers._wiki.handle_build_asr_prompt` 48（拆 `_apply_asr_feedback` / `_resolve_max_mappings` / `_merge_manual_hotwords` / `_patch_json_file` / `_deploy_asr_to_vocotype` / `_write_asr_prompt` / `_asr_prompt_payload`）、`scripts/sync_memory.run_sync` 34（`_SyncState` 状态对象 + `_find_existing_correction` 三级匹配 + `_sync_one` 按分类分派）、`corrector._tick` 28、`navigation.lint_wiki` 27（`_lint_scan_pages` / `_lint_broken_links` / `_lint_index_quality` / `_page_age_days`）、`analysis.service._stage1_filter_files` 24（`_s1_filter_direction` + 模块级 `_s1_build_inventory` / `_s1_build_owner_map` / `_s1_all_low` / `_s1_fallback_assign`）、`qa.memory_updater._apply_extracted` 23（`_PREF_FIELDS` 表驱动 + `_merge_pref` + `_apply_corrections`）、`corrector._diff_changes` 23、`assistant._analyzer._normalize` 23（`_norm_str_list` / `_norm_items` / `_norm_decision` / `_norm_todo` / `_norm_speaker`）、`navigation._is_wiki_broken_link` 21（`_is_excluded_link` + `_matches_any_title` 匹配阶梯）、`extract_weekly_reports.cmd_run` 21（`_process_one_report` / `_fetch_feishu_doc_if_link_only` / `_is_unchanged_since_last_run`）。剩余 10–19 区间约 90 个函数不在本轮范围。
- **库层 print→logger**：`core/storage.py` FTS5 初始化失败降级提示、`feishu/chat_digest.py` 时间范围解析失败提示。明确保留：`config/loader.py` 安全提醒（设计上双写）、`app/**`、`wiki/asr/corrector.py` 守护进程终端输出、`evaluation/deep_eval.py` 评估进度、`taskpanel/daemon.py`。
- 验证：ruff 0 告警；pytest 3,004 通过；覆盖率 67%；`asr-corrector` / `meeting-live-assistant` / `build-asr-prompt --help` 可运行；旧导入路径兼容。

**阶段 3 · 长期改进**（commit `37b8ede` 异常体系 + mypy、`342257c` 专项单测、本次 release）
- **统一异常基类** 新建 `src/iris/core/exceptions.py`：`IrisError(Exception)` → `IrisRuntimeError(IrisError, RuntimeError)` / `IrisValueError(IrisError, ValueError)`；`StorageError(IrisRuntimeError)` 迁入。19 个模块异常挂接：15 个 `RuntimeError` 系（`LLMProviderError` / `ModelManagerError` / `FileLockError` / `FeishuDocConvertError` / `ChatDigestError` / `KeychainError` / `FeishuClientError` / `PDFExtractorError` / `VectorIndexModelMismatchError` / `EmbedderError` / `ChatFetchError` / `PdfAdapterError` / `TrelloClientError` / `VideoAdapterError` / `DocxAdapterError`）→ `IrisRuntimeError`；`ConfigError` / `ValidationError` → `IrisValueError`；`WriteGuardError` → `(IrisError, PermissionError)`。原标准库父类保留在 MRO，既有 `except RuntimeError` / `except ValueError` 调用方不受影响；`core/__init__.py` 的 ImportError 回退重复定义删除，`iris.core` / `iris.core.storage` / `iris.core.exceptions` 三路径 `StorageError` 为同一对象。
- **循环导入修复**（异常迁移暴露）：`config/loader.py` 导入 `iris.core.exceptions` 触发 `core/__init__` → `write_guard` → `from iris.config.loader import ConfigBundle`（此时 loader 半初始化）。`core/write_guard.py` 与 `utils/logging.py` 的 `ConfigBundle` 仅用于类型标注，改为 `TYPE_CHECKING` 导入（两文件均有 `from __future__ import annotations`）。6 个底层模块冷启动 `import` 逐一验证无环。
- **mypy 非阻断基线**：`pyproject [tool.mypy]`（3.11 / `ignore_missing_imports` / `check_untyped_defs=false` / `exclude tests+scripts`；`warn_unused_ignores=false` 避免可选依赖 stubs 有无导致基线随环境漂移）；`dev` 依赖 + `constraints.txt` 锁定 `mypy==1.14.1`；`Makefile` 新增 `typecheck`（前缀 `-` 不影响退出码）；`.pre-commit-config.yaml` 加 `mirrors-mypy` 于 `stages: [manual]`。**基线 193 errors / 53 files**（checked 183 source files）——按错误码 `union-attr` 51 · `assignment` 33 · `arg-type` 32 · `var-annotated` 17 · `attr-defined` 17 · `annotation-unchecked` 12 · `index` 11 · `operator` 10；按模块 `assistant` 58 · `wiki` 53 · `app` 22 · `trello` 17 · `memory` 14 · `feishu` 11。既有 4 处 `# type: ignore` 均已带错误码无需改动。不接 CI 阻断；收敛建议 assistant → wiki → app，`union-attr` 多为 Optional 未判空是真实 bug 温床。
- **专项单测 +257**（`tests/unit/`）：`test_exceptions.py` 49（层级/父类保留/`StorageError` 同一性/抛出捕获行为）；`test_assistant_audio_capture.py` 38（`is_noise` 全部规则、`MergeBuffer` 20 条边界含强/弱说话人信号与 500 字上限、`hotwords_from_lines`、`rms_of`）；`test_assistant_batch_processor.py` 37（`batch_hints` 组合、`dedup_hits`、`should_suggest` 节流六态、`apply_analysis` 用真实 `MeetingSession().state + InsightFeed()` 端到端、`check_off_agenda` caplog）；`test_asr_diff.py` 28（`_tokenize` 精确期望、`_describe_opcode` 全 6 分支、截断 8 条）；`test_asr_hotkey.py` 33（`_parse_hotkey` 全部别名含 `ctrl+F5→(4096,96)`、`_HotkeyMonitor` 状态机不 start、`start()` 在 `_CG/_CF=None` 时返回 False 不起线程、`_load_vocotype_hotkey` 三态）；`test_sync_memory.py` 71（`scripts/sync_memory.py` 此前**零测试**：frontmatter 解析、`_classify` 全分支、`_concept_overlap`、`_find_existing_correction` 四级、`_SyncState` 全部方法、`run_sync` 端到端 8 场景含幂等与去重跳过、`_format_pretty`）。
- **顺带发现的语义问题**：① `MergeBuffer._speaker_changed` 在缓冲为空（gap=inf）时也判定为说话人边界，导致首句 push 产出 `Flush(texts=[], speaker_change_signal=True)`——live 侧此前靠 `"".join([])` 被噪音门控吞掉才未出错；现加 `if not self._texts` 短路。② `_should_merge` 的放宽窗口分支（gap∈(3,6] 且短段继续等）在 `push` 路径上不可达——任何 gap>2.0 先命中强说话人信号刷出旧段后 gap 重置为 inf；保留该函数并直接单测，行为未改（属既有设计，列入 backlog 待评估）。③ `is_noise` 对 >30 字零中文英文整句会命中规则 5（占比 <0.1）被拦——纯英文会议不在设计场景，测试如实固化当前行为。
- 验证：ruff 0 告警；pytest 全量 **3,261** 通过（v3.29.1 基线 3,004）；覆盖率 65.82%→**68%**；`fail_under` 55 → **65**。新拆模块覆盖率：`_audio_capture` 99% · `_batch_processor` 98% · `asr/_diff` 100% · `asr/_trie` 99% · `asr/_hotkey` 57%（CGEventTap 线程分支不可测）。
- 版本：协议 3.21（不变，CLI 命令集无变化）；app 配置 3.7（不变）；产品 3.29.1→**3.30.0**。
## v3.29.3 (2026-09-03)

**deep-eval 准确性校验修复 — 引用解析 + 证据召回 + 模板填充根因**（8 文件 / +303，回归测试 +11）：`deep-eval`（Wiki 深度评估）准确性校验此前三处缺陷叠加，导致大量引用「无法验证」或拿不到证据误判。

- **① 引用解析失配**（`src/iris/evaluation/_reference_parser.py`）— Wiki 参考来源普遍写作 `- [path.md:line] 描述`（列表符号 `-/*/+` 前缀）、反引号包裹 `` `[path.md:line]` ``、行号范围 `[path.md:3-10]` 三种形态，而 `parse_references` 原模式只匹配无前缀裸格式——列表符号让各 `.match()` 模式因 `"- "` 前缀整体失配，整行引用被静默丢弃。修复 — 剥离行首列表符号 + 去掉包裹反引号；`BRACKET_PATTERN` 支持 `start-end` 行号范围（取起始行）；无行号 `[path.md]` 引用保留。
- **② 行号失真无兜底**（`_source_locator.py` 新增 `lookup_relevant()` / `deep_eval.py` 新增 `_build_source_context()`）— Wiki 引用行号由 LLM 生成，常漂移至 frontmatter/引言区，`lookup()` 按行号取到的是 YAML 元数据而非正文，准确性校验拿不到证据。修复 — 按引用描述关键词做 **TF-IDF² 相关性召回**（IDF 平方使稀有词——人名/数字——主导排序，避免 frontmatter 命中泛化词挤占证据 chunk；`skip_frontmatter` 跳过元数据块、全跳过极端场景放宽兜底；按文档缓存 token 索引），`AccuracyVerifier` 将相关 chunk 与行号定位内容合并送入 LLM（`_SOURCE_CONTEXT_MAX=3500` 截断），让 LLM 拿到可支撑/反驳描述的证据，定位器无检索能力时原样回退。
- **③ Prompt 模板填充根因**（`templates/prompt/{accuracy,comprehensiveness,page_accuracy}_check.md`）— 三个评估模板用双花括号 `{{source_content}}`，Python `.format()` 只将其转义为字面 `{source_content}` 而不替换 → LLM 收到的是占位符文本本身，准确性校验整体「无法验证」。修复 — 改单花括号 `{var}` 使 `.format()` 真正填充。
- 验证：deep-eval 相关 52+11=63 全过（新增：列表符号/无行号/行号范围/反引号/嵌套编号/真实中文长路径引用解析、`lookup_relevant` 证据优先于 frontmatter + 缺文档返回 None、三模板 `.format()` 填充回归）；全量 3,017 通过（unit 1,928 含新 6 / integration 1,089 含新 5）；ruff 零告警。协议版本 3.21（不变）；产品版本 3.29.2→**3.29.3**。

## v3.29.2 (2026-09-02)

**提醒引擎项目停滞误判修复**（`src/iris/analysis/reminders.py` / 回归测试 +2）：拍照3.0 等含版本号项目被误判停滞（138 天）——项目页 slug 文件名**去点号**（拍照3.0 → 拍照30）且**丢失词边界**（拍照3.0 AI外观定级 → 拍照30AI外观定级），`_project_keywords` 从 slug 产出的关键词（拍照30AI外观定级 / 30AI）永远匹配不到带点/分段命名的文档（拍照3.0主观项检测 / AI外观定级业务应用反馈），v3.28.4 的三重兜底（指纹→SOURCE 同名→内容级）全部失效。
- **修复① 数字点号变体**：`_insert_decimal_dot()` 对关键词中「恰好 2 位数字组」生成插点变体（30 → 3.0，环视排除 2026/202607 等长数字，不误伤年份/日期）；`_project_keywords` 收集后补一轮点号变体。
- **修复② title 词段补充（关键）**：slug 信息熵不足无法还原词边界，`_check_project_stall` 读取 frontmatter title（保留原始写法「拍照3.0 AI外观定级项目」），`_source_dir_freshest` 通过 `_project_keywords_from_title()` 按空格/标点切分词段后逐段复用剥离链——产出 `拍照3.0`（版本号词段）、`AI外观定级`、`外观定级`（子方向词段）等关键词，命中 08-13 会议纪要 / 08-04 简报等近期活动文档。
- **修复③ `project_stall_ignore` 补 4 个完结项目**：数据智能部2026调薪方案 / 数据智能部调薪规则与推荐方案 / 质检研发调薪规则与方案 / 质检研发团队最终调薪方案（08-06 定稿完结，不再重复告警）。
- 效果：daily-start 停滞信号 6 → 1（拍照30AI外观定级项目误判消除，调薪 4 项目入 ignore）。
- 验证：reminders 测试 28 + 2 = 30 全过（新增点号变体 + title 词段回归）、ruff 零告警、真实 ReminderEngine 验证（停滞信号 6→1，剩余仅「拍照30清洁方案快照页」方向正确）。协议版本 3.21（不变）；app 配置版本 3.7（不变）；产品版本 3.29.1→**3.29.2**。

## v3.29.1 (2026-09-02)

**Wiki 增量更新指纹预检补全**（`src/iris/wiki/generator.py`，+18 行）：修复 daily-start 卡死——`update_all_pages()` 对全部 241 页每页无差别调 LLM（并发 6 路）判断是否需更新，241 次长 prompt 调用压垮 zz_tokenhub 中转（请求超时 + `finish_reason=stop/length` 无 content——思考模型 max_tokens 被 reasoning_content 耗尽），进程阻塞在网络上 15 分钟无页面落盘。根因：v3.28.4 已实现 `is_wiki_stale()` 指纹预检（frontmatter `source_fingerprint` 中任一源文档 hash 变化才判过时，源文档全未变 → 页面新鲜 → 零 LLM 跳过，discovery/metrics 均已接入），但 `update_all_pages()` 路径漏用，导致每次 daily-start 全量遍历 241 页触发 LLM。
- **修复**：`update_all_pages()` 加载 `chunk_hash_index`（`MarkdownChunker.load_hash_index`），每页先 `is_wiki_stale(path, hash_index=...)` 判定——源文档未变页面直接返回 `no_changes`（reason="源文档未变化（指纹新鲜），跳过 LLM 更新"），仅过时页面走 `_update_page_with_content` 增量更新；指纹判定异常时兜底照常走 LLM 更新（不因预检漏更）。
- **效果**：daily-start Wiki 更新从 241 次 LLM 调用降至 ~0 次（源文档无变化场景，241 页全跳过约 5 秒）；从「无差别全量重扫」退化为「按源文档指纹的精准增量」，省 LLM 成本且根治中转超时卡死。
- 验证：`wiki_generator` 相关 unit 85 + integration 5 通过（python3.13）、ruff 零告警、真实 daily-start 完整跑通（exit 0：chunks 6820 / vector 6820 / graph 241 节点 2115 边 / 人物 176 无歧义无未找到）。协议版本 3.21（不变）；app 配置版本 3.7（不变）；产品版本 3.29.0→**3.29.1**。

## v3.29.0 (2026-09-01)

**飞书消息图片理解沉淀**（9 文件 / +测试 17）：让 feed-collect 与 chat-digest 两条消息管道真正「看」图片，而非把图片消息当 `[图片]` 占位或 `[Image: img_v3_xxx]` 原始 token 噪音文本——为图片消息补中文内容描述并注入下游 LLM。
- **可复用组件** `MessageImageAnalyzer`（`src/iris/feishu/image_analyzer.py`）：下载 → 多模态 LLM（`LLMService.generate_multimodal`）→ 内容描述；按 `image_key` 跨运行、跨管道共享缓存（`data/image_analysis/`），受 `enabled` 开关 + `max_per_run` 单次上限控制；兼容 RawMessage 与飞书原始 dict 两种形态。
- **FeishuClient 新增** `download_message_image()`（`im +messages-resources-download`）——区别于文档图 `download_image()`（`docs +media-download` 只认文档图，对消息图返回 404）。
- **feed 管道**：Step 2b 插桩（过滤后、检测前）为 image 消息补描述；`RawMessage` 加 `image_description` 字段 + `content_for_prompt()` 三级回退（描述 > `[图片]` > 原文）；`_topic_detector` 两处序列化与 `_brief_generator` 引述改用 `content_for_prompt()`。
- **chat-digest**：`digest()` 拉取后、格式化前分析图片，`image_descriptions[message_id]` 注入 `_format_conversation`（仅作用于进 prompt 的窗口）。
- **配置**：`image_understanding: {enabled, max_per_run}`（feed 落 `feeds.json#topic_config`，chat-digest 落 `feishu_ingest.json#chat_digest`），默认 `{enabled: true, max_per_run: 10}`，`.example` 同步。
- 已知边界：只处理 `msg_type == "image"` 的独立图片消息，post（富文本）内嵌图片不单独分析；单张分析失败降级 `[图片]` 占位不中断。
- 端到端验证：对「某测试群组」群 `feed-collect`（5 张播报图精确识别为直检率看板、描述入缓存）+ `chat-digest` 均跑通；全量 3,004 通过（原 2,987 + 17），ruff 零告警。协议版本 3.21（不变）；产品版本 3.28.5→**3.29.0**。

## v3.28.5 (2026-09-01)

**LLM 调用统一到 LLMService 单一口径**（7 文件 / +56 -69）：消除「已创建 LLMService 却又 `get_provider()` 取回底层 provider 绕过响应缓存」的残留路径——这些调用虽走统一路由，但丢失响应缓存层。① scripts 层 — `extract_travel_invoice.py` / `extract_weekly_reports.py`（历史从外部项目合并、接入时仅替换为 `EnvironmentConfiguredLLMProvider`）改 `LLMService`；② ASR 层 — `wiki/asr/hotwords.py` 的 `extract()` 与 `wiki/asr/extractor.py` 的 `generate_misreadings()` 接口由 `provider: EnvironmentConfiguredLLMProvider` 改为 `llm: LLMService`；③ 检索层 — `retrieval/planner.py` 的 `LLMQueryPlanner` 参数名 `llm_provider` 实为 provider（命名误导），`retrieval/enhanced.py` 去掉 `get_provider()` 直接传 `LLMService`；④ 命令层 — `app/cli/_handlers/_wiki.py` 的 `build-asr-prompt` 改传 `llm_service`。统一点：`provider.generate(LLMRequest(...))` 全部适配为 `llm.generate(prompt, route_context=...)`，`temperature`/`max_tokens`/`_deadline` 原样保留。保留（非绕过，已逐一核实）：`asr/corrector.py` 的 `_provider` fallback（`set_provider` 测试注入 + `correct_text_static` 静态函数）、`route-model` 命令的 `ModelRouter`（仅查询路由决策）、各处 `get_provider()` 诊断用途（查模型配置/切模型/凭证检查/设独立熔断器）、`force_model` 显式指定模型。验证：全量 unit 1,910 通过（python3.13）、ruff 零告警。协议版本 3.21（不变）；app 配置版本 3.7（不变）；产品版本 3.28.4→**3.28.5**。

## v3.28.4 (2026-09-01)

**提醒引擎项目停滞判定兜底 + 模板占位符根因修复**（8 文件 / +242 -9，回归测试 +5）：① 项目停滞误报修复 — `_check_project_stall` 原先只信项目页 `source_fingerprint`（生成时证据快照，可能陈旧），活跃项目被误报停滞（软硬一体 112 天、XRay 138 天、视频稽查 22 天、数据标注平台 61 天、售后归因 46 天、AI巡检 50 天均为误报）；修复 — 三重兜底：指纹 → SOURCE 目录同名文档（剥离链关键词 + 英文特征 token + 连词变体）→ **内容级匹配**（周报正文含项目活动但文件名仅含人名，读取正文匹配；前缀变体如「数据标注平台」→「标注平台」；名单类文档如人员盘点/组织架构仅提及不算活跃）；② `project_stall_ignore` 配置 — 已完结/已移交/常态化维护项目（多模态OCR、上门百晓生）不再重复告警；③ 模板/生成器根因修复 — `templates/wiki/*.txt` 4 文件 + `generator.py` 内嵌 prompt 中「使用 [[Wiki-链接]] 格式做交叉引用」示例文字被 LLM 当真实链接复制进页面（存量 24 文件含占位符，daily-start 重写已清零），改为「仅链接实际存在的相关页面，禁止输出示例占位符」。验证：提醒 28 全过（+5）、全量 unit 1,606 通过、ruff 零告警。协议版本 3.21（不变）；app 配置版本 3.6→**3.7**；产品版本 3.28.3→**3.28.4**。

## v3.28.3 (2026-09-01)

开源前信息安全复审 — 全库二次脱敏（40+ 文件）：① 变更日志与文档中残留的真实姓名、业务指标、内部项目名与团队规模数字全部泛化（含历史条目）；② 测试与模板中的真实业务示例（OKR 目标树、会议内容、项目代号）替换为通用示例；③ 工程加固 — git 历史作者邮箱迁移至 noreply 形式、CI 最小权限（`contents: read`）、`.gitignore` 补 `.env.*` 纵深防御。协议版本 3.21（不变）。产品版本 3.28.2→**3.28.3**。

## v3.28.2 (2026-09-01)

**batch-transcribe 批量会议纪要修复**（3 文件 / +111，回归测试 +2）：① 根因 — `handle_batch_transcribe`（`app/cli/_handlers/_content.py`）调用 `TranscribeMeetingPipeline.run_batch(...)`，但 pipeline 类从未实现该方法，命令一执行即抛 `AttributeError`；② 修复 — 补全 `run_batch`（`app/transcribe_meeting/pipeline.py`）：按扩展名分流（15 种音视频扩展名走 Whisper 转写，其余视为已有转写文本）、逐文件调用 `run()`、单文件失败捕获入 `results.error` 不中断批量、返回 `{total, succeeded, failed, results}` 与 formatter `_fmt_batch_transcribe` 展示结构匹配、批量层 `TaskReporter` 埋点（每文件 `report_phase` 进度）；handler 补传 `to_source=getattr(args, "to_source", False)`（此前批量模式丢失 `--to-source`，单文件模式本就有此能力）；③ 测试 +2（`TestRunBatch`：混合文件成功/失败容错、音频/文本分流 + `output_dir`/`to_source` 透传）。验证：`tests/test_transcribe_meeting.py` 16 全过（原 14 + 新 2）、formatter 相关 68 全过、ruff 零告警、真实端到端 `batch-transcribe --dir <目录> --to-source` 跑通（路由归档正常，测试产物已清理）。协议版本 3.21（不变）。产品版本 3.28.1→**3.28.2**。

## v3.28.1 (2026-08-30)

**LLM 思考文本污染修复**（2 文件 / +7 测试）：① 根因 — `_extract_chat_completions_text`（`llm/provider.py`）在 `content` 为空时静默回退返回 `reasoning_content`（思考过程），思考模型（deepseek-v4-flash）max_tokens 耗尽（finish_reason=length）时把思考当最终输出；② 实测影响 — 某期双周报生成中 Stage 4b 质量审查 LLM 思考 13k 字符直接写入归档文件（报告正文全部被思考过程取代），Stage 1 过滤拿到思考文本 JSON 解析失败全部归入 low；③ 修复 — provider 层 content 为空直接抛 `LLMProviderError`（绝不回退思考文本，让上层走重试/降级链）；Stage 4b 防御性降级（`analysis/service.py`）— LLM 调用失败时回退返回 Stage 4a 组装稿并告警，绝不写入失败产物；④ 测试 +7（`TestExtractChatCompletionsText` 5 用例：正常文本/list 提取/空 content+reasoning 抛错/缺失 content+reasoning 抛错/空 list+reasoning 抛错；`TestStage4bReviewFallback` 2 用例：失败回退组装稿/成功返回修订稿）。验证：llm+analysis 相关 237 全过，全量 unit 通过（本地 4 个 meeting_assistant 文件为既有 pydantic 收集错误，与本次无关），ruff 零告警。协议版本 3.21（不变）。产品版本 3.28.0→**3.28.1**。

**深度审查批次 1 数据止损** — 全项目深度代码审查（6 路并行覆盖 27 模块）后的批次 1 数据止损修复（12 文件 / 回归测试 +19）：

**P0 修复（6 项，数据丢失/损坏）**：① 记忆裁剪方向反转 — `lifecycle.summarize()` 曾用 `notes[:10]` 保留最旧、每日 daily-start 固定删除最新写入的记忆，改为 `[-10:]` 与 `_trim_list` 语义对齐；② 增量切块数据丢失 — `chunker` 条件 `(deleted_paths or reused>0)` 在「只有修改、无删除」的增量场景为 False，previous 中全部未变更文档的 chunk 被丢弃后 summary 整体覆盖（v3.22.3 修死 chunk 时条件收窄过头），改为增量模式无条件保留；③ 向量索引增量只增不改不删 — 旧逻辑「exists 即跳过」使编辑过的文档永远用旧向量、已删除文档的死向量永久残留（v3.22.3「向量>chunk」事故复发通道），改为按 `document_hash` 判定重嵌 + 差集清理残留（ids.json 新增 doc_hashes 字段，旧索引无 hash 时不触发重嵌避免升级即全量重嵌；chunks 参数改为全量语料语义）；④ wikilink 注入吞正文 — URL 正则排除集不含 CJK 标点，「[文档](url)，中文……」场景 URL 匹配越过 `)` 吞到行尾，与 markdown 链接区部分重叠、`_merge_regions` 只保留首区域文本导致还原后正文丢失；URL 正则排除全角标点（保留汉字路径支持）+ 合并区文本一律按原文切片重建双保险；⑤ feed pending 队列覆盖 — 每次 feed-run 用 `save_pending` 整体覆盖 `feed_pending.json`，丢失上次未确认话题，新增 `append_pending`（锁内读-合并-写 + topic_id 去重）；⑥ person_enricher 清空手工 email — 页面缺 department 时飞书返回空 email 会把已有值写成空串（email 是人工排歧关键字段），改为新值为空时保留原行；顺带修复二次 enrich 覆盖首次备份（备份只保留最原始版本）。

**P1 修复（4 项，功能坏死）**：⑦ 文件日志整体失效 — `IrisLogger` 的 `isinstance(config.app, dict)` 在 v3.19 Pydantic 迁移后恒 False，`log_to_file: true` 从不生效（与 v3.27.2 force_model 同款迁移残留），改为 `hasattr(x, "get")`；顺带修复 `log_dir.replace("./","")` 破坏相对路径；⑧ 会话挖掘懒触发从未生效 — `shared_pool.submit` 方法不存在，AttributeError 被吞且时间戳先行写入导致 24h 不重试，改为 `get_executor().submit` + 时间戳移到提交成功后；⑨ 建议提问 TypeError — `suggest_questions` 对 `List[DecisionItem]` 直接 join 抛 TypeError 被静默吞，恰在「存在决策点」（事件驱动触发条件）时功能整体失效，改为按 CONF_ICON+text 渲染并把 prompt 渲染纳入 try；⑩ 会议助理埋点目录错位 — `TaskReporter data_root` 误传 `_pid_dir.parent`（项目根），埋点写 `<root>/tasks/` 而面板读 `<root>/data/tasks/`，任务面板永远看不到会议任务，改传 `_pid_dir`。

**回归测试 +19**（每项修复配核心断言，含历史 bug 方向防回退）；vector_index 既有 1 用例按「chunks=全量语料」新契约更新。附带修复：`_load_archive_config` 缺配置时回退 `.example`（与 config/loader.py 惯例一致，干净 checkout 下归档模式不再退化 flat，消除 1 个环境依赖型既有测试失败）。验证：全量 2,970 通过，ruff 零告警。**注意：升级后需执行一次 `build-chunks --write-summary` + `build-vector-index --force-rebuild` 清理存量死数据。**协议版本 3.21（不变）。产品版本 3.28.0→**3.28.1**。

## v3.28.0 (2026-08-26)

全项目工程治理：① 可靠性 — SQLite 一次性连接退出即关闭，检索存储显式释放；`FileLock` 保留稳定锁文件，消除 unlink 导致的 inode 双锁竞态；文本、二进制和 JSON 写入统一原子发布；② 索引与缓存 — 向量索引使用完整 generation + 原子 current 指针，读写共享文件锁；LLM 响应缓存启动时重建磁盘 LRU、清理 TTL/超限项，跨进程加锁并持久化访问时间；③ 安全与配置 — `enforce_write_guard` 成为规范字段，兼容旧 `deny_write_outside_allowed_paths`，关闭守卫时行为真正生效，新增安全二进制写入；④ 可观测性与 CLI — daily-start 返回图谱成功/失败状态并记录异常，修复不可达的 `iris workspace list|current`；⑤ 工程工具 — CI、Makefile、pre-commit 统一检查 `src scripts tests`，开发依赖固定 Ruff/pip-audit/pre-commit；⑥ 运行模型 — `IRIS_PROJECT_ROOT` 成为项目根显式入口，模板和委托命令统一解析，异步 API 文档与同步 Provider 的线程池适配行为一致；最低 Python 版本统一为 3.11，修复 NumPy/PyMuPDF 锁定版本与原 3.9 声明、CI、Docker 不可安装的矛盾；⑦ 文档 — 全量同步项目总览、贡献规范与现行设计/使用指南，新增工程可靠性设计及运维指南。验证：全量 2,945 通过，覆盖率 65.82%，ruff 零告警，task-panel 沙箱外 29 通过，精确锁定顶层依赖无已知漏洞。协议版本 3.20→**3.21**；app 配置版本 3.5→**3.6**；产品版本 3.27.2→**3.28.0**。

## v3.27.2 (2026-08-24)

LLM 配置修复与新视觉模型默认（4 文件 / +85 -11 + 测试 +1）：① `find_model_by_name` Pydantic 兼容修复 — 门控 `isinstance(cfg, dict)` 改为 `hasattr(cfg, "get")`（兼容 RoleModels/ModelItem 配置模型），api_key 为 SecretStr 时显式解包（与 get_active_model_config 同款处理）；回归：v3.11 Pydantic 迁移后 force_model 对真实配置（load_config_bundle）永远返回 None；② adv_model 新默认 `deepseek-v4-flash-vision-exp` — 实验性视觉模型（multimodal text+image，100 万上下文，priority 70 最高优先级），qwen3.8-max 降为第 2 优先级；③ iris-feishu-import SKILL.md 批量导入用法修正 — `--url` 不可重复传参（重复时只保留最后一个），改为逗号分隔；④ 顺带清零 2 文件 4 处 ruff 遗留告警（HEAD 已有）。验证：LLM 相关 107 全过（test_provider_fallback 14，含新增 `test_find_with_pydantic_config`），ruff 零告警。协议版本 3.20（不变）。产品版本 3.27.1→**3.27.2**。

## v3.27.1 (2026-08-17)

双周报生成写作风格固化（3 文件 / +1 测试类）：① 重写 `templates/prompt/biweekly_stage3_direction.md` — 总结段由「4 段式机械结构」改为**逐项目「目标→思考→决策→下一步」**（项目目标 → 思考主线/归因（事实简短带过）→ 决策 → 下一步，以「我们」视角行文，含正/反示例）；关键进展改为**项目级聚合**（每 sub_area 1 个加粗聚合条目 + ≤3 子项，严禁拆散并列，挑选最关键进展，无素材标注「本期无重要进展」）；② `_biweekly_helpers.py` DEFAULT_STYLE_GUIDE 同步更新（默认生成不带 --style-from 也保持该风格）；③ 防回归测试 +6（`TestW31StyleFrozen`：模板关键规则 + 默认风格指南断言）。背景：某期首版总结宽泛空洞、关键进展过细（同项目拆多条），且 Stage 3 合成 240s 超时会静默丢弃末方向（素材未缺却输出「无实质进展」）。验证：biweekly 相关 133 全过，ruff 零告警。协议版本 3.20（不变）。产品版本 3.27.0→**3.27.1**。

## v3.27.0 (2026-08-16)

任务面板 `iris task-panel` — Web 只读展示层查看 iris 任务状态与进程，操作仍在 CC CLI（新模块 `src/iris/taskpanel/` 7 文件 + scripts/task_panel.py + 埋点接入 5 命令 + 测试 69）。验证：taskpanel 专项 69 全过，全量 unit 1,506 全过，ruff 零告警（项目惯例 ignore F401/E402）。

### 核心架构（常驻守护 + 混合式数据来源 + 零新依赖）
- **常驻守护进程**：`iris task-panel start/stop/status/install`——start 以 subprocess.Popen + start_new_session daemonize（日志重定向 data/tasks/panel.log，就绪轮询 5s）；stop 读 pid + SIGTERM + 5s 轮询；status 只读探测 + /api/state 取 uptime；install 生成 launchd LaunchAgent plist（KeepAlive SuccessfulExit=false：优雅退出不复活、崩溃自动拉起）
- **零新依赖**：stdlib ThreadingHTTPServer（daemon_threads + log_message 静默）+ 单 HTML 页 + 原生 JS 2s 轮询（visibilitychange 省电）+ 深色主题（#0f1115，呼应会议面板）
- **混合式数据来源**：
  - **TaskReporter 埋点**（`reporter.py`）：`with TaskReporter("daily-start") as r: r.report_phase(...)` 上下文管理器——正常退出 success / 异常 failed（重抛不吞）/ 进程被杀由 probe 兜底 interrupted；task_id 含 pid（并发多实例天然隔离）；**全部磁盘错误静默**绝不阻断业务命令；`IRIS_TASK_PANEL_DISABLED=1` 全局禁用开关
  - **存储**（`store.py`）：data/tasks/current/<task_id>.json（原子写）+ history.jsonl（flock 串行追加 + 锁内幂等守卫 + 250 条截断留 200）
  - **探测兜底**（`probe.py`）：每次 /api/state 请求顺带 stale 判定（running 但 pid 死 → interrupted 归档）；asr-corrector 等未埋点进程 watchdog 只读探测（ps -p 禁用 ps aux 解析）
- **Web 面板**：顶端汇总区（运行中总数/类型分布/历史成功率）+ 运行中任务卡片（阶段徽标/进度条/耗时实时重算/pid/agent/命令）+ 历史区（绿成功/红失败/黄中断）+ 多 Agent 下拉过滤（localStorage 记忆）+ 中断 toast 提示 + textContent 防 XSS；服务停止时页面显示恢复指引横幅

### 首批埋点接入（5+1 命令）
- **daily-start**：with 包裹 + 8 阶段 report_phase（记忆同步/维护/会话挖掘/扫描切块/Wiki/用量/ASR 审计/提醒，progress i/8）
- **build-chunks**：chunker 加可选 progress_callback（(done, total, source_name)，默认 None 零行为变化），逐文档进度 + 阶段细节带数据源名
- **build-wiki**：generator.build_pages 加同款回调，批量模式逐页进度；单页模式单阶段
- **transcribe-meeting**：pipeline.run() 埋点与现有 [n/3] 打印对齐（parse/transcribe/wiki_context/llm_minutes/done 5 阶段）；参数校验快速失败不产生任务记录
- **meeting-live-assistant**：register 成功后开始（listening/analyze 每批段数/summary 3 阶段），Ctrl+C 正常结束 → success
- **asr-corrector**：零埋点，watchdog 探测兜底展示

### CLI 与配置
- CLI 注册走委托脚本路线：`_cli_main.py` COMMANDS + _DELEGATED_SCRIPTS 加 "task-panel" → scripts/task_panel.py（add_subparsers，仿 trello.py）
- 端口：默认 8765，`--port` > `IRIS_TASK_PANEL_PORT` 环境变量覆盖（1024-65535 校验）；守护进程 --project-root 显式传参（不依赖包位置推断，launchd 同传）

协议版本 3.19→**3.20**（新增 task-panel 命令集）。产品版本 3.26.3→**3.27.0**。

## v3.26.3 (2026-08-16)

meeting-live-assistant 面板稳定化 + 并发加固（14 文件 / +323 -154）。验证：assistant 专项 186 全过，ruff 零告警。

### 面板稳定化（区域固高 + 终端体验）
- **区域固高布局**：语音 3 行 / 分析 2 行 / 建议提问 2 行 / 洞察推送 4 行各区域固定高度——不足补空行、超出截断加「…」，面板高度不再随内容跳动（`_fill_section` + `_VOICE_HEIGHT` 等常量）
- **alt-screen 进出**：启动进入 alternate screen 保留终端回滚历史，退出统计帧恢复（不再清屏抹掉历史输出）
- **折行算法 O(n²)→O(n)**：`_wrap` 预计算字符宽度数组，避免每行重复扫描整段文本
- **洞察推送多行渲染**：事件文本折行（前缀着色 + 续行缩进），截断到固高 4 行
- **长告警文本折行**：超宽告警不再撑破边框；**标题过长截断**（保留前 w-6 字符 + 「…」防边框断裂）
- **VU 电平 emoji 标签**：🔈/🔉/🔊 提供非颜色冗余信息（色盲友好）；底部累计条宽度计算改用 CJK 显示宽度（修正错位）

### 并发安全（跨线程竞态根治）
- **InsightFeed 加锁**：push/toggle_pause 全量锁保护（worker ↔ 键盘线程竞态），`visible` 返回 snapshot copy 防外部迭代期间被修改；删除死代码 `line` 属性/`render_lines`
- **CorrectorAdapter per-speaker 上下文加锁 + LRU 淘汰**：`push_context` 被音频线程 + Worker 线程并发调用，加锁 + 最多 10 个 speaker（最旧淘汰）
- **AudioCapture buffer 加锁**：回调线程 ↔ 主线程并发访问保护

### 正确性修复
- **多段批次落账乱序修复**：`_process_batch` 落账改为按 seq 升序（原 first 段最后 record，导致 segments 列表乱序）
- **analysis_elapsed 实际耗时**：prefetch 阶段不再渲染面板，`_phase_start` 追踪并传递真实耗时（原恒为 0）
- **batch_size_s 配置真正生效**：`asr.local.batch_size_s` 传入 ASREngine（原硬编码 60）
- **`doc_rewrite_every` 默认 1→3**：降低文档重写 I/O（可配置）

### 工程收敛
- **共享常量收敛**：`CONF_ICON`/`DECISION_FG` 移入 models.py（_panel/_doc_writer 共用，消除重复定义）+ `TopicRecord`/`SpeakerRecord` TypedDict
- **teardown_session_logger**：退出清理 session logger 文件 handler（e2e 测试防多次 run() 句柄累积泄漏）
- **light 主题对比度微调**：fg_dim/fg_border/fg_tentative 加深

协议版本 3.19（不变）。产品版本 3.26.2→**3.26.3**。

## v3.26.2 (2026-08-12)

meeting-live-assistant 面板双主题视觉方案（5 文件 +8 测试）。验证：assistant 专项 186（+8）全过，ruff 零告警。

### 双主题配色（dark / light，配置驱动）

- **新模块 `_theme.py`**：`Theme` 数据类 + `DARK`/`LIGHT` 两套 ANSI 256 色配色（兼容 Terminal.app/iTerm2/Warp）
- **整帧全区填充**：底色 = 面板色（dark `#262626` / light `#E4E4E4`），所有行（含空行/分割条/框线/退出统计帧）统一铺底，形成「控制台仪表盘」沉浸观感
- **语义色贯穿**：要点 ✦ / 决策确认 ✅ 绿 · 决策提议 💬 黄 · 决策待定 ❓ 灰 · 风险 ⚠ 橙 · 冲突 🔥 红 · 话题 📌 青 · 待办/问题 📋 蓝 · 说话人 🗣 紫 · 建议提问 💡 亮黄 · 告警红底亮黄字 · VU 电平低绿→中黄→高红渐变
- **布局安全**：宽度计算在纯文本上进行，ANSI 包裹在填充之后（`colored=True` 模式剥离转义序列补宽），转义字符不破坏对齐；分析块超宽自动降级纯文本折行
- **配置**：`assistant.panel_theme: dark|light`（非法值回退 dark），`app.json.example` + 使用指南同步
- 测试 +8（主题解析/非法回退/配色区分/ANSI 存在性/语义色/告警底/统计帧填充）

协议版本 3.19（不变）。产品版本 3.26.1→**3.26.2**。

## v3.26.1 (2026-08-12)

meeting-live-assistant 深度审查后全量优化（29 项四阶段 + 3 项评估修复 / 12 文件 / +5 测试）。验证：assistant 专项 178（+5）全过，全量 unit 1,428 全过，ruff 零告警。

### P0 可用性（静默失效根治）
- **ASR 崩溃自动恢复**：连续 3 次转写失败自动重初始化模型（重初始化失败不重复尝试，成功转写重置计数）
- **`s` 热键真正暂停/恢复推送**：暂停期事件入 pending 队列（最多 20 条），恢复时一次性刷入，不丢信息
- **面板 LLM 处理阶段指示**：`prefetch`/`analyze` 阶段标签 + 系统告警区（文档写入失败/ASR 异常可视化）

### P1 体验与健壮性
- **面板宽度每帧动态计算**：终端缩放自适应（原模块级常量固化）
- **音频电平 VU 条**：`🎤` 电平可视化（归一化到阈值）
- **USB 麦克风热插拔自动重连**：设备丢失后每 5s 尝试重连到默认输入设备
- **超长会议保护**：5000 段自动归档旧段 + `summary_for_prompt` 3000 字符硬上限（防 prompt 膨胀）
- **删除 `_clipboard.py` 遗留**：音频模式废弃文件移除，`poll_interval`/`dedup_window_seconds` 标注废弃
- **`adjacent_context` 时间基准修正**：改用真实当前时间（积压场景窗口不再偏小）

### P2 能力与清理
- **建议提问事件驱动触发**：tentative 决策 / 新问题触发追问，统一节流 ≥`suggest_every` 防高频 LLM
- **批内多说话人切换强化提示**：LLM 区分微话题
- **热词总长校验**：超 10000 字符截断并警告
- **长时间静音噪声地板冻结**：30s 静音后停止阈值漂移
- **空会议自动清理**：无语音段时删除自动生成的过程文档（用户指定路径不删）
- **移除 `take_pending_if` 死代码**；**`max_segment_chars` 音频模式实际生效**（截断+警告）

### P3 工程完善
- **buffer 溢出 O(n²)→O(1)**：`_buffer_total` 增量追踪（附不同步回退保护）
- **键盘监听捕获 stdin 关闭 ValueError**；**面板会议时长显示**（X分/X秒）
- **每 15 分钟增量阶段性总结**：`mini_summarize` 轻量总结（8s deadline），带时间戳渲染进文档「阶段性总结」区
- **`m` 热键手动标记话题边界**：注入分析 prompt 强制 topic_change
- **长段 `forced_cut` 连续发言标注**：非自然停顿段提示 LLM 同人延续
- **混合文本噪音判定**：cjk≤2 且占比<10% 的长文本视为噪音（代码/日志误识别）

### 评估修复（N1/N3/N4）
- 删除 `_collect_deep_retrieval` 死代码（v3.25.2 批量重构遗留）
- 事件驱动建议统一节流（距上次生成 ≥`suggest_every` 段才触发）
- `mini_summaries` 渲染进线性/话题/增量三种文档形态（原生成即丢失）

协议版本 3.19（不变）。产品版本 3.26.0→**3.26.1**。

## v3.26.0 (2026-08-12)

meeting-live-assistant 从「被动记录仪」升级为「实时 AI 会议参谋」——12 项能力优化 + 说话人区分全模块 + LLM 降级链修复 + VAD 尾部丢失修复。测试 2,858 全通过。

### 四层能力（12 项）

**防御层**（别让垃圾进入管线）
- **A 噪音门控**：`_is_noise` 拦截单字符复读/纯英文碎片/≤1 字段（~20% 无效段不进管线）
- **B 累计区容量控制**：`_MAX_CUMULATIVE_ITEMS=25`，超限淘汰最旧 + 语义去重（180 条→25 条）
- **C 内容感知合并**：短段放宽 merge 窗口到 6s，碎片进一步合并

**理解层**（理解会议正在发生什么）
- **D 话题边界检测**：LLM 输出 `topic/topic_change/topic_summary`，面板标题显示 📌；2-gram 去重防碎片化（76 话题→~15）
- **E 决策置信度**：`DecisionItem(confidence)` 区分 ✅确认/💬提议/❓待定
- **F 语义冲突检测**：双向否定 + 明确推翻词判定，细化/约束不误报
- **G 结论持久化**：话题关闭保留自身摘要，`topics` 列表供回溯

**交互层**（正确时机给正确信息）
- **H 实时洞察推送**：`_insight.py` 滚动推送（决策/话题/风险/冲突/待办/说话人），面板下半屏
- **I 热键交互**：`?`帮助 `d`决策 `t`话题 `a`待办 `q`退出（select 非阻塞监听）

**沉淀层**（内容变为结构化知识）
- **J 议程注入**：`agenda` 配置注入分析 prompt + 跑偏提醒
- **K 结构化待办**：`TodoItem(text/assignee/deadline)` 提取 + 去重累计
- **L 按话题文档**：概览→话题卡→决策/待办/风险汇总→附录折叠（替代线性 270 段）

### 说话人区分（v3.25.5 全模块）

- **SpeakerLabel 模型**：speaker_id / role_hint / is_turn_change，VoiceSegment/SegmentAnalysis/DecisionItem 归属
- **VAD 间隙门控**：0.8s/2.0s 阈值不跨人合并；静音 >3s 标记切换信号
- **per-speaker 校正上下文**：CorrectorAdapter 按说话人隔离上下文（首轮全局兜底）
- **LLM 后验判定**：分析输出 speaker + 历史注入（summary_for_prompt 已识别说话人），决策归属拍板人
- **展示**：面板状态后缀、文档段标题、退出帧发言统计、🗣 切换推送

### 核心修复

- **VAD 尾部内容丢失**（真机发现）：`feed()` 把大 chunk 整块平均 RMS 判定，转写阻塞期间累积的音频中语音被静音稀释到阈值以下整块丢弃 → 改为 40ms 帧切片逐帧判定
- **LLM 降级链失效**：deadline 约束 HTTP timeout（剩余时间压入 2s 下限）+ 超时后剩余模型继续尝试 + `_dispatch_provider_call` 不再否决放行
- **assistant 独立熔断器**：阈值 2（全局 5），60s 自动半开恢复首选模型
- **话题状态机**：连续切换不丢话题、摘要不串、end_seq 用真实 seq
- **冲突检测**：保守判定（宁漏报不误报）
- **批量 wait**：批处理一次性 wait 全部 futures（5 段最坏 50s→10s）

### 其他

- 校正日志可见：`📖 AC 校正` / `🤖 LLM 校正` 变化输出
- 面板追问间隔线（视觉聚焦）
- kb_listener select 替代阻塞 read（Ctrl+C 终端属性可靠恢复）
- 移除 asr-corrector 互斥（本地音频无剪贴板冲突）
- 测试 +96 用例（2,770→2,858），覆盖话题状态机/冲突/噪音门控/chunk 切片

协议版本 3.19（不变，CLI 命令集未变）。产品版本 3.24.3→**3.26.0**（补齐 3.25.0 未同步的 pyproject 快照）。

## v3.25.0 (2026-08-11)

meeting-live-assistant 本地音频 ASR — 直接采集麦克风 + FunASR Paraformer 实时转写，去除 vocotype 和剪贴板依赖。

### 背景

meeting-live-assistant 原本依赖 vocotype 第三方 App 进行语音采集和 ASR 转写，通过轮询 macOS 剪贴板获取结果。问题：① 依赖第三方 App 部署门槛高；② 剪贴板被覆盖会污染输入；③ 非跨平台；④ 与 asr-corrector 互斥（都独占剪贴板）。

### 新增：本地音频 ASR 引擎

- **新增文件** `_audio.py`（sounddevice 麦克风采集 16kHz）+ `_asr.py`（FunASR Paraformer VAD+ASR+标点）
- **模型**：复用 vocotype 已下载的 ModelScope 缓存（`~/.cache/modelscope/hub/models/iic/`），Paraformer-large-contextual（863MB）+ VAD（512KB）+ 标点（274MB），ONNX 推理
- **热词注入**：`data/assistant/asr_hotwords.txt`（618 词条，独立于 vocotype），ASR 阶段直接提升识别准确率
- **配置**：`app.json` → `assistant.asr` 段（mode / model_dir / hotwords_file / replace_dict_file / llm_correct_*）
- **CLI**：`--asr local|remote`（默认从配置读取），移除 `--fast-only`

### 代码隔离

- **完全独立于 iris.wiki.asr**：零 import 依赖
- `_corrector.py` 重写：自实现 Aho-Corasick 词典替换 + LLM 深度校正 + 上下文窗口
- 替换词典独立：`data/assistant/asr_replace_dict.json`（不再使用 asr-corrector 的 `data/asr_replace_dict.json`）
- 热词独立：`data/assistant/asr_hotwords.txt`（不再直接引用 vocotype 路径）

### 新增依赖

```toml
[project.optional-dependencies]
asr = ["funasr>=1.4", "onnxruntime>=1.19", "sounddevice>=0.5", "torchaudio>=2.0", "pyahocorasick>=2.0"]
```

### 测试

- 全量 2,762 通过，ruff 零告警
- 协议版本 3.18→3.19（新增 `--asr` CLI 参数，移除 `--fast-only`）
- 产品版本 3.24.3→3.25.0

---

## v3.24.3 (2026-08-11)

meeting-live-assistant 全面优化（13 项 / 14 文件）— 并发安全加固 + 信息完整性提升 + 质量天花板突破 + 工程卫生 + 性能架构优化。

### 1. 并发安全加固（P0）

- `_futures` 显式 `threading.Lock` 保护（poll 线程写 + worker 线程读/pop + P4-13 peek），锁顺序文档化（poll: `_cond` → `_futures_lock`，worker: 仅 `_futures_lock`）
- `_publish_prefetch` bare `except Exception: pass` 改为 `_logger.warning(exc_info=True)` 记录异常堆栈
- `_collect_results` 超时未完成的 future 显式 `cancel()` 释放线程池槽位

### 2. 信息完整性（P1）

- **积压丢弃段原文保留**：`MeetingState.dropped_texts`（上限 20 条，截断 200 字），`DocWriter` 渲染为 Obsidian `<details>` 可折叠附录
- **总结截断头+尾策略**：纯头部截断 → 保留开场 1000 字 + 尾部 3000 字（换行边界对齐），避免丢失会议后半程决策与结论
- **分析 Prompt few-shot 示例**：`meeting_live_analyze.md` 新增 1 个完整示例展示 key_points / decisions / risks / suggested_questions 边界

### 3. 质量天花板（P2）

- **LLM 语义关闭待解决问题**：新增 `resolved_questions` 字段（SegmentAnalysis），Prompt 传入当前 open_questions，LLM 标记已回答项 → `add_analysis` 双路径关闭（优先 fuzzy match + 精确匹配 fallback）
- **`_dedup_append` 模糊去重**：`difflib.SequenceMatcher` ≥ 0.85 阈值，短文本（<8 字）保持精确匹配防误伤

### 4. 工程卫生（P3）

- **AsrCorrector 公开 API**：新增 `push_context()` 公开方法（委托 `_push_context`），`CorrectorAdapter` 不再访问私有 API
- **结构化日志**：新文件 `_logging.py`，双 handler（文件 DEBUG 持久化 + 控制台 INFO stderr），所有 `print()` 替换为 `logging.getLogger("iris.assistant")`
- **段耗时元数据**：`VoiceSegment` 新增 `analysis_started_at` / `analysis_done_at`（`time.monotonic()` 时间戳）
- **面板统计增强**：`render_final` 新增 LLM 分析次数 / 总耗时 / 平均耗时统计行
- **测试适配**：`test_over_max_len_warns` capsys → caplog

### 5. 建议提问高温度独立生成（P3）

- 新模板 `meeting_live_suggest.md`（temperature=0.5）+ `FALLBACK_TEMPLATES` 兜底
- `SegmentAnalyzer.suggest_questions()`：仅采样段调用，deadline 预算检查（remaining ≥ 2s），失败静默降级保留原有 suggested_questions

### 6. 性能与架构（P4）

- **DocWriter 增量渲染缓存**：`_rendered_segments` 列表缓存段渲染块 → `_assemble_from_cache` 组装（header + cumulative + cached blocks + dropped），单段 O(1) 渲染；`render()` 保持静态全量渲染供测试
- **乐观并发批处理**：`_process_segment` 收集 N 段 deep/检索后 peek `_futures[N+1]`——若均已 done → `take_pending_if(N+1)` 原子消费 → `_process_batch` 双段 LLM 分析并发提交 pool → 按 seq 顺序落账

### 7. 遗留修复

- **双 Ctrl+C 穿透清理**：`run()` finally 块中 `signal.signal(SIGINT, SIG_IGN)` 屏蔽二次 Ctrl+C（与 asr-corrector 同模式）。Python 3.13 ssl 层在 HTTP 阻塞 I/O 中收到 SIGINT 时会重抛 KeyboardInterrupt，`SIG_IGN` 彻底阻止穿透。退出总结 LLM summarize 加 try/except 兜底

### 测试

- 全量 2,762 通过（unit 1,417 + integration 240 + 根目录 1,105），ruff 零告警
- 协议版本 3.18（不变，无新增 CLI 命令/参数）

---

## v3.24.2 (2026-08-11)

asr-corrector 写回路径修正（真机验证驱动）— 取消 Cmd+A 全选覆盖，全场景恢复逐字符 Delete。

### 问题

v3.24.0/v3.24.1 真机验证中发现两个写回问题：
- **长文本文本重复**：Cmd+A 全选覆盖在不同 App（聊天输入框/浏览器文本框等）中行为不一致，可能选不中 vocotype 写入的文本区域，导致原文残留 + 校正文本追加 = 文本重复
- **短文本逐字符删除可靠**：Cmd+A 的唯一优势是长文本 O(1) 速度，但可靠性代价太高

### 改动

- `_replace_text_in_place`：取消 Cmd+A 分支，全场景统一走逐字符 Delete + Cmd+V 粘贴（唯一跨 App 可靠的方式）；timeout 按 100ms/字校准，250 字长文本约 25s

### 测试

- 适配 `test_long_text_backspace_delete`（长文本验证逐字符删除而非 Cmd+A）

---

## v3.24.1 (2026-08-11)

asr-corrector 写回修正（真机验证驱动）— full 模式跳过词典写回仅 LLM 一次输出。

### 问题

v3.24.0 真机验证中发现两个问题：
- **两次写回闪烁**：full 模式下词典先写回文档、LLM 精修后再写回 → 用户看到两次校正输出而非最终结果
- **短文本 Cmd+A 不可靠**：Cmd+A 在 vocotype 写入的文本框中不生效 → 不删除前文

### 改动

- `corrector.py` `_tick`：full 模式跳过词典写回（仅更新 `_last_corrected` 防重入），LLM 精修后统一一次写回；LLM 写回快照修正为 `current_text`（文档实际内容仍是原始转写）
- `_replace_text_in_place`：≤120 字恢复逐字符 Delete（精准），>120 字保留 Cmd+A 兜底

### 测试

- `test_short_text_backspace_delete`（短文本验证逐删）+ `test_long_text_select_all`（长文本验证全选）

---

## v3.24.0 (2026-08-11)

meeting-live-assistant × asr-corrector 全面优化（26 文件 / +733 -190 + 测试 +23）：写回机制重构 + 反馈管线时序修正 + 交叉冲突防护 + 预取原子化 + LLM 调用治理。

### 1. 背景

两个模块深度审查（逐文件 + 竞态验证）发现的真实问题：

- **剪贴板写回静默截断文档**：逐字符 Delete 键删除 + 5s 超时，100+ 字转写必超时且 `except Exception: pass` 静默吞错；`_last_corrected` 已先置 → 永不重试，文档残缺零报错
- **LLM 写回跨句损坏**：代际检查在 LLM 返回之后、写回之前，与下一 tick 的词典替换存在竞态窗口（缓存命中时概率不低）
- **反馈反向优化全部失效**：feedback 应用在 `generate_misreadings` 之前 → 补充热词 100% 丢失、提升映射被整体覆盖、僵尸淘汰恒空（`mis_asr` 尚未填充）
- **替换词典交叉冲突**：误识别词 == 其他正确术语（音近人名）→ 替换误伤真实人名
- **assistant 预取双跑竞态**：`submit` 与 `_prefetch` 之间无锁窗口，worker 抢跑 pop 空 → 现场重提 + poll 再提 → 同一段 deep/检索各跑两遍
- **LLM 输出无幻觉拦截**：长度启发式拦不住答非所问的幻觉输出整段替换文档

外加 P2：热键监控器 join(2s) 白等 + 唤醒错误 run loop、热词/误识别生成 LLM 无 `_deadline` 且并发无上限、`_MAX_ASR_LENGTH=500` 无配置且与 assistant 不对称、僵尸判定无时间窗（生成→淘汰→再生成振荡）、`[手动]` 前缀与反馈解析器不兼容等。

### 2. 改动

**写回机制重构（Cmd+A 覆盖 + 快照校验）**：`_replace_text_in_place(corrected, raw_text) -> bool` —— 稳定轮询后校验剪贴板仍等于原文（文档内容就是这段转写才允许全选覆盖），Cmd+A 全选 → Cmd+V 覆盖粘贴替代逐字符删除（长文本毫秒级完成，超时截断根除）；两处调用适配（corrector 词典写回 / LLM 精修写回）改为**成功后才更新 `_last_corrected`**（失败保留旧值 → 下条输入自然重试自愈），失败打印告警；LLM 写回快照 = `snap_fast`（文档实际内容）→ 竞态窗口内剪贴板已是新文本，快照校验拦截，不触碰文档。

**反馈管线时序修正**：`_wiki.py` 中 feedback 块移到 `generate_misreadings` 之后（提升映射不再被整体覆盖、僵尸淘汰面对已填充规则），热词文件写盘移到 feedback 之后统一写盘（补充热词真正落盘）；`prompt_optimizer` 移除 `provider` 死参数、`hotwords` 真正使用（新增「## 高频词」段，top 40）；僵尸判定加 `history_rules` 时间窗（仅上次部署词典中已有规则参与淘汰，防振荡）；`[手动] ` 前缀与 `[LLM] ` 一致剥离；`corrections_applied` 非 list 脏数据防御。

**交叉冲突防护**：`format_replace_dict` 构建全部术语规范化集合，误识别词与任一正确术语重合（`normalized_key`）即跳过并告警；`analyze_dict_quality` 的 `dangerous_mappings` 新增交叉冲突项（生成前可见）。

**assistant 预取原子化**：`MeetingSession.submit` 新增 `on_publish` 临界区回调（notify 前执行）——fast 校正移到锁外、futures 注册与 pending 设置原子 → worker 取段时 futures 必已注册（双跑消除），清理循环随临界区同步消除 dict 迭代竞态；`suggest_every` 取模改 `(seq-1) % N`（首段保留建议提问——会议开场引导）。

**热键监控器 Event 化**：`_HotkeyMonitor.start()` 用 `_ready` Event 替代 `join(2s)`（成功启动零等待）；tap 线程保存自身 run loop 引用，`stop()` 唤醒正确线程（原唤醒主线程 loop 无效）。

**LLM 调用治理**：hotwords/extractor 的 `provider.generate` 补 `_deadline`（90s 批次预算）+ 并发上限 4；extractor 的 `executor.map` 改 `as_completed` + 超时后 `wait(30s)` 有残批收尾（渲染前结果确定）；误识别回显匹配规范化（`normalized_key`，大小写/空格差异不再丢整条）；corrector LLM 输出加相似度门槛（`difflib` ratio ≥ 0.5，幻觉降级为词典结果）。

**长度上限配置化**：`AsrCorrector(max_asr_length=500)` + CLI `--max-asr-length`（优先级 CLI > profile > 默认 500），corrector 场景可对齐 assistant 的 2000 覆盖长语音。

**杂项**：deque 快照迭代（`_build_context_block` 并发 append 不再抛 RuntimeError 静默降级）；`released_at=0` 日志显示 `—`；`_pid_alive`/`_probe_running` 加 ps 命令行校验（防 PID 复用误判阻塞启动）；`version.py` 首次生成按 bump 类型（major→1.0.0 / minor→0.1.0，不再固定 0.0.1）；`formatter.write_text` 改 tmp+os.replace 原子写。

### 3. 测试

- 新增/更新 +23：clipboard（Cmd+A/Cmd+V 断言、快照不符返回 False、osascript 异常返回 False）、live（worker 取段原子可见 futures、首段保留建议提问、stale 清理适配）、session（on_publish 临界区顺序、异常传播锁无泄漏）、formatter（交叉冲突跳过 ×2）、feedback（history_rules 时间窗 ×3、`[手动]` 前缀、无历史降级）、prompt_optimizer（高频词段 ×3、provider 移除）、corrector（相似度门槛三态：幻觉降级/润色通过/长度炸弹、pid 复用误判 ×2）。
- 验证：unit 全量 **1,416 通过**（+23）；integration e2e 全过；ruff 通过（改动文件）。

### 版本升级

| 版本 | 值 | 理由 |
|------|:---:|------|
| 产品版本 | 3.23.3 → **3.24.0** | 两个模块全面优化（写回/管线/竞态/LLM 治理） |
| 协议版本 | 3.17 → **3.18** | 新增 `--max-asr-length` CLI 参数 |

---

## v3.23.3 (2026-08-10)

meeting-live-assistant 全量优化（21 文件 / +700 -100 + 测试 +34）：双段流水线 + 检索 deadline + 退出加固 + 结束总结 + 互斥对称。

### 1. 背景

v3.23.0 实时会议助理上线后全量体检（代码审查）发现的真实问题：

- **退出竞态**：Ctrl+C 后 worker join 仅 5s，而单段处理最长 ~25s（并行窗 10s + 分析 deadline 15s）→ 尾段几乎必丢；主线程 force rewrite 与存活 worker 并发写**同一个 .tmp 文件** → 文档可能损坏
- **`pool.shutdown(wait=True)` 可永久阻塞**：检索链路 `LLMQueryPlanner._call_llm_enhance` 是全链路唯一无 `_deadline` 的 LLM 调用，provider 挂起 → 池槽占死 + 退出卡死
- **>500 字长段静默丢弃**：`_is_asr_text` 上限 500 与 v3.22.5 的 120s 长语音支持矛盾，且助理侧零日志
- **互斥不对称**：asr-corrector 启动不探测 meeting-live-assistant（反向有探测）
- 同分钟重启覆盖文档 / 段异常不落账 / 启动幽灵段 / 相同文本永久去重 / 每段 3 次 LLM 串行 ~25s

### 2. 改动

**双段流水线（预取预跑）**：`_prefetch`（poll 线程）提交段后立即 fast 校正入窗 + 提交 deep/检索 futures（`_futures` 按 seq 登记，worker 消费后 pop）；段 N 分析期间段 N+1 的深度校正与检索已在池中 → 每段关键路径 ~25s → ~15s 且深度重叠。短段门控（`short_segment_chars=15`）与 `--fast-only`：确认语/快速模式跳过全部 LLM，`analysis_status="skipped"` 直接落账。

**退出路径加固**：`run()` finally 按「request_stop → worker.join(27s 覆盖分析 deadline) → 会议总结(10s deadline，失败跳过) → force rewrite（无并发写）→ pool.shutdown（有界返回）」顺序执行；DocWriter 原子写改唯一 tmp（tempfile）+ 实例 RLock，并发写不可能损坏。

**会议结束自动总结**：新模板 `templates/prompt/meeting_live_summary.md`（+ prompting.py 同构兜底），`SegmentAnalyzer.summarize(state)` 退出时一次 LLM → `MeetingState.summary` → 文档「📝 会议总结（AI 生成）」区（会议累计之后）；失败自动跳过。

**检索 deadline（根治挂起/卡死）**：`LLMQueryPlanner.enhance(_deadline=None)` 透传 → `provider.generate(_deadline=...)`（默认 None 不影响 QA 主路径）；`EnhancedRetriever.search(_deadline)`；`RetrieverAdapter.search` 传 `now+8s`。

**采集增强**：`max_segment_chars=2000` 覆盖 120s 长语音（超长警告「请分段说」）；首 poll 预读吞存量（抑制启动幽灵段）；`dedup_window_seconds=30` 限时去重（重复说同一句不再丢）。

**杂项**：对称互斥（corrector `run_forever` 启动前 `_pid_alive` 探测 meeting-live-assistant）；文件名带秒（同分钟重启不覆盖）；`_process_segment` phase 守卫（deep 异常→fast、检索异常→[]、落账异常→日志，段不丢）；`suggest_every=3` 建议提问间隔化；面板首帧「等待语音…」；最终帧含总结状态。

### 3. 测试

- 新增/更新 +34：clipboard（max_len/幽灵段/去重窗口）、live（短段门控/fast_only/预取消费/stale 清理/deep 异常落账/suggest_every/退出总结三态）、analyzer（summarize 成功/失败/空结果）、doc_writer（总结区/skipped 文案）、models（新字段默认值）、corrector（`_pid_alive` 四态）、planner（`_deadline` 透传/默认 None）、e2e（`--fast-only` 解析 + pending 槽排空语义修正）。
- 验证：unit 全量 **1,393 通过**（+31），integration 240（+1），根目录 1,114（+2），合计 2,747 全过；ruff 通过（改动文件）。

### 版本升级

| 版本 | 值 | 理由 |
|------|:---:|------|
| 产品版本 | 3.23.2 → **3.23.3** | meeting-live-assistant 全量优化 |
| 协议版本 | 3.16 → **3.17** | 新增 `--fast-only` 参数（沿用 v3.20.0 先例） |

---

## v3.23.2 (2026-08-10)

wiki-update 备份文件全链路过滤（5 文件 / +11 -4 + 回归测试 3 个）。

### 1. 背景

wiki-update 更新页面前生成备份文件 `{stem}.bak.{n}.md`（generator.py `_backup`），这些备份被 5 处扫描/统计/检索逻辑计入，造成数据污染：

- **WikiSearcher._load_pages**：检索结果混入备份文件（内容与现版页面重复）
- **navigation.lint_wiki**：各类型页面计数虚高
- **WikilinkInjector 索引**：备份文件标题进入候选（噪音候选，v3.22.1 的噪音过滤功亏一篑）
- **helpers._build_status_payload**：`status` 的 wiki_page_count 虚高
- **ReminderEngine**：备份页含旧指纹且源过期 → 产生重复「项目停滞」信号

### 2. 改动

统一按 `".bak." in p.stem` 过滤（与 `context_loader.py` / `person_enricher.py` 既有的备份过滤模式一致）：

- `wiki/searcher.py`：`_load_pages` 过滤 `*.bak.*.md`
- `wiki/navigation.py`：`lint_wiki` by_type 计数过滤
- `wiki/wikilink_injector.py`：索引构建跳过备份文件
- `app/cli/helpers.py`：`_build_status_payload` wiki_page_count 过滤
- `analysis/reminders.py`：项目页扫描跳过备份文件

### 3. 测试

- 回归测试 +3：`test_wikilink_injector.py`（索引跳过备份，正常页仍索引）、`test_reminders.py`（备份不产生第二个停滞信号）、`test_wiki_searcher.py`（检索跳过 .bak 且 index/changelog 仍排除）。
- 验证：unit 全量 **1,362 通过**（+2），integration 239（+2），合计 2,713。

### 版本升级

| 版本 | 值 | 理由 |
|------|:---:|------|
| 产品版本 | 3.23.1 → **3.23.2** | wiki-update 备份文件 5 处污染修复 |
| 协议版本 | 3.16（不变） | 无命令变更 |

---

## v3.23.1 (2026-08-10)

遗留修复 + 使用指南（4 文件 / +311）。

### 1. 背景

v3.23.0 发布后发现两个遗留问题：asr-corrector 的 Ctrl+C 在 Python 3.13 下可能失效（与会议助理同款的 SIGINT 问题）；`scripts/verify_hotkey_inject.py` 验证脚本未纳入版本控制。

### 2. 改动（文件路径）

- **asr-corrector Ctrl+C 修复**（`src/iris/wiki/asr/corrector.py`）：Python 3.13 默认 SIGINT 处理无法中断 `time.sleep`（主线程睡眠时不抛 KeyboardInterrupt，进程对 Ctrl+C 无反应、pid 文件不清理）→ `run_forever` 显式注册 `signal.signal(SIGINT, raise KeyboardInterrupt)`。真机验证：SIGINT → 「校正引擎已停止」→ pid 清理
- **`scripts/verify_hotkey_inject.py` 纳入版本控制**：CGEventPost 热键注入验证工具（端到端测试/复现 vocotype 按住说话，须 `--keycode 61` 右 Option）；补充「纯修饰键热键注入左 Option 无反应」实测提示
- **使用指南 `docs/meeting-live-assistant-usage.md`**（按 asr-corrector-usage.md 惯例）：快速开始 / 命令 / 前置条件 / 配置 / 工作链路 / 面板说明 / 过程文档 / 常见问题；README 补链接

### 3. 测试

无新增用例（行为修复）：ASR 相关 194 个 + 全量 2,708 通过（1 个 feed 既有失败与本次无关）。

### 版本升级

| 版本 | 值 | 理由 |
|------|:---:|------|
| 产品版本 | 3.23.0 → 3.23.1 | 修复 asr-corrector 3.13 SIGINT + 工具脚本纳入版本控制 |
| 协议版本 | 3.16（不变） | 无命令变更 |

---

## v3.23.0 (2026-08-10)

实时会议助理 `iris meeting-live-assistant`：会议中实时提炼要点/风险/决策点并提示关键提问（23 文件 / +2,080）。

### 1. 背景

会议中语音信息密度高、转瞬即逝。需要一种「会议当下」的实时助理：逐段转写 → 校正 → 结合知识库分析 → 提示值得追问的问题，同时把过程实时写入 Markdown 文档，会后直接拿到完整记录。与 `transcribe-meeting`（事后批量）互补；与 `asr-corrector` 运行时互斥（独占剪贴板）。

### 2. 改动（文件路径）

- **新模块 `src/iris/assistant/`（9 文件）**：`models.py`（VoiceSegment/SegmentAnalysis/MeetingState/AssistantConfig Pydantic 模型）；`_clipboard.py`（剪贴板轮询 + vocotype 特征判定，复用 corrector `_is_asr_text`/`_looks_like_written_chinese`/`_clipboard_has_rich_text`）；`_corrector.py`（包装 AsrCorrector 双通道：词典 fast 毫秒级 + LLM deep 8s 内部降级 + 上下文入窗）；`_retriever.py`（包装 EnhancedRetriever，构造/查询失败优雅降级）；`_analyzer.py`（LLM 结构化分析：要点/风险/问题/决策点/建议提问，15s deadline + 容错归一化 + 失败降级）；`_session.py`（积压丢弃状态机：Condition + 单槽 pending，处理中 submit 覆盖旧段，dropped_count 累积）；`_doc_writer.py`（过程文档原子重写：frontmatter + 会议累计区 + 逐段记录，tmp + os.replace）；`_panel.py`（ANSI 清屏整帧终端面板，stdout 独占、日志走 stderr）；`live.py`（主编排：`_probe_running` 只读互斥探测 + ProcessRegistry 防重复 + ThreadPoolExecutor(2) 并行深度校正与检索 + 显式 SIGINT handler 保证 3.13 Ctrl+C 可靠退出）
- **CLI 注册（3 文件）**：`src/iris/app/_cli_main.py`（COMMANDS 64→65）、`src/iris/app/cli/_handlers/_assistant.py`（handler + ASSISTANT_HANDLERS）、`src/iris/app/cli/handlers.py`（聚合）；`--output` 共用参数
- **配置（2 文件）**：`src/iris/config/models.py`（AppConfig 加 `assistant` 段）、`config/app.json.example`（output_dir/top_k/llm_model/poll_interval/doc_rewrite_every）
- **模板（2 文件）**：`templates/prompt/meeting_live_analyze.md` + `src/iris/utils/prompting.py` FALLBACK_TEMPLATES 兜底
- **文档**：`docs/meeting-live-assistant-design.md`（方案设计 v1.0，13 项需求冻结）

### 3. 测试

新测试 +63（unit +56：models 11 / session 9 / clipboard 6 / analyzer 11 / doc_writer 10 / live 9；integration +7 端到端：两段全链路、LLM 降级、互斥启动、CLI 注册）。验证：新增 63 全过，unit 全量 1,360（1 个 feed 既有失败与本改动无关），integration 全量 237 全过；真机冒烟：启动 → SIGINT 优雅退出（统计帧 + pid 清理 + 文档保留），asr-corrector 在跑时让位。

### 版本升级

| 版本 | 值 | 理由 |
|------|:---:|------|
| 产品版本 | 3.22.5 → 3.23.0 | 新增实时会议助理功能 |
| 协议版本 | 3.15 → 3.16 | 新增 meeting-live-assistant 命令 |
| 数据版本 | app 3.4 → 3.5 | 新增 assistant 配置段（output_dir/top_k/llm_model/poll_interval/doc_rewrite_every），与 v3.19.26 reminders 段先例一致 |

---

## v3.22.5 (2026-08-10)

ASR 校正引擎热键门控修复：长语音不再被跳过（2 文件 / +215 -4）。

### 1. 背景

用户按住热键让 vocotype 输入 1 分多钟语音，转写结果写入剪贴板后被 asr-corrector 跳过：

```
[Iris] 📋 剪贴板变化 (19 字): 下半年的话，还是取得了非常不错的成绩。
[Iris] ⏭ 跳过：不在监听窗口 (held=False, released_at=0.0, elapsed=1669928.18s)
```

两个叠加问题：
- **热键监听失效即全跳过（P0 bug）**：CGEventTap 无事件流入（辅助功能权限缺失等）时 `start()` 返回 False，但 `run_forever` 只打印警告未置空监听器；`_tick` 门控按「配置了热键（mask>0）」而非「监听器可用」判定 → `in_listen_window` 恒 False → 此后所有剪贴板变化一律跳过。设计意图的「降级为内容特征判定」分支只覆盖热键配置为空的情况，没覆盖启动失败。
- **3 秒监听窗口装不下长语音（设计缺陷）**：vocotype 为「松开热键后才开始转写」，1 分钟语音的转写+写剪贴板耗时远超固定 `_LISTEN_WINDOW_SEC = 3.0`，即使热键正常也会被跳过。

### 2. 改动（`src/iris/wiki/asr/corrector.py`）

- **门控降级修复**：`run_forever` 中 `CGEventTap.start()` 失败时置空 `self._hotkey_monitor`（并提示权限）；`_tick` 门控判定从 `self._hotkey_mask > 0` 改为 `self._hotkey_monitor is not None`——监听器不可用时放行，改由内容特征判定（`_is_asr_text` + 富文本检查）兜底。
- **长语音窗口**：新增 `_listen_window_sec()` = `max(3s, min(按住时长, 120s))`；`_HotkeyMonitor` 记录按下时刻（flagsChanged / keyDown 分支）并暴露 `hold_duration` 属性。1 分钟语音 → 释放后 60s 内的剪贴板变化仍被处理。

### 3. 测试

- `tests/unit/test_asr_corrector.py` +13 用例（3 个新测试类）：`TestListenWindow`（基础 3s / 长语音放宽 / 120s 上限截断）、`TestHotkeyMonitorHoldDuration`（按住时长计算）、`TestListenWindowGateFallback`（监听器不可用降级放行 / 可用且超窗口仍跳过 / 长语音窗口内放行 / 超过 120s 上限后跳过）。
- 验证：全部 ASR 相关测试 183 个 + 单元测试全量 **1,304 用例全通过**（unit 1,291 → 1,304）。

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.22.4 | **3.22.5** | ASR 校正热键门控 P0 bug 修复 + 长语音窗口 |
| 协议版本 | 3.15 | 3.15（不变） | 无新增 CLI 命令 |

---

## v3.22.4 (2026-08-10)

周报提取主题日期不一致自动标注（2 文件 / +60 行）。

### 1. 背景

提取某周成员周报时发现：团队成员 08-07 发送的周报邮件主题仍写「20260731」（复制上周标题未改日期），归档后「邮件信息」栏主题日期与实际发送日期矛盾，易误读为错误周期。

### 2. 改动（`scripts/extract_weekly_reports.py`）

- 新增 `WeeklyReportMarkdownGenerator._subject_date_mismatch_note()` 静态方法：从主题中提取 `YYYYMMDD` / `YYYY-MM-DD` 日期（正则，兼容时区），与邮件实际发送日期比较，不一致时生成标注文本。
- `generate_content` 邮件信息栏集成：不一致时追加 `- **⚠️ 主题日期与发送日期不一致**: 主题标注 X，实际发送 Y（可能是复制标题未改日期）`；一致或无日期时不加注（零噪音）。
- 已生成的对应归档文件同步加注（数据文件，不入库）。

### 3. 测试

- `tests/test_weekly_report_extract.py` +4 用例（`test_subject_date_mismatch_note_detects` / `consistent_returns_none` / `generate_content_annotates_mismatch`），文件 12 → 16 用例。
- 验证：全量 2,630 → **2,633 用例全通过**（unit 1,291 / integration 230 / 根目录 1,112）。

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.22.3 | **3.22.4** | 周报提取标注增强 |
| 协议版本 | 3.15 | 3.15（不变） | 无新增 CLI 命令 |

---

## v3.22.3 (2026-08-07)

知识库全面体检修复：索引死数据 45% + 知识图谱 LLM 边清零（5 文件 / +152 -6）。

### 1. 检索索引死数据修复（`chunker.py`）

- **Bug**：`_build_chunks_from_scan` 的 `if deleted_paths or reused_documents > 0:` 分支本意是「增量模式保留未变更旧 chunk」，但全量重建（`deleted_paths` 为空且 `reused>0`）也会进入，把已删除/已归档迁移文档的旧 chunk 全部加回 — 死数据随每次全量重建累积。实测 chunk_summary 中 **4,636 条死 chunk（占 45.1%）**，多为 v3.21.1 `YYYY/` 归档迁移前的旧扁平路径残留，向量索引与 BM25 同步污染，检索候选近半是已删除文档内容。
- **修复**：该分支增加 `incremental` 条件（`_build_chunks_from_scan` 新增参数，三个 build 方法透传）。
- **重建验证**：chunk 10,290 → **5,939**（死数据清零）、向量 10,321 → **5,939**（与 chunk 完全一致，清除 31 条多余残留）、覆盖率 201.7% → **100%**。

### 2. 知识图谱 LLM 边清零修复（`graph.py`）

- **Bug**：`extract_relations` 末尾 `self._edges = wikilink_edges + all_new_edges` — 增量刷新（`full=False`）只保留本次重提取页面的 LLM 边，未重提取页面的旧 LLM 边全部丢弃（8/3 提取 592 条后 1 分钟内即被一次增量刷新清零；v3.22.1 只修了全量模式的去重基准，未覆盖此路径）。
- **修复**：合并时保留未被本次提取覆盖的旧 LLM 边（同 key 以新提取为准，不重复）。
- **恢复**：从 `relations/` 缓存零成本恢复 591 条 LLM 边；增量刷新验证 591 → **633**（新增 42 条且旧边全保留，不再丢失）。

### 3. deep-eval CLI 参数补齐（`_cli_main.py`）

- `--page-filter` / `--sample-rate` 在 handler 已实现（`getattr`）但 argparse 未注册 — skill/CLAUDE.md 文档承诺的用法一直无法执行，补齐对齐。

### 4. 回归测试

- 新增 `tests/unit/test_chunker_full_rebuild.py`（2 用例：全量重建丢弃死路径 / 增量保留未变更并清理 deleted）+ `tests/integration/test_graph.py` `TestGraphLlmEdgePreserve`（2 用例：增量保留旧 LLM 边 / 全量同 key 以新提取为准）。
- 验证：单元测试 1,289 → **1,291 全通过**。

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.22.2 | **3.22.3** | 两个 P0 数据质量 bug 修复 |
| 协议版本 | 3.15 | 3.15（不变） | 无新增 CLI 命令（deep-eval 参数为已有命令补齐） |

---

## v3.22.2 (2026-08-04)

wikilink 注入残留清理（2 文件 / +7 -34）。

### 1. 过时注释修正

- **`feishu/chat_digest.py`**：生成输出注释「含 frontmatter + wikilink 注入」修正为「注入 frontmatter 元数据」。
- **`scripts/extract_weekly_reports.py`**：`generate_content` docstring 与调用点注释移除「wikilink 注入」表述（v3.21.0 收敛后已无实际注入，注释残留误导）。

### 2. wiki_root 死参数链删除

- **`chat_digest.py`**：删除 `_build_markdown` 的 `wiki_root` 参数（函数体内未使用）、`_resolve_wiki_root_safe()` 方法及调用点传参；**保留** `self._wiki_root` 字段与 `_resolve_wiki_root()`（`_load_wiki_context` 加载 Wiki 上下文供 LLM 提炼，真实用途）。
- **`extract_weekly_reports.py`**：删除 `__init__`/`generate_content` 的 `wiki_root` 参数、`self.wiki_root` 字段、main 中 `wiki_root` 初始化与兜底加载块（`if bundle is None` + `bundle.wiki` 提取）及构造传参，共 7 处。

### 3. 验证

- 相关测试（chat_digest / weekly_report_extract / frontmatter）52 个全部通过；语法检查 OK。

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.22.1 | **3.22.2** | 代码清理（注释 + 死代码） |
| 协议版本 | 3.15 | 3.15（不变） | 无新增 CLI 命令 |

---

## v3.22.1 (2026-08-03)

Wiki 发现噪音过滤 + 知识图谱全量重建边去重修复（3 文件 / +76 行）。

### 1. Wiki 候选发现噪音过滤（`discovery.py`）

- **新增 `is_noise_candidate()`**：过滤周报模板固定章节标题（「本内容由AI」「💼 本周工作」「下周计划」「关键指标/数据」等 10 个固定文本 + 6 个 emoji 前缀）。
- **集成到 `discover()` 流水线**：在 `cluster_and_resolve` 之后过滤噪音候选，与 `suppress_path_concentrated_noise` 互补。

### 2. 知识图谱全量重建修复（`graph.py`）

- **Bug 修复**：`full=True` 全量重建时，去重基准 `base_edges` 只保留 wikilink 边。旧逻辑将全部 `self._edges`（含历史 LLM 边）传入 `extract()` 作为去重基准 — 旧 LLM 边既参与去重（新提取相同边被跳过）又被下方过滤丢弃，导致每次全量重建后 LLM 关系边数逐次退化。
- **修复后**：`base_edges` 根据 `full` 参数区分 — 全量重建时只保留 wikilink 边（保留结构语义），增量更新时保留所有旧边。

### 3. 测试

- 新增 `TestNoiseCandidateFilter` 类（`test_wiki_discovery.py`）：参数化噪音过滤测试 + 真实标题保留测试 + `discover()` 集成过滤验证（+50 行）。

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.22.0 | **3.22.1** | Bug 修复 + 小功能增强（Wiki 噪音过滤） |
| 协议版本 | 3.15 | 3.15（不变） | 无新增 CLI 命令 |

## v3.22.0 (2026-08-02)

合并 0802-alpha → main — 开源信息泄露治理全库脱敏（40+ 文件）。

### 1. 敏感默认值配置化（生产代码）

- **`IRIS_BOT_USER_ID` 真实 open_id 改环境变量**（`feed/_feishu_bridge.py` / `feed/_dispatcher.py` / `feed/feed_pipeline.py`）：未配置时跳过飞书 Bot 推送（不再硬编码真实 open_id）。
- **团队名单与 `dept_op_keyword` 默认值清空**（`analysis/_biweekly_collector.py` / `feed/_okr_loader.py` / `feed/feed_config.py`）：`_DEFAULT_TEAM_OKR_NAMES` 与 `dept_op_keyword` 默认空，改由 `app.json` 的 `app.biweekly_report.team_okr_patterns` / `dept_op_keyword` 配置驱动；显式写 `null` 时按空串处理（null 防御，修复脱敏引入的崩溃缺陷）。
- `core/frontmatter_batch.py` / `wiki/asr/*` / `wiki/wikilink_injector.py`：内部业务词与示例泛化。

### 2. 全库泛化（文档与模板）

- **真实人名 → 通用占位**：多名团队成员姓名替换为「本人/团队成员/负责人」等通用表述。
- **企业邮箱 → `example.com`**：企业域名全库替换。
- **真实 OKR/项目名/业务指标 → 通用词**：内部项目名与业务指标替换为「图像验证技术/硬件检测/质量指标」等（`templates/prompt/biweekly_*.md` / `misreadings.md` / `generate_person.txt`）。
- **Skill 文档重写**：iris-okr-check KR 检索词表、iris-feed dry-run 示例、iris-wiki 示例整体替换。
- **DESIGN-feed-collect.md / CHANGELOG.md 二次脱敏**：历史条目中残留的飞书 ID/群名/成员数/内部项目名清理。

### 3. 测试断言同步（61 文件）

- 真实人名/邮箱/OKR 断言 → 通用占位断言；新增 `test_feed_okr_loader.py` 配置驱动用例（72 行变更）。

### 4. 合并冲突解决（1 处）

- `.claude/skills/iris-okr-check/SKILL.md`：合并保留 main 侧「01-目标管理 按年归档 `YYYY/` 子目录」路径修复 + alpha 侧「本人姓名」泛化，两侧意图均保留。

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.21.1 | **3.22.0** | 安全治理 feature 合入（敏感配置化 + 全库脱敏） |
| 协议版本 | 3.15 | 3.15（不变） | 无新增 CLI 命令 |

## v3.21.1 (2026-08-02)

SOURCE 归档适配全面修复 — 双周报文件名日期前缀 + 递归查找修复 + Skill 文档 SOURCE 路径更新。

### 1. Bug 修复（3 项）

- **双周报文件名改为日期前缀**（`cli/_handlers/_content.py`）：`_build_biweekly_filename()` 生成 `{YYYYMMDD}-双周报-w{week}-{author}.md`（日期前缀），`resolve_source_archive_path` 正则 `re.match(r"(\d{4})(\d{2})\d{2}-")` 正确匹配 → 双周报归档到 `06-我的周报/YYYY/` 而非 flat。联动：`_biweekly_collector.py` glob 更新为 `rglob("*双周报-*.md")`（兼容新旧格式）；测试断言同步更新。
- **会议纪要刷新脚本递归查找**（`scripts/refresh_meeting_minutes.py`）：`find_source_matches()` 从一层 `iterdir` 改为 `rglob`，已归档到 `05-会议纪要/YYYYMM/` 的纪要可正确备份/去重。
- **风格源文件递归查找**（`analysis/service.py`）：`_stage0b_load_style()` 从扁平 `source_root / "06-我的周报" / style_from` 改为 `report_dir.rglob(style_from)`，`YYYY/` 子目录中的历史双周报可被找到并用作风格参考。

### 2. 脆弱点加固（2 项）

- **feed 简报生成**（`feed/_brief_generator.py`）：`generate()` 使用 `resolve_source_archive_path(self._source_root, "09-工作简报", filename)` 替代硬编码 `exec_date[:6]`，配置驱动；dry-run 保留手动路径避免 mkdir。
- **成员周报提取**（`scripts/extract_weekly_reports.py`）：`_resolve_output_dir` 文档更新，注释与 `config/source_archive.json` 一致性。

### 3. 死代码清理

- 移除 `transcribe_meeting/pipeline.py` 中 `_resolve_source_dir` 和 `_resolve_routed_source_dir` 两个扁平路径函数（零调用者，若复用会写出错）。

### 4. Skill 文档 SOURCE 路径更新（5 文件 / 18 处）

- **iris-okr-check**：OKR 来源/输出/查找路径加 `YYYY/`；5 个数据源目录表加归档子目录列（`06-我的周报/YYYY/`、`05-会议纪要/YYYYMM/`、…）
- **iris-feed**：`09-工作简报/YYYYMM/`、`01-目标管理/YYYY/`
- **iris-report**：`06-我的周报/YYYY/`、`01-目标管理/YYYY/`；`--style-from` 示例更新
- **iris-feishu-import**：路由表追加 `YYYYMM/` / `YYYY/` 归档子目录列
- **iris-meeting**：路由表追加归档子目录列

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.21.0 | **3.21.1** | 3 项 Bug 修复 + 2 项加固 + 死代码清理 + Skill 文档更新 |
| 协议版本 | 3.15 | 3.15（不变） | 无新增 CLI 命令 |

## v3.21.0 (2026-08-02)

批量 frontmatter 补全命令 + wikilink 注入收敛 + 周报按月归档 — SOURCE 文档元数据工程。

### 1. 新增 `frontmatter-batch` 命令（批量 frontmatter 补全）

- 新模块 `core/frontmatter_batch.py`（~610 行）：对 SOURCE 目录下 Markdown 文档批量注入 YAML frontmatter
  - **正则快速通道（零 LLM 成本）**：date（文件名 YYYYMMDD 前缀）/ title（首个 `#` 标题）/ type（9 类目录映射）/ updated，周报作者/邮箱、我的周报 period、会议 participants 等目录特有字段按正则提取
  - **LLM 深度通道**：按 9 类目录字段映射（`CATEGORY_FIELDS`，01~09 各配专属字段）提取 author / participants / period / source_url / version 等，`temperature=0` 输出严格 JSON，字段不覆盖已有值
  - **wikilink 注入（可选）**：懒初始化 `WikilinkInjector`，注入 `[[wikilink]]` 交叉链接
  - **备份/恢复**：处理前自动备份至 `SOURCE/_frontmatter_backup/{ts}/`，支持 `--list-backups` / `--restore` 一键回滚
  - **幂等安全**：已有 frontmatter 默认跳过（`--force` 覆盖）
- 新 handler `app/cli/_handlers/_frontmatter.py`；参数：`--source-dir`（可多次指定，默认全部 9 目录）/ `--no-llm` / `--no-wikilink` / `--no-backup` / `--list-backups` / `--restore` / `--dry-run` / `--force`
- 协议版本 3.14 → 3.15（新增 CLI 命令）

### 2. wikilink 注入收敛

从 4 个管道（`feishu-doc-convert` / `chat-digest` / `transcribe-meeting` / `extract-weekly-reports`）移除 wikilink 注入，统一由 `frontmatter-batch` 按需注入 — 管道输出专注 frontmatter 元数据，交叉链接走批量命令，减少管道耦合与重复代码。

### 3. 周报按月归档

`extract-weekly-reports` 输出自动归入 `YYYYMM` 月份子目录（`_resolve_output_dir`，不存在自动创建），对齐 SOURCE 月度归档策略。

### 4. 双周报 frontmatter 注入

`build-biweekly-report` 输出注入 title / date / type / period / author；`analysis` 服务新增 `period` 字段回传。

### 5. 测试

- 新增 `test_frontmatter_batch.py`（65 用例）：CATEGORY_FIELDS 目录映射 / 正则提取（日期/标题/作者/邮箱/period/参会人）/ LLM JSON 解析（代码块剥离与 JSON 区间截取）/ 幂等跳过 / 备份与恢复 / 类别目录推断
- 已有 2,561 用例零回归，总计 2,626 用例 / 134 文件

### 6. 文档

- CLAUDE.md「当前规模」重构（超长能力列表拆为独立段落）+ 历史版本摘要压缩（v3.19.10 ~ v3.19.24 摘要并入一行，完整历史见 CHANGELOG）

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.20.2 | **3.21.0** | frontmatter-batch 新命令 + wikilink 收敛 + 周报按月归档 + 双周报 frontmatter |
| 协议版本 | 3.14 | **3.15** | 新增 frontmatter-batch CLI 命令 |

## v3.20.2 (2026-07-30)

SOURCE 文档质量系统性提升 + 测试覆盖率提升 — 双线合并。

### Part A：frontmatter 标准化 + wikilink 自动注入 + 周报优化

**1. YAML frontmatter 标准化（核心基础设施）**

- 新增 `core/frontmatter.py`（~244 行）：`build_frontmatter` / `inject_frontmatter` / `parse_frontmatter` / `get_frontmatter_field` / `has_frontmatter` 五个公开函数，11 种 `DOC_TYPES` 常量
- YAML 规范合规：保留字检测、数字形式字符串检测、双引号转义、多行 block scalar 渲染、BOM 兼容
- `inject_frontmatter` 幂等安全，失败不影响文档生成

**2. 四个 CLI 管道 frontmatter 注入**

| 管道 | 字段 |
|------|------|
| `transcribe-meeting` | title, date, type, meeting_type, duration, source, participants, generated, route |
| `extract-weekly-reports` | title, author, date, type, email, week, ai_processed, ai_model |
| `chat-digest` | title, date, type, source_chat, chat_id, chat_type, message_count, time_start, time_end, extracted_at |
| `feishu-doc-convert` | title, date, type, author, source_url, doc_token, route |

统一顺序：wikilink 注入 → frontmatter 注入 → `safe_write_text`，每步独立 try/except 降级。

**3. wikilink 自动注入引擎（零 LLM 成本）**

- 新增 `wiki/wikilink_injector.py`（~339 行）：初始化时扫描 Wiki 目录构建 `title → relative_path` 索引
- 注入逻辑 + 嵌套防护（`_find_safe`）+ 保护区屏蔽（7 类正则），4 管道集成

**4. 成员周报 Prompt 增强** — 4 段落结构 + 量化指标要求 + 项目上下文注入

**5. 周报质量门禁** — `check_quality` 三级判定，不合格标记 `ai_quality: low`，不阻塞写入

### Part B：测试覆盖率系统提升

新增 253 个单元测试（9 个新文件），覆盖率 59.87% → 62.82%。

| Tier | 文件 | 用例 | 覆盖模块 |
|------|------|:---:|------|
| 1 纯函数 | `test_chunker_extended.py` | 53 | `_extract_fields` / `_chunk_lines` / `_split_content` 等 |
| | `test_formatter_extended.py` | 58 | 35 个 `_fmt_*` + `_add_kv` + `format_payload` |
| | `test_asr_hotwords_extended.py` | 27 | `_is_valid_hotword` / `_parse_hotwords_response` |
| | `test_embedder_extended.py` | 18 | `_cache_key` / LRU / `_infer_provider` |
| | `test_lifecycle_extended.py` | 30 | `merge` 6 策略 / `restore_archived` / `maintenance` |
| 2 Mock | `test_memory_updater_extended.py` | 24 | `_should_deep_analyze` / `_auto_resolve_conflict` |
| | `test_feishu_bridge.py` | 16 | `_run_lark_cli` / `raw_to_message` / `get_display_name` |
| 3 核心 | `test_memory_cache.py` | 15 | LRU 驱逐 / TTL 过期 / stats / 线程安全 |
| | `test_agent_adapter.py` | 12 | `AgentCapability` / `IRIS_CAPABILITIES` 校验 |

### 测试

- Part A：新增 `test_frontmatter.py`（31 用例）+ `test_wikilink_injector.py`（23 用例）
- Part B：新增 9 个测试文件（253 用例）
- 已有 2,253 用例零回归

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.20.1 | **3.20.2** | frontmatter 标准化 + wikilink 注入 + 测试覆盖率提升 |
| 协议版本 | 3.14 | 3.14（不变） | 无新增 CLI 命令 |
| 数据版本 | 不变 | 不变 | 无配置 Schema 变更 |

### 统计

| 指标 | 优化前 | 优化后 | 变化 |
|------|:---:|:---:|:---:|
| 测试用例数 | 2,254 | **2,561** | +307 |
| 测试文件数 | 120 | **131** | +11 |
| 代码覆盖率 | 59.87% | **62.82%** | +2.95% |

| 文件 | 行数变化 | 说明 |
|------|:--:|------|
| `core/frontmatter.py` | +244 | 新模块（Part A） |
| `wiki/wikilink_injector.py` | +339 | 新模块（Part A） |
| `core/__init__.py` | +16 / -2 | 导出（Part A） |
| `app/transcribe_meeting/pipeline.py` | +53 / -3 | frontmatter + wikilink（Part A） |
| `feishu/chat_digest.py` | +51 / -6 | frontmatter + wikilink（Part A） |
| `feishu/doc_convert.py` | +31 | frontmatter + wikilink（Part A） |
| `scripts/extract_weekly_reports.py` | +134 / -24 | frontmatter + wikilink + prompt + quality gate（Part A） |
| `templates/prompt/weekly_report_extract.md` | +25 / -13 | 4 段落 Prompt（Part A） |
| `tests/unit/test_frontmatter.py` | +273 | 新测试 31 用例（Part A） |
| `tests/unit/test_wikilink_injector.py` | +293 | 新测试 23 用例（Part A） |
| `tests/unit/test_chunker_extended.py` | ~+530 | 53 用例（Part B） |
| `tests/unit/test_formatter_extended.py` | ~+580 | 58 用例（Part B） |
| `tests/unit/test_asr_hotwords_extended.py` | ~+270 | 27 用例（Part B） |
| `tests/unit/test_embedder_extended.py` | ~+180 | 18 用例（Part B） |
| `tests/unit/test_lifecycle_extended.py` | ~+300 | 30 用例（Part B） |
| `tests/unit/test_memory_updater_extended.py` | ~+240 | 24 用例（Part B） |
| `tests/unit/test_feishu_bridge.py` | ~+160 | 16 用例（Part B） |
| `tests/unit/test_memory_cache.py` | ~+150 | 15 用例（Part B） |
| `tests/unit/test_agent_adapter.py` | ~+120 | 12 用例（Part B） |

---

## v3.20.1 (2026-07-30)

deep_eval 数据源 chunk 摘要路径配置化。

### 改进

- `DeepEvaluator` 初始化时，chunk 摘要文件路径由硬编码 `main_source_chunk_summary.json` 改为根据 `config.data_source.default_source` 动态加载，便于多数据源切换

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.20.0 | **3.20.1** | deep_eval 配置路径改进 |
| 协议版本 | 3.14 | 3.14（不变） | 无 CLI 变更 |
| 数据版本 | feeds.json v1 | feeds.json v1（不变） | 无配置变更 |

---

## v3.20.0 (2026-07-30)

iris-feed 文档提取 — 信息汇聚管道新增飞书文档自动转换与关联。

### iris-feed 文档提取（Step 5）

- 新模块 `feed/_doc_extractor.py`（`DocExtractor`）：从话题消息中收集飞书文档链接（docx/wiki/sheet/base），调用 `FeishuDocConverter` 转换为本地 Markdown，输出 `ConvertedDoc` 列表供简报关联
- **URL 检测**：正则匹配 `feishu.cn` 四类文档链接，单次 run 内 `set` 去重，跨次排重复用 `FeishuDocConverter` 的 `dedup_index`
- **执行时机**：插入 Pipeline Step 5（话题检测之后、简报生成之前），仅处理有文档链接的话题（零链接直接跳过，零 API 成本）
- **简报关联**：`BriefGenerator.generate()` 不再接收空列表，转换后的文档通过相对路径出现在简报「相关文档」段落
- **dry-run 支持**：预览模式返回占位 `ConvertedDoc`（仅含 URL），不实际调用飞书 API
- **失败隔离**：每个文档独立 try/except，转换失败或权限不足不影响其他文档和后续步骤

### 配置扩展

- `feeds.json` 的 `topic_config` 新增两项：
  - `extract_docs`（bool，默认 true）：是否启用文档提取
  - `doc_extract_max`（int，默认 10）：单次最多转换文档数（0 不限制）
- 新增 CLI 参数 `--no-extract-docs`：`feed-collect` 跳过文档提取
- `handle_feed_collect` 输出新增文档提取统计行（`--no-extract-docs` 时显示「已跳过」）
- `PipelineResult.converted_docs` 补齐（此前始终为空）

### 测试

- 新增 `test_feed_doc_extractor.py`（37 用例）：URL 提取 10 / 模式匹配 9 / URL 收集 4 / 提取器主流程 14（含 dry-run、成功、排重、失败、异常、max_docs 截断、混合场景）
- 已有 feed 测试 226 用例零回归

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.19.26 | **3.20.0** | 新增 iris-feed 文档提取功能 |
| 协议版本 | 3.13 | **3.14** | 新增 `--no-extract-docs` CLI 参数 |
| 数据版本 | feeds.json v1 | feeds.json v1（不变） | `topic_config` 新增可选字段，向后兼容 |

| 文件 | 行数变化 | 说明 |
|------|:--:|------|
| `feed/_doc_extractor.py` | +199 | 新模块 |
| `feed/feed_pipeline.py` | +18 / -8 | Step 5 接入 + bundle 存储 |
| `feed/feed_config.py` | +2 / -0 | 默认配置项 |
| `feed/__init__.py` | +2 / -0 | 导出 |
| `app/_cli_main.py` | +2 / -0 | `--no-extract-docs` |
| `app/cli/_handlers/_feed.py` | +12 / -3 | 参数透传 + 输出统计 |
| `.claude/skills/iris-feed/SKILL.md` | +16 / -5 | 文档提取功能说明 |
| `tests/unit/test_feed_doc_extractor.py` | +432 | 新测试（37 用例） |

---

## v3.19.26 (2026-07-29)

检索质量与知识库时效性四项优化 — chunk 重叠 + source_fingerprint 指纹追踪 + 向量索引模型守卫 + 主动提醒引擎。

### 1. chunk 切块重叠（检索召回质量）

- `_split_content` 新增 `overlap_chars` 参数：相邻 segment 之间携带上一段末尾内容（从句子边界起），跨段落承接信息（前提在上段末尾、结论在下段开头）不再丢失
- 新增 `_overlap_tail` / `_apply_overlap` 纯函数；`IngestionConfig` 新增 `chunk_overlap_chars`（默认 150，`data_source.json` 可配）
- 重叠取自原始上一块而非扩展后内容，避免级联膨胀

### 2. Wiki source_fingerprint 源文档指纹追踪（增量编译闭环）

- 页面 frontmatter 新增 `source_fingerprint` 段：记录生成时引用的源文档 relative_path + hash 前 12 位（`discovery_utils` 新增 render/strip/inject/parse 四个函数）
- `build_page` / `_update_page_with_content` 生成与增量更新时自动注入/刷新指纹
- `is_wiki_stale` 重写：有指纹页面按「任一源文档 hash 变化或删除 → 过时」精准判定；源文档未变则不再按 30 天轮转重生成（省 LLM 成本）；无指纹旧页面兜底按天数
- `discover-wiki`（`_check_existing_wiki`）与 `metrics-export`（stale_pages 统计）接入 hash 索引
- **配套修复**：`write_hash_index` 已有条目 hash 永不更新的 bug（`if rp not in index` → hash 变化时刷新条目）

### 3. 向量索引 embedder 模型守卫 + --force-rebuild

- 模型不匹配从「warning + 旧向量继续混用」改为**硬失败**：抛 `VectorIndexModelMismatchError`（混用两个模型的向量空间使余弦相似度失去意义，静默带病运行比报错更危险）
- 新增 CLI 参数 `--force-rebuild`：全量重建向量索引（此前日志提示该参数但它并不存在），同时清理已删除文档的残留向量
- daily-start 的 `_daily_vector_index` 单独捕获返回 `status: model_mismatch`，不阻断维护链

### 4. 主动提醒引擎（新增 `reminders` 命令）

- 新模块 `analysis/reminders.py`（`ReminderEngine`）：基于文件名 YYYYMMDD 日期 + mtime，零 LLM 成本检测三类信号：
  - **栏目断供**（category_inactive）：SOURCE 分类目录超阈值无更新（默认 30 天，会议纪要/周报类收紧至 10-14 天）
  - **成员周报缺失**（weekly_report_missing）：活跃成员（45 天窗口内）周报断档 ≥14 天
  - **项目停滞**（project_stalled）：项目 Wiki 页 source_fingerprint 引用源文档全部 ≥21 天未更新
- daily-start 集成为第 8 步（静默失败）；`--pretty` 输出按类型分组；阈值 `app.json` 的 `reminders` 段可配

### 顺带修复（3 处预存问题）

- **PDF 切块 0 chunk**：`_chunk_document` 为生成器函数，PDF 分支 `return _chunk_pdf_document(...)` 的返回值被生成器协议丢弃 → 改为普通函数返回可迭代对象（默认配置只扫 `*.md` 故未暴露）
- **`AppConfig` 未声明字段被 Pydantic 丢弃**：`retrieval` / `organization` 段静默失效，`app.json` 中 RRF 权重配置从未生效 → 显式声明 `retrieval` / `organization` / `reminders` 三字段
- **hash 索引条目不更新**（见第 2 项配套修复）

### 测试

- 新增 `test_source_fingerprint.py`（17 用例）+ `test_reminders.py`（19 用例）
- `test_chunker_pure.py` +13（重叠）、`test_vector_index.py` +5（模型守卫/强制重建）
- 合计 +54 用例

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.19.25 | **3.19.26** | 四项能力优化 + 3 处修复 |
| 协议版本 | 3.12 | **3.13** | 新增 reminders 命令 + --force-rebuild 参数 |
| 数据版本 | app 3.3 / data_source 3.2 | **app 3.4 / data_source 3.3** | 新增 reminders 段 / chunk_overlap_chars 字段 |

---

## v3.19.25 (2026-07-28)

iris-feed 简报质量跃升 — 两阶段 LLM 架构 + 去截断 + Prompt 重写 + 结构化输出增强。

### 合并 0728-beta

- **输入截断保护**：`_topic_detector.py` 新增 `_fill_fallback_summary` 兜底方法，Phase 2 失败时从原始消息生成简单摘要
- **清理死代码**：移除已废弃的 `_llm_detect` / `_parse_llm_response` 方法（已被 Phase 1/2 架构替代）
- **max_tokens 统一提升至 8192**：Phase 1 和 Phase 2 均使用 8192 max_tokens

### L1 快速修复（5 项）

- **讨论要点编号修正**：`_brief_generator.py` 模板讨论要点由硬编码 `1.` 改为 `enumerate` 正确编号
- **去除消息截断**：`_topic_detector.py` 去掉 `m.content[:200]`，充分利用 deepseek-v4-flash 1M 上下文窗口，传入完整消息原文
- **放宽输入限制**：`msgs[:10]`→`msgs[:20]`，`max_tokens` 4096→8192
- **Prompt 增强**：Phase 2 Prompt 要求 quotes 3-5 条、discussion_points 含 `{point, detail, speaker}` 结构化字段、decisions 含 `{content, by}`
- **简报兜底优化**：`_build_quotes_section()` 合并 LLM 输出 quotes + 原始消息采样（不足 3 条时补充），`key_status` 为空时自动从首条 discussion_point 提取

### L2 两阶段 LLM 架构

- **Phase 1（轻量）**：规则分割 → LLM 检测话题边界/合并跨群/命名/OKR 匹配，Prompt 精简不输出深度摘要
- **Phase 2（深度）**：逐话题并发调用 LLM（ThreadPoolExecutor, max_workers=4），传入该话题全部消息原文，独立生成摘要/讨论要点/决策/引述
- **架构收益**：每个话题得到独立深度分析，摘要质量显著提升；Phase 2 失败时自动兜底
- **并发设计**：多话题 Phase 2 并行执行，延迟近似单次调用

### Bug 修复

- **`_extract_json` 嵌套数组误提取**：JSON 对象内含数组字段时，`{` 优先匹配先于 `[`，修复 Phase 2 输出被截断导致解析失败的问题

### 测试

- `test_feed_topic_detector.py` 新增 10 用例：Phase 1 集成/Phase 2 深度摘要/并发执行/兜底降级/`_extract_json` 边界/`_parse_json_safe` 安全解析
- feed 测试 193→202，全量 2,154→2,162

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.19.24 | **3.19.25** | iris-feed 简报质量跃升 |
| 协议版本 | 3.12 | **3.12** | 未新增/变更 CLI 命令 |

### 涉及文件

3 文件 · +675 / -255 行

---

## v3.19.24 (2026-07-28)

全量代码质量加固（第二轮）— P0 基础设施修复 + P1 安全/测试/工具链升级 + P2 日志与风格统一。

### P0 基础设施修复（3 项）

- **Dockerfile 修复**：调整 COPY 顺序（先 src 后 pip install），添加 libmupdf-dev 系统依赖，使用 constraints.txt 确保可复现构建；新增 `.dockerignore`
- **CI 安全门禁**：移除 pip-audit 的 `continue-on-error: true`，安全漏洞将阻断 CI；修复 libmupdf-dev 安装吞错（`|| true`）
- **硬编码路径消除**：新增 `resolve_data_path()` 工具函数（`utils/paths.py`），修复 `_wiki.py` 中 8 处 CWD-relative 路径为基于项目根的绝对路径

### P1 安全/测试/工具链升级（4 项）

- **feed 测试补齐**：新增 6 个测试文件（193 用例），覆盖 config/filter/detector/okr/brief/pipeline；单元测试 947→1,124
- **API 密钥 SecretStr 保护**：`ModelItem.api_key` + `EmbeddingConfig.api_key` 改用 Pydantic `SecretStr`，`BaseConfigModel` 自动解包以兼容现有 dict-style 访问
- **pre-commit 工具链升级**：ruff v0.4.0→v0.11.0；新增 8 个基础钩子（trailing-whitespace/end-of-file-fixer/check-yaml/check-json/check-toml/check-merge-conflict/detect-private-key/check-added-large-files）
- **静默异常修复**：`_biweekly_cache.py` 3 处静默 `pass` 改为 `logger.warning`；`_biweekly_collector.py` 日期解析保留（正常 fallback 控制流）

### P2 日志与风格统一（3 项）

- **logger.exception 替换**：provider/model_manager/storage/agent_adapter/analysis 核心模块 10+ 处 `logger.warning`→`logger.exception`，自动包含 traceback
- **导入风格统一**：feed/trello/complex_input 三处绝对导入→相对导入；output/utils 的 `__init__.py` 补充公共导出
- **CI 覆盖率合并**：单元测试 + 集成测试覆盖率通过 `--cov-append` 合并；setup-python 内置 pip 缓存

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.19.23 | **3.19.24** | 全量代码质量加固（第二轮） |
| 协议版本 | 3.12 | **3.12** | 未新增/变更 CLI 命令 |

### 涉及文件

16 文件 · +340 / -40 行

---

## v3.19.23 (2026-07-28)

全量代码质量加固 — P0 严重缺陷修复 + 架构债务消除 + 测试补齐 + 性能优化。

### P0 严重缺陷修复（9 项）

- **原子写入统一**（4 处）：`feed/_cursor_tracker.py`、`feed/feed_config.py`（×2）、`feed_config.save_pending` 改用 `atomic_write_json()` + `FileLock`
- **读/写加锁统一**（3 处）：`memory/long_term.py`（UserProfile + Correction 双 Store）、`feishu/_shared.py` `load_dedup_index`，新增 `_load_unlocked()` 避免可重入死锁
- **`get_active_model_info` api_key 修复**：`llm/model_manager.py` 传入 `sensitive=True`
- **会议转录日期修复**：`app/transcribe_meeting/pipeline.py:62` 补回缺失的 `date_part =` 赋值
- **PDF finally 块修复**（3 处）：`ingest/scanner.py`、`complex_input/pdf_adapter.py`（×2）预声明 `doc = None`
- **向量索引防御**：`retrieval/vector_index.py` 增加 `StopIteration` 保护
- **消息获取错误传播**：`feed/_chat_fetcher.py` 新增 `ChatFetchError` 异常，区分 API 失败与无新消息
- **用量统计空 rows 防御**：`app/cli/_handlers/_system.py` 提前 `if not rows` 检查

### P1 架构债务消除

- **ASR 向后兼容存根删除**（5 文件）：`wiki/asr_formatter.py`、`asr_hotwords.py`、`asr_prompt_optimizer.py`、`asr_version.py`、`term_extractor.py`
- **工具函数去重**：`_extract_json_object` 从 `qa/memory_updater.py` 和 `memory/session_miner.py` 统一迁移到 `utils/llm_parsing.py`
- **ConfigBundle 迁移**：工厂函数 `ConfigBundle()` → `make_config_bundle()`，新增 `ConfigBundle = ConfigBundleV2` 类型别名
- **`pyproject.toml` 清理**：移除已删除文件 `term_extractor.py` 的 E402 豁免

### 测试与性能

- **feed 包测试补齐**：新增 `tests/unit/test_feed_core.py`（16 用例），覆盖 MessageFilter / CursorTracker / PipelineResult
- **deep_eval 并发化**：`AccuracyVerifier.verify()` 新增 `max_workers` 参数（默认 5），ThreadPoolExecutor 并行调用 LLM
- **BM25 参数配置化**：`retrieval/searcher.py` 支持通过 `app.json` → `retrieval.bm25.{k1,b}` 配置
- **覆盖率阈值**：`fail_under` 53 → 55（实际 56.68%）

### 代码质量

- **死代码删除**（2 处）：`llm/provider.py` `_is_deepseek_thinking_model`、`config/workspace.py:138`
- **Import 规范化**（4 处）：`_feishu_bridge.py`、`_dispatcher.py`、`client.py`、`chat_digest.py` 函数体内 import 移至模块顶部
- **Formatter key 名修复**：`output/formatter.py` `stage1_output` → `stage1_prompt`

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.19.22 | **3.19.23** | 全量代码质量加固 |
| 协议版本 | 3.12 | **3.12** | 未新增/变更 CLI 命令 |

### 涉及文件

39 文件 · +263 / -225 行

---

## v3.19.22 (2026-07-27)

iris-feed OKR 语义匹配 + LLM deadline 实时超时控制 + ASR 独立熔断器。

### 新增功能

- **OKR 语义匹配** (`src/iris/feed/_okr_loader.py`)：从 `SOURCE/01-目标管理` 解析 OKR 文档，注入话题检测 Prompt，LLM 自动匹配话题与 KR，简报模板新增「OKR 关联」章节
- **LLM deadline 实时超时控制**：`provider.py` 新增 `deadline` 参数，降级链每次模型尝试前检查剩余时间，超出即中止；`service.py` deadline 场景跳过缓存；`set_circuit_breaker()` 支持独立熔断器实例
- **ASR 独立熔断器 + 超时配置**：`AsrCorrector` 新增 `llm_timeout_ms` 参数（默认 8000ms），通过 `asr_profiles.json` 的 `llm.timeout_ms` 配置；ASR 实时场景使用独立熔断器（threshold=2, reset=30s）；`_shutdown_requested` 安全关闭事件
- **feed-list OKR 标签语义化**：`feed-list` 命令展示 OKR 标签时自动解析为实际描述

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.19.21 | **3.19.22** | OKR 集成 + LLM/ASR 增强 |
| 协议版本 | 3.12 | **3.12** | 未新增 CLI 命令 |

### 涉及文件

| 文件 | 变更 |
|------|------|
| `src/iris/feed/_okr_loader.py` | 新增（OKR 解析） |
| `src/iris/feed/__init__.py` | 修改（导出 OKRLoader） |
| `src/iris/feed/_topic_detector.py` | 修改（OKR 上下文注入 + 匹配输出） |
| `src/iris/feed/_brief_generator.py` | 修改（OKR 关联章节） |
| `src/iris/feed/feed_pipeline.py` | 修改（接入 OKRLoader） |
| `src/iris/app/cli/_handlers/_feed.py` | 修改（feed-list OKR 语义化） |
| `src/iris/llm/provider.py` | 修改（deadline 参数 + 独立熔断器） |
| `src/iris/llm/service.py` | 修改（deadline 传播 + 缓存旁路） |
| `src/iris/wiki/asr/corrector.py` | 修改（llm_timeout_ms + shutdown） |
| `src/iris/app/cli/_handlers/_wiki.py` | 修改（ASR 超时配置 + 独立熔断器） |
| `pyproject.toml` | 修改（产品版本 3.19.21→3.19.22） |
| `CLAUDE.md` · `CHANGELOG.md` · `README.md` | 修改（文档更新） |

---

## v3.19.21 (2026-07-27)

信息汇聚管道 `iris-feed` — 飞书聊天记录自动挖掘话题生成简报。

### 新增功能

- **信息汇聚管道** (`src/iris/feed/`，11 文件，~2,200 行)：完整的信息汇聚 Pipeline
  - `FeedPipeline` — 7 步编排（消息获取→噪音过滤→话题检测→简报生成→分发）
  - `ChatFetcher` — 遍历关注会话拉取飞书消息，支持增量游标追踪
  - `MessageFilter` — 7 条规则噪音过滤（红包/接龙/过短/系统消息/纯转发）
  - `TopicDetector` — 两步话题检测（30min 规则窗口分割 + LLM 跨群聚合）
  - `BriefGenerator` — 话题简报 Markdown 生成，归档到 `SOURCE/09-工作简报/YYYYMM/`
  - `Dispatcher` — 分发器（auto_import 直接入库 / confirm 待确认队列）
  - `FeishuBridge` — 飞书 API 桥接层（消息搜索/群聊发现/Bot 单聊推送）
  - `CursorTracker` — 分群游标追踪（支持增量拉取）
- **9 个 CLI 命令**：`feed-setup`（交互式配置向导，自动发现群聊）· `feed-list`/`feed-add`/`feed-remove`/`feed-config`（配置管理）· `feed-collect`（主命令：执行信息汇聚）· `feed-pending`/`feed-confirm`/`feed-ignore`（待确认话题管理）
- **飞书 Bot 单聊推送通道**：Bot 直接发送单聊消息通知（`+messages-send --as bot --user-id`），无需建群
- **配置体系**：`config/feeds.json`（运行时，gitignored）· `config/feeds.json.example`（版本控制示例）

### 版本升级

| 层 | 旧版本 | 新版本 | 理由 |
|------|:---:|:---:|------|
| 产品版本 | 3.19.20 | **3.19.21** | 新增 feed 模块 + CLI 命令 |
| 协议版本 | 3.11 | **3.12** | CLI 命令集新增 9 个命令 |

### 涉及文件

| 文件 | 变更 |
|------|------|
| `src/iris/feed/__init__.py` | 新增 |
| `src/iris/feed/_types.py` | 新增（7 类型定义） |
| `src/iris/feed/feed_config.py` | 新增（配置加载/管理） |
| `src/iris/feed/_feishu_bridge.py` | 新增（飞书 API 桥接） |
| `src/iris/feed/_cursor_tracker.py` | 新增（游标追踪） |
| `src/iris/feed/_chat_fetcher.py` | 新增（消息获取） |
| `src/iris/feed/_message_filter.py` | 新增（噪音过滤） |
| `src/iris/feed/_topic_detector.py` | 新增（话题检测） |
| `src/iris/feed/_brief_generator.py` | 新增（简报生成） |
| `src/iris/feed/_dispatcher.py` | 新增（分发） |
| `src/iris/feed/feed_pipeline.py` | 新增（Pipeline 编排） |
| `src/iris/app/cli/_handlers/_feed.py` | 新增（CLI 处理器） |
| `config/feeds.json.example` | 新增（配置示例） |
| `src/iris/app/cli/handlers.py` | 修改（注册 FEED_HANDLERS） |
| `src/iris/app/_cli_main.py` | 修改（注册 9 命令 + CLI 参数） |
| `src/iris/__init__.py` | 修改（协议版本 3.11→3.12） |
| `pyproject.toml` | 修改（产品版本 3.19.20→3.19.21） |
| `CLAUDE.md` · `CHANGELOG.md` | 修改（文档更新） |
| `DESIGN-feed-collect.md` | 新增（技术设计文档） |

---

## v3.19.20 (2026-07-24)

ASR 反馈反向优化引擎 — feedback.jsonl 驱动词典自动进化。

### 新增功能

- **反馈反向优化引擎** (`feedback.py` +252/-1)：三个核心函数实现用户反馈自动学习闭环
  - `find_zombie_rules()` — 检测从未命中的僵尸替换规则（≥50 条反馈样本触发）
  - `build_feedback_recommendations()` — 三维度分析：淘汰僵尸规则 / LLM 发现提升为词典（阈值≥3次）/ 补充热词
  - `apply_feedback_optimizations()` — 原地应用优化建议（移除僵尸 / 添加提升 / 追加热词）
- **build-asr-prompt 集成** (`_wiki.py` +51)：构建 ASR Prompt 时自动运行反馈反向优化，≥50 条反馈记录时输出优化摘要，异常时不影响主流程
- **LLM 调用失败日志增强** (`provider.py` +2)：模型调用失败/异常时增加 warning 日志便于排障

### 涉及文件

| 文件 | 变更 |
|------|------|
| `src/iris/wiki/asr/feedback.py` | +252 / -1 |
| `src/iris/app/cli/_handlers/_wiki.py` | +51 |
| `src/iris/wiki/asr/__init__.py` | +4（导出新函数） |
| `src/iris/llm/provider.py` | +2（warning 日志） |
| `tests/unit/test_asr_feedback.py` | 新增，31 用例 |

---

## v3.19.19 (2026-07-23)

测试覆盖全面优化 — 90 新增用例，P1 三模块接近全绿，P2 纯逻辑增强。

### 新增测试文件

| 文件 | 用例 | 覆盖模块 | 覆盖率变化 |
|------|:---:|------|:---:|
| `tests/unit/test_graph_engine_fallback.py` | 21 | `_graph_engine.py` | 61% → **97%** |
| `tests/unit/test_asr_formatter.py` | 26 | `asr/formatter.py` | 59% → **98%** |
| `tests/unit/test_navigation_pure.py` | 23 | `navigation.py` | 67% → **70%** |
| `tests/unit/test_wiki_generator_pure.py` | +8 | `generator.py` | 纯逻辑增强 |

### P1：核心模块覆盖率提升

- **`_graph_engine.py`（61%→97%，+21 用例）**：完整覆盖纯 Python 回退路径（build / neighbors / find_path / orphans / bridges / degree_stats），确保 NetworkX 不可用时功能不退化
- **`asr/formatter.py`（59%→98%，+26 用例）**：覆盖 `format_hotwords_file`（去重逻辑）、`format_replace_dict`（高危过滤/长度限制/去重/上限截断）、`render_asr_prompt`（standard/compact 双格式 + domain_term/concept/project 各类型块）
- **`navigation.py`（67%→70%，+23 用例）**：覆盖 `_is_wiki_broken_link` 全部 7 个豁免分支（源文档引用/噪音/技术术语/外部概念/精确/模糊/前缀/归一化/字符序列/数字修复）、`append_changelog`、`_atomic_write`、`_char_sequence_match`

### P2：generator 纯逻辑增强

- `_extract_wiki_content` 5 个 heuristic 分支全覆盖
- `_render_with_fallback` 模板/fallback 双路径
- `_validate_update_output` frontmatter 恢复/title 修复/不可恢复回退/结尾代码块剥离
- `check_reference_quality` 引用计数/描述判定/无引用处理

### 涉及文件

| 文件 | 改动 |
|------|------|
| `tests/unit/test_graph_engine_fallback.py` | 新增，21 用例 |
| `tests/unit/test_asr_formatter.py` | 新增，26 用例 |
| `tests/unit/test_navigation_pure.py` | 新增，23 用例 |
| `tests/unit/test_wiki_generator_pure.py` | +8 用例（18→26） |

---


## v3.19.18 (2026-07-23)


知识库质量全面加固 + LLM 用量追踪体系完善。

### P1 修复

- **wiki-pipeline 已有页面检测** — 分离检测与过滤逻辑，始终运行 `_check_existing_wiki()`；文件名匹配改用 `slugify_title()` 对齐页面创建时的命名规则。检测准确率 0% → 85%。
- **知识图谱 LLM 关系边** — `build-graph --full` 批量提取语义关系，新增 986 条 LLM 边（负责/使用/属于/依赖），图总边数 1,098 → 2,161。

### P2 修复

- **断链清零** — 移除 5 个页面中 12 处无效 wikilink，wiki-lint `broken_count` 11 → 0。
- **零出链清零** — 27 个页面添加关联链接（人物→组织架构/团队，概念→相关领域），wiki-lint `zero_outbound_count` 27 → 0。
- **重复检测优化** — 跳过正文 < 200 字符的页面（空模板），重复对 920 → 676，相似度从 1.0 降至 0.6-0.8。

### P3 修复

- **wiki-lint 索引质量检测** — `_discover_index_paths()` 自动发现数据源，替代硬编码 `main_source`。修复后 `source_documents: 0 → 743`、`vector_index_exists: false → true`。
- **向量索引首次构建** — 9,019 chunks × 1,024 维，text-embedding-v3 (百炼)，39.7 MB。

### 用量追踪体系

- **Embedding 用量纳入统计** — `TextEmbedder._record_usage()` 调用 `UsageTracker`，text-embedding-v3 调用单独统计。
- **CLI / Skill 来源标记** — `api_calls` 表新增 `source` 列，`--call-source` CLI 参数 + `IRIS_CALL_SOURCE` 环境变量，Provider 层兜底读取。9 个项目 Skill 已更新传递 `--call-source skill`。

### 代码变更

| 文件 | 变更 |
|------|------|
| `src/iris/wiki/discovery.py` | `_check_existing_wiki()` + `slugify_title()` 匹配 |
| `src/iris/wiki/navigation.py` | `_discover_index_paths()` + 重复检测跳过短页面 |
| `src/iris/llm/usage_tracker.py` | `source` 列 + 迁移 + `record()` 参数 |
| `src/iris/llm/provider.py` | `source` 提取（route_context → env var 兜底） |
| `src/iris/llm/service.py` | `_source` 字段 + `generate()` 注入 |
| `src/iris/retrieval/embedder.py` | `_record_usage()` 用量追踪 + `_infer_provider()` |
| `src/iris/app/_cli_main.py` | `--call-source` 参数 |
| `.claude/skills/*/SKILL.md` (×9) | 注入 `--call-source skill` |
| Wiki 页面 (×32) | 断链移除 + 零出链修复 + 反向链接 + 新页面 |

### 知识库最终状态

| 指标 | 值 |
|------|:--|
| Wiki 页面 | 219 |
| 断链 | 0 |
| 零出链 | 0 |
| 向量索引 | 9,019 条 (100%) |
| 知识图谱 | 2,161 边 (1,175 wikilink + 986 LLM) |
| LLM 用量 | 644 次 / ~3.78M tokens (CLI + Skill 分离) |

---

代码质量全面加固 — P0 静默异常修复 + P1 重复代码消除 + P2 工程基础设施增强 + P3 代码优化 / 测试精化。

### 修复 (P0)

- **`memory/session.py` 静默吞异常**：旧路径迁移失败时 `except OSError: pass` 无日志，改为 `logger.warning` 记录源路径、目标路径和异常信息

### 重构 (P1)

- **`llm/service.py` 缓存检查 DRY**：`generate()` 和 `generate_async()` 中 ~14 行重复的缓存检查逻辑提取为 `_check_cache()` 私有方法
- **`analysis/service.py` 死代码清理**：删除 9 个仅委托 `BiweeklyCollector` 的向后兼容方法（−48 行），包括 `_load_op_document` / `_load_recent_biweeklies` / `_load_previous_biweekly` / `_collect_recent_files` / `_extract_date_from_path` / `_extract_date_from_frontmatter` / `_extract_person_from_filename` / `_build_citation_label` / `_stage4_assemble_and_review`
- **`wiki/generator.py` prompt 构建 DRY**：4 处 `_build_*_prompt` 方法的模板→fallback 重复模式提取为 `_render_with_fallback()` 辅助方法

### 新增 (P2)

- **依赖安全审计**：Makefile 新增 `audit` 目标（`pip-audit`），CI 新增对应步骤（`continue-on-error: true`）
- **git tag 发布流程**：`CONTRIBUTING.md` 新增发布流程文档（7 步：更新版本号 → changelog → commit → tag → push → GitHub Release）
- **依赖约束文件**：新增 `constraints.txt`（PyMuPDF / python-docx / numpy / pydantic / networkx / httpx / beautifulsoup4），Makefile / CI 使用 `-c constraints.txt` 确保可复现构建

### 优化 (P3)

- **测试分类精化**：`tests/conftest.py` 新增 14 个顶层纯逻辑文件白名单，正确标记为 `unit`（单元测试 526→794）
- **lint 清理**：修复 `_wiki.py` 中 3 个预存 lint 问题（2 处 f-string 无占位符 + 1 处 E741 歧义变量名 `l`）

### 测试

- `test_biweekly_files.py` 引用更新：`AnalysisReportService` → `BiweeklyCollector`（适配已删除的委托方法）

### 涉及文件

| 文件 | 改动 |
|------|------|
| `src/iris/memory/session.py` | P0: +6/-2 |
| `src/iris/llm/service.py` | P1: 提取 `_check_cache()` |
| `src/iris/analysis/service.py` | P1: −48 行死代码 |
| `src/iris/wiki/generator.py` | P1: 提取 `_render_with_fallback()` |
| `Makefile` | P2: +audit +install-dev |
| `.github/workflows/ci.yml` | P2: +pip-audit +constraints |
| `CONTRIBUTING.md` | P2: +发布流程 +audit |
| `constraints.txt` | P2: 新增，15 行 |
| `tests/conftest.py` | P3: +14 文件白名单 |
| `tests/test_biweekly_files.py` | P3: 引用更新 |
| `src/iris/app/cli/_handlers/_wiki.py` | lint: f-string + E741 |

---


## v3.19.17 (2026-07-22)

SOURCE 目录按月/年归档 — 9 目录 3 级归档策略。

### 归档策略

`config/source_archive.json` 定义 3 种归档模式：

| 模式 | 目录 | 子目录格式 |
|:--|:--|:--|
| **yearly** | 01-目标管理、02-部门管理、03-方案报告、06-我的周报、08-参考资料 | `{category}/{YYYY}/` |
| **monthly** | 04-讨论思考、05-会议纪要、07-成员周报、09-工作简报 | `{category}/{YYYYMM}/` |
| **flat** | 其他（默认） | `{category}/` |

### 新增

- **工具函数** `resolve_source_archive_path()` 在 `utils/paths.py` — 按文件名 `YYYYMMDD-` 前缀和配置自动计算归档路径，创建子目录
- **迁移脚本** `scripts/source_monthly_archive.py` — 一次性搬迁，已运行将 740 文件按规则归档

### 修改

所有向 SOURCE 写入的模块均改为归档路径：
- `feishu/_shared.py` — `resolve_source_sub_dir()` 支持 filename 参数
- `feishu/doc_convert.py` / `chat_digest.py` — 飞书文档/聊天提炼归档
- `transcribe_meeting/pipeline.py` — 会议转录归档
- `cli/_handlers/_content.py` — 双周报归档
- `analysis/_biweekly_collector.py` — 3 处 `glob` → `rglob` 递归读取子目录

### 涉及文件

| 文件 | 改动 |
|------|------|
| `config/source_archive.json.example` | 新增归档配置模板 |
| `src/iris/utils/paths.py` | 新增 `resolve_source_archive_path()` + `get_archive_mode()` |
| `src/iris/feishu/_shared.py` | `resolve_source_sub_dir()` 增加 filename 参数 |
| `src/iris/feishu/doc_convert.py` | 归档路径调用新函数 |
| `src/iris/feishu/chat_digest.py` | 同上 |
| `src/iris/app/transcribe_meeting/pipeline.py` | 会议转录归档路径 |
| `src/iris/app/cli/_handlers/_content.py` | 双周报归档路径 |
| `src/iris/analysis/_biweekly_collector.py` | 3 处 glob → rglob 递归读取 |
| `scripts/source_monthly_archive.py` | 新增迁移脚本 |

---

## v3.19.16 (2026-07-22)

合并 0722-alpha — 多 Agent 并发安全 + iris-okr-check Skill。

### 新增 (A)

- **iris-okr-check Skill**：新增第 9 个项目级 Skill，支持从 SOURCE 数据源提取近两周会议纪要/讨论思考/工作简报/成员周报，对照 OKR 原文逐 KR 提炼进展小结与支撑细则，输出结构化检查记录并归档到 `01-目标管理/`。提供 Tier 象限划分可视化输出、交叉检查等完整能力。

### 涉及文件

| 文件 | 改动 |
|------|------|
| `.claude/skills/iris-okr-check/SKILL.md` | 新增 skill 定义（版本 1.0.0）|

## v3.19.15 (2026-07-22)

多 Agent 并发安全 — 三层防护体系全面实施。

### P0：FileLock 推广 + SQLite WAL

**步骤 1** — RMW 模式 FileLock 加锁（6 文件）：
- `ingest/chunker.py`: `write_hash_index()` RMW 段整体包裹 FileLock
- `memory/session.py`: `save_interaction()` 全文程锁内完成
- `memory/working.py`: `update()` 全文程锁内完成
- `feishu/_shared.py`: `save_dedup_index()` 写入前 FileLock 保护
- `wiki/graph.py`: `save()` nodes+edges 双文件同锁内原子写入
- `retrieval/vector_index.py`: `save()` vectors/ids/meta 三文件锁内写入

**步骤 2** — SQLite WAL + 重试（1 文件）：
- `llm/usage_tracker.py`: WAL 模式 + busy_timeout=5000 + 3 次指数退避重试
- `record()` 静默吞异常 → warning 级别日志

### P1：功能加固

**步骤 3** — 双周报缓存加锁（2 文件）：
- `analysis/_biweekly_cache.py`: `flush_brief_index()` FileLock
- `analysis/service.py`: `_save_brief_index()` 静态方法同上

**步骤 4** — Agent 记忆隔离（3 文件）：
- `utils/paths.py`: 新增 `get_agent_data_dir()`，按 `IRIS_AGENT_ID` 分目录 + 安全过滤
- `memory/session.py`: `SessionMemoryStore` agent 专属路径 + 旧数据自动迁移
- `memory/working.py`: `WorkingContextStore` agent 专属路径 + 旧数据自动迁移

**步骤 5** — 日志归档 TOCTOU 修复（1 文件）：
- `utils/logging.py`: 归档判断用独立 fcntl 锁，先加锁再检查文件大小

### P2：体验优化

**步骤 6** — 进程注册表（3 文件）：
- `core/locks.py`: 新增 `ProcessRegistry`，PID 文件 + stale 检测
- `wiki/asr/corrector.py`: ASR 守护进程启动注册
- `app/cli/_handlers/_data.py`: watch 守护进程启动注册

**步骤 7** — 追加写 fcntl 保护（1 文件）：
- `wiki/asr/feedback.py`: JSONL 追加写前 fcntl.LOCK_EX

### 代码审查

3 轮审查修复 7 个问题：冗余 trim / 未使用 import / 死代码 / Agent 隔离路径迁移 / 两遍调用重复等。

### 设计文档

新增 `docs/multi-agent-concurrency-design.md` 完整方案文档（含适用/不适用场景边界速查表）。

---

## v3.19.14 (2026-07-22)

记忆自动更新引擎 — 从手动/半自动演进为全自动化记忆学习系统。

### Phase 1：LLM 双通道记忆提取器

双通道架构：正则快速匹配（显式命令"记住"/"纠正"/"我喜欢"，免费毫秒级）+ LLM 深度分析（完整对话上下文，轻量模型按需触发）。

每次 `iris ask` 分两遍调用：第一遍仅问题文本走正则通道，第二遍等回答生成后走 LLM 深度通道，两遍结果自动合并去重。

### Phase 2：会话模式挖掘器

新增 `src/iris/memory/session_miner.py` — `SessionPatternMiner`，用 LLM 从多次会话中识别高频主题/偏好模式/新事实，自动晋升为长期记忆。

触发机制：Q&A 结束时懒检查（距上次 ≥24h 自动触发，后台线程不阻塞响应）+ daily-start 兜底。

### Phase 3：全自治生命周期

- 老化归档：daily-start 默认自动执行，memory-maintenance 默认 `--auto-age`
- 纠正自动确认：LLM 提取 ≥5 次一致 → `[AUTO-CONFIRMED]`，正则提取 ≥5 次 → 同
- 纠正自动裁决：正则提取检测"不是 X，而是 Y"模式，preferred 指向被否定值时自动修正为 affirmed
- 写入时自动压缩：`UserProfileMemoryStore._save()` 所有路径统一 trim（likes ≤15、dislikes ≤15、styles ≤15、notes ≤20）
- 写时压缩由 `_trim_list()` 实现：去重 + FIFO 保留最新条目

### 新增文件

| 文件 | 说明 |
|------|------|
| `src/iris/memory/session_miner.py` | 会话模式挖掘器（~300 行） |
| `templates/prompt/memory_extract.md` | LLM 记忆提取 prompt 模板 |
| `tests/unit/test_session_miner.py` | 会话挖掘单元测试（15 用例） |
| `tests/unit/test_memory_updater_llm.py` | 记忆更新器 LLM 通道测试（14 用例） |
| `docs/memory-auto-update-design.md` | 记忆自动更新完整设计文档 |

### 修改文件

| 文件 | 改动 |
|------|------|
| `src/iris/qa/memory_updater.py` | 重写：双通道架构 + 会话挖掘懒触发 + 冲突自动解决（~500 行） |
| `src/iris/qa/service.py` | 两遍记忆更新：第一遍正则（answer=None），第二遍 LLM（skip_regex=True） |
| `src/iris/qa/helpers.py` | 新增 `_merge_updates()` 去重合并 |
| `src/iris/memory/long_term.py` | `_save()` 写入时自动压缩；新增 `_trim_list()` |
| `src/iris/memory/__init__.py` | 导出 `SessionPatternMiner` |
| `src/iris/app/cli/_handlers/_system.py` | daily-start：自动老化 + 会话挖掘兜底 + session_mine 输出 |
| `CLAUDE.md` | 记忆系统文档重写：5→6 子模块，新增自动更新引擎章节 |
| `CHANGELOG.md` | 本条目 |
| `pyproject.toml` | 版本 3.19.13 → 3.19.14 |

### 测试

新增 29 个用例，全量 1,858 全部通过。

### 代码审查

第二轮审查发现并修复 7 个问题：regex 通道两遍重复执行（`skip_regex` 参数）、JSON 回退路径缺类型检查、`_promote` 批量晋升优化、会话挖掘阻塞 Q&A 响应（后台线程）、`_extract_json_object()` 括号计数替代脆弱正则、`_apply_extracted` 单次 load-save、`_auto_resolve_conflict` 分支处理 LLM/正则。

---

## v3.19.13 (2026-07-21)

ASR shutdown SIGINT 保护 — 清理流程统一信号屏蔽。

### 问题

用户按 `Ctrl+C` 停止 ASR 引擎时，`finally` 块的清理流程分两步执行：
1. `_hotkey_monitor.stop()` — 含 `thread.join(timeout=3.0)`
2. `_shutdown_executor()` — 关闭线程池 + 取消 pending 任务

若用户在 `join()` 阻塞期间再次按 `Ctrl+C`，Python 在 `join()` 处抛出 `KeyboardInterrupt`，直接跳过 executor 关闭，残留线程在 atexit 阶段再次触发异常。

### 修复

- 将 SIGINT 屏蔽从 `_shutdown_executor()` 内部提升到 `run_forever()` 的 `finally` 块顶层
- 入口统一 `signal(SIGINT, SIG_IGN)`，保护 `hotkey_monitor.stop()` + `_shutdown_executor()` 整个序列
- `finally` 中 `signal(SIGINT, orig_handler)` 保证恢复原始处理器
- `_shutdown_executor()` 简化：移除冗余 SIGINT 处理（由调用方统一管理）

### 涉及文件

| 文件 | 改动 |
|------|------|
| `corrector.py` | `run_forever()` finally 块统一 SIGINT 屏蔽；`_shutdown_executor()` 简化 |

---

## v3.19.12 (2026-07-21)

ASR 引擎 LLM 推理模式管控 + 路由路径修复 + 上下文效果评估。

### LLM 思考模式关闭 (P0)

- **问题**：`deepseek-v4-flash` 默认开启 thinking 模式，ASR 校正时输出冗长 CoT 推理过程（数百字），导致耗时 2-5 秒且频繁触发「输出超长降级为词典结果」
- **修复**：`AsrCorrector._correct_llm()` 两处 LLM 调用添加 `extra_body={"thinking": {"type": "disabled"}}`（LLMService 路径 + Provider 回退路径）
- **相关修复**：`EnvironmentConfiguredLLMProvider.generate()` 路由路径 `_try_call` 闭包漏传 `extra_body`，导致 thinking 关闭参数被静默丢弃 → 补传 `extra_body=request_data.extra_body`

### 上下文 A/B 对比模式 (新特性)

- `AsrCorrector` 新增 `context_ab` 参数 + CLI `--context-ab` 开关
- 开启后：上下文非空时，每句跑两次 LLM（带/不带上下文），对比差异并记录到 feedback JSONL
- `_correct_llm()` 新增 `force_no_context` 参数，支持强制跳过上下文注入
- `AsrCorrection` / `_append_feedback_jsonl` 支持 `context_ab` 字段序列化

### 涉及文件

| 文件 | 改动 |
|------|------|
| `corrector.py` | LLM 调用补 `extra_body`、`_record`/`_llm_refine` 支持 A/B 对比、`_append_feedback_jsonl` 序列化 |
| `provider.py` | 路由路径 `_try_call` 补传 `extra_body` |
| `_types.py` | `AsrCorrection` 新增 `context_ab` 字段 |
| `feedback.py` | `save_correction` 序列化 `context_ab` |
| `_cli_main.py` | 新增 `--context-ab` 参数 |
| `_wiki.py` | handler 读取并传入 `context_ab` |

---

## v3.19.11 (2026-07-21)

五大方向全面优化 — 测试加固 + 架构演进 + 代码质量提升。

### 方向 1: 测试覆盖率提升（+76 新测试，7 文件）
- `tests/unit/test_clipboard_io.py`: mock subprocess，`_clipboard_io.py` 18%→95%
- `tests/unit/test_memory_updater.py`: mock memory stores，`memory_updater.py` 42%→82%
- `tests/unit/test_trello_client_pure.py`: IP/DNS 纯函数测试
- `tests/unit/test_wiki_discovery.py`: 标题/术语检测纯函数
- `tests/unit/test_person_enricher.py`: mock FeishuClient 测试
- `tests/unit/test_wiki_generator_pure.py`: 数据类/初始化测试
- `tests/unit/test_asr_corrector.py`: 扩展 LLM mock + 边界用例

### 方向 2: analysis/service.py God Class 拆解
- `_biweekly_helpers.py` 提取 `DEFAULT_STYLE_GUIDE` + `assemble_biweekly_sections()` 纯函数
- `service.py` `_stage4a_assemble` 委托给纯函数，`_DEFAULT_STYLE_GUIDE` 委托常量

### 方向 3: LLM 调用统一网关
- `LLMService.generate()` 新增 `extra_body`/`use_cache` 参数
- `_make_cache_key()` 加入 `temperature` 区分不同温度的缓存键
- `AsrCorrector` 支持 `set_llm_service()`，优先使用 LLMService（享受缓存/熔断器）
- CLI handler 自动注入 LLMService

### 方向 4: 缓存层统一抽象
- 新增 `core/memory_cache.py`: `MemoryCache[T]`（LRU + TTL + 可选线程安全）
- `LLMResponseCache` 增加 `threading.Lock`（`generate_async` 并发安全修复）
- `generate_async` 同步缓存逻辑与 `generate()`

### 方向 5: Wiki/ASR 模块整理
- 4 个兼容 shim 文件增加 `DeprecationWarning`
- 测试导入路径修正到规范路径

### 影响范围
19 文件，+887 / -64 行。1,829 测试通过（含 1 预存 flaky）。

---

## v3.19.10 (2026-07-21)

ASR 引擎全面质量加固 — P0 字符串截断 + P1 正确性 + P2 健壮性 + P3 性能优化，共十四项修复。

### P0 严重 Bug

- **`prompt_optimizer.py` `protected_terms` 字符串截断**：`join(generator)[:60]` 对 join 后的字符串切片，导致术语被拦腰截断（如 `"概念BM25算"`）。改为先取列表前 N 项再 join。

### P1 正确性修复（4 项）

- **`corrector.py` 非修饰键校验**：新增 `_check_key()` 函数，热键含非修饰键（如 Z / F5）时联动校验，避免仅靠修饰键误触发。
- **`hotwords.py` 超时保护**：`executor.map` 无 timeout → 改用 `as_completed` + timeout，支持部分结果保留。
- **`formatter.py` `max_chinese` 参数化**：从硬编码 `max_chinese=10` 改为函数参数，与 `max_chars` 语义一致。
- **`coverage.py` 去重 `_count_chinese`**：复用 `iris.utils.tokenization.count_chinese`，移除本地重复实现。

### P2 健壮性修复（4 项）

- **`corrector.py` 书面中文预检查**：新增 `_looks_like_written_chinese()` 函数，在调用昂贵的 `osascript` 前快速过滤书面中文（标点≥2或含口语填充词），减少子进程开销。
- **`extractor.py` JSON 截断 warning**：`_parse_misreadings_response` 解析失败时 `logger.warning` 记录丢失术语数，避免静默丢数据。
- **`feedback.py` 空字符串校验**：`extract_mappings_from_corrections` / `extract_llm_discoveries` 增加 `if not wrong or not right: continue`。
- **`corrector.py` 冗余 `_last_text` 赋值移除**。

### P3 性能与代码质量（5 项）

- **`corrector.py`** `_diff_changes` / `_looks_like_written_chinese` import 升至模块顶部。
- **`corrector.py` Aho-Corasick 写指针优化**：`result_chars[:pos]` 切片复制 → `del result_chars[write_pos:]` 原地删除，减少内存分配。
- **`extractor.py` / `hotwords.py` worker 数动态获取**：`os.cpu_count()` 替代硬编码上限 8/6。
- **`_text_detector.py` 单字符代码分档**：`[{};]` 从一次触发改为需 ≥2 个代码特征才拦截，避免 ASR 转写中偶发单字符被误判。
- **`extractor.py` / `hotwords.py` 失败批次重试**：LLM 调用失败自动重试一次（2s 退避）。

### 影响范围

`src/iris/wiki/asr/` 子包 8 文件，+313 / -114 行。全部 111 个现有单元测试通过。

---

## v3.19.9 (2026-07-20)

双周报流水线全面质量加固 — P0 数据遗漏防护 + P1 内容质量提升，共九项修复。

### P0 修复（数据遗漏防护，3 项）

- **Stage 1 全空兜底**：LLM 返回有效 JSON 但四个级别全空时，触发 owner-map + 成员周报分级分配（owner 匹配 → high，其他成员周报 → medium，其余 → low），防止方向级数据静默遗漏
- **Stage 1 owner-map 注入**：文件清单标注作者字段 + prompt 显式输出 owner→子方向映射表，引导 LLM 将 owner 文件归入 high/medium
- **Stage 1 缓存方向数校验**：`load_stage1_filter()` 新增 `expected_count` 参数，缓存方向数不完整时自动废弃重跑，避免脏缓存导致部分方向 0 文件

### P1 改进（内容质量提升，6 项）

- **Stage 3 约束重构**：`max_items` 硬约束 → 子方向全覆盖 + 每子方向 ≤3 条 + 每条 ~50 字精简。解决 3 子方向抢 4 条配额导致部分子方向被合并的问题
- **Stage 3 brief 优先级排序**：按 Stage 1 分发（high/medium/low）+ owner 匹配计算优先级，确保高质量 brief 优先进入 LLM 上下文
- **Stage 4b 审查维度扩展**：新增子方向覆盖完整性检查（维度 4），条目数量规则改为每子方向 ≤3 条，审查项 10→11 重新编号
- **Stage 2 方向上下文增强**：注入子方向名称/责任人/目标信息 + `relevant_directions` 合并 Stage 1 分发，避免跨方向内容遗漏
- **Stage 2 截断提示优化**：超长文件（>50K 字）截断时附加提示，降低 LLM 对「无相关信息」的置信度
- **Stage 1 超时兜底**：并行超时后逐个补跑未完成方向（原方案静默丢弃），超时时间 120s→240s
- **key_indicators 端到端贯通**：Stage 3 合成 + Stage 4b 审查均注入 `key_indicators` 上下文
- **子方向顺序检测改进**：三级 fallback 匹配（全名 → 15 字符 → 10 字符）+ warning 提示优化

### 相关文件

`src/iris/analysis/service.py` (+170/-46)、`_biweekly_helpers.py` (+99)、`_biweekly_cache.py` (+12)、`_biweekly_collector.py` (+4)、`templates/prompt/biweekly_stage{3,4}*.md`（+34）

---

## v3.19.8 (2026-07-20)

检测路径全面改进 — 4 条检测路径（复杂输入 / ASR 文本 / ASR 覆盖 / Wiki 深度评估）P0~P2 十四项修复，二轮核查追加 4 项。

### P0 修复（正确性 Bug）

- **`coverage.py` 死代码删除**：`is_dangerous_mapping()` 第 55 行条件与第 53 行完全相同，永远不会执行，删除
- **`_reference_parser.py` RANGE_PATTERN 贪婪正则**：原 `r".*(.+\.md):..."` 的贪婪 `.*` 截断深层路径（如 `SOURCE/05-会议纪要/report.md:109-116` 只捕获到 `.md` 后缀），改为 `r"([^\s\[\]]+\.md):(\d+)-(\d+)"`，调用方同步改为 `search()` 支持行中任意位置
- **`deep_eval.py` 字符串表达式未赋值**：`"\n".join(...)` 结果被丢弃，修复方案 `problem` 字段永远为空；修复为 `page_list_str = "\n".join(...)` 并注入字段
- **`deep_eval.py` SourceLocator 加载无异常处理**：`_locator.load()` 遇文件损坏/缺失直接崩溃；包 `try/except (OSError, ValueError)` 输出定向提示

### P1 修复（设计缺陷）

- **`_types.py` 裸泛型类型**：`CoverageReport`/`DictQualityReport`/`AsrCorrection` 共 9 个字段 `list`/`dict` 改为 `List[str]`/`List[Tuple[str,str,str]]`/`Dict[str,int]`；导入补齐 `Tuple`
- **`coverage.py` 槽位效率去重 + 参数化**：`effective` 计算对噪音词 `set()` 去重防 negative；`analyze_coverage()` 新增 `max_slots: int = 500` 参数（向后兼容），docstring 同步更新
- **`_text_detector.py` 代码正则补全 + 参数签名化**：补 `from\s+\S+\s+import`，去除覆盖过宽的 `return\s`（中英混合场景误伤）；`_is_asr_text()` 三个阈值改为有默认值的参数
- **`_source_locator.py` 路径归一化双端一致**：`load()` 阶段对 chunk 的 `relative_path` 同步归一化（原只在 `lookup()` 阶段归一化，`./` 前缀路径无法命中）；`find_sibling_sources` 使用归一化路径；`search_sources_by_keywords` 的 `exclude_path` 参数归一化后比对；行号无精确匹配时 fallback 前添加 `logger.warning`

### P2 测试（+79 用例，总量 1,753）

- **新建 `tests/unit/test_text_detector.py`**（40 用例）：`_count_chinese` + `_is_asr_text` 长度边界 / 中文比例 / 代码特征 / URL / Markdown 全分支覆盖；含一个代码特征测试改用中英混合输入真正由 `{}` 触发（而非中文比例过滤）
- **`test_complex_input_detector.py`** 新增 6 个 `InputDetector.detect()` 集成用例：PNG 编码 / PDF 非编码 / 超大图跳过 / 不存在路径 / 混合类型 / 纯文本
- **`test_deep_eval_pure.py`** 新增 3 个 RANGE_PATTERN 回归用例：简单路径 / 深层路径（回归防贪婪截断）/ search 匹配行中嵌入路径
- **`test_deep_eval.py`** 新增 7 个 SourceLocator 用例：`./` 前缀归一化 / `/` 前缀归一化 / 反斜杠归一化 / 行号 fallback 回末尾 chunk / fallback `logger.warning` caplog（`lookup` + `lookup_with_context`）

---

## v3.19.7 (2026-07-19)

全面质量加固 — P0/P1/P2 七项优化：可靠性、向量缓存、代码拆分、单元测试补全、LLM 熔断。

### 改进

- **`_wiki.py` 静默异常修复（P0）**：5 处 `except Exception: pass` 全部补充 `logger.warning/debug`，涵盖 asr_profiles.json 加载、手动热词合并、ai_settings.json 写入、postprocess.json 写入等场景，CLI 错误不再无感知吞噬
- **向量缓存（P0）**：`retrieval/embedder.py` 新增 LRU + TTL 缓存层（`OrderedDict` + `threading.Lock`，128 条 / 600s），相同 query 反复 ask 时命中缓存不重复调用 embedding API，镜像 `enhanced.py` 既有模式
- **`corrector.py` 拆分（P1）**：834→712 行，剪贴板 I/O 提取至 `wiki/asr/_clipboard_io.py`，ASR 文本检测提取至 `wiki/asr/_text_detector.py`，`corrector.py` 保留 re-export 确保向后兼容
- **LLM 熔断机制（P2）**：`provider.py` 新增 `_CircuitBreaker`（threshold=5, reset_after=60s），集成到 `_fallback_loop`，连续失败自动开路、60s 后半开重试、成功后复位，防止 API 宕机时每次阻塞 90s

### 测试

- 新增 `tests/unit/test_biweekly_helpers.py`：48 个纯函数测试（`_biweekly_helpers.py` 全部无 I/O 函数）
- 新增 `tests/unit/test_graph_engine.py`：26 个图算法测试（`build` / `neighbors` / `find_path` / `orphans` / `bridges` / `degree_stats`，零 mock）
- 新增 `tests/unit/test_config_models.py`：35 个 Pydantic schema 测试（`BaseConfigModel` dict 兼容、validator 边界、嵌套模型组装）
- 单元测试总量：379 用例（+109），全部通过

---

## v3.19.6 (2026-07-19)

ASR 校正引擎加固 — max_mappings 配置化、替换词典热加载、手动热词合并机制。

### 改进

- **`max_mappings` 上限扩展与配置化**：替换词典上限 990→2000，移至 `config/asr_profiles.json` profile 配置，优先级链「CLI 参数 > profile > 默认值 2000」，后续调整零代码改动
- **替换词典热加载**：新增 `set_dict_path()` + `_check_dict_reload()`，每 5 秒检测 `data/asr_replace_dict.json` mtime，变化时自动重建 Aho-Corasick 自动机，`build-asr-prompt --deploy` 后无需重启进程
- **手动热词合并机制**：新增 `data/asr_manual_hotwords.txt`，用户手动添加的热词在 `--deploy` 时自动与 LLM 生成热词合并去重后写入 vocotype，手动热词永久保留不被覆盖

### 文档

- 配置示例 `asr_profiles.json.example` 同步更新，三个 profile 新增 `max_mappings` 字段

---

## v3.19.5 (2026-07-19)

全面质量加固 — 双周报流水线优化、ASR 子系统健壮性提升、测试覆盖补全。

### 改进

- **双周报 Stage 4 拆分**：`_stage4_assemble_and_review` 拆为 `_stage4a_assemble`（纯结构拼接，无 LLM）+ `_stage4b_review`（专项 LLM 审查），消除 9 项审查指令竞争；Stage 4 Prompt 去掉「组装终稿」任务描述，聚焦质量审查
- **`_TEAM_OKR_PATTERN` 配置化**：硬编码团队名单提升为 `app.biweekly_report.team_okr_patterns` 配置项，支持 `dept_op_keyword`（部门关键词）+ `team_okr_patterns`（排除列表）两个新字段，零代码改动应对组织架构变化；`app.json.example` 同步更新
- **Stage 3 子方向顺序后置校验**：新增 `_s3_check_subarea_order()`，合成完成后检查输出子方向顺序是否与 OP 定义一致，不一致记录 warning（不修改输出）
- **ASR 音近推断示例动态化**：`_render_v2` 改为从实际 `terms` 中动态选取 2 个人名 + 1 个项目名作为推断示例，替代硬编码的「大冒险→大模型」，更贴合当前知识库
- **`generate_misreadings` 超时修复**：移除 `min(len(batches), 8)` 上限（最大 720s），改为 `len(batches) * 90`，避免术语量大时批次超时丢失映射

### 修复

- **`load_op_document` fallback 日志**：兜底使用非部门级文件时，日志升级为 `warning` 并打印文件名，用户可感知
- **`app.json.example` 配置歧义**：移除 `"team_okr_patterns": []`（显式空列表会完全禁用过滤，与注释描述矛盾），改为不配置此项，注释说明"不配置 = 使用内置默认值；显式 `[]` = 完全禁用"
- **`_biweekly_helpers.py` import 位置**：`import logging` 移至文件顶部导入块（原在第 465 行末尾）
- **Stage 4 Prompt 变量名**：`{{direction_sections}}` 改为 `{{assembled_report}}`，语义与实际传入内容（完整组装文档）一致

### 测试

- **`test_biweekly_collector.py`**：新增 OKR 过滤逻辑 4 个测试用例（部门级优先、团队排除、fallback warning、自定义关键词）
- **`test_config.py`**（`TestWarnUnresolvedPlaceholders`）：2 个回归测试——`${IRIS_DATA_DIR}` 不误报 + 真正缺失变量仍触发 warning
- **`tests/unit/test_asr_prompt_optimizer.py`**（新建）：19 个单元测试覆盖 `_render_v2` 和 `_pick_inference_examples` 的边界情况（空术语、动态示例、映射数量上限、接口一致性等）
- 总测试数：**407 通过**（较上版新增 30 个）

---

## v3.19.4 (2026-07-19)

双周报生成逻辑优化 & 配置加载修复。

### 修复

- **`_biweekly_collector.py` OP 文档选择**：`load_op_document()` 曾误取个人/团队 OKR（如李四 OKR），改为按「数据部门」关键词正选 + 正则排除 `-团队名-人名-OKR` 模式
- **`loader.py` 占位符误报**：`_warn_unresolved_placeholders` 在 `resolve_path_vars` 之前执行，导致 `${IRIS_PROJECT_ROOT}` 等路径占位符误报

### 改进

- **Stage 0a Prompt**：支持 `### KR1：` 子方向格式；同 KR 下多个 KP 合并为一条 sub_area
- **Stage 3 Prompt 全面重写**：
  - `## ` 方向标题精简化（不照搬 OKR 原文）
  - 每方向关键进展最多 **4 条**，每条只保留核心结论 + 1-2 个数据点
  - 来源按时间优先级取最新（近一周优先）
  - 严格按 KR 编号顺序排列
  - 同 KR 下多个 KP 合并输出
- **Stage 4 Prompt 审查维度**：增加标题精炼、条目数、来源新鲜度检查
- **`app.json`**：新增 `report_author` 配置，启用双周报尾注
- **`llm.json`**：新增 3 条 ASR 路由规则（`asr_correction` / `asr_misreading` / `asr_hotword`），用量统计可独立区分 ASR 消耗

---

## v3.19.3 (2026-07-19)

交互体验 — `build-asr-prompt` 三阶段实时进度输出。

### 新增

- **`_progress.py`**：线程安全进度追踪器 `ProgressTracker`，并发批次实时输出，锁保护防交错
- **Phase 2 逐批进度**：`extractor.py` 误识别生成阶段新增逐批完成输出（此前完全静默）
- **Phase 级耗时**：每个 Phase 完成后输出耗时和产出摘要
- **总耗时汇总**：流程结束时打印全流程耗时和各阶段产出

### 修复

- **Phase 3 标签修正**：「LLM Prompt 优化压缩」→「校正提示词渲染」（实际无 LLM 调用，为 Python 模板直渲染）

---

## v3.19.2 (2026-07-19)

ASR Phase 1 基础设施 — 反馈驱动的反向优化闭环做准备。

### 新增

- **`_AhoCorasick.list_patterns()`**：返回全部已加载替换规则，供 Phase 1 僵尸规则检测使用
- **`extract_llm_discoveries()`**：从 feedback 中仅提取 `[LLM]` 标记的修正条目，区分词典命中 vs LLM 发现
- **`_daily_asr_audit()`**：daily-start 第 6 步 ASR 覆盖审计，纯本地零 LLM 成本，无产物时静默跳过

### 修复

- **`extract_mappings_from_corrections`** 修复 `[LLM]` 前缀未剥离导致解析错误的 bug
- **`run_forever`** 启动日志中模式计数改用 `list_patterns()`，修复预存的 `pattern_count` 变量未插值 bug

---

## v3.19.1 (2026-07-19)

ASR 子系统代码质量加固 — 6 项修复/优化。

### 修复

- **JSONL 反馈格式统一**：`save_correction()` 与 `_append_feedback_jsonl()` 字段集对齐，`llm_time_ms` 写入和加载路径一致
- **热词去重逻辑修正**：移除去重前的前置截断 `[:max_hotwords * 2]`，改为遍历全部候选后截断，避免高重复率场景下热词数不足
- **死代码清理**：移除 `prompt_optimizer.py` 中已废弃的 `build_optimize_prompt()` 和 `_clean_text()` 方法（V3 起由 `_render_v2()` 替代）

### 优化

- **等待策略改进**：`_replace_text_in_place` 从固定 `delay 0.2s` 改为基线等待 + 剪贴板稳定性轮询，总等待 ≤1.15s
- **常量复用**：`coverage.py` 用 `get_wiki_prefix()` 替换函数内硬编码的 prefix_map

---

## v3.19.0 (2026-07-19)

ASR 实时校正引擎 — 从离线配置编译器升级为 vocotype 实时校正服务。

### 新增模块

- **`iris-asr-corrector`** 常驻守护进程：剪贴板监听 vocotype ASR 输出，Aho-Corasick 多模式匹配 + LLM 编辑助手双重校正，自动反馈数据采集（`data/asr_feedback.jsonl`）
- **`iris-asr-audit`** 覆盖分析：热词覆盖率、噪音检测、高危映射检查、格式错误检查，纯本地秒级运行
- **`iris-asr-report`** 手动纠错：从剪贴板读取 ASR 原文 + 用户提供正确文本，写入反馈数据

### 策略 Prompt V3

- Python 模板直渲染替代 LLM 生成，消除输出不稳定性
- 编辑助手角色：纠错 + 润色 + 领域保护名单
- Prompt ~930 字，支持热加载（文件变化自动重载）

### 质量加固

- 替换词典高危映射过滤：单字高频中文（在、是、的…）不得作为误识别目标
- deepseek-v4-flash 推理关闭（`thinking: disabled`），消除 CoT 泄漏
- CoT 安全网：LLM 输出 > 输入 ×3 时自动降级为词典结果
- 词级 diff 追踪 LLM 修改（替代字符级拆分）
- 处理耗时追踪：`llm_time_ms` 字段

### CLI 变更

- 新增 `asr-corrector`、`asr-audit`、`asr-report` 三个命令
- `build-asr-prompt` 新增 `--deploy` 一键部署到 vocotype
- 协议版本 3.10 → 3.11

---

## v3.18.9 (2026-07-17)

代码质量加固 — 并发安全、可观测性、成本控制、配置化。

### 并发安全（P1）

- **内存系统 FileLock**：`CorrectionMemoryStore` / `UserProfileMemoryStore` 的读-改-写操作（`apply_text_update` / `delete` / `save`）改用 `FileLock` 包裹，防止多进程并发时后写者覆盖前写者修改；`manager.export_to_file()` 改用原子写入（`_atomic_write_json`）替换直接 `write_text`

### 可观测性（P2）

- **向量索引模型追踪**：`meta.json` 新增 `embedder_model` 字段，切换嵌入模型后加载时发出 `WARNING` 提示重建索引；`TextEmbedder` 暴露 `model` 属性
- **`.env` 行尾注释剥离**：`load_env_file()` 对非引号值剥离行尾 ` # comment`，避免注释内容污染变量值
- **未解析占位符警告**：配置加载后若仍含 `${VAR}` 占位符（变量缺失），以 `WARNING` 日志输出字段路径，提升配置问题诊断效率

### 成本控制（P2）

- **Stage2 多模态 `max_tokens`**：`generate_multimodal()` 在 Provider / LLMService / pipeline 三层新增 `max_tokens` 参数；Stage2（adv_model 分析）默认 `max_tokens=4096`，防止大型 PDF/视频输出失控

### 健壮性与可配置性（P3）

- **lark-cli 不可用立即 fallback**：`_run()` 检测 `FileNotFoundError` 后直接抛出 `FeishuClientError`（提示安装命令），不再做 3 次无效退避重试
- **Wiki 证据阈值配置化**：`CANDIDATE_EVIDENCE_THRESHOLDS` 移至 `wiki.json` 的 `discovery.evidence_thresholds` 节点，`build_candidates()` 优先读取外部配置，代码常量保留为回退默认值

---

## v3.18.8 (2026-07-17)

性能优化 — PersonEnricher 飞书 API 频率限制修复。

### 人物丰富优化

- **预先过滤已丰富页面**：新增 `_needs_enrichment()` 方法，在调用飞书通讯录 API 前先检查 frontmatter，跳过已含 department/email 的页面（绝大多数人员可跳过），从根本上减少 API 调用量
- **自适应批间延迟**：成功时逐步恢复至 3s，失败（检测到频率限制）时翻倍至上限 30s，避免退避后再次触发的振荡
- **批次大小调低**：`_BATCH_SIZE` 20 → 10，单批 API 负载减半

---

## v3.18.7 (2026-07-17)

工程优化 — CI/CD 基础设施、测试分层重组、Wiki 模块重构。

### CI/CD 基础设施

- 新建 `Makefile`：`test`、`test-unit`、`test-integration`、`lint`、`lint-fix`、`format`、`clean` 目标
- 新建 `.pre-commit-config.yaml`：ruff check + format hooks
- 新建 `.github/workflows/ci.yml`：Python 3.9-3.12 矩阵，lint → unit → integration → coverage
- 新建 `Dockerfile`：Python 3.9 开发环境

### 测试分层重组

- 新建 `tests/unit/`（199 用例，0.5s 快速反馈）和 `tests/integration/`（1,314 用例）
- 通过 `pytest_collection_modifyitems` 自动按路径标记，`make test-unit` / `make test-integration` 可独立运行
- 新增 46 个核心基础设施测试：`FakeLLMProvider`、`SharedThreadPool`、`script_loader`、`atomic_write_json`、常量校验等
- 测试总数 1,467 → 1,513，覆盖率 59.86% → 60.42%

### Wiki 模块重构

- 从 `graph.py`（751→215 行）提取 `_graph_engine.py`（174 行）：`_GraphEngine` + `GraphNode` + `GraphEdge` 独立，消除与 `_relation_extractor.py` 的循环导入隐患
- ASR 子系统物理重组：5 文件移入 `wiki/asr/` 子包，提取 `_types.py`（`AsrTerm`/`AsrPromptVersion`）零依赖叶子节点，切断五文件循环导入
- 原路径保留 shim 文件，所有外部调用方向后兼容

### 代码质量

- 修复 8 个 F821（未定义名称）：补充 `logger`、`Optional` 导入、`TYPE_CHECKING` 守卫
- 修复 4 个 E741（模糊变量名）+ 2 个 F402（循环变量遮蔽导入）
- ruff 对 F821/E741/F402 零错误

---

## v3.18.6 (2026-07-17)

开源脱敏补充清理 — 上一轮安全审查遗漏项修复。

### 内部标识符通用化

- 数据源默认名称通用化（7 处：配置示例、代码默认值、元数据路径、帮助文本）
- 移除内部共享工作空间名称注释（`_source_locator.py`）

### 第三方服务引用脱敏

- 行程单提取脚本重命名为通用名称 + 内容品牌词脱敏
- CLI 命令名同步更新

### CHANGELOG 反向泄露修复

- 移除历史脱敏记录中反向暴露的原始值（部门/项目/公司/个人/路径名）

### 文档同步

- CLAUDE.md、README.md、CHANGELOG.md 版本号与内容同步至 v3.18.6

### 版本

- 产品版本 3.18.5 → **3.18.6**
- 协议版本不变（3.10）
- 数据版本不变

---

## v3.18.5 (2026-07-17)

新增项目级 Skill — `iris-daily-start` 每日启动维护。

### Skill 化

- **新增 `iris-daily-start` Skill**（`.claude/skills/iris-daily-start/SKILL.md`）：将 CLI 命令 `daily-start` 封装为 Claude Code 项目级 Skill，用户可通过自然语言「daily start」「每日启动维护」一键触发全自动管道
  - 5 步管道：记忆同步与维护 → 扫描切块 + 向量索引 → Wiki 自动维护 + 人员丰富 + 图谱刷新 → 导航索引 → LLM 用量概要
  - 与 `iris-wiki` Skill 互补：daily-start 是全自动日常维护，iris-wiki 是交互式知识策展
- CLAUDE.md 更新：Skill 数量 7→8，技能列表新增 `iris-daily-start`

### 版本

- 产品版本 3.18.4 → **3.18.5**
- 协议版本不变（3.10）
- 数据版本不变

---

## v3.18.5a (2026-07-17)

更新 adv_model 降级链配置。

### 配置

- 默认模型：`qwen3.6-plus` → **`qwen3.7-plus`**
- 重构降级链（6 级，按优先级）：
  1. `qwen3.7-plus` — 默认增强模型
  2. `qwen3.7-plus-2026-05-26` — 1 级 fallback
  3. `qwen3.6-plus-2026-04-02` — 2 级 fallback
  4. `qwen3.6-flash` — 3 级 fallback，轻量多模态
  5. `qwen3.6-27b` — 4 级 fallback，纯文本
  6. `qwen3.5-plus-2026-04-20` — 兜底 fallback
- 移除旧版本：`qwen3.6-plus`、`qwen3.5-plus`（无快照版本）

### 版本

- 产品版本不变（3.18.5，配置 patch）
- 协议版本不变（3.10）
- 数据版本 3.5（llm.json schema 不变）

---

## v3.18.4 (2026-07-17)

代码质量优化 — 正确性修复、技术债清理、模块拆分、测试补充。

### 正确性修复（P0）

- **`retrieval/enhanced.py` 裸 except 修复**：`EnhancedRetriever.__init__` 中 ConfigBundleV2 读取的 `except Exception: pass` 改为 `logger.debug`，异常不再静默丢失
- **`_rrf_fuse` 向量命中条件修复**：纯向量命中补充条件从 `len(hit_by_id) < top_k`（常量，逻辑错误）改为 `len(result) < top_k`（正确判断当前结果数）

### 技术债清理（P1）

- **`retrieval/enhanced.py` rrf 配置统一**：`retrieval_cfg` 存为 `self._retrieval_cfg`，`search()` 中 rrf 配置直接复用，消除 `__init__` 和 `search()` 双轨访问不一致
- **`core/async_http.py` 接入 `shared_pool`**：移除独立 `_sync_pool` 全局变量，改用 `shared_pool.get_executor(8)`；`thread_pool.py` 新增 `get_executor()` 公共方法

### 模块拆分（P2）

- **`wiki/graph.py` 关系提取层独立**：LLM 关系提取逻辑（`_extract_page_relations`、`_parse_triples`、`_triple_obj_to_edge`、`_save_page_relations`、`_find_changed_pages`、`_format_entity_list`、`_RELATION_EXTRACT_PROMPT`、`_safe_filename`）迁移至新文件 `wiki/_relation_extractor.py`
  - `graph.py`：973 → **747 行**（−226 行）
  - `WikiGraph.extract_relations()` 变为薄委托层，调用 `RelationExtractor.extract()`
  - 向下兼容：`_safe_filename` 在 `graph.py` 重导出，已有测试不变

### 测试补充（P3）

- **DeprecationWarning 修复**：`test_memory_lifecycle.py` `datetime.utcnow()` → `datetime.now(timezone.utc).replace(tzinfo=None)`，消除最后一个 DeprecationWarning
- **`llm/service.py` mock 测试**（+14）：缓存命中/未命中/写入、`LLMProviderError` 传播、`get_cache_stats`/`clear_cache`、`generate_multimodal`、`generate_async` 缓存命中和同步路径
- **`memory/session.py` 测试**（新文件，+23）：`SessionMemoryStore` 全路径（load/save/disabled/dedup/wiki_topics）+ 纯函数（`_build_topics`、`_update_topic_threads`、`_build_recent_summary`）
- **`test_graph.py` 迁移**：`TestParseTriples` 从 `WikiGraph._parse_triples()` 迁移为直接测试 `RelationExtractor._parse_triples()`

### 版本

- 产品版本 3.18.3 → **3.18.4**
- 协议版本不变（3.10）
- 数据版本不变
- 测试：1,439 → **1,467**（+28），测试文件 83 → **85**
- `llm/service.py` 覆盖率：68% → **97%**；`memory/session.py`：85% → **100%**

---

## v3.18.3 (2026-07-17)

全面测试补充 + 覆盖率里程碑 — 纯函数测试、CLI 集成测试、核心模块覆盖。

### 测试补充（+216 用例）

- **纯函数模块**（5 新文件）：`feishu/_shared` (23)、`retrieval/vector_index` (15)、`ingest/pdf_extractor` (7)、`complex_input/detector` (15)、`wiki/asr_hotwords` (21)、`trello/llm+models` (13)
- **CLI 集成测试**（1 新文件）：`test_cli_handlers` (21) — check_config/route_model/scan/search/status/diagnose/memory/wiki_lint/graph/usage
- **扩展已有测试**：`analysis_helpers` (+13)、`cli_helpers` (+13)、`navigation` (+9)、`wiki_discovery` (+3)
- **数据类测试**（2 新文件）：`person_enricher` (8)、`trello_pure` (13)

### 覆盖率里程碑

- 53% → **60%**（+7%）
- 1,223 → **1,439**（+216）
- 73 → **83** 测试文件（+10）
- 警告 9 → **0**

### 版本

- 产品版本 3.18.2 → **3.18.3**
- 协议版本不变（3.10）
- 数据版本不变

---

## v3.18.2 (2026-07-16)

文档版本号同步 + 测试补充 + 去抖 bug 修复。

### Bug 修复

- **文件监听去抖**：`ingest/watcher.py` 中 `_debounce` 首次事件因 `time.monotonic()` 在 macOS 上起始值过小（~0.005s）被 `now - 0 >= 2.0` 条件误过滤，改为 `key not in self._recent_events` 首次放行

### 测试

- 新增测试：`config/secrets` 12 用例、`ingest/watcher` 5 用例、`output/formatter` 扩展 12 用例
- 单元测试 1,265 → **1,291**（+26），覆盖率 53%→**54%**

---

## v3.18.1 (2026-07-16)

全栈代码质量优化 — 异常处理、性能、线程池、缓存、配置架构全面升级。

### 稳定性修复（P0）

- **异常吞噬修复**（15 文件）：所有 `except Exception` + 裸 `pass` 改为 `logger.error/warning/debug` + 具体异常类型
- **文件 I/O 编码统一**：全部 `read_text`/`write_text` 显式 `encoding="utf-8"`
- **subprocess 超时审查**：确认 Keychain 10s / 飞书 client 60s 合理

### 可维护性提升（P1）

- **共享线程池**：新增 `core/thread_pool.py`，替换 6 个模块中每次新建 `ThreadPoolExecutor` 的模式
- **ConfigBundle 统一 Pydantic v2**：`ConfigBundle` 从 dataclass 迁移为工厂函数，委托给 `ConfigBundleV2.from_dicts()`，缺失字段自动填充默认值
- **大文件拆分**：`evaluation/deep_eval.py` 883→773 行，抽出 `_reference_parser.py`（Wiki 引用解析）
- **核心模块测试**：新增 42 用例（`write_guard` 8 + `locks` 8 + `feishu client` 11 + 其他 15）

### 性能优化（P2）

- **LLM 缓存 LRU 驱逐**：从每 50 次全目录扫描改为内存 `OrderedDict` O(1) 维护
- **BM25 统计缓存**：全局 BM25 统计量写入磁盘缓存，通过 chunk 索引 mtime 判新

### 工程成熟度（P3）

- **警告过滤**：`pyproject.toml` 过滤 SwigPy DeprecationWarning 和 pytest 临时文件清理警告（9→0）
- **飞书退避优化**：退避算法 `1.2^n` → `2^n + 随机抖动`
- **字段默认值**：`ModelItem.supported_inputs`/`use_cases`、`WikiConfig` 全字段添加默认值
- **数据源验证宽松**：`DataSourceConfig` 全部禁用时改为 warn 而非 raise
- **文件监听去抖修复**：`ingest/watcher.py` 中 `_debounce` 的首次事件因 `time.monotonic()` 起始值过小被误过滤，改为 `key not in self._recent_events` 首次放行

### 版本

- 产品版本 3.18.0 → **3.18.1**
- 协议版本不变（3.10）
- 数据版本不变

### 测试

- 新增测试模块：`config/secrets`（12 用例）、`ingest/watcher`（5 用例）、`output/formatter` 扩展（+12 用例）
- 单元测试 1,223 → **1,291**（+68），73 文件，覆盖率 53%→**54%**

---

## v3.18.0 (2026-07-15)

开源脱敏全面清理（方案B深度清理）—— 为开源发布做准备的系统性安全加固。

### 源码脱敏

- `src/iris/evaluation/deep_eval.py`：两处硬编码内部服务名称替换为通用描述
- `src/iris/llm/provider.py`：内部算法平台代号（原名含内部标识）→ `custom-algo-platform`
- `src/iris/wiki/discovery_rules.py`：`HIGH_VALUE_TOPIC_HINTS` 业务方向特征泛化，`STOPWORDS` 移除残留学号/内部词
- `src/iris/wiki/graph.py` / `backlink.py`：文档字符串示例中的内部项目名替换为通用占位符
- `templates/prompt/biweekly_stage3_direction.md`：错误示范中的内部业务术语替换
- `templates/wiki/generate_person.txt` / `generate_generic.txt`：示例中的内部项目名替换

### 测试脱敏（15 个文件）

- 内部部门名 → 通用占位符
- 内部项目名 → 通用占位符
- 公司名称 → 通用占位符
- 个人姓名 → 通用占位符
- 内部品牌词 → 通用词

### 文档脱敏

- **CHANGELOG.md** 全量审查（983 行）：移除所有版本记录中反向泄露的真实姓名、内部项目代号、企业邮箱域名
- **CLAUDE.md**：Obsidian vault 路径变量化（内部路径名 → 通用变量）
- **pyproject.toml** / **LICENSE**：作者名匿名化

### Git 历史全面重写

- 使用 `git filter-repo` 全文替换全部 92 个提交中的敏感信息
- 创建备份分支后执行，完成后验证并删除

### 新增文件

- `CONTRIBUTING.md`：贡献指南（提交规范/开发环境/安全注意事项）
- `SECURITY.md`：安全政策（漏洞报告流程/安全实践/支持版本）

### .gitignore 强化

- 新增 `.claude/settings.local.json` 规则
- 新增 `.git-filter-replacements.txt` 规则

### 版本

- 产品版本 3.17.1 → **3.18.0**
- 协议版本不变（3.10）
- 数据版本不变

### 测试

- 单元测试 1,223 通过不变

---

## v3.17.1 (2026-07-15)

SOURCE 结构优化：新增「工作简报」栏目 + bug 修复。

### 新功能

- **SOURCE 新增 09-工作简报/**：用于存放从聊天记录、多会议总结、邮件等多渠道聚合生成的项目进展简报和工作简报。规范命名 `{YYYYMMDD}-简报-{topic}（from{source_type}）.md`。
- **简报归档**：已迁移两份简报至新栏目（会议纪要聚合 + 某流程优化方案推动进展）。

### Bug 修复

- **argparse 冲突修复**：`--incremental` 参数在 CLI 中定义两次导致 `transcribe-meeting` 等命令无法运行，已移除重复定义。

### 文档更新

- `CLAUDE.md`：SOURCE 目录更新为 9 类分层，新增 09-工作简报 说明。
- `SOURCE/_INDEX.md`：新增工作简报栏目说明及命名规范。

### 测试

- 单元测试 1,223 通过不变

### 维护（2026-07-15）

全维度 Wiki / 索引 / 知识图谱质量评估与自动修复。

**评估结果**
- Wiki lint：192 页，43 条断裂链接，81 条孤立页，1 个草稿
- 深度评估：232 条引用中 121 条源缺失，2 处信息遗漏（涉及 3 页）
- 知识图谱：192 节点 / 763 边，16 个孤立节点，图密度 0.021

**自动修复**
- **断裂链接**：AI评估框架 + 项目Beta时间线 2 页重新生成，断裂 43→41
- **草稿发布**：项目Alpha `draft` → `active`
- **源索引**：重建 chunk 索引（703→4,096）+ 向量索引（7,004→7,035）
- **信息补充**：智能问答服务等 3 页重新生成，补充遗漏内容
- **图谱优化**：孤立节点 16→4（-75%），wikilink 边 461→476（+15），桥接节点 58→64（+6），图密度 0.0208→0.0212
- **frontmatter 修复**：wiki-lint --fix 修复 1 处缺失

**后续操作**
- `daily-start` 全面更新完成（记忆同步 → 自治维护 → 扫描/切块/向量 → Wiki 增量 → 图谱刷新 → 用量统计）

---

## v3.17.0 (2026-07-15)

代码质量全面优化（P0-P3）：全局变量安全加固 + 异常处理精细化 + 模板加载统一 + ThreadPool 超时 + LRU 缓存驱逐 + 大文件拆分 + 测试大幅扩充。

### 工程质量

**P0 — 资源安全**
- `core/async_http.py`：全局 `ThreadPoolExecutor` 注册 `atexit` 清理，消除进程退出时线程池泄漏
- `config/loader.py`：`_plaintext_keys_warned` 全局标志用 `threading.Lock` 双重检查锁保护，消除多线程竞速

**P0 — 异常捕获精确化**
- `wiki/graph.py`：`except (LLMProviderError, Exception)` 拆分为两条分支（LLM 错误 warning，意外错误 error+exc_info），消除最危险的静默失败点

**P1 — feishu 模块诊断性提升**
- `feishu/chat_digest.py`：新增 logger，LLM 调用失败拆分为 `LLMProviderError`/`Exception`，写入失败改为 `OSError`
- `feishu/doc_convert.py`：新增 logger + `URLError` import，路径安全检查改为 `OSError/ValueError`，下载失败改为 `OSError/URLError/FeishuClientError`

**P1 — 模板加载统一**
- 新增 `utils/template_loader.py`：`load_template(relative_path)` 统一从 `templates/` 加载
- 消除 4 处重复实现（`wiki/generator.py`、`complex_input/pipeline.py`、`wiki/term_extractor.py`、`evaluation/deep_eval.py`）

**P2 — ThreadPool 超时标准化**
- `wiki/term_extractor.py`：`executor.map` 添加 `timeout=批次数*90`，捕获 `FuturesTimeoutError`
- `wiki/generator.py`：`as_completed` 添加 `timeout=max(300, 页数*60)`，超时时记录未完成页列表
- `analysis/service.py`：Stage 1/2/3 三处均添加超时（30/60/60 秒/项），消除线程泄漏风险

**P2 — LRU 缓存驱逐**
- `llm/cache.py`：`LLMResponseCache` 新增 `max_entries`（默认 2000）参数
- 每写入 50 次触发 `_evict_lru()`，按 `cached_at` 删除最旧条目，防止磁盘无界增长
- `stats()` 新增 `max_entries`、`evictions` 字段

**P2 — 超大文件拆分**
- `analysis/service.py` 1232→**805** 行（-35%）：模块级辅助函数提取为 `analysis/_biweekly_helpers.py`（464 行）
- `evaluation/deep_eval.py` 1100→**883** 行（-20%）：数据类提取为 `evaluation/_types.py`，`SourceLocator` 提取为 `evaluation/_source_locator.py`

**P3 — LLM 调用接入缓存层**
- `wiki/graph.py` `_extract_page_relations`：从 `provider.generate()` 改为 `llm_service.generate(temperature=0)`，重复提取同一页面命中缓存免 API 调用

### 测试

- 912 → **1223**（+311）：新增 13 个测试文件
  - `test_biweekly_helpers.py`（60 用例）、`test_source_locator.py`（24）、`test_context_loader.py`（14）
  - `test_llm_cache_lru.py`（13）、`test_retrieval_searcher_pure.py`（19）、`test_metrics_and_types.py`（19）
  - `test_memory_long_term.py`（18）、`test_memory_manager.py`（12）、`test_deep_eval_pure.py`（20）
  - `test_wiki_searcher_pure.py`（26）、`test_tokenization.py`（19）、`test_chunker_pure.py`（26）
  - `test_wiki_discovery_utils_extended.py`（46）

### 版本

- 产品版本 3.16.0 → **3.17.0**
- 协议版本不变（3.10，无新 CLI 命令）
- 数据版本不变

### 项目指标

- 源文件：117 → **122**（+5：`_biweekly_helpers` / `_types` / `_source_locator` / `template_loader` / `analysis/_biweekly_helpers`）
- 测试文件：59 → **72**（+13）
- 单元测试：912 → **1223**（+311）
- 覆盖率阈值：50% → **53%**
- `analysis/service.py`：1232 → **805** 行
- `evaluation/deep_eval.py`：1100 → **883** 行

---

## v3.16.0 (2026-07-15)

全栈优化（P0-P3）：结构化日志 + async/await + 多工作空间 + 文件监听 + Prompt 外部化 + Wiki 引用校验 + LLM 缓存 + 增量 Chunk + 图谱引擎升级 + Config 迁移 + 指标导出 + 测试补齐。

### 新功能

**LLM 响应缓存（llm/cache.py）：**
- `LLMResponseCache`：基于 prompt hash 的磁盘缓存，两级目录结构（`data/cache/llm_responses/{prefix}/{hash}.json`）
- 仅缓存 temperature=0 的确定性调用，temperature>0 自动跳过
- 可配置 TTL（默认 3600s），过期自动清理
- 集成到 `LLMService.generate()`：命中缓存直接返回，未命中写入缓存
- `LLMService.get_cache_stats()` / `clear_cache()`：监控命中率和手动清空

**增量 Chunk 构建（ingest/scanner.py + chunker.py）：**
- `MarkdownScanner.scan_source_by_name(incremental=True)`：增量扫描，比较当前文件与上次扫描摘要（mtime + hash），仅返回新增/修改文件
- 同步检测已删除文件（`_deleted_paths`），chunker 自动清理旧 chunk
- 未变更文件保留已有 chunk，避免不必要的重新分块
- CLI：`iris build-chunks --incremental`（`_cli_main.py` 新增 `--incremental` 参数）

**知识图谱引擎升级（wiki/graph.py）：**
- 新增 `_GraphEngine` 抽象层：优先使用 NetworkX（`networkx>=3.0`），不可用时自动回退纯 Python
- NetworkX 模式下使用 `nx.DiGraph` 存储，`shortest_path` / `degree` / `in_degree` 等图算法开箱即用
- 重构 `neighbors()` / `find_path()` / `find_orphans()` / `find_bridges()` / `density_report()` 委托给引擎
- `pyproject.toml` 新增 `[project.optional-dependencies] graph = ["networkx>=3.0"]`

### 代码重构

**Prompt 模板外部化（P1-2）：**
- `generator.py`：`_build_generic_update_prompt` / `_build_person_update_prompt` / `_fallback_markdown` 优先加载外部模板（`templates/wiki/update_generic.txt` 等），保留内联 fallback
- `deep_eval.py`：`ACCURACY_PROMPT_TEMPLATE` / `PAGE_ACCURACY_PROMPT_TEMPLATE` / `COMPREHENSIVENESS_PROMPT_TEMPLATE` → `_get_accuracy_prompt()` 等函数，从 `templates/prompt/*.md` 加载
- `pipeline.py`：`_STAGE1_TEMPLATE` / `_STAGE3_TEMPLATE` → `_get_stage1_template()` / `_get_stage3_template()`
- `term_extractor.py`：`_build_misreadings_prompt` 新增 `_load_misreadings_template()` 外部加载
- 新增 9 个模板文件：`templates/wiki/update_generic.txt` / `update_person.txt` / `fallback_markdown.txt` + `templates/prompt/accuracy_check.md` / `page_accuracy_check.md` / `comprehensiveness_check.md` / `stage1_instruction.md` / `stage3_integrate.md` / `misreadings.md`

**Wiki 生成内置引用描述校验（P0-2）：**
- 所有 4 个 Wiki 生成/更新 Prompt 模板增加强制引用格式要求：每条引用附 10-30 字事实断言描述
- `WikiGenerator.check_reference_quality()`：解析 `## 参考来源` 章节，按描述完整性评级（good/fair/poor/no_refs）
- `build_page()` / `_update_page_with_content` 集成质量记录：生成/更新后自动检查引用质量，poor/fair 时日志警告

**ConfigBundle 渐进迁移试点（P1-3）：**
- `qa/service.py` 文档化 Pydantic 迁移路径
- `retrieval/enhanced.py` 兼容新旧两种配置访问方式（优先 ConfigBundleV2 属性访问，fallback dict）

### 测试

- 754 → **912**（+158）：
  - 新增 `test_qa_helpers.py`（`infer_evidence_type`/`intent_title`/`group_title`/`is_memory_only_instruction`/`infer_question_type`/`block_bonus`，41 用例）
  - 新增 `test_wiki_pure.py`（`_slugify_title`/`normalize_title`/`extract_terms`/`extract_persons`/`_extract_wiki_content`/`_validate_update_output`/`check_reference_quality`，41 用例）
  - 新增 `test_llm_cache.py`（`LLMResponseCache` put/get/stats/clear/TTL/目录结构，15 用例）
  - 新增 `test_wiki_discovery.py`（`should_merge`/`merge_candidates`/`prefer_candidate_title`/`build_candidates`/`suppress_path_concentrated_noise`，24 用例）
  - 新增 `test_qa_context.py`（`PromptContextPacker.pack`/`_compress_text`，12 用例）
  - 新增 `test_memory_working.py`（`WorkingContextStore` save/load/update/render_for_prompt，10 用例）
  - 新增 `test_p3_features.py`（`MetricsExporter`/`WorkspaceConfig`/`SourceWatcher`，19 用例）
  - `qa/helpers.py` **100%**，`memory/working.py` **94%**，`qa/context.py` **87%**，`llm/cache.py` **76%**，`wiki/discovery_utils.py` **65%**

### 工程基础设施

- 覆盖率阈值 **49% → 50%**（`fail_under = 50`）
- 可选依赖：`networkx>=3.0`（graph）、`httpx>=0.27`（async）

### 版本

- 产品版本 3.14.1 → **3.16.0**
- 协议版本 3.9 → **3.10**（新增 `metrics-export` / `watch` / `workspace` 命令）
- 数据版本不变

### 项目指标

- 源文件：110 → **117**（+7：cache / async_http / metrics / workspace / watcher / logging 重写 / graph engine 内置）
- 模板文件：16 → **25**（+9：外部化 Prompt 模板）
- 测试文件：50 → **57**（+7）
- 单元测试：754 → **912**（+158）
- CLI 命令：48 → **51**（+metrics-export / watch / workspace）
- 覆盖率：49% → **50.37%**

---

## v3.14.1 (2026-07-15)

代码质量全面优化：CLI 模块拆分 + 高复杂度函数重构 + 测试补齐 + 覆盖率基础设施 + 异常审查 + 文档完善。

### 代码重构

**CLI handlers 按功能域拆分（app/cli/handlers.py → _handlers/ 子模块）：**
- 1480 行单文件 → 80 行聚合层 + 4 子模块（`_wiki` / `_data` / `_content` / `_system`，最大 478 行）
- `_cli_main.py` 零改动，`COMMAND_HANDLERS` 向后兼容
- 所有 handler 函数及内部 helper 通过 `handlers.py` 重新导出

**analysis/service.py 高复杂度函数重构：**
- `_stage3_synthesize_directions()`（原 180 行，复杂度 ~43）→ 提取 `_s3_synthesize_direction_section()` 方法 + 5 个模块级辅助函数（`_s3_build_direction_index` / `_s3_index_briefs_by_direction` / `_s3_build_concept_boundaries` / `_s3_load_historical_context` / `_s3_extract_strategic_insights`）
- 新增 `_s3_format_briefs()` 静态方法，分离 brief 格式化逻辑

### 测试

- 687 → **754**（+67）：
  - 新增 `test_validation.py`（safe_int/float/parse_json/required_keys/get_str/get_list，32 用例）
  - 新增 `test_embedder.py`（TextEmbedder 构造/配置/向量提取，16 用例）
  - 新增 `test_llm_service.py`（GenerationResult 不可变性/LLMService 构造/generate 路由上下文，10 用例）
  - 新增 `test_navigation.py`（NavBuildResult/字符序列匹配/日期提取/死链检测，19 用例）

### 工程基础设施

- **pytest-cov 集成**：`pyproject.toml` 新增 `[tool.coverage.run]` / `[tool.coverage.report]`，基线覆盖率 49%，`fail_under = 49`
- **ruff BLE001 豁免**：`pyproject.toml` 新增 `[tool.ruff.lint]` 配置，项目级豁免盲 except（有意容错策略）
- **`retrieval/searcher.py`** 静默吞错处补充 `logger.warning`（Chunk 索引加载失败）

### 文档

- README 补充「开发环境」章节（安装/测试/项目结构图）
- CLAUDE.md 指标更新：测试 754 / 覆盖率 49% / 110 文件 / handlers 4 子模块
- 优化清单 memory 同步至当前状态

### 版本

- 产品版本 3.14.0 → **3.14.1**
- 协议版本保持 **3.9**（无新 CLI 命令）
- 数据版本不变

### 项目指标

- 源文件：106 → **110**（+4：_handlers/ 子模块）
- 测试文件：46 → **50**（+4）
- 单元测试：687 → **754**（+67）
- CLI 命令：48（不变）

---

## v3.14.0 (2026-07-15)

四方向全面优化：测试覆盖补齐 + 用量统计深化 + 图谱查询命令 + VIDEO 多模态。

### 新功能

**LLM 成本估算与预算预警（llm/usage_tracker.py）：**
- 新增价格表 `config/llm_pricing.json`（gitignored，`.example` 版本控制）：按 provider/model 配置每 1000 token 单价 + 货币 + 可选月度预算
- `load_pricing()` / `lookup_price()`：加载价格表并按 (provider, model) 匹配单价，支持 `_default` 兜底，缺失静默返回空表
- `UsageTracker.stats_with_cost()`：在 `stats()` 基础上按段估算成本，返回 `{rows(含 cost), unpriced_models, currency}`；部分定价时只计已定价模型成本，未定价模型单列
- `usage-stats --cost`：pretty 模式增列「估算费用」+ 货币 + 未定价模型提示；JSON 模式 rows 内含 `cost`
- `daily-start` 集成用量概要：payload 新增 `usage_summary`（今日/本周/本月调用与 token）+ 超预算时 `budget_warning`，纯本地读取零 LLM 调用

**知识图谱查询命令 `graph-query`：**
- `iris graph-query --op <neighbors|related|path|orphans|bridges|density>`，复用 `WikiGraph` 全部查询 API，零图谱逻辑改动
- 参数：`--node`（目标节点）/`--to`（path 终点）/`--hops`（邻居跳数）/`--min-degree`（桥接阈值）
- pretty 模式为每种 op 提供可读输出：邻居按类型分组、路径渲染为 `A →[关系]→ B`、密度报告表格、桥接节点跨类型标注
- 图谱未构建时提示先运行 `build-graph`

**VIDEO 多模态支持（complex_input/video_adapter.py）：**
- 新增 `VideoAdapter`：ffmpeg 均匀抽取关键帧（base64 → EncodedImage）+ ffmpeg 抽音轨 → Whisper 转写
- 优雅降级：ffmpeg 缺失抛 `VideoAdapterError`（上层降级为"暂不支持"）；whisper 缺失/无音轨时仅丢转写、保留帧分析
- `pipeline._stage2_video`：转写文字 + 帧图片组装为多模态 content 送 adv_model；既无帧也无转写时明确跳过
- 三阶段流水线 Stage 2 现覆盖 图片/PDF/DOCX/VIDEO 四类，移除 VIDEO "暂不支持" 占位路径

### 测试

- 554 → **687**（+133）：
  - 新增 `test_analysis_helpers.py`（analysis 纯函数）/`test_mindmap.py`/`test_scanner.py`/`test_trello_models.py`/`test_trello_formatter.py`/`test_trello_service.py`/`test_video_adapter.py`
  - 扩展 `test_deep_eval.py`（AccuracyVerifier）/`test_usage_tracker.py`（价格表+成本）/`test_graph.py`（graph-query handler）/`test_complex_input_pipeline.py`（VIDEO 路由与集成）
  - VIDEO 抽帧经真实 ffmpeg 端到端验证

### 版本

- 产品版本 3.13.0 → **3.14.0**
- 协议版本 3.8 → **3.9**（新增 `graph-query` 命令，命令集变化）

### 项目指标

- 源文件：105 → **106**（+1：video_adapter.py）
- 测试文件：40 → **46**（+6）
- 单元测试：554 → **687**（+133）
- CLI 命令：47 → **48**（+graph-query）

---

## v3.13.0 (2026-07-14)

### 新功能

**LLM 用量统计（llm/usage_tracker.py）：**
- 全新 `UsageTracker`：每次 LLM 调用自动记录到本地 SQLite（`data/llm_usage.db`），零新依赖（stdlib `sqlite3`）
- 捕获维度：时间戳 / 模型 / provider / 路由角色 / 匹配规则 / 输入 token / 输出 token / 是否多模态
- 捕获点在 provider 层汇聚：文本走 `_fallback_loop()`、`force_model` 直连、多模态走 `generate_multimodal()`，三条路径全覆盖
- 从 API 响应提取 usage：OpenAI 兼容用 `prompt_tokens` / `completion_tokens`，Anthropic 用 `input_tokens` / `output_tokens`
- 聚合查询支持四种时间粒度：`day` / `week` / `month` / `year`（SQLite `strftime` 分组，无额外依赖）
- 支持分模型统计（`stats_by_model()`）与汇总统计（`stats()`），可按模型名和起始日期过滤
- 全程静默失败：DB 初始化 / 写入 / 查询任一失败均不影响主流程 LLM 调用

**CLI 命令 `usage-stats`：**
- `iris usage-stats [--by day|week|month|year] [--model <name>] [--since YYYY-MM-DD] [--pretty]`
- `--pretty` 输出：时间段汇总表（调用次数 / 输入 / 输出 / 合计 token）+ 末段的按模型分布明细
- 默认 JSON 输出便于程序消费

### 数据流改造

- `LLMResponse` / `GenerationResult` 新增 `prompt_tokens` / `completion_tokens` 字段（默认 0，向后兼容）
- `_call_openai_chat` / `_call_anthropic` / `_dispatch_provider_call` / `_fallback_loop` 返回值由 `str` 改为 `(text, prompt_tokens, completion_tokens)` 元组，token 数逐层透传至 tracker

### 覆盖范围说明

- 仅统计 Iris 自身经 provider 发出的 LLM 调用（CLI 命令 + 调用 CLI 的 Skill）
- 不含：Claude Code 本体（走 Anthropic API，在 Iris 之外）、Whisper 音频转写（非 token 计费）、飞书接口

### 测试

- 538 → **554**（+16）：新增 `test_usage_tracker.py` 覆盖初始化 / record / 四种时间粒度聚合 / 模型过滤 / 起始日期过滤 / 按模型分布 / 非法粒度校验
- `test_provider_fallback.py`：mock 返回值同步为 `(text, pt, ct)` 元组

### 项目指标

- 源文件：104 → **105**（+1：usage_tracker.py）
- 测试文件：39 → **40**（+1）
- 单元测试：538 → **554**（+16）
- CLI 命令：46 → **47**（+usage-stats）

---

## v3.12.1 (2026-07-14)

### 性能优化

**知识图谱单次扫描（wiki/graph.py）：**
- `refresh()` 重构：Wiki 目录只扫描一次，节点层 / wikilink 边层 / LLM 边层共用同一份 `WikiPageInfo` 列表，消除 3 次重复 I/O
- `build_nodes()` / `extract_relations()` / `_find_changed_pages()` 新增 `_pages` 参数接受预加载列表
- `_out_edges` 持久有向索引：`_rebuild_adjacency()` 同时维护，`find_path()` 不再每次调用重建 O(E) 临时字典
- `BacklinkBuilder.build_from_wiki_pages()` 新方法：从已加载 `WikiPageInfo` 构建反向引用索引，零文件 I/O

**QA 图谱惰性缓存（qa/service.py）：**
- 新增 `_graph_cache` 字段：会话内首次调用时加载 `WikiGraph`，后续命中缓存不再重复读磁盘
- 提取 `_get_graph()` 方法统一管理加载逻辑

### Bug 修复

**三元组解析兼容性（wiki/graph.py）：**
- `_parse_triples()` 重写：优先尝试整体解析 JSON 数组/对象，回退至逐行解析；原仅支持逐行格式，LLM 返回 JSON 数组时全部丢失
- 提取 `_triple_obj_to_edge()` 辅助方法，消除重复校验逻辑
- 行解析容错：跳过 `[`、`]` 单行，去除行尾逗号

**DOCX 流水线优化（complex_input/pipeline.py）：**
- DOCX 路径跳过 Stage 1 LLM 调用（Stage 2 已是纯文本提取，不需要 adv_model 指令）
- PDF 失败检测改为 `any_pdf_success` flag，替代原本依赖 `total_images > 0` 的脆弱逻辑

**其他修复：**
- `qa/service.py`：移除图谱上下文中的 emoji 前缀；`list[str]` → `List[str]` 修复 Python 3.9 兼容
- `wiki/graph.py _rebuild_adjacency()`：LLM 边现在也在无向邻接表中双向展开（原只有 wikilink 边双向），修复 `neighbors()` 结果不全问题

### 工程

- `pyproject.toml` 新增 `[tool.pytest.ini_options]`：`pythonpath = ["src"]`，`testpaths = ["tests"]`，无需 `PYTHONPATH` 前缀即可运行测试
- `BacklinkIndex.unique_inbound_edges`：字段重命名（兼容旧 `total_links`），语义更准确

### 测试

- 532 → **538**（+6）：`test_backlink.py` 覆盖 `build_from_wiki_pages()`；`test_graph.py` 覆盖 JSON 数组解析 / `_out_edges` 索引 / `_triple_obj_to_edge`；存量测试修复（`test_biweekly_collector` / `test_pydantic_config`）

---

## v3.12.0 (2026-07-14)

### 新功能

**知识图谱（wiki/graph.py）：**
- 三层架构：节点层（frontmatter 全量构建）→ wikilink 边（零 LLM 成本）→ LLM 关系边（增量提取）
- 图查询：`neighbors()`（BFS 多跳）、`related_entities()`（按类型分组）、`find_path()`（最短路径）
- 图分析：`find_orphans()`（零入链节点）、`find_bridges()`（跨类型桥接节点）、`density_report()`（密度/度分布）
- LLM 关系提取：批量提取（负责/使用/属于/…）三元组，分页缓存增量更新
- CLI：`iris build-graph [--full] [--page <title>]`
- 集成：`daily-start` 自动增量刷新 · `wiki-lint` 孤页检测使用 BacklinkBuilder · `ask` LLM 模式注入图谱上下文

**PDF 多模态支持（complex_input/pdf_adapter.py）：**
- PyMuPDF 提取全部页面文字 + 渲染前 5 页为 base64 图片
- Pipeline Stage 2 新增 `_stage2_pdf` 路径：文字+页面图片 → adv_model 多模态理解
- 支持多文件、部分失败继续处理
- 参数可配置：`max_render_pages`、`max_text_chars`、`render_scale`

**DOCX 文字提取（complex_input/docx_adapter.py）：**
- python-docx 提取段落文字 + 表格内容 + 嵌入图片检测
- Pipeline Stage 2 新增 `_stage2_docx` 路径：纯文本提取（不做 LLM 调用）
- 支持标题层级保留（Heading → # 前缀）

**反向引用索引（wiki/backlink.py）：**
- 扫描全部 `[[wikilink]]` 构建 `inbound` / `outbound` / `orphans` 双向映射
- 带缓存机制（`invalidate_cache()`），避免重复全量扫描
- `wiki-lint` 重构为使用 BacklinkBuilder，孤页检测结果一致

### 工程质量

**代码审查修复（14 项）：**
- **Critical**: BacklinkBuilder 添加缓存避免 O(n²) 扫描；`_atomic_write_json` + `now_iso` 提取到 `utils/shared.py` 统一引用
- **High**: `find_path` BFS 改为邻接表索引 O(V+E)；`extract_relations` 边去重；`backlink.save()` 改用原子写入；`_stage2_docx` 修正模型名
- **Medium**: `batch_size` 重命名为 `chunk_size`；删除死代码 `_TYPE_TO_PREFIX`；`total_links` 去重后重新计数；`neighbors()` 改用标准 BFS
- **Low**: 移除重复 `_now_iso()` / `_atomic_write_json` 定义；XML namespace 提取常量

**Pipeline 架构重构：**
- `_stage2_multimodal` 拆分为 4 条独立路径：`_stage2_images` / `_stage2_pdf` / `_stage2_docx` / 跳过
- 新增 `utils/shared.py`（项目级共享工具：原子写入 + 时间戳）

### 测试

- 532 测试（+71）：`test_pdf_adapter.py`（13 用例）、`test_docx_adapter.py`（9 用例）、`test_backlink.py`（12 用例）、`test_graph.py`（18 用例）、`test_complex_input_pipeline.py`（+19 用例 PDF/DOCX/路由）
- 测试覆盖所有新模块的：正常路径、异常路径、边界条件、持久化巡回

### 重构优化

**max_tokens 去硬编码（配置兜底）：**
- `config/llm.json` 每个模型新增 `max_tokens` 字段（deepseek 8192~16384 / qwen 8192），作为输出上限兜底值（数据版本 3.4→**3.5**）
- `provider.py` 中调用方不传 max_tokens 时，自动从模型配置读取
- 移除 5 处分散硬编码（planner 256 / deep_eval 100/120×2 / transcribe_route 300），消除 DeepSeek reasoning 吃掉 token 预算导致的输出截断问题

### 项目指标

- 源文件：99 → **104**（+5：pdf_adapter / docx_adapter / backlink / graph / shared）
- 测试文件：34 → **39**（+5）
- 单元测试：461 → **532**（+71）
- CLI 命令：45 → **46**（+build-graph）
- 模块：20（不变，子文件扩充）

---

## v3.11.17 (2026-07-13)

### 安全加固

**.env→Keychain 密钥迁移：**
- 4 个 API Key（DEEPSEEK_API_KEY / BAILIAN_API_KEY / TRELLO_API_KEY / TRELLO_TOKEN）从 `.env` 明文迁移到 macOS Keychain
- `.env` 中对应行已注释保留为标记，不再影响安全扫描

**去重安全提醒：**
- `_check_plaintext_keys()` 新增进程级去重标志 `_plaintext_keys_warned`，同一进程只输出一次提醒
- 空值占位（如 `LARK_APP_SECRET=`）不再计入明文计数

### Bug 修复

**secrets-list 输出不全：**
- macOS `security` 命令输出包含 `<blob>` 标签（如 `"acct"<blob>="KEY_NAME"`），原有 regex 未匹配导致多 key 漏显示
- `list_secrets()` 重构为遍历已知键名表 + `get_secret()`，确保所有已存储密钥正确显示

### 测试

- 新增 `test_config_security` 中 `_reset_plaintext_warning` fixture，每个测试前重置去重标志，保证独立运行
- 460 → 461 测试

### 项目指标

- 单元测试：**461**（34 文件）
- 数据源文档：691
- Keychain 密钥：4 个已保护

---

## v3.11.16 (2026-07-13)

### 安全加固（P0）

**Memory 原子写入：**
- 新增 `_atomic_write_json()` 函数（`tempfile.mkstemp` + `os.replace`），崩溃不损坏 JSON
- 覆盖 `long_term.py`、`session.py`、`working.py`、`lifecycle.py` 全部 `_save` 路径

**API Key 明文提醒：**
- 新增 `_check_plaintext_keys()` — 启动时检测 `.env` 中的 API Key/Token，输出 stderr 安全提醒，建议迁移到 macOS Keychain

**LLMQueryPlanner 实现：**
- `LLMQueryPlanner.enhance()` 从空桩升级为完整实现：低置信度（generic/topic 意图或实体 <2）触发 LLM 语义增强，异常优雅回退规则规划

### 工程质量（P1）

**HTTP 客户端去重（-85 行重复代码）：**
- 新增 `core/http_client.py`：`http_post_json()` 统一 POST + 指数退避重试逻辑
- `provider.py` 和 `embedder.py` 的 `_post_json` 改为委托共享工具
- 清理 `provider.py` 不再需要的 `random`/`socket`/`time`/`urllib` 导入

**Chunk JSON 加载去重：**
- 新增 `ingest.chunker.iter_chunk_items()` 生成器，统一 3 处重复的 chunk_summary 加载模式
- `searcher.py`、`discovery.py`、`handlers.py` 全部切换

### 测试（+63 用例）

- 新增 `test_http_client.py`（14 用例）：POST 成功/重试/耗尽/不可重试/自定义异常/边界
- 新增 `test_planner.py`（23 用例）：意图识别/实体提取/LLM 增强触发/降级回退
- 新增 `test_chunker.py`（8 用例）：空源/禁用源/缺失/多源/损坏 JSON 容错
- 新增 `test_config_security.py`（11 用例）：明文 Key 检测/原子写入/内容完整性

### 项目指标

- 测试：397 → **460**（34 文件）
- 源文件：98 → **99**（+`http_client.py`）
- 模块：19 → **20**
- 知识库：689 文档 / 3,956 Chunk / 6,789 向量

---

## v3.11.15 (2026-07-10)

### Bug 修复

**Trello 客户端 Python 3.13 SSL 兼容：**
- 新增 `_TrelloHTTPSConnection` 类，IP 直连时使用正确 SNI hostname
- `_request` 按 URL 类型分流：IP → `_request_via_ip` / 域名 → `urlopen`
- 修复 `_make_trello_url` 域名回退双 `/1` 路径 bug
- `_load_trello_config` 增加 `resolve_env_vars` 解析 `${VAR}` 占位符

---

## v3.11.14 (2026-07-10)

### 新功能

- **新增 `iris-process` Skill**：富媒体输入自动检测 → `route-model` 路由 → 三阶段 process 流水线
- **职责边界清晰化**：`iris-ask` 收窄为纯文本问答，富媒体改走 `iris-process`

### Bug 修复

- `complex_input/pipeline.py` Stage 3 失败路径 f-string 模板变量未替换（`{{query}}` → `{query}`）

### 开源脱敏（未发布随 3.11.14 批量提交）

**源码脱敏：**
- `src/iris/analysis/service.py`：`_SUB_AREA_KEYWORDS` 字典清空，移除 11 个硬编码内部业务子领域词条（11 个内部业务子领域词条，内容含公司业务信息，此处不列原文），改为用户自定义注释说明；移除注释中员工姓名
- `src/iris/wiki/navigation.py`：`EXTERNAL_CONCEPT_PATTERNS` 从 15 个业务特定正则缩减为 2 个通用示例，添加用户自定义说明
- `src/iris/wiki/term_extractor.py`、`src/iris/analysis/_biweekly_types.py`：移除注释/文档字符串中的员工姓名与内部项目代号
- `templates/prompt/biweekly_stage3_direction.md`、`biweekly_stage1_filter.md`：示例中的内部项目代号替换为通用占位符
- `scripts/extract_weekly_reports.py`：移除注释中的员工姓名及真实企业邮箱域名
- `iris-report SKILL.md` 移除个人姓名示例

**测试数据脱敏（9 个测试文件）：**
- 员工真实姓名 → 张三 / 李四 / 王小明 / 王五 / 赵六；内部项目代号 → 项目Alpha / Beta / Gamma / Delta / Epsilon
- 企业邮箱（`*@example.com`）→ `*@example.com`

**Git 追踪清理：**
- `.gitignore` 新增：`.claude/scheduled_tasks.json`、`.claude/scheduled_tasks.lock`、`方案清单.md`、`需求清单.md`
- `git rm --cached` 取消追踪上述 4 个文件（文件保留在磁盘）

**同期 Bug 修复（测试数据替换后发现）：**
- `test_deep_eval.py`、`test_biweekly_dedup.py`、`test_weekly_report_extract.py` 断言调整

---

## v3.11.13 (2026-07-10)

### 开源脱敏全面清理

**源码脱敏：**
- `src/iris/analysis/service.py`：`_SUB_AREA_KEYWORDS` 字典清空，移除 11 个硬编码内部业务子领域词条（11 个内部业务子领域词条，内容含公司业务信息，此处不列原文），改为用户自定义注释说明；移除注释中员工姓名
- `src/iris/wiki/navigation.py`：`EXTERNAL_CONCEPT_PATTERNS` 从 15 个业务特定正则缩减为 2 个通用示例，添加用户自定义说明
- `src/iris/wiki/term_extractor.py`、`src/iris/analysis/_biweekly_types.py`：移除注释/文档字符串中的员工姓名与内部项目代号
- `templates/prompt/biweekly_stage3_direction.md`、`biweekly_stage1_filter.md`：示例中的内部项目代号替换为通用占位符
- `scripts/extract_weekly_reports.py`：移除注释中的员工姓名及真实企业邮箱域名

**测试数据脱敏（9 个测试文件）：**
- 员工真实姓名（团队成员A / 团队成员B / 团队成员C / 团队成员D / 团队成员E / 团队成员F 等）→ 张三 / 李四 / 王小明 / 王五 / 赵六
- 内部项目代号（5 个内部项目代号）→ 项目Alpha / Beta / Gamma / Delta / Epsilon
- 企业邮箱（`*@example.com`）→ `*@example.com`

**Git 追踪清理：**
- `.gitignore` 新增：`.claude/scheduled_tasks.json`、`.claude/scheduled_tasks.lock`、`方案清单.md`、`需求清单.md`
- `git rm --cached` 取消追踪上述 4 个文件（文件保留在磁盘）

**同期 Bug 修复（测试数据替换后发现）：**
- `test_deep_eval.py`：`search_sources_by_keywords(["拍照"])` 关键词与新内容不匹配 → 改为 `["项目Beta"]`
- `test_biweekly_dedup.py`：`"低好能"` 断言在 SAMPLE_REPORT 更新后变为空洞真值 → 改为 `"长尾品类"`
- `test_weekly_report_extract.py`：`sorted(["李四","张三"])` Unicode 字典序错误 → 修正为 `["张三","李四"]`

---

## v3.11.12 (2026-07-09)

### extract-travel-invoice PDF 文字直接提取 + 表格输出格式

**核心改进：**
- PDF 解析新增文字提取路径：`pdf_extract_text()` 优先从文字型 PDF 直接提取文字，扫描件才降级为多模态图像理解
- `resolve_input_pages()` 拆分为 `resolve_inputs()`，返回 `(text_inputs, page_images)` 两路输入
- 新增 `PdfTextInput` dataclass 承载文字型 PDF 内容
- 新增 `_process_text_input()`：将 PDF 文字送 base_model 解析，替代 adv_model 图像理解
- `stage1_extract_entries()` 同时处理两路输入：文字路径串行，图像路径并发
- 新增 `STAGE1_TEXT_PROMPT`：专为文字型 PDF 设计，处理跨行断行问题

**输出格式改进：**
- Stage2 输出由逐条纵向格式改为转置 Markdown 表格（行为字段，列为差旅+总计），与报销单图表格式一致

**效果：**
- 文字型 PDF 无图像识别误差，金额准确率 100%（原图像路径漏识别 ¥20）
- 速度更快，无需多模态 API 调用

---

## v3.11.11 (2026-07-09)

### extract-travel-invoice 代码审查修复（8 项）

**死代码清理：**
- 删除 `_process_single_page` 中未使用的 `b64_kb` 变量（与 `size_kb` 属性重复）
- 删除 `TripEntry.to_dict()` 方法（流水线中无任何调用方）
- 删除 `TripEntry.route_type` 字段及 Stage1 Prompt 中对应的 JSON 字段说明（Stage2 从不消费，浪费 LLM token）

**Bug 修复：**
- 自动命名逻辑：`min()`/`max()` 在全空日期时抛 `ValueError`，改为先收集非空日期列表，空时回退文件名为 `unknown`
- Stage2 失败处理：原先将错误字符串静默写入输出文件，改为 `raise RuntimeError`，`main()` catch 后打印错误并 `sys.exit(1)`

**代码质量：**
- 删除重复的 `# ── Stage 1: adv_model 多模态理解` section 注释头
- 修正 `stage1_extract_entries` docstring："最多 4 页" → "最多 2 页"（与 `min(2, ...)` 对齐）
- 删除 `stage2_consolidate` 内对 `entries` 的冗余排序（`stage1_extract_entries` 末尾已排序）

---

## v3.11.10 (2026-07-09)

### extract-weekly-reports 扫描漏人修复 + 测试补全（384 → 397 测试）

**问题**：白名单成员本周多数提交周报，`extract-weekly-reports` CLI 仅扫到少数几人，静默漏掉多数（团队成员B、团队成员X、团队成员A、团队成员G、团队成员D、团队成员H、团队成员I）。根因 `LarkMailScanner.scan_triage` 走「folder + time_range」list 路径，这些成员的周报带 `IMPORTANT` 标签、散落在 priority/自定义文件夹并落在 list 首屏 50 封之外，list 路径捞不到；search 路径（`--query`，跨全文件夹）可一次命中。

**修复（`scripts/extract_weekly_reports.py` + `config/weekly_report.json`）：**
- `scan_triage` 新增 `query` 参数：非空时走跨全文件夹 search 路径（追加 `--query`，filter 仅带 `time_range` 不带 folder）；为空保持旧 folder-list 行为（向后兼容）
- `scan_mailbox` 新增 search 模式：按 `subject_keywords` 逐关键词搜索、按 `message_id` 合并去重；在逐封拉取完整正文前新增 `_prefilter_summaries`（按白名单 email 子串 + 主题关键词预筛 summary），message GET 由 ~50 次降至 ~12 次
- `EmailFilter`：新增 `is_recall_notice` 排除「发件人已撤回邮件」通知；`filter_emails` 同一发件人按日期保留最新一封（团队成员C本周重复 3 封 → 1 封干净版）
- 配置层：`config/weekly_report.json` 新增 `scan.mode`（默认 `search`，保留 `folder` 兜底），schema 版本 3.2 → 3.3；同步 `.example`
- 实测：dry-run 命中人数大幅提升，白名单提交成员当周周报全部落地 `SOURCE/07-成员周报`

**测试补全（+13 用例，384 → 397）：**
- `test_weekly_report_extract.py`（新建，13 用例）：scan_triage search/folder 路径命令组装（`--query` 有无、filter 是否带 folder）/ `scan_mode` 解析（默认 search、非法值兜底）/ `_prefilter_summaries` 白名单+关键词预筛与空白名单透传 / `EmailFilter` 撤回通知排除 + 同人保留最新 + 非白名单/无关键词剔除

---

### 安全加固 + 工程质量优化 + 测试补全（315 → 384 测试）

**安全加固（开源准备）：**
- S1: 双周报 footer 签名去硬编码 — `report_author` 改从 `config/app.json biweekly_report.report_author` 读取，空值时不追加署名行（`analysis/service.py`、`handlers.py`、`biweekly_stage4_assemble.md`）
- S2: 模板敏感内容脱敏 — `biweekly_stage3_direction.md` / `biweekly_report.md` 中的真实员工姓名及具体决策内容替换为通用匿名示例
- S3: `discovery_rules.py` 脱敏 — `LOW_VALUE_TITLES` 移除含真实员工姓名的条目，`STOPWORDS` 移除内部品牌词 `exampleorg`
- S4: LLM Prompt 业务域配置化 — 新建 `wiki/_constants.build_domain_context(app_config)`；`term_extractor` / `asr_hotwords` / `asr_prompt_optimizer` 三处 Prompt 中的公司名/部门名/业务域改从 `config/app.json organization` 字段注入；`handlers.py` 统一构建 `domain_context` 传入；`app.json.example` 新增 `organization` 和 `retrieval` 配置段
- S5: 日志截断敏感内容 — `_sanitize_log_payload`：`markdown` 字段截断至前 200 字，`blocks` 只保留 `relative_path` 和 `score`
- S6: ASR Prompt 示例脱敏 — `asr_hotwords.py` / `term_extractor.py` / `asr_prompt_optimizer.py` 输出格式示例中的真实员工姓名（团队成员J、团队成员E）和项目名（两个内部项目代号）替换为通用占位；`biweekly_stage3_direction.md` 反例示范脱敏；`biweekly_stage4_assemble.md` 移除 LLM 无法执行的条件签名指令

**工程质量：**
- Q1: `EnhancedRetriever._cache` 线程安全 — 新增 `threading.Lock`，`_cache_get`/`_cache_set` 加锁，修复 `update_all_pages` 并发场景下的竞态
- Q2: 封装 `ModelManager._models` 私有属性访问 — 新增 `ModelManager.find_model_by_name()` 公开方法，`provider._find_model_by_name` 改为委托调用
- Q3: `QueryRewriter.SYNONYM_MAP` 配置化 — 新增 `__init__(extra_synonyms)` 参数，与默认词典合并；`EnhancedRetriever` 从 `app.json retrieval.synonym_extensions` 加载扩展
- Q4: 检索评分魔法数字命名常量化 — 提取 `_BOOST_DEFINITION=2.0` / `_BOOST_TIMELINE=1.8` / `_BOOST_PROJECT=1.2` 并加注释说明来源
- Q5: RRF 融合参数配置化 — `_rrf_fuse` 增加 `bm25_bonus` 参数，`search()` 从 `app.json retrieval.rrf` 读取，`app.json.example` 新增配置段
- Q6: Wiki 内容提取加固 — `_extract_wiki_content` 优先用严格正则 `---\ntitle:` 定位 frontmatter，降级时记录 warning 日志，防止含 `---` 代码块时误匹配

**测试补全（+69 用例，315 → 384）：**
- `test_complex_input_pipeline.py`（新建，10 用例）：三阶段正常路径 / Stage1 失败 / Stage2 失败降级 / to_dict 序列化
- `test_retrieval_enhanced.py`（新建，22 用例）：RRF 融合排序/权重/纯向量命中/top_k / LRU 缓存线程安全/TTL/驱逐 / QueryRewriter 扩展同义词合并 / parse_ranked_ids / apply_rank_order
- `test_wiki_update_validation.py`（新建，18 用例）：`_validate_update_output` 三分支 / `_extract_wiki_content` 严格正则/代码块/对话前缀/降级 / `build_domain_context` 全配置/空配置/仅 name/无 name
- `test_memory_lifecycle.py`（新建，13 用例）：`_is_item_stale` 5 边界 / `age()` 全超期/全保留/混合 / `list_stale` / `detect_conflicts` / `summarize` 裁剪
- `test_biweekly_pipeline.py`（追加，8 用例）：`_sanitize_log_payload` 5 场景 / `report_author` 追加/不追加/防重复
- `test_provider_fallback.py`（追加，5 用例）：`find_model_by_name` 按名/按 ID/不存在/含 api_key/含 _model_id



### build-asr-prompt 性能与质量优化（6 项）

**性能（LLM 调用并发化）：**
- `LLMHotwordExtractor.extract`（Phase 1）：分批热词提取由串行改 `ThreadPoolExecutor`（≤6 并发）；跨批去重下沉到末尾统一处理，各批用独立局部去重集，消除共享 `seen` 竞争，`executor.map` 保持批次顺序
- `TermExtractor.generate_misreadings`（Phase 2）：分批误识别生成改并发（≤8）；各批只回填自身 `AsrTerm.mis_asr`，天然无竞争
- 效果：`all` 模式墙钟从「批数×单批耗时」降为「单批耗时×⌈批数/并发度⌉」，与 v3.11.6 wiki 并发化同量级

**质量（Phase 3 校正 Prompt 强化）：**
- `LLMPromptOptimizer.build_optimize_prompt`：强化「校正策略」指令，要求覆盖 6 类 ASR 典型错误模式（词典优先/人名同音消歧/中英混排缩写/专名边界/数字版本号/分词纠错），每维度带「判断依据 + 领域实例」
- 篇幅约束 1200→1500~2200 汉字，`max_tokens` 4096→6144；实测校正 prompt 从 ~776 字增至 ~2960 字，策略段占比 80%

**修复与清理：**
- `--asr-mode prompt` 现也提取热词供优化器使用（原先仅 `all`/`hotwords` 提取，`prompt` 模式热词为空）
- `_exceeds_char_limit` 上提到 `utils/tokenization.py:exceeds_char_limit`，消除 `asr_hotwords`/`asr_formatter` 双份定义
- 移除 handler Phase 3 不可达的 `if not terms:` 重提取分支（死代码）
- 修正 `_clean_text_term` strip 字符集里误入的 `\"` 转义笔误，补齐中英直/弯引号

## v3.11.7 (2026-07-07)

### analysis/service.py 职责拆分重构 + 测试补全

**重构（零行为变更）：**
- 新建 `_biweekly_collector.py`（252行）：文件收集/OP文档加载/历史双周报加载，不依赖 LLM，可独立测试
- 新建 `_biweekly_cache.py`（161行）：所有 Stage 磁盘缓存读写（op_directions/stage1_filter/style_guide/file_briefs）
- 新建 `_biweekly_types.py`（36行）：Stage 间 TypedDict 数据契约（FileEntry/FileBrief）
- `service.py` 精简：Stage 0a~4 改为委托 `self._collector` 和 `self._cache`，保留全部向后兼容方法
- `AnalysisReportService` 所有静态方法保持向后兼容，外部调用方无需修改

**测试补全（+38 用例）：**
- `test_biweekly_cache.py`（21用例）：命中/失效/损坏/清理逻辑全覆盖
- `test_biweekly_collector.py`（17用例）：文件收集/日期过滤/成员去重/OP加载/历史报告/自定义dir_map

**测试：** 315 passed（277 + 38）

---

## v3.11.6 (2026-07-07)

### 全项目深度优化（第二轮，19项）

**P0 — 功能性 Bug：**
- **feishu/doc_convert.py**：图片下载路径安全检查，防止路径逃逸出 img_dir（深度防御）
- **feishu/client.py + _shared.py**：`fromtimestamp` 统一加 `tz=timezone.utc`，消除文档创建日期时区偏差
- **transcribe_meeting/pipeline.py**：`_call_llm` 包 `LLMProviderError`，LLM 不可用时返回含原始转写的 fallback 而非 crash
- **wiki/generator.py**：删除 `_parse_frontmatter_field` 中 `return` 后的死代码（行 310）

**P1 — 静默失效/性能：**
- **feishu/chat_digest.py**：待办表格字段含 `|` 时正确合并为事项列；排重索引实例级缓存，消除批量处理时的重复磁盘读取
- **wiki/generator.py**：`update_all_pages` 改为 `ThreadPoolExecutor(max_workers=6)` 并发执行，91页从~4.5分钟压缩至单页最大耗时
- **feishu/doc_convert.py**：写入异常从 `except Exception` 改为先检查 `content` 字段再 `except OSError`，消除误导性错误信息
- **core/storage.py**：`load_all` 的 `ImportError` 从静默丢弃改为记录 warning，区分"库为空"和"导入失败"
- **config/loader.py**：Pydantic `ValidationError` 单独处理，格式化 `.errors()` 字段级错误替代宽泛异常包装

**P2 — 设计改进：**
- **core/agent_adapter.py**：`_invoke_wiki_lint` 在 wiki 配置缺失时提前返回错误，不再创建指向当前目录的空 Path
- **memory/lifecycle.py**：`_merge_corrections` 时间相等时新值优先（`>=` 替代 `>`），允许重新导入纠正错误记录

**P2 — 测试覆盖（+58 用例）：**
新增 8 个测试文件，覆盖原先零覆盖的核心模块：
  - `test_transcribe_meeting.py`：duration/date/footer 计算 + LLM 失败 fallback（14 用例）
  - `test_feishu_chat_digest.py`：classify/表格转义/排重缓存（9 用例）
  - `test_feishu_doc_convert.py`：路由/扩展名/标题插入（8 用例）
  - `test_storage.py`：ChunkStore CRUD/load_all（8 用例）
  - `test_output_formatter.py`：各命令格式化/边界（6 用例）
  - `test_cli_helpers.py`：emit/路径/status（5 用例）
  - `test_wiki_generator.py`：update_all_pages/write_page（4 用例）
  - `test_qa_service.py`：local/llm 模式/降级（4 用例）

**P3 — 代码清理：**
- **llm/provider.py**：提取 `_dispatch_provider_call` 方法，消除 `force_model` 分支与 `_try_call` 闭包的 ~60 行重复 provider 分发逻辑

**测试：** 277 passed（219 原有 + 58 新增）

---

## v3.11.5 (2026-07-07)

### 深度代码审查优化（12 项）

**P0 — 功能性 Bug 修复：**
- **Stage 1 preview 注入**：`_stage1_filter_files` 中 `preview` 变量计算后未注入 `file_inventory`，LLM 方向分类时看不到文件内容，导致分类准确性下降；现已注入为每行末尾摘要字段
- **ModelManagerError 捕获**：`_build_fallback_chain` else 分支的 `ModelManagerError` 不是 `LLMProviderError` 子类，逃逸所有捕获导致裸 traceback；现已包装为 `LLMProviderError`
- **UTC 时间窗口**：`build_biweekly_report` 用 UTC 时间计算 lookback 窗口再剥 tzinfo，UTC+8 下边界日文件系统性丢失；改为全程使用本地时间

**P1 — 静默失效修复：**
- **reasoning_content fallback**：content 为非空 list 但无 text 条目时 `not content` 为 False，跳过 reasoning fallback 直接抛错；移除冗余条件
- **quality_score 缺失**：审查结果缺少 `quality_score` 字段时被误判为"通过"（默认值 5 ≥ 4）；改为单独处理并记录 warning
- **OP 缓存哈希窗口**：`_stage0a_parse_op` 用前 500 字节哈希，文档中后段新增方向不感知；扩展为全文哈希
- **OP 文档静默失败**：找不到 OP 文档时静默返回 `""`；补充 warning 日志

**P2 — 配置脆弱性：**
- **`_DIR_MAP` 配置化**：硬编码物理路径（如 `07-成员周报`）与 `data_source.json` 脱节；保留默认值同时支持 `app.json biweekly_report.dir_map` 覆盖，目录不存在时输出 warning

**P3 — 代码质量：**
- **提取 `resolve_source_root`**：新建 `src/iris/utils/paths.py`，`service.py` 和 `handlers.py` 中的重复实现统一导入
- **合并 JSONL 加载函数**：`_load_batch_items` / `_load_review_items` 80% 代码重复，提取为 `_load_wiki_items_from_jsonl(path, only_selected=False)` 后保留向后兼容包装
- **提取时间戳解析**：`lifecycle.py` `age()` / `list_stale()` 的重复时间戳判断逻辑提取为 `_is_item_stale(item, cutoff)` 静态方法

**测试：** 219 passed（全量回归，无新增/删除）

---

## v3.11.4 (2026-07-07)

### build-biweekly-report 流水线修复

**问题修复（7 项）：**
- **跨方向 brief 路由**：修复 `primary_direction` 独占路由导致跨方向内容遗漏（如团队成员A周报的 某检测项目/某品牌项目 进展仅路由到方向二）
- **Stage 1 LLM 非确定性**：新增 `stage1_filter.json` 缓存（按文件清单 hash + 方向 hash），消除 LLM 随机性导致的文件过滤不一致
- **low 文件静默丢弃**：Stage 2 摘要范围从 high+medium 扩展到 high+medium+low，防止 LLM 保守判定导致内容缺失
- **历史去重文本泄露**：修复 Stage 3 LLM 将历史去重参考文本当作本期素材的问题，增加隔离警告
- **方向二/三"无显著进展"**：放宽全子领域覆盖规则，允许按内容主题自行聚类
- **base_model 统一**：Stage 3/4 的 `complexity` 从 `"complex"` 改为 `"standard"`，全链路使用 base_model
- **双重文件读取**：`_collect_recent_files` frontmatter fallback 时合并为单次读取

**Prompt 优化：**
- Stage 3 新增规则 12：禁止「某某决策/明确/认为」等过程性表述，转为客观事实
- Stage 3 新增规则 13：同项目进展聚合为加粗标题 + 子 bullet 展开
- Stage 1 增加包容性规则：疑惑时归 medium 而非 low/none
- Stage 3 增加战略分析段撰写指南（四层次：态势→突破→风险→指向）

**测试覆盖：**
- 新增 52 个单元测试（`test_biweekly_files.py` 18 + `test_biweekly_dedup.py` 13 + `test_biweekly_pipeline.py` 21）
- 全量测试 219 passed

**配置增强：**
- `biweekly_report.data_sources`：可配置扫描目录
- `biweekly_report.lookback_days`：可配置时间窗口（默认 14）
- `biweekly_report.dedup_window_days`：可配置去重窗口（默认 35）
- `--dry-run`：预览模式（文件清单 + OP 方向，不调用 LLM）

## v3.11.3 (2026-07-05)

### build-biweekly-report 全面重构

- **管道重构**：从「OP 关键词 → chunk 检索 → 时效性加权」改为「时间窗口文件扫描 → LLM 直接理解」，不再遗漏关键词不匹配的文档
- **证据源**：直接扫描 SOURCE 中 03-方案报告/04-讨论思考/05-会议纪要/07-成员周报 近两周文件，43 个完整文件直接喂给 LLM
- **混合检索**：纯 BM25 → EnhancedRetriever（BM25 + 向量 RRF 融合）+ 时效性加权
- **格式参考**：新增上期双周报加载，作为 LLM 输出格式与战略分析深度的标杆
- **引用格式**：简化可读，支持类型前缀 + 完整描述 + MMDD（如 `项目讨论-某检测项目拆修检测...-0702`）
- **反幻觉**：引用标签严格来自文件清单，禁止编造
- **架构清理**：删除废弃方法 `_retrieve_recent_evidence`, `_extract_op_keywords`, `_load_wiki_for_report`；OP 文档缓存；handler 解耦
- **默认模式**：`build-biweekly-report` 默认走 `llm` 模式，不再 fallthrough 到 `local`

---

## v3.11.2 (2026-07-03)

### force_model 参数 + 历史纪要翻新

- LLM Provider 新增 `force_model` 参数，支持跳过路由规则直接指定模型
- `TranscribeMeetingPipeline` 新增 `model` 参数，可指定纪要生成模型
- `scripts/refresh_meeting_minutes.py` — 独立翻新脚本，支持 dry-run/resume/verify
- 使用 deepseek-v4-pro 重新提取全部 111 份历史转录文件纪要
- 人物歧义处理：多名人员手动排歧，飞书信息统一修正

---

## v3.11.1 (2026-07-03)

### transcribe-meeting 三项修复

| # | 问题 | 修复 | 方法 |
|:---:|------|------|------|
| 1 | 日期错误 — header 和尾注都使用生成日期而非会议日期 | 从文件名提取会议日期 | `_format_meeting_date()` |
| 2 | 缺少时长 — 纪要无时长字段 | 从转写时间戳计算首尾时差 | `_calc_duration()` |
| 3 | 尾注缺失 — 12/40 文件无生成说明 | LLM 输出后自动追加 | `_ensure_footer()` |

---

## v3.11.0 (2026-07-03)

### Claude Code 项目级 Skill 体系

新增 6 个 Skill（`.claude/skills/`）：`iris-wiki`、`iris-feishu-import`、`iris-meeting`、`iris-ask`、`iris-report`、`iris-health`。

设计原则：决策密度高、多轮交互、错误易发的命令优先 Skill 化。公式：Skill = CLI + Claude 对话引导。

---

## v3.10.2 (2026-07-02)

### feishu-doc-convert 改进

- 文件名使用飞书创建时间：`{date}-{title}-from{author}`
- 新增 `search_doc_meta` 获取文档创建时间和作者
- 元信息 fallback：`wiki +node-get` → `docs +search`
- `extract_date` 新增 Unix 时间戳支持
- 路由关键词调整：03-方案报告增加「规划」，08-参考资料移除「外部」

---

## v3.10.1 (2026-07-02)

产品版本 `3.10.0` → `3.10.1`，仅版本号更新。协议版本（3.8）和数据版本不变。

---

## v3.10.0 (2026-07-01)

### 全面代码优化 + 新模块

基于多轮并行审查（7 提交，46 文件，+2171/-527）。

**致命修复（4 项）：**
- API Key 全系统明文传播 → `sensitive=False` 默认脱敏
- Protocol 与 LLM Provider 签名不一致 → 统一签名
- Trello DNS monkey-patch 全局状态污染 → URL 重写 + Host header
- Keychain set_secret 先删后加数据丢失 → 移除前置 delete

**架构重构（4 项）：**
- LLM Provider 双接口统一 + `_fallback_loop` 消除 85% 重复代码
- `term_extractor.py` 1,298→556 行，拆出 4 个 ASR 子模块
- `WikiContextLoader` 统一加载，收敛 5 处独立扫描
- Prompt 模板外部化到 `templates/wiki/`

**新模块：**
- 记忆 5 子模块：`lifecycle.py` / `long_term.py` / `manager.py` / `session.py` / `working.py`
- 输出格式化：`output/formatter.py` + `converters.py`
- 全局常量：`utils/constants.py`

---

## v3.9.0 (2026-06-30)

### 人物 Wiki 飞书通讯录丰富 + 发现规则增强

- 新增 `PersonEnricher` + `enrich-persons` 命令
- 人物发现新增 8 条正则模式（正文动作/转述/结构标记）
- 60+ 非人名排除名单
- `ChunkSlim` 新增 `content` 字段（全文），消除 180 字符截断

---

## v3.8.1 (2026-06-30)

### 多模型路由自动触发

修复 3 个断点：Agent 层 agent-spec 补全 `image` 参数、CLI 层自动从 query 提取路径、Detector 层兜底触发。

---

## v3.8.0 (2026-06-29)

### 复杂输入三阶段重构 + LLMService 统一入口

- 双阶段 → 三阶段流水线（base→指令, adv→理解, base→整合）
- `LLMService` 统一入口消除各模块重复创建 Provider
- 文件类型检测从仅图片扩展为 image/pdf/document/video 多类型

---

## v3.7.0 (2026-06-29)

### iris2 → iris3 能力迁移

- Pydantic v2 配置校验（20+ BaseModel，字段约束 + 自定义校验）
- Wiki 深度评估模块（准确性 + 全面性校验）

---

## v3.6.0 (2026-06-29)

### 全模块深度审查

5 并行 agent 审查（83 文件，14,000+ 行），29 项修复 + 5 项架构重构。核心：
- 6 项 Critical Bug 修复
- `term_extractor.py` 拆分（→ asr_hotwords/prompt_optimizer/formatter/version）
- `utils/constants.py` 和 `utils/llm_parsing.py` 新增

---

## v3.5.0 (2026-06-29)

### build-asr-prompt 三段 LLM Pipeline

- Phase 1：LLM 热词提取（5 批，≤490 条）
- Phase 2：LLM 误识别生成（8 批，12 种拼音混淆模式，≤990 条）
- Phase 3：LLM Prompt 优化（策略指引型，≤1200 汉字）
- 设计原则：替换词典负责确定性映射，Prompt 负责策略指引

---

## v3.4.0 (2026-06-27)

### 代码审查 + 检索质量修复

- 6 Critical Bug（XMind 导出、BM25 重写、向量矩阵缓存等）
- Wiki 常量统一（_constants.py 单一数据源）
- 性能优化（O(n²)→O(n)、热路径 import、Whisper MPS 加速）

---

## v3.3.0 (2026-06)

飞书 → 本地知识库提炼，步骤 3 完成。

---

## v3.2.1 (2026-06)

会议纪要 LLM 动态路由 + 来源标识。

---

## v3.2.0 (2026-06)

步骤 2 完成，Wiki 体系上线。

---

## v3.1.0 (2026-05)

人物页面类型 + 协作网络。

---

## v3.0.0 (2026-05)

项目初始化（从 Iris v2.7.1 重构）。
