const endpointInput = document.getElementById("endpoint");
const saveButton = document.getElementById("save");
const openSidePanelButton = document.getElementById("openSidePanel");
const pollNowButton = document.getElementById("pollNow");
const previewButton = document.getElementById("preview");
const captureButton = document.getElementById("capture");
const statusEl = document.getElementById("status");
const previewContentEl = document.getElementById("previewContent");
const testScrollButton = document.getElementById("testScroll");
const testScrollLinesInput = document.getElementById("testScrollLines");
const testScrollTickInput = document.getElementById("testScrollTick");
const endpointHintEl = document.getElementById("endpointHint");
const wsStatusEl = document.getElementById("wsStatus");
const receivedCommandsEl = document.getElementById("receivedCommands");
const serverEventsEl = document.getElementById("serverEvents");
const RECEIVED_TASK_LOG_KEY = "receivedTaskLog";
const AGENT_EVENT_LOG_KEY = "agentEventLog";
const WS_STATUS_KEY = "wsStatus";

function normalizeEndpoint(raw) {
  const value = (raw || "").trim();
  if (!value) {
    throw new Error("请输入服务端地址。");
  }
  const parsed = new URL(value);
  return parsed.toString();
}

function deriveTaskEndpoint(endpoint) {
  const parsed = new URL(endpoint);
  parsed.pathname = "/trigger-task";
  parsed.search = "";
  parsed.hash = "";
  return parsed.toString();
}

function deriveTaskResultEndpoint(endpoint) {
  const parsed = new URL(endpoint);
  parsed.pathname = "/task-result";
  parsed.search = "";
  parsed.hash = "";
  return parsed.toString();
}

function deriveWsEndpoint(endpoint) {
  const parsed = new URL(endpoint);
  parsed.protocol = parsed.protocol === "https:" ? "wss:" : "ws:";
  parsed.pathname = "/ws/agent";
  parsed.search = "";
  parsed.hash = "";
  return parsed.toString();
}

function updateEndpointHint(endpoint) {
  try {
    const normalized = normalizeEndpoint(endpoint);
    endpointHintEl.textContent = [
      `旧任务轮询: ${deriveTaskEndpoint(normalized)}`,
      `旧结果回传: ${deriveTaskResultEndpoint(normalized)}`,
      `可选 WebSocket: ${deriveWsEndpoint(normalized)}`,
    ].join("\n");
  } catch (_error) {
    endpointHintEl.textContent =
      "请输入完整的 v1 上传地址，例如 http://127.0.0.1:8787/upload";
  }
}

init().catch(showError);

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName !== "local") return;
  if (changes[RECEIVED_TASK_LOG_KEY]) {
    renderReceivedCommands(changes[RECEIVED_TASK_LOG_KEY].newValue || []);
  }
  if (changes[AGENT_EVENT_LOG_KEY]) {
    renderServerEvents(changes[AGENT_EVENT_LOG_KEY].newValue || []);
  }
  if (changes[WS_STATUS_KEY]) {
    renderWsStatus(changes[WS_STATUS_KEY].newValue || {});
  }
});

endpointInput.addEventListener("input", () => {
  updateEndpointHint(endpointInput.value);
});

saveButton.addEventListener("click", async () => {
  try {
    const endpoint = normalizeEndpoint(endpointInput.value);
    const taskEndpoint = deriveTaskEndpoint(endpoint);
    const taskResultEndpoint = deriveTaskResultEndpoint(endpoint);
    await chrome.storage.local.set({
      endpoint,
      taskEndpoint,
      taskResultEndpoint,
    });
    endpointInput.value = endpoint;
    updateEndpointHint(endpoint);
    showStatus(
      `已保存 v1 服务端地址: ${endpoint}\n轮询: ${taskEndpoint}\n回传: ${taskResultEndpoint}`,
    );
  } catch (error) {
    showError(error);
  }
});

openSidePanelButton.addEventListener("click", async () => {
  try {
    if (!chrome.sidePanel || !chrome.sidePanel.open) {
      throw new Error("当前 Chrome 版本不支持 sidePanel API");
    }
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    const tabId = tabs?.[0]?.id;
    if (typeof tabId === "number") {
      await chrome.sidePanel.setOptions({
        tabId,
        path: "sidepanel.html",
        enabled: true,
      });
      await chrome.sidePanel.open({ tabId });
    } else {
      const win = await chrome.windows.getCurrent();
      await chrome.sidePanel.open({ windowId: win.id });
    }
    showStatus("侧边栏已打开，可查看 v1 收到的任务记录。");
  } catch (error) {
    try {
      await chrome.tabs.create({
        url: chrome.runtime.getURL("sidepanel.html"),
      });
      showStatus("当前环境无法直接打开侧边栏，已改为打开日志标签页。");
    } catch (_fallbackError) {
      showError(error);
    }
  }
});

pollNowButton.addEventListener("click", async () => {
  try {
    const response = await chrome.runtime.sendMessage({
      type: "FORCE_POLL_TASK",
    });
    if (!response?.ok) {
      throw new Error(response?.error || "轮询失败");
    }
    const action = response?.result?.action || "unknown";
    const taskId = response?.result?.taskId
      ? `\n任务: ${response.result.taskId}`
      : "";
    showStatus(`已执行 v1 轮询: ${action}${taskId}`);
  } catch (error) {
    showError(error);
  }
});

