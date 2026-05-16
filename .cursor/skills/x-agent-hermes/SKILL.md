---
name: x-agent-hermes
description: >-
  Guides development, debugging, and safe operation of the x-agent project: a
  local Flask service plus Chrome extension that captures X (Twitter) timeline
  data to SQLite, optional OpenAI-compatible LLM batch analysis, Telegram
  delivery, OpenAI provider catalogs, WebSocket task dispatch, and airdrop-to-X
  publishing helpers. Use when the user works on x-agent, mentions run-sequence,
  chrome-a11y-exporter-v1, /upload, /settings, /schedule, /ws/agent, OpenAI
  catalog/model switching, airdrop publish, trigger-capture, x-agent.db, or
  local X timeline archiving.
---

# x-agent（Hermes 用技能说明）

面向在本仓库或本机部署上协助用户、改代码、排障的智能体。**不要**鼓励违反 X/第三方服务条款、大规模爬取、倒卖数据或骚扰用途；仓库 README 已明确期望为个人研究与娱乐场景。MIT 许可证允许的法律范围与作者「个人娱乐/研究用途」期望不是一回事；协助开源/分发时提醒用户自行处理合规、密钥轮换和第三方平台条款。

## 项目是做什么的

- **本机 Flask 服务**（根目录 `app.py`）：接收 Chrome 扩展上报的解析后推文（`POST /upload`），写入 **`data/x-agent.db`**（SQLite，`tweet_id` 主键去重）。早期部署可能还残留根目录 `x-agent.db`，但当前默认路径来自 `x_agent/app_config.py` 的 `data/x-agent.db`。
- **Chrome 扩展**（目录 `chrome-a11y-exporter-v1/`）：在已登录 X 的 Chrome 中抓取时间线相关数据并上报到本机服务。
- **本地 API 防误触发基线**：服务仍面向本机使用，不做完整账号登录；但对 `POST` / `PUT` / `PATCH` / `DELETE` 等有副作用请求会检查 `Origin` / `Referer`，只放行 `127.0.0.1`、`localhost` 与 `chrome-extension://...`，用于防止普通网页跨站触发本地 API。
- **可选 LLM 分析**：在 Web「设置」里配置 **OpenAI 兼容网关**后，对待分析队列做批量分析；可选 **Telegram** 推送分析结果。
- **OpenAI 兼容模型目录**：设置页支持保存多个 OpenAI 兼容网关，拉取 `/v1/models`，选择/切换当前 provider+model，并可测试 chat completions。
- **自动化多轮**：`POST /run-sequence`（或 `POST /run-sequence/now`）按配置关闭/打开标签、多轮「触发抓取 → 滚动」；可配合定时任务接口。
- **空投发布辅助**：分析报告里的 `airdrop_watchlist` 可走两阶段 LLM：先热度排序/建议 1～3 条，再生成适合 X 的中文发帖草稿；服务端持久化 rank/draft/已点击 Post to X 时间。

## 关键路径与数据

| 项 | 说明 |
|----|------|
| 入口 | `app.py` |
| 业务模块 | `x_agent/`（设置、分析编排、调度、WebSocket 传输、OpenAI 目录、空投发布、仓储等，见 `README_PY.md`） |
| 推文库 | 默认 **`data/x-agent.db`**（勿提交含真实数据的库；旧根目录 `x-agent.db` 也要检查） |
| 分析库 | **`data/x-agent-analysis.db`**，`analysis_runs` 存 LLM 输入、响应、状态、Telegram 结果等 |
| 空投发布库 | **`data/x-agent-airdrop-publish.db`**，表 `airdrop_publish_state(analysis_run_id PK, rank_json, draft_json, updated_at, posted_to_x_at)` |
| 运行时配置 | **`data/x-agent-settings.db`**（LLM、OpenAI provider catalog、Telegram、端口、上报地址、调度参数等由 Web 写入；**应用不读取根目录 `.env` 作为主配置**） |
| 数据库 schema | tweets 表: tweet_id (PK), handle, tweet_datetime, url, content, page_url, page_title, ingest_batch_id, first_seen_at, last_updated_at, content_html, is_analyzed, analyzed_at, last_analysis_run_id |
| 用户向文档 | `docs/使用教程.md`（非开发者向步骤说明） |
| 项目内 Cursor skill | `.cursor/skills/x-agent-hermes/SKILL.md`，可能比用户本地 Hermes skill 更新，做同步时要对比 |

