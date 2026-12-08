"""转人工写操作幂等测试（Issue #40）。"""
from types import SimpleNamespace

import pytest
import pytest_asyncio
from app.db.base import AsyncSessionLocal, Base, engine
from app.db.compat import is_sqlite
from app.db.models import HandoffTicket
from app.services.agent import tools as tools_mod
from app.services.agent.handoff import create_handoff
from sqlalchemy import delete, func, select

pytestmark = pytest.mark.skipif(
    not is_sqlite(str(engine.url)),
    reason="幂等测试依赖 SQLite（Lite/CI 环境）",
)

KEY_PREFIX = "test-handoff-idem:"


@pytest_asyncio.fixture
async def db_ready():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        await session.execute(
            delete(HandoffTicket).where(
                HandoffTicket.idempotency_key.like(f"{KEY_PREFIX}%")
            )
        )
        await session.commit()
    yield
    async with AsyncSessionLocal() as session:
        await session.execute(
            delete(HandoffTicket).where(
                HandoffTicket.idempotency_key.like(f"{KEY_PREFIX}%")
            )
        )
        await session.commit()


@pytest.mark.asyncio
async def test_same_key_creates_one_ticket(db_ready):
    key = KEY_PREFIX + "s1:r1"
    first = await create_handoff(
        "需要人工", "物流异常", session_id="s1", user_id=1,
        persist=True, idempotency_key=key,
    )
    second = await create_handoff(
        "重复调用", "物流异常", session_id="s1", user_id=1,
        persist=True, idempotency_key=key,
    )

    assert first["persisted"] is True
    assert first["ticket_id"] == second["ticket_id"]
    assert second["duplicate"] is True

    async with AsyncSessionLocal() as session:
        count = (
            await session.execute(
                select(func.count(HandoffTicket.id)).where(
                    HandoffTicket.idempotency_key == key
                )
            )
        ).scalar()
    assert count == 1


@pytest.mark.asyncio
async def test_different_run_creates_new_ticket(db_ready):
    first = await create_handoff(
        "r1", "s", session_id="s1", user_id=1,
        persist=True, idempotency_key=KEY_PREFIX + "s1:r1",
    )
    second = await create_handoff(
        "r2", "s", session_id="s1", user_id=1,
        persist=True, idempotency_key=KEY_PREFIX + "s1:r2",
    )
    assert first["ticket_id"] != second["ticket_id"]
    assert second["duplicate"] is False


@pytest.mark.asyncio
async def test_tool_uses_server_side_run_id_for_idempotency(monkeypatch):
    captured: dict = {}

    async def fake_create_handoff(**kwargs):
        captured.update(kwargs)
        return {
            "ticket_id": "HD-TEST",
            "reason": kwargs["reason"],
            "summary": kwargs["summary"],
            "persisted": True,
            "duplicate": False,
        }

    monkeypatch.setattr(tools_mod, "create_handoff", fake_create_handoff)
    monkeypatch.setattr(
        tools_mod, "get_settings",
        lambda: SimpleNamespace(agent_allow_write_tools=True),
    )

    await tools_mod._escalate_to_human_impl(
        "需要人工",
        "摘要",
        {"configurable": {"session_id": "s1", "run_id": "r1", "user_id": 1}},
    )
    assert captured["idempotency_key"] == "s1:r1"
    assert captured["session_id"] == "s1"
