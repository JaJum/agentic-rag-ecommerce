"""同会话并发隔离与按 run 停止（Issue #29）。"""
import asyncio
from types import SimpleNamespace

import pytest
from app.api.v1 import chat as chat_mod
from app.core.exceptions import BizError
from app.schemas.chat import ChatStreamRequest, SessionIdIn


@pytest.fixture(autouse=True)
def clean_run_state():
    chat_mod._active_runs.clear()
    chat_mod._stop_events.clear()
    yield
    chat_mod._active_runs.clear()
    chat_mod._stop_events.clear()


def test_same_session_run_is_rejected():
    """同一会话第二次登记直接 409，释放后可再次登记。"""
    first = chat_mod._begin_run("s1")
    with pytest.raises(BizError) as exc:
        chat_mod._begin_run("s1")
    assert exc.value.code == "SESSION_BUSY"
    assert exc.value.status_code == 409

    chat_mod._end_run("s1", first)
    second = chat_mod._begin_run("s1")
    assert second != first


@pytest.mark.asyncio
async def test_stop_only_sets_matching_run(monkeypatch):
    """stop 只置位指定 run，不影响其它会话。"""
    r1 = chat_mod._begin_run("s1")
    r2 = chat_mod._begin_run("s2")
    e1, e2 = asyncio.Event(), asyncio.Event()
    chat_mod._stop_events[r1] = e1
    chat_mod._stop_events[r2] = e2

    async def fake_get_session(db, user_id, session_id):
        return SimpleNamespace(id=session_id)

    monkeypatch.setattr(chat_mod.session_service, "get_user_session", fake_get_session)

    out = await chat_mod.stop_generation(
        SessionIdIn(session_id="s1", run_id=r1),
        user=SimpleNamespace(id=1),
        db=None,
    )
    assert out["run_id"] == r1
    assert e1.is_set()
    assert not e2.is_set()

    with pytest.raises(BizError) as exc:
        await chat_mod.stop_generation(
            SessionIdIn(session_id="s1", run_id=r2),
            user=SimpleNamespace(id=1),
            db=None,
        )
    assert exc.value.code == "RUN_NOT_FOUND"


@pytest.mark.asyncio
async def test_stop_without_run_id_uses_active_run(monkeypatch):
    """兼容旧前端：只传 session_id 时停止当前活动 run。"""
    r2 = chat_mod._begin_run("s2")
    event = asyncio.Event()
    chat_mod._stop_events[r2] = event

    async def fake_get_session(db, user_id, session_id):
        return SimpleNamespace(id=session_id)

    monkeypatch.setattr(chat_mod.session_service, "get_user_session", fake_get_session)

    out = await chat_mod.stop_generation(
        SessionIdIn(session_id="s2"),
        user=SimpleNamespace(id=1),
        db=None,
    )
    assert out["run_id"] == r2
    assert event.is_set()


@pytest.mark.asyncio
async def test_chat_stream_rejects_second_run(monkeypatch):
    """已有活动 run 时，chat_stream 在落库前返回 409。"""
    chat_mod._active_runs["s1"] = "existing-run"

    monkeypatch.setattr(chat_mod, "check_rate_limit", lambda *a, **k: None)
    monkeypatch.setattr(chat_mod, "clean_input", lambda q: q)
    monkeypatch.setattr(chat_mod, "check_sensitive", lambda q: None)

    async def fake_get_session(db, user_id, session_id):
        return SimpleNamespace(id=session_id, title="t")

    monkeypatch.setattr(chat_mod.session_service, "get_user_session", fake_get_session)

    with pytest.raises(BizError) as exc:
        await chat_mod.chat_stream(
            ChatStreamRequest(session_id="s1", query="hi"),
            user=SimpleNamespace(id=1),
            db=SimpleNamespace(),
        )
    assert exc.value.code == "SESSION_BUSY"
    assert chat_mod._active_runs["s1"] == "existing-run"
