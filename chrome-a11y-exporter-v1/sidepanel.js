const RECEIVED_TASK_LOG_KEY = "receivedTaskLog";

const commandLogEl = document.getElementById("commandLog");
const refreshBtn = document.getElementById("refreshBtn");
const clearBtn = document.getElementById("clearBtn");

init().catch((error) => {
  commandLogEl.value = `加载失败: ${error instanceof Error ? error.message : String(error)}`;
});

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName !== "local") return;
  if (!changes[RECEIVED_TASK_LOG_KEY]) return;
  render(changes[RECEIVED_TASK_LOG_KEY].newValue || []);
});

refreshBtn.addEventListener("click", () => {
  loadLog().catch((error) => {
    commandLogEl.value = `刷新失败: ${error instanceof Error ? error.message : String(error)}`;
  });
});

clearBtn.addEventListener("click", async () => {
  await chrome.storage.local.set({ [RECEIVED_TASK_LOG_KEY]: [] });
  render([]);
});

async function init() {
  await loadLog();
}

async function loadLog() {
  const data = await chrome.storage.local.get([RECEIVED_TASK_LOG_KEY]);
  render(data[RECEIVED_TASK_LOG_KEY] || []);
}

function render(items) {
  if (!Array.isArray(items) || items.length === 0) {
    commandLogEl.value = "暂无命令记录";
    return;
  }
  commandLogEl.value = items
    .map(
      (item, idx) =>
        `${idx + 1}. [${String(item.receivedAt || "")}] ${String(item.source || "unknown")} -> ${String(item.type || "unknown")} #${String(item.id || "")}`,
    )
    .join("\n");
}
