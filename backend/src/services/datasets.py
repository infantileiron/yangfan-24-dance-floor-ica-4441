from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from src.business.profile import CALIBRATION_PROFILE, PROFILE
from src.config.settings import Session
from src.constants.workflow import DatasetKind
from src.models.dataset import Dataset
from src.models.lineage import DatasetLineage
from src.schemas.resources import dataset_view
from src.services.audit import record
from src.utils.csv_data import digest, parse_csv


def columns_for(kind):
    return CALIBRATION_PROFILE["columns"] if kind == DatasetKind.CALIBRATION.value else PROFILE["columns"]


def require(db, dataset_id):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(404, "数据版本不存在。")
    return dataset


def superseded_message(dataset):
    return "该数据版本已被同源更新取代，请改用最新版本重新提交计算。"


def is_current(db, dataset):
    """True while no later revision of the same lineage has been imported.

    Authoritative check is against the stored dataset revisions themselves, so a
    stray head counter can never mark the newest revision stale.
    """
    if dataset is None:
        return False
    latest = db.scalar(
        select(func.max(Dataset.revision)).where(
            Dataset.lineage == dataset.lineage, Dataset.kind == dataset.kind
        )
    )
    return latest is None or dataset.revision >= latest


def lock_lineage(db, lineage, kind):
    """Serialize imports and run finalization for one logical source."""
    head = db.scalar(
        select(DatasetLineage)
        .where(DatasetLineage.lineage == lineage, DatasetLineage.kind == kind)
        .with_for_update()
    )
    if head is None:
        head = DatasetLineage(lineage=lineage, kind=kind, revision=0)
        try:
            with db.begin_nested():
                db.add(head)
                db.flush()
        except IntegrityError:
            head = db.scalar(
                select(DatasetLineage)
                .where(DatasetLineage.lineage == lineage, DatasetLineage.kind == kind)
                .with_for_update()
            )
    return head


def list_datasets():
    with Session() as db:
        return [dataset_view(row) for row in db.scalars(select(Dataset).order_by(Dataset.created_at.desc(), Dataset.id.desc()))]


def save_in(db, name, rows, author, kind=DatasetKind.BOARD.value, lineage=None, audit=True):
    checksum = digest(rows)
    existing = db.scalar(select(Dataset).where(Dataset.checksum == checksum))
    if existing is not None:
        if existing.kind != kind:
            raise HTTPException(409, "相同内容的读数已按另一种数据版本登记，请核对文件。")
        if lineage is None or existing.lineage == lineage:
            return existing, False
        raise HTTPException(409, "相同内容的读数已登记为另一来源，请核对来源编号。")
    line = lineage or digest([name, kind])
    head = lock_lineage(db, line, kind)
    item = Dataset(name=name, checksum=checksum, kind=kind, lineage=line,
                   revision=head.revision + 1, rows=rows, author=author)
    head.revision = item.revision
    try:
        with db.begin_nested():
            db.add(item)
            db.flush()
    except IntegrityError:
        existing = db.scalar(select(Dataset).where(Dataset.checksum == checksum).with_for_update())
        if existing is None:
            raise
        return existing, False
    if audit:
        record(db, author, "dataset_imported", item.id)
    return item, True


def ingest(name, contents, author, kind=DatasetKind.BOARD.value, lineage=None):
    try:
        rows = parse_csv(contents, columns_for(kind))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with Session.begin() as db:
        item, created = save_in(db, name, rows, author, kind=kind, lineage=lineage)
        return {**dataset_view(item), "created": created}
