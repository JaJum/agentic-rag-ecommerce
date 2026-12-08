"""上下文长度限制：单块与总预算，防止超长文档挤爆 Prompt。"""

CHUNK_MAX_CHARS = 4000
TOTAL_MAX_CHARS = 12000
TRUNCATED_SUFFIX = "\n…（内容已截断）"


def truncate_text(text: str, max_chars: int) -> str:
    """按字符数截断，并保留明确标记。"""
    text = text or ""
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    keep = max(0, max_chars - len(TRUNCATED_SUFFIX))
    return text[:keep].rstrip() + TRUNCATED_SUFFIX


def limit_blocks(
    blocks: list[tuple[str, str]],
    *,
    chunk_max: int = CHUNK_MAX_CHARS,
    total_max: int = TOTAL_MAX_CHARS,
) -> list[tuple[str, str]]:
    """限制每个块的正文长度与所有块的总额度。

    blocks 为 (header, text)。至少保留第一个块，即使它本身超过总预算。
    """
    out: list[tuple[str, str]] = []
    used = 0
    for header, text in blocks:
        body = truncate_text(text, chunk_max)
        size = len(header) + len(body) + 1
        if out and used + size > total_max:
            break
        if not out and size > total_max:
            # 第一条也要守住总预算；header 已占用的部分从正文里扣掉
            body = truncate_text(body, max(1, total_max - len(header) - 1))
            size = len(header) + len(body) + 1
        out.append((header, body))
        used += size
    return out
