# 项目观察助手操作指南

项目观察助手在独立的本机页面中读取飞书群播报，按已发布方案采集、提取、验证并生成观察事项。工程实现与本地验收已完成；真实环境 7–14 天 shadow 观察和业务标注验收尚未完成，依赖审计未通过，不能据此认定长期业务效果或依赖安全已验收。开发状态见[开发执行记录](<20261020-AutoBroadcastTracking-design/06-development-log.md>)。

## 1. 环境与启动

要求 Python **3.11 或以上**。本机默认 `python3` 为 3.9，开发与启动请明确使用 `python3.13`，或使用由它创建的虚拟环境。安装位置应是 Iris 项目根目录，模型、数据源等配置也从这个根目录加载。

```bash
python3.13 --version
python3.13 -m venv .venv-observer
source .venv-observer/bin/activate
python -m pip install -e .
python -m iris.broadcast_tracking.server --project-root /绝对路径/iris3 --port 7864
```

激活虚拟环境后，上面的 `python` 指向兼容解释器。安装后的 `iris-observer --project-root /绝对路径/iris3 --port 7864` 使用同一入口。打开 `http://127.0.0.1:7864`；服务只监听本机回环地址。它是独立页面，不会替换 DeepSeek Harness 的页面。用 `Ctrl+C` 停服。

飞书群搜索、消息读取及资源下载依赖本机可用的 `lark-cli` 和相应可见范围、权限。先用已有飞书配置验证能访问目标群；页面返回无权限或采集失败时，应修复身份和权限后重试。

当前默认是 `schedule.mode=manual`、`notification.mode=preview`，服务默认关闭调度与真实通知。最终以当前安装版本的 `python -m iris.broadcast_tracking.server --help`、启动提示及 health 返回为准。入口已提供：

- `--enable-scheduling`：允许已发布的间隔方案进入调度；仅填写 `schedule.mode=interval` 不会启动调度。
- `--enable-delivery --self-open-id ou_本人ID`：允许符合已发布通知策略的本人私聊投递。方案还须配置 `notification.mode=self_dm`、相同本人 ID 和 `recipient_confirmed=true`；暂停、免打扰和聚合策略仍生效。

启用真实通知后，后台可能聚合并投递新的客观事项更新，因此请先核对本人身份与策略。图片发送仍需逐版本预览与明确批准。当前验收未执行实际消息发送，默认启动命令不带上述启用参数。

## 2. 模型路由与费用保护

服务复用 Iris 的 LLMService 和项目配置。修改[模型配置示例](<../config/llm.json.example>)对应的本机配置时，为以下 `task_type` 配置合适的路由候选：

| 任务 | 用途 |
|---|---|
| `broadcast_image_extraction` | 图片结构化提取，候选必须支持图片输入 |
| `broadcast_plan` | 基于目标和知识证据生成观察方案候选 |
| `broadcast_chat` | 局部追问与知识回答 |
| `broadcast_text_extraction` | 文本播报中的进展事件提取 |

路由候选不等于可无限重试：方案的时间、调用、token、费用等预算共同约束任务。费用保护使用项目配置目录中的 pricing 数据，须能匹配候选的 provider/model。缺少价格时返回 `cost_guard_unavailable`，任务受阻；应补齐实际模型价格后再运行，不能把未知价格当零费用。不要在截图、日志或共享方案里粘贴密钥。

`max_tokens` 使用完整序列化请求的 **UTF-8 字节数**（包含图片 base64）进行保守输入预留，再预留输出额度，不是 tokenizer 精确计数。图片较大时可能在调用前就耗尽预算；界面/方案默认的 `16000` 不能保证正式运行中的图片可处理。请根据实际请求大小缩小供模型读取的图片，或明确提高并重新发布预算；原始证据仍保留，不能用缩图覆盖原件。每次请求使用 `max_retries=0` 并记入尝试账本，避免底层隐式重试突破限次。时间预算从持久化 step 起点计算，崩溃恢复不会重新获得一份完整时间额度。

## 3. 创建项目与连接群来源

