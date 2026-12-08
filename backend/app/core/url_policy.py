"""Provider endpoint 安全策略（SSRF / 明文传输防护）。

规则：
- 只允许 http/https；
- 默认禁止 localhost、私网、链路本地、保留地址与云元数据地址；
- 远程 provider 必须使用 HTTPS；
- 本地 Ollama / LM Studio 等需要显式设置 ALLOW_LOCAL_PROVIDER=true；
- 支持启动期「字面量校验」与调用期「DNS 解析后再校验」两档。
"""
from __future__ import annotations

import ipaddress
import socket
from functools import lru_cache
from urllib.parse import urlsplit


class EndpointPolicyError(ValueError):
    """Provider endpoint 未通过安全策略。"""


# 常见云元数据 / 实例身份主机名
_BLOCKED_HOSTS = {
    "metadata.google.internal",
    "metadata.google.com",
    "instance-data",
    "metadata",
}

_LOCAL_HOSTS = {"localhost", "localhost.localdomain", "host.docker.internal"}


def _as_ip(host: str) -> ipaddress._BaseAddress | None:
    """把 host 解析为 IP；不是 IP 字面量时返回 None。"""
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def _blocked_ip(ip: ipaddress._BaseAddress) -> bool:
    """私网 / 回环 / 链路本地 / 保留 / 组播 / 未指定地址都视为不安全。"""
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


@lru_cache(maxsize=256)
def _resolve(host: str, port: int) -> tuple[str, ...]:
    """解析主机名（结果缓存，避免每次请求都查 DNS）。"""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return tuple(sorted({info[4][0].split("%")[0] for info in infos}))


def validate_provider_url(
    url: str,
    *,
    allow_local: bool = False,
    resolve_dns: bool = False,
    field: str = "provider base URL",
) -> str:
    """校验 provider endpoint，返回原始 URL；不安全时抛 EndpointPolicyError。"""
    if not url or not url.strip():
        return url

    raw = url.strip()
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"}:
        raise EndpointPolicyError(f"{field} 只允许 http/https：{raw}")
    if not parts.hostname:
        raise EndpointPolicyError(f"{field} 缺少主机名：{raw}")
    if parts.username or parts.password:
        raise EndpointPolicyError(f"{field} 不允许在 URL 中携带账号密码")

    host = parts.hostname.lower().rstrip(".")
    if host in _BLOCKED_HOSTS:
        raise EndpointPolicyError(f"{field} 指向云元数据地址，已拒绝：{host}")
    if parts.scheme == "http" and not allow_local:
        raise EndpointPolicyError(
            f"{field} 远程地址必须使用 HTTPS；本地/私网请设置 ALLOW_LOCAL_PROVIDER=true"
        )

    literal = _as_ip(host)
    if literal is not None:
        if _blocked_ip(literal) and not allow_local:
            raise EndpointPolicyError(
                f"{field} 指向内网/保留地址，已拒绝：{host}；"
                "本地/私网请设置 ALLOW_LOCAL_PROVIDER=true"
            )
        return raw

    if host in _LOCAL_HOSTS and not allow_local:
        raise EndpointPolicyError(
            f"{field} 指向本机地址，已拒绝：{host}；"
            "本地/私网请设置 ALLOW_LOCAL_PROVIDER=true"
        )

    if resolve_dns:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        try:
            ips = _resolve(host, port)
        except OSError as exc:
            raise EndpointPolicyError(f"{field} 无法解析主机：{host}") from exc
        if not ips:
            raise EndpointPolicyError(f"{field} 无法解析主机：{host}")
        for value in ips:
            ip = _as_ip(value)
            if ip is not None and _blocked_ip(ip) and not allow_local:
                raise EndpointPolicyError(
                    f"{field} 解析到内网/保留地址，已拒绝：{host} -> {value}；"
                    "本地/私网请设置 ALLOW_LOCAL_PROVIDER=true"
                )

    return raw


__all__ = ["EndpointPolicyError", "validate_provider_url"]
