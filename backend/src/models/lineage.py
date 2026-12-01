from datetime import datetime

from sqlalchemy import Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class DatasetLineage(Base):
    """One row per logical data source; rows are locked to serialize imports and runs.

    Importing a new revision locks this row before bumping ``revision``. A run's
    finalize path locks the same rows to confirm its pinned revisions are still
    current, so a concurrent import cannot slip past the check.
    """

    __tablename__ = "dataset_lineages"
    __table_args__ = (UniqueConstraint("lineage", "kind", name="one_lineage_per_kind"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    lineage: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