## 常用 HTTP / WebSocket 路由（默认监听端口在设置里，常见为 `8787`）

- `GET /health`、`GET /` — 健康与首页/数据页导航。
- `POST /upload` — 扩展上报解析结果写入库。
- `POST /task-result` — 扩展任务结果回调（旧 HTTP 轮询/任务结果通道仍保留）。
- `WS /ws/agent` — 新 WebSocket 扩展通道；服务端发送 `server_hello`，客户端发 `hello`、`heartbeat`、`task_result`。
- `POST /trigger-capture`、`POST /trigger-close-tabs` — 单独触发抓取或关标签。
- `GET /trigger-task` — 扩展轮询领取任务（与 `scrollMode: plugin` 等配合）；WebSocket 可用时优先关注 `/ws/agent` 状态。
- `POST /run-sequence`、`POST /run-sequence/now` — 完整多轮流程；JSON 可含 `rounds`、`scrollLines`、`scrollMode`（`server` | `plugin`）、`scrollTickPx`、各类超时与延迟等。请求体会与进程内已持久化的定时任务 `templateBody` 合并：未出现的键沿用调度里保存的参数，请求里显式同名字段覆盖；无已保存模板时走内置默认与 Web 设置默认值。**Hermes 调用 `/run-sequence/now` 时默认 bare POST 无参数**，除非用户明确指定覆盖字段。
- `POST /schedule/run-sequence/start`、`POST .../stop`、`GET .../status`、`PATCH .../params` — 后台定时执行；可传 `intervalSec`、`immediateFirstRun` 等。调度状态含 `lastRunSequenceAt`、`nextScheduledRunAt`、`agent`、当前 template/applied 配置等。
- `GET /schedule` — 操作/调度页；「立即执行一次（测试）」会把状态里的 `templateBody` 与表单非空项合并后调用 `/run-sequence/now`，空表单即只用已保存调度参数测试。
- `GET/POST /settings`、`/settings/runtime`、`/settings/integrations`、`/settings/analysis-prompt` 等 — Web 配置。
- `GET /settings/integrations/openai/catalog-models` — 返回已保存 OpenAI provider catalog（脱敏，不返回 key）。
- `POST /settings/integrations/openai/fetch-models` — 临时用 baseURL + API Key 拉取 `/v1/models`，不保存。
- `POST /settings/integrations/openai/catalog` — 保存一个 OpenAI 兼容网关条目；会规范化 baseURL（去掉尾部 `/v1`）并拉模型列表；第一个条目会自动激活首个模型。
- `POST /settings/integrations/openai/active` — 切换当前 providerId + model，并写入传统 `openai_baseurl/openai_key/openai_model` 设置。
- `POST /settings/integrations/openai/test-model` — 用指定 provider/model 做一次 chat completions ping，返回 snippet。
- `POST /settings/integrations/openai/catalog/<id>/refresh-models`、`DELETE /settings/integrations/openai/catalog/<id>` — 刷新/删除网关目录条目；删除当前激活条目后会 reconcile 当前 LLM 设置。
- `GET /analysis`、`GET /analysis/status`、`POST /analysis/run-latest`、`POST /analysis/push-latest-telegram` — 分析页面、状态、手动跑待分析队列、推送最新成功报告到 Telegram。
- `GET /api/version` — 返回 ingest/analysis 两个 DB 的 mtime，供前端轮询感知数据变化。
- `GET /analysis/publish/airdrop-saved` — 按 `analysisRunId` 读取已保存空投 rank/draft/postedToXAt。
- `POST /analysis/publish/airdrop-rank` — 阶段 A：把成功分析报告里的 `airdrop_watchlist` 送 LLM 做热度排序，产出 `recommended_count`、`ranked_indices`、`selected_items` 等，并保存到空投发布库。
- `POST /analysis/publish/airdrop-draft` — 阶段 B：把选中的 1～3 条空投项送 LLM 生成 X 发帖 JSON（`main_tweet`、`thread`、`hashtags_line`），会清洗 URL 并保存草稿。
- `POST /analysis/publish/airdrop-save-draft` — 只保存用户编辑后的草稿，不调用 LLM。
- `POST /analysis/publish/airdrop-mark-posted`、`GET /analysis/publish/airdrop-posted-map` — 记录/批量读取用户已点击「Post to X」的时间，用于列表页印章。

