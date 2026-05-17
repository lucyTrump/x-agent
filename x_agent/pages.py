import html
import json
from typing import Any, Callable, Dict, Iterable, List, Optional

from bs4 import NavigableString, Tag


def normalize_tweet_href(href: str) -> str:
  href = (href or "").strip()
  if href.startswith("http://") or href.startswith("https://"):
    return href
  if href.startswith("/"):
    return f"https://x.com{href}"
  return "#"


# 分析页：未配置可用 LLM 时的引导条（与 app._browse_analysis_html 缺库页共用文案）
ANALYSIS_LLM_SETUP_BANNER_HTML = (
    '<section class="panel analysis-llm-banner" role="alert">'
    "<p><strong>尚未配置可用的 LLM</strong>。"
    "手动分析与自动分析需要 OpenAI 兼容接口：请到 "
    '<a href="/settings#settings-llm">设置 → LLM 大模型配置</a>，通过「添加模型（网关）」'
    "拉取模型列表，再在列表中<strong>切换当前模型</strong>完成配置。</p>"
    "</section>"
)

ANALYSIS_TELEGRAM_PUSH_BANNER_HTML = (
    '<section class="panel analysis-llm-banner" role="status" style="border-color:rgba(2,132,199,.35)!important;background:rgba(240,249,255,.92)!important">'
    "<p><strong>尚未配置 Telegram Bot</strong>。"
    "「推送 TG」需要 Bot Token。请到 "
    '<a href="/settings#settings-telegram">设置 → Telegram</a> 填写 <strong>Telegram Bot Token</strong> 与 Chat ID。</p>'
    "</section>"
)


def collect_tweet_content_parts(node: Tag) -> List[Dict[str, str]]:
  parts: List[Dict[str, str]] = []
  for child in node.children:
    if isinstance(child, NavigableString):
      text = str(child)
      if text:
        parts.append({"type": "text", "text": text})
      continue

    if not isinstance(child, Tag):
      continue

    if child.name == "img":
      alt = child.get("alt", "")
      if alt:
        parts.append({"type": "text", "text": alt})
      continue

    if child.name == "a":
      link_text = "".join(part["text"] for part in collect_tweet_content_parts(child))
      if link_text:
        parts.append(
          {
            "type": "link",
            "text": link_text,
            "href": normalize_tweet_href(child.get("href", "")),
          }
        )
      continue

    parts.extend(collect_tweet_content_parts(child))
  return parts


def normalize_tweet_content_parts(
  parts: List[Dict[str, str]],
  *,
  normalize_whitespace: Callable[[str], str],
) -> List[Dict[str, str]]:
  normalized_parts: List[Dict[str, str]] = []
  pending_space = False
  started = False

  for part in parts:
    raw_text = part.get("text", "")
    if not raw_text:
      continue

    has_leading_space = raw_text[0].isspace()
    has_trailing_space = raw_text[-1].isspace()
    compact_text = normalize_whitespace(raw_text)
    if not compact_text:
      pending_space = pending_space or has_leading_space or has_trailing_space
      continue

    prefix_space = started and (pending_space or has_leading_space)
    final_text = (" " if prefix_space else "") + compact_text
    item = {"type": part["type"], "text": final_text}
    if part["type"] == "link":
      item["href"] = part.get("href") or "#"
    normalized_parts.append(item)
    started = True
    pending_space = has_trailing_space

  return normalized_parts


def render_tweet_content_html(parts: List[Dict[str, str]], max_chars: Optional[int] = None) -> str:
  rendered: List[str] = []
  used_chars = 0
  truncated = False

  for part in parts:
    text = part.get("text", "")
    if not text:
      continue

    remaining = None if max_chars is None else max_chars - used_chars
    if remaining is not None and remaining <= 0:
      truncated = True
      break

    part_text = text
    if remaining is not None and len(part_text) > remaining:
      part_text = part_text[:remaining]
      truncated = True

    if part["type"] == "link":
      rendered.append(
        '<a target="_blank" rel="noopener noreferrer" href="'
        + html.escape(part.get("href") or "#", quote=True)
        + '">'
        + html.escape(part_text)
        + "</a>"
      )
    else:
      rendered.append(html.escape(part_text))

    used_chars += len(part_text)
    if truncated:
      break

  html_fragment = "".join(rendered)
  if truncated:
    html_fragment += "…"
  return html_fragment


def extract_tweet_content(
  text_el: Optional[Tag],
  *,
  normalize_whitespace: Callable[[str], str],
) -> tuple[str, str]:
  if text_el is None:
    return "", ""

  parts = normalize_tweet_content_parts(
    collect_tweet_content_parts(text_el),
    normalize_whitespace=normalize_whitespace,
  )
  content = "".join(part["text"] for part in parts)
  content_html = render_tweet_content_html(parts)
  return content, content_html


def render_string_list(values: Iterable[Any]) -> str:
  values = list(values)
  if not values:
    return '<p class="muted">暂无</p>'
  items = []
  for value in values:
    items.append(f"<li>{html.escape(str(value), quote=True)}</li>")
  return "<ul>" + "".join(items) + "</ul>"


def render_object_list(values: Iterable[Any], fields: Iterable[str]) -> str:
  values = list(values)
  fields = list(fields)
  if not values:
    return '<p class="muted">暂无</p>'
  blocks = []
  for value in values:
    if not isinstance(value, dict):
      continue
    lines = []
    for field in fields:
      if not value.get(field):
        continue
      lines.append(
        "<div><strong>"
        + html.escape(field, quote=True)
        + "</strong>: "
        + html.escape(str(value.get(field)), quote=True)
        + "</div>"
      )
    supporting = value.get("supporting_tweets")
    if isinstance(supporting, list) and supporting:
      lines.append(
        "<div><strong>supporting_tweets</strong>: "
        + html.escape(", ".join(str(item) for item in supporting), quote=True)
        + "</div>"
      )
    if lines:
      blocks.append('<div class="card">' + "".join(lines) + "</div>")
  return "".join(blocks) if blocks else '<p class="muted">暂无</p>'


def render_notable_items(values: Iterable[Any]) -> str:
  values = list(values)
  if not values:
    return '<p class="muted">暂无</p>'
  blocks = []
  for value in values:
    if not isinstance(value, dict):
      continue
    url = str(value.get("url") or "").strip()
    title = html.escape(str(value.get("title") or "未命名条目"), quote=True)
    takeaway = html.escape(str(value.get("takeaway") or ""), quote=True)
    handle = html.escape(str(value.get("handle") or ""), quote=True)
    tweet_id = html.escape(str(value.get("tweet_id") or ""), quote=True)
    title_html = title
    if url.startswith("http://") or url.startswith("https://"):
      title_html = (
        '<a target="_blank" rel="noopener noreferrer" href="'
        + html.escape(url, quote=True)
        + '">'
        + title
        + "</a>"
      )
    blocks.append(
      '<div class="card"><div><strong>'
      + title_html
      + "</strong></div><div>"
      + takeaway
      + '</div><div class="muted">'
      + handle
      + (" · " + tweet_id if tweet_id else "")
      + "</div></div>"
    )
  return "".join(blocks) if blocks else '<p class="muted">暂无</p>'


def _base_page_css(extra_css: str = "") -> str:
  return (
    ":root{"
    "--bg:#f5f5f7;--bg-soft:#fbfbfd;--panel:rgba(255,255,255,.78);--panel-strong:#ffffff;"
    "--line:rgba(15,23,42,.08);--line-strong:rgba(15,23,42,.14);--text:#1d1d1f;"
    "--muted:#6e6e73;--accent:#0071e3;--accent-strong:#0057b8;--success:#16794b;--danger:#b42318;"
    "--shadow:0 24px 60px rgba(15,23,42,.08);--radius:18px;--radius-md:14px;--radius-sm:10px;--max:1180px"
    "}"
    "*{box-sizing:border-box}"
    "html{scroll-behavior:smooth}"
    "body{margin:0;color:var(--text);background:radial-gradient(circle at top,rgba(0,113,227,.09),transparent 26%),radial-gradient(circle at bottom left,rgba(255,159,10,.09),transparent 20%),linear-gradient(180deg,#fbfbfd 0%,#f5f5f7 100%);font-family:-apple-system,BlinkMacSystemFont,'SF Pro Text','SF Pro Display','Helvetica Neue',Arial,sans-serif;line-height:1.5}"
    "a{color:var(--accent);text-decoration:none}a:hover{opacity:.86}"
    "code{font-family:'SFMono-Regular',ui-monospace,Menlo,monospace;background:rgba(15,23,42,.04);padding:.16rem .38rem;border-radius:8px;font-size:.84em}"
    ".topbar{position:sticky;top:0;z-index:30;background:rgba(245,245,247,.72);backdrop-filter:blur(18px);border-bottom:1px solid rgba(15,23,42,.06)}"
    ".site-nav{max-width:var(--max);margin:0 auto;padding:14px 20px;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}"
    ".site-nav-brand{font-size:.82rem;letter-spacing:.18em;text-transform:uppercase;color:var(--muted);font-weight:700}"
    ".site-nav-links.site-nav-tabs{display:inline-flex;align-items:stretch;gap:3px;flex-wrap:wrap;padding:4px;border-radius:14px;background:rgba(255,255,255,.5);border:1px solid var(--line);box-shadow:inset 0 1px 0 rgba(255,255,255,.65)}"
    ".site-nav-tab{display:inline-flex;align-items:center;justify-content:center;padding:10px 17px;border-radius:11px;font-size:.93rem;font-weight:600;text-decoration:none;color:var(--muted);border:1px solid transparent;cursor:pointer;transition:color .15s ease,background .15s ease,border-color .15s ease,box-shadow .15s ease}"
    ".site-nav-tab:visited{color:var(--muted)}"
    ".site-nav-tab:hover{color:var(--text);background:rgba(255,255,255,.78);border-color:rgba(15,23,42,.06)}"
    ".site-nav-tab:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:12px}"
    ".site-nav-tab-active,.site-nav-tab-active:visited{color:var(--text);background:linear-gradient(180deg,#fff 0%,#f2f7ff 100%);border-color:rgba(0,113,227,.28);box-shadow:0 6px 18px rgba(15,23,42,.07),inset 0 1px 0 rgba(255,255,255,.9);font-weight:700}"
    ".page-shell{max-width:var(--max);margin:0 auto;padding:16px 20px 36px}"
    ".summary-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin:0 0 18px}"
    ".summary-card,.panel,.run,.setting-row{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);box-shadow:var(--shadow);backdrop-filter:blur(20px)}"
    ".setting-row{padding:18px 20px}"
    ".summary-card{padding:22px 24px;display:flex;flex-direction:column;justify-content:space-between;gap:12px;min-height:168px}"
    ".summary-card .label{font-size:.82rem;color:var(--muted);text-transform:uppercase;letter-spacing:.08em;font-weight:700}"
    ".summary-card .value{margin-top:0;font-size:1.8rem;font-weight:700;letter-spacing:-.04em;line-height:1.04;text-wrap:balance}"
    ".summary-card .sub{margin-top:8px;color:var(--muted);font-size:.92rem;line-height:1.6}"
    ".summary-card .sub code{display:inline-block;max-width:100%;overflow-wrap:anywhere;white-space:normal}"
    ".summary-card.prominent{background:linear-gradient(180deg,rgba(255,255,255,.95) 0%,rgba(244,249,255,.92) 100%);border-color:rgba(0,113,227,.18)}"
    ".summary-card.prominent .value{font-size:clamp(2.6rem,5.4vw,4rem);line-height:.92;letter-spacing:-.06em;font-variant-numeric:tabular-nums}"
    ".summary-card.prominent .sub{font-size:.95rem}"
    ".summary-card.textual .value{font-size:clamp(1.45rem,2.5vw,2.15rem);line-height:1.18}"
    ".grid-2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}"
    ".grid-3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}"
    ".panel{padding:22px 24px}"
    ".panel h2,.panel h3,.run h2,.run h3{margin:0 0 10px;letter-spacing:-.03em}"
    ".panel-head{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;margin-bottom:14px}"
    ".panel-copy,.meta,.muted{color:var(--muted)}"
    ".meta{font-size:.94rem}.muted{font-size:.9rem}"
    ".panel-copy,.meta,.muted,.field-note{line-height:1.6}"
    ".toolbar,.action-row{display:flex;gap:12px;flex-wrap:wrap;align-items:center}"
    "button,.btn{appearance:none;border:none;border-radius:14px;padding:12px 18px;font:inherit;font-weight:600;cursor:pointer;transition:transform .16s ease,box-shadow .16s ease,opacity .16s ease}"
    "button:hover,.btn:hover{transform:translateY(-1px)}button:disabled,.btn[disabled]{opacity:.55;cursor:not-allowed;transform:none}"
    "button,.btn{background:linear-gradient(180deg,var(--accent) 0%,var(--accent-strong) 100%);color:#fff;box-shadow:0 16px 30px rgba(0,113,227,.2)}"
    "button.secondary,.btn.secondary{background:#fff;color:var(--text);border:1px solid var(--line);box-shadow:none}"
    "input[type='number'],input[type='text'],textarea,select{width:100%;border:1px solid var(--line);background:rgba(255,255,255,.88);border-radius:12px;padding:12px 14px;color:var(--text);font:inherit;outline:none;transition:border-color .16s ease,box-shadow .16s ease}"
    "input:focus,textarea:focus,select:focus{border-color:rgba(0,113,227,.35);box-shadow:0 0 0 4px rgba(0,113,227,.12)}"
    ".form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px 16px}"
    ".field{display:flex;flex-direction:column;gap:8px}"
    ".field.compact label,.field label{font-size:.85rem;font-weight:700;color:var(--muted);letter-spacing:.02em}"
    ".label-current{margin-left:8px;color:#6e6e73;font-weight:500;font-size:.9em}"
    ".field-note{margin-top:4px;font-size:.84rem;color:var(--muted)}"
    ".check-row,.radio-stack{display:flex;flex-direction:column;gap:10px}"
    ".check-row label,.radio-stack label{display:flex;gap:10px;align-items:flex-start;font-weight:500;color:var(--text)}"
    ".check-row input,.radio-stack input{width:auto;margin-top:2px;flex:0 0 auto}"
    ".code-block,#log,#result{margin:0;white-space:pre-wrap;word-break:break-word;background:rgba(255,255,255,.62);border:1px solid var(--line);border-radius:12px;padding:16px 18px;font-family:'SFMono-Regular',ui-monospace,Menlo,monospace;font-size:.83rem;line-height:1.6;color:#344054;min-height:96px}"
    ".ws{padding:12px 20px;border-radius:14px;border:1px solid rgba(15,23,42,.1);font-size:.94rem;background:rgba(255,255,255,.7);color:#6e6e73}"
    ".ws.ok{background:rgba(22,121,75,.08);border-color:rgba(22,121,75,.18);color:var(--success)}"
    ".ws.bad{background:rgba(180,35,24,.06);border-color:rgba(180,35,24,.12);color:var(--danger)}"
    ".ws .small,.status-box{display:block;margin-top:6px;font-size:.88rem;color:var(--muted)}"
    ".status-box{padding:12px 14px;border-radius:12px;border:1px solid var(--line);background:rgba(255,255,255,.8)}"
    ".status-box.info{background:rgba(0,113,227,.08);border-color:rgba(0,113,227,.16);color:var(--accent)}"
    ".status-box.success{background:rgba(22,121,75,.08);border-color:rgba(22,121,75,.18);color:var(--success)}"
    ".status-box.error{background:rgba(180,35,24,.06);border-color:rgba(180,35,24,.14);color:var(--danger)}"
    ".table-wrap{overflow:auto;border-radius:16px;border:1px solid var(--line);background:rgba(255,255,255,.7);padding:12px 14px}"
    "table{width:100%;border-collapse:separate;border-spacing:0;font-size:.92rem}"
    "th,td{padding:16px 18px;text-align:left;vertical-align:top;border-bottom:1px solid rgba(15,23,42,.06)}"
    "th{position:sticky;top:0;background:rgba(251,251,253,.98);font-size:.78rem;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);font-weight:700;z-index:1}"
    "tbody tr:last-child td{border-bottom:none}tbody tr:hover td{background:rgba(255,255,255,.96)}"
    ".section-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:18px}"
    ".section{padding:16px 18px;border-radius:14px;background:rgba(255,255,255,.54);border:1px solid rgba(15,23,42,.05)}"
    ".card{border:1px solid rgba(15,23,42,.06);border-radius:12px;padding:14px 16px;margin:.6rem 0;background:rgba(255,255,255,.76)}"
    ".run{padding:22px 24px;margin:18px 0}.run-head{display:flex;justify-content:space-between;align-items:flex-start;gap:18px;flex-wrap:wrap}.meta-row{margin-top:8px;color:var(--muted);font-size:.92rem}.error{margin-top:14px;padding:12px 14px;border-radius:18px;background:rgba(180,35,24,.06);border:1px solid rgba(180,35,24,.12);color:var(--danger)}"
    ".pill-links{display:flex;gap:10px;flex-wrap:wrap}.pill-links a{padding:8px 12px;border-radius:12px;border:1px solid var(--line);background:rgba(255,255,255,.78);color:var(--text);font-size:.88rem;font-weight:600}"
    ".table-actions{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:14px}"
    ".spacer-4{height:4px}"
    "@media (max-width:1100px){.summary-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}"
    "@media (max-width:860px){.grid-2,.grid-3,.form-grid,.section-grid{grid-template-columns:1fr}.page-shell{padding:14px 16px 30px}.site-nav{padding:12px 16px}.panel,.run,.setting-row{padding:18px}.summary-card{padding:18px 18px;min-height:auto}.table-wrap{border-radius:14px;padding:8px 10px}}"
    "@media (max-width:560px){.summary-grid{grid-template-columns:1fr}.site-nav-links.site-nav-tabs{width:100%;justify-content:stretch}.site-nav-tab{flex:1;min-width:0;justify-content:center;text-align:center;padding:10px 8px}}"
    + extra_css
  )


def _render_page_document(
  *,
  title: str,
  nav_html: str,
  eyebrow: str,
  heading: str,
  subtitle: str,
  body_html: str,
  extra_css: str = "",
  script_html: str = "",
  post_main_html: str = "",
) -> str:
  return (
    "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
    + "<title>"
    + html.escape(title, quote=True)
    + "</title><style>"
    + _base_page_css(extra_css)
    + "</style></head><body>"
    + nav_html
    + '<main class="page-shell">'
    + body_html
    + "</main>"
    + post_main_html
    + script_html
    + "</body></html>"
    )


def _render_runtime_settings_panel_html(runtime_rows: List[Dict[str, str]]) -> str:
    """服务端持久化的数值型运行参数（与 /settings/runtime 读写一致），用于操作页展示。"""
    if not runtime_rows:
        return ""
    row_frags: List[str] = []
    for item in runtime_rows:
        row_frags.append(
            '<div class="setting-row">'
            + '<div class="field compact">'
            + '<label for="runtime-'
            + html.escape(item["key"], quote=True)
            + '">'
            + html.escape(item["label"], quote=True)
            + '<span class="label-current" data-runtime-current="'
            + html.escape(item["key"], quote=True)
            + '">（当前：'
            + html.escape(item["value"], quote=True)
            + "）</span>"
            + "</label>"
            + '<input id="runtime-'
            + html.escape(item["key"], quote=True)
            + '" name="'
            + html.escape(item["key"], quote=True)
            + '" type="number" min="'
            + html.escape(item["min"], quote=True)
            + '" max="'
            + html.escape(item["max"], quote=True)
            + '" step="1" value="" placeholder="输入新值后保存" />'
            + '<div class="meta">范围 '
            + html.escape(item["min"], quote=True)
            + " - "
            + html.escape(item["max"], quote=True)
            + "</div>"
            + '<div class="field-note">'
            + html.escape(item["description"], quote=True)
            + "</div>"
            + "</div>"
            + "</div>"
        )
    return (
        '<details class="panel runtime-persist-details" style="margin-top:18px">'
        '<summary class="runtime-persist-summary"><span>持久化运行参数</span>'
        '<span class="runtime-persist-summary-hint">（默认折叠 · 服务端默认值与上限，展开后编辑）</span></summary>'
        '<div class="runtime-persist-body">'
        '<p class="panel-copy" style="margin:0 0 14px">这些数值写入设置库并在进程内立即生效，作为 run-sequence、分析调度等接口的<strong>默认与上限</strong>；'
        "与上方「定时任务参数」不同：上方是当前定时器的草稿与已应用参数（未全部写库）。</p>"
        '<form id="runtimeSettingsForm"><div class="grid-2">'
        + "".join(row_frags)
        + '</div><div class="action-row" style="margin-top:18px">'
        '<button type="submit" id="runtimeSaveBtn">保存运行参数</button></div></form>'
        '<div class="field-note" style="margin-top:12px">保存回显：</div>'
        '<pre id="runtimePersistResult" class="code-block" style="margin-top:8px;max-height:220px;overflow:auto;font-size:.78rem">尚未保存</pre>'
        "</div></details>"
    )


