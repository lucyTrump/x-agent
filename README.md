# x-agent 启动与常用命令

**使用说明（推荐先看）：** [安装插件、启动本机服务、网页里要配什么、怎么存数据、怎么做分析、怎么推 Telegram](docs/使用教程.md)

---

## 许可证与法律声明（开源前必读）

### 使用目的与责任声明（作者立场）

本工具**按作者设想**仅用于**个人娱乐、个人研究**：方便**自己**在不想长时间手动刷时间线的情况下，仍有机会看到**本人感兴趣**的推文；**不是**为大规模运营、代刷、数据倒卖、骚扰或任何营利性「商业化」场景而设计。

**作者与贡献者反对**将本软件用于任何**违法**活动，或用于**违反 X（及关联服务）现行规则、自动化政策或服务条款**的行为。任何人若如此使用，均属**其个人（或该部署/运营主体）的行为与责任**，与作者、本仓库维护者及贡献者**无关**；由此产生的行政、民事或刑事风险**自行承担**。本段为**态度与风险告知**，不构成对具体行为合法性的法律意见。

### 许可证（与上述「非商业期望」的关系）

- **许可证**：本仓库（含根目录 Python 服务与 `chrome-a11y-exporter-v1/` 浏览器扩展）在 **[MIT License](LICENSE)** 下发布。MIT 在法律上允许接收方在一定条件下**商业使用**与再分发；**作者期望本工具仅作个人非商业娱乐与研究用途**，二者并不相同。若你需要对他人具有**「禁止商业使用」的法律约束力**，须改用**非商业类开源许可证**（或另行取得书面授权）并**替换** `LICENSE`，必要时咨询律师。
- **无担保**：软件按「原样」提供，**不提供任何明示或默示担保**；因使用本软件产生的直接或间接损失，作者与贡献者**不承担法律责任**（以许可证条文为准）。
- **商标**：**X**、**Twitter**、**Chrome**、**Google** 等名称与标识为其各自权利人的商标；本仓库使用这些名称仅用于描述互操作场景，**不表示**官方背书或隶属关系。
- **第三方平台与合规**：本工具可与第三方网站、API、即时通讯服务交互。你须**自行遵守**相关服务条款、机器人/自动化政策、速率限制、出口管制及适用法域下的**数据保护**（例如处理他人推文或个人信息时的合法性基础、告知与同意义务）。开源与 MIT **不构成**对任何第三方权利的许可。
- **依赖库**：`requirements.txt` 等所列依赖各有其许可证（多为 BSD/MIT 等宽松许可）；若你发行衍生作品或闭源打包，请自行核对传递依赖（可用 `pip install pip-licenses && pip-licenses` 等工具生成清单）。
- **安全披露**：见 **[SECURITY.md](SECURITY.md)**。参与贡献、许可约定与行为准则见 **[CONTRIBUTING.md](CONTRIBUTING.md)**、**[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)**。
- **版权声明**：`LICENSE` 中版权年份与署名为占位写法；若由你或单一实体维护，可在开源前改为 **`Copyright (c) 2026 <你的姓名或组织>`**（整份 MIT 文本只需这一处一致即可）。

若你计划**同时**维护「社区开源版」与「闭源商业版」，须在合并社区 PR 前明确版权策略（例如仅合并已签署 **CLA** 的贡献，或确保商业版代码与社区版分叉后不再混用未授权第三方代码），必要时咨询知识产权律师。

---

## 环境要求