具体字段默认值以代码与 `README.md` 为准。

## OpenAI provider catalog 要点

- 模块：`x_agent/openai_catalog.py`。
- `normalize_llm_baseurl()` 会把 `https://host/v1` 或 `https://host/` 规范为 `https://host`，服务内部再拼 `.../v1/models` 或 `.../v1/chat/completions`。
- `fetch_openai_compatible_model_ids()` 需要 Bearer API key，解析 OpenAI 风格 `{data:[{id:...}]}`，也接受 `data` 数组里的字符串；会去重保持顺序。
- `catalog_entry_public()` 对外展示时去掉 key；排障时不要要求用户把 key 发给你。
- 设置库存储键：`OPENAI_PROVIDER_CATALOG_SETTINGS_KEY = "openai_provider_catalog"`，同时仍有 active 兼容字段 `openai_baseurl/openai_key/openai_model`。

## 空投发布辅助要点

- 模块：`x_agent/airdrop_x_publish.py`、`x_agent/repositories/airdrop_publish_repository.py`。
- 输入只来自既有成功分析 run 的 `airdrop_watchlist` 与 `executive_summary`；不要让模型补充不存在的 TVL、人数、上所时间等。
- 发布前会用 `strip_urls_for_x_publish()` / `sanitize_airdrop_watchlist()` 清除可点击外链，尤其是 `x.com`、`twitter.com`、`t.co`、`www`、`http(s)` 链接，降低复制原推链接风险。
- 阶段 A rank 输出会被规范化：`ranked_indices` 必须覆盖 0..N-1；`recommended_count` 钳制为 1..min(3,N)；生成 `selected_items`。
- 阶段 B draft 输出要求严格 JSON：`main_tweet`、`thread`、`hashtags_line`；保存时还会生成/保留合并后的 `full_text` 供 UI/intent 使用。
- `posted_to_x_at` 只表示用户点击了「Post to X」/打开 intent 发帖页，不保证 X 平台实际发布成功；回答用户时不要说成“已成功发帖”。

## 环境与启动

- **Python**：最低 **3.10**；macOS 上依赖安装推荐 **3.11+**（PyObjC wheel）。
- 安装：`./install.sh`（Mac/Linux）或 `install.bat`（Windows 用 `requirements-windows.txt`）。
- 启动：`./start.sh`（macOS 内部用 `caffeinate -i` 防睡眠）或 `.venv/bin/python app.py`；开发可加 `--reload`。
- Windows 可用 `start.bat`，无 macOS `caffeinate`。
- 回归测试：`.venv/bin/python -m unittest discover -s tests -v`。
- 项目目录（本机常用）：`/Users/lucytrump/workspace/x-agent/`
- 默认端口：8787
- 开发辅助：`./dev.sh` 可用于本地开发运行；4xx/5xx 和未处理异常会把请求/响应正文与 traceback 打到 stderr，便于看终端日志。

## 协助用户时的检查清单

1. 本机服务是否已启动、浏览器地址是否为 **`http://127.0.0.1:<端口>/settings`**（端口以 `http_listen_port` 为准）。
2. 扩展是否已加载 **`chrome-a11y-exporter-v1`**，且上报地址与设置一致；新版本还要看 `WS /ws/agent` 是否 connected。
3. `scrollMode: plugin` 时扩展需能访问 **`/trigger-task`** 或保持 WebSocket 连接；`server` 模式依赖本机滚轮（macOS Quartz 等，见 README）。
4. LLM 失败时优先检查 `/settings` 的 OpenAI provider catalog：baseURL 是否被规范为不含 `/v1` 的根地址、模型列表是否能刷新、active model 是否仍在该 provider 的 models 里、`test-model` 是否成功。
5. 空投发布失败时先确认对应 `analysisRunId` 是 `success`，且报告里有非空 `airdrop_watchlist`；再查 `data/x-agent-airdrop-publish.db` 的 `airdrop_publish_state`。
6. 数据库与设置库是否被误提交；密钥轮换提醒见 `README.md`「敏感信息与开源」。
7. 注意 4xx/5xx 现在会把请求/响应正文打到 stderr；用户贴终端日志时可直接根据 `[HTTP ...]` 块定位失败接口。

## 改代码时的原则

