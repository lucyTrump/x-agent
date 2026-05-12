from typing import Any, Dict, List, Optional


def get_analysis_trigger_state(
    backlog: Optional[Dict[str, Any]],
    *,
    now_unix: float,
    trigger_min_tweets: int,
    trigger_min_chars: int,
    schedule_interval_sec: int,
) -> Dict[str, Any]:
    backlog = backlog or {}
    pending_tweets = int(backlog.get("pendingTweetCount") or 0)
    pending_analyzable = int(backlog.get("pendingAnalyzableTweetCount") or 0)
    pending_chars = int(backlog.get("pendingCharCount") or 0)
    oldest_pending_unix = float(backlog.get("oldestPendingUnix") or 0.0)
    count_threshold = max(1, trigger_min_tweets)
    char_threshold = max(1, trigger_min_chars)
    max_wait_sec = max(1, schedule_interval_sec)
    waited_sec = max(0.0, now_unix - oldest_pending_unix) if oldest_pending_unix > 0 else 0.0

    count_ratio = min(1.0, pending_analyzable / count_threshold) if count_threshold > 0 else 1.0
    char_ratio = min(1.0, pending_chars / char_threshold) if char_threshold > 0 else 1.0
    time_ratio = min(1.0, waited_sec / max_wait_sec) if oldest_pending_unix > 0 else 0.0
    progress_ratio = max(count_ratio, char_ratio, time_ratio)

    trigger_reason = ""
    if pending_analyzable > 0:
        if pending_chars >= char_threshold:
            trigger_reason = "char-threshold"
        elif pending_analyzable >= count_threshold:
            trigger_reason = "count-threshold"
        elif oldest_pending_unix > 0 and waited_sec >= max_wait_sec:
            trigger_reason = "max-wait"

    missing_tweets = max(0, count_threshold - pending_analyzable)
    missing_chars = max(0, char_threshold - pending_chars)
    missing_wait_sec = max(0, int(round(max_wait_sec - waited_sec))) if oldest_pending_unix > 0 else max_wait_sec

    if pending_tweets <= 0:
        progress_hint = "等待新收集数据"
    elif trigger_reason:
        progress_hint = "已满足触发条件，满足即自动分析"
    else:
        progress_hint = f"还差 {missing_tweets} 条 或 {missing_chars} 字，或等待 {missing_wait_sec} 秒"

    return {
        "triggerReady": bool(trigger_reason),
        "triggerReason": trigger_reason,
        "progressRatio": progress_ratio,
        "progressPercent": int(round(progress_ratio * 100)),
        "progressHint": progress_hint,
        "countRatio": count_ratio,
        "charRatio": char_ratio,
        "timeRatio": time_ratio,
        "countThreshold": count_threshold,
        "charThreshold": char_threshold,
        "maxWaitSec": max_wait_sec,
        "waitedSec": int(round(waited_sec)),
        "missingTweets": missing_tweets,
        "missingChars": missing_chars,
        "missingWaitSec": missing_wait_sec,
    }


def format_analysis_for_telegram(
    *,
    report: Dict[str, Any],
    metadata: Dict[str, Any],
    ingest_batch_id: int,
    analysis_run_id: int,
    tweet_count: int,
) -> str:
    lines = [
        f"x-agent 分析完成 #{analysis_run_id}",
        f"批次: {ingest_batch_id}",
        f"推文数: {tweet_count}",
    ]
    page_title = str((metadata or {}).get("title") or "").strip()
    page_url = str((metadata or {}).get("url") or "").strip()
    if page_title:
        lines.append(f"页面: {page_title}")
    if page_url:
        lines.append(f"链接: {page_url}")

    summary = str(report.get("executive_summary") or "").strip()
    if summary:
        lines.extend(["", "执行摘要", summary])

    opportunities = report.get("monetization_opportunities") or []
    if isinstance(opportunities, list) and opportunities:
        lines.append("")
        lines.append("赚钱机会")
        for item in opportunities[:3]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "未命名机会").strip()
            action = str(item.get("action") or "").strip()
            urgency = str(item.get("urgency") or "").strip()
            line = f"- {title}"
            if urgency:
                line += f" | 紧急度: {urgency}"
            if action:
                line += f" | 动作: {action}"
            lines.append(line)

    actions = report.get("action_plan_24h") or []
    if isinstance(actions, list) and actions:
        lines.append("")
        lines.append("24h 动作")
        for action in actions[:5]:
            action_text = str(action or "").strip()
            if action_text:
                lines.append(f"- {action_text}")

    risks = report.get("risks") or []
    if isinstance(risks, list) and risks:
        lines.append("")
        lines.append("风险")
        for risk in risks[:3]:
            risk_text = str(risk or "").strip()
            if risk_text:
                lines.append(f"- {risk_text}")

    return "\n".join(lines).strip()


def split_telegram_message(text: str, limit: int = 3500) -> List[str]:
    normalized = (text or "").strip()
    if not normalized:
        return []
    if len(normalized) <= limit:
        return [normalized]

    chunks: List[str] = []
    current = ""
    for line in normalized.splitlines():
        candidate = line if not current else current + "\n" + line
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
        if len(line) <= limit:
            current = line
            continue
        start = 0
        while start < len(line):
            chunks.append(line[start : start + limit])
            start += limit
        current = ""
    if current:
        chunks.append(current)
    return chunks
