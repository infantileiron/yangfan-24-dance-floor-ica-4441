"""Business-layer tests for calibration transfer; no database needed."""
from random import Random

import pytest

from src.business.algorithm import analyze
from src.business.calibration_demo import NEW_PERMUTATION, calibration_rows, new_bridge
from src.business.demo import MIXING, demo_rows
from src.business.transfer import CALIBRATION_MIN_HOLDOUT, HOLDOUT_MAE_LIMIT


def _run(rows, parameter=1.6):
    # Transfer run: paired calibration rows as the computed source, the demo
    # board as the old board whose demixing model is carried over.
    return analyze(rows, parameter, demo_rows())


def test_transfer_recovers_reversed_reordered_harness():
    result = _run(calibration_rows())
    assert result["status"] == "ready"
    calibration = result["calibration"]
    assert calibration["mode"] == "transfer"
    assert tuple(calibration["permutation"]) == NEW_PERMUTATION
    # second 新→旧 pair is the reversed channel
    assert calibration["slopes"][1] < 0
    assert calibration["holdout_mae"]["左区"] <= HOLDOUT_MAE_LIMIT
    assert calibration["holdout_mae"]["右区"] <= HOLDOUT_MAE_LIMIT


def test_transfer_keeps_old_board_sides():
    result = _run(calibration_rows())
    decisions = {row["sample_id"]: row["decision"] for row in result["rows"]}
    assert decisions["TX-Q01"] == "左区触发"
    assert decisions["TX-Q02"] == "右区触发"
    assert decisions["TX-Q03"] == "双区触发"


def test_transfer_refuses_failed_holdout():
    """Corrupt the successor holdout so no wiring can hit the pad within 0.2."""
    rows = calibration_rows()
    for row in rows:
        if row["split"] == "留出":
            row["new_bridge_1"] = row["new_bridge_1"] + 5.0
    with pytest.raises(ValueError, match="留出验收"):
        _run(rows)


def test_ambiguous_wiring_stops_new_board():
    """Side-symmetric holdout fits both orientations, which disagree on pending."""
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
    result = _run(rows)
    assert result["status"] == "stopped"
    assert "停算" in result["reason"]
    assert {row["decision"] for row in result["rows"]} == {"停算"}


def test_transfer_needs_paired_reference_beats():
    rows = calibration_rows()
    for row in rows:
        if row["split"] == "参考":
            for channel in range(1, 5):
                row[f"bridge_{channel}"] = None
    with pytest.raises(ValueError, match="成对参考拍"):
        _run(rows)


def test_transfer_needs_enough_holdout():
    rows = [row for row in calibration_rows()
            if row["split"] != "留出" or int(row["sample_id"][4:]) <= CALIBRATION_MIN_HOLDOUT - 1]
    with pytest.raises(ValueError, match="留出拍"):
        _run(rows)


def test_plain_board_run_is_unaffected():
    result = analyze(demo_rows(), 1.6)
    assert result["status"] == "ready"
    assert result["calibration"]["mode"] == "board"
    assert {row["sample_id"]: row["decision"] for row in result["rows"]}["TX-P01"] == "左区触发"
