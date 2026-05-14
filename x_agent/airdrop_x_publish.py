"""两阶段：空投观察全量热度排序（LLM）→ 选中项生成 X 发帖文案（LLM）。"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List

_URLISH = re.compile(
    r"https?://[^\s\]\)>'\"]+|(?:www\.)[a-z0-9][-a-z0-9.]*[a-z0-9]\.[a-z]{2,}[^\s\]\)>'\"]*",
    re.IGNORECASE,
)
_X_TWITTER_HOST = re.compile(
    r"(?:https?://)?(?:www\.)?(?:x\.com|twitter\.com)/[^\s\]\)>'\"]+",
    re.IGNORECASE,
)


def strip_urls_for_x_publish(text: str) -> str:
    """去掉可点击外链，降低模型照抄推文链接的概率。"""
    if not text or not isinstance(text, str):
        return ""
    s = _X_TWITTER_HOST.sub("", str(text))
    s = _URLISH.sub("", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def _sanitize_scalar(v: Any) -> Any:
    if isinstance(v, str):
        return strip_urls_for_x_publish(v)
    if isinstance(v, list):
        return [_sanitize_scalar(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _sanitize_scalar(val) for k, val in v.items()}
    return v


def sanitize_airdrop_watchlist(items: List[Any]) -> List[Dict[str, Any]]:
    """深拷贝并清洗字符串字段中的 URL。"""
    out: List[Dict[str, Any]] = []
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        item = {str(k): _sanitize_scalar(v) for k, v in raw.items()}
        out.append(item)
    return out


AIRDROP_RANK_SYSTEM = (
    "你是加密推特（X）生态里的「撸毛 / 空投情报」老手，只做一件事：阅读本次分析报告里的 airdrop_watchlist 全量条目，"
    "根据条目内给出的证据强度、讨论信号、阶段紧迫度、可执行性，判断相对「热度 / 值得先聊」的排序。\n"
    "硬性规则：\n"
    "1. 只能依据用户消息里提供的 JSON 做判断，禁止编造 TVL、人数、官方公告、上所时间等输入中不存在的数据。\n"
    "2. 输出必须是严格 JSON 对象，不要 Markdown，不要代码围栏，不要任何 JSON 外的文字。\n"
    "3. ranked_indices 必须是 0 到 N-1 的一个排列（N 为 airdrop_watchlist 长度）；每个下标恰好出现一次。\n"
    "4. recommended_count 为整数，取值 1 到 min(3, N)。热度断层明显时可以取 1 或 2，不必凑满 3。\n"
    "5. 若 N=0，返回 {\"recommended_count\":0,\"ranked_indices\":[],\"overall_note\":\"\"}。\n"
    "6. overall_note 用一两句中文概括你为何这样排；per_rank_notes 为数组，与 ranked_indices 等长，每项一句中文说明该条目的相对热度理由（可写「证据弱」）。\n"
)


def build_airdrop_rank_user_message(
    *,
    airdrop_watchlist: List[Dict[str, Any]],
    executive_summary: str,
) -> str:
    payload = {
        "airdrop_watchlist": airdrop_watchlist,
        "executive_summary_excerpt": (executive_summary or "")[:1200],
    }
    return (
        "请基于以下 JSON 完成热度排序与条数建议。\n"
        "返回 JSON 字段：recommended_count, ranked_indices, overall_note, per_rank_notes（要求见 system）。\n\n"
        f"{json.dumps(payload, ensure_ascii=False)}"
    )


def _normalize_ranked_indices(ranked: Any, n: int) -> List[int]:
    if n <= 0:
        return []
    seen: set[int] = set()
    out: List[int] = []
    if isinstance(ranked, list):
        for x in ranked:
            try:
                idx = int(x)
            except (TypeError, ValueError):
                continue
            if 0 <= idx < n and idx not in seen:
                seen.add(idx)
                out.append(idx)
    for i in range(n):
        if i not in seen:
            out.append(i)
    return out


def _coerce_recommended_count(raw: Any, n: int) -> int:
    if n <= 0:
        return 0
    try:
        v = int(raw)
    except (TypeError, ValueError):
        v = min(3, n)
    return max(1, min(min(3, n), v))


def apply_airdrop_rank_response(
    llm_obj: Dict[str, Any],
    *,
    original_watchlist: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """把模型 JSON 与原始列表对齐，产出 selected_items 等稳定结构。"""
    n = len(original_watchlist)
    if n == 0:
        return {
            "recommended_count": 0,
            "ranked_indices": [],
            "selected_items": [],
            "overall_note": str((llm_obj or {}).get("overall_note") or "").strip(),
            "per_rank_notes": [],
            "raw": llm_obj,
        }
    ranked_indices = _normalize_ranked_indices((llm_obj or {}).get("ranked_indices"), n)
    recommended_count = _coerce_recommended_count((llm_obj or {}).get("recommended_count"), n)
    pick = ranked_indices[:recommended_count]
    selected = [original_watchlist[i] for i in pick if 0 <= i < len(original_watchlist)]
    notes_raw = (llm_obj or {}).get("per_rank_notes")
    per_notes: List[str] = []
    if isinstance(notes_raw, list):
        per_notes = [str(x).strip() for x in notes_raw[: len(ranked_indices)]]
    while len(per_notes) < len(ranked_indices):
        per_notes.append("")
    return {
        "recommended_count": recommended_count,
        "ranked_indices": ranked_indices,
        "selected_indices": pick,
        "selected_items": selected,
        "overall_note": str((llm_obj or {}).get("overall_note") or "").strip(),
        "per_rank_notes": per_notes[: len(ranked_indices)],
        "raw": llm_obj,
    }


AIRDROP_DRAFT_SYSTEM = (
    "你要把给定的「空投观察」若干条（已经过热度筛选）改写成适合发在 X（Twitter）上的中文发帖正文。"
    "语气：自然、像多年撸毛的老炮在分享自己的观察，可以带一点个人态度，但不要营销号腔，不要「家人们」。\n"
    "内容要求：\n"
    "1. 本轮正文里最多覆盖输入中的全部条目（通常 1～3 条）；不要凭空新增项目。\n"
    "2. 适度加入个人判断式短评（基于输入里的 why / actions，不要编造事实）。\n"
    "3. 若 likely_actions / 文本里存在可执行步骤，用简短编号列表写出（3～6 步内）；不确定就提醒「自行核对官推/文档」。\n"
    "4. 适度使用中文关键词与 2～5 个 hashtag（如 #Airdrop #测试网），不要标签刷屏。\n"
    "5. 严禁输出任何可点击推文链接：不要 http(s)://、不要 t.co/、不要 x.com/、不要 twitter.com/、不要裸 www 域名链。"
    "如需指代舆情，用「有人在传」「社区在聊」这类表述，不要贴原作者推文 URL。\n"
    "6. 结尾可加一句轻量风险提示（如 DYOR），非必须。\n"
    "7. 输出必须是严格 JSON：字段 main_tweet（字符串，主帖正文）, thread（字符串数组，可为空或 1～4 条续帖）, hashtags_line（可选，单独一行标签）。\n"
    "8. main_tweet 与 thread 内不要重复 hashtags_line 的全部标签，可二选一或轻微重叠。\n"
    "9. 适度使用 Unicode emoji 点缀语气（例如 🔥✨⚠️📌 等），不要整屏堆满表情，与中文混排要自然、有呼吸感。\n"
)


def build_airdrop_draft_user_message(*, selected_items: List[Dict[str, Any]]) -> str:
    payload = {"selected_airdrop_items": selected_items}
    return (
        "请将以下 JSON 里的 selected_airdrop_items 改写成 X 发帖 JSON（字段见 system）。\n\n"
        f"{json.dumps(payload, ensure_ascii=False)}"
    )


def apply_airdrop_draft_response(llm_obj: Dict[str, Any]) -> Dict[str, Any]:
    main_tweet = str((llm_obj or {}).get("main_tweet") or "").strip()
    thread_raw = (llm_obj or {}).get("thread")
    thread: List[str] = []
    if isinstance(thread_raw, list):
        thread = [str(x).strip() for x in thread_raw if str(x).strip()]
    hashtags = str((llm_obj or {}).get("hashtags_line") or "").strip()
    return {
        "main_tweet": main_tweet,
        "thread": thread,
        "hashtags_line": hashtags,
        "raw": llm_obj,
    }
