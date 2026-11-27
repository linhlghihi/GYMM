"""Additive migration only. Run after a verified backup; never imports main/startup."""
from sqlalchemy import inspect
from .database import engine
from .models import ContactLead, ContactSubmission, ContactActivity


def migrate(bind=engine):
    tables = [ContactLead.__table__, ContactSubmission.__table__, ContactActivity.__table__]
    # Validate every pre-existing target before creating anything.
    inspector = inspect(bind)
    for table in tables:
        if inspector.has_table(table.name):
            actual = {c['name']: c for c in inspector.get_columns(table.name)}
            if set(actual) != set(table.columns.keys()):
                raise RuntimeError(f'Unexpected schema: {table.name}; no automatic repair performed')
            for column in table.columns:
                found = actual[column.name]
                if found['nullable'] != column.nullable or getattr(found['type'], 'length', None) != getattr(column.type, 'length', None):
                    raise RuntimeError(f'Unexpected column: {table.name}.{column.name}')
    for table in tables:
        table.create(bind=bind, checkfirst=True)
    return [table.name for table in tables]


if __name__ == '__main__':
    print({'created_or_verified': migrate()})
