"""OpenAI 兼容网关目录：URL 规范化、拉取 /v1/models 列表。"""

from __future__ import annotations

import json
from typing import Any, Dict, List
from urllib import error as urllib_error
from urllib import request as urllib_request


def normalize_llm_baseurl(raw: str) -> str:
    """
    与 chat/completions 拼接规则一致：库内存「不含尾部 /v1」的根 URL。
    用户可输入 https://host/v1 或 https://host，均规范为 https://host。
    """
    s = (raw or "").strip().rstrip("/")
    if s.lower().endswith("/v1"):
        s = s[:-3].rstrip("/")
    return s


def normalize_catalog_key(raw: str) -> str:
    return (raw or "").strip()


def openai_models_endpoint(baseurl_normalized: str) -> str:
    return f"{baseurl_normalized.rstrip('/')}/v1/models"


def fetch_openai_compatible_model_ids(
    *,
    baseurl: str,
    api_key: str,
    timeout_sec: int,
    urlopen: Any = urllib_request.urlopen,
) -> List[str]:
    """
    GET {base}/v1/models，解析 OpenAI 风格 { "data": [ {"id": "..."} ] }；
    其它常见形态尝试顶层 data 数组。
    """
    root = normalize_llm_baseurl(baseurl)
    if not root:
        raise ValueError("baseurl 不能为空")
    k = normalize_catalog_key(api_key)
    if not k:
        raise ValueError("API Key 不能为空")
    url = openai_models_endpoint(root)
    req = urllib_request.Request(
        url,
        headers={
            "Authorization": f"Bearer {k}",
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urlopen(req, timeout=max(5, int(timeout_sec))) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib_error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"拉取模型列表失败 HTTP {exc.code}: {detail[:800]}") from exc
    except urllib_error.URLError as exc:
        raise RuntimeError(f"拉取模型列表失败: {exc}") from exc

    try:
        payload: Dict[str, Any] = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"模型列表响应不是合法 JSON：{exc}") from exc

    data = payload.get("data")
    if not isinstance(data, list):
        raise RuntimeError("模型列表响应缺少 data 数组")

    ids: List[str] = []
    for item in data:
        if isinstance(item, dict):
            mid = item.get("id")
            if isinstance(mid, str) and mid.strip():
                ids.append(mid.strip())
        elif isinstance(item, str) and item.strip():
            ids.append(item.strip())

    seen = set()
    out: List[str] = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def catalog_entry_public(entry: Dict[str, Any]) -> Dict[str, Any]:
    """去掉 key，供 API 与前端展示。"""
    models = entry.get("models")
    if not isinstance(models, list):
        models = []
    clean_models = [str(m) for m in models if isinstance(m, str) and m.strip()]
    return {
        "id": str(entry.get("id") or ""),
        "baseURL": str(entry.get("baseurl") or ""),
        "models": clean_models,
        "modelsFetchedAt": str(entry.get("modelsFetchedAt") or ""),
    }


def normalize_catalog_entry_for_storage(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    eid = str(raw.get("id") or "").strip()
    base = normalize_llm_baseurl(str(raw.get("baseurl") or ""))
    key = normalize_catalog_key(str(raw.get("key") or ""))
    if not eid or not base or not key:
        return None
    models_raw = raw.get("models")
    models: List[str] = []
    if isinstance(models_raw, list):
        for m in models_raw:
            if isinstance(m, str) and m.strip():
                models.append(m.strip())
    return {
        "id": eid,
        "baseurl": base,
        "key": key,
        "models": models,
        "modelsFetchedAt": str(raw.get("modelsFetchedAt") or "").strip(),
    }
