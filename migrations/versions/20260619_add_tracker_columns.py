from alembic import op
import sqlalchemy as sa

revision = '0cf8a1a0fba1'
down_revision = 'f9becdc1c58d' # Ensure this matches your previous revision ID

def upgrade():
    # Only add columns. This is 100% additive and safe for 50k+ rows.
    with op.batch_alter_table('dividend_tracker', schema=None) as batch_op:
        batch_op.add_column(sa.Column('frequency', sa.String(20), nullable=True, server_default='Monthly'))
        batch_op.add_column(sa.Column('first_payment_month', sa.Integer(), nullable=True, server_default='1'))

def downgrade():
    with op.batch_alter_table('dividend_tracker', schema=None) as batch_op:
        batch_op.drop_column('frequency')
        batch_op.drop_column('first_payment_month')