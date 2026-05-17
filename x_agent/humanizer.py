"""独立 Humanizer：任意纯文本润色（无 JSON / 空投等业务约束）。"""

from __future__ import annotations

MAX_HUMANIZE_INPUT_CHARS = 32_000


def validate_humanize_text(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        raise ValueError("缺少待润色正文")
    if len(text) > MAX_HUMANIZE_INPUT_CHARS:
        raise ValueError(f"正文超过上限 {MAX_HUMANIZE_INPUT_CHARS} 字符")
    return text


def build_humanize_user_message(text: str) -> str:
    return f"Humanize the following text:\n\n{text}"


def normalize_humanize_output(raw: str) -> str:
    """去掉模型可能返回的围栏或多余包裹。"""
    s = str(raw or "").strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    for prefix in ("Here is the rewritten text:", "Here's the rewritten text:", "润色后：", "润色结果："):
        if s.lower().startswith(prefix.lower()):
            s = s[len(prefix) :].strip()
    return s
