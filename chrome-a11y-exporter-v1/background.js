const DEFAULT_UPLOAD_ENDPOINT = "http://127.0.0.1:8787/upload";
const DEFAULT_TASK_ENDPOINT = "http://127.0.0.1:8787/trigger-task";
const DEFAULT_TASK_RESULT_ENDPOINT = "http://127.0.0.1:8787/task-result";
const TARGET_ROUTE_PREFIX = "https://x.com/home";
const AGENT_WS_PATH = "/ws/agent";
const CHUNK_SIZE = 500_000;
const POLL_ALARM_NAME = "poll-trigger-task-v1";
const POLL_INTERVAL_MINUTES = 1;
const RECEIVED_TASK_LOG_KEY = "receivedTaskLog";
const RECEIVED_TASK_LOG_LIMIT = 30;
const AGENT_EVENT_LOG_KEY = "agentEventLog";
const AGENT_EVENT_LOG_LIMIT = 60;
const WS_STATUS_KEY = "wsStatus";
const WS_HEARTBEAT_INTERVAL_MS = 3_000;
const WS_RECONNECT_MIN_MS = 1_000;
const WS_RECONNECT_MAX_MS = 10_000;
const HUMAN_SCROLL_WAIT_MIN_MS = 2_000;
const HUMAN_SCROLL_WAIT_MAX_MS = 9_000;

let agentSocket = null;
let wsHeartbeatTimer = null;
let wsReconnectTimer = null;
let wsReconnectAttempt = 0;
let isPollingTask = false;

function normalizeLoopbackUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.hostname === "localhost") {
      parsed.hostname = "127.0.0.1";
    }
    return parsed.toString();
  } catch (_error) {
    return rawUrl;
  }
}

function deriveTaskEndpoint(endpoint) {
  try {
    const parsed = new URL(endpoint || DEFAULT_UPLOAD_ENDPOINT);
    parsed.pathname = "/trigger-task";
    parsed.search = "";
    parsed.hash = "";
    return parsed.toString();
  } catch (_error) {
    return DEFAULT_TASK_ENDPOINT;
  }
}

function deriveTaskResultEndpoint(endpoint) {
  try {
    const parsed = new URL(endpoint || DEFAULT_UPLOAD_ENDPOINT);
    parsed.pathname = "/task-result";
    parsed.search = "";
    parsed.hash = "";
    return parsed.toString();
  } catch (_error) {
    return DEFAULT_TASK_RESULT_ENDPOINT;
  }
}

function deriveAgentWsUrl(endpoint) {
  const parsed = new URL(endpoint || DEFAULT_UPLOAD_ENDPOINT);
  parsed.protocol = parsed.protocol === "https:" ? "wss:" : "ws:";
  parsed.pathname = AGENT_WS_PATH;
  parsed.search = "";
  parsed.hash = "";
  return parsed.toString();
}

async function getStoredServerConfig() {
  const data = await chrome.storage.local.get([
    "endpoint",
    "taskEndpoint",
    "taskResultEndpoint",
  ]);
  const endpoint = normalizeLoopbackUrl(
    data.endpoint || DEFAULT_UPLOAD_ENDPOINT,
  );
  const taskEndpoint = normalizeLoopbackUrl(
    data.taskEndpoint || deriveTaskEndpoint(endpoint),
  );
  const taskResultEndpoint = normalizeLoopbackUrl(
    data.taskResultEndpoint || deriveTaskResultEndpoint(endpoint),
  );
  if (
    endpoint !== data.endpoint ||
    taskEndpoint !== data.taskEndpoint ||
    taskResultEndpoint !== data.taskResultEndpoint
  ) {
    chrome.storage.local
      .set({ endpoint, taskEndpoint, taskResultEndpoint })
      .catch(() => {});
  }
  return { endpoint, taskEndpoint, taskResultEndpoint };
}

function ensureTaskPollAlarm() {
  try {
    chrome.alarms.create(POLL_ALARM_NAME, {
      periodInMinutes: POLL_INTERVAL_MINUTES,
    });
  } catch (error) {
    console.warn("[x-agent-v1] create alarm failed", error);
  }
}

function bootBackground() {
  ensureTaskPollAlarm();
  connectAgentWebSocket().catch((error) => {
    console.warn("[x-agent-v1] websocket bootstrap failed", error);
  });
  pollAndDispatchTask().catch((error) => {
    console.warn("[x-agent-v1] initial poll failed", error);
  });
}

