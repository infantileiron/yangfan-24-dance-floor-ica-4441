from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.constants.workflow import Stage
from src.models.base import Base, new_id, utcnow


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    # The dataset under computation: a board dataset for a plain run, or the
    # paired calibration dataset for a transfer run.
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    # Transfer runs also pin the old board whose demixing model is carried over.
    base_dataset_id: Mapped[str | None] = mapped_column(ForeignKey("datasets.id"), nullable=True)
    label: Mapped[str] = mapped_column(String(100))
    parameter: Mapped[float]
    actor: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default=Stage.QUEUED.value, index=True)
    # Pinned at submission so a re-import that changes a source row makes this
    # run stale instead of silently recomputing against different data.
    dataset_checksum: Mapped[str | None] = mapped_column(String(64))
    base_checksum: Mapped[str | None] = mapped_column(String(64))
    # Snapshot of the wiring/affine/model actually used, for reproduction.
    calibration: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    artifact: Mapped[str | None] = mapped_column(String(100))
    error: Mapped[str | None] = mapped_column(Text)
    lease: Mapped[str | None] = mapped_column(String(36))
    attempts: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
