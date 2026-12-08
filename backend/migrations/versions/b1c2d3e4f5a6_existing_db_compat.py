"""existing db compatibility

Revision ID: b1c2d3e4f5a6
Revises: a269dc6291ef
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, None] = "a269dc6291ef"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    """兼容已存在的旧库：只补缺失列，不重建表。

    旧库接入方式：
        alembic stamp a269dc6291ef
        alembic upgrade head
    """
    bind = op.get_bind()
    tables = _tables(bind)

    if "users" in tables and "must_change_password" not in _columns(bind, "users"):
        op.add_column(
            "users",
            sa.Column(
                "must_change_password",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("0"),
                comment="首次登录/重置后必须修改密码",
            ),
        )

    if "qa_logs" in tables:
        cols = _columns(bind, "qa_logs")
        if "route" not in cols:
            op.add_column(
                "qa_logs",
                sa.Column("route", sa.String(length=16), nullable=True, comment="路由/来源"),
            )
        if "tool_count" not in cols:
            op.add_column(
                "qa_logs",
                sa.Column("tool_count", sa.Integer(), nullable=True, comment="Agent 工具调用步数"),
            )

    # MySQL 旧库的 messages.status 枚举补齐 general/fallback
    if bind.dialect.name == "mysql" and "messages" in tables:
        col_type = bind.execute(
            sa.text(
                "SELECT COLUMN_TYPE FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='messages' "
                "AND COLUMN_NAME='status'"
            )
        ).scalar()
        if col_type and "general" not in col_type:
            op.execute(
                "ALTER TABLE messages MODIFY COLUMN status "
                "ENUM('complete','partial','error','general','fallback') "
                "NOT NULL DEFAULT 'complete' "
                "COMMENT 'complete=完整 partial=断连截断 error=失败 general=通用闲聊回答(非知识库) fallback=兜底拒答'"
            )


def downgrade() -> None:
    """只回滚本迁移新增的列；枚举扩展不自动回滚（避免丢数据）。"""
    bind = op.get_bind()
    tables = _tables(bind)
    if "users" in tables and "must_change_password" in _columns(bind, "users"):
        op.drop_column("users", "must_change_password")
    if "qa_logs" in tables:
        cols = _columns(bind, "qa_logs")
        if "tool_count" in cols:
            op.drop_column("qa_logs", "tool_count")
        if "route" in cols:
            op.drop_column("qa_logs", "route")