1. 在左侧填写项目名称、观察目标，创建项目。目标可以按逗号或换行拆分。
2. 打开“来源”，按群名搜索，选择一个当前身份可访问的群。
3. 填写来源流 ID、标题包含/关键词、发送者 ID、消息类型及频率。先选一小段日期执行“预览匹配”，检查是否选中了正确播报。
4. 预览是后台任务，不会自动创建来源。核对完成后点击“创建来源流”，并在方案的 `streams` 中确认来源配置。

来源群 ID 和来源流 ID 含义不同：前者定位飞书群，后者区分项目中的观察流。页面创建来源后仍要检查方案 JSON，已经保存的草稿不会自动吸收后续来源变更。分页不完整、资源不可读或消息格式不支持都应在结果中明确受阻，不能用“没有事项”代替检查。

## 4. 手工 JSON 草稿、校验与发布

“方案”提供完整 JSON 编辑器，手工路径可以独立使用。一个最小方案示例如下；请用实际来源替换 `chat_id`，并让 `streams.id` 与自己的观察流保持一致。

```json
{
  "scope": {"name": "示例观察项目", "goals": ["核对播报数据和异常变化"], "stage": "试运行"},
  "streams": [{
    "id": "daily-report", "chat_id": "oc_replace_me",
    "sender_ids": [], "title_contains": "日报", "title_keywords": [],
    "message_types": ["image"], "frequency": "daily", "business_period": "day"
  }],
  "rules": [],
  "exploration": {"enabled": false, "directions": [], "strong_notifications": false},
  "schedule": {"mode": "manual"},
  "notification": {"mode": "preview", "recipient_confirmed": false},
  "timezone": "Asia/Shanghai",
  "image": {"max_attempts": 3}
}
```

按“校验 JSON → 保存草稿 → 发布已保存草稿”操作，发布前确认当前文本已通过服务端校验。草稿只影响草稿；发布生成不可变版本，之后的运行固定使用入队时绑定的方案。版本或摘要冲突返回 409，应刷新核对再提交。页面会尽力保留当前会话的未保存文字，刷新或关闭前仍应自行复制重要草稿。

规则需提供可执行的结构化条件；自然语言说明不能直接充当规则。阈值、变化、趋势、缺报各自有必填条件，趋势要求至少两个独立周期，缺报需要明确 `expected_dates`。目前 `semantic` 和缺少执行适配器的 `milestone` 不会被当成可执行确定性规则。空 `rules` 可用于采集验证，但不应期待阈值告警。

模型提案与对话属于辅助操作，结果只进入候选或回答；仍须人工检查证据、缺失信息、冲突和规则可执行性，再经过相同的校验、保存、发布流程。

## 5. 知识读取边界

知识根目录通过 `KnowledgeAdapter.from_bundle` 从加载后的配置 bundle 取得：SOURCE 使用 `data_source.sources` 中启用的 `path`，WIKI 使用 `wiki.wiki_roots` 和 `wiki.wiki_root`。相对路径以 `bundle.root` 解析；环境变量先由既有配置加载器解析，不能仅在某个无关目录创建同名文件夹就认为会被读取。

适配器只读取所配置根目录下的 Markdown，检查解析后的路径仍在根目录内，并按文件身份、标题调用统一敏感文档过滤。调薪、人员盘点与绩效评价等敏感原件不应进入观察证据；`include` 也不能绕过敏感过滤。文档数量、扫描数量、文件大小和提示词长度均有上限，截断或覆盖不完整会产生 warnings。

证据记录原路径和快照摘要；SOURCE 与 WIKI 的冲突、新鲜度需人工核对，不自动假定某一来源必然正确。回顾模式使用当前快照时，会注明无法证明历史时点已经存在。观察助手**不写回 SOURCE 或 WIKI**；项目事实、方案、事项与图片落在独立运行数据中。

## 6. 运行、健康与覆盖

发布方案后，在“运行”选择开始和结束日期并启动。日期按方案时区解释，结束日期包含当天；服务转成次日零时的排他边界。运行是持久化后台任务，可在任务列表查看结果、预算受阻原因和取消状态。暂停或归档项目会阻止新观察任务，历史保留。

检查结果时应同时看三层信息：