- **Python**：**最低支持 3.10**；在 macOS（尤其 Apple Silicon）上安装依赖时**推荐 3.11+**（PyObjC 等预编译 wheel 更全）。若 `pip install` 仍尝试源码编译并报错，可换用 [python.org](https://www.python.org/downloads/) 的安装包再建 venv，**不建议**以 Xcode 自带的旧版 Python（如 3.9）作为主开发环境。

## 敏感信息与开源

以下内容**切勿**提交到公开仓库；历史上若已提交，请在对应平台**立即轮换密钥**。

| 类型 | 说明 |
|------|------|
| **`.env`** | **应用不读取**。LLM、Telegram、上报地址、监听端口等在 **Web「设置」「定时任务」**保存后写入 **`data/x-agent-settings.db`**。`.env` 仅供你本地给其它脚本注入变量时使用；勿提交真实 `.env`。 |
| **SQLite** | `data/*.db`、根目录 `*.db` 可能含推文内容与**已保存的集成密钥**，默认忽略；开源前确认无数据库文件被 `git add -f`。 |
| **私有网关 URL** | 可只在 **设置页**保存；若写在 `.env` 则勿提交。 |
| **Telegram** | Token / Chat ID 可在 **设置页**保存；勿提交含明文的设置库或 `.env`。 |

日常只需在浏览器打开 **`/settings`** 与 **`/schedule`** 完成配置即可。

## 1）一键安装依赖（推荐）

在仓库根目录：

- **macOS / Linux**：在终端执行  
  `chmod +x install.sh`（仅需第一次）  
  `./install.sh`  
  若 **macOS** 上安装 PyObjC 时编译失败，可再试：  
  `ONLY_BINARY=1 ./install.sh`
- **Windows**：双击 **`install.bat`**，或在「命令提示符」里先 `cd` 到仓库根目录再输入 `install.bat`。

脚本会自动创建 **`.venv`**、升级 **pip**，并安装依赖（Windows 使用不含 PyObjC 的 **`requirements-windows.txt`**，以便在本机跑网页服务；与 macOS 完整依赖的差异见该文件顶部说明）。

完成后用 **`./start.sh`**（Mac）或 **`start.bat`**（Windows）启动服务。

## 1.1）手动初始化隔离环境（可选）

若你不想用脚本，也可自行执行：

```bash
cd /path/to/x-agent
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

Windows 下请将 `requirements.txt` 换成 **`requirements-windows.txt`**，否则安装会因 PyObjC 失败。

启动后浏览器打开 **`/settings`** 配置 LLM 与 Telegram；配置会写入本地设置库。

## 1.2）运行最小回归测试

```bash
cd /path/to/x-agent
.venv/bin/python -m unittest discover -s tests -v
```

## 2）启动服务（在仓库根目录）

推荐用 **`start.sh`**（内部使用 macOS **`caffeinate -i`**，在进程运行期间抑制因空闲导致的系统睡眠，便于长时间抓取）：

```bash
cd /path/to/x-agent
./start.sh
```

开发时若需要 Flask 自动重载 Python 代码，请显式传入 **`--reload`**，例如 `./start.sh --reload` 或 `start.bat --reload`（注意这不是浏览器自动刷新，页面仍需手动刷新一次）。不传参数则与直接运行 `python app.py` 相同，**不**开启重载。

**Windows**：在资源管理器中双击或在 `cmd` 中执行 **`start.bat`**（使用 `.venv\Scripts\python.exe`，若未建 venv 则回退到 `python`）；可通过环境变量 **`PYTHON`** 指定解释器路径。Windows 无 macOS 的 `caffeinate`，长时间跑任务请在系统「电源与睡眠」里自行调整。

或直接：

```bash
cd /path/to/x-agent
.venv/bin/python app.py
```

Windows：

```bat
cd \path\to\x-agent
.venv\Scripts\python.exe app.py
```

如果你直接运行 `python app.py`，默认**不开**热更新；需要时可追加 **`--reload`**：

```bash
.venv/bin/python app.py --reload
```

启动后在浏览器打开 **`http://127.0.0.1:8787/`**（数据）与 **`http://127.0.0.1:8787/schedule`**（操作）等页面；顶部可互相导航。操作页支持 **「立即执行一次」**（`POST /run-sequence/now`，与 `run-sequence` 同参）；若定时任务在跑，成功后会将**下次自动执行**从当前时刻起推迟一个完整间隔。状态接口会返回 **`lastRunSequenceAt`**、**`nextScheduledRunAt`**。

### 定时执行 `run-sequence`（默认每 15 分钟）

服务起来后调用 **`POST /schedule/run-sequence/start`** 启动后台线程；默认**首轮在间隔之后**执行，传 **`immediateFirstRun: true`** 则**首轮立即执行**。也可用网页 **`/schedule`** 操作；**执行间隔、HTTP 监听端口**等持久化参数在 **`/schedule`** 页底展开保存（写入设置库）。

```bash
curl -X POST http://127.0.0.1:8787/schedule/run-sequence/start -H "Content-Type: application/json" -d '{}'
# 自定义间隔（秒）、首轮立即执行、run-sequence 参数示例：
curl -X POST http://127.0.0.1:8787/schedule/run-sequence/start -H "Content-Type: application/json" \
  -d '{"intervalSec":900,"immediateFirstRun":true,"scrollLines":100}'
curl http://127.0.0.1:8787/schedule/run-sequence/status
curl -X POST http://127.0.0.1:8787/schedule/run-sequence/stop
```

## 3）一键执行完整流程（按需求 1~5）

```bash
curl -X POST http://localhost:8787/run-sequence
# 带参数（示例：5 轮、每轮向下滚 200 行）
curl -X POST http://localhost:8787/run-sequence -H "Content-Type: application/json" \
  -d '{"rounds":5,"scrollLines":200,"scrollMode":"plugin","scrollTickPx":72}'
```

流程包括：

- 严格模式关闭 `https://x.com/home` 标签
- 打开全新 Chrome 到 `https://x.com/home`
- 每轮：触发抓取并等待成功 → 滚动：默认 **本机 Quartz 滚轮**（`scrollMode: server`）；若传 **`scrollMode: plugin`** 则由 **Chrome 扩展** 在页面内 DOM 滚动（需扩展轮询 `/trigger-task`）
- 默认重复 **10** 轮；滚轮行数、轮次、超时、打开后等待等见下方 JSON 字段

可选 JSON 字段（均有默认值）：`uploadEndpoint`、`rounds`、`scrollLines`、`lineDelta`、`tickSleepSec`、`afterOpenDelaySec`、`closeTaskTimeoutSec`、`captureTaskTimeoutSec`、**`scrollMode`**（`server` \| `plugin`）、**`scrollTickPx`**（插件每「行」像素，默认 72）。响应里会回显 `config`。

服务监听端口在 **`/schedule`** 页保存的 **`http_listen_port`** 中配置（默认 `8787`）；修改后需重启进程生效。

## 4）单独触发任务

- 触发关闭标签：

```bash
curl -X POST http://localhost:8787/trigger-close-tabs -H "Content-Type: application/json" -d '{"mode":"strict_url","strictUrl":"https://x.com/home"}'
```

- 触发抓取：

```bash
curl -X POST http://localhost:8787/trigger-capture -H "Content-Type: application/json" -d '{}'
```

---

更多关于 Python 服务职责划分、模块目录与测试策略，见 **[README_PY.md](README_PY.md)**。
