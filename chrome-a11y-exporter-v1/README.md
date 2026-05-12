# X-Agent Chrome Plugin for v1

这个目录是一份单独的 v1 插件实现，目标服务端是仓库根目录下的 Flask `app.py`。

它遵循 v1 的接口约定：

- 上传：`/upload`
- HTTP 轮询：`/trigger-task`
- 结果回传：`/task-result`
- WebSocket：`/ws/agent`

和当前 v2 插件的差异：

- 不走 `/api/collection/upload` 和 `/api/tasks`
- 不依赖 v2 的 `/api/agent/tasks/next`
- 不把一次 capture 扩展成 v2 那种多轮采集编排
- HTTP 轮询会解析 v1 返回的 `shouldCapture` / `shouldCloseTabs` / `shouldScroll` 布尔协议

## 默认地址

默认上传地址是：`http://127.0.0.1:8787/upload`

插件会从这个地址自动派生出：

- `http://127.0.0.1:8787/trigger-task`
- `http://127.0.0.1:8787/task-result`
- `ws://127.0.0.1:8787/ws/agent`

## 加载方式

1. 打开 `chrome://extensions/`
2. 开启开发者模式
3. 点击“加载已解压的扩展程序”
4. 选择 `chrome-a11y-exporter-v1/`

## 行为说明

- 弹窗里的“确认无误后上传一次”只会执行一次抓取并上传，符合 v1 的单任务 capture 语义。
- 服务端如果通过 WebSocket 直接推任务，插件会立即执行。
- 如果 WebSocket 断开，插件会继续通过 `/trigger-task` 做 HTTP 轮询兜底。
