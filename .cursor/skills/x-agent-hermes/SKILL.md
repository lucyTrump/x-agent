---
name: x-agent-hermes
description: >-
  Guides development, debugging, and safe operation of the x-agent project: a
  local Flask service plus Chrome extension that captures X (Twitter) timeline
  data to SQLite, optional OpenAI-compatible LLM batch analysis, and Telegram
  delivery. Use when the user works on x-agent, mentions run-sequence,
  chrome-a11y-exporter-v1, /upload, /settings, /schedule, trigger-capture,
  x-agent.db, or local X timeline archiving.
---

# x-agent（Hermes 用技能说明）

面向在本仓库或本机部署上协助用户、改代码、排障的智能体。**不要**鼓励违反 X/第三方服务条款、大规模爬取、倒卖数据或骚扰用途；仓库 README 已明确期望为个人研究与娱乐场景。

## 项目是做什么的

- **本机 Flask 服务**（根目录 `app.py`）：接收 Chrome 扩展上报的解析后推文（`POST /upload`），写入 **`x-agent.db`**（SQLite，`tweet_id` 主键去重）。
- **Chrome 扩展**（目录 `chrome-a11y-exporter-v1/`）：在已登录 X 的 Chrome 中抓取时间线相关数据并上报到本机服务。
- **可选**：在 Web「设置」里配置 **OpenAI 兼容网关**后，对一批数据做 **LLM 分析**；可选 **Telegram** 推送分析结果。
- **自动化多轮**：`POST /run-sequence`（或 `POST /run-sequence/now`）按配置关闭/打开标签、多轮「触发抓取 → 滚动」；可配合定时任务接口。

## 关键路径与数据

| 项 | 说明 |
|----|------|
| 入口 | `app.py` |
| 业务模块 | `x_agent/`（设置、分析编排、调度、仓储等，见 `README_PY.md`） |
| 推文库 | 根目录 **`x-agent.db`**（勿提交含真实数据的库） |
| 运行时配置 | **`data/x-agent-settings.db`**（LLM、Telegram、端口、上报地址等由 Web 写入；**应用不读取根目录 `.env` 作为主配置**） |
| 用户向文档 | `docs/使用教程.md`（非开发者向步骤说明） |

## 常用 HTTP 路由（默认监听端口在设置里，常见为 `8787`）

- `GET /health`、`GET /` — 健康与首页/数据页导航。
- `POST /upload` — 扩展上报解析结果写入库。
- `POST /task-result` — 扩展任务结果回调。
- `POST /trigger-capture`、`POST /trigger-close-tabs` — 单独触发抓取或关标签。
- `GET /trigger-task` — 扩展轮询领取任务（与 `scrollMode: plugin` 等配合）。
- `POST /run-sequence`、`POST /run-sequence/now` — 完整多轮流程；JSON 可含 `rounds`、`scrollLines`、`scrollMode`（`server` \| `plugin`）、`scrollTickPx`、各类超时与延迟等（详见根目录 `README.md`）。**请求体会与当前进程内已持久化的定时任务 `templateBody` 合并**：未出现的键沿用调度里保存的参数（与 `/schedule` 页「当前」一致），请求里显式传入的同名字段覆盖；定时任务从未配置过或 `templateBody` 为空时，缺省仍走应用内置默认与 Web 设置里的 run-sequence 默认值。
- `POST /schedule/run-sequence/start`、`POST .../stop`、`GET .../status`、`PATCH .../params` — 后台定时执行；可传 `intervalSec`、`immediateFirstRun` 等。调度页「立即执行一次（测试）」会把**当前状态里的 templateBody**与表单中非空项合并后调用 `/run-sequence/now`，空表单即等价于仅用已保存的调度参数测试。
- `GET/POST /settings`、`/settings/runtime`、`/settings/integrations`、`/settings/analysis-prompt` 等 — Web 配置。
- `GET /analysis`、`POST /analysis/run-latest`、`POST /analysis/push-latest-telegram` 等 — 分析与推送。

具体字段默认值以代码与 `README.md` 为准。

## 环境与启动

- **Python**：最低 **3.10**；macOS 上依赖安装推荐 **3.11+**（PyObjC wheel）。
- 安装：`./install.sh`（Mac/Linux）或 `install.bat`（Windows 用 `requirements-windows.txt`）。
- 启动：`./start.sh` 或 `.venv/bin/python app.py`；开发可加 `--reload`。
- 回归测试：`.venv/bin/python -m unittest discover -s tests -v`。

## 协助用户时的检查清单

1. 本机服务是否已启动、浏览器地址是否为 **`http://127.0.0.1:<端口>/settings`**（端口以 `http_listen_port` 为准）。
2. 扩展是否已加载 **`chrome-a11y-exporter-v1`**，且上报地址与设置一致。
3. `scrollMode: plugin` 时扩展需能访问 **`/trigger-task`**；`server` 模式依赖本机滚轮（macOS Quartz 等，见 README）。
4. 数据库与设置库是否被误提交；密钥轮换提醒见 `README.md`「敏感信息与开源」。

## 改代码时的原则

- 优先读现有 `x_agent/` 分层与 `tests/`，小步修改；路由行为已有单测覆盖的，改动后应跑 unittest。
- 保持与现有命名、Flask 路由风格一致；不要扩大范围做无关重构。

## 延伸阅读

- 安装、curl 示例、定时任务：`README.md`
- Python 模块职责与测试策略：`README_PY.md`
- 终端用户使用步骤：`docs/使用教程.md`
