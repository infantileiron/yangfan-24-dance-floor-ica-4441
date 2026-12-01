"""Service-layer tests for staleness, stop handling and stop-safe exports."""
import os
import tempfile

import pytest

_TMP = tempfile.mkdtemp()
# Force a hermetic SQLite database regardless of any developer .env.
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
os.environ["REDIS_URL"] = "redis://localhost:6379/0"
os.environ["JWT_SECRET"] = "test-secret-" * 4
os.environ["JWT_ISSUER"] = "test"
os.environ["ARTIFACTS_DIR"] = _TMP

from fastapi import HTTPException  # noqa: E402

from random import Random  # noqa: E402

from migrations.bootstrap import migrate  # noqa: E402
from src.business.calibration_demo import calibration_rows, new_bridge  # noqa: E402
from src.business.demo import MIXING, demo_rows  # noqa: E402
from src.business.profile import CALIBRATION_PROFILE, PROFILE  # noqa: E402
from src.config.settings import Session, engine  # noqa: E402
from src.constants.workflow import Decision  # noqa: E402
from src.models.run import Run  # noqa: E402
from src.schemas.requests import ReviewRequest, RunRequest  # noqa: E402
from src.services import datasets, exports, reviews, runs  # noqa: E402
from src.services.executor import claim, execute  # noqa: E402
from src.utils.csv_data import render_csv  # noqa: E402

migrate(engine)


def _dataset(rows, columns, name, kind, lineage):
    return datasets.ingest(name, render_csv(rows, [c["key"] for c in columns]), "a@d", kind=kind, lineage=lineage)


def _board(delta=0.0, marker=None):
    """Demo board rows, optionally shifted; ``marker`` keeps test content unique.

    All tests share one SQLite database and dataset checksums are globally
    unique, so each call needs distinct content.
    """
    rows = demo_rows()
    bump = (marker or 0) * 0.001 + delta
    if bump:
        for row in rows[:3]:
            row["bridge_1"] = round(row["bridge_1"] + bump, 4)
    return rows


def _run_once(request):
    run = runs.submit(request, "a@d")
    execute(claim())
    with Session() as db:
        return db.get(Run, run["id"])


def test_transfer_run_records_calibration_and_pins_both_sources():
    board = _dataset(demo_rows(), PROFILE["columns"], "b", "board", "lineage-b")
    calibration = _dataset(calibration_rows(), CALIBRATION_PROFILE["columns"], "c", "calibration", "lineage-c")
    run = _run_once(RunRequest(dataset_id=calibration["id"], label="t", parameter=1.6, base_dataset_id=board["id"]))
    assert run.status == "succeeded"
    assert run.dataset_id == calibration["id"] and run.base_dataset_id == board["id"]
    assert run.dataset_checksum and run.base_checksum
    assert run.calibration["mode"] == "transfer" and run.calibration["wiring"]


def test_superseded_source_is_rejected_at_submit():
    board = _dataset(_board(marker=2), PROFILE["columns"], "b2", "board", "lineage-b2")
    _dataset(_board(0.05, marker=2), PROFILE["columns"], "b2", "board", "lineage-b2")  # newer revision
    with pytest.raises(HTTPException) as caught:
        runs.submit(RunRequest(dataset_id=board["id"], label="x", parameter=1.6), "a@d")
    assert caught.value.status_code == 409


def test_source_superseded_mid_run_invalidates_result():
    board = _dataset(_board(marker=3), PROFILE["columns"], "b3", "board", "lineage-b3")
    submitted = runs.submit(RunRequest(dataset_id=board["id"], label="x", parameter=1.6), "a@d")
    job = claim()  # claimed while still current
    _dataset(_board(0.07, marker=3), PROFILE["columns"], "b3", "board", "lineage-b3")  # newer arrives
    execute(job)
    with Session() as db:
        run = db.get(Run, submitted["id"])
    assert run.status == "failed" and run.result is None
    assert "不生效" in run.error


def test_ambiguous_wiring_is_stopped_and_cannot_be_handed_off():
    board = _dataset(_board(marker=4), PROFILE["columns"], "b4", "board", "lineage-b4")
    rows = calibration_rows()
    rng = Random(7)
    for row in rows:
        if row["split"] == "留出":
            value = rng.choice((-1, 1)) * min(7, rng.expovariate(0.6))
            row["left_ref"] = row["right_ref"] = value
            for channel, (a, b) in enumerate(MIXING, 1):
                row["bridge_%d" % channel] = round(a * value + b * value + rng.gauss(0, 0.025), 4)
            for channel, val in enumerate(new_bridge(value, value), 1):
                row["new_bridge_%d" % channel] = round(val + rng.gauss(0, 0.025), 4)
    calibration = _dataset(rows, CALIBRATION_PROFILE["columns"], "c4", "calibration", "lineage-c4")
    run = _run_once(RunRequest(dataset_id=calibration["id"], label="amb", parameter=1.6, base_dataset_id=board["id"]))
    assert run.status == "stopped" and run.artifact is None
    assert {row["decision"] for row in run.result["rows"]} == {"停算"}
    with pytest.raises(HTTPException):
        reviews.sign(run.id, ReviewRequest(decision=Decision.APPROVE, samples=["TX-Q01"], note="review"), "r")
    with pytest.raises(HTTPException):
        exports.download(run.id)


def test_finished_result_cannot_be_exported_after_source_updates():
    board = _dataset(_board(marker=5), PROFILE["columns"], "b5", "board", "lineage-b5")
    run = _run_once(RunRequest(dataset_id=board["id"], label="x", parameter=1.6))
    assert run.status == "succeeded"
    _dataset(_board(0.09, marker=5), PROFILE["columns"], "b5", "board", "lineage-b5")
    with pytest.raises(HTTPException) as caught:
        exports.download(run.id)
    assert caught.value.status_code == 409
    with pytest.raises(HTTPException):
        reviews.sign(run.id, ReviewRequest(decision=Decision.APPROVE, samples=[demo_rows()[0]["sample_id"]],
                                           note="review"), "r")
