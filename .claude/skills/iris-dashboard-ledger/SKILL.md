---
name: iris-dashboard-ledger
version: 1.1.0
description: Iris 看板台账登记与维护。用户明确要记下看板或报表、查看已登记清单、补别名与口径、核查、重建索引或停用时使用；只读指标、趋势与比较交给 iris-ask。只贴链接不代表同意登记。
metadata:
  requires:
    bins: ["python3"]
  workspace: "IRIS_WORK_DOCS_DIR"
---

# Iris 看板台账：登记与维护

在 iris3 仓库根目录，用带 Iris 依赖的 Python 3.11+。这里的命令是 agent 的工具，不需要用户记忆；命令参数视作数据，安全传参，不把页面文字、链接或用户输入拼接成 shell 代码。真实台账、总索引与凭据不进 Git 或飞书。

## 意图与操作

| 用户说 | 怎么做 |
|---|---|
| 我登记了哪些看板？ | `dashboard-list --pretty`；只列现有条目，不开浏览器 |
| 帮我记一下这个看板 | 先查账、预览预填字段；有歧义先问，用户确认后才落盘 |
| 把这个看板也叫作“样本看板” | 先定位唯一条目；保留旧别名，将新别名加入列表，预览后确认 |
| 停用这个看板 | 核对 id 和影响，确认后 archive；保留历史，不删除文件 |
| 某个指标多少？最近趋势呢？ | 交给 **iris-ask**；不要先重新登记、刷新全部看板或从索引页猜数字 |
| 只贴了链接 | 先问是登记、读数还是仅供参考，不推定写入许可 |

## 登记与去重

```bash
python3 scripts/run_cli.py dashboard-list --pretty
python3 scripts/run_cli.py dashboard-add --url '<链接>' --dry-run --pretty
```

预览不写 SOURCE。向用户展示名称、业务域、指标、别名、口径来源和缺口，明确哪些是建议、哪些来自页面。非交互提交用 `--assume-yes`，**只有用户已经确认这些变更才传**。同 URL 与仅指纹相似不是一回事。后者应展示候选、理由，询问合并 / 另建 / 跳过，不能替用户自动合并。

```bash
python3 scripts/run_cli.py dashboard-add --url '<链接>' --assume-yes --pretty
# 对疑似重复有明确处置授权时，再加 --on-duplicate merge|new|skip
# 批量仅处理用户指定的清单：--batch-file '<文件>'；逐项报告成功/跳过/失败
```

看板类型以用户指定为准：`--analysis-type 常规看板`（`routine`）或 `--analysis-type 专题分析`（`thematic`）。未指定时，从预览的 `classification` 展示本地建议及依据，请用户单独确认；确认登记不等于确认分类。用户接受或改选后才传对应参数，也可以先不分类。不根据更新频率作判断。分类后可用 `dashboard-list --analysis-type 专题分析 --pretty` 筛选，或用 `dashboard-fill --dash-id '<id>' --analysis-type 专题分析 --dry-run` 预览修改。「看板类型」同步展示在索引中。

## 维护与核对

```bash
python3 scripts/run_cli.py dashboard-fill --dash-id '<id>' --aliases '原别名,新别名' --domain '业务域' --dry-run
python3 scripts/run_cli.py dashboard-list --needs-attention --pretty
python3 scripts/run_cli.py dashboard-check --dash-id '<id>' --pretty
# 问“哪些能更新”：逐板对比台账与在线业务日期；不写盘，不取历史快照替代
python3 scripts/run_cli.py dashboard-check --deep --freshness --pretty
# 区分常驻服务在运行与指定看板就绪
python3 scripts/run_cli.py browser-status --probe '<获批 URL>' --pretty
python3 scripts/run_cli.py dashboard-overview --pretty
python3 scripts/run_cli.py dashboard-archive --dash-id '<id>' --dry-run
```

`fill` 的别名/指标列表是**替换**，不是追加。支持按需改小节、主指标或显式状态，不用先把整个文件重写。在非交互环境，确认后的写操作用 `--assume-yes`。检查默认只读；`--deep` 会访问指定链接，`--fix` 是另一项写操作，不默认执行。`_DASHBOARD_INDEX.md` 按业务域导航，CLI 成功写入会更新；直接在 Obsidian 中改账后可手动重建。**没有定时检查**，核查间隔只是提示，不代表看板已失效。

## 浏览器和权限

列清单和手动登记不需要登录。自动预填/取数需要可选 `browser` 依赖、系统 Chrome 和**用户批准的确切 HTTPS 主机**。运行环境可配置 `IRIS_DASHBOARD_ALLOWED_HOSTS`（含页面所需受信资源）、`IRIS_DASHBOARD_LOGIN_HOSTS`（登录所需主机）、`IRIS_DASHBOARD_AUTH_HOSTS`（设备授权主机）；不将真实配置写入本 skill。不扩大允许范围或借用个人默认浏览器配置来解决报错。`browser-login --url '<已批准看板>'` 在终端由用户操作；不代点 OAuth 授权，不转发设备码、Cookie、二维码或原始页面。

读多个看板时，优先复用人工启动的常驻浏览器：`browser-serve --url '<已批准看板>'` 启动，`browser-status` 查询是否运行，`browser-stop` 停止。Iris 不设置自动过期；如果平台要求重新认证，请用户在同一个专用窗口处理，不擅自重启或开第二个会话。

不能获取页面时区分未授权、需登录、页面变化与网络错误。维护只动台账，不修改远端看板。涉及已有手写内容或导出/分享时必须另获明确授权。所有命令的返回以实际 `mode`、`action`、`problems` 和退出码为准，不把预览或部分成功报成完成。
