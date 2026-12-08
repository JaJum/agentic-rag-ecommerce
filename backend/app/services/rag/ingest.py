"""
文档入库链路编排与状态机：
uploaded → parsing → cleaning → chunking → embedding → indexing → completed
任一环节异常 → failed（记录 error_msg，可在界面重试）。
embedding：BGE-M3 批量向量化写入 Chroma；indexing：BM25 全量重建。
"""
import asyncio
from pathlib import Path

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.base import AsyncSessionLocal
from app.db.models import Chunk, Document
from app.services import bm25_index, vector_store
from app.services.cache import bump_index_version
from app.services.rag.chunking import build_chunks
from app.services.rag.cleaning import clean_text
from app.services.rag.parsing import ParsedFile, parse_file

log = get_logger(__name__)

# 上传文件存储目录（backend/data/uploads）
UPLOAD_DIR = Path(__file__).resolve().parents[3] / "data" / "uploads"


async def run_ingest(doc_id: str) -> None:
    """后台任务入口：跑完整入库链路（单文档失败不影响其它文档）。

    两阶段提交：
    1. 新分块先向量化（旧向量不动）；
    2. 用“排除旧文档 + 加入新分块”的视图重建 BM25；
    3. 单事务切换 chunks（删旧、插新、置 completed）；
    4. 切换成功后清理旧向量。

    任一步失败：删除本次新写入的向量、恢复 BM25、保留旧 chunks/旧向量，
    文档标记 failed 供重试，检索链路不会处于半坏状态。
    """
    async with AsyncSessionLocal() as session:
        doc = await session.get(Document, doc_id)
        if doc is None:
            log.warning("ingest.doc_missing", doc_id=doc_id)
            return

        old_chunk_ids: list[str] = []
        staged_vector_ids: list[str] = []
        bm25_rebuilt = False
        try:
            # 1. 解析（同步阻塞解析器放到线程池）
            await _set_stage(session, doc, "parsing", 10)
            parsed: ParsedFile = await asyncio.to_thread(
                parse_file, UPLOAD_DIR / doc.filename, doc.file_type
            )

            # 2. 清洗（仅文本型；表格行已结构化）
            await _set_stage(session, doc, "cleaning", 30)
            if parsed.kind == "text":
                parsed.pages = [(clean_text(t), m) for t, m in parsed.pages]

            # 3. 差异化分块（参数表/FAQ/文案三策略）
            await _set_stage(session, doc, "chunking", 55)
            chunks = build_chunks(parsed, doc.doc_type, doc.file_type)

            # 记录旧版本 id：切换成功后用于清理旧向量，失败时用于恢复索引
            old_chunk_ids = list(
                (
                    await session.execute(
                        select(Chunk.id).where(Chunk.doc_id == doc.id)
                    )
                ).scalars()
            )

            # 4. 先写新向量（新 chunk id 与旧 id 不同，不会覆盖旧向量）
            await _set_stage(session, doc, "embedding", 85)
            vector_enabled = get_settings().vector_enabled
            if vector_enabled and chunks:
                ids = [c["id"] for c in chunks]
                texts = [c["text"] for c in chunks]
                metadatas = [_flat_meta(doc, c) for c in chunks]
                # 若 add 中途失败，可能已写入部分向量，因此先登记再调用
                staged_vector_ids = list(ids)
                await asyncio.to_thread(
                    vector_store.add_chunks, ids, texts, metadatas
                )
            else:
                # Lite 模式：不写向量库，BM25 单路检索（chunks 表仍是 source of truth）
                log.info("ingest.embedding_skipped", doc_id=doc.id)

            # 5. 先在内存中构建“新状态”的 BM25（DB 尚未切换）
            #    失败时旧索引保持原样；成功但后续 DB 失败时会在 except 中恢复。
            await _set_stage(session, doc, "indexing", 95)
            await _rebuild_bm25(
                session,
                exclude_doc_id=doc.id,
                extra_chunks=chunks,
                doc_name=doc.orig_name,
            )
            bm25_rebuilt = True

            # 6. 单事务切换 chunks：删旧 + 插新 + 更新文档状态
            await session.execute(delete(Chunk).where(Chunk.doc_id == doc.id))
            session.add_all(
                [
                    Chunk(
                        id=c["id"],
                        doc_id=doc.id,
                        seq=c["seq"],
                        text=c["text"],
                        chunk_type=c["chunk_type"],
                        meta=c["meta"],
                        char_len=c["char_len"],
                    )
                    for c in chunks
                ]
            )
            doc.chunk_count = len(chunks)
            doc.status = "completed"
            doc.progress = 100
            doc.error_msg = None
            await session.commit()
            # 已提交：后续即使缓存/目录刷新异常，也不能把线上新向量当成 staged 删除
            staged_vector_ids = []
            bm25_rebuilt = False

            # 7. DB 已切换，清理旧向量。向量是衍生索引，清理失败不回滚主数据。
            if vector_enabled and old_chunk_ids:
                try:
                    await asyncio.to_thread(
                        vector_store.delete_by_ids, old_chunk_ids
                    )
                except Exception as exc:  # noqa: BLE001
                    log.warning(
                        "ingest.old_vector_cleanup_failed",
                        doc_id=doc.id,
                        count=len(old_chunk_ids),
                        error=str(exc),
                    )

            bump_index_version()  # 索引变化 → 问答缓存 key 失效
            # 参数块变化 → 刷新 Agent 商品目录（失败不影响入库结果）
            try:
                from app.services.agent.catalog import refresh_catalog

                await refresh_catalog()
            except Exception as exc:  # noqa: BLE001
                log.warning("ingest.catalog_refresh_failed", error=str(exc))
            log.info("ingest.completed", doc_id=doc.id, chunks=len(chunks))
        except Exception as exc:  # noqa: BLE001 —— 兜底转 failed 状态
            await session.rollback()

            # 清理本次新写入的向量（旧向量从未删除，旧数据仍可检索）
            if staged_vector_ids:
                try:
                    await asyncio.to_thread(
                        vector_store.delete_by_ids, staged_vector_ids
                    )
                except Exception as cleanup_exc:  # noqa: BLE001
                    log.warning(
                        "ingest.staged_vector_cleanup_failed",
                        doc_id=doc.id,
                        count=len(staged_vector_ids),
                        error=str(cleanup_exc),
                    )

            # BM25 已切到新视图但 DB 未切换时，从 DB 恢复旧视图
            if bm25_rebuilt:
                try:
                    await _rebuild_bm25(session)
                except Exception as rebuild_exc:  # noqa: BLE001
                    log.warning(
                        "ingest.bm25_restore_failed",
                        doc_id=doc.id,
                        error=str(rebuild_exc),
                    )

            await _mark_failed(session, doc, str(exc)[:500])
            log.error("ingest.failed", doc_id=doc.id, error=str(exc))


