"""多 worker 启动守卫回归（Issue #12）。"""
import pytest
from app.core.config import get_settings
from app.core.runtime import detect_worker_count, ensure_single_worker


def test_detect_worker_count_uses_max(monkeypatch):
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    monkeypatch.setenv("UVICORN_WORKERS", "4")
    assert detect_worker_count() == 4


def test_multi_worker_rejected_by_default(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "allow_multi_worker", False)
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    with pytest.raises(RuntimeError, match="只支持单 worker"):
        ensure_single_worker(settings)


def test_multi_worker_allowed_explicitly(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "allow_multi_worker", True)
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    ensure_single_worker(settings)  # 不抛错，但会记录 warning


def test_single_worker_passes(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "allow_multi_worker", False)
    monkeypatch.setenv("WEB_CONCURRENCY", "1")
    ensure_single_worker(settings)
