import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib import error as urllib_error
from urllib import request as urllib_request

from x_agent.analysis_prompt_template import (
    build_localize_system_prompt,
    build_localize_user_prompt,
    default_profile,
    render_user_prompt,
)


def build_analysis_system_prompt() -> str:
    """内置默认 system prompt（与未写入设置库时的出厂模板一致）。"""
    return str(default_profile().get("systemPrompt") or "")


def build_analysis_user_prompt(input_payload: Dict[str, Any]) -> str:
    """内置默认 user 模板渲染（占位符由 analysis_prompt_template 定义）。"""
    return render_user_prompt(str(default_profile().get("userTemplate") or ""), input_payload)


def build_default_localize_system_prompt() -> str:
    return build_localize_system_prompt()


def _sanitize_remote_error_detail(text: str) -> str:
    masked = text or ""
    masked = re.sub(r"(?i)(Authorization\s*:\s*Bearer\s+)[^\s\",}]+", r"\1***", masked)
    masked = re.sub(
        r'(?i)(["\']?(?:api_?key|openai_key|key|token|secret|password)["\']?\s*[:=]\s*["\']?)[^"\'\s,}]+',
        r"\1***",
        masked,
    )
    return masked


def extract_chat_message_text(payload: Dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(part for part in parts if part).strip()
    return ""


def ping_openai_compatible_chat(
    *,
    openai_baseurl: str,
    openai_key: str,
    openai_model: str,
    timeout_sec: int,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
) -> str:
    """对 OpenAI 兼容网关发起一次极简 chat/completions，用于连通性自检（不要求 JSON 模式）。"""
    base = str(openai_baseurl or "").strip()
    key = str(openai_key or "").strip()
    model = str(openai_model or "").strip()
    if not base or not key or not model:
        raise RuntimeError("缺少 baseURL、API Key 或 model")
    endpoint = f"{base}/v1/chat/completions"
    body: Dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with one word: pong"}],
        "max_tokens": 16,
        "temperature": 0,
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib_request.Request(
        endpoint,
        data=data,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        request_timeout = max(5, int(timeout_sec))
        with urlopen(req, timeout=request_timeout) as resp:
            raw_response = resp.read().decode("utf-8", errors="replace")
        payload = json.loads(raw_response)
    except urllib_error.HTTPError as exc:
        detail = _sanitize_remote_error_detail(exc.read().decode("utf-8", errors="ignore"))
        raise RuntimeError(f"模型调用失败 HTTP {exc.code}: {detail[:500]}") from exc
    except urllib_error.URLError as exc:
        raise RuntimeError(f"模型调用失败: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"模型响应不是合法 JSON：{exc}") from exc
    except ValueError as exc:
        raise RuntimeError(f"模型调用参数无效: {exc}") from exc

    raw_text = extract_chat_message_text(payload)
    if not raw_text:
        raise RuntimeError("模型返回空内容")
    return raw_text


def strip_json_fence(text: str) -> str:
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    return stripped.strip()


def normalize_analysis_report(report: Dict[str, Any]) -> Dict[str, Any]:
    normalized = dict(report or {})
    list_keys = [
        "key_narratives",
        "monetization_opportunities",
        "airdrop_watchlist",
        "short_watchlist",
        "prediction_market_angles",
        "action_plan_24h",
        "risks",
        "notable_items",
    ]
    normalized["executive_summary"] = str(normalized.get("executive_summary") or "")
    for key in list_keys:
        value = normalized.get(key)
        normalized[key] = value if isinstance(value, list) else []
    return normalized


def call_analysis_model(
    *,
    prompt_text: str,
    openai_baseurl: str,
    openai_key: str,
    openai_model: str,
    analysis_timeout_sec: int,
    system_prompt: str,
    normalize_report: Callable[[Dict[str, Any]], Dict[str, Any]] = normalize_analysis_report,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
) -> Tuple[Dict[str, Any], str]:
    if not openai_baseurl or not openai_key:
        raise RuntimeError("缺少 OPENAI_BASEURL 或 OPENAI_KEY，无法执行分析")
    endpoint = f"{openai_baseurl}/v1/chat/completions"
    body = {
        "model": openai_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt_text},
        ],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib_request.Request(
        endpoint,
        data=data,
        headers={
            "Authorization": f"Bearer {openai_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=max(5, analysis_timeout_sec)) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"模型调用失败 HTTP {exc.code}: {detail[:500]}") from exc
    except urllib_error.URLError as exc:
        raise RuntimeError(f"模型调用失败: {exc}") from exc

    raw_text = extract_chat_message_text(payload)
    report = json.loads(strip_json_fence(raw_text) or "{}")
    return normalize_report(report), raw_text


LOCALIZE_RAW_DELIMITER = "\n\n=== localize ===\n\n"


def call_analysis_report_localize(
    report: Dict[str, Any],
    *,
    openai_baseurl: str,
    openai_key: str,
    openai_model: str,
    analysis_timeout_sec: int,
    localize_system_prompt: str,
    localize_user_prompt: str,
    normalize_report: Callable[[Dict[str, Any]], Dict[str, Any]] = normalize_analysis_report,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
    temperature: float = 0.35,
) -> Tuple[Dict[str, Any], str]:
    """Stage 2: humanize English narratives, translate to zh-CN, same JSON schema."""
    parsed, raw_text = _call_single_json_chat_completion(
        system_prompt=localize_system_prompt,
        user_prompt=localize_user_prompt,
        openai_baseurl=openai_baseurl,
        openai_key=openai_key,
        openai_model=openai_model,
        analysis_timeout_sec=analysis_timeout_sec,
        temperature=temperature,
        urlopen=urlopen,
    )
    return normalize_report(parsed), raw_text


def call_analysis_report_localize_with_fallback(
    report: Dict[str, Any],
    *,
    providers: List[Dict[str, str]],
    analysis_timeout_sec: int,
    localize_system_prompt: str,
    localize_user_prompt: str,
    normalize_report: Callable[[Dict[str, Any]], Dict[str, Any]] = normalize_analysis_report,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
    temperature: float = 0.35,
) -> Tuple[Dict[str, Any], str]:
    errors: List[str] = []
    for i, p in enumerate(providers):
        try:
            return call_analysis_report_localize(
                report,
                openai_baseurl=str((p or {}).get("baseurl") or "").strip(),
                openai_key=str((p or {}).get("key") or "").strip(),
                openai_model=str((p or {}).get("model") or "").strip(),
                analysis_timeout_sec=analysis_timeout_sec,
                localize_system_prompt=localize_system_prompt,
                localize_user_prompt=localize_user_prompt,
                normalize_report=normalize_report,
                urlopen=urlopen,
                temperature=temperature,
            )
        except RuntimeError as exc:
            errors.append(f"provider[{i}]({p.get('model', '')}): {exc}")
    raise RuntimeError(f"本地化阶段所有 provider 均调用失败：{'; '.join(errors)}")


def call_analysis_two_stage_with_fallback(
    *,
    prompt_text: str,
    providers: List[Dict[str, str]],
    analysis_timeout_sec: int,
    system_prompt: str,
    localize_system_prompt: str,
    build_localize_user: Callable[[Dict[str, Any]], str] = build_localize_user_prompt,
    normalize_report: Callable[[Dict[str, Any]], Dict[str, Any]] = normalize_analysis_report,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
    localize_temperature: float = 0.35,
) -> Tuple[Dict[str, Any], str]:
    """Stage 1 analysis JSON (English narratives) → stage 2 humanize + zh-CN."""
    report_en, raw_en = call_analysis_model_with_fallback(
        prompt_text=prompt_text,
        providers=providers,
        analysis_timeout_sec=analysis_timeout_sec,
        system_prompt=system_prompt,
        normalize_report=normalize_report,
        urlopen=urlopen,
    )
    localize_user = build_localize_user(report_en)
    report_zh, raw_zh = call_analysis_report_localize_with_fallback(
        report_en,
        providers=providers,
        analysis_timeout_sec=analysis_timeout_sec,
        localize_system_prompt=localize_system_prompt,
        localize_user_prompt=localize_user,
        normalize_report=normalize_report,
        urlopen=urlopen,
        temperature=localize_temperature,
    )
    combined_raw = f"{raw_en}{LOCALIZE_RAW_DELIMITER}{raw_zh}"
    return report_zh, combined_raw


def call_analysis_model_with_fallback(
    *,
    prompt_text: str,
    providers: List[Dict[str, str]],
    analysis_timeout_sec: int,
    system_prompt: str,
    normalize_report: Callable[[Dict[str, Any]], Dict[str, Any]] = normalize_analysis_report,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
) -> Tuple[Dict[str, Any], str]:
    """依次尝试 providers 列表中的每个 provider，返回第一个成功结果；全部失败则抛出 RuntimeError。"""
    errors: List[str] = []
    for i, p in enumerate(providers):
        try:
            return call_analysis_model(
                prompt_text=prompt_text,
                openai_baseurl=p.get("baseurl", ""),
                openai_key=p.get("key", ""),
                openai_model=p.get("model", ""),
                analysis_timeout_sec=analysis_timeout_sec,
                system_prompt=system_prompt,
                normalize_report=normalize_report,
                urlopen=urlopen,
            )
        except RuntimeError as exc:
            errors.append(f"provider[{i}]({p.get('model', '')}): {exc}")
    raise RuntimeError(f"所有 provider 均调用失败：{'; '.join(errors)}")


def _call_single_json_chat_completion(
    *,
    system_prompt: str,
    user_prompt: str,
    openai_baseurl: str,
    openai_key: str,
    openai_model: str,
    analysis_timeout_sec: int,
    temperature: float,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
) -> Tuple[Dict[str, Any], str]:
    """OpenAI-compatible chat/completions，强制 JSON 对象输出；不做分析报告字段归一化。"""
    if not openai_baseurl or not openai_key:
        raise RuntimeError("缺少 OPENAI_BASEURL 或 OPENAI_KEY，无法调用模型")
    endpoint = f"{openai_baseurl}/v1/chat/completions"
    body: Dict[str, Any] = {
        "model": openai_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": float(temperature),
        "response_format": {"type": "json_object"},
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib_request.Request(
        endpoint,
        data=data,
        headers={
            "Authorization": f"Bearer {openai_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=max(5, int(analysis_timeout_sec))) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"模型调用失败 HTTP {exc.code}: {detail[:500]}") from exc
    except urllib_error.URLError as exc:
        raise RuntimeError(f"模型调用失败: {exc}") from exc

    raw_text = extract_chat_message_text(payload)
    try:
        parsed = json.loads(strip_json_fence(raw_text) or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"模型返回非合法 JSON：{exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("模型返回的 JSON 顶层须为对象")
    return parsed, raw_text


def _call_single_chat_completion(
    *,
    system_prompt: str,
    user_prompt: str,
    openai_baseurl: str,
    openai_key: str,
    openai_model: str,
    analysis_timeout_sec: int,
    temperature: float,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
) -> str:
    """OpenAI-compatible chat/completions，纯文本输出（无 JSON 模式）。"""
    if not openai_baseurl or not openai_key:
        raise RuntimeError("缺少 OPENAI_BASEURL 或 OPENAI_KEY，无法调用模型")
    endpoint = f"{openai_baseurl}/v1/chat/completions"
    body: Dict[str, Any] = {
        "model": openai_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": float(temperature),
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib_request.Request(
        endpoint,
        data=data,
        headers={
            "Authorization": f"Bearer {openai_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=max(5, int(analysis_timeout_sec))) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"模型调用失败 HTTP {exc.code}: {detail[:500]}") from exc
    except urllib_error.URLError as exc:
        raise RuntimeError(f"模型调用失败: {exc}") from exc

    raw_text = extract_chat_message_text(payload)
    if not raw_text:
        raise RuntimeError("模型返回空内容")
    return raw_text


def call_chat_completion_with_fallback(
    *,
    system_prompt: str,
    user_prompt: str,
    providers: List[Dict[str, str]],
    analysis_timeout_sec: int,
    temperature: float = 0.45,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
) -> str:
    """依次尝试 providers；返回助手纯文本。"""
    errors: List[str] = []
    for i, p in enumerate(providers):
        try:
            return _call_single_chat_completion(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                openai_baseurl=str((p or {}).get("baseurl") or "").strip(),
                openai_key=str((p or {}).get("key") or "").strip(),
                openai_model=str((p or {}).get("model") or "").strip(),
                analysis_timeout_sec=analysis_timeout_sec,
                temperature=temperature,
                urlopen=urlopen,
            )
        except RuntimeError as exc:
            errors.append(f"provider[{i}]({p.get('model', '')}): {exc}")
    raise RuntimeError(f"所有 provider 均调用失败：{'; '.join(errors)}")


def call_json_chat_completion_with_fallback(
    *,
    system_prompt: str,
    user_prompt: str,
    providers: List[Dict[str, str]],
    analysis_timeout_sec: int,
    temperature: float = 0.35,
    urlopen: Callable[..., Any] = urllib_request.urlopen,
) -> Tuple[Dict[str, Any], str]:
    """依次尝试 providers；返回 (dict, raw_text)。"""
    errors: List[str] = []
    for i, p in enumerate(providers):
        try:
            return _call_single_json_chat_completion(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                openai_baseurl=str((p or {}).get("baseurl") or "").strip(),
                openai_key=str((p or {}).get("key") or "").strip(),
                openai_model=str((p or {}).get("model") or "").strip(),
                analysis_timeout_sec=analysis_timeout_sec,
                temperature=temperature,
                urlopen=urlopen,
            )
        except RuntimeError as exc:
            errors.append(f"provider[{i}]({p.get('model', '')}): {exc}")
    raise RuntimeError(f"所有 provider 均调用失败：{'; '.join(errors)}")


def telegram_api_request(
    *,
    bot_token: str,
    method: str,
    payload: Dict[str, Any],
    urlopen: Callable[..., Any] = urllib_request.urlopen,
) -> Dict[str, Any]:
    if not bot_token:
        raise RuntimeError("缺少 TELEGRAM_BOT_TOKEN，无法推送 Telegram")

    endpoint = f"https://api.telegram.org/bot{bot_token}/{method}"
    req = urllib_request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=20) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Telegram 调用失败 HTTP {exc.code}: {detail[:300]}") from exc
    except urllib_error.URLError as exc:
        raise RuntimeError(f"Telegram 调用失败: {exc}") from exc

    if not result.get("ok"):
        raise RuntimeError(str(result.get("description") or "Telegram 返回失败"))
    return result


def resolve_telegram_chat_id(
    *,
    configured_chat_id: str,
    telegram_api_request: Callable[[str, Dict[str, Any]], Dict[str, Any]],
) -> str:
    if configured_chat_id:
        return configured_chat_id

    payload = telegram_api_request(
        "getUpdates",
        {"limit": 20, "timeout": 0, "allowed_updates": ["message", "channel_post"]},
    )
    for item in reversed(payload.get("result") or []):
        message = item.get("message") or item.get("channel_post") or {}
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id not in (None, ""):
            return str(chat_id)
    raise RuntimeError("未解析到 Telegram chat_id；请先给这个 bot 发一条消息，或在 .env 中设置 TELEGRAM_CHAT_ID")


def push_analysis_to_telegram(
    *,
    bot_token: str,
    configured_chat_id: str,
    report: Dict[str, Any],
    metadata: Dict[str, Any],
    ingest_batch_id: int,
    analysis_run_id: int,
    tweet_count: int,
    format_analysis_for_telegram: Callable[..., str],
    split_telegram_message: Callable[[str, int], List[str]],
    telegram_api_request: Callable[[str, Dict[str, Any]], Dict[str, Any]],
) -> Dict[str, str]:
    if not bot_token:
        return {"telegramStatus": "skipped", "telegramError": "缺少 TELEGRAM_BOT_TOKEN"}

    try:
        chat_id = resolve_telegram_chat_id(
            configured_chat_id=configured_chat_id,
            telegram_api_request=telegram_api_request,
        )
        message = format_analysis_for_telegram(
            report=report,
            metadata=metadata,
            ingest_batch_id=ingest_batch_id,
            analysis_run_id=analysis_run_id,
            tweet_count=tweet_count,
        )
        for chunk in split_telegram_message(message, 3500):
            telegram_api_request(
                "sendMessage",
                {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True},
            )
        return {"telegramStatus": "sent", "telegramError": ""}
    except Exception as exc:  # noqa: BLE001
        return {"telegramStatus": "failed", "telegramError": str(exc)}