async def _set_stage(session, doc: Document, status: str, progress: int) -> None:
    """推进状态机并落库（前端轮询读取）"""
    doc.status = status
    doc.progress = progress
    await session.commit()


async def rebuild_bm25_index() -> None:
    """从 DB 全量重建 BM25（删除文档等场景复用入库链路的重建逻辑）"""
    async with AsyncSessionLocal() as session:
        await _rebuild_bm25(session)


async def _rebuild_bm25(
    session,
    *,
    exclude_doc_id: str | None = None,
    extra_chunks: list[dict] | None = None,
    doc_name: str = "",
) -> None:
    """从 chunks 表构建 BM25（可选：排除某文档并叠加尚未落库的新分块）。

    两阶段入库用这个视图在 DB 切换前验证新索引是否能构建成功。
    """
    stmt = (
        select(
            Chunk.id,
            Chunk.text,
            Chunk.chunk_type,
            Chunk.doc_id,
            Chunk.meta,
            Document.orig_name,
        )
        .join(Document, Chunk.doc_id == Document.id)
    )
    if exclude_doc_id:
        stmt = stmt.where(Chunk.doc_id != exclude_doc_id)
    rows = (await session.execute(stmt)).all()
    pairs = [
        (
            r.id,
            r.text,
            {
                "chunk_id": r.id,
                "doc_id": r.doc_id,
                "doc_name": r.orig_name,
                "chunk_type": r.chunk_type,
                **(r.meta or {}),
            },
        )
        for r in rows
    ]
    for chunk in extra_chunks or []:
        pairs.append(
            (
                chunk["id"],
                chunk["text"],
                {
                    "chunk_id": chunk["id"],
                    "doc_id": exclude_doc_id or "",
                    "doc_name": doc_name,
                    "chunk_type": chunk["chunk_type"],
                    **(chunk.get("meta") or {}),
                },
            )
        )
    await asyncio.to_thread(bm25_index.bm25_index.rebuild, pairs)


def _flat_meta(doc: Document, chunk: dict) -> dict:
    """
    组装 Chroma 元数据：doc_id/doc_name/chunk_type + 分块元数据。
    Chroma 仅支持标量，过滤 None 值。
    """
    meta = {
        "chunk_id": chunk["id"],       # 供混合检索 RRF 融合定位
        "doc_id": doc.id,
        "doc_name": doc.orig_name,
        "chunk_type": chunk["chunk_type"],
    }
    for k, v in (chunk.get("meta") or {}).items():
        if v is not None:
            meta[k] = v
    return meta


async def _mark_failed(session, doc: Document, error_msg: str) -> None:
    """标记失败（可重试：reindex 会重跑链路）"""
    doc.status = "failed"
    doc.error_msg = error_msg
    await session.commit()