_SCHEDULE_RUNTIME_SCRIPT = r"""
(function initRuntimePersistForm() {
  const runtimeForm = document.getElementById('runtimeSettingsForm');
  const runtimeSaveBtn = document.getElementById('runtimeSaveBtn');
  const runtimePersistResult = document.getElementById('runtimePersistResult');
  if (!runtimeForm || !runtimeSaveBtn || !runtimePersistResult) return;

  function applyRuntimePersistFeedback(message, kind) {
    runtimePersistResult.textContent = message;
    if (kind === 'error') {
      runtimePersistResult.style.color = '#b42318';
      runtimePersistResult.style.fontWeight = '600';
    } else if (kind === 'success') {
      runtimePersistResult.style.color = '#14804A';
      runtimePersistResult.style.fontWeight = '600';
    } else {
      runtimePersistResult.style.color = '';
      runtimePersistResult.style.fontWeight = '';
    }
  }

  async function syncRuntimeSettingsFromServer() {
    try {
      const resp = await fetch('/settings/runtime');
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !data.settings) return;
      for (const [key, value] of Object.entries(data.settings)) {
        const currentNode = runtimeForm.querySelector('[data-runtime-current="' + key + '"]');
        if (currentNode) {
          currentNode.textContent = '（当前：' + value + '）';
        }
      }
    } catch (e) {}
  }

  function clearFormDirty(form) {
    for (const el of form.querySelectorAll('input[name]')) {
      delete el.dataset.dirty;
    }
  }

  for (const el of runtimeForm.querySelectorAll('input[name]')) {
    el.addEventListener('input', () => {
      el.dataset.dirty = '1';
    });
  }

  runtimeForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    runtimeSaveBtn.disabled = true;
    applyRuntimePersistFeedback('保存中...', 'info');
    const payload = {};
    for (const el of runtimeForm.querySelectorAll('input[name]')) {
      const raw = String(el.value || '').trim();
      if (!raw) continue;
      const parsed = Number(raw);
      if (Number.isFinite(parsed)) {
        payload[el.name] = parsed;
      }
    }
    if (Object.keys(payload).length === 0) {
      applyRuntimePersistFeedback('没有需要更新的字段（仅提交已填写的数字）。', 'info');
      runtimeSaveBtn.disabled = false;
      return;
    }
    try {
      const resp = await fetch('/settings/runtime', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload),
      });
      let data = {};
      try {
        data = await resp.json();
      } catch (_e) {
        applyRuntimePersistFeedback('保存失败：无法解析服务端响应（HTTP ' + resp.status + '）', 'error');
        return;
      }
      if (!resp.ok || data.ok === false) {
        const err = data && data.error ? String(data.error) : ('HTTP ' + resp.status);
        applyRuntimePersistFeedback('保存失败：' + err + '\\n' + JSON.stringify(data || {}, null, 2), 'error');
        return;
      }
      applyRuntimePersistFeedback('保存成功。\\n' + JSON.stringify(data, null, 2), 'success');
      clearFormDirty(runtimeForm);
      for (const el of runtimeForm.querySelectorAll('input[name]')) {
        el.value = '';
      }
      await syncRuntimeSettingsFromServer();
    } catch (error) {
      applyRuntimePersistFeedback('保存失败：' + String(error), 'error');
    } finally {
      runtimeSaveBtn.disabled = false;
    }
  });

  window.setInterval(syncRuntimeSettingsFromServer, 10000);
  syncRuntimeSettingsFromServer();
})();
"""


def render_schedule_ui_html(
    *,
    nav_html: str,
    default_minutes: int,
    default_run_rounds: int,
    default_scroll_lines: int,
    default_scroll_tick_px: int,
    runtime_rows: List[Dict[str, str]],
) -> str:
    tpl = """
<section style="padding:20px;border-radius:16px;border:1px solid rgba(15,23,42,.08);background:rgba(255,255,255,.7);margin-bottom:16px">
  <div style="display:flex;align-items:center;justify-content:space-between">
    <div>
      <div style="font-size:.88rem;color:#6e6e73;margin-bottom:8px">下次定时触发</div>
      <div style="font-size:2.4rem;font-weight:600;color:#1d1d1f;font-variant-numeric:tabular-nums;letter-spacing:.02em" id="countdownValue">--:--</div>
    </div>
    <div style="text-align:right;color:#6e6e73;font-size:.9rem;line-height:1.6">
      <div id="runTimes">上次完整执行：—</div>
      <div id="nextRunDisplay" style="margin-top:2px;font-size:.85rem">计划时间：--</div>
    </div>
  </div>
</section>

<section class="panel">
  <div class="panel-head" style="display:flex;align-items:center;justify-content:space-between">
    <div><h2>定时任务参数</h2><p class="panel-copy">设置和管理定时抓取任务。</p></div>
    <div id="wsIndicator" style="display:flex;align-items:center;gap:8px;padding:8px 14px;border-radius:10px;background:rgba(180,35,24,.08);border:1px solid rgba(180,35,24,.15)">
      <span style="width:8px;height:8px;border-radius:50%;background:#dc2626;box-shadow:0 0 6px rgba(220,38,38,.4)"></span>
      <span id="wsText" style="font-size:.9rem;color:#991b1b;font-weight:500">未连接</span>
    </div>
  </div>

  <div class="form-grid" style="margin-top:16px">
    <div class="field">
      <label for="intervalMin">间隔（分钟）<span id="intervalMinCurrent" class="label-current">（当前：—）</span></label>
      <input type="number" id="intervalMin" min="1" max="1440" step="1" value="" placeholder="__DM__" />
    </div>
    <div class="field">
      <label for="rounds">抓取轮数 rounds<span id="roundsCurrent" class="label-current">（当前：—）</span></label>
      <input type="number" id="rounds" min="1" max="50" placeholder="__DR__" />
    </div>
    <div class="field">
      <label for="scrollLines">每轮滚动行数 scrollLines<span id="scrollLinesCurrent" class="label-current">（当前：—）</span></label>
      <input type="number" id="scrollLines" min="0" max="10000" placeholder="__SL__" />
    </div>
    <div class="field">
      <label for="scrollTickPx">插件模式每行像素 scrollTickPx<span id="scrollTickPxCurrent" class="label-current">（当前：—）</span></label>
      <input type="number" id="scrollTickPx" min="1" max="400" placeholder="__STP__" />
    </div>
  </div>

  <div class="field-note" style="margin-top:12px">启动前可自由覆盖默认参数。</div>

  <div class="check-row" style="margin-top:14px">
    <label><input type="checkbox" id="immediate" class="chk" /> 启动后立即执行第一轮</label>
  </div>
  <div class="field-note">当前 immediateFirstRun：<span id="immediateCurrent">—</span></div>

  <div class="field-note">当前 scrollMode：<span id="scrollModeCurrent">—</span></div>

  <div class="action-row" style="margin-top:18px;display:flex;flex-wrap:wrap;gap:10px;align-items:center">
    <button type="button" class="secondary" id="btnSaveSchedule" style="display:none">保存配置</button>
    <button type="button" id="btnStart" disabled>启动</button>
    <button type="button" class="secondary" id="btnStop">停止定时</button>
  </div>

  <div style="border-top:1px solid rgba(15,23,42,.08);margin-top:16px;padding-top:16px">
    <div style="font-size:.9rem;color:#6e6e73;margin-bottom:10px">测试功能：</div>
    <button type="button" id="btnRunNow" disabled style="width:100%;background:rgba(15,23,42,.04);border:1px solid rgba(15,23,42,.1);color:#6e6e73;padding:10px;border-radius:10px;font-size:.94rem;cursor:pointer">立即执行一次（测试）</button>
  </div>
  <div id="scheduleActionStatus" role="status" aria-live="polite" style="margin-top:14px;padding:10px 12px;border-radius:10px;font-size:.95rem;font-weight:600;min-height:1.2em;background:rgba(15,23,42,.03);border:1px solid rgba(15,23,42,.06);color:#6e6e73"></div>
</section>

<section class="panel" style="margin-top:18px">
  <div class="panel-head"><div><h2>调度状态</h2><p class="panel-copy">下面展示 <code>/schedule/run-sequence/status</code> 的实时 JSON，方便排查问题。</p></div></div>
  <pre id="log" class="code-block">加载中…</pre>
</section>

__RUNTIME_SECTION__

<script>
__RUNTIME_SCRIPT__
const btnRunNow = document.getElementById('btnRunNow');
const btnSaveSchedule = document.getElementById('btnSaveSchedule');
const btnStart = document.getElementById('btnStart');
const btnStop = document.getElementById('btnStop');
const SCROLL_MODE_KEY = 'x-agent-run-sequence-scroll-mode';
let currentScheduleStatus = null;
let nextRunAtMs = 0;
let scheduleDraftTouched = false;

function setScheduleActionStatus(message, kind) {
  const el = document.getElementById('scheduleActionStatus');
  if (!el) return;
  el.textContent = message || '';
  if (kind === 'success') el.style.color = '#14804A';
  else if (kind === 'error') el.style.color = '#b42318';
  else if (kind === 'info') el.style.color = '#0969da';
  else el.style.color = '#6e6e73';
}
function formatLocalIso(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso.endsWith('Z') ? iso : iso + 'Z');
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleString();
  } catch (e) { return iso; }
}

function renderAgentStatus(agent) {
    const connected = !!(agent && agent.connected);
    btnRunNow.disabled = !connected;
    const wsIndicator = document.getElementById('wsIndicator');
    const wsText = document.getElementById('wsText');
    const dot = wsIndicator.querySelector('span:first-child');
    
    if (connected) {
        const client = agent.client || 'chrome-a11y-exporter';
        wsText.textContent = '已连接 · ' + client;
        wsIndicator.style.background = 'rgba(22,121,75,.08)';
        wsIndicator.style.borderColor = 'rgba(22,121,75,.15)';
        wsText.style.color = '#166534';
        dot.style.background = '#16a34a';
        dot.style.boxShadow = '0 0 6px rgba(22,163,74,.4)';
    } else {
        wsText.textContent = '未连接';
        wsIndicator.style.background = 'rgba(180,35,24,.08)';
        wsIndicator.style.borderColor = 'rgba(180,35,24,.15)';
        wsText.style.color = '#991b1b';
        dot.style.background = '#dc2626';
        dot.style.boxShadow = '0 0 6px rgba(220,38,38,.4)';
    }
    
    refreshActionButtons();
}

function stableStringify(value) {
    if (Array.isArray(value)) return '[' + value.map(stableStringify).join(',') + ']';
    if (value && typeof value === 'object') {
        return '{' + Object.keys(value).sort().map(function (key) {
            return JSON.stringify(key) + ':' + stableStringify(value[key]);
        }).join(',') + '}';
    }
    return JSON.stringify(value);
}

function collectScheduleBody() {
  const min = resolveIntervalMinutes();
    const intervalSec = Math.round(min * 60);
    const immediate = document.getElementById('immediate').checked;
    return Object.assign({ intervalSec: intervalSec, immediateFirstRun: immediate }, collectRunBody());
}

function collectScheduleUpdateBody() {
  const min = resolveIntervalMinutes();
    const intervalSec = Math.round(min * 60);
    return Object.assign({ intervalSec: intervalSec }, collectRunBody());
}

function resolveIntervalMinutes() {
  const intervalEl = document.getElementById('intervalMin');
  const raw = String(intervalEl.value || '').trim();
  if (raw) {
    return parseFloat(raw);
  }
  if (currentScheduleStatus && Number(currentScheduleStatus.intervalSec || 0) > 0) {
    return Number(currentScheduleStatus.intervalSec) / 60;
  }
  const placeholder = String(intervalEl.placeholder || '').trim();
  return parseFloat(placeholder || '0');
}

function markScheduleDraftTouched() {
    scheduleDraftTouched = true;
}

function resetScheduleDraftTouched() {
    scheduleDraftTouched = false;
}

function renderAppliedConfig(status) {
    const applied = getAppliedScheduleBody(status) || {};
    const intervalMin = Number(applied.intervalSec || 0) > 0
      ? Math.max(1, Math.round(Number(applied.intervalSec || 0) / 60))
      : '—';
    document.getElementById('intervalMinCurrent').textContent = '（当前：' + intervalMin + '）';
    document.getElementById('roundsCurrent').textContent = '（当前：' + (applied.rounds != null ? String(applied.rounds) : '—') + '）';
    document.getElementById('scrollLinesCurrent').textContent = '（当前：' + (applied.scrollLines != null ? String(applied.scrollLines) : '—') + '）';
    document.getElementById('scrollTickPxCurrent').textContent = '（当前：' + (applied.scrollTickPx != null ? String(applied.scrollTickPx) : '—') + '）';
    document.getElementById('immediateCurrent').textContent = (applied.immediateFirstRun ? 'true' : 'false') + '（仅启动时生效）';
    document.getElementById('scrollModeCurrent').textContent = applied.scrollMode || '—';
}

function syncDraftInputsFromApplied(status) {
    if (!status || scheduleDraftTouched) return;
    const applied = getAppliedScheduleBody(status) || {};
    const intervalMin = Number(applied.intervalSec || 0) > 0
      ? Math.max(1, Math.round(Number(applied.intervalSec || 0) / 60))
      : '';
    const intervalEl = document.getElementById('intervalMin');
    const roundsEl = document.getElementById('rounds');
    const scrollLinesEl = document.getElementById('scrollLines');
    const scrollTickPxEl = document.getElementById('scrollTickPx');
    const immediateEl = document.getElementById('immediate');

    if (intervalEl) intervalEl.placeholder = intervalMin === '' ? '' : String(intervalMin);
    if (roundsEl) roundsEl.placeholder = applied.rounds != null ? String(applied.rounds) : '';
    if (scrollLinesEl) scrollLinesEl.placeholder = applied.scrollLines != null ? String(applied.scrollLines) : '';
    if (scrollTickPxEl) scrollTickPxEl.placeholder = applied.scrollTickPx != null ? String(applied.scrollTickPx) : '';
    if (immediateEl) immediateEl.checked = !!applied.immediateFirstRun;
}

function getAppliedScheduleBody(status) {
    if (!status) return null;
    return Object.assign(
        {
            intervalSec: Number(status.intervalSec || 0),
            immediateFirstRun: !!status.lastStartedImmediateFirstRun,
        },
        status.templateBody || {}
    );
}

function refreshActionButtons() {
    const connected = !!(currentScheduleStatus && currentScheduleStatus.agent && currentScheduleStatus.agent.connected);
    const running = !!(currentScheduleStatus && currentScheduleStatus.running);
    if (btnSaveSchedule) {
        btnSaveSchedule.style.display = 'none';
        btnSaveSchedule.disabled = true;
    }
    btnStop.style.display = running ? '' : 'none';
    if (!running) {
        const currentBody = collectScheduleBody();
        const appliedBody = getAppliedScheduleBody(currentScheduleStatus);
        const dirty = !!(appliedBody && stableStringify(currentBody) !== stableStringify(appliedBody));
        if (btnSaveSchedule) {
            btnSaveSchedule.style.display = dirty ? '' : 'none';
            btnSaveSchedule.disabled = !dirty;
        }
        btnStart.textContent = '启动';
        btnStart.disabled = !connected;
        btnStop.disabled = true;
        return;
    }
    if (!connected) {
        btnStart.textContent = '更新设置';
        btnStart.disabled = true;
        btnStop.disabled = true;
        return;
    }
    const currentBody = running ? collectScheduleUpdateBody() : collectScheduleBody();
    const appliedBody = getAppliedScheduleBody(currentScheduleStatus);
    if (running && appliedBody) {
      delete appliedBody.immediateFirstRun;
    }
    if (!scheduleDraftTouched) {
      btnStart.textContent = '更新设置';
      btnStart.disabled = true;
      btnStop.disabled = false;
      return;
    }
    const dirty = stableStringify(currentBody) !== stableStringify(appliedBody);
    btnStart.textContent = '更新设置';
    btnStart.disabled = !dirty;
    btnStop.disabled = false;
}

function renderScheduleCountdown() {
  const countdownValue = document.getElementById('countdownValue');
  const runTimes = document.getElementById('runTimes');
  const nextRunDisplay = document.getElementById('nextRunDisplay');
  const baseText = '上次完整执行：' + formatLocalIso(currentScheduleStatus && currentScheduleStatus.lastRunSequenceAt);
  
  if (!(currentScheduleStatus && currentScheduleStatus.running)) {
    runTimes.textContent = baseText;
    nextRunDisplay.textContent = '计划时间：—';
    countdownValue.textContent = '未启动';
    countdownValue.style.color = '';
    return;
  }

  if (currentScheduleStatus.isCollecting) {
    countdownValue.textContent = '正在采集推文';
    countdownValue.style.color = '#0969da';
    runTimes.textContent = baseText;
    nextRunDisplay.textContent = '采集完成后进入下一轮倒计时';
    return;
  }
  
  if (!nextRunAtMs) {
    runTimes.textContent = baseText;
    nextRunDisplay.textContent = '计划时间：—';
    countdownValue.textContent = '--:--';
    countdownValue.style.color = '';
    return;
  }
  
  const remainingMs = Math.max(0, nextRunAtMs - Date.now());
  const totalSec = Math.floor(remainingMs / 1000);
  const hours = Math.floor(totalSec / 3600);
  const minutes = Math.floor((totalSec % 3600) / 60);
  const seconds = totalSec % 60;
  const countdown = hours > 0
      ? String(hours).padStart(2, '0') + ':' + String(minutes).padStart(2, '0') + ':' + String(seconds).padStart(2, '0')
      : String(minutes).padStart(2, '0') + ':' + String(seconds).padStart(2, '0');
  countdownValue.textContent = countdown;
  countdownValue.style.color = '';
  runTimes.textContent = baseText;
  nextRunDisplay.textContent = '计划时间：' + formatLocalIso(currentScheduleStatus.nextScheduledRunAt);
}

async function refreshStatus() {
  try {
    const r = await fetch('/schedule/run-sequence/status');
    const j = await r.json();
        currentScheduleStatus = j;
        nextRunAtMs = j.nextScheduledRunAt ? Date.parse(j.nextScheduledRunAt) : 0;
        const display = Object.assign({}, j);
        if (display.lastRunSequenceAt) display.lastRunSequenceAt = formatLocalIso(display.lastRunSequenceAt);
        if (display.nextScheduledRunAt) display.nextScheduledRunAt = formatLocalIso(display.nextScheduledRunAt);
        if (display.agent && display.agent.lastSeenAt) display.agent.lastSeenAt = formatLocalIso(display.agent.lastSeenAt);
        if (display.agent && display.agent.connectedAt) display.agent.connectedAt = formatLocalIso(display.agent.connectedAt);
        document.getElementById('log').textContent = JSON.stringify(display, null, 2);
        renderAppliedConfig(j);
          syncDraftInputsFromApplied(j);
        renderAgentStatus(j.agent);
        refreshActionButtons();
        renderScheduleCountdown();
  } catch (e) {
    document.getElementById('log').textContent = '状态请求失败: ' + e;
    setScheduleActionStatus('状态刷新失败：' + e, 'error');
  }
}


function collectRunBody() {
  const body = {};
  body.scrollMode = 'plugin';
  const rv = document.getElementById('rounds').value.trim();
  const sv = document.getElementById('scrollLines').value.trim();
  const tpv = document.getElementById('scrollTickPx').value.trim();
  if (rv) body.rounds = parseInt(rv, 10);
  if (sv) body.scrollLines = parseInt(sv, 10);
  if (tpv) body.scrollTickPx = parseInt(tpv, 10);
  return body;
}

/** 与后端一致：已应用调度参数为底，表单非空字段覆盖（立即测试无需手抄 templateBody） */
function collectRunNowBody() {
  const applied = getAppliedScheduleBody(currentScheduleStatus) || {};
  const draft = collectRunBody();
  const merged = Object.assign({}, applied, draft);
  delete merged.intervalSec;
  delete merged.immediateFirstRun;
  return merged;
}

btnRunNow.addEventListener('click', async () => {
  const body = collectRunNowBody();
  setScheduleActionStatus('正在提交立即执行…', 'info');
  try {
    const r = await fetch('/run-sequence/now', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    let j = {};
    try { j = await r.json(); } catch (_e) { j = {}; }
    if (!r.ok || j.ok === false) {
      setScheduleActionStatus('立即执行失败：' + (j.error || ('HTTP ' + r.status)), 'error');
    } else {
      setScheduleActionStatus('立即执行成功：已触发 run-sequence。', 'success');
    }
    document.getElementById('log').textContent = (r.ok ? '' : ('HTTP ' + r.status + String.fromCharCode(10))) + JSON.stringify(j, null, 2);
  } catch (e) {
    document.getElementById('log').textContent = '立即执行失败: ' + e;
    setScheduleActionStatus('立即执行失败：' + e, 'error');
  }
  refreshStatus();
});

btnStart.addEventListener('click', async () => {
  const running = !!(currentScheduleStatus && currentScheduleStatus.running);
  const body = running ? collectScheduleUpdateBody() : collectScheduleBody();
  localStorage.setItem(SCROLL_MODE_KEY, body.scrollMode);
  if (running) {
    // 定时器运行中：热更新参数，不重置倒计时
    setScheduleActionStatus('正在更新定时参数…', 'info');
    try {
      const r = await fetch('/schedule/run-sequence/params', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      });
      let j = {};
      try { j = await r.json(); } catch (_e) { j = {}; }
      if (r.ok && j.ok !== false) {
        resetScheduleDraftTouched();
        ['intervalMin','rounds','scrollLines','scrollTickPx'].forEach(function(id){
          const el = document.getElementById(id); if (el) el.value = '';
        });
        const immEl = document.getElementById('immediate'); if (immEl) immEl.checked = false;
        setScheduleActionStatus('保存成功：定时任务参数已更新。', 'success');
      } else {
        setScheduleActionStatus('保存失败：' + (j.error || ('HTTP ' + r.status)), 'error');
      }
      document.getElementById('log').textContent = (r.ok ? '' : ('HTTP ' + r.status + String.fromCharCode(10))) + JSON.stringify(j, null, 2);
    } catch (e) {
      document.getElementById('log').textContent = '更新参数失败: ' + e;
      setScheduleActionStatus('更新失败：' + e, 'error');
    }
  } else {
    // 定时器未运行：正常启动
    const min = resolveIntervalMinutes();
    if (!min || min < 1) { alert('间隔至少 1 分钟'); return; }
    const intervalSec = Math.round(min * 60);
    if (intervalSec < 60 || intervalSec > 86400) { alert('间隔换算后须在 60～86400 秒'); return; }
    setScheduleActionStatus('正在启动定时任务…', 'info');
    try {
      const r = await fetch('/schedule/run-sequence/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      });
      let j = {};
      try { j = await r.json(); } catch (_e) { j = {}; }
      if (r.ok && j.ok !== false) {
        resetScheduleDraftTouched();
        ['intervalMin','rounds','scrollLines','scrollTickPx'].forEach(function(id){
          const el = document.getElementById(id); if (el) el.value = '';
        });
        const immEl = document.getElementById('immediate'); if (immEl) immEl.checked = false;
        setScheduleActionStatus('保存成功：定时任务已启动。', 'success');
      } else {
        setScheduleActionStatus('启动失败：' + (j.error || ('HTTP ' + r.status)), 'error');
      }
      document.getElementById('log').textContent = (r.ok ? '' : ('HTTP ' + r.status + String.fromCharCode(10))) + JSON.stringify(j, null, 2);
    } catch (e) {
      document.getElementById('log').textContent = '启动失败: ' + e;
      setScheduleActionStatus('启动失败：' + e, 'error');
    }
  }
  refreshStatus();
});

if (btnSaveSchedule) {
  btnSaveSchedule.addEventListener('click', async () => {
    const min = resolveIntervalMinutes();
    if (!min || min < 1) { alert('间隔至少 1 分钟'); return; }
    const intervalSec = Math.round(min * 60);
    if (intervalSec < 60 || intervalSec > 86400) { alert('间隔换算后须在 60～86400 秒'); return; }
    const body = collectScheduleBody();
    setScheduleActionStatus('正在保存定时配置…', 'info');
    try {
      const r = await fetch('/schedule/run-sequence/params', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      });
      let j = {};
      try { j = await r.json(); } catch (_e) { j = {}; }
      if (r.ok && j.ok !== false) {
        resetScheduleDraftTouched();
        ['intervalMin','rounds','scrollLines','scrollTickPx'].forEach(function(id){
          const el = document.getElementById(id); if (el) el.value = '';
        });
        const immEl = document.getElementById('immediate'); if (immEl) immEl.checked = false;
        setScheduleActionStatus('保存成功：配置已写入（未启动定时）。', 'success');
      } else {
        setScheduleActionStatus('保存失败：' + (j.error || ('HTTP ' + r.status)), 'error');
      }
      document.getElementById('log').textContent = (r.ok ? '' : ('HTTP ' + r.status + String.fromCharCode(10))) + JSON.stringify(j, null, 2);
    } catch (e) {
      document.getElementById('log').textContent = '保存配置失败: ' + e;
      setScheduleActionStatus('保存失败：' + e, 'error');
    }
    refreshStatus();
  });
}

btnStop.addEventListener('click', async () => {
  setScheduleActionStatus('正在停止定时任务…', 'info');
  try {
    const r = await fetch('/schedule/run-sequence/stop', { method: 'POST' });
    let j = {};
    try { j = await r.json(); } catch (_e) { j = {}; }
    if (r.ok && j.ok !== false) {
      resetScheduleDraftTouched();
      setScheduleActionStatus('保存成功：定时任务已停止。', 'success');
    } else {
      setScheduleActionStatus('停止失败：' + (j.error || ('HTTP ' + r.status)), 'error');
    }
    document.getElementById('log').textContent = JSON.stringify(j, null, 2);
  } catch (e) {
    document.getElementById('log').textContent = '停止失败: ' + e;
    setScheduleActionStatus('停止失败：' + e, 'error');
  }
  refreshStatus();
});

['intervalMin', 'immediate', 'rounds', 'scrollLines', 'scrollTickPx'].forEach(function (id) {
    const el = document.getElementById(id);
  if (el) el.addEventListener('input', markScheduleDraftTouched);
  if (el) el.addEventListener('change', markScheduleDraftTouched);
    if (el) el.addEventListener('input', refreshActionButtons);
    if (el) el.addEventListener('change', refreshActionButtons);
});
document.querySelectorAll('input[name="scrollMode"]').forEach(function (radio) {
  radio.addEventListener('change', markScheduleDraftTouched);
    radio.addEventListener('change', refreshActionButtons);
});

refreshStatus();
setInterval(renderScheduleCountdown, 1000);
setInterval(refreshStatus, 2000);
</script>
"""
    runtime_block = _render_runtime_settings_panel_html(runtime_rows)
    body_html = (
        tpl.replace("__DM__", str(default_minutes))
        .replace("__DR__", str(default_run_rounds))
        .replace("__SL__", str(default_scroll_lines))
        .replace("__STP__", str(default_scroll_tick_px))
        .replace("__RUNTIME_SECTION__", (runtime_block + "\n\n") if runtime_block else "")
        .replace("__RUNTIME_SCRIPT__", _SCHEDULE_RUNTIME_SCRIPT if runtime_block else "")
    )
    schedule_extra_css = ""
    if runtime_block:
        schedule_extra_css = (
            ".runtime-persist-details summary{cursor:pointer;list-style:none;font-size:1.02rem;font-weight:650;"
            "color:var(--text);padding:6px 4px 12px;display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 10px}"
            ".runtime-persist-details summary::-webkit-details-marker{display:none}"
            ".runtime-persist-summary-hint{font-weight:500;font-size:.86rem;color:var(--muted)}"
            ".runtime-persist-details[open] summary{margin-bottom:4px;border-bottom:1px solid rgba(15,23,42,.08);padding-bottom:12px}"
            ".runtime-persist-body{padding-top:4px}"
        )
    return _render_page_document(
        title="run-sequence 定时任务",
        nav_html=nav_html,
        eyebrow="Operations",
        heading="run-sequence 定时任务",
        subtitle="定时控制台在上方；页底可展开编辑持久化运行参数（含监听端口）。上报地址、LLM、Telegram 与 Prompt 在「设置」各分栏。",
        body_html=body_html,
        extra_css=schedule_extra_css,
    )


