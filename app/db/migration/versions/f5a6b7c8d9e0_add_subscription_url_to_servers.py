"""servers.subscription_url: per-server sub-link source of truth (3xui-shop-75)

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-07-26

Формат sub-ссылки — свойство сервера, а не процесса бота. До этой миграции он
выводился из host ПАНЕЛИ (`https://IP:37521/xr4admin`) плюс глобальные
XUI_SUBSCRIPTION_PORT/PATH, из-за чего прод отдавал `https://IP:2096/user/<id>`
(404) вместо `https://vpn.example.org:2096/sub/<id>`. Глобальный env физически
не может быть истиной для мультисерверного пула.

Колонка nullable: сервер без значения продолжает работать по legacy-пути
(hostname панели + env) с WARNING в логе — миграция не должна ронять прод.

Имя `subscription_url`, а НЕ `subscription`: колонка `subscription` была удалена
апстримом в миграции 3a79f6c8490e, переиспользование имени сломало бы
downgrade-путь и merge с апстримом.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f5a6b7c8d9e0"
down_revision: str | Sequence[str] | None = "e4f5a6b7c8d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("servers") as batch_op:
        batch_op.add_column(sa.Column("subscription_url", sa.String(length=255), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("servers") as batch_op:
        batch_op.drop_column("subscription_url")
