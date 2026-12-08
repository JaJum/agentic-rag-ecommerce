"""会话历史预算：保留最近消息 + 更早消息的轻量摘要。

不额外调用 LLM：把被预算裁掉的消息压缩成一段可读摘要，
既保留多轮上下文，又避免历史无限增长挤爆 Prompt。
"""
from __future__ import annotations

MAX_MESSAGE_CHARS = 2000
SUMMARY_MAX_CHARS = 600


def build_history(
    messages: list[dict],
    *,
    max_chars: int = 6000,
    max_recent: int = 6,
) -> list[dict]:
    """按字符预算构造 history。

    - 最近消息优先保留（最多 max_recent 条）；
    - 单条消息最多 MAX_MESSAGE_CHARS；
    - 被裁掉的更早消息生成「[更早对话摘要]」，总长最多 SUMMARY_MAX_CHARS。
    """
    normalized: list[dict] = []
    for item in messages or []:
        content = (item.get("content") or "").strip()
        if not content:
            continue
        role = item.get("role") if item.get("role") in {"user", "assistant"} else "user"
        normalized.append(
            {"role": role, "content": content[:MAX_MESSAGE_CHARS]}
        )

    if not normalized:
        return []

    recent: list[dict] = []
    used = 0
    for item in reversed(normalized):
        cost = len(item["content"]) + 16
        if recent and (len(recent) >= max_recent or used + cost > max_chars):
            break
        recent.append(item)
        used += cost
        if used >= max_chars:
            break
    recent.reverse()

    older = normalized[: len(normalized) - len(recent)]
    if not older:
        return recent

    # 摘要保留最早一条（通常是话题起点）+ 最近 11 条被裁消息
    digest_items = older[-12:]
    if len(older) > 12:
        digest_items = [older[0], *older[-11:]]
    digest = "；".join(
        f"{m['role']}: {m['content'][:80]}" for m in digest_items
    )
    summary = {
        "role": "assistant",
        "content": f"[更早对话摘要] {digest[:SUMMARY_MAX_CHARS]}",
    }

    # 摘要也要占预算：从最旧的一条 recent 开始丢，至少保留最后一条
    while len(recent) > 1:
        total = len(summary["content"]) + 16 + sum(
            len(m["content"]) + 16 for m in recent
        )
        if total <= max_chars:
            break
        recent.pop(0)

    return [summary] + recent