def render_settings_html(
    *,
    nav_html: str,
    telegram_rows: List[Dict[str, str]],
    server_rows: List[Dict[str, str]],
) -> str:
    def _render_integration_rows(rows: List[Dict[str, str]], prefix: str) -> str:
        fragments: List[str] = []
        for item in rows:
            configured_text = "已配置" if item.get("configured") == "1" else "未配置"
            field_id = html.escape(prefix + "-" + item["key"], quote=True)
            name_attr = html.escape(item["key"], quote=True)
            sens_attr = html.escape(item.get("sensitive") or "0", quote=True)
            input_type = item.get("inputType") or "text"
            head = (
                '<div class="setting-row">'
                '<div class="field compact">'
                '<label for="'
                + field_id
                + '">'
                + html.escape(item["label"], quote=True)
                + '</label>'
            )
            tail = (
                '<div class="meta">当前状态：'
                + configured_text
                + '</div>'
                + '<div class="field-note">'
                + html.escape(item["description"], quote=True)
                + '</div>'
                + '</div>'
                + '</div>'
            )
            if input_type == "textarea":
                inner = html.escape(item.get("value") or "", quote=False)
                control = (
                    '<textarea id="'
                    + field_id
                    + '" name="'
                    + name_attr
                    + '" rows="10" style="width:100%;font-family:ui-monospace,SFMono-Regular,monospace;font-size:.82rem" '
                    + 'data-sensitive="'
                    + sens_attr
                    + '" autocomplete="off" spellcheck="false">'
                    + inner
                    + '</textarea>'
                )
            else:
                control = (
                    '<input id="'
                    + field_id
                    + '" name="'
                    + name_attr
                    + '" type="'
                    + html.escape(input_type, quote=True)
                    + '" value="'
                    + html.escape(item.get("value") or "", quote=True)
                    + '" data-sensitive="'
                    + sens_attr
                    + '" autocomplete="off" />'
                )
            fragments.append(head + control + tail)
        return "".join(fragments)

    oa_modal_html = (
        '<div id="oaModal" class="oa-modal" style="display:none" aria-hidden="true">'
        '<div class="oa-modal-backdrop" id="oaModalBackdrop"></div>'
        '<div class="oa-modal-panel" role="dialog" aria-modal="true" aria-labelledby="oaModalTitle">'
        '<div class="oa-modal-head"><h3 id="oaModalTitle" style="margin:0;font-size:1.1rem">添加 OpenAI 兼容网关</h3>'
        '<button type="button" class="oa-modal-close" id="oaModalClose" aria-label="关闭">×</button></div>'
        '<div class="oa-modal-body">'
        '<div class="field compact"><label for="oaInBase">Base URL</label>'
        '<input id="oaInBase" type="text" autocomplete="off" placeholder="https://api.openai.com/v1" />'
        '<div class="field-note">建议含 <code>/v1</code>；保存时会规范为不含尾部 <code>/v1</code> 的根地址以匹配本服务请求路径。</div></div>'
        '<div class="field compact" style="margin-top:12px"><label for="oaInKey">API Key</label>'
        '<input id="oaInKey" type="password" autocomplete="new-password" /></div>'
        '<div id="oaModalErr" class="field-note" style="margin-top:10px;color:#b42318;display:none"></div>'
        '<div class="action-row" style="margin-top:16px;display:flex;gap:10px;justify-content:flex-end">'
        '<button type="button" class="btn secondary" id="oaModalCancel">取消</button>'
        '<button type="button" class="btn" id="oaModalSubmit">添加并拉取模型列表</button></div></div></div></div>'
    )

    settings_toast_host_html = (
        '<div id="settingsToastHost" class="settings-toast-host" aria-live="polite" aria-atomic="true"></div>'
    )

    body_html = (
        '<div class="settings-shell">'
        '<div class="settings-tablist" role="tablist" aria-label="设置分类">'
        '<button type="button" class="settings-tab" role="tab" id="settings-tab-llm" '
        'aria-selected="true" aria-controls="settings-panel-llm" tabindex="0" data-settings-tab="llm">'
        "LLM</button>"
        '<button type="button" class="settings-tab" role="tab" id="settings-tab-telegram" '
        'aria-selected="false" aria-controls="settings-panel-telegram" tabindex="-1" data-settings-tab="telegram">'
        "Telegram</button>"
        '<button type="button" class="settings-tab" role="tab" id="settings-tab-server" '
        'aria-selected="false" aria-controls="settings-panel-server" tabindex="-1" data-settings-tab="server">'
        "服务</button>"
        '<button type="button" class="settings-tab" role="tab" id="settings-tab-prompt" '
        'aria-selected="false" aria-controls="settings-panel-prompt" tabindex="-1" data-settings-tab="prompt">'
        "分析 Prompt</button>"
        "</div>"
        + '<div id="settings-panel-llm" role="tabpanel" class="settings-tab-panel" '
        + 'aria-labelledby="settings-tab-llm">'
        + '<section class="panel"><div class="panel-head"><div><h2>LLM 大模型配置</h2>'
        + '<div id="oaCatalogSection" style="margin-bottom:22px;padding-bottom:20px;border-bottom:1px solid rgba(15,23,42,.08)">'
        + '<div class="field compact"><strong>当前使用模型</strong><div id="oaCurrentModel" class="field-note" style="margin-top:6px;font-size:1rem;color:var(--text)">加载中…</div></div>'
        + '<div class="field compact" style="margin-top:14px"><label>切换为其他已保存模型</label>'
        + '<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:6px">'
        + '<select id="oaProviderSelect" aria-label="选择 Provider" style="min-width:min(100%,280px);flex:1;font:inherit;padding:8px 10px;border-radius:10px;border:1px solid rgba(15,23,42,.12)"></select>'
        + '<select id="oaModelSelect" aria-label="选择模型" style="min-width:min(100%,240px);flex:1;font:inherit;padding:8px 10px;border-radius:10px;border:1px solid rgba(15,23,42,.12)"></select>'
        + '<button type="button" class="btn secondary" id="oaBtnTestModel">测试</button>'
        + '<button type="button" class="btn secondary" id="oaBtnSwitchModel">切换</button></div></div>'
        + '<div class="action-row" style="margin-top:14px"><button type="button" class="btn" id="oaBtnAddGateway">增加模型（网关）</button></div>'
        + '<div id="oaCatalogCards" class="oa-catalog-cards" style="margin-top:14px;display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px"></div>'
        + '</div>'
        + '</section>'
        + "</div>"
        + '<div id="settings-panel-telegram" role="tabpanel" class="settings-tab-panel" hidden '
        + 'aria-labelledby="settings-tab-telegram">'
        + '<section class="panel"><div class="panel-head"><div><h2>Telegram 配置</h2>'
        + '<p class="panel-copy">用于分析完成后的推送通道。</p></div></div><form id="telegramSettingsForm"><div class="grid-2">'
        + _render_integration_rows(telegram_rows, "telegram")
        + '</div><div class="action-row" style="margin-top:18px"><button type="submit" id="telegramSaveBtn">保存 Telegram 配置</button></div></form></section>'
        + "</div>"
        + '<div id="settings-panel-server" role="tabpanel" class="settings-tab-panel" hidden '
        + 'aria-labelledby="settings-tab-server">'
        + '<section class="panel"><div class="panel-head"><div><h2>服务与上报</h2>'
        + '<p class="panel-copy">Chrome 扩展与 run-sequence 使用的上传地址；修改后请同步更新扩展内配置（若有硬编码）。</p></div></div><form id="serverSettingsForm"><div class="grid-2">'
        + _render_integration_rows(server_rows, "server")
        + '</div><div class="action-row" style="margin-top:18px"><button type="submit" id="serverSaveBtn">保存服务配置</button></div></form></section>'
        + "</div>"
        + '<div id="settings-panel-prompt" role="tabpanel" class="settings-tab-panel" hidden '
        + 'aria-labelledby="settings-tab-prompt">'
        + '<section class="panel" id="analysis-prompt"><div class="panel-head"><div><h2>分析 Prompt 模板</h2>'
        + '<p class="panel-copy">user 模板中<strong>必须恰好一处</strong>占位符 '
        + html.escape("{{INPUT_JSON}}", quote=True)
        + '，保存时会替换为待分析批次 JSON。可添加多个 profile：填写「匹配 collectionRunId」后，当次采集 ID 一致时使用该配置；否则使用「全局默认 profile id」。</p>'
        + '</div></div>'
        + '<div class="ap-grid" style="display:grid;grid-template-columns:minmax(240px,280px) 1fr;gap:18px;margin-top:14px">'
        + '<aside class="ap-hints" style="font-size:.86rem;line-height:1.5;color:#444">'
        + '<div><strong>占位与契约</strong><ul style="margin:.4rem 0;padding-left:1.1rem" id="apHintsList"></ul></div>'
        + '<div style="margin-top:12px"><strong>输入 JSON 顶层键</strong><pre id="apInputKeys" class="code-block" style="font-size:.78rem;white-space:pre-wrap"></pre></div>'
        + '<div style="margin-top:12px"><strong>建议模型输出顶级键</strong><pre id="apOutputKeys" class="code-block" style="font-size:.78rem;white-space:pre-wrap"></pre></div>'
        + '</aside>'
        + '<div class="ap-editor">'
        + '<div class="field compact"><label for="ap_profile_select">当前编辑的 profile</label>'
        + '<select id="ap_profile_select"></select>'
        + '<div class="hint">切换选项前，会先把表单内容写回当前 profile。</div></div>'
        + '<div class="grid-2" style="margin-top:10px">'
        + '<div class="field compact"><label for="ap_profile_id">profile id</label><input id="ap_profile_id" type="text" autocomplete="off" /></div>'
        + '<div class="field compact"><label for="ap_label">显示名称</label><input id="ap_label" type="text" autocomplete="off" /></div>'
        + '</div>'
        + '<div class="field compact" style="margin-top:10px"><label for="ap_match_run">匹配 collectionRunId（可选）</label>'
        + '<input id="ap_match_run" type="text" placeholder="留空=仅能通过默认项命中" autocomplete="off" /></div>'
        + '<div class="field compact" style="margin-top:10px"><label for="ap_default_profile">全局默认 profile id</label>'
        + '<input id="ap_default_profile" type="text" autocomplete="off" /></div>'
        + '<div class="field compact" style="margin-top:10px"><label><input type="checkbox" id="ap_strict" /> 严格要求 user 模板中出现全部建议输出键名（缺则无法保存）</label></div>'
        + '<div class="field compact" style="margin-top:14px"><label for="ap_system">System prompt</label>'
        + '<textarea id="ap_system" rows="8" style="width:100%;font-family:ui-monospace,monospace;font-size:.82rem"></textarea></div>'
        + '<div class="field compact" style="margin-top:14px"><label for="ap_user">User 模板</label>'
        + '<textarea id="ap_user" rows="16" style="width:100%;font-family:ui-monospace,monospace;font-size:.82rem"></textarea></div>'
        + '<div class="action-row" style="margin-top:14px;display:flex;flex-wrap:wrap;gap:10px">'
        + '<button type="button" class="btn secondary" id="apBtnAdd">新增 profile</button>'
        + '<button type="button" class="btn secondary" id="apBtnRemove">删除当前 profile</button>'
        + '<button type="button" class="btn secondary" id="apBtnFactory">恢复出厂模板</button>'
        + '<button type="button" class="btn secondary" id="apBtnPreview">展开预览（不调模型）</button>'
        + '<button type="button" class="btn" id="apBtnSave">保存 Prompt 配置</button>'
        + '</div>'
        + '<div id="ap_feedback" class="field-note" style="margin-top:12px;white-space:pre-wrap"></div>'
        + '<details style="margin-top:14px"><summary>预览展开后的 User Prompt</summary><pre id="ap_preview_out" class="code-block" style="max-height:260px;overflow:auto;font-size:.75rem"></pre></details>'
        + '</div></div></section>'
        + "</div>"
        + "</div>"
        + '<section class="panel settings-result-strip" style="margin-top:18px"><div class="panel-head"><div><h2>提交结果</h2>'
        + '<p class="panel-copy">保存成功后回显服务端响应（敏感值仍保持脱敏）。</p></div></div><pre id="result" class="code-block">等待保存</pre></section>'
    )

    script_html = """<script>
const telegramForm = document.getElementById('telegramSettingsForm');
const serverForm = document.getElementById('serverSettingsForm');
const telegramSaveBtn = document.getElementById('telegramSaveBtn');
const serverSaveBtn = document.getElementById('serverSaveBtn');
const result = document.getElementById('result');
let oaCatalogItems = [];

(function initSettingsTabs() {
  const tablist = document.querySelector('.settings-tablist[role="tablist"]');
  if (!tablist) return;
  const tabs = Array.from(tablist.querySelectorAll('[data-settings-tab]'));
  const keys = ['llm', 'telegram', 'server', 'prompt'];
  const panels = {};
  keys.forEach((k) => {
    panels[k] = document.getElementById('settings-panel-' + k);
  });

  function hashToKey() {
    const raw = (window.location.hash || '').replace(/^#/, '');
    if (!raw) return 'llm';
    if (raw === 'analysis-prompt' || raw === 'settings-prompt') return 'prompt';
    if (raw === 'settings-llm') return 'llm';
    if (raw === 'settings-telegram') return 'telegram';
    if (raw === 'settings-server') return 'server';
    if (raw === 'settings-runtime') return 'llm';
    return 'llm';
  }

  function hashForKey(key) {
    if (key === 'prompt') return '#analysis-prompt';
    return '#settings-' + key;
  }

  function selectSettingsTab(key, opts) {
    const o = opts || {};
    const updateHash = o.updateHash !== false;
    if (!keys.includes(key)) key = 'llm';
    tabs.forEach((btn) => {
      const active = btn.getAttribute('data-settings-tab') === key;
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
      btn.tabIndex = active ? 0 : -1;
    });
    keys.forEach((k) => {
      const panel = panels[k];
      if (!panel) return;
      panel.hidden = k !== key;
    });
    if (updateHash && history.replaceState) {
      const want = hashForKey(key);
      if (window.location.hash !== want) {
        history.replaceState(null, '', want);
      }
    }
    if (o.scrollPrompt) {
      window.setTimeout(() => {
        document.getElementById('analysis-prompt')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 200);
    }
  }

  tablist.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-settings-tab]');
    if (!btn || !tablist.contains(btn)) return;
    selectSettingsTab(btn.getAttribute('data-settings-tab'), { updateHash: true, scrollPrompt: false });
  });

  window.addEventListener('hashchange', () => {
    const key = hashToKey();
    selectSettingsTab(key, { updateHash: false, scrollPrompt: key === 'prompt' });
  });

  const initial = hashToKey();
  selectSettingsTab(initial, {
    updateHash: false,
    scrollPrompt: initial === 'prompt',
  });
  window.selectSettingsTab = selectSettingsTab;
})();

function isUserEditing(el) {
  return document.activeElement === el || el.dataset.dirty === '1';
}

function markFormDirtyOnInput(form) {
  for (const el of form.querySelectorAll('input[name], textarea[name], select[name]')) {
    el.addEventListener('input', () => {
      el.dataset.dirty = '1';
    });
  }
}

function clearFormDirty(form) {
  for (const el of form.querySelectorAll('input[name], textarea[name], select[name]')) {
    delete el.dataset.dirty;
  }
}

function applyIntegrationSettingsToForm(form, settings, options = {}) {
  const allowInputSync = Boolean(options.allowInputSync);
  for (const [key, info] of Object.entries(settings || {})) {
    const el = form.querySelector('[name="' + key + '"]');
    if (!el) continue;
    const value = String((info && info.value) || '');
    if (allowInputSync && !isUserEditing(el) && el.value !== value) {
      el.value = value;
    }
    const statusNode = el.closest('.field')?.querySelector('.meta');
    if (statusNode && info) {
      statusNode.textContent = '当前状态：' + (info.configured ? '已配置' : '未配置');
    }
  }
}

function showIntegrationResult(message, kind) {
  if (!result) return;
  result.textContent = message;
  if (kind === 'error') {
    result.style.color = '#b42318';
    result.style.fontWeight = '600';
  } else if (kind === 'success') {
    result.style.color = '#14804A';
    result.style.fontWeight = '600';
  } else {
    result.style.color = '';
    result.style.fontWeight = '';
  }
  result.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function showSettingsToast(message, kind) {
  const host = document.getElementById('settingsToastHost');
  if (!host) return;
  const el = document.createElement('div');
  el.className = 'settings-toast' + (kind === 'error' ? ' is-error' : kind === 'success' ? ' is-success' : '');
  el.textContent = message;
  host.appendChild(el);
  requestAnimationFrame(function () { el.classList.add('is-visible'); });
  const ms = kind === 'error' ? 5600 : 4000;
  setTimeout(function () {
    el.classList.remove('is-visible');
    setTimeout(function () { el.remove(); }, 280);
  }, ms);
}

async function syncIntegrationSettingsFromServer(options = {}) {
  const allowInputSync = Boolean(options.allowInputSync);
  try {
    const resp = await fetch('/settings/integrations');
    if (!resp.ok) return;
    const data = await resp.json();
    if (!data || !data.settings) return;
    applyIntegrationSettingsToForm(telegramForm, data.settings, {allowInputSync});
    if (serverForm) applyIntegrationSettingsToForm(serverForm, data.settings, {allowInputSync});
    hydrateOpenAiCatalogUi(data);
  } catch (error) {}
}

function fillOaModelSelectForProvider(providerId, items, activeModel) {
  const modelSel = document.getElementById('oaModelSelect');
  if (!modelSel) return;
  modelSel.innerHTML = '';
  const ph = document.createElement('option');
  ph.value = '';
  ph.textContent = '请选择模型…';
  modelSel.appendChild(ph);
  if (!providerId) return;
  const item = items.find(function (it) { return it.id === providerId; });
  if (!item) return;
  const models = Array.isArray(item.models) ? item.models : [];
  models.forEach(function (m) {
    const opt = document.createElement('option');
    opt.value = m;
    opt.textContent = m;
    modelSel.appendChild(opt);
  });
  if (activeModel) {
    for (let i = 0; i < modelSel.options.length; i++) {
      if (modelSel.options[i].value === activeModel) {
        modelSel.selectedIndex = i;
        break;
      }
    }
  }
}

function hydrateOpenAiCatalogUi(data) {
  if (!data) return;
  const active = data.openaiActive || {};
  const items = (data.openaiCatalog && data.openaiCatalog.items) ? data.openaiCatalog.items : [];
  oaCatalogItems = items;
  const cur = document.getElementById('oaCurrentModel');
  if (cur) {
    if (active.configured && active.model) {
      cur.textContent = active.model + '（网关：' + (active.baseURL || '') + '）';
    } else {
      cur.textContent = '尚未配置或未选择模型';
    }
  }
  const providerSel = document.getElementById('oaProviderSelect');
  if (providerSel) {
    providerSel.innerHTML = '';
    const ph = document.createElement('option');
    ph.value = '';
    ph.textContent = '请选择 Provider…';
    providerSel.appendChild(ph);
    items.forEach(function (it) {
      const opt = document.createElement('option');
      opt.value = it.id;
      opt.textContent = String(it.baseURL || it.id || '未命名网关');
      providerSel.appendChild(opt);
    });
    const pid = active.providerId || '';
    if (pid) {
      for (let i = 0; i < providerSel.options.length; i++) {
        if (providerSel.options[i].value === pid) {
          providerSel.selectedIndex = i;
          break;
        }
      }
    }
    fillOaModelSelectForProvider(providerSel.value, items, active.model || '');
  }
  renderOaCatalogCards(items, active);
}

function renderOaCatalogCards(items, active) {
  const host = document.getElementById('oaCatalogCards');
  if (!host) return;
  host.innerHTML = '';
  if (!items.length) {
    host.innerHTML = '<p class="field-note" style="margin:0">暂无已保存网关，请点击「增加模型（网关）」。</p>';
    return;
  }
  items.forEach(function (it) {
    const models = Array.isArray(it.models) ? it.models : [];
    const isActive = active && active.providerId === it.id && active.model;
    const card = document.createElement('div');
    card.className = 'oa-card';
    card.style.cssText = 'border:1px solid rgba(15,23,42,.1);border-radius:14px;padding:14px 16px;background:rgba(255,255,255,.85)';
    const head = document.createElement('div');
    head.style.cssText = 'display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:8px';
    const left = document.createElement('div');
    left.innerHTML = '<strong style="font-size:.95rem">网关</strong>' + (isActive ? '<span style="font-size:.78rem;color:#14804A;font-weight:700;margin-left:8px">当前使用</span>' : '');
    const btns = document.createElement('div');
    btns.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap';
    const b1 = document.createElement('button');
    b1.type = 'button';
    b1.className = 'btn secondary oa-refresh';
    b1.setAttribute('data-id', it.id);
    b1.textContent = '刷新模型';
    const b2 = document.createElement('button');
    b2.type = 'button';
    b2.className = 'btn secondary oa-del';
    b2.setAttribute('data-id', it.id);
    b2.style.color = '#b42318';
    b2.textContent = '删除';
    btns.appendChild(b1);
    btns.appendChild(b2);
    head.appendChild(left);
    head.appendChild(btns);
    const url = document.createElement('div');
    url.className = 'field-note';
    url.style.cssText = 'margin-top:8px;word-break:break-all';
    url.textContent = String(it.baseURL || '');
    const lab = document.createElement('div');
    lab.style.cssText = 'margin-top:10px;font-size:.88rem;color:#444';
    lab.innerHTML = '<strong>模型</strong>';
    const ul = document.createElement('ul');
    ul.style.cssText = 'margin:6px 0 0;padding-left:1.2rem;display:flex;flex-wrap:wrap;gap:6px;max-height:200px;overflow-y:auto';
    if (models.length) {
      models.forEach(function (m) {
        const li = document.createElement('li');
        li.style.cssText = 'margin:2px 0;font-family:ui-monospace,monospace;font-size:.85rem;line-height:1';
        li.textContent = String(m);
        ul.appendChild(li);
      });
    } else {
      const li = document.createElement('li');
      li.className = 'field-note';
      li.style.listStyle = 'none';
      li.textContent = '暂无模型列表，请刷新。';
      ul.appendChild(li);
    }
    card.appendChild(head);
    card.appendChild(url);
    card.appendChild(lab);
    card.appendChild(ul);
    host.appendChild(card);
  });
}

function oaShowModalErr(msg) {
  const el = document.getElementById('oaModalErr');
  if (!el) return;
  if (msg) {
    el.textContent = msg;
    el.style.display = 'block';
  } else {
    el.textContent = '';
    el.style.display = 'none';
  }
}

function oaOpenModal() {
  const m = document.getElementById('oaModal');
  if (!m) return;
  oaShowModalErr('');
  const b = document.getElementById('oaInBase');
  const k = document.getElementById('oaInKey');
  if (b) b.value = '';
  if (k) k.value = '';
  m.style.display = 'flex';
  m.setAttribute('aria-hidden', 'false');
}

function oaCloseModal() {
  const m = document.getElementById('oaModal');
  if (!m) return;
  m.style.display = 'none';
  m.setAttribute('aria-hidden', 'true');
}

(function initOpenAiCatalogUi() {
  const btnAdd = document.getElementById('oaBtnAddGateway');
  const btnTest = document.getElementById('oaBtnTestModel');
  const btnSw = document.getElementById('oaBtnSwitchModel');
  const providerSel = document.getElementById('oaProviderSelect');
  const bd = document.getElementById('oaModalBackdrop');
  const bc = document.getElementById('oaModalCancel');
  const bx = document.getElementById('oaModalClose');
  const bs = document.getElementById('oaModalSubmit');
  const cards = document.getElementById('oaCatalogCards');
  if (btnAdd) btnAdd.addEventListener('click', () => oaOpenModal());
  if (bd) bd.addEventListener('click', oaCloseModal);
  if (bc) bc.addEventListener('click', oaCloseModal);
  if (bx) bx.addEventListener('click', oaCloseModal);
  if (bs) {
    bs.addEventListener('click', async () => {
      oaShowModalErr('');
      const baseEl = document.getElementById('oaInBase');
      const keyEl = document.getElementById('oaInKey');
      const baseurl = baseEl ? String(baseEl.value || '').trim() : '';
      const key = keyEl ? String(keyEl.value || '').trim() : '';
      if (!baseurl || !key) {
        oaShowModalErr('请填写 Base URL 与 API Key');
        return;
      }
      bs.disabled = true;
      try {
        const resp = await fetch('/settings/integrations/openai/catalog', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ baseurl: baseurl, key: key }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || data.ok === false) {
          oaShowModalErr(data.error || ('HTTP ' + resp.status));
          return;
        }
        oaCloseModal();
        showIntegrationResult('已添加网关并拉取模型列表。', 'success');
        await syncIntegrationSettingsFromServer({ allowInputSync: true });
      } catch (e) {
        oaShowModalErr(String(e));
      } finally {
        bs.disabled = false;
      }
    });
  }
  if (providerSel) {
    providerSel.addEventListener('change', function () {
      fillOaModelSelectForProvider(providerSel.value, oaCatalogItems, '');
    });
  }
  if (btnTest) {
    btnTest.addEventListener('click', async () => {
      const modelSel = document.getElementById('oaModelSelect');
      if (!providerSel || !providerSel.value || !modelSel || !modelSel.value) {
        showSettingsToast('请先选择 Provider 与模型。', 'error');
        return;
      }
      const body = { providerId: providerSel.value, model: modelSel.value };
      btnTest.disabled = true;
      try {
        const resp = await fetch('/settings/integrations/openai/test-model', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || data.ok === false) {
          showSettingsToast('测试失败：' + (data.error || ('HTTP ' + resp.status)), 'error');
          return;
        }
        const hint = data.snippet ? (' 回复片段：' + String(data.snippet)) : '';
        showSettingsToast('测试成功：所选模型可正常调用。' + hint, 'success');
      } catch (e) {
        showSettingsToast(String(e), 'error');
      } finally {
        btnTest.disabled = false;
      }
    });
  }
  if (btnSw) {
    btnSw.addEventListener('click', async () => {
      const modelSel = document.getElementById('oaModelSelect');
      if (!providerSel || !providerSel.value || !modelSel || !modelSel.value) {
        showIntegrationResult('请先选择 Provider 与模型。', 'error');
        return;
      }
      const body = { providerId: providerSel.value, model: modelSel.value };
      btnSw.disabled = true;
      try {
        const resp = await fetch('/settings/integrations/openai/active', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ providerId: body.providerId, model: body.model }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || data.ok === false) {
          showIntegrationResult('切换失败：' + (data.error || ('HTTP ' + resp.status)), 'error');
          return;
        }
        showIntegrationResult('已切换当前使用模型。', 'success');
        await syncIntegrationSettingsFromServer({ allowInputSync: true });
      } catch (e) {
        showIntegrationResult(String(e), 'error');
      } finally {
        btnSw.disabled = false;
      }
    });
  }
  if (cards) {
    cards.addEventListener('click', async (e) => {
      const t = e.target;
      if (!t || !t.closest) return;
      const rid = t.closest('.oa-refresh');
      const del = t.closest('.oa-del');
      if (rid) {
        const id = rid.getAttribute('data-id');
        if (!id) return;
        rid.disabled = true;
        try {
          const resp = await fetch('/settings/integrations/openai/catalog/' + encodeURIComponent(id) + '/refresh-models', { method: 'POST' });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok || data.ok === false) {
            showIntegrationResult('刷新失败：' + (data.error || ('HTTP ' + resp.status)), 'error');
            return;
          }
          showIntegrationResult('模型列表已更新。', 'success');
          await syncIntegrationSettingsFromServer({ allowInputSync: true });
        } catch (err) {
          showIntegrationResult(String(err), 'error');
        } finally {
          rid.disabled = false;
        }
      } else if (del) {
        const id = del.getAttribute('data-id');
        if (!id || !window.confirm('确定删除该网关配置？')) return;
        del.disabled = true;
        try {
          const resp = await fetch('/settings/integrations/openai/catalog/' + encodeURIComponent(id), { method: 'DELETE' });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok || data.ok === false) {
            showIntegrationResult('删除失败：' + (data.error || ('HTTP ' + resp.status)), 'error');
            return;
          }
          showIntegrationResult('已删除。', 'success');
          await syncIntegrationSettingsFromServer({ allowInputSync: true });
        } catch (err) {
          showIntegrationResult(String(err), 'error');
        } finally {
          del.disabled = false;
        }
      }
    });
  }
})();

async function submitIntegrationForm(form, saveBtn, title) {
  saveBtn.disabled = true;
  showIntegrationResult('保存' + title + '中...', 'info');
  const payload = {};
  for (const el of form.querySelectorAll('input[name], textarea[name], select[name]')) {
    const value = String(el.value || '').trim();
    if (!value) continue;
    if (el.dataset.sensitive === '1' && value === '***') continue;
    payload[el.name] = value;
  }
  if (Object.keys(payload).length === 0) {
    showIntegrationResult('没有需要更新的' + title + '字段。', 'info');
    saveBtn.disabled = false;
    return;
  }
  try {
    const resp = await fetch('/settings/integrations', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    let data = {};
    try {
      data = await resp.json();
    } catch (_parseErr) {
      showIntegrationResult('保存失败：无法解析服务端响应（HTTP ' + resp.status + '）', 'error');
      return;
    }
    if (!resp.ok || data.ok === false) {
      const err = data && data.error ? String(data.error) : ('HTTP ' + resp.status);
      showIntegrationResult('保存失败：' + err + '\\n' + JSON.stringify(data || {}, null, 2), 'error');
      return;
    }
    showIntegrationResult('保存成功。\\n' + JSON.stringify(data, null, 2), 'success');
    clearFormDirty(form);
    if (data && data.current) {
      applyIntegrationSettingsToForm(form, data.current, {allowInputSync: true});
    }
  } catch (error) {
    showIntegrationResult(String(error), 'error');
  } finally {
    saveBtn.disabled = false;
  }
}

telegramForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  await submitIntegrationForm(telegramForm, telegramSaveBtn, 'Telegram 配置');
});

serverForm?.addEventListener('submit', async (event) => {
  event.preventDefault();
  await submitIntegrationForm(serverForm, serverSaveBtn, '服务配置');
});

markFormDirtyOnInput(telegramForm);
if (serverForm) markFormDirtyOnInput(serverForm);

/* 首次进入设置页拉取集成状态与 OpenAI 目录；LLM 相关变更后再 GET 见各按钮成功回调。 */
syncIntegrationSettingsFromServer();

(function analysisPromptEditor() {
  const sel = document.getElementById('ap_profile_select');
  const apId = document.getElementById('ap_profile_id');
  const apLabel = document.getElementById('ap_label');
  const apMatch = document.getElementById('ap_match_run');
  const apDefault = document.getElementById('ap_default_profile');
  const apStrict = document.getElementById('ap_strict');
  const apSystem = document.getElementById('ap_system');
  const apUser = document.getElementById('ap_user');
  const apFb = document.getElementById('ap_feedback');
  const apPrev = document.getElementById('ap_preview_out');
  const hintsList = document.getElementById('apHintsList');
  const apInputKeys = document.getElementById('apInputKeys');
  const apOutputKeys = document.getElementById('apOutputKeys');
  if (!sel || !apUser) return;

  let apPack = null;
  let apFactory = null;
  let apHints = null;
  let apIdx = 0;

  function deepClone(o) {
    return JSON.parse(JSON.stringify(o));
  }

  function apCurrent() {
    return (apPack && apPack.profiles && apPack.profiles[apIdx]) || null;
  }

  function writeFormToProfile() {
    const p = apCurrent();
    if (!p || !apPack) return;
    p.id = String(apId.value || '').trim() || p.id;
    p.label = String(apLabel.value || '').trim() || p.label;
    p.matchCollectionRunId = String(apMatch.value || '').trim();
    p.systemPrompt = apSystem.value || '';
    p.userTemplate = apUser.value || '';
    p.strictOutputKeys = Boolean(apStrict.checked);
    apPack.defaultProfileId = String(apDefault.value || '').trim() || apPack.defaultProfileId;
  }

  function fillFormFromProfile() {
    const p = apCurrent();
    if (!p) return;
    apId.value = p.id || '';
    apLabel.value = p.label || '';
    apMatch.value = p.matchCollectionRunId || '';
    apDefault.value = apPack.defaultProfileId || '';
    apStrict.checked = Boolean(p.strictOutputKeys);
    apSystem.value = p.systemPrompt || '';
    apUser.value = p.userTemplate || '';
  }

  function rebuildSelect() {
    const prev = apCurrent() ? apCurrent().id : '';
    sel.innerHTML = '';
    (apPack.profiles || []).forEach((p, i) => {
      const opt = document.createElement('option');
      opt.value = String(i);
      opt.textContent = (p.label || p.id || 'profile') + ' [' + (p.id || '') + ']';
      sel.appendChild(opt);
    });
    let nextIdx = 0;
    (apPack.profiles || []).forEach((p, i) => {
      if (p && p.id === prev) nextIdx = i;
    });
    apIdx = Math.min(nextIdx, Math.max(0, (apPack.profiles || []).length - 1));
    sel.value = String(apIdx);
  }

  function renderHints() {
    if (!hintsList || !apHints) return;
    hintsList.innerHTML = '';
    const li = (t) => {
      const n = document.createElement('li');
      n.textContent = t;
      hintsList.appendChild(n);
    };
    li(String(apHints.requiredPlaceholderNote || ''));
    if (apHints.uiNote) li(String(apHints.uiNote));
    if (apInputKeys) apInputKeys.textContent = (apHints.inputPayloadTopLevelKeys || []).join(', ');
    if (apOutputKeys) apOutputKeys.textContent = (apHints.recommendedOutputKeys || []).join(', ');
  }

  async function loadAp() {
    try {
      const resp = await fetch('/settings/analysis-prompt');
      const data = await resp.json();
      if (!data || !data.ok) throw new Error(data && data.error || '加载失败');
      apPack = deepClone(data.pack);
      apFactory = data.factoryDefaults;
      apHints = data.hints || {};
      apIdx = 0;
      renderHints();
      rebuildSelect();
      fillFormFromProfile();
      apFb.textContent = '';
      apFb.style.color = '';
    } catch (e) {
      apFb.textContent = String(e);
      apFb.style.color = '#b42318';
    }
  }

  sel.addEventListener('change', () => {
    writeFormToProfile();
    apIdx = Math.min(Math.max(0, Number(sel.value) || 0), (apPack.profiles || []).length - 1);
    fillFormFromProfile();
  });

  document.getElementById('apBtnSave')?.addEventListener('click', async () => {
    writeFormToProfile();
    const btn = document.getElementById('apBtnSave');
    btn.disabled = true;
    apFb.textContent = '保存中...';
    apFb.style.color = '#6e6e73';
    try {
      const resp = await fetch('/settings/analysis-prompt', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ pack: apPack }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        apFb.textContent = '保存失败（HTTP ' + resp.status + '）：' + String((data && data.error) || JSON.stringify(data));
        apFb.style.color = '#b42318';
        return;
      }
      if (!data.ok) {
        const err = (data.errors || []).join('\\n') || data.error || '保存失败';
        apFb.textContent = err;
        apFb.style.color = '#b42318';
        return;
      }
      apPack = deepClone(data.pack);
      apFb.textContent = (data.warnings && data.warnings.length)
        ? ('保存成功。警告：\\n' + data.warnings.join('\\n'))
        : '保存成功。';
      apFb.style.color = '#14804A';
      rebuildSelect();
      fillFormFromProfile();
      result.textContent = JSON.stringify(data, null, 2);
    } catch (e) {
      apFb.textContent = '保存失败：' + String(e);
      apFb.style.color = '#b42318';
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('apBtnFactory')?.addEventListener('click', () => {
    if (!window.confirm('确定用出厂模板覆盖当前编辑器中的配置？（未点保存不会写入服务端）')) return;
    apPack = deepClone(apFactory);
    apIdx = 0;
    rebuildSelect();
    fillFormFromProfile();
    apFb.textContent = '已载入出厂模板到编辑器，如需持久化请点击保存。';
    apFb.style.color = '#6e6e73';
  });

  document.getElementById('apBtnAdd')?.addEventListener('click', () => {
    writeFormToProfile();
    const base = (apFactory && apFactory.profiles && apFactory.profiles[0]) ? deepClone(apFactory.profiles[0]) : deepClone(apPack.profiles[0]);
    base.id = 'p-' + Date.now().toString(36);
    base.label = '新配置';
    base.matchCollectionRunId = '';
    apPack.profiles.push(base);
    apIdx = apPack.profiles.length - 1;
    rebuildSelect();
    fillFormFromProfile();
    apFb.textContent = '已新增 profile，请修改 id / 匹配规则后保存。';
    apFb.style.color = '#6e6e73';
  });

  document.getElementById('apBtnRemove')?.addEventListener('click', () => {
    if (!apPack || apPack.profiles.length <= 1) {
      apFb.textContent = '至少保留一个 profile。';
      apFb.style.color = '#b42318';
      return;
    }
    writeFormToProfile();
    apPack.profiles.splice(apIdx, 1);
    if (apPack.defaultProfileId && !apPack.profiles.some((p) => p.id === apPack.defaultProfileId)) {
      apPack.defaultProfileId = apPack.profiles[0].id;
    }
    apIdx = Math.min(apIdx, apPack.profiles.length - 1);
    rebuildSelect();
    fillFormFromProfile();
    apFb.textContent = '已删除当前 profile（未保存则服务端不变）。';
    apFb.style.color = '#6e6e73';
  });

  document.getElementById('apBtnPreview')?.addEventListener('click', async () => {
    writeFormToProfile();
    const p = apCurrent();
    if (!p) return;
    apFb.textContent = '生成预览...';
    apFb.style.color = '#6e6e73';
    try {
      const resp = await fetch('/settings/analysis-prompt/preview', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          profileId: p.id,
          systemPrompt: p.systemPrompt,
          userTemplate: p.userTemplate,
          strictOutputKeys: p.strictOutputKeys,
          sampleSource: 'latest',
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        apFb.textContent = '预览失败（HTTP ' + resp.status + '）：' + String((data && data.error) || JSON.stringify(data));
        apFb.style.color = '#b42318';
        return;
      }
      if (!data.ok) {
        apFb.textContent = (data.errors || []).join('\\n') || data.error || '预览失败';
        apFb.style.color = '#b42318';
        return;
      }
      apFb.textContent = (data.warnings && data.warnings.length)
        ? ('预览成功（sample=' + (data.sampleUsed || '') + '）。警告：\\n' + data.warnings.join('\\n'))
        : ('预览成功（sample=' + (data.sampleUsed || '') + '）。');
      apFb.style.color = '#14804A';
      apPrev.textContent = data.renderedUserPrompt || '';
    } catch (e) {
      apFb.textContent = '预览失败：' + String(e);
      apFb.style.color = '#b42318';
    }
  });

  loadAp();
})();
</script>"""

    settings_extra_css = (
        ".label-current{margin-left:8px;color:#6e6e73;font-weight:500;font-size:.9em}"
        ".settings-shell{margin-top:2px}"
        ".oa-modal{position:fixed;inset:0;z-index:100;display:flex;align-items:center;justify-content:center;"
        "padding:0;overflow-y:auto;-webkit-overflow-scrolling:touch}"
        ".oa-modal-backdrop{position:fixed;inset:0;background:rgba(15,23,42,.45)}"
        ".oa-modal-panel{position:relative;z-index:1;height:100vh;max-height:100vh;max-width:480px;width:100%;"
        "margin:0 auto;border-radius:16px;background:#fff;border:1px solid rgba(15,23,42,.1);"
        "box-shadow:0 24px 60px rgba(15,23,42,.2);display:flex;flex-direction:column;overflow:hidden;box-sizing:border-box}"
        ".oa-modal-head{display:flex;align-items:center;justify-content:space-between;flex-shrink:0;padding:16px 18px;"
        "border-bottom:1px solid rgba(15,23,42,.08)}"
        ".oa-modal-close{border:none;background:transparent;font-size:1.5rem;line-height:1;cursor:pointer;color:#6e6e73}"
        ".oa-modal-body{flex:1 1 auto;min-height:0;overflow-y:auto;padding:16px 18px 18px}"
        ".settings-tablist{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:16px;padding-bottom:12px;"
        "border-bottom:1px solid rgba(15,23,42,.08)}"
        ".settings-tab{font:inherit;padding:8px 14px;border-radius:8px;border:1px solid rgba(15,23,42,.1);"
        "background:rgba(255,255,255,.72);cursor:pointer;color:var(--muted);font-size:.92rem;line-height:1.2}"
        ".settings-tab:hover{background:rgba(255,255,255,.92)}"
        ".settings-tab[aria-selected=\"true\"]{color:var(--text);border-color:rgba(9,105,218,.4);"
        "background:rgba(240,249,255,.95);font-weight:600}"
        "@media(max-width:560px){.settings-tablist{gap:6px}.settings-tab{padding:7px 10px;font-size:.86rem}}"
        "@media(max-width:900px){.ap-grid{grid-template-columns:1fr!important}}"
        ".settings-toast-host{position:fixed;right:16px;bottom:20px;z-index:120;display:flex;flex-direction:column;"
        "gap:8px;align-items:flex-end;pointer-events:none;max-width:min(420px,calc(100vw - 32px))}"
        ".settings-toast{pointer-events:auto;padding:12px 16px;border-radius:12px;font-size:.92rem;line-height:1.45;"
        "font-weight:600;box-shadow:0 12px 36px rgba(15,23,42,.18);border:1px solid rgba(15,23,42,.1);opacity:0;"
        "transform:translateY(10px);transition:opacity .24s ease,transform .24s ease}"
        ".settings-toast.is-visible{opacity:1;transform:translateY(0)}"
        ".settings-toast.is-success{background:rgba(232,246,239,.98);color:#0d5728;border-color:rgba(22,121,75,.28)}"
        ".settings-toast.is-error{background:rgba(254,242,242,.98);color:#7f1d1d;border-color:rgba(180,35,24,.25)}"
    )

    return _render_page_document(
        title="设置",
        nav_html=nav_html,
        eyebrow="Settings",
        heading="设置",
        subtitle="服务（上报地址）、集成与大模型、Telegram 与分析 Prompt；轮询间隔、抓取默认等数值运行参数请在「定时任务」页保存。",
        body_html=body_html,
        extra_css=settings_extra_css,
        script_html=script_html,
        post_main_html=oa_modal_html + settings_toast_host_html,
    )


