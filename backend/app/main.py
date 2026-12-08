"""
FastAPI 应用入口：
lifespan（建表+种子+模型预热预留）、trace_id 中间件、CORS、全局异常处理、路由注册。
启动命令：uvicorn app.main:app --reload --port 8000（在 backend/ 目录下）
"""
import asyncio
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, select

from app.api.router import api_router
from app.core.config import get_settings
from app.core.exceptions import BizError, biz_error_handler, generic_error_handler
from app.core.logging import get_logger, setup_logging
from app.core.runtime import ensure_single_worker
from app.core.security import ensure_secret_key
from app.db.base import AsyncSessionLocal, engine
from app.db.models import Chunk, Document
from app.db.seed import seed_admin
from app.services import embeddings, reranker
from app.services.agent.catalog import refresh_catalog
from app.services.bm25_index import bm25_index
from app.services.tasks import recover_stale_documents

setup_logging()
log = get_logger(__name__)
settings = get_settings()


async def ensure_schema_ready() -> None:
    """启动检查：数据库必须已执行 alembic upgrade head，避免运行期才报表不存在。"""
    async with engine.connect() as conn:
        tables = await conn.run_sync(
            lambda sync_conn: inspect(sync_conn).get_table_names()
        )
    required = {"users", "messages", "qa_logs", "documents", "chunks"}
    missing = sorted(required - set(tables))
    if missing:
        raise RuntimeError(
            "数据库尚未初始化（缺少表："
            + ", ".join(missing)
            + "）。请先运行：python -m alembic upgrade head；"
            "已有旧库请先执行 python -m alembic stamp a269dc6291ef 再升级。"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动建表 + 种子数据；退出释放连接池"""
    ensure_secret_key()  # 配置错误在启动时暴露，而不是第一次登录 500
    ensure_single_worker()  # 进程内状态（限流/停止/BM25/缓存版本）只支持单 worker
    # 只检查 schema 是否已迁移；业务 DDL 统一交给 Alembic
    await ensure_schema_ready()
    await seed_admin()
    # 启动恢复：把上次中断的入库任务标记 failed（可重试），避免卡中间状态
    recovered = await recover_stale_documents()
    if settings.vector_enabled:
        # 预热 BGE-M3 + reranker（常驻单例，避免首请求冷启动；压测教训：reranker 也要预热）
        await asyncio.to_thread(embeddings.get_embedding_model)
        if settings.rerank_provider == "local":
            await asyncio.to_thread(reranker.get_reranker)
    else:
        # Lite 模式：不加载本地模型，BM25 检索 + Mock LLM 即可跑通全链路
        log.info("app.lite_mode", retrieval_mode=settings.retrieval_mode,
                 embedding_provider=settings.embedding_provider, mock_llm=settings.mock_llm)
    await rebuild_bm25_on_startup()
    await _refresh_catalog_safe()
    log.info("app.started", llm_model=settings.llm_model, thinking=settings.llm_enable_thinking, recovered=recovered)
    yield
    await engine.dispose()
    log.info("app.stopped")


app = FastAPI(
    title="Agentic RAG 电商智能客服",
    description="LangGraph 编排的电商 Agentic RAG 客服：意图路由、6 个业务工具、混合检索与引用溯源",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS：仅放行前端 dev 服务器（企业级安全基线）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def _refresh_catalog_safe() -> None:
    """启动时加载商品目录；失败只告警，不阻塞服务启动"""
    try:
        catalog = await refresh_catalog()
        log.info("agent.catalog.ready", products=catalog.size())
    except Exception as exc:  # noqa: BLE001
        log.warning("agent.catalog.startup_failed", error=str(exc))


async def rebuild_bm25_on_startup() -> None:
    """启动时从 chunks 表全量重建 BM25 索引（进程内索引，重启即重建）"""
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(Chunk.id, Chunk.text, Chunk.chunk_type, Chunk.doc_id, Chunk.meta, Document.orig_name)
            .join(Document, Chunk.doc_id == Document.id)
        )).all()
    bm25_index.rebuild([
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
    ])


@app.middleware("http")
async def trace_id_middleware(request: Request, call_next):
    """trace_id 中间件：为每个请求生成追踪号并绑定 structlog 上下文（贯穿全链路日志）"""
    import structlog

    trace_id = uuid.uuid4().hex[:16]
    request.state.trace_id = trace_id
    structlog.contextvars.bind_contextvars(trace_id=trace_id)
    try:
        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        return response
    finally:
        structlog.contextvars.clear_contextvars()


# 全局异常处理：业务异常 → 友好 JSON；未捕获 → 500（不泄露堆栈）
app.add_exception_handler(BizError, biz_error_handler)
app.add_exception_handler(Exception, generic_error_handler)

# 注册业务路由（/api/v1/*）
app.include_router(api_router, prefix="/api/v1")