chrome.runtime.onInstalled.addListener(async () => {
  await chrome.storage.local.set({
    endpoint: DEFAULT_UPLOAD_ENDPOINT,
    taskEndpoint: DEFAULT_TASK_ENDPOINT,
    taskResultEndpoint: DEFAULT_TASK_RESULT_ENDPOINT,
  });
  bootBackground();
});

chrome.runtime.onStartup.addListener(() => {
  bootBackground();
});

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName !== "local") return;
  if (!changes.endpoint && !changes.taskEndpoint && !changes.taskResultEndpoint)
    return;
  reconnectAgentWebSocket();
});

bootBackground();

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm?.name !== POLL_ALARM_NAME) return;
  pollAndDispatchTask().catch((error) => {
    console.warn("[x-agent-v1] poll failed", error);
  });
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type === "PREVIEW_PRIMARY_HTML") {
    previewPrimaryHtml()
      .then((result) => sendResponse({ ok: true, ...result }))
      .catch((error) => {
        sendResponse({
          ok: false,
          error: error instanceof Error ? error.message : String(error),
        });
      });
    return true;
  }

  if (message?.type === "CAPTURE_AND_UPLOAD") {
    captureAndUpload(message.endpoint)
      .then((result) => sendResponse({ ok: true, ...result }))
      .catch((error) => {
        sendResponse({
          ok: false,
          error: error instanceof Error ? error.message : String(error),
        });
      });
    return true;
  }

  if (message?.type === "TEST_SCROLL") {
    const lines = Number(message.scrollLines) || 20;
    const tick = Number(message.scrollTickPx) || 72;
    scrollInTargetTab(lines, tick)
      .then((result) => sendResponse({ ok: true, result }))
      .catch((error) => {
        sendResponse({
          ok: false,
          error: error instanceof Error ? error.message : String(error),
        });
      });
    return true;
  }

  if (message?.type === "FORCE_POLL_TASK") {
    pollAndDispatchTask()
      .then((result) => sendResponse({ ok: true, result }))
      .catch((error) => {
        sendResponse({
          ok: false,
          error: error instanceof Error ? error.message : String(error),
        });
      });
    return true;
  }

  return undefined;
});

async function scrollPrimaryColumnFragment(lines, tickPx) {
  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function getPrimaryColumnScrollContainer(root) {
    let chosen = root;
    let foundScrollable = false;
    let el = root;
    for (let depth = 0; depth < 16 && el; depth += 1) {
      const st = window.getComputedStyle(el);
      const oy = st.overflowY;
      if (
        (oy === "auto" || oy === "scroll" || oy === "overlay") &&
        el.scrollHeight > el.clientHeight + 24
      ) {
        chosen = el;
        foundScrollable = true;
        break;
      }
      el = el.parentElement;
    }
    return foundScrollable
      ? chosen
      : document.scrollingElement || document.documentElement || root;
  }

  function getPrimaryColumnSnapshot(root, scroller) {
    const articles = Array.from(root.querySelectorAll("article"));
    const lastArticle = articles.at(-1) || null;
    const lastStatusLink = lastArticle?.querySelector('a[href*="/status/"]');
    const lastText = (lastArticle?.innerText || "").trim().slice(-280);
    return {
      articleCount: articles.length,
      scrollHeight: scroller.scrollHeight,
      scrollTop: scroller.scrollTop,
      lastKey: `${lastStatusLink?.getAttribute("href") || ""}|${lastText}`,
    };
  }

  function hasPrimaryColumnSnapshotChanged(before, after) {
    return (
      after.articleCount !== before.articleCount ||
      after.scrollHeight !== before.scrollHeight ||
      after.lastKey !== before.lastKey
    );
  }

  const n = Math.max(0, Math.floor(Number(lines)) || 0);
  const px = Math.max(1, Math.floor(Number(tickPx)) || 72);
  const maxWaitMs = 8000;
  const stableWindowMs = 700;
  const pollMs = 120;
  const stepPauseMs = 24;
  const root = document.querySelector('[data-testid="primaryColumn"]');
  if (!root) {
    throw new Error("未找到 [data-testid=primaryColumn]");
  }
  const chosen = getPrimaryColumnScrollContainer(root);
  const before = getPrimaryColumnSnapshot(root, chosen);

  for (let i = 0; i < n; i += 1) {
    chosen.scrollBy({ top: px, left: 0, behavior: "instant" });
    await sleep(stepPauseMs);
  }

  let current = before;
  let sawNewContent = false;
  const deadline = Date.now() + maxWaitMs;
  while (Date.now() < deadline) {
    await sleep(pollMs);
    current = getPrimaryColumnSnapshot(root, chosen);
    if (hasPrimaryColumnSnapshotChanged(before, current)) {
      sawNewContent = true;
      break;
    }
  }

  if (sawNewContent) {
    let stableSince = Date.now();
    let previous = current;
    while (Date.now() < deadline) {
      await sleep(pollMs);
      current = getPrimaryColumnSnapshot(root, chosen);
      if (hasPrimaryColumnSnapshotChanged(previous, current)) {
        previous = current;
        stableSince = Date.now();
        continue;
      }
      if (Date.now() - stableSince >= stableWindowMs) {
        break;
      }
    }
  }

  return {
    scrolledLines: n,
    tickPx: px,
    loadedNewContent: sawNewContent,
    articleCountBefore: before.articleCount,
    articleCountAfter: current.articleCount,
    scrollHeightBefore: before.scrollHeight,
    scrollHeightAfter: current.scrollHeight,
  };
}