- **任务终态**：排队、运行、成功、失败、取消、超时或预算耗尽。最近任务也可能只是预览或图片生成，不能代表最近一次观察完整成功。
- **采集 coverage**：请求区间、分页、数量、完整性和错误。采集不完整不能据此证明“本期没有播报”。
- **处理覆盖与事实状态**：匹配消息是否成功提取、字段验证是否通过、比较是否具备所需窗口与样本。采集完整仍可能有提取受阻。

结果中的 `partial`/`blocked` 表示有来源或处理环节未完成；当前 worker 可能将这类结果映射为失败终态，需展开 `result` 查看实际范围。总览健康区返回的最近任务状态和 coverage 是核对入口，不能把一个“完成”标记当作所有来源健康。缺少数据、缺期、无法解析、撤回与零值分开表达；系统不会静默补零或把模型输出当作已验证事实。

同一张图在**同一 job 中最多三次模型尝试**。尝试先持久预留再调用，失败、超时或崩溃后仍占用名额；同一 job 恢复沿用账本，不重置为三次。更换模型也是尝试的一部分。额度用尽应查看受阻原因和原图，不能靠恢复反复突破限制。

## 7. 事项、证据与图片

在“事项”查看客观判断、比较值、事实和来源引用。人工处理状态（未读、已读、跟进中、暂缓、已处理、判断有误）与客观业务状态独立：点击“已处理”不等于指标恢复，也不会把错误事实改为正确。局部追问应围绕该事项核对证据，回答仍需审核。

详情图片是某个事项版本的不可变快照，生成后逐页预览、下载，检查标题、比较窗口、证据和分页。图片生成不代表消息发送；图片能下载也不代表飞书已经接收。点击核验预览后，服务校验已注册清单并记录 `manifest_hash`；发送必须批准同一摘要。服务未启用真实通知时只能预览，不能外发。本阶段不声称实际发送已验收。

API 使用 `POST /api/projects/{project_id}/action`，请求包含 `action`、`payload` 和 `expected_revision`，由本机页面处理写入令牌。通知相关动作如下：

| action | 行为 |
|---|---|
| `preview_notifications` | 聚合事项通知预览，不投递 |
| `preview_images` | 校验事项图片清单并记录服务端预览摘要 |
| `send_images` | 默认 `dry_run=true` 只预览；真实发送须显式 `dry_run=false`、已批准摘要及已启用的本人通知策略 |
| `retry_delivery` | 默认只预览；只允许确定 `failed` 的投递按当前策略重试，`uncertain` 不可自动重发 |

投递结果以 outbox 及回执为准；排队和结果不确定都不等于已送达。

比例以原始计数复算，原图展示比例不一致会提示，不能悄悄覆盖原始证据。rolling 7 day 的相邻窗口重叠，**不能将多个窗口相加**，也不能将相邻滚动窗口当成互相独立的连续趋势样本。品牌贡献用于解释总体变化的算术分解，需结合样本结构、剩余项和闭合检查；贡献大小**不证明因果关系**。

## 8. 备份与恢复

备份工具当前提供 Python API，**不是页面按钮或 HTTP backup/restore 端点**。默认运行数据根为 `data/broadcast_tracking`，其中数据库名为 `observer.sqlite3`，制品位于 `artifacts`。完整操作前先确认制品目录确实存在；首次尚未生成制品时，工具会拒绝缺失的制品根。

```python
from pathlib import Path
from iris.broadcast_tracking.backup import backup_database, restore_backup

root = Path("/绝对路径/iris3")
manifest = backup_database(
    root / "data/broadcast_tracking/observer.sqlite3",
    root / "data/broadcast_tracking/artifacts",
    Path("/绝对路径/已存在的备份父目录/snapshot-001"),
)
restored = restore_backup(
    Path("/绝对路径/已存在的备份父目录/snapshot-001"),
    Path("/绝对路径/已存在的恢复父目录/restored-001"),
)
print(restored["database_path"], restored["artifacts_root"])
```