previewButton.addEventListener("click", async () => {
  try {
    const response = await chrome.runtime.sendMessage({
      type: "PREVIEW_PRIMARY_HTML",
    });
    if (!response?.ok) {
      throw new Error(response?.error || "未知错误");
    }
    previewContentEl.value = response.previewText || "";
    captureButton.disabled = false;
    showStatus(
      `预览成功\n标题: ${response.title}\nHTML 长度: ${response.primaryColumnLength}`,
    );
  } catch (error) {
    captureButton.disabled = true;
    previewContentEl.value = "";
    showError(error);
  }
});

testScrollButton.addEventListener("click", async () => {
  try {
    let lines = parseInt(testScrollLinesInput.value, 10);
    let tick = parseInt(testScrollTickInput.value, 10);
    if (Number.isNaN(lines) || lines < 1) lines = 20;
    if (lines > 500) lines = 500;
    if (Number.isNaN(tick) || tick < 1) tick = 72;
    if (tick > 400) tick = 400;
    const response = await chrome.runtime.sendMessage({
      type: "TEST_SCROLL",
      scrollLines: lines,
      scrollTickPx: tick,
    });
    if (!response?.ok) {
      throw new Error(response?.error || "未知错误");
    }
    showStatus(
      `滚动测试成功\n行数: ${lines} · 每行 ${tick}px\n页内返回: ${JSON.stringify(response.result || {})}`,
    );
  } catch (error) {
    showError(error);
  }
});

captureButton.addEventListener("click", async () => {
  try {
    const endpoint = normalizeEndpoint(endpointInput.value);
    const response = await chrome.runtime.sendMessage({
      type: "CAPTURE_AND_UPLOAD",
      endpoint,
    });
    if (!response?.ok) {
      throw new Error(response?.error || "未知错误");
    }
    showStatus(
      `单次上传完成\nHTML 长度: ${response.primaryColumnLength}\n解析: ${Number(response.uploadResult?.tweetsParsed || 0)}\n写入: ${Number(response.uploadResult?.tweetsInserted || 0)}`,
    );
  } catch (error) {
    showError(error);
  }
});

async function init() {
  const data = await chrome.storage.local.get([
    "endpoint",
    RECEIVED_TASK_LOG_KEY,
    AGENT_EVENT_LOG_KEY,
    WS_STATUS_KEY,
  ]);
  const endpoint = data.endpoint || "http://127.0.0.1:8787/upload";
  endpointInput.value = endpoint;
  updateEndpointHint(endpoint);
  captureButton.disabled = true;
  previewContentEl.value = "";
  renderWsStatus(data[WS_STATUS_KEY] || {});
  renderReceivedCommands(data[RECEIVED_TASK_LOG_KEY] || []);
  renderServerEvents(data[AGENT_EVENT_LOG_KEY] || []);
}

function renderWsStatus(status) {
  if (!wsStatusEl) return;
  if (!status || typeof status !== "object" || !status.state) {
    wsStatusEl.value = "暂无状态";
    return;
  }
  const lines = [];
  lines.push(`state=${String(status.state || "unknown")}`);
  if (status.url) lines.push(`url=${String(status.url)}`);
  if (status.attempt) lines.push(`attempt=${String(status.attempt)}`);
  if (status.reconnectDelayMs)
    lines.push(`reconnectDelayMs=${String(status.reconnectDelayMs)}`);
  if (status.closeCode) lines.push(`closeCode=${String(status.closeCode)}`);
  if (status.closeReason)
    lines.push(`closeReason=${String(status.closeReason)}`);
  if (status.lastError) lines.push(`lastError=${String(status.lastError)}`);
  if (status.updatedAt) lines.push(`updatedAt=${String(status.updatedAt)}`);
  wsStatusEl.value = lines.join("\n");
}

function renderReceivedCommands(items) {
  if (!receivedCommandsEl) return;
  if (!Array.isArray(items) || items.length === 0) {
    receivedCommandsEl.value = "暂无命令记录";
    return;
  }
  receivedCommandsEl.value = items
    .map((item, index) => {
      const details = [];
      if (item.summary?.uploadEndpoint)
        details.push(`upload=${item.summary.uploadEndpoint}`);
      if (typeof item.summary?.scrollLines === "number")
        details.push(`lines=${item.summary.scrollLines}`);
      if (typeof item.summary?.scrollTickPx === "number")
        details.push(`tick=${item.summary.scrollTickPx}`);
      return `${index + 1}. [${String(item.receivedAt || "")}] ${String(item.source || "unknown")} -> ${String(item.type || "unknown")} #${String(item.id || "")}${details.length ? ` (${details.join(", ")})` : ""}`;
    })
    .join("\n");
}

function renderServerEvents(items) {
  if (!serverEventsEl) return;
  if (!Array.isArray(items) || items.length === 0) {
    serverEventsEl.value = "暂无通信日志";
    return;
  }
  serverEventsEl.value = items
    .map((item, index) => {
      const payload =
        item?.payload && typeof item.payload === "object"
          ? JSON.stringify(item.payload)
          : "{}";
      return `${index + 1}. [${String(item.at || "")}] ${String(item.source || "unknown")} -> ${String(item.type || "unknown")} ${payload}`;
    })
    .join("\n");
}

function showStatus(message) {
  statusEl.textContent = String(message || "");
}

function showError(error) {
  const message = error instanceof Error ? error.message : String(error);
  statusEl.textContent = `错误: ${message}`;
}