async function scrollInTargetTab(scrollLines, scrollTickPx) {
  const tab = await getTargetTab();
  if (!tab.id) {
    throw new Error("无有效标签页");
  }
  return scrollInTab(tab.id, scrollLines, scrollTickPx);
}

async function scrollInTab(tabId, scrollLines, scrollTickPx) {
  await waitForTabLoadComplete(tabId, 30_000);
  const lines = Math.max(0, Math.floor(Number(scrollLines)) || 0);
  const tick = Math.max(1, Math.floor(Number(scrollTickPx)) || 72);
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId },
    func: scrollPrimaryColumnFragment,
    args: [lines, tick],
  });
  return result;
}

async function switchSourceTabInTab(
  tabId,
  selector,
  expectListChange,
  timeoutMs,
) {
  await waitForTabLoadComplete(tabId, 30_000);
  const targetSelector = String(selector || "").trim();
  if (!targetSelector) {
    throw new Error("switch_source_tab 缺少 selector");
  }
  const waitTimeout = Math.max(1_000, Math.floor(Number(timeoutMs)) || 12_000);
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId },
    func: async (sel, expectChanged, ms) => {
      function sleep(delayMs) {
        return new Promise((resolve) => setTimeout(resolve, delayMs));
      }

      function listSnapshot() {
        const root = document.querySelector('[data-testid="primaryColumn"]');
        if (!root) {
          return { articleCount: 0, firstKey: "", lastKey: "" };
        }
        const articles = Array.from(root.querySelectorAll("article"));
        const keyOf = (article) => {
          if (!article) return "";
          const link =
            article
              .querySelector('a[href*="/status/"]')
              ?.getAttribute("href") || "";
          const txt = (article.innerText || "").trim().slice(0, 140);
          return `${link}|${txt}`;
        };
        return {
          articleCount: articles.length,
          firstKey: keyOf(articles[0]),
          lastKey: keyOf(articles.at(-1)),
        };
      }

      function isChanged(before, after) {
        return (
          before.articleCount !== after.articleCount ||
          before.firstKey !== after.firstKey ||
          before.lastKey !== after.lastKey
        );
      }

      const deadline = Date.now() + Math.max(1_000, ms);

      // 先等到主列出现推文（页面数据就绪），再判断 tab 上的 svg，避免 DOM 未稳定时误判
      while (Date.now() < deadline) {
        const snap = listSnapshot();
        if (snap.articleCount > 0) {
          break;
        }
        await sleep(120);
      }
      if (listSnapshot().articleCount === 0) {
        throw new Error(`页面推文列表未加载完成: ${sel}`);
      }

      const target = document.querySelector(sel);
      if (!target) {
        throw new Error(`未找到数据来源 tab: ${sel}`);
      }

      // X 首页 tab：激活项内会带 svg（勾选/指示），未激活则无；已激活则无需再点
      const before = listSnapshot();
      console.log("---target svg", target.querySelector("svg"));
      if (target.querySelector("svg")) {
        return {
          selector: sel,
          expectListChange: Boolean(expectChanged),
          listChanged: false,
          skippedAlreadyActive: true,
          articleCountBefore: before.articleCount,
          articleCountAfter: before.articleCount,
        };
      }

      target.click();

      let after = before;
      while (Date.now() < deadline) {
        await sleep(120);
        after = listSnapshot();
        const changed = isChanged(before, after);
        if (expectChanged && changed) {
          return {
            selector: sel,
            expectListChange: Boolean(expectChanged),
            listChanged: changed,
            articleCountBefore: before.articleCount,
            articleCountAfter: after.articleCount,
          };
        }
        if (!expectChanged && after.articleCount > 0) {
          return {
            selector: sel,
            expectListChange: Boolean(expectChanged),
            listChanged: changed,
            articleCountBefore: before.articleCount,
            articleCountAfter: after.articleCount,
          };
        }
      }

      if (!expectChanged) {
        throw new Error(`切换数据来源后列表未加载完成: ${sel}`);
      }
      throw new Error(`切换数据来源后列表未变化: ${sel}`);
    },
    args: [targetSelector, Boolean(expectListChange), waitTimeout],
  });
  return result;
}

