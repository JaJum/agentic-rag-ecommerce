"""add documents.sha256 for idempotent upload

Revision ID: c7d8e9f0a1b2
Revises: b1c2d3e4f5a6
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7d8e9f0a1b2"
down_revision: Union[str, None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(bind, table: str) -> bool:
    return table in set(sa.inspect(bind).get_table_names())


def _has_column(bind, table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    """给 documents 增加内容哈希列；旧库大表可后续离线回填。"""
    bind = op.get_bind()
    if not _has_table(bind, "documents"):
        return
    if not _has_column(bind, "documents", "sha256"):
        op.add_column(
            "documents",
            sa.Column("sha256", sa.String(length=64), nullable=True),
        )
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("documents")}
    if "ix_documents_sha256" not in indexes:
        op.create_index("ix_documents_sha256", "documents", ["sha256"])


def downgrade() -> None:
    bind = op.get_bind()
    if not _has_table(bind, "documents"):
        return
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("documents")}
    if "ix_documents_sha256" in indexes:
        op.drop_index("ix_documents_sha256", table_name="documents")
    if _has_column(bind, "documents", "sha256"):
        op.drop_column("documents", "sha256")
