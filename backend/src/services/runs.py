import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select

from src.business.profile import PROFILE
from src.config.settings import Session, redis
from src.constants.workflow import DatasetKind
from src.models.dataset import Dataset
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import datasets
from src.services.audit import record

WAKE_KEY = "workbench:wake"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def stale(db, run):
    """A finished run whose pinned sources were superseded after it computed.

    Its stored result must not be signed or handed off: the calibration or board
    data it was derived from no longer matches the current source.
    """
    for dataset_id, checksum in ((run.dataset_id, run.dataset_checksum),
                                 (run.base_dataset_id, run.base_checksum)):
        if dataset_id is None:
            continue
        dataset = db.get(Dataset, dataset_id)
        if dataset is None:
            return True
        # ``checksum`` is None on runs created before checksums were pinned;
        # fall back to the revision check alone for those.
        if checksum is not None and dataset.checksum != checksum:
            return True
        if not datasets.is_current(db, dataset):
            return True
    return False


def guard_current(db, run):
    if stale(db, run):
        raise HTTPException(409, "该结果所依据的数据版本已被更新取代，结果不再生效，请用最新版本重新提交。")
    return run


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def _source(db, dataset_id, kind):
    dataset = datasets.require(db, dataset_id)
    if dataset.kind != kind.value:
        raise HTTPException(422, "数据版本类型与本次计算不符。")
    if not datasets.is_current(db, dataset):
        raise HTTPException(409, datasets.superseded_message(dataset))
    return dataset


def submit(body, actor):
    control = PROFILE["parameter"]
    if not control["min"] <= body.parameter <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")
    with Session.begin() as db:
        if body.base_dataset_id is None:
            dataset = _source(db, body.dataset_id, DatasetKind.BOARD)
            base = None
        else:
            # Transfer: the computed dataset is the paired calibration set and
            # the base dataset is the old board supplying the demixing model.
            dataset = _source(db, body.dataset_id, DatasetKind.CALIBRATION)
            base = _source(db, body.base_dataset_id, DatasetKind.BOARD)
        run = Run(
            dataset_id=dataset.id, base_dataset_id=base.id if base else None,
            label=body.label, parameter=body.parameter, actor=actor,
            dataset_checksum=dataset.checksum,
            base_checksum=base.checksum if base else None,
        )
        db.add(run)
        db.flush()
        record(db, actor, "run_queued", run.id)
        response = run_view(run)
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run.id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run.id)
    return response