async function switchSourceTabInTargetTab(
  selector,
  expectListChange,
  timeoutMs,
) {
  const tab = await getTargetTab();
  if (!tab.id) {
    throw new Error("无有效标签页");
  }
  return switchSourceTabInTab(tab.id, selector, expectListChange, timeoutMs);
}

async function captureAndUpload(endpointOverride) {
  const endpoint = endpointOverride || (await getStoredEndpoint());
  const extraction = await extractFromActiveTab();
  const primaryColumnHtml = extraction.primaryColumnHtml;
  const uploadResult = await uploadToServer({
    endpoint,
    metadata: {
      title: extraction.title,
      url: extraction.url,
      timestamp: new Date().toISOString(),
    },
    primaryColumnHtml,
  });
  return {
    endpoint,
    title: extraction.title,
    url: extraction.url,
    primaryColumnLength: primaryColumnHtml.length,
    uploadResult,
  };
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function randomIntBetween(minInclusive, maxInclusive) {
  const min = Math.max(0, Math.floor(Number(minInclusive)) || 0);
  const max = Math.max(min, Math.floor(Number(maxInclusive)) || min);
  return min + Math.floor(Math.random() * (max - min + 1));
}

function stopHeartbeat() {
  if (wsHeartbeatTimer) {
    clearInterval(wsHeartbeatTimer);
    wsHeartbeatTimer = null;
  }
}

function startHeartbeat() {
  stopHeartbeat();
  wsHeartbeatTimer = setInterval(() => {
    if (!agentSocket || agentSocket.readyState !== WebSocket.OPEN) return;
    try {
      agentSocket.send(
        JSON.stringify({ type: "heartbeat", sentAt: new Date().toISOString() }),
      );
    } catch (_error) {}
  }, WS_HEARTBEAT_INTERVAL_MS);
}

function clearReconnectTimer() {
  if (wsReconnectTimer) {
    clearTimeout(wsReconnectTimer);
    wsReconnectTimer = null;
  }
}

function scheduleReconnect() {
  if (wsReconnectTimer) return;
  const delay = Math.min(
    WS_RECONNECT_MAX_MS,
    WS_RECONNECT_MIN_MS * Math.max(1, 2 ** wsReconnectAttempt),
  );
  recordAgentEvent(
    "ws-reconnect-scheduled",
    { delayMs: delay, attempt: wsReconnectAttempt + 1 },
    "ws",
  ).catch(() => {});
  setWsStatus({ state: "reconnecting", reconnectDelayMs: delay }).catch(
    () => {},
  );
  wsReconnectTimer = setTimeout(() => {
    wsReconnectTimer = null;
    connectAgentWebSocket().catch(() => {});
  }, delay);
  wsReconnectAttempt += 1;
}

function reconnectAgentWebSocket() {
  clearReconnectTimer();
  stopHeartbeat();
  if (agentSocket) {
    try {
      agentSocket.close();
    } catch (_error) {}
  }
  agentSocket = null;
  wsReconnectAttempt = 0;
  connectAgentWebSocket().catch(() => {});
}

async function sendTaskResult(payload) {
  if (!payload?.taskId) return;
  if (agentSocket && agentSocket.readyState === WebSocket.OPEN) {
    agentSocket.send(JSON.stringify({ type: "task_result", ...payload }));
    return;
  }
  await reportTaskResultByHttp(payload);
}

async function recordReceivedTask(task, source) {
  if (!task || !task.id) return;
  const entry = {
    id: String(task.id),
    type: String(task.type || "unknown"),
    source: String(source || "unknown"),
    receivedAt: new Date().toISOString(),
    summary: {
      uploadEndpoint: String(task.uploadEndpoint || ""),
      scrollLines:
        typeof task.scrollLines === "number" ? task.scrollLines : undefined,
      scrollTickPx:
        typeof task.scrollTickPx === "number" ? task.scrollTickPx : undefined,
    },
  };
  const data = await chrome.storage.local.get([RECEIVED_TASK_LOG_KEY]);
  const current = Array.isArray(data[RECEIVED_TASK_LOG_KEY])
    ? data[RECEIVED_TASK_LOG_KEY]
    : [];
  const next = [entry, ...current].slice(0, RECEIVED_TASK_LOG_LIMIT);
  await chrome.storage.local.set({ [RECEIVED_TASK_LOG_KEY]: next });
}

async function recordAgentEvent(eventType, payload = {}, source = "plugin") {
  const entry = {
    type: String(eventType || "unknown"),
    source: String(source || "plugin"),
    at: new Date().toISOString(),
    payload:
      payload && typeof payload === "object"
        ? JSON.parse(JSON.stringify(payload))
        : {},
  };
  const data = await chrome.storage.local.get([AGENT_EVENT_LOG_KEY]);
  const current = Array.isArray(data[AGENT_EVENT_LOG_KEY])
    ? data[AGENT_EVENT_LOG_KEY]
    : [];
  const next = [entry, ...current].slice(0, AGENT_EVENT_LOG_LIMIT);
  await chrome.storage.local.set({ [AGENT_EVENT_LOG_KEY]: next });
}

async function setWsStatus(nextPatch) {
  const data = await chrome.storage.local.get([WS_STATUS_KEY]);
  const current =
    data[WS_STATUS_KEY] && typeof data[WS_STATUS_KEY] === "object"
      ? data[WS_STATUS_KEY]
      : {};
  const next = {
    ...current,
    ...nextPatch,
    updatedAt: new Date().toISOString(),
  };
  await chrome.storage.local.set({ [WS_STATUS_KEY]: next });
}

function normalizeLegacyTaskResponse(data, fallbackUploadEndpoint) {
  if (data?.task?.id && data?.task?.type) {
    return data.task;
  }
  if (!data || typeof data !== "object") {
    return null;
  }
  if (data.shouldCloseTabs && data.id) {
    return {
      id: data.id,
      type: "close_tabs",
      closeRule: data.closeRule || {},
    };
  }
  if (data.shouldCapture && data.id) {
    return {
      id: data.id,
      type: "capture",
      uploadEndpoint: data.uploadEndpoint || fallbackUploadEndpoint,
    };
  }
  if (data.shouldScroll && data.id) {
    return {
      id: data.id,
      type: "scroll",
      scrollLines: Number(data.scrollLines || 0),
      scrollTickPx: Number(data.scrollTickPx || 72),
    };
  }
  if (data.shouldSwitchSourceTab && data.id) {
    return {
      id: data.id,
      type: "switch_source_tab",
      selector: String(data.selector || ""),
      sourceIndex: Number(data.sourceIndex || 0),
      expectListChange: Boolean(data.expectListChange),
      timeoutMs: Number(data.timeoutMs || 12_000),
    };
  }
  return null;
}

async function pollAndDispatchTask() {
  if (isPollingTask) {
    return { action: "skipped-busy" };
  }
  isPollingTask = true;
  try {
    const { endpoint, taskEndpoint } = await getStoredServerConfig();
    const response = await fetch(taskEndpoint, { method: "GET" });
    if (!response.ok) {
      await recordAgentEvent(
        "http-task-failed",
        { status: response.status, endpoint: taskEndpoint },
        "http",
      );
      return { action: "http-error", status: response.status };
    }
    const data = await response.json();
    const task = normalizeLegacyTaskResponse(data, endpoint);
    if (!task) {
      await recordAgentEvent(
        "http-no-task",
        { endpoint: taskEndpoint },
        "http",
      );
      return { action: "http-no-task" };
    }
    await recordReceivedTask(task, "http-pull");
    await recordAgentEvent(
      "task",
      { id: String(task.id || ""), taskType: String(task.type || "") },
      "http",
    );
    await executeTask(task);
    return { action: "http-task", taskId: String(task.id || "") };
  } finally {
    isPollingTask = false;
  }
}

async function executeTask(task) {
  if (!task?.id || !task?.type) return;
  if (task.type === "close_tabs") {
    try {
      await closeTabsByRule(task.closeRule || {});
      await sendTaskResult({
        taskId: task.id,
        ok: true,
        taskType: "close_tabs",
        detail: "tabs_closed",
      });
    } catch (error) {
      await sendTaskResult({
        taskId: task.id,
        ok: false,
        taskType: "close_tabs",
        detail: error instanceof Error ? error.message : String(error),
      });
    }
    return;
  }

  if (task.type === "capture") {
    try {
      await recordAgentEvent("capture-start", { taskId: task.id }, "plugin");
      const captureResult = await captureAndUpload(
        task.uploadEndpoint || undefined,
      );
      await recordAgentEvent(
        "capture-success",
        {
          taskId: task.id,
          tweetsParsed: Number(captureResult?.uploadResult?.tweetsParsed || 0),
          tweetsInserted: Number(
            captureResult?.uploadResult?.tweetsInserted || 0,
          ),
        },
        "plugin",
      );
      await sendTaskResult({
        taskId: task.id,
        ok: true,
        taskType: "capture",
        detail: "capture_uploaded",
        payload: {
          primaryColumnLength: Number(captureResult?.primaryColumnLength || 0),
          tweetsParsed: Number(captureResult?.uploadResult?.tweetsParsed || 0),
          tweetsInserted: Number(
            captureResult?.uploadResult?.tweetsInserted || 0,
          ),
        },
      });
    } catch (error) {
      await sendTaskResult({
        taskId: task.id,
        ok: false,
        taskType: "capture",
        detail: error instanceof Error ? error.message : String(error),
      });
    }
    return;
  }

  if (task.type === "scroll") {
    try {
      const waitMs = randomIntBetween(
        HUMAN_SCROLL_WAIT_MIN_MS,
        HUMAN_SCROLL_WAIT_MAX_MS,
      );
      await recordAgentEvent(
        "scroll-wait-before-execute",
        {
          taskId: task.id,
          waitMs,
          scrollLines: Number(task.scrollLines || 0),
          scrollTickPx: Number(task.scrollTickPx || 72),
        },
        "plugin",
      );
      await sleep(waitMs);
      await scrollInTargetTab(task.scrollLines, task.scrollTickPx);
      await sendTaskResult({
        taskId: task.id,
        ok: true,
        taskType: "scroll",
        detail: `scrolled_plugin_after_wait_${waitMs}ms`,
      });
    } catch (error) {
      await sendTaskResult({
        taskId: task.id,
        ok: false,
        taskType: "scroll",
        detail: error instanceof Error ? error.message : String(error),
      });
    }
    return;
  }

  if (task.type === "switch_source_tab") {
    try {
      const result = await switchSourceTabInTargetTab(
        task.selector,
        Boolean(task.expectListChange),
        Number(task.timeoutMs || 12_000),
      );
      await sendTaskResult({
        taskId: task.id,
        ok: true,
        taskType: "switch_source_tab",
        detail: "source_tab_switched",
        payload: result,
      });
    } catch (error) {
      await sendTaskResult({
        taskId: task.id,
        ok: false,
        taskType: "switch_source_tab",
        detail: error instanceof Error ? error.message : String(error),
      });
    }
  }
}

async function handleAgentSocketMessage(rawData) {
  let payload;
  try {
    payload = JSON.parse(rawData);
  } catch (_error) {
    return;
  }
  if (!payload || typeof payload !== "object") return;
  await recordAgentEvent(
    String(payload.type || "unknown"),
    {
      taskId: payload?.task?.id || payload?.taskId || "",
      reason: payload?.reason || "",
    },
    "ws",
  );
  if (payload.type === "task") {
    const task = payload.task || {};
    await recordReceivedTask(task, "ws-push");
    await executeTask(task);
  }
}

async function connectAgentWebSocket() {
  if (
    agentSocket &&
    (agentSocket.readyState === WebSocket.OPEN ||
      agentSocket.readyState === WebSocket.CONNECTING)
  ) {
    return;
  }
  clearReconnectTimer();
  const { endpoint } = await getStoredServerConfig();
  const wsUrl = deriveAgentWsUrl(endpoint || DEFAULT_UPLOAD_ENDPOINT);
  await recordAgentEvent(
    "ws-connect-attempt",
    { url: wsUrl, attempt: wsReconnectAttempt + 1 },
    "ws",
  );
  await setWsStatus({
    state: "connecting",
    url: wsUrl,
    attempt: wsReconnectAttempt + 1,
    lastError: "",
  });
  const socket = new WebSocket(wsUrl);
  agentSocket = socket;

  socket.onopen = () => {
    if (agentSocket !== socket) return;
    recordAgentEvent("ws-open", { url: wsUrl }, "ws").catch(() => {});
    setWsStatus({ state: "connected", url: wsUrl, lastError: "" }).catch(
      () => {},
    );
    wsReconnectAttempt = 0;
    startHeartbeat();
    socket.send(
      JSON.stringify({
        type: "hello",
        client: "chrome-a11y-exporter-v1",
        version: "1.0.0",
        routePrefix: TARGET_ROUTE_PREFIX,
      }),
    );
  };

  socket.onmessage = (event) => {
    if (agentSocket !== socket) return;
    handleAgentSocketMessage(event.data).catch(() => {});
  };

  socket.onerror = (event) => {
    const errorMessage = String(event?.message || event?.type || "ws-error");
    recordAgentEvent(
      "ws-error",
      { message: errorMessage, url: wsUrl },
      "ws",
    ).catch(() => {});
    setWsStatus({ state: "error", url: wsUrl, lastError: errorMessage }).catch(
      () => {},
    );
  };

  socket.onclose = (event) => {
    if (agentSocket !== socket) return;
    recordAgentEvent(
      "ws-close",
      {
        code: Number(event?.code || 0),
        reason: String(event?.reason || ""),
        wasClean: Boolean(event?.wasClean),
        url: wsUrl,
      },
      "ws",
    ).catch(() => {});
    setWsStatus({
      state: "closed",
      url: wsUrl,
      closeCode: Number(event?.code || 0),
      closeReason: String(event?.reason || ""),
      wasClean: Boolean(event?.wasClean),
    }).catch(() => {});
    agentSocket = null;
    stopHeartbeat();
    scheduleReconnect();
  };
}

async function reportTaskResultByHttp(payload) {
  if (!payload?.taskId) return;
  const { taskResultEndpoint } = await getStoredServerConfig();
  await fetch(taskResultEndpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      taskId: payload.taskId,
      ok: Boolean(payload.ok),
      type: String(payload.taskType || payload.type || ""),
      detail: String(payload.detail || ""),
      payload:
        payload.payload && typeof payload.payload === "object"
          ? payload.payload
          : {},
    }),
  });
}

