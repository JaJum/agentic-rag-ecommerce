"""会话历史预算测试（Issue #38）。"""
from app.services.memory import MAX_MESSAGE_CHARS, build_history


def test_short_history_is_unchanged():
    messages = [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "你好，有什么可以帮你？"},
    ]
    assert build_history(messages) == messages


def test_long_history_gets_summary_and_keeps_latest():
    messages = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"msg-{i} " + "x" * 100}
        for i in range(20)
    ]
    out = build_history(messages, max_chars=600)
    assert out[0]["content"].startswith("[更早对话摘要]")
    assert "msg-0" in out[0]["content"]
    assert out[-1]["content"].startswith("msg-19")


def test_single_huge_message_is_truncated():
    out = build_history([{"role": "user", "content": "A" * 5000}])
    assert len(out[0]["content"]) == MAX_MESSAGE_CHARS


def test_recent_count_is_limited():
    messages = [{"role": "user", "content": f"m{i}"} for i in range(10)]
    out = build_history(messages, max_chars=10000, max_recent=3)
    recent = [m for m in out if not m["content"].startswith("[更早对话摘要]")]
    assert len(recent) == 3
    assert recent[-1]["content"] == "m9"


def test_empty_history():
    assert build_history([]) == []
