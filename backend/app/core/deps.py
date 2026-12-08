"""
FastAPI 依赖注入：
- get_current_user：解析 Authorization 头获取当前用户（缺失/无效 → 401）
- require_admin：仅放行管理员（普通用户 → 403），与前端路由守卫构成双重控制
"""
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthError, ForbiddenError
from app.core.security import decode_token
from app.db.base import get_db
from app.db.models import User


def ensure_password_changed(user: User, path: str) -> None:
    """首次登录/重置密码后，除改密和个人信息外一律拒绝，直到用户修改密码。"""
    if not getattr(user, "must_change_password", False):
        return
    allowed = ("/auth/password", "/users/me")
    if any(path.endswith(suffix) for suffix in allowed):
        return
    raise ForbiddenError(
        "首次登录请先修改初始密码", code="PASSWORD_CHANGE_REQUIRED"
    )


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    """从请求头解析 Bearer token，返回用户实体（供业务接口注入）"""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise AuthError()
    payload = decode_token(auth_header.removeprefix("Bearer ").strip())
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AuthError("无效的登录凭证") from exc
    user = await db.get(User, user_id)
    if user is None:
        raise AuthError("用户不存在或已注销")
    ensure_password_changed(user, request.url.path)
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    """管理员校验：非 admin 角色返回 403"""
    if user.role != "admin":
        raise ForbiddenError("仅管理员可执行此操作")
    return user
