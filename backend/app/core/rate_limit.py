"""
令牌桶限流：
- 问答：每用户默认 10 次/分钟；
- 登录/注册：每 IP + 用户名默认 5 次/分钟（防撞库/账号枚举）。
内存实现（本机无 Redis）；多 worker 场景见 README 的单实例限制。
"""
import threading
import time

from app.core.config import get_settings
from app.core.exceptions import BizError

_buckets: dict[str, "TokenBucket"] = {}
_lock = threading.Lock()


class TokenBucket:
    """经典令牌桶：容量 capacity，按 rate_per_min 速率回填"""

    def __init__(self, capacity: int, rate_per_min: int):
        self.capacity = max(1, capacity)
        self.tokens = float(self.capacity)
        self.refill_per_sec = max(1, rate_per_min) / 60.0
        self.last_refill = time.monotonic()

    def try_take(self) -> bool:
        """尝试取一个令牌：成功 True，桶空 False"""
        now = time.monotonic()
        self.tokens = min(
            self.capacity,
            self.tokens + (now - self.last_refill) * self.refill_per_sec,
        )
        self.last_refill = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False


def _consume(key: str, capacity: int, rate_per_min: int, message: str) -> None:
    """取一个令牌；桶空时抛 429。"""
    with _lock:
        bucket = _buckets.get(key)
        if bucket is None or bucket.capacity != capacity:
            bucket = TokenBucket(capacity, rate_per_min)
            _buckets[key] = bucket
        allowed = bucket.try_take()
    if not allowed:
        raise BizError(message, code="RATE_LIMITED", status_code=429)


def check_rate_limit(user_id: int, scope: str = "chat") -> None:
    """问答限流：每用户每 scope 一个桶。"""
    settings = get_settings()
    limit = settings.rate_limit_chat_per_min
    _consume(
        f"{scope}:{user_id}",
        capacity=limit,
        rate_per_min=limit,
        message=f"请求过于频繁，请 {60 // max(limit, 1)} 秒后再试",
    )


def login_rate_key(client_ip: str, username: str) -> str:
    """登录/注册限流 key：IP + 归一化用户名。"""
    return f"login:{client_ip or 'unknown'}:{(username or '').strip().lower()}"


def check_login_rate_limit(client_ip: str, username: str) -> None:
    """登录/注册限流：默认 5 次/分钟，超限 429。"""
    settings = get_settings()
    limit = settings.login_rate_limit_per_min
    _consume(
        login_rate_key(client_ip, username),
        capacity=settings.login_rate_limit_burst,
        rate_per_min=limit,
        message=f"登录尝试过于频繁，请 {60 // max(limit, 1)} 秒后再试",
    )


def reset_login_rate_limit(client_ip: str, username: str) -> None:
    """登录成功后清除该 IP+用户名的失败计数。"""
    with _lock:
        _buckets.pop(login_rate_key(client_ip, username), None)


def reset_rate_limits() -> None:
    """清空全部桶（测试用）。"""
    with _lock:
        _buckets.clear()