备份使用 SQLite 在线备份并检查数据库完整性、外键、制品引用、大小与 SHA-256，保留全部不可变制品。备份期间不要修改或删除已生成的制品。目标必须是全新目录，父目录必须存在，不覆盖原数据，并拒绝路径穿越、符号链接及不合法的重叠目录。恢复也先验证清单及全部文件，再发布到全新目录，校验失败不能继续使用半成品。

`restore_backup` 返回的数据库名为 `store.sqlite3`，并返回恢复后的 `artifacts_root`；它不会自动重写数据库 payload 内的制品路径。因此新目录恢复目前用于**隔离校验和实验读取**，不能直接把 `restored-001` 当作 `--project-root` 启动，也不能仅改数据库文件名就保证图片引用有效。

### 原位灾难恢复

`restore_original(backup_dir, database_path, *, resume=False)` 根据备份清单恢复到**原 artifact root**，并把数据库发布到明确指定的 `observer.sqlite3`。原路径得以保留，避免数据库引用与实际制品错位。返回的 `mode="original"`、`requires_original_cwd=true` 提醒调用者继续使用原工作目录与原配置；接口不会重写 payload 路径。

1. 先停止观察服务及所有使用该数据库的 worker，确保不会边恢复边写入。
2. 确认所用备份完整，并保留现有运行数据和独立备份。目标数据库、相关 SQLite sidecar 与清单记录的原制品根必须满足接口的“不存在”前提；父目录应存在。**若目标仍存在，停止操作，不覆盖，也不要为满足条件删除 data。** 原位接口面向原数据已丢失的灾难场景，不用于覆盖健康数据或合并两份数据。
3. 用兼容的 Python 在同一项目配置环境中调用：

```python
from pathlib import Path
from iris.broadcast_tracking.backup import restore_original

root = Path("/绝对路径/iris3")
restored = restore_original(
    Path("/绝对路径/已存在的备份父目录/snapshot-001"),
    root / "data/broadcast_tracking/observer.sqlite3",
)
print(restored)
```

4. 恢复先校验备份及制品，再将数据库**最后发布**。这是制品发布与数据库发布两次原子操作，不是一个跨路径事务。核对返回的数据库和制品路径与原项目一致后，才在原工作目录、原配置下使用原 `--project-root` 重启服务，检查项目、方案、事项、图片引用与任务状态。若恢复失败，保持服务停止，保留备份与现场；不要手动拼接不匹配的数据库和制品。

若制品已成功发布、数据库尚未发布便失败，可对同一备份和数据库目标再次调用 `restore_original(..., resume=True)`。数据库及其 `-wal`、`-shm`、`-journal` 仍必须不存在；resume 会严格核对现有制品的**完整文件集合、大小和 SHA-256**，少文件、多文件或内容不符都会拒绝，不能拿任意已有制品根继续。不要通过删除校验不符文件来规避失败。

该路径解决的是原位置的数据库与制品配对，不包含飞书权限、模型凭证、pricing 或 SOURCE/WIKI 原件恢复；这些配置与源文档须按其各自备份恢复。新机器或更换项目根目录的自动重定位仍不在当前保证范围。

## 9. 当前验收状态

用户已批准自动开发，工程实现与本地验收已完成，八项审查问题已修复并通过回归。主代理最终全库结果为 **4,389 passed、覆盖率 75.54%、零 warnings**（113.70 秒）；13 个关键模块门禁、mypy、Ruff、AST 与 SBOM 检查通过。此前 SQLite `ResourceWarning` 已定位到测试中连接未关闭并修复，最终运行未再出现。Chrome 本机端到端操作已实测；真实 CLI 启动后 bootstrap 与静态资源均返回 200，SIGINT 退出码为 0。停服顺序已修为先等待 worker 结束，再关闭数据库。

以上表示工程与本地验收完成，长期业务效果与依赖安全仍按下述边界单独验收。

**依赖审计未通过**：pip-audit 已成功访问 OSV，但当前共享 Miniforge 环境报告 23 个包、167 项漏洞；这不是网络超时，也不能写成所有门禁通过。本次没有擅自升级共享环境依赖，需另行评估修复和隔离环境复核。真实 shadow 7–14 天、业务人员对事实与事项的标注验收、误报漏报评估，以及实际通知发送验收仍需完成。
