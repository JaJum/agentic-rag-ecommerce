"""运行时约束：当前架构依赖进程内状态，默认只允许单 worker。"""
import os

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

WORKER_ENV_KEYS = ("WEB_CONCURRENCY", "UVICORN_WORKERS", "GUNICORN_WORKERS")


def detect_worker_count() -> int | None:
    """从常见部署环境变量中取最大 worker 数；未设置返回 None。"""
    counts: list[int] = []
    for key in WORKER_ENV_KEYS:
        raw = (os.environ.get(key) or "").strip()
        if not raw:
            continue
        try:
            counts.append(int(raw))
        except ValueError:
            continue
    return max(counts) if counts else None


def ensure_single_worker(settings: Settings | None = None) -> None:
    """多 worker 会导致限流/停止事件/BM25/缓存版本不一致，默认拒绝启动。"""
    settings = settings or get_settings()
    workers = detect_worker_count()
    if workers is None or workers <= 1:
        return
    if settings.allow_multi_worker:
        log.warning(
            "runtime.multi_worker_enabled",
            workers=workers,
            hint="已显式允许；限流/停止事件/BM25/缓存版本在多 worker 下可能不一致",
        )
        return
    raise RuntimeError(
        f"检测到 {workers} 个 worker，但当前实现使用进程内限流、停止事件、BM25 与缓存版本，"
        "只支持单 worker。请改用单 worker，或设置 ALLOW_MULTI_WORKER=true 明确接受一致性风险。"
    )
