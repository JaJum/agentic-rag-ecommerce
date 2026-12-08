"""入库原子性与重复上传回归（Issue #28）。

覆盖：
- embedding 失败时旧 chunks / 旧 BM25 仍可用，新向量被清理；
- 成功入库后旧 chunks 被替换、BM25 指向新 chunks；
- 相同内容重复上传复用同一 Document，不重复入库。
"""
import hashlib
from io import BytesIO
from types import SimpleNamespace

import pytest
import pytest_asyncio
from app.api.v1 import documents as documents_mod
from app.db.base import AsyncSessionLocal, Base, engine
from app.db.compat import is_sqlite
from app.db.models import Chunk, Document
from app.services.bm25_index import bm25_index
from app.services.rag import ingest as ingest_mod
from app.services.rag.ingest import UPLOAD_DIR, rebuild_bm25_index, run_ingest
from sqlalchemy import delete, select
from starlette.datastructures import UploadFile

pytestmark = pytest.mark.skipif(
    not is_sqlite(str(engine.url)),
    reason="入库原子性测试依赖 SQLite（Lite/CI 环境）",
)

DOC_ID = "test-ingest-doc-0001"
OLD_CHUNK_ID = "test-ingest-old-chunk-0001"
FILE_NAME = "test-ingest-atomic.md"


async def _seed_old_version() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        await session.execute(delete(Chunk).where(Chunk.doc_id == DOC_ID))
        await session.execute(delete(Document).where(Document.id == DOC_ID))
        await session.execute(
            delete(Chunk).where(Chunk.doc_id == "test-ingest-filler-doc")
        )
        await session.execute(
            delete(Document).where(Document.id == "test-ingest-filler-doc")
        )
        session.add(
            Document(
                id=DOC_ID,
                filename=FILE_NAME,
                orig_name="旧参数表.md",
                file_path=FILE_NAME,
                file_type="md",
                size=10,
                doc_type="prose",
                status="completed",
                progress=100,
                chunk_count=1,
            )
        )
        await session.flush()
        session.add(
            Chunk(
                id=OLD_CHUNK_ID,
                doc_id=DOC_ID,
                seq=0,
                text="旧版内容 OLDTOKEN 仅用于回滚验证",
                chunk_type="prose",
                meta={"doc_name": "旧参数表.md"},
                char_len=20,
            )
        )
        # BM25 小语料需要 >2 篇才有正分；放在独立文档里，
        # 这样入库切换排除 DOC_ID 时仍保留语料规模。
        filler_doc = await session.get(Document, "test-ingest-filler-doc")
        if filler_doc is None:
            session.add(
                Document(
                    id="test-ingest-filler-doc",
                    filename="filler.md",
                    orig_name="filler.md",
                    file_path="filler.md",
                    file_type="md",
                    size=10,
                    doc_type="faq",
                    status="completed",
                    progress=100,
                    chunk_count=2,
                )
            )
            await session.flush()
        for cid, text in (
            ("test-ingest-filler-0002", "退货运费由买家承担，质量问题除外。"),
            ("test-ingest-filler-0003", "订单发货后通常 48 小时内可查询物流。"),
        ):
            session.add(
                Chunk(
                    id=cid,
                    doc_id="test-ingest-filler-doc",
                    seq=0,
                    text=text,
                    chunk_type="faq",
                    meta={},
                    char_len=len(text),
                )
            )
        await session.commit()

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    (UPLOAD_DIR / FILE_NAME).write_text(
        "# 新版商品\n\n新版内容 NEWTOKEN 可以检索。\n",
        encoding="utf-8",
    )
    await rebuild_bm25_index()


@pytest_asyncio.fixture
async def seeded_old_version():
    await _seed_old_version()
    yield
    async with AsyncSessionLocal() as session:
        extras = (
            await session.execute(
                select(Document).where(Document.orig_name == "test-ingest-duplicate.md")
            )
        ).scalars().all()
        for doc in extras:
            await session.execute(delete(Chunk).where(Chunk.doc_id == doc.id))
            path = UPLOAD_DIR / doc.filename
            if path.exists():
                path.unlink()
            await session.delete(doc)
        await session.execute(delete(Chunk).where(Chunk.doc_id == DOC_ID))
        await session.execute(delete(Document).where(Document.id == DOC_ID))
        await session.execute(
            delete(Chunk).where(Chunk.doc_id == "test-ingest-filler-doc")
        )
        await session.execute(
            delete(Document).where(Document.id == "test-ingest-filler-doc")
        )
        await session.commit()
    path = UPLOAD_DIR / FILE_NAME
    if path.exists():
        path.unlink()
    await rebuild_bm25_index()