- 优先读现有 `x_agent/` 分层与 `tests/`，小步修改；路由行为已有单测覆盖的，改动后应跑 unittest。
- 保持与现有命名、Flask 路由风格一致；不要扩大范围做无关重构。
- 新增持久化字段时必须考虑 SQLite 旧库迁移（例如 `ALTER TABLE ... ADD COLUMN`）和回归测试。
- When asked to sync this skill with project updates, compare all three sources before editing: the project README/docs, the in-repo `.cursor/skills/x-agent-hermes/SKILL.md`, and recent git history (`git show --stat --name-only --oneline HEAD` plus targeted source inspection). Do not rely only on the currently loaded skill, because the project may have a newer embedded skill or committed feature summary.
- After syncing project-feature knowledge into this skill, verify both the skill and the project-facing facts: reload with `skill_view(name='x-agent-hermes')`, validate frontmatter if the edit was large, and run targeted tests for newly documented modules/routes when a venv is available.

## 本地-only 安全审查与修复取舍

用户明确说明 x-agent 只在个人电脑本地启动时，不要把它当公网 SaaS 过度设计：默认不需要登录体系、复杂用户权限、强制密钥库迁移，除非用户另行要求。仍然值得优先修的本地风险是浏览器跨站触发本机服务、日志泄密、LLM 网关错误处理和本地状态一致性。

本地-only 基准下的推荐修复优先级：

1. **保留并优先修 localhost CSRF 防护**：即使服务只绑定 `127.0.0.1`，恶意网页仍可向本机端口发 `POST`。对 `POST/PUT/PATCH/DELETE` 加 `Origin` / `Referer` 检查：允许 `http://127.0.0.1`、`http://localhost`、`chrome-extension://...`；拒绝外部站点。不要默认要求用户手动配置复杂 bearer token，除非风险或部署范围升级。
2. **必须做日志脱敏**：4xx/5xx、未处理异常、远端网关错误中出现 `key/apiKey/api_key/openai_key/token/secret/password/telegram_bot_token/Authorization: Bearer ...` 时要遮蔽为 `***`。用户可能会把终端日志贴给 agent 排障，日志里不能含明文 key/token。
3. **OpenAI provider catalog 一致性仍要修**：添加 catalog 时，远端拉模型后进入最终写入临界区必须再次检查重复，避免并发重复；刷新当前 active provider 的 models 后，如果当前 `OPENAI_MODEL` 已不存在且新列表非空，应切到新列表第一个并持久化，同时响应返回 `openaiActive`。
4. **test-model/网关探测要包装异常**：`/settings/integrations/openai/test-model` 调用 chat completions 时，非 JSON 响应、无效 timeout、HTTPError/URLError 都应转成结构化 502 JSON；远端错误 detail 返回前做基础脱敏。
5. **可暂缓/不做的项**：本地-only 下通常不必马上实现完整登录、macOS Keychain 迁移、收窄扩展 `<all_urls>`（可能影响本地使用体验）、复杂服务端限流。可在最终报告里说明“因只本机使用暂不做”。

TDD/验证建议：先写失败测试再修。典型测试包括：跨站 `Origin: https://evil.example` 的危险 POST 返回 403；`Origin: http://localhost` 放行；错误日志请求/响应体脱敏；refresh models 会校正 active model；test-model 非 JSON 响应包装为 `RuntimeError`/502。验证命令优先用 `.venv/bin/python -m pytest -q`；直接系统 `python3 -m unittest discover` 可能因不在项目 venv 而缺依赖，不作为失败结论。

## 延伸阅读

- 安装、curl 示例、定时任务、合规与许可证：`README.md`
- Python 模块职责与测试策略：`README_PY.md`
- 终端用户使用步骤：`docs/使用教程.md`
- 最新分析报告检索：`references/analysis-report-retrieval.md`（记录分析库 schema、如何区分失败尝试与最新成功报告、以及适合聊天渠道的摘要输出方式）

## 最新分析报告检索要点

当用户要“最新一条分析报告”时，优先查询 `data/x-agent-analysis.db` 的 `analysis_runs` 表。先列出最近 runs 的 `status/error`，因为最新记录可能是失败尝试；用户通常要的是最新**成功且有内容**的报告。若最新 run 失败，应明确说明失败原因，再返回最新 `status NOT IN ('failed','error')` 且 `report_json` 或 `raw_response_text` 非空的记录。长 JSON 不要直接整段倾倒到聊天软件里，除非用户明确要求 raw；默认按 executive_summary、重点机会、24h action plan、risks 等结构压缩输出。
