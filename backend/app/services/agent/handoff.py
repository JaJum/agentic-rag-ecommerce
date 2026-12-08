"""
转人工工单（A-10）。

写操作受 AGENT_ALLOW_WRITE_TOOLS 控制：
- true  ：写入 handoff_tickets 表
- false ：只生成工单号并返回模拟结果（默认，演示/CI 安全）
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.logging import get_logger

log = get_logger(__name__)

# 单进程写入串行化：唯一索引负责跨进程/并发兜底，锁负责减少无谓冲突
_handoff_lock = asyncio.Lock()


def new_ticket_id() -> str:
    """生成可读工单号：HD-20261110-A1B2"""
    return f"HD-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:4].upper()}"


def _record(ticket, *, duplicate: bool = False) -> dict[str, Any]:
    """把 ORM 工单转成工具层返回结构。"""
    return {
        "ticket_id": ticket.id,
        "reason": ticket.reason,
        "summary": ticket.summary,
        "persisted": True,
        "duplicate": duplicate,
    }


async def create_handoff(
    reason: str,
    summary: str,
    session_id: str | None = None,
    user_id: int | None = None,
    persist: bool = False,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """创建转人工工单；persist=False 时只返回模拟结果。

    idempotency_key 由服务端生成（session_id:run_id）。同一 run 内重复调用
    会返回已有工单，不会重复建单。
    """
    clean_reason = (reason or "").strip()[:255]
    clean_summary = (summary or "").strip()[:1000]
    record: dict[str, Any] = {
        "ticket_id": new_ticket_id(),
        "reason": clean_reason,
        "summary": clean_summary,
        "persisted": False,
        "duplicate": False,
        "idempotency_key": idempotency_key,
    }
    if not persist:
        log.info("agent.handoff.simulated", ticket_id=record["ticket_id"], reason=clean_reason)
        return record

    from app.db.base import AsyncSessionLocal
    from app.db.models import HandoffTicket

    async with _handoff_lock:
        async with AsyncSessionLocal() as session:
            if idempotency_key:
                existing = (
                    await session.execute(
                        select(HandoffTicket).where(
                            HandoffTicket.idempotency_key == idempotency_key
                        )
                    )
                ).scalars().first()
                if existing is not None:
                    log.info(
                        "agent.handoff.idempotent_hit",
                        ticket_id=existing.id,
                        key=idempotency_key,
                    )
                    return _record(existing, duplicate=True)

            ticket = HandoffTicket(
                id=record["ticket_id"],
                session_id=session_id,
                user_id=user_id,
                idempotency_key=idempotency_key,
                reason=clean_reason,
                summary=clean_summary,
            )
            session.add(ticket)
            try:
                await session.commit()
            except IntegrityError:
                # 并发插入撞唯一索引：回滚后返回已存在工单
                await session.rollback()
                if not idempotency_key:
                    raise
                existing = (
                    await session.execute(
                        select(HandoffTicket).where(
                            HandoffTicket.idempotency_key == idempotency_key
                        )
                    )
                ).scalars().first()
                if existing is None:
                    raise
                log.info(
                    "agent.handoff.idempotent_race",
                    ticket_id=existing.id,
                    key=idempotency_key,
                )
                return _record(existing, duplicate=True)

    record["persisted"] = True
    log.info("agent.handoff.created", ticket_id=record["ticket_id"], reason=clean_reason)
    return record