@pytest.mark.asyncio
async def test_embedding_failure_keeps_old_chunks_and_bm25(seeded_old_version, monkeypatch):
    """embedding 失败：旧 chunks / 旧 BM25 保留，新向量被清理。"""
    cleaned: list[list[str]] = []

    def boom_add(*_args, **_kwargs):
        raise RuntimeError("embedding down")

    def record_delete(ids):
        cleaned.append(list(ids))

    monkeypatch.setattr(
        ingest_mod, "get_settings", lambda: SimpleNamespace(vector_enabled=True)
    )
    monkeypatch.setattr(ingest_mod.vector_store, "add_chunks", boom_add)
    monkeypatch.setattr(ingest_mod.vector_store, "delete_by_ids", record_delete)
    async def fake_refresh():
        return None

    monkeypatch.setattr(
        "app.services.agent.catalog.refresh_catalog",
        fake_refresh,
    )

    await run_ingest(DOC_ID)

    async with AsyncSessionLocal() as session:
        doc = await session.get(Document, DOC_ID)
        old = await session.get(Chunk, OLD_CHUNK_ID)
    assert doc is not None and doc.status == "failed"
    assert old is not None and "OLDTOKEN" in old.text
    assert bm25_index.get_doc(OLD_CHUNK_ID) is not None
    assert cleaned and cleaned[0] and OLD_CHUNK_ID not in cleaned[0]


@pytest.mark.asyncio
async def test_success_swaps_chunks_and_bm25(seeded_old_version, monkeypatch):
    """成功入库：旧 chunk 被删，新 chunk 可通过 BM25 检索。"""
    monkeypatch.setattr(
        ingest_mod, "get_settings", lambda: SimpleNamespace(vector_enabled=False)
    )
    async def fake_refresh():
        return None

    monkeypatch.setattr(
        "app.services.agent.catalog.refresh_catalog",
        fake_refresh,
    )

    await run_ingest(DOC_ID)

    async with AsyncSessionLocal() as session:
        doc = await session.get(Document, DOC_ID)
        rows = (
            await session.execute(select(Chunk).where(Chunk.doc_id == DOC_ID))
        ).scalars().all()
    assert doc is not None and doc.status == "completed"
    assert rows and all(c.id != OLD_CHUNK_ID for c in rows)
    assert any("NEWTOKEN" in c.text for c in rows)
    assert bm25_index.get_doc(OLD_CHUNK_ID) is None
    hits = bm25_index.search("NEWTOKEN", k=5)
    assert hits and bm25_index.get_doc(hits[0][0]) is not None


@pytest.mark.asyncio
async def test_duplicate_upload_reuses_document(seeded_old_version, monkeypatch):
    """相同内容重复上传：第二次返回已有文档，不新增文档/分块。"""
    submitted: list[str] = []
    monkeypatch.setattr(documents_mod.tasks, "submit_ingest", submitted.append)

    payload = b"# duplicate\n\nduplicate content DUPTOKEN\n"
    digest = hashlib.sha256(payload).hexdigest()

    async with AsyncSessionLocal() as session:
        first = await documents_mod.upload_documents(
            files=[UploadFile(BytesIO(payload), filename="test-ingest-duplicate.md")],
            doc_type="prose",
            admin=SimpleNamespace(id=1),
            db=session,
        )
        second = await documents_mod.upload_documents(
            files=[UploadFile(BytesIO(payload), filename="test-ingest-duplicate.md")],
            doc_type="prose",
            admin=SimpleNamespace(id=1),
            db=session,
        )

    assert len(first) == 1 and len(second) == 1
    assert first[0].id == second[0].id
    assert getattr(first[0], "sha256", None) == digest
    assert len(submitted) == 1

    async with AsyncSessionLocal() as session:
        count = len(
            (
                await session.execute(
                    select(Document.id).where(Document.sha256 == digest)
                )
            ).all()
        )
    assert count == 1
