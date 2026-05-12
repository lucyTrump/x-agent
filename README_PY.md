# Python Server（入口在项目根目录）

主程序：仓库根目录下的 `app.py`。`POST /upload` 将解析后的推文写入仓库根目录下的 **`x-agent.db`**（SQLite），按 **`tweet_id`** 主键去重；同一条再次上报会更新内容与 `last_updated_at`。

**环境要求、venv、一键安装（`install.sh` / `install.bat`）、启动服务、`run-sequence`、定时任务与 curl 示例**见根目录 **[README.md](README.md)**（含 **Python 最低 3.10**、推荐 3.11+ 说明）。LLM / Telegram / 上报地址 / 监听端口等在 **Web「设置」「定时任务」**中配置并写入 **`data/x-agent-settings.db`**；`x_agent/app_config.py` 仅提供代码内默认值。

从当前版本开始，项目不再把所有纯逻辑都堆在单文件里：

- `x_agent/settings.py`：遗留的 `.env` 解析辅助（供少数单测与其它脚本复用）；**主服务不依赖**
- `x_agent/common.py`：时间、URL、collection id 等通用纯函数
- `x_agent/analysis_payload.py`：分析输入构建逻辑
- `x_agent/analysis_orchestrator.py`：待分析选择、触发判断、单次分析执行这类分析流程编排
- `x_agent/analysis_service.py`：分析触发状态计算、Telegram 文本拼装、消息分片
- `x_agent/scheduler.py`：定时启动/下一次执行时间这类调度纯逻辑
- `x_agent/repositories/`：SQLite 访问层，当前已抽出 ingest 写入与最近成功分析读取
- `tests/`：最小回归测试，优先覆盖纯函数和分析输入边界

## 测试与重构建议

```bash
cd /path/to/x-agent
.venv/bin/python -m unittest discover -s tests -v
```

如果你后面继续拆模块，建议先给纯函数补测试，再移动业务调用点，这样回归成本最低。

当前测试除了纯函数外，也已经覆盖一层关键业务边界：

- 同一 `collectionRunId` 下的多批上传会被聚合到一次分析选择里
- 收集进行中，scheduler 不会抢跑触发分析
- Flask 路由层已经覆盖 `/upload`、`/run-sequence/now`、`/schedule/run-sequence/start` 的关键返回行为
- 分析编排层已经有独立单测，覆盖 idle、source batch 透传、阻塞触发、成功派发