def render_analysis_html(
    *,
    analysis_db_path: str,
    nav_html: str,
  total: int,
  row_count: int,
  limit: int,
  offset: int,
  nav_pager_html: str,
    rows: Iterable[Any],
    status: Dict[str, Any],
    llm_ready: bool,
    telegram_push_ready: bool,
    normalize_analysis_report: Callable[[Dict[str, Any]], Dict[str, Any]],
    render_object_list: Callable[[Iterable[Any], Iterable[str]], str],
    render_string_list: Callable[[Iterable[Any]], str],
    render_notable_items: Callable[[Iterable[Any]], str],
    format_datetime_local: Callable[[Optional[str]], str],
) -> str:
    analysis_extra_css = """
    .page-shell{max-width:1328px;padding-top:14px;padding-bottom:96px}
    #analysisSummaryGrid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin-bottom:6px}
    #analysisSummaryGrid .summary-card{padding:8px 10px;gap:0;display:flex;flex-direction:column;justify-content:flex-start;min-height:auto;height:auto}
    #analysisSummaryGrid .summary-card .label{display:block;font-size:.7rem;color:#999;font-weight:400;margin-bottom:2px}
    #analysisSummaryGrid .summary-card .value{font-size:1.1rem;line-height:.95;font-weight:600}
    #analysisSummaryGrid .summary-card .sub{display:none}
    #analysisSummaryGrid .summary-card.textual .value{font-size:1.1rem;line-height:.95}
    #analysisControlsCard{position:relative;padding:8px 10px !important}
    #analysisControlsCard .label{display:block;font-size:.7rem;color:#999;margin-bottom:4px}
    #analysisControlsCard .sub{display:none}
    #analysisControlsCard .control-actions{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:3px;margin:0}
    #analysisControlsCard .control-actions .btn{padding:4px 6px;border-radius:5px;font-size:.75rem;line-height:1;height:auto;white-space:nowrap}
    #analysisControlsCard .control-actions .btn.secondary{background:rgba(255,255,255,.85)}
    #analysisControlsCard #manualAnalysisStatus{position:absolute;top:2px;right:2px;width:14px;height:14px}
    #analysisHistoryCard{gap:0}
    #analysisHistoryCard .value{font-size:1.05rem;line-height:.9;font-weight:600}
    .analysis-meta{margin:0 0 12px;font-size:.88rem;line-height:1.45}
    .analysis-runs{display:flex;flex-direction:column;gap:12px}
    .analysis-run{padding:18px 20px;margin:0}
    .analysis-run .run-head{gap:8px}
    .analysis-run .run-head-main{position:relative;padding-right:34px}
    .analysis-run .tg-badge{position:absolute;top:0;right:0;width:24px;height:24px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;background:#229ED9;color:#fff;box-shadow:0 4px 12px rgba(34,158,217,.35)}
    .analysis-run .tg-badge svg{width:14px;height:14px;display:block}
    .analysis-run .telegram-status{margin-top:6px;font-size:.86rem;line-height:1.4;color:var(--muted)}
    .analysis-run .telegram-status.sent{color:#16794b}
    .analysis-run .telegram-status.failed{color:#b42318}
    .analysis-run .telegram-status.skipped{color:#6e6e73}
    .analysis-run .run-head h2{margin:0;font-size:1.55rem;line-height:1}
    .analysis-run .muted{font-size:.86rem;line-height:1.45}
    .analysis-run .meta-row{margin-top:6px;font-size:.88rem;line-height:1.45}
    .analysis-sections{columns:2;column-gap:12px;margin-top:12px}
    .analysis-section{display:inline-block;width:100%;break-inside:avoid;margin:0 0 12px;padding:14px 16px;border-radius:12px;background:rgba(255,255,255,.56);border:1px solid rgba(15,23,42,.06);border-left-width:3px;border-left-color:rgba(15,23,42,.12)}
    .analysis-section h3{margin:0 0 8px;font-size:1.02rem;color:var(--muted)}
    .as-summary{background:rgba(248,250,255,.72);border-left-color:#0969da}.as-summary h3{color:#0557b8}
    .as-money{background:rgba(245,253,248,.7);border-left-color:#15803d}.as-money h3{color:#15693a}
    .as-airdrop{background:rgba(250,245,255,.7);border-left-color:#7c3aed}.as-airdrop h3{color:#6d31d4}
    .as-short{background:rgba(255,247,247,.7);border-left-color:#dc2626}.as-short h3{color:#b91c1c}
    .as-predict{background:rgba(255,252,244,.7);border-left-color:#d97706}.as-predict h3{color:#b45309}
    .as-action{background:rgba(245,250,255,.7);border-left-color:#0284c7}.as-action h3{color:#0369a1}
    .as-risk{background:rgba(255,249,245,.7);border-left-color:#ea580c}.as-risk h3{color:#c2410c}
    .as-notable{background:rgba(249,249,252,.72);border-left-color:#6366f1}.as-notable h3{color:#4f46e5}
    .analysis-section p{margin:0;font-size:.95rem;line-height:1.65}
    .analysis-section .card{padding:12px 13px;margin:.45rem 0;border-radius:10px}
    .analysis-section .muted{font-size:.84rem}
    .analysis-section ul,.analysis-section ol{margin:.35rem 0 .1rem;padding-left:1.1rem}
    .analysis-section li{margin:.22rem 0;line-height:1.52}
    @media (max-width:1280px){#analysisSummaryGrid{grid-template-columns:repeat(3,minmax(0,1fr))}}
    @media (max-width:980px){.analysis-sections{columns:1}.page-shell{max-width:1180px}#analysisSummaryGrid{grid-template-columns:repeat(2,minmax(0,1fr))}}
    @media (max-width:860px){#analysisSummaryGrid .summary-card{padding:12px 14px;min-height:auto}.analysis-run{padding:16px 16px}}
    @media (max-width:640px){#analysisSummaryGrid{grid-template-columns:1fr}}
    .analysis-meta{margin:0 0 12px;font-size:.88rem;line-height:1.45}
    .analysis-runs{display:flex;flex-direction:column;gap:12px}
    .analysis-run{padding:18px 20px;margin:0}
    .analysis-run .run-head{gap:8px}
    .analysis-run .run-head h2{margin:0;font-size:1.55rem;line-height:1}
    .analysis-run .muted{font-size:.86rem;line-height:1.45}
    .analysis-run .meta-row{margin-top:6px;font-size:.88rem;line-height:1.45}
    .analysis-sections{columns:2;column-gap:12px;margin-top:12px}
    .analysis-section{display:inline-block;width:100%;break-inside:avoid;margin:0 0 12px;padding:14px 16px;border-radius:12px;background:rgba(255,255,255,.56);border:1px solid rgba(15,23,42,.06);border-left-width:3px;border-left-color:rgba(15,23,42,.12)}
    .analysis-section h3{margin:0 0 8px;font-size:1.02rem;color:var(--muted)}
    .as-summary{background:rgba(248,250,255,.72);border-left-color:#0969da}.as-summary h3{color:#0557b8}
    .as-money{background:rgba(245,253,248,.7);border-left-color:#15803d}.as-money h3{color:#15693a}
    .as-airdrop{background:rgba(250,245,255,.7);border-left-color:#7c3aed}.as-airdrop h3{color:#6d31d4}
    .as-short{background:rgba(255,247,247,.7);border-left-color:#dc2626}.as-short h3{color:#b91c1c}
    .as-predict{background:rgba(255,252,244,.7);border-left-color:#d97706}.as-predict h3{color:#b45309}
    .as-action{background:rgba(245,250,255,.7);border-left-color:#0284c7}.as-action h3{color:#0369a1}
    .as-risk{background:rgba(255,249,245,.7);border-left-color:#ea580c}.as-risk h3{color:#c2410c}
    .as-notable{background:rgba(249,249,252,.72);border-left-color:#6366f1}.as-notable h3{color:#4f46e5}
    .analysis-section p{margin:0;font-size:.95rem;line-height:1.65}
    .analysis-section .card{padding:12px 13px;margin:.45rem 0;border-radius:10px}
    .analysis-section .muted{font-size:.84rem}
    .analysis-section ul,.analysis-section ol{margin:.35rem 0 .1rem;padding-left:1.1rem}
    .analysis-section li{margin:.22rem 0;line-height:1.52}
    @media (max-width:1280px){#analysisSummaryGrid{grid-template-columns:repeat(3,minmax(0,1fr))}}
    @media (max-width:980px){.analysis-sections{columns:1}.page-shell{max-width:1180px}#analysisSummaryGrid{grid-template-columns:repeat(2,minmax(0,1fr))}}
    @media (max-width:860px){#analysisSummaryGrid .summary-card{padding:15px 16px;min-height:auto}.analysis-run{padding:16px 16px}}
    @media (max-width:640px){#analysisSummaryGrid{grid-template-columns:1fr}}
    .analysis-llm-banner{margin-bottom:14px;border-color:rgba(217,119,6,.42)!important;background:rgba(255,251,235,.94)!important}
    .analysis-llm-banner p{margin:0;font-size:.95rem;line-height:1.58;color:var(--text)}
    .analysis-llm-banner a{font-weight:600;color:#0557b8;text-decoration:underline;text-underline-offset:2px}
    .modal-overlay{display:none;position:fixed;inset:0;background:rgba(0,0,0,.35);z-index:9999;align-items:center;justify-content:center}
    .modal-overlay.open{display:flex}
    .modal-box{background:#fff;border-radius:16px;padding:28px 28px 22px;width:100%;max-width:420px;box-shadow:0 8px 40px rgba(0,0,0,.18);position:relative}
    .modal-box.modal-box-wide{max-width:640px;max-height:88vh;overflow:auto}
    .modal-box h3{margin:0 0 18px;font-size:1.1rem;font-weight:600;color:#1d1d1f}
    .modal-field{margin-bottom:16px}
    .modal-field label{display:block;font-size:.88rem;color:#6e6e73;margin-bottom:5px}
    .modal-field input{width:100%;box-sizing:border-box;padding:9px 12px;border:1px solid #d1d5db;border-radius:9px;font-size:.97rem;color:#1d1d1f;outline:none}
    .modal-field input:focus{border-color:#0969da;box-shadow:0 0 0 3px rgba(9,105,218,.12)}
    .modal-field .hint{font-size:.8rem;color:#8e8e93;margin-top:4px}
    .time-split{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
    .time-split-item{display:flex;flex-direction:column;gap:4px}
    .time-split-item span{font-size:.78rem;color:#6e6e73}
    .modal-actions{display:flex;gap:10px;justify-content:flex-end;margin-top:20px}
    .modal-close-btn{position:absolute;top:14px;right:16px;background:none;border:none;cursor:pointer;font-size:1.2rem;color:#8e8e93;line-height:1;padding:4px 6px}
    .modal-overlay#xPublishModal{z-index:10050}
    #xPublishComposer{width:100%;box-sizing:border-box;min-height:220px;padding:14px 16px;border:1px solid rgba(15,23,42,.12);border-radius:12px;font-size:.95rem;line-height:1.55;white-space:pre-wrap;resize:vertical;background:rgba(255,255,255,.96);font-family:-apple-system,BlinkMacSystemFont,'SF Pro Text','Helvetica Neue',Arial,sans-serif}
    #xPublishComposer:focus{outline:none;border-color:rgba(9,105,218,.45);box-shadow:0 0 0 3px rgba(9,105,218,.12)}
    .xp-composer-head{display:flex;justify-content:space-between;align-items:baseline;gap:10px;margin-bottom:8px;flex-wrap:wrap}
    .xp-composer-head label{font-size:.9rem;font-weight:600;color:#1d1d1f}
    .xp-composer-hint{font-size:.78rem;color:#8e8e93;line-height:1.4}
    .xp-variants{display:none;margin:0 0 12px;padding:10px;border-radius:12px;background:rgba(240,249,255,.8);border:1px solid rgba(14,165,233,.22)}
    .xp-variant-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;margin-top:8px}
    .xp-variant-card{border:1px solid rgba(15,23,42,.12);border-radius:10px;background:rgba(255,255,255,.92);padding:10px;text-align:left;cursor:pointer;color:#1d1d1f;font:inherit;line-height:1.35}
    .xp-variant-card:hover{border-color:rgba(9,105,218,.4);box-shadow:0 6px 18px rgba(15,23,42,.08)}
    .xp-variant-card.is-active{border-color:#0969da;box-shadow:0 0 0 3px rgba(9,105,218,.12)}
    .xp-variant-title{font-weight:700;font-size:.84rem;margin-bottom:4px}
    .xp-variant-meta{font-size:.72rem;color:#6e6e73;margin-bottom:6px}
    .xp-variant-preview{font-size:.78rem;color:#3a3a3c;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;white-space:pre-wrap}
    .as-airdrop-head{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:8px;flex-wrap:wrap}
    .as-airdrop-head h3{margin:0;flex:1;min-width:0}
    .btn-tiny{padding:5px 11px;font-size:.78rem;border-radius:8px;border:1px solid rgba(15,23,42,.14);background:rgba(255,255,255,.92);cursor:pointer;font-weight:600;color:#1d1d1f}
    .btn-tiny:hover{background:#f3f4f6}
    .x-publish-disabled{font-size:.76rem;color:#8e8e93;white-space:nowrap;padding-top:4px}
    .x-publish-posted-stamp{display:none;margin-left:8px;padding:3px 9px;font-size:.65rem;font-weight:800;letter-spacing:.08em;color:#9a3412;border:2px solid rgba(154,52,18,.45);border-radius:4px;transform:rotate(-5deg);background:linear-gradient(180deg,rgba(255,251,235,.98),rgba(254,243,199,.92));vertical-align:middle;line-height:1.15;user-select:none;box-shadow:0 1px 0 rgba(255,255,255,.8) inset}
    .x-publish-posted-stamp.is-on{display:inline-block}
    .xp-modal-posted{margin-left:6px;vertical-align:middle}
    .xp-humanizer-panel{margin:12px 0 0;border:1px solid rgba(15,23,42,.1);border-radius:12px;background:rgba(248,250,252,.85);overflow:hidden}
    .xp-humanizer-panel>summary{cursor:pointer;padding:10px 14px;font-size:.88rem;font-weight:600;color:#1d1d1f;list-style:none;user-select:none}
    .xp-humanizer-panel>summary::-webkit-details-marker{display:none}
    .xp-humanizer-panel>summary::before{content:"▸ ";color:#6e6e73;font-weight:700}
    .xp-humanizer-panel[open]>summary::before{content:"▾ "}
    .xp-humanizer-body{padding:0 14px 14px;border-top:1px solid rgba(15,23,42,.06)}
    .xp-humanizer-label{display:block;font-size:.82rem;font-weight:600;color:#3a3a3c;margin:10px 0 6px}
    .xp-humanizer-ta{width:100%;box-sizing:border-box;min-height:120px;padding:12px 14px;border:1px solid rgba(15,23,42,.12);border-radius:10px;font-size:.9rem;line-height:1.5;resize:vertical;background:rgba(255,255,255,.96);font-family:inherit;white-space:pre-wrap}
    .xp-humanizer-ta:focus{outline:none;border-color:rgba(9,105,218,.45);box-shadow:0 0 0 3px rgba(9,105,218,.12)}
    .xp-humanizer-actions{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0;align-items:center}
    .xp-humanizer-status{font-size:.8rem;color:#6e6e73;min-height:1.2em;flex:1 1 100%}
    .xp-collapse-panel{margin:0 0 10px;border:1px solid rgba(15,23,42,.1);border-radius:12px;background:rgba(248,250,252,.85);overflow:hidden}
    .xp-collapse-panel>summary{cursor:pointer;padding:10px 14px;font-size:.88rem;font-weight:600;color:#1d1d1f;list-style:none;user-select:none}
    .xp-collapse-panel>summary::-webkit-details-marker{display:none}
    .xp-collapse-panel>summary::before{content:"▸ ";color:#6e6e73;font-weight:700}
    .xp-collapse-panel[open]>summary::before{content:"▾ "}
    .xp-collapse-body{padding:0 14px 14px;border-top:1px solid rgba(15,23,42,.06)}
    .xp-source-hint{margin:0 0 8px;font-size:.78rem;color:#6e6e73;line-height:1.45}
    .xp-source-pre{margin:0;max-height:280px;overflow:auto;padding:12px 14px;border:1px solid rgba(15,23,42,.1);border-radius:10px;background:rgba(255,255,255,.96);font-size:.8rem;line-height:1.45;white-space:pre-wrap;word-break:break-word;font-family:'SFMono-Regular',ui-monospace,Menlo,monospace;color:#1d1d1f}
.pager-dock{position:fixed;left:0;right:0;bottom:0;z-index:40;padding:10px 16px;border-top:1px solid rgba(15,23,42,.1);background:rgba(245,245,247,.92);backdrop-filter:blur(10px)}
    .pager-dock .pager{max-width:1180px;margin:0 auto;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
    .pager-dock .pager-item{display:inline-flex;align-items:center;justify-content:center;padding:8px 12px;border-radius:10px;border:1px solid rgba(15,23,42,.1);background:#fff;color:#1d1d1f;font-size:.9rem;font-weight:600}
    .pager-dock .pager-item.active{background:rgba(0,113,227,.1);border-color:rgba(0,113,227,.25);color:#0057b8}
    .pager-dock .pager-item.disabled{opacity:.45;cursor:not-allowed}
    .pager-dock .pager-ellipsis{padding:0 2px;color:#6e6e73}
    .pager-dock .pager-summary{margin-left:4px;color:#6e6e73;font-size:.88rem}
    .pager-dock .pager-divider{color:#d1d5db;margin:0 4px;font-size:1rem}
    """

    cards = []
    for row in rows:
        report = normalize_analysis_report(json.loads(row["report_json"] or "{}"))
        try:
            input_payload = json.loads(row["input_json"] or "{}")
        except json.JSONDecodeError:
            input_payload = {}
        source_batch_ids = [
            str(batch_id)
            for batch_id in (input_payload.get("source_batch_ids") or [])
            if str(batch_id).strip()
        ]
        telegram_status = str(row["telegram_status"] or "").strip().lower() or "unknown"
        telegram_error = str(row["telegram_error"] or "").strip()
        telegram_status_label = {
            "sent": "Telegram 已推送",
            "failed": "Telegram 推送失败",
            "skipped": "Telegram 未推送",
        }.get(telegram_status, "Telegram 状态未知")
        telegram_status_class = (
            "sent"
            if telegram_status == "sent"
            else "failed"
            if telegram_status == "failed"
            else "skipped"
            if telegram_status == "skipped"
            else ""
        )
        telegram_status_text = html.escape(telegram_status_label, quote=True)
        if telegram_error:
            telegram_status_text += " · " + html.escape(telegram_error, quote=True)
        telegram_icon_html = (
            '<span class="tg-badge" title="Telegram 已推送" aria-label="Telegram 已推送">'
            '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
            '<path fill="currentColor" d="M21.4 4.2L2.9 11.3c-1.3.5-1.3 1.2-.2 1.6l4.8 1.5 1.8 5.6c.2.7.1 1 .9 1 .6 0 .9-.3 1.2-.6l2.3-2.2 4.9 3.6c.9.5 1.5.2 1.7-.8l3.1-14.5c.3-1.2-.5-1.7-1.4-1.3z"/>'
            "</svg></span>"
        ) if telegram_status == "sent" else ""
        created_at_local = html.escape(format_datetime_local(row["created_at"]), quote=True)
        cards.append(
          '<section class="run analysis-run" data-run-id="'
            + html.escape(str(row["id"]), quote=True)
            + '"><div class="run-head"><div class="run-head-main">'
            + telegram_icon_html
            + '<h2>#'
            + html.escape(str(row["id"]), quote=True)
          + '</h2><div class="muted">batch '
            + html.escape(str(row["ingest_batch_id"] or "—"), quote=True)
            + (" · source " + html.escape(", ".join(source_batch_ids), quote=True) if source_batch_ids else "")
            + ' · collection '
            + html.escape(str(row["collection_run_id"] or "—"), quote=True)
            + ' · '
            + created_at_local
            + ' · '
            + html.escape(str(row["model"] or ""), quote=True)
            + ' · 状态: '
            + html.escape(str(row["status"] or ""), quote=True)
            + ' · tweets: '
            + html.escape(str(row["tweet_count"] or 0), quote=True)
          + '</div><div class="telegram-status '
            + telegram_status_class
            + '">' + telegram_status_text + '</div></div></div>'
            + '<div class="meta-row"><strong>页面</strong>: '
            + html.escape(str(row["page_title"] or ""), quote=True)
            + ' '
            + html.escape(str(row["page_url"] or ""), quote=True)
            + '</div>'
            + (
                '<div class="error"><strong>错误</strong>: '
                + html.escape(str(row["error"] or ""), quote=True)
                + '</div>'
                if row["status"] != "success" and row["error"]
                else ''
            )
                + '<div class="analysis-sections">'
                + '<div class="analysis-section as-summary"><h3>执行摘要</h3><p>'
            + html.escape(str(report.get("executive_summary") or ""), quote=True)
            + '</p></div>'
              + '<div class="analysis-section as-money"><h3>赚钱机会</h3>'
            + render_object_list(
                report.get("monetization_opportunities") or [],
                ["title", "category", "rationale", "urgency", "action"],
            )
            + '</div>'
              + '<div class="analysis-section as-airdrop"><div class="as-airdrop-head"><h3>空投观察</h3>'
            + (
                '<button type="button" class="btn-tiny x-publish-open">X 发布</button>'
                '<span class="x-publish-posted-stamp" title="">已发布</span>'
                if llm_ready
                else '<span class="x-publish-disabled">配置 LLM 后可用</span>'
            )
            + '</div>'
            + render_object_list(
                report.get("airdrop_watchlist") or [],
                ["project", "why_it_matters", "likely_actions", "deadline_or_stage"],
            )
            + '</div>'
              + '<div class="analysis-section as-short"><h3>做空观察</h3>'
            + render_object_list(
                report.get("short_watchlist") or [],
                ["target", "thesis", "trigger", "invalidation"],
            )
            + '</div>'
              + '<div class="analysis-section as-predict"><h3>预测市场角度</h3>'
            + render_object_list(
                report.get("prediction_market_angles") or [],
                ["market_theme", "edge", "possible_positioning"],
            )
            + '</div>'
              + '<div class="analysis-section as-action"><h3>24 小时行动</h3>'
            + render_string_list(report.get("action_plan_24h") or [])
            + '</div>'
              + '<div class="analysis-section as-risk"><h3>风险</h3>'
            + render_string_list(report.get("risks") or [])
            + '</div>'
              + '<div class="analysis-section as-notable"><h3>重点条目</h3>'
            + render_notable_items(report.get("notable_items") or [])
            + '</div></div></section>'
        )

    llm_banner = "" if llm_ready else ANALYSIS_LLM_SETUP_BANNER_HTML
    tg_banner = "" if telegram_push_ready else ANALYSIS_TELEGRAM_PUSH_BANNER_HTML
    top_banners = llm_banner + tg_banner

    body_html = f"""{top_banners}
<section class="summary-grid" id="analysisSummaryGrid">
  <div class="summary-card textual">
    <span class="label">分析策略</span>
    <div class="value" id="analysisFrequencyValue">{html.escape(str(status.get('strategyLabel') or '—'), quote=True)}</div>
  </div>
  <div class="summary-card" id="analysisHistoryCard">
    <span class="label">分析进度</span>
    <div style="display:flex;gap:12px;margin-top:3px">
      <div style="flex:1"><span style="font-size:.7rem;color:#999">上次分析数</span><div class="value" id="lastAnalysisCountValue" style="margin-top:1px">{html.escape(str(((status.get('lastAnalysis') or {{}}).get('tweetCount')) if status.get('lastAnalysis') else 0), quote=True)}</div></div>
      <div style="flex:1"><span style="font-size:.7rem;color:#999">待分析数量</span><div class="value" id="pendingTweetCountValue" style="margin-top:1px">{html.escape(str(status.get('pendingTweetCount') or 0), quote=True)}</div></div>
    </div>
  </div>
  <div class="summary-card">
    <span class="label">下次触发</span>
    <div style="display:flex;align-items:center;gap:4px;margin-top:3px;height:20px"><div style="flex:1;height:6px;background:#eceff3;border-radius:3px;overflow:hidden"><div id="nextAnalysisProgressBar" style="height:100%;width:{html.escape(str(((status.get('trigger') or {{}}).get('progressPercent')) or 0), quote=True)}%;background:linear-gradient(90deg,#0969da,#34a853);border-radius:3px;transition:width .3s"></div></div><span style="font-size:.85rem;font-weight:600;min-width:24px;text-align:right" id="nextAnalysisCountdownValue">{html.escape(str(((status.get('trigger') or {{}}).get('progressPercent')) or 0), quote=True)}%</span></div>
    <div style="font-size:.75rem;color:#666;margin-top:3px;line-height:1.2" id="nextAnalysisProgressHint">{html.escape(str(((status.get('trigger') or {{}}).get('progressHint')) or '等待新收集数据'), quote=True)}</div>
  </div>
  <div class="summary-card textual" id="analysisControlsCard">
    <span class="label">操作</span>
    <div class="control-actions"><button type="button" class="btn" id="runLatestAnalysisBtn">手动</button><button type="button" class="btn secondary" id="pushLatestTelegramBtn">推送TG</button><button type="button" class="btn secondary" id="openStrategyModal">⚙️设置</button><a class="btn secondary" href="/settings#analysis-prompt" style="text-align:center;text-decoration:none;line-height:1.2">Prompt</a><div id="manualAnalysisStatus" class="status-box" aria-live="polite"></div></div>
    <div id="manualActionFeedback" role="status" aria-live="polite" style="margin-top:8px;font-size:.78rem;line-height:1.4;min-height:1.35em;color:#6e6e73"></div>
  </div>
</section>
<div class="pager-dock"><div class="pager"><span class="pager-summary">共 <strong>{total}</strong> 条分析报告，当前显示 <strong>{row_count}</strong> 条（每页 {limit} 条，偏移 {offset}）。</span>{nav_pager_html}</div></div>
<div class="modal-overlay" id="strategyModal" role="dialog" aria-modal="true" aria-labelledby="strategyModalTitle">
  <div class="modal-box">
    <button class="modal-close-btn" id="strategyModalClose" aria-label="关闭">✕</button>
    <h3 id="strategyModalTitle">⚙️ 分析策略参数</h3>
    <div class="modal-field">
      <label for="strat_min_tweets">最少推文数（条）</label>
      <input type="number" id="strat_min_tweets" min="1" max="1000" step="1" />
      <div class="hint">达到此推文数后，采集完成触发分析判断</div>
    </div>
    <div class="modal-field">
      <label for="strat_min_chars">最少字符数（字）</label>
      <input type="number" id="strat_min_chars" min="100" max="200000" step="1" />
      <div class="hint">达到此字符数后，采集完成触发分析判断</div>
    </div>
    <div class="modal-field">
      <label>最长等待时间</label>
      <div class="time-split">
        <label class="time-split-item" for="strat_poll_hour"><span>时</span><input type="number" id="strat_poll_hour" min="0" max="24" step="1" /></label>
        <label class="time-split-item" for="strat_poll_minute"><span>分</span><input type="number" id="strat_poll_minute" min="0" max="59" step="1" /></label>
        <label class="time-split-item" for="strat_poll_second"><span>秒</span><input type="number" id="strat_poll_second" min="0" max="59" step="1" /></label>
      </div>
      <div class="hint">分析调度器轮询间隔，超时后强制触发</div>
    </div>
    <div class="modal-field">
      <label for="strat_max_chars">单次分析最大字符预算（字）</label>
      <input type="number" id="strat_max_chars" min="500" max="500000" step="1" />
      <div class="hint">限制每次分析输入的最大字符数</div>
    </div>
    <div class="modal-actions">
      <button type="button" class="btn secondary" id="strategyModalCancel">取消</button>
      <button type="button" class="btn" id="strategyModalSave">保存</button>
    </div>
    <div id="strategySettingsFeedback"></div>
  </div>
</div>
<div class="modal-overlay" id="xPublishModal" role="dialog" aria-modal="true" aria-labelledby="xPublishModalTitle">
  <div class="modal-box modal-box-wide">
    <button type="button" class="modal-close-btn" id="xPublishModalClose" aria-label="关闭">✕</button>
    <h3 id="xPublishModalTitle">X 发布（空投观察）</h3>
    <p style="margin:0 0 12px;font-size:.86rem;line-height:1.5;color:#6e6e73">先做热度筛选，再生成文案；正文在下方「汇总」里一块预览与修改，最后 Post to X。仅可通过右上角 ✕ 或 Esc 关闭本弹窗。</p>
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px;align-items:center">
      <button type="button" class="btn" id="xPublishRankBtn">热度筛选</button>
      <button type="button" class="btn secondary" id="xPublishDraftBtn" disabled>生成推文</button>
      <a class="btn" id="xPublishPostToX" href="https://x.com/intent/tweet?text=%20" target="_blank" rel="noopener noreferrer" style="display:none;text-decoration:none;line-height:1.25;text-align:center;align-items:center">Post to X</a>
      <span id="xPublishPostedStamp" class="x-publish-posted-stamp xp-modal-posted" title="" aria-hidden="true">已发布</span>
    </div>
    <div id="xPublishFeedback" style="font-size:.84rem;min-height:1.2em;margin-bottom:8px;color:#6e6e73"></div>
    <div id="xPublishRankPanel" style="display:none;margin-bottom:14px;padding:12px;border-radius:10px;background:rgba(250,245,255,.65);border:1px solid rgba(124,58,237,.2);font-size:.86rem;line-height:1.55"></div>
    <div id="xPublishVariantsPanel" class="xp-variants"></div>
    <details class="xp-collapse-panel xp-source-panel" id="xPublishSourcePanel">
      <summary>生成推文依据（原文）</summary>
      <div class="xp-collapse-body">
        <p class="xp-source-hint">以下为送入「生成推文」的条目 JSON（热度筛选后的 selected_items）。</p>
        <pre id="xPublishSourcePre" class="xp-source-pre">暂无。请先完成「热度筛选」。</pre>
      </div>
    </details>
    <div id="xPublishComposerPanel" style="display:none;margin-bottom:6px">
      <div class="xp-composer-head">
        <label for="xPublishComposer">推文汇总（预览即正文）</label>
        <span class="xp-composer-hint">与 Post to X 使用同一段文字；可直接改标点、换行与标签。</span>
      </div>
      <textarea id="xPublishComposer" rows="16" spellcheck="false" placeholder="完成热度筛选并生成推文后，全文会出现在这里；也可先写再保存。"></textarea>
    </div>
    <details class="xp-humanizer-panel" id="xPublishHumanizerPanel">
      <summary>Humanizer 润色（可选）</summary>
      <div class="xp-humanizer-body">
        <label class="xp-humanizer-label" for="xPublishHumanizerInput">输入</label>
        <textarea id="xPublishHumanizerInput" class="xp-humanizer-ta" rows="8" spellcheck="false" placeholder="粘贴任意待润色正文…"></textarea>
        <div class="xp-humanizer-actions">
          <button type="button" class="btn secondary" id="xPublishHumanizeBtn">Humanize</button>
          <button type="button" class="btn-tiny" id="xPublishHumanizerLoadBtn">从下方载入</button>
          <button type="button" class="btn-tiny" id="xPublishHumanizerApplyBtn">填入下方编辑器</button>
          <span id="xPublishHumanizerStatus" class="xp-humanizer-status"></span>
        </div>
        <label class="xp-humanizer-label" for="xPublishHumanizerOutput">输出</label>
        <textarea id="xPublishHumanizerOutput" class="xp-humanizer-ta" rows="8" spellcheck="false" placeholder="润色结果将显示在这里，可编辑后再填入推文汇总。"></textarea>
      </div>
    </details>
  </div>
</div>
<div class="analysis-runs">{"".join(cards) if cards else '<section class="panel"><p>暂无分析结果。</p></section>'}</div>
"""
    script_html = """<script>
const manualAnalysisBtn = document.getElementById('runLatestAnalysisBtn');
const pushLatestTelegramBtn = document.getElementById('pushLatestTelegramBtn');
const manualAnalysisStatus = document.getElementById('manualAnalysisStatus');
const manualActionFeedback = document.getElementById('manualActionFeedback');
const strategyModal = document.getElementById('strategyModal');
const openStrategyModalBtn = document.getElementById('openStrategyModal');
const strategyModalClose = document.getElementById('strategyModalClose');
const strategyModalCancel = document.getElementById('strategyModalCancel');
const strategyModalSave = document.getElementById('strategyModalSave');
const strategyFeedback = document.getElementById('strategySettingsFeedback');

function clampInt(value, min, max) {
  const num = Number(value);
  if (!Number.isFinite(num)) return min;
  return Math.min(max, Math.max(min, Math.floor(num)));
}

function setWaitTimeInputs(totalSec) {
  const sec = clampInt(totalSec, 0, 86400);
  const hour = Math.floor(sec / 3600);
  const minute = Math.floor((sec % 3600) / 60);
  const second = sec % 60;
  document.getElementById('strat_poll_hour').value = String(hour);
  document.getElementById('strat_poll_minute').value = String(minute);
  document.getElementById('strat_poll_second').value = String(second);
}

function getWaitTimeSeconds() {
  const hour = clampInt(document.getElementById('strat_poll_hour').value, 0, 24);
  const minute = clampInt(document.getElementById('strat_poll_minute').value, 0, 59);
  const second = clampInt(document.getElementById('strat_poll_second').value, 0, 59);
  const total = hour * 3600 + minute * 60 + second;
  return clampInt(total, 30, 86400);
}

async function openStrategyModal() {
  strategyFeedback.textContent = '';
  strategyFeedback.style.color = '';
  try {
    const resp = await fetch('/settings/runtime');
    const data = await resp.json();
    if (!resp.ok || !data.settings) {
      strategyFeedback.textContent = '加载失败：' + ((data && data.error) || ('HTTP ' + resp.status));
      strategyFeedback.style.color = '#dc2626';
    } else {
      const s = data.settings || {};
      document.getElementById('strat_min_tweets').value = s.analysis_trigger_min_tweets ?? '';
      document.getElementById('strat_min_chars').value = s.analysis_trigger_min_chars ?? '';
      setWaitTimeInputs(Number(s.analysis_poll_sec ?? 0));
      document.getElementById('strat_max_chars').value = s.analysis_max_chars ?? '';
    }
  } catch(e) {
    strategyFeedback.textContent = '加载当前参数失败：' + e;
    strategyFeedback.style.color = '#dc2626';
  }
  strategyModal.classList.add('open');
  document.getElementById('strat_min_tweets').focus();
}

function closeStrategyModal() {
  strategyModal.classList.remove('open');
}

openStrategyModalBtn?.addEventListener('click', openStrategyModal);
strategyModalClose?.addEventListener('click', closeStrategyModal);
strategyModalCancel?.addEventListener('click', closeStrategyModal);
strategyModal?.addEventListener('click', (e) => { if (e.target === strategyModal) closeStrategyModal(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && strategyModal.classList.contains('open')) closeStrategyModal(); });

strategyModalSave?.addEventListener('click', async () => {
  strategyModalSave.disabled = true;
  strategyFeedback.textContent = '保存中...';
  strategyFeedback.style.color = '#6e6e73';
  const payload = {
    analysis_trigger_min_tweets: Number(document.getElementById('strat_min_tweets').value),
    analysis_trigger_min_chars: Number(document.getElementById('strat_min_chars').value),
    analysis_poll_sec: getWaitTimeSeconds(),
    analysis_max_chars: Number(document.getElementById('strat_max_chars').value),
  };
  try {
    const resp = await fetch('/settings/runtime', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok || data.ok === false) {
      strategyFeedback.textContent = '保存失败：' + (data && data.error ? String(data.error) : ('HTTP ' + resp.status));
      strategyFeedback.style.color = '#dc2626';
      return;
    }
    strategyFeedback.textContent = '保存成功，已立即生效';
    strategyFeedback.style.color = '#15803d';
    window.setTimeout(closeStrategyModal, 900);
  } catch(e) {
    strategyFeedback.textContent = String(e);
    strategyFeedback.style.color = '#dc2626';
  } finally {
    strategyModalSave.disabled = false;
  }
});

const analysisFrequencyValue = document.getElementById('analysisFrequencyValue');
const lastAnalysisCountValue = document.getElementById('lastAnalysisCountValue');
const pendingTweetCountValue = document.getElementById('pendingTweetCountValue');
const nextAnalysisCountdownValue = document.getElementById('nextAnalysisCountdownValue');
const nextAnalysisProgressBar = document.getElementById('nextAnalysisProgressBar');
const nextAnalysisProgressHint = document.getElementById('nextAnalysisProgressHint');

function applyAnalysisStatus(status) {
    if (analysisFrequencyValue) analysisFrequencyValue.textContent = status.strategyLabel || '—';
    const lastAnalysis = status.lastAnalysis || null;
    if (lastAnalysisCountValue) lastAnalysisCountValue.textContent = lastAnalysis ? String(lastAnalysis.tweetCount || 0) : '—';
    if (pendingTweetCountValue) pendingTweetCountValue.textContent = String(status.pendingTweetCount || 0);
    const trigger = status.trigger || null;
    const progressPercent = Number(trigger?.progressPercent || 0);
    if (nextAnalysisCountdownValue) nextAnalysisCountdownValue.textContent = String(progressPercent) + '%';
    if (nextAnalysisProgressBar) nextAnalysisProgressBar.style.width = String(Math.max(0, Math.min(100, progressPercent))) + '%';
    if (nextAnalysisProgressHint) nextAnalysisProgressHint.textContent = status.analysisRunning ? '分析进行中...' : (trigger?.progressHint || '等待新收集数据');
}

async function refreshAnalysisStatus() {
    try {
        const resp = await fetch('/analysis/status');
        const payload = await resp.json();
        if (!resp.ok || !payload.ok) throw new Error(payload.error || '获取分析状态失败');
        applyAnalysisStatus(payload);
    } catch (error) {
        console.error('Status refresh failed:', error);
    }
}

function setManualActionFeedback(text, kind) {
  if (!manualActionFeedback) return;
  manualActionFeedback.textContent = text || '';
  manualActionFeedback.style.color = kind === 'success' ? '#14804A' : kind === 'error' ? '#b42318' : '#6e6e73';
}

function setManualAnalysisStatus(kind) {
    const icons = { success: '✓', info: '⏳', error: '✕' };
    manualAnalysisStatus.className = kind;
    manualAnalysisStatus.textContent = icons[kind] || '';
    if (kind !== 'info') {
        window.setTimeout(() => {
            manualAnalysisStatus.className = '';
            manualAnalysisStatus.textContent = '';
        }, 3500);
    }
}

manualAnalysisBtn?.addEventListener('click', async () => {
    manualAnalysisBtn.disabled = true;
    setManualAnalysisStatus('info');
    setManualActionFeedback('正在请求手动分析…', 'info');
    try {
        const resp = await fetch('/analysis/run-latest', { method: 'POST' });
        const payload = await resp.json();
        if (!resp.ok || !payload.ok) {
            throw new Error(payload.error || '手动分析失败');
        }
        setManualAnalysisStatus('success');
        setManualActionFeedback('操作成功：分析任务已完成，页面将刷新。', 'success');
        window.setTimeout(() => window.location.reload(), 1200);
    } catch (error) {
        setManualAnalysisStatus('error');
        setManualActionFeedback('操作失败：' + (error && error.message ? error.message : String(error)), 'error');
    } finally {
        manualAnalysisBtn.disabled = false;
    }
});

pushLatestTelegramBtn?.addEventListener('click', async () => {
    pushLatestTelegramBtn.disabled = true;
    setManualAnalysisStatus('info');
    setManualActionFeedback('正在推送 Telegram…', 'info');
    try {
        const resp = await fetch('/analysis/push-latest-telegram', { method: 'POST' });
        const payload = await resp.json();
        if (!resp.ok || !payload.ok) {
            throw new Error(payload.error || '推送 Telegram 失败');
        }
        setManualAnalysisStatus('success');
        setManualActionFeedback('操作成功：Telegram 推送已完成。', 'success');
    } catch (error) {
        setManualAnalysisStatus('error');
        setManualActionFeedback('操作失败：' + (error && error.message ? error.message : String(error)), 'error');
    } finally {
        pushLatestTelegramBtn.disabled = false;
    }
});

const xPublishModal = document.getElementById('xPublishModal');
const xPublishModalClose = document.getElementById('xPublishModalClose');
const xPublishRankBtn = document.getElementById('xPublishRankBtn');
const xPublishDraftBtn = document.getElementById('xPublishDraftBtn');
const xPublishPostToX = document.getElementById('xPublishPostToX');
const xPublishFeedback = document.getElementById('xPublishFeedback');
const xPublishRankPanel = document.getElementById('xPublishRankPanel');
const xPublishVariantsPanel = document.getElementById('xPublishVariantsPanel');
const xPublishComposerPanel = document.getElementById('xPublishComposerPanel');
const xPublishComposer = document.getElementById('xPublishComposer');
const xPublishSourcePre = document.getElementById('xPublishSourcePre');
const xPublishHumanizerPanel = document.getElementById('xPublishHumanizerPanel');
const xPublishHumanizerInput = document.getElementById('xPublishHumanizerInput');
const xPublishHumanizerOutput = document.getElementById('xPublishHumanizerOutput');
const xPublishHumanizeBtn = document.getElementById('xPublishHumanizeBtn');
const xPublishHumanizerLoadBtn = document.getElementById('xPublishHumanizerLoadBtn');
const xPublishHumanizerApplyBtn = document.getElementById('xPublishHumanizerApplyBtn');
const xPublishHumanizerStatus = document.getElementById('xPublishHumanizerStatus');
const xPublishState = { runId: null, selectedItems: null, rankSnapshot: null, draftSaveTimer: null, postedToXAt: null, draftVariants: null, selectedVariantIndex: 0, humanizeBusy: false };

function escapeHtml(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function mergeDraftDisplayText(d) {
  if (!d) return '';
  const ft = String(d.full_text || '').trim();
  if (ft) return String(d.full_text);
  const parts = [];
  if (String(d.main_tweet || '').trim()) parts.push(String(d.main_tweet).trim());
  const thr = d.thread;
  if (Array.isArray(thr)) {
    thr.forEach((line) => {
      const t = String(line || '').trim();
      if (t) parts.push(t);
    });
  } else if (typeof thr === 'string' && thr.trim()) {
    thr.split(/\\r?\\n/).forEach((line) => {
      const t = line.trim();
      if (t) parts.push(t);
    });
  }
  if (String(d.hashtags_line || '').trim()) parts.push(String(d.hashtags_line).trim());
  return parts.join('\\n\\n');
}

function renderDraftVariants(pack) {
  if (!xPublishVariantsPanel) return;
  const variants = pack && Array.isArray(pack.variants) ? pack.variants : [];
  xPublishState.draftVariants = variants;
  xPublishState.selectedVariantIndex = Number(pack && pack.selected_variant_index) || 0;
  if (!variants.length) {
    xPublishVariantsPanel.style.display = 'none';
    xPublishVariantsPanel.innerHTML = '';
    return;
  }
  let html = '<div style="font-size:.82rem;color:#0369a1;font-weight:700">候选文案（点卡片切换到编辑框）</div><div class="xp-variant-grid">';
  variants.forEach((v, idx) => {
    const active = idx === xPublishState.selectedVariantIndex ? ' is-active' : '';
    const score = v.ai_taste_score === undefined || v.ai_taste_score === null ? '?' : String(v.ai_taste_score);
    const warn = v.needs_rewrite ? ' · 需再改' : '';
    html += '<button type="button" class="xp-variant-card' + active + '" data-xp-variant="' + idx + '">';
    html += '<div class="xp-variant-title">' + escapeHtml(v.style || ('候选 ' + (idx + 1))) + '</div>';
    html += '<div class="xp-variant-meta">AI味 ' + escapeHtml(score) + '/10' + escapeHtml(warn) + '</div>';
    html += '<div class="xp-variant-preview">' + escapeHtml(mergeDraftDisplayText(v)) + '</div>';
    html += '</button>';
  });
  html += '</div>';
  xPublishVariantsPanel.innerHTML = html;
  xPublishVariantsPanel.style.display = 'block';
}

function selectDraftVariant(idx, persist) {
  const variants = xPublishState.draftVariants || [];
  if (!variants[idx]) return;
  xPublishState.selectedVariantIndex = idx;
  fillComposerFromDraft(variants[idx]);
  renderDraftVariants({ variants: variants, selected_variant_index: idx });
  if (persist) void persistDraftToServer();
}

function hasRankSelection() {
  return !!(xPublishState.selectedItems && xPublishState.selectedItems.length);
}

function applyPostedStampToCard(runId, postedAt) {
  if (!runId) return;
  const sec = document.querySelector('section.analysis-run[data-run-id="' + String(runId) + '"]');
  if (!sec) return;
  const st = sec.querySelector('.x-publish-posted-stamp');
  if (!st) return;
  if (postedAt) {
    st.classList.add('is-on');
    st.title = '已记录点击 Post to X（' + String(postedAt) + '）';
  } else {
    st.classList.remove('is-on');
    st.removeAttribute('title');
  }
}

function applyPostedStampToModal(postedAt) {
  const el = document.getElementById('xPublishPostedStamp');
  if (!el) return;
  if (postedAt) {
    el.classList.add('is-on');
    el.title = '已记录点击 Post to X（' + String(postedAt) + '）';
  } else {
    el.classList.remove('is-on');
    el.removeAttribute('title');
  }
}

async function hydratePostedStampsFromDom() {
  const secs = document.querySelectorAll('section.analysis-run[data-run-id]');
  const ids = [];
  secs.forEach((s) => {
    const id = s.getAttribute('data-run-id');
    if (id) ids.push(id);
  });
  if (!ids.length) return;
  try {
    const resp = await fetch('/analysis/publish/airdrop-posted-map?run_ids=' + encodeURIComponent(ids.join(',')));
    const j = await resp.json();
    if (!resp.ok || !j || !j.ok || !j.postedMap) return;
    const pm = j.postedMap;
    Object.keys(pm).forEach((k) => {
      applyPostedStampToCard(k, pm[k]);
    });
  } catch (e) {
    console.warn('posted-map', e);
  }
}

function setXPublishFeedback(text, kind) {
  if (!xPublishFeedback) return;
  xPublishFeedback.textContent = text || '';
  xPublishFeedback.style.color = kind === 'ok' ? '#15803d' : kind === 'bad' ? '#b42318' : '#6e6e73';
}

function syncRankButtonLabel() {
  if (!xPublishRankBtn) return;
  xPublishRankBtn.textContent = hasRankSelection() ? '重新热度筛选' : '热度筛选';
}

function syncDraftButtonLabel() {
  if (!xPublishDraftBtn) return;
  const t = xPublishComposer && xPublishComposer.value ? xPublishComposer.value.trim() : '';
  xPublishDraftBtn.textContent = t ? '重新生成推文' : '生成推文';
}

function updateComposerPanelVisibility() {
  if (!xPublishComposerPanel) return;
  const txt = xPublishComposer && xPublishComposer.value.trim();
  xPublishComposerPanel.style.display = hasRankSelection() || txt ? 'block' : 'none';
}

function renderDraftSourcePanel(items) {
  if (!xPublishSourcePre) return;
  if (!items || !items.length) {
    xPublishSourcePre.textContent = '暂无。请先完成「热度筛选」。';
    return;
  }
  try {
    xPublishSourcePre.textContent = JSON.stringify(items, null, 2);
  } catch (e) {
    xPublishSourcePre.textContent = String(items);
  }
}

function setHumanizerStatus(text, kind) {
  if (!xPublishHumanizerStatus) return;
  xPublishHumanizerStatus.textContent = text || '';
  xPublishHumanizerStatus.style.color = kind === 'ok' ? '#15803d' : kind === 'bad' ? '#b42318' : '#6e6e73';
}

function clearXPublishUi() {
  xPublishState.selectedItems = null;
  xPublishState.rankSnapshot = null;
  xPublishState.postedToXAt = null;
  xPublishState.draftVariants = null;
  xPublishState.selectedVariantIndex = 0;
  xPublishState.humanizeBusy = false;
  if (xPublishHumanizerInput) xPublishHumanizerInput.value = '';
  if (xPublishHumanizerOutput) xPublishHumanizerOutput.value = '';
  setHumanizerStatus('', '');
  renderDraftSourcePanel(null);
  if (xPublishRankPanel) {
    xPublishRankPanel.style.display = 'none';
    xPublishRankPanel.innerHTML = '';
  }
  if (xPublishVariantsPanel) {
    xPublishVariantsPanel.style.display = 'none';
    xPublishVariantsPanel.innerHTML = '';
  }
  if (xPublishComposer) xPublishComposer.value = '';
  if (xPublishComposerPanel) xPublishComposerPanel.style.display = 'none';
  if (xPublishDraftBtn) {
    xPublishDraftBtn.disabled = true;
    xPublishDraftBtn.textContent = '生成推文';
  }
  syncRankButtonLabel();
  applyPostedStampToModal(null);
  syncPostToXLink();
}

function renderRankFromPayload(data) {
  if (!xPublishRankPanel || !data) return;
  const rc = data.recommended_count;
  const note = data.overall_note || '';
  const order = (data.ranked_indices || []).join(' → ');
  const sel = data.selected_items || [];
  let html = '<div><strong>建议本轮条数</strong>：' + escapeHtml(String(rc)) + '</div>';
  html += '<div style="margin-top:6px"><strong>排序</strong>（原列表索引）：' + escapeHtml(String(order)) + '</div>';
  if (note) html += '<div style="margin-top:8px"><strong>模型摘要</strong>：' + escapeHtml(note) + '</div>';
  html += '<div style="margin-top:10px"><strong>将用于生成推文的条目</strong>：</div><ol style="margin:6px 0 0;padding-left:1.1rem">';
  for (let i = 0; i < sel.length; i++) {
    const p = sel[i] && (sel[i].project || sel[i].title || JSON.stringify(sel[i]).slice(0, 120));
    html += '<li>' + escapeHtml(String(p)) + '</li>';
  }
  html += '</ol>';
  xPublishRankPanel.innerHTML = html;
  xPublishRankPanel.style.display = 'block';
  renderDraftSourcePanel(sel);
}

function fillComposerFromDraft(draft) {
  if (!xPublishComposer || !draft) return;
  const merged = mergeDraftDisplayText(draft);
  xPublishComposer.value = merged;
  updateComposerPanelVisibility();
  syncDraftButtonLabel();
  syncPostToXLink();
}

async function persistDraftToServer() {
  const rid = xPublishState.runId;
  if (!rid || !xPublishComposer) return;
  const trimmed = xPublishComposer.value.trim();
  if (!hasRankSelection() && !trimmed) return;
  try {
    await fetch('/analysis/publish/airdrop-save-draft', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        analysisRunId: Number(rid),
        draft: {
          full_text: xPublishComposer.value,
          variants: xPublishState.draftVariants || undefined,
          selected_variant_index: xPublishState.selectedVariantIndex || 0,
        },
      }),
    });
  } catch (e) {
    console.warn('airdrop draft save', e);
  }
}

function syncPostToXLink() {
  if (!xPublishPostToX || !xPublishComposer) return;
  const full = xPublishComposer.value.trim();
  if (!full) {
    xPublishPostToX.style.display = 'none';
    return;
  }
  const enc = encodeURIComponent(full);
  const maxEnc = 120000;
  xPublishPostToX.style.display = 'inline-flex';
  if (enc.length > maxEnc) {
    xPublishPostToX.href = '#';
    xPublishPostToX.setAttribute('aria-disabled', 'true');
    xPublishPostToX.style.opacity = '0.5';
    xPublishPostToX.title = '编码后过长，请缩短后再 Post';
  } else {
    xPublishPostToX.href = 'https://x.com/intent/tweet?text=' + enc;
    xPublishPostToX.removeAttribute('aria-disabled');
    xPublishPostToX.style.opacity = '';
    xPublishPostToX.title = '在 X 打开发帖框（与汇总正文一致）';
  }
}

function scheduleDraftPersist() {
  if (xPublishState.draftSaveTimer) window.clearTimeout(xPublishState.draftSaveTimer);
  xPublishState.draftSaveTimer = window.setTimeout(() => {
    xPublishState.draftSaveTimer = null;
    void persistDraftToServer();
  }, 600);
}

async function openXPublishModal(runId) {
  clearXPublishUi();
  xPublishState.runId = String(runId);
  if (xPublishModal) xPublishModal.classList.add('open');
  try {
    const resp = await fetch('/analysis/publish/airdrop-saved?analysis_run_id=' + encodeURIComponent(String(runId)));
    const d = await resp.json();
    if (!resp.ok || !d.ok) throw new Error(d.error || ('HTTP ' + resp.status));
    if (d.rank && d.rank.selected_items && d.rank.selected_items.length) {
      xPublishState.rankSnapshot = d.rank;
      xPublishState.selectedItems = d.rank.selected_items;
      renderRankFromPayload(d.rank);
      if (xPublishDraftBtn) xPublishDraftBtn.disabled = false;
    }
    syncRankButtonLabel();
    if (d.draft) {
      if (Array.isArray(d.draft.variants)) renderDraftVariants(d.draft);
      fillComposerFromDraft(d.draft);
    }
    else updateComposerPanelVisibility();
    syncPostToXLink();
    xPublishState.postedToXAt = d.postedToXAt || null;
    applyPostedStampToModal(xPublishState.postedToXAt);
    if (d.postedToXAt) applyPostedStampToCard(String(runId), d.postedToXAt);
    if (d.rank && d.rank.selected_items && d.rank.selected_items.length) {
      setXPublishFeedback('已从服务端恢复该次分析的进度' + (d.draft ? '（含推文）' : '') + '。', 'ok');
    } else {
      setXPublishFeedback('分析 #' + runId + '：可先进行「热度筛选」。', '');
    }
  } catch (err) {
    setXPublishFeedback('加载保存的进度失败：' + (err && err.message ? err.message : err), 'bad');
  }
}

async function closeXPublishModal() {
  await persistDraftToServer();
  if (xPublishModal) xPublishModal.classList.remove('open');
}

document.addEventListener('click', (e) => {
  const opener = e.target.closest('.x-publish-open');
  if (!opener) return;
  const sec = opener.closest('section.analysis-run');
  if (!sec) return;
  const rid = sec.getAttribute('data-run-id');
  if (!rid) return;
  void openXPublishModal(rid);
});

document.addEventListener('click', (e) => {
  const variantBtn = e.target.closest('[data-xp-variant]');
  if (!variantBtn) return;
  const idx = Number(variantBtn.getAttribute('data-xp-variant'));
  if (!Number.isNaN(idx)) selectDraftVariant(idx, true);
});

xPublishModalClose?.addEventListener('click', () => { void closeXPublishModal(); });
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && xPublishModal && xPublishModal.classList.contains('open')) void closeXPublishModal();
});

xPublishPostToX?.addEventListener('click', (e) => {
  if (xPublishPostToX.getAttribute('aria-disabled') === 'true') {
    e.preventDefault();
    return;
  }
  e.preventDefault();
  const url = xPublishPostToX.getAttribute('href') || '';
  const runId = xPublishState.runId;
  void (async () => {
    if (runId) {
      try {
        const r = await fetch('/analysis/publish/airdrop-mark-posted', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ analysisRunId: Number(runId) }),
        });
        const j = await r.json();
        if (r.ok && j && j.ok && j.postedToXAt) {
          xPublishState.postedToXAt = j.postedToXAt;
          applyPostedStampToModal(j.postedToXAt);
          applyPostedStampToCard(runId, j.postedToXAt);
        }
      } catch (err) {
        console.warn('airdrop-mark-posted', err);
      }
    }
    try {
      window.open(url, '_blank', 'noopener,noreferrer');
    } catch (err2) {
      window.location.href = url;
    }
  })();
});

['input', 'change'].forEach((ev) => {
  xPublishComposer?.addEventListener(ev, () => {
    updateComposerPanelVisibility();
    syncDraftButtonLabel();
    syncPostToXLink();
    scheduleDraftPersist();
  });
});

async function runAirdropRankApi(clearDraftAfter) {
  if (!xPublishState.runId) return;
  if (xPublishRankBtn) xPublishRankBtn.disabled = true;
  if (xPublishDraftBtn) xPublishDraftBtn.disabled = true;
  setXPublishFeedback('正在调用模型做热度筛选…', '');
  try {
    const resp = await fetch('/analysis/publish/airdrop-rank', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ analysisRunId: Number(xPublishState.runId), clearDraft: clearDraftAfter }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.error || ('HTTP ' + resp.status));
    const rankSnap = {
      recommended_count: data.recommended_count,
      ranked_indices: data.ranked_indices,
      selected_items: data.selected_items || [],
      overall_note: data.overall_note || '',
      per_rank_notes: data.per_rank_notes || [],
    };
    xPublishState.rankSnapshot = rankSnap;
    xPublishState.selectedItems = rankSnap.selected_items;
    renderRankFromPayload(rankSnap);
    syncRankButtonLabel();
    if (!clearDraftAfter && data.savedDraft && mergeDraftDisplayText(data.savedDraft).trim()) {
      fillComposerFromDraft(data.savedDraft);
    } else if (clearDraftAfter && xPublishComposer) {
      xPublishComposer.value = '';
    }
    updateComposerPanelVisibility();
    if (xPublishDraftBtn) xPublishDraftBtn.disabled = !hasRankSelection();
    syncDraftButtonLabel();
    syncPostToXLink();
    setXPublishFeedback('热度结果已写入服务端。', 'ok');
  } catch (err) {
    setXPublishFeedback(String(err && err.message ? err.message : err), 'bad');
  } finally {
    if (xPublishRankBtn) xPublishRankBtn.disabled = false;
    if (xPublishDraftBtn) xPublishDraftBtn.disabled = !hasRankSelection();
    syncRankButtonLabel();
  }
}

xPublishRankBtn?.addEventListener('click', () => {
  const clearDraft = hasRankSelection();
  void runAirdropRankApi(clearDraft);
});

async function runAirdropDraftApi() {
  if (!xPublishState.selectedItems || !xPublishState.selectedItems.length) return;
  if (xPublishDraftBtn) xPublishDraftBtn.disabled = true;
  if (xPublishRankBtn) xPublishRankBtn.disabled = true;
  setXPublishFeedback('正在生成发帖文案…', '');
  try {
    const resp = await fetch('/analysis/publish/airdrop-draft', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        analysisRunId: Number(xPublishState.runId),
        selectedItems: xPublishState.selectedItems,
      }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.error || ('HTTP ' + resp.status));
    const pack = {
      main_tweet: data.main_tweet,
      thread: data.thread,
      hashtags_line: data.hashtags_line,
      variants: data.variants || [],
      selected_variant_index: data.selected_variant_index || 0,
    };
    renderDraftVariants(pack);
    fillComposerFromDraft(pack);
    await persistDraftToServer();
    setXPublishFeedback('已生成 ' + ((pack.variants || []).length || 1) + ' 个候选（内容由 humanizer 规则自由发挥），默认选中 AI 味最低的一版。', 'ok');
  } catch (err) {
    setXPublishFeedback(String(err && err.message ? err.message : err), 'bad');
  } finally {
    if (xPublishDraftBtn) xPublishDraftBtn.disabled = !hasRankSelection();
    if (xPublishRankBtn) xPublishRankBtn.disabled = false;
    syncDraftButtonLabel();
  }
}

xPublishDraftBtn?.addEventListener('click', () => { void runAirdropDraftApi(); });

xPublishHumanizerLoadBtn?.addEventListener('click', () => {
  if (!xPublishHumanizerInput || !xPublishComposer) return;
  const t = xPublishComposer.value.trim();
  if (!t) {
    setHumanizerStatus('下方编辑器为空，无可载入内容。', 'bad');
    return;
  }
  xPublishHumanizerInput.value = xPublishComposer.value;
  setHumanizerStatus('已从推文汇总载入。', 'ok');
});

xPublishHumanizerApplyBtn?.addEventListener('click', () => {
  if (!xPublishHumanizerOutput || !xPublishComposer) return;
  const t = xPublishHumanizerOutput.value.trim();
  if (!t) {
    setHumanizerStatus('输出为空，无法填入。', 'bad');
    return;
  }
  xPublishComposer.value = xPublishHumanizerOutput.value;
  updateComposerPanelVisibility();
  syncDraftButtonLabel();
  syncPostToXLink();
  scheduleDraftPersist();
  setHumanizerStatus('已填入推文汇总。', 'ok');
});

async function runHumanizeApi() {
  if (!xPublishHumanizerInput || !xPublishHumanizerOutput) return;
  const text = xPublishHumanizerInput.value.trim();
  if (!text) {
    setHumanizerStatus('请输入待润色正文。', 'bad');
    return;
  }
  if (xPublishState.humanizeBusy) return;
  xPublishState.humanizeBusy = true;
  if (xPublishHumanizeBtn) xPublishHumanizeBtn.disabled = true;
  setHumanizerStatus('正在 Humanize…', '');
  try {
    const resp = await fetch('/analysis/publish/humanize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: text }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.error || ('HTTP ' + resp.status));
    xPublishHumanizerOutput.value = data.output || '';
    setHumanizerStatus('完成（' + (data.outputChars || 0) + ' 字）。', 'ok');
  } catch (err) {
    setHumanizerStatus(String(err && err.message ? err.message : err), 'bad');
  } finally {
    xPublishState.humanizeBusy = false;
    if (xPublishHumanizeBtn) xPublishHumanizeBtn.disabled = false;
  }
}

xPublishHumanizeBtn?.addEventListener('click', () => { void runHumanizeApi(); });

void hydratePostedStampsFromDom();

refreshAnalysisStatus();
window.setInterval(refreshAnalysisStatus, 3000);

(function() {
  var _ver = null;
  async function _checkVersion() {
    try {
      var r = await fetch('/api/version');
      var d = await r.json();
      if (_ver === null) { _ver = d.analysis; return; }
      if (d.analysis !== _ver) { window.location.reload(); }
    } catch(e) {}
  }
  window.setInterval(_checkVersion, 10000);
  _checkVersion();
})();
</script>"""
    return _render_page_document(
        title="x-agent 分析结果",
        nav_html=nav_html,
        eyebrow="Analysis",
        heading="x-agent 分析结果",
        subtitle="保留现有分析能力，同时把统计、动作和报告本体放进更清晰的层级里，减少扫描成本。",
        body_html=body_html,
        extra_css=analysis_extra_css,
        script_html=script_html,
    )