async function closeTabsByRule(closeRule) {
  const tabs = await queryAllTabs();
  const tabIdsToClose = tabs
    .filter((tab) => shouldCloseTabByRule(tab, closeRule))
    .map((tab) => tab.id)
    .filter((id) => typeof id === "number");
  if (tabIdsToClose.length === 0) return;
  await removeTabsByIds(tabIdsToClose);
}

function shouldCloseTabByRule(tab, closeRule) {
  const url = tab.url || "";
  if (!url) return false;
  const mode = closeRule?.mode || "domain";
  if (mode === "strict_url") {
    const strictUrl = closeRule?.strictUrl || "";
    return strictUrl ? url === strictUrl : false;
  }
  const domain = closeRule?.domain || "";
  if (!domain) return false;
  try {
    const hostname = new URL(url).hostname.toLowerCase();
    const targetDomain = domain.toLowerCase();
    return hostname === targetDomain || hostname.endsWith(`.${targetDomain}`);
  } catch (_error) {
    return false;
  }
}

function queryAllTabs() {
  return new Promise((resolve, reject) => {
    chrome.tabs.query({}, (tabs) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      resolve(tabs || []);
    });
  });
}

async function previewPrimaryHtml() {
  const extraction = await extractFromActiveTab();
  const primaryColumnHtml = extraction.primaryColumnHtml;
  return {
    title: extraction.title,
    url: extraction.url,
    primaryColumnLength: primaryColumnHtml.length,
    previewText: primaryColumnHtml.slice(0, 800),
  };
}

