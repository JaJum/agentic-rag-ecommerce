"""Provider endpoint 安全策略测试（Issue #34）。"""
import pytest
from app.core import url_policy
from app.core.config import Settings
from app.core.url_policy import EndpointPolicyError, validate_provider_url
from pydantic import ValidationError


def test_public_https_passes():
    url = "https://api.deepseek.com/v1"
    assert validate_provider_url(url) == url


def test_http_local_rejected_by_default():
    with pytest.raises(EndpointPolicyError, match="ALLOW_LOCAL_PROVIDER"):
        validate_provider_url("http://127.0.0.1:11434/v1")


def test_http_local_allowed_with_flag():
    url = "http://127.0.0.1:11434/v1"
    assert validate_provider_url(url, allow_local=True) == url


def test_metadata_and_private_ip_rejected():
    for url in (
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.1/v1",
        "https://192.168.1.10/v1",
        "https://[::1]/v1",
    ):
        with pytest.raises(EndpointPolicyError):
            validate_provider_url(url)


def test_bad_scheme_and_credentials_rejected():
    with pytest.raises(EndpointPolicyError):
        validate_provider_url("file:///etc/passwd")
    with pytest.raises(EndpointPolicyError):
        validate_provider_url("https://user:pass@example.com/v1")


def test_dns_resolution_to_private_ip_rejected(monkeypatch):
    monkeypatch.setattr(url_policy, "_resolve", lambda host, port: ("10.0.0.7",))
    with pytest.raises(EndpointPolicyError, match="解析到内网"):
        validate_provider_url("https://internal.example/v1", resolve_dns=True)


def test_settings_reject_metadata_url_at_startup():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_base_url="https://169.254.169.254/v1")


def test_settings_allow_local_ollama_with_flag():
    settings = Settings(
        _env_file=None,
        allow_local_provider=True,
        llm_base_url="http://127.0.0.1:11434/v1",
    )
    assert settings.llm_base_url == "http://127.0.0.1:11434/v1"
