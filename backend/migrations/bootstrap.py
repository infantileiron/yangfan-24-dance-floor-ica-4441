"""Initial schema plus additive column/table upgrades for existing volumes."""
from sqlalchemy import inspect, text

from src.models.account import Account
from src.models.audit import Event
from src.models.base import utcnow
from src.models.dataset import Dataset
from src.models.lineage import DatasetLineage
from src.models.review import Review
from src.models.run import Run

SCHEMA = (Account, Dataset, DatasetLineage, Run, Review, Event)


def _literal(column):
    """SQL DEFAULT for an added column so a populated table accepts it.

    Non-nullable columns with only a Python-side (callable) default — e.g. a
    UUID ``lineage`` — get a benign literal here; ``_backfill`` then replaces it
    with the real per-row value.
    """
    default = column.default
    if default is not None and getattr(default, "is_scalar", False):
        value = default.arg
        if isinstance(value, bool):
            return f" DEFAULT {int(value)}"
        if isinstance(value, (int, float)):
            return f" DEFAULT {value}"
        if isinstance(value, str):
            return " DEFAULT '" + value.replace("'", "''") + "'"
    if not column.nullable:
        if isinstance(column.type.python_type, type) and issubclass(column.type.python_type, str):
            return " DEFAULT ''"
        return " DEFAULT 0"
    return ""


def _backfill(engine):
    """Give legacy datasets (pre-lineage) a self-identity so staleness checks work."""
    with engine.begin() as connection:
        connection.execute(text("UPDATE datasets SET lineage = id WHERE lineage IS NULL OR lineage = ''"))
        connection.execute(text("UPDATE datasets SET revision = 1 WHERE revision IS NULL OR revision < 1"))
        connection.execute(text("UPDATE datasets SET kind = 'board' WHERE kind IS NULL OR kind = ''"))
        rows = connection.execute(text("SELECT lineage, kind, MAX(revision) FROM datasets GROUP BY lineage, kind")).fetchall()
        for lineage, kind, revision in rows:
            present = connection.execute(
                text("SELECT id FROM dataset_lineages WHERE lineage = :l AND kind = :k"),
                {"l": lineage, "k": kind},
            ).first()
            if present is None:
                connection.execute(
                    text("INSERT INTO dataset_lineages (id, lineage, kind, revision, updated_at) "
                         "VALUES (:i, :l, :k, :r, :u)"),
                    {"i": lineage, "l": lineage, "k": kind, "r": revision, "u": utcnow()},
                )


def _upgrade(engine):
    inspector = inspect(engine)
    existing = {
        table: {column["name"] for column in inspector.get_columns(table)}
        for table in inspector.get_table_names()
    }
    with engine.begin() as connection:
        for model in SCHEMA:
            table = model.__table__
            present = existing.get(table.name, set())
            for column in table.columns:
                if column.name in present:
                    continue
                ddl = column.type.compile(engine.dialect)
                connection.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {column.name} {ddl}{_literal(column)}"))


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Account.metadata.create_all(engine, tables=tables)
    _upgrade(engine)
    _backfill(engine)
