"""LLM 错误分类测试（Issue #34）。"""
from app.services.llm import classify_llm_error


class FakeAuthError(Exception):
    status_code = 401


class FakeRateLimitError(Exception):
    status_code = 429


class FakeTimeoutError(Exception):
    pass


class FakeBadRequestError(Exception):
    status_code = 400


def test_auth_error_maps_to_stable_code():
    code, message = classify_llm_error(FakeAuthError("invalid api key"))
    assert code == "LLM_AUTH_FAILED"
    assert "API Key" in message


def test_rate_limit_error_maps_to_stable_code():
    assert classify_llm_error(FakeRateLimitError("too many"))[0] == "LLM_RATE_LIMITED"


def test_timeout_and_bad_request_mapping():
    assert classify_llm_error(FakeTimeoutError("request timeout"))[0] == "LLM_TIMEOUT"
    assert classify_llm_error(FakeBadRequestError("bad"))[0] == "LLM_BAD_REQUEST"


def test_unknown_error_falls_back():
    assert classify_llm_error(RuntimeError("boom"))[0] == "LLM_ERROR"