async function extractFromActiveTab() {
  const tab = await getTargetTab();
  return extractFromTab(tab);
}

async function extractFromTab(tab) {
  if (!tab.id) {
    throw new Error("未找到可抓取的 x.com/home 标签页。");
  }
  await waitForTabLoadComplete(tab.id, 30_000);
  const liveTab = await getTabById(tab.id);
  if (!liveTab.url || !liveTab.url.startsWith(TARGET_ROUTE_PREFIX)) {
    throw new Error(
      `未在 x.com/home 页面，当前是: ${String(liveTab.url || "unknown")}`,
    );
  }
  const [{ result: extraction }] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: extractPrimaryColumnWithRetryInPage,
    args: [20_000, 300],
  });
  return {
    primaryColumnHtml: extraction?.primaryColumnHtml || "",
    title: extraction?.title || liveTab.title || "untitled",
    url: extraction?.url || liveTab.url,
  };
}

function getTabById(tabId) {
  return new Promise((resolve, reject) => {
    chrome.tabs.get(tabId, (tab) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      resolve(tab || {});
    });
  });
}

async function uploadToServer({ endpoint, metadata, primaryColumnHtml }) {
  if (!endpoint) {
    throw new Error("服务端地址为空，请先在插件弹窗中设置 endpoint。");
  }
  const chunks = chunkString(primaryColumnHtml, CHUNK_SIZE);
  const payload = {
    metadata,
    htmlChunks: chunks,
    chunkCount: chunks.length,
    totalLength: primaryColumnHtml.length,
  };
  const response = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const body = await safeReadResponse(response);
    throw new Error(
      `上传失败: ${response.status} ${response.statusText} ${body}`.trim(),
    );
  }
  try {
    return await response.json();
  } catch (_error) {
    return {};
  }
}

