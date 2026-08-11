"""initial: scaffold 共享表（users / refresh_tokens / todos / task_records）

Revision ID: 0001
Revises:
Create Date: 2026-07-23

脚手架单迁移链的初始版本。一次性建立：
- users / refresh_tokens：demo_app 认证示例
- todos：demo_app 单表 CRUD 示例
- task_records：Taskiq 任务持久化记录（async_task 基建）

所有 datetime 列使用 timestamptz（aware），与统一北京时间时区约定一致。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # users
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True, comment="登录邮箱"),
        sa.Column("password_hash", sa.String(255), nullable=False, comment="密码哈希 (bcrypt)"),
        sa.Column("nickname", sa.String(100), nullable=False, comment="昵称"),
        sa.Column("roles", postgresql.JSONB(astext_type=sa.Text()), nullable=False, comment="角色列表"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active", comment="状态"),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_ip", sa.String(45), nullable=True),
        sa.Column("login_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        comment="用户表",
    )

    # refresh_tokens
    op.create_table(
        "refresh_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True, comment="SHA-256 hash"),
        sa.Column("device_info", sa.String(255), nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        comment="Refresh Token 表",
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])

    # todos
    op.create_table(
        "todos",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False, comment="标题"),
        sa.Column("done", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        comment="待办事项表",
    )
    op.create_index("ix_todos_user_id", "todos", ["user_id"])

    # task_records
    op.create_table(
        "task_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("task_id", sa.String(64), nullable=False, unique=True, comment="Taskiq 分配的任务 ID"),
        sa.Column("task_name", sa.String(200), nullable=False, comment="任务名称"),
        sa.Column("broker_name", sa.String(50), nullable=False, comment="队列名"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending", comment="pending/running/completed/failed"),
        sa.Column("args", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("kwargs", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("labels", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_type", sa.String(100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("traceback", sa.Text(), nullable=True),
        sa.Column("execution_time", sa.Float(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        comment="任务执行记录",
    )
    op.create_index("idx_task_records_task_name", "task_records", ["task_name"])
    op.create_index("idx_task_records_status", "task_records", ["status"])
    op.create_index("idx_task_records_broker_name", "task_records", ["broker_name"])
    op.create_index("idx_task_records_created_at", "task_records", ["created_at"])
    op.create_index("idx_task_records_task_name_created", "task_records", ["task_name", "created_at"])


def downgrade() -> None:
    op.drop_table("task_records")
    op.drop_index("ix_todos_user_id", table_name="todos")
    op.drop_table("todos")
    op.drop_index("ix_refresh_tokens_user_id", table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    op.drop_table("users")
