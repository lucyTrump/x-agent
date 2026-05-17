"""两阶段：空投观察全量热度排序（LLM）→ 选中项生成 X 发帖文案（LLM + humanizer 规则）。"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from x_agent.analysis_prompt_template import humanizer_writing_patterns

_URLISH = re.compile(
    r"https?://[^\s\]\)>'\"]+|(?:www\.)[a-z0-9][-a-z0-9.]*[a-z0-9]\.[a-z]{2,}[^\s\]\)>'\"]*",
    re.IGNORECASE,
)
_X_TWITTER_HOST = re.compile(
    r"(?:https?://)?(?:www\.)?(?:x\.com|twitter\.com)/[^\s\]\)>'\"]+",
    re.IGNORECASE,
)

AIRDROP_DRAFT_VARIANT_COUNT = 3

AI_TASTE_BANNED_PHRASES = (
    "总结如下",
    "以下是",
    "值得关注的是",
    "这表明",
    "总的来说",
    "综上所述",
    "建议关注",
    "作为AI",
    "作为 AI",
    "基于以上分析",
)

TEMPLATE_OPENING_REWRITES = (
    (re.compile(r"^这批空投项目"), "空投"),
    (re.compile(r"^这批"), ""),
    (re.compile(r"^这类"), ""),
    (re.compile(r"^这条"), ""),
    (re.compile(r"^这个"), ""),
)

_ICON_RE = re.compile("[🔥✨⚠📌🧵🪂👀✅❌💡🔍📝]")
_SENTENCE_BREAK_RE = re.compile(r"(?<=[。！？!?])\s*(?=[^\n])")

_AIRDROP_DRAFT_TASK_PREFIX = (
    "You rewrite selected airdrop watch items into Simplified Chinese posts for X (Twitter).\n"
    "This is not an analyst report. Write like a real account: judgment, hesitation, and voice—not a template.\n\n"
    "Compliance (always):\n"
    "- Use only facts from the input JSON; do not invent TVL, user counts, listings, or official announcements.\n"
    "- No profit promises, no hard shill; uncertainty is fine.\n"
    "- No clickable links: no http(s)://, t.co, x.com, twitter.com, or bare www URLs.\n"
    "- Output strict JSON only—no Markdown, no draft sections, no text outside JSON.\n\n"
    "Creative direction:\n"
    "- Apply the humanizer anti-AI patterns below to every narrative string you write.\n"
    "- Let the content drive tone, length, and structure; do not force fixed personas or copy viral tweet templates.\n"
    "- Each of the 3 variants must feel meaningfully different (angle, rhythm, or how much you say in thread).\n"
    "- style: one short free-form label you choose (e.g. 「先观望」「偏急」「拆成线程」)—not a preset enum.\n"
    "- thread: use only when the input warrants it; otherwise [].\n"
    "- hashtags_line: 0–3 tags, optional; do not repeat the same tags in main_tweet.\n"
    "- Emoji: use when natural for the voice; never stack icons or add filler lines just to hit a quota.\n\n"
)

_AIRDROP_DRAFT_TASK_SUFFIX = (
    "\n\n## Airdrop draft process (JSON, single response)\n"
    "1. Read selected_airdrop_items in the user message.\n"
    "2. Internally humanize—remove AI slop, vary rhythm, keep a human pulse (see patterns above).\n"
    "3. Write exactly "
    f"{AIRDROP_DRAFT_VARIANT_COUNT} "
    "variants in Simplified Chinese.\n"
    "4. Self-check each variant: ai_taste_score 0–10 (0 = very human); if >5, rewrite before output.\n"
    "5. Set selected_variant_index to the variant you would actually post.\n"
    "6. Return JSON: {selected_variant_index, variants} where each variant has "
    "style, main_tweet, thread, hashtags_line, ai_taste_score, ai_taste_notes, needs_rewrite.\n"
)


def build_airdrop_draft_system_prompt() -> str:
    return _AIRDROP_DRAFT_TASK_PREFIX + humanizer_writing_patterns() + _AIRDROP_DRAFT_TASK_SUFFIX


def strip_urls_for_x_publish(text: str) -> str:
    """去掉可点击外链，降低模型照抄推文链接的概率，同时保留推文换行节奏。"""
    if not text or not isinstance(text, str):
        return ""
    s = _X_TWITTER_HOST.sub("", str(text))
    s = _URLISH.sub("", s)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in s.splitlines()]
    s = "\n".join(lines)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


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


def build_airdrop_draft_user_message(*, selected_items: List[Dict[str, Any]]) -> str:
    payload = {"selected_airdrop_items": selected_items}
    banned = "、".join(AI_TASTE_BANNED_PHRASES)
    return (
        "Rewrite the JSON below into X post drafts.\n"
        f"Return exactly {AIRDROP_DRAFT_VARIANT_COUNT} variants that differ in voice/angle; "
        "let the item content guide how you write—no preset style checklist.\n"
        f"Avoid AI-report phrasing such as: {banned}.\n"
        "Apply the humanizer rules from system (natural rhythm, specific, no slop).\n\n"
        f"{json.dumps(payload, ensure_ascii=False)}"
    )


def _coerce_ai_taste_score(raw: Any) -> int:
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return 5
    return max(0, min(10, v))


def _contains_icon(text: str) -> bool:
    return bool(_ICON_RE.search(text or ""))


def _split_into_tweet_lines(text: str) -> List[str]:
    """把模型返回的一坨纯文案修成更像 X 的短行节奏。"""
    cleaned = strip_urls_for_x_publish(text)
    if not cleaned:
        return []
    if "\n\n" in cleaned:
        blocks = [b.strip() for b in cleaned.split("\n\n") if b.strip()]
        if blocks:
            return blocks
    raw_lines: List[str] = []
    for block in re.split(r"\n+", cleaned):
        block = block.strip()
        if not block:
            continue
        raw_lines.extend(x.strip() for x in _SENTENCE_BREAK_RE.split(block) if x.strip())
    return raw_lines or [cleaned]


def _rewrite_template_opening(line: str) -> str:
    """避免模型反复用「这批/这类/这条」这种模板化开场。"""
    s = (line or "").strip()
    for pattern, replacement in TEMPLATE_OPENING_REWRITES:
        rewritten = pattern.sub(replacement, s, count=1).strip()
        if rewritten != s:
            rewritten = re.sub(r"^[，,。\s]+", "", rewritten).strip()
            return rewritten or s
    return s


def _light_format_main_tweet(text: str) -> str:
    """轻量后处理：去链、改模板开场；仅在完全无 emoji 时补一个 hook，不注入固定套话。"""
    lines = _split_into_tweet_lines(text)
    if not lines:
        return ""
    lines[0] = _rewrite_template_opening(lines[0])
    body = "\n\n".join(lines)
    if not _contains_icon(body) and lines[0]:
        lines[0] = f"👀 {lines[0]}"
        body = "\n\n".join(lines)
    return body


def _draft_variant_from_obj(obj: Dict[str, Any], *, default_style: str) -> Dict[str, Any]:
    style = str((obj or {}).get("style") or default_style).strip() or default_style
    main_tweet = _light_format_main_tweet(str((obj or {}).get("main_tweet") or "").strip())
    thread_raw = (obj or {}).get("thread")
    thread: List[str] = []
    if isinstance(thread_raw, list):
        thread = [strip_urls_for_x_publish(str(x).strip()) for x in thread_raw if str(x).strip()]
        thread = [x for x in thread if x]
    hashtags = strip_urls_for_x_publish(str((obj or {}).get("hashtags_line") or "").strip())
    score = _coerce_ai_taste_score((obj or {}).get("ai_taste_score"))
    needs_rewrite = bool((obj or {}).get("needs_rewrite")) or score > 5
    return {
        "style": style,
        "main_tweet": main_tweet,
        "thread": thread,
        "hashtags_line": hashtags,
        "ai_taste_score": score,
        "ai_taste_notes": str((obj or {}).get("ai_taste_notes") or "").strip(),
        "needs_rewrite": needs_rewrite,
    }


def _pick_best_draft_variant(variants: List[Dict[str, Any]], requested: Any) -> int:
    if not variants:
        return 0
    try:
        idx = int(requested)
    except (TypeError, ValueError):
        idx = -1
    if 0 <= idx < len(variants):
        cand = variants[idx]
        if cand.get("main_tweet") and not cand.get("needs_rewrite"):
            return idx
    scored = [
        (int(v.get("ai_taste_score") or 5), 1 if v.get("needs_rewrite") else 0, i)
        for i, v in enumerate(variants)
        if str(v.get("main_tweet") or "").strip()
    ]
    if not scored:
        return 0
    return min(scored)[2]


def apply_airdrop_draft_response(llm_obj: Dict[str, Any]) -> Dict[str, Any]:
    raw_variants = (llm_obj or {}).get("variants")
    variants: List[Dict[str, Any]] = []
    if isinstance(raw_variants, list):
        for i, raw in enumerate(raw_variants[:AIRDROP_DRAFT_VARIANT_COUNT]):
            if isinstance(raw, dict):
                v = _draft_variant_from_obj(raw, default_style=f"候选 {i + 1}")
                if v.get("main_tweet"):
                    variants.append(v)
    if not variants:
        v = _draft_variant_from_obj(llm_obj or {}, default_style="默认")
        if v.get("main_tweet"):
            variants.append(v)
    selected_idx = _pick_best_draft_variant(variants, (llm_obj or {}).get("selected_variant_index"))
    selected = variants[selected_idx] if variants else _draft_variant_from_obj({}, default_style="默认")
    return {
        "main_tweet": selected.get("main_tweet") or "",
        "thread": selected.get("thread") or [],
        "hashtags_line": selected.get("hashtags_line") or "",
        "selected_variant_index": selected_idx,
        "variants": variants,
        "raw": llm_obj,
    }