def render_data_missing_html(*, db_path: str, nav_html: str = "") -> str:
  body_html = (
    '<section class="panel"><div class="panel-head"><div><h2>x-agent.db</h2><p class="panel-copy">数据库文件尚不存在，请先通过插件上传一次数据。</p></div></div>'
    + '<p class="meta"><code>'
    + html.escape(db_path, quote=True)
    + '</code></p></section>'
  )
  return _render_page_document(
    title="x-agent 数据",
    nav_html=nav_html,
    eyebrow="Data",
    heading="x-agent 数据库浏览",
    subtitle="当数据尚未落库时，依然保持统一界面与导航结构。",
    body_html=body_html,
  )


def render_data_browser_pager_html(
  *,
  total: int,
  limit: int,
  offset: int,
  base_path: str = "/",
  page_sizes: Iterable[int] = (50, 100, 200),
  include_page_sizes: bool = True,
) -> str:
  if limit <= 0:
    limit = 100
  total_pages = max(1, (total + limit - 1) // limit)
  current_page = min(total_pages, (offset // limit) + 1)
  base_path = base_path or "/"

  def _link(page: int, text: str, disabled: bool = False, active: bool = False) -> str:
    if disabled:
      return f'<span class="pager-item disabled">{html.escape(text, quote=True)}</span>'
    cls = "pager-item active" if active else "pager-item"
    page_offset = max(0, (page - 1) * limit)
    return f'<a class="{cls}" href="{base_path}?limit={limit}&offset={page_offset}">{html.escape(text, quote=True)}</a>'

  parts = ['<div class="pager">']
  parts.append(_link(1, "首页", disabled=current_page == 1))
  parts.append(_link(max(1, current_page - 1), "上一页", disabled=current_page == 1))

  start_page = max(1, current_page - 2)
  end_page = min(total_pages, current_page + 2)
  if start_page > 1:
    parts.append(_link(1, "1"))
    if start_page > 2:
      parts.append('<span class="pager-ellipsis">...</span>')

  for page in range(start_page, end_page + 1):
    parts.append(_link(page, str(page), active=(page == current_page)))

  if end_page < total_pages:
    if end_page < total_pages - 1:
      parts.append('<span class="pager-ellipsis">...</span>')
    parts.append(_link(total_pages, str(total_pages)))

  parts.append(_link(min(total_pages, current_page + 1), "下一页", disabled=current_page == total_pages))
  parts.append(_link(total_pages, "尾页", disabled=current_page == total_pages))
  parts.append(
    '<span class="pager-summary">'
    + f'第 {current_page} / {total_pages} 页 · 共 {total} 条'
    + '</span>'
  )
  if include_page_sizes:
    parts.append('<span class="pager-divider">|</span>')
    for sz in page_sizes:
      sz_int = int(sz)
      if sz_int <= 0:
        continue
      cls = "pager-item active" if sz_int == limit else "pager-item"
      parts.append(f'<a class="{cls}" href="{base_path}?limit={sz_int}&offset=0">{sz_int}/页</a>')
  parts.append('</div>')
  return "".join(parts)


def render_data_browser_batch_rows_html(
  batches: Iterable[Any],
  *,
  format_datetime_local: Callable[[Optional[str]], str],
) -> str:
  def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)

  def safe_href(url: str) -> str:
    url = url or ""
    if url.startswith("http://") or url.startswith("https://"):
      return esc(url)
    return "#"

  rows = []
  for batch in batches:
    rows.append(
      "<tr><td>"
      + esc(batch["id"])
      + "</td><td>"
      + esc(format_datetime_local(batch["received_at"]))
      + "</td><td>"
      + esc(((batch["page_title"] or "")[:80]))
      + '</td><td><a href="'
      + safe_href(batch["page_url"] or "")
      + '">'
      + esc((batch["page_url"] or "")[:64])
      + "</a></td></tr>"
    )
  return "".join(rows)


def render_data_browser_tweet_rows_html(
  rows: Iterable[Any],
  *,
  content_parser: Callable[[str], Any],
  normalize_whitespace: Callable[[str], str],
  format_tweet_datetime_local: Callable[[Optional[str]], str],
) -> str:
  def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)

  def safe_href(url: str) -> str:
    url = url or ""
    if url.startswith("http://") or url.startswith("https://"):
      return esc(url)
    return "#"

  tweet_rows = []
  for row in rows:
    tweet_id = row["tweet_id"]
    link = row["url"] or f"https://x.com/i/web/status/{tweet_id}"
    parsed_root = content_parser(str(row["content_html"] or ""))
    preview_html = render_tweet_content_html(
      normalize_tweet_content_parts(
        collect_tweet_content_parts(parsed_root),
        normalize_whitespace=normalize_whitespace,
      ),
      max_chars=280,
    )
    if not preview_html:
      preview_html = html.escape((row["content"] or "")[:280])
      if len(row["content"] or "") > 280:
        preview_html += "…"
    dt_local = esc(format_tweet_datetime_local(row["tweet_datetime"]))
    analyzed_flag = "✅" if row["is_analyzed"] else ""
    ingested_local = esc(format_tweet_datetime_local(row["last_updated_at"]))
    tweet_rows.append(
      "<tr><td>"
      + esc(row["handle"])
      + "</td><td>"
      + preview_html
      + '</td><td class="t">'
      + dt_local
      + '</td><td class="t">'
      + ingested_local
      + '</td><td style="text-align:center">'
      + analyzed_flag
      + '</td><td><a target="_blank" rel="noopener" href="'
      + safe_href(link)
      + '">查看</a></td></tr>'
    )
  return "".join(tweet_rows)


def render_data_browser_html(
  *,
  db_path: str,
  nav_html: str,
  total: int,
  row_count: int,
  limit: int,
  offset: int,
  nav_pager_html: str,
  tweet_rows_html: str,
) -> str:
  del db_path
  body_html = f"""
<section class="panel" style="margin-bottom:14px">
  <div class="meta" style="font-size:.95rem">共 <strong>{total}</strong> 条推文，当前显示 <strong>{row_count}</strong> 条（每页 {limit} 条，偏移 {offset}）。可直接通过分页快速跳转。</div>
</section>

<section class="panel">
  <div class="table-wrap data-table-wrap"><table><thead><tr><th>handle</th><th>content 预览</th><th>时间（本地）</th><th>入库时间</th><th>分析</th><th>操作</th></tr></thead><tbody>
  {tweet_rows_html or '<tr><td colspan="6">暂无推文</td></tr>'}
  </tbody></table></div>
</section>
<div class="pager-dock">{nav_pager_html}</div>
"""
  extra_css = (
    ".data-table-wrap thead th{white-space:nowrap}"
    ".data-table-wrap th,.data-table-wrap td{padding:6px 8px}"
    ".data-table-wrap td{line-height:1.45}"
    ".data-table-wrap td:last-child{white-space:nowrap}"
    ".data-table-wrap td.t{font-size:12px;color:#666}"
    ".page-shell{padding-bottom:96px}"
    ".pager-dock{position:fixed;left:0;right:0;bottom:0;z-index:40;padding:10px 16px;border-top:1px solid rgba(15,23,42,.1);background:rgba(245,245,247,.92);backdrop-filter:blur(10px)}"
    ".pager-dock .pager{max-width:1180px;margin:0 auto}"
    ".pager{display:flex;gap:8px;align-items:center;flex-wrap:wrap}"
    ".pager-item{display:inline-flex;align-items:center;justify-content:center;padding:8px 12px;border-radius:10px;border:1px solid rgba(15,23,42,.1);background:#fff;color:#1d1d1f;font-size:.9rem;font-weight:600}"
    ".pager-item.active{background:rgba(0,113,227,.1);border-color:rgba(0,113,227,.25);color:#0057b8}"
    ".pager-item.disabled{opacity:.45;cursor:not-allowed}"
    ".pager-ellipsis{padding:0 2px;color:#6e6e73}"
    ".pager-summary{margin-left:4px;color:#6e6e73;font-size:.88rem}"
    ".pager-divider{color:#d1d5db;margin:0 4px;font-size:1rem}"
  )
  _data_poll_js = """<script>
(function() {
  var _ver = null;
  async function _checkVersion() {
    try {
      var r = await fetch('/api/version');
      var d = await r.json();
      if (_ver === null) { _ver = d.ingest; return; }
      if (d.ingest !== _ver) { window.location.reload(); }
    } catch(e) {}
  }
  window.setInterval(_checkVersion, 10000);
  _checkVersion();
})();
</script>"""
  return _render_page_document(
    title="x-agent 数据库浏览",
    nav_html=nav_html,
    eyebrow="Data",
    heading="x-agent 数据库浏览",
    subtitle="用更克制的视觉层级呈现批次与推文，让主要阅读区域更宽、分页和筛选动作更短路径。",
    body_html=body_html,
    extra_css=extra_css,
    script_html=_data_poll_js,
  )