async function safeReadResponse(response) {
  try {
    return await response.text();
  } catch (_error) {
    return "";
  }
}

async function getStoredEndpoint() {
  const { endpoint } = await getStoredServerConfig();
  return endpoint;
}

function getTargetTab() {
  return new Promise((resolve, reject) => {
    chrome.tabs.query({ url: ["https://x.com/home*"] }, (tabs) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      const matchedTabs = tabs.filter(
        (tab) => tab.url && tab.url.startsWith(TARGET_ROUTE_PREFIX),
      );
      const matchedTab =
        matchedTabs.find((tab) => tab.active && tab.highlighted) ||
        matchedTabs.find((tab) => tab.active) ||
        matchedTabs.sort((left, right) => (right.id || 0) - (left.id || 0))[0];
      if (!matchedTab) {
        reject(new Error("x.com/home 没有打开，请先打开 https://x.com/home"));
        return;
      }
      resolve(matchedTab);
    });
  });
}

function waitForTabLoadComplete(tabId, timeoutMs = 30_000) {
  return new Promise((resolve, reject) => {
    const start = Date.now();
    const check = () => {
      chrome.tabs.get(tabId, (tab) => {
        if (chrome.runtime.lastError) {
          reject(new Error(chrome.runtime.lastError.message));
          return;
        }
        if (tab?.status === "complete") {
          resolve();
          return;
        }
        if (Date.now() - start >= timeoutMs) {
          reject(
            new Error(
              `页面在 ${timeoutMs}ms 内未完成加载（当前 tabs.status=${JSON.stringify(tab?.status)}）`,
            ),
          );
          return;
        }
        setTimeout(check, 200);
      });
    };
    check();
  });
}

