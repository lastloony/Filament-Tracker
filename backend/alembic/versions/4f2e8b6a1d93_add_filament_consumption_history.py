"""Add filament consumption history."""
from alembic import op
import sqlalchemy as sa

revision = "4f2e8b6a1d93"
down_revision = "c91f5e20ab64"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "filament_consumptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("filament_id", sa.Integer(), sa.ForeignKey("filaments.id", ondelete="SET NULL")),
        sa.Column("brand", sa.String(100), nullable=False),
        sa.Column("material", sa.String(50), nullable=False),
        sa.Column("color", sa.String(50)),
        sa.Column("color_hex", sa.String(7)),
        sa.Column("weight_used_g", sa.Integer(), nullable=False),
        sa.Column("weight_remaining_g", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_filament_consumptions_filament_id_id", "filament_consumptions", ["filament_id", "id"])


def downgrade() -> None:
    op.drop_index("ix_filament_consumptions_filament_id_id", table_name="filament_consumptions")
    op.drop_table("filament_consumptions")
