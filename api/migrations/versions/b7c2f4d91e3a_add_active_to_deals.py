"""add active to deals

Revision ID: b7c2f4d91e3a
Revises: 1f46919a36cc
Create Date: 2026-12-25 04:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b7c2f4d91e3a'
down_revision = '1f46919a36cc'
branch_labels = None
depends_on = None


def upgrade():
    # The server default marks existing deals active
    op.add_column(
        'deals',
        sa.Column('active', sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade():
    with op.batch_alter_table('deals') as batch_op:
        batch_op.drop_column('active')