async function extractPrimaryColumnWithRetryInPage(
  maxWaitMs = 8000,
  intervalMs = 250,
) {
  function stripHtmlAttributesByRegex(html, attributeNames) {
    let cleaned = html;
    for (const attributeName of attributeNames) {
      const pattern = new RegExp(
        `\\s${attributeName}(?:\\s*=\\s*(?:"[^"]*"|'[^']*'|[^\\s>"']+))?`,
        "gi",
      );
      cleaned = cleaned.replace(pattern, "");
    }
    return cleaned;
  }

  function getSnapshot() {
    const source = document.querySelector('[data-testid="primaryColumn"]');
    const rawHtml = source?.innerHTML || "";
    const cleanedHtml = stripHtmlAttributesByRegex(rawHtml, ["class", "style"]);
    return {
      title: document.title || "",
      url: location.href || "",
      primaryColumnHtml: cleanedHtml,
      matched: Boolean(source),
    };
  }

  const start = Date.now();
  let lastResult = getSnapshot();
  while (Date.now() - start <= maxWaitMs) {
    const source = document.querySelector('[data-testid="primaryColumn"]');
    const articleCount = source ? source.querySelectorAll("article").length : 0;
    const current = getSnapshot();
    lastResult = current;
    if (articleCount > 0) {
      return current;
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
  return lastResult;
}

function chunkString(input, chunkSize) {
  if (!input) return [""];
  const chunks = [];
  for (let i = 0; i < input.length; i += chunkSize) {
    chunks.push(input.slice(i, i + chunkSize));
  }
  return chunks;
}

function removeTabsByIds(tabIds) {
  if (!Array.isArray(tabIds) || tabIds.length === 0) return Promise.resolve();
  return new Promise((resolve, reject) => {
    chrome.tabs.remove(tabIds, () => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      resolve();
    });
  });
}
