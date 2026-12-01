import json
from datetime import datetime

from sqlalchemy import Integer, String, Text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from src.models.base import Base, new_id, utcnow


class DatasetRows(TypeDecorator):
    """Preserve Python's round-trip float representation across database engines."""

    impl = Text().with_variant(LONGTEXT(), "mysql")
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    def process_result_value(self, value, dialect):
        return json.loads(value)


class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    checksum: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    # ``board``: one board's four bridge streams. ``calibration``: paired
    # old/new board readings plus the new board's holdout and pending beats.
    # ``lineage`` groups revisions of one logical source so a re-upload
    # supersedes older revisions and invalidates runs pinned to them.
    kind: Mapped[str] = mapped_column(String(20), default="board")
    lineage: Mapped[str] = mapped_column(String(36), default=new_id)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    rows: Mapped[list] = mapped_column(DatasetRows())
    author: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
