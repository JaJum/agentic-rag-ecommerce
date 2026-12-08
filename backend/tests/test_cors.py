"""CORS 配置解析回归（Issue #9）。"""
from app.core.config import get_settings


def test_cors_origin_list_parsing(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings,
        "cors_origins",
        " https://app.example.com, https://admin.example.com , ",
    )
    assert settings.cors_origin_list == [
        "https://app.example.com",
        "https://admin.example.com",
    ]


def test_cors_origin_list_defaults_to_local_vite():
    settings = get_settings()
    assert "http://localhost:5173" in settings.cors_origin_list
