"""Carry a board's demixing model onto its successor through paired calibration beats.

The old board keeps its two-source FastICA model. A successor board is wired
with a different harness: channels may be reordered (换线), their polarity may be
inverted (反接), each has its own gain and its zero may have drifted (零点偏移).
For every paired calibration beat we therefore see the same foot on both boards,
which lets us fit a per-channel affine map from new-board raw values back into
the old board's raw space. The old demixer then estimates pressure unchanged.

Because the affine map cannot tell channels apart, all 24 channel assignments
are candidates. Each candidate is checked against the new board's holdout
pressure pads. Several assignments may fit the pads yet still disagree on the
pending cues; then the new board is held (停算) rather than guessing a side.
"""

from itertools import permutations

import numpy as np

from .handoff import blocked, classify
from .separation import BRIDGES, REFERENCES, fit_demixer, matrix

NEW_BRIDGES = tuple(f"new_bridge_{n}" for n in range(1, 5))

CALIBRATION_MIN_FIT = 16
CALIBRATION_MIN_HOLDOUT = 6
HOLDOUT_MAE_LIMIT = 0.2
DISAGREEMENT_LIMIT = 0.05


def _split(rows, name):
    return [row for row in rows if row["split"] == name]


def _complete(rows, keys):
    return all(row[key] is not None for row in rows for key in keys)


def _affine(x, y):
    design = np.column_stack((np.ones(len(x)), x))
    if np.linalg.matrix_rank(design) < 2:
        raise ValueError("成对参考拍在新板同一通道上没有变化，无法解出换板映射。")
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    return coef[1], coef[0]


def _fits(x_new, x_old):
    """Per-channel affine fits for every channel assignment, cheapest first."""
    fits = []
    for perm in permutations(range(4)):
        slopes = np.empty(4)
        offsets = np.empty(4)
        error = 0.0
        for index in range(4):
            slopes[index], offsets[index] = _affine(x_new[:, perm[index]], x_old[:, index])
            error += float(np.mean((x_old[:, index] - (x_new[:, perm[index]] * slopes[index] + offsets[index])) ** 2))
        fits.append({"perm": perm, "slopes": slopes, "offsets": offsets, "error": error})
    fits.sort(key=lambda fit: fit["error"])
    return fits


def _to_old(fit, x_new):
    old = np.empty_like(x_new)
    for index in range(4):
        old[:, index] = x_new[:, fit["perm"][index]] * fit["slopes"][index] + fit["offsets"][index]
    return old


def _wiring(fit, swapped):
    names = []
    for index in range(4):
        source = fit["perm"][index] + 1
        polarity = "-" if fit["slopes"][index] < 0 else "+"
        names.append(f"新{source}→旧{index + 1}{polarity}")
    return " ".join(names) + ("（左右对调）" if swapped else "")


def _snapshot(demixer):
    return {
        "mean": demixer.mean.tolist(),
        "components": demixer.components.tolist(),
        "order": [int(index) for index in demixer.order],
        "gains": demixer.gains.tolist(),
    }


def _mae(predicted, refs):
    return np.abs(predicted - refs).mean(axis=0)


def _corr(first, second):
    if first.std() < 1e-9 or second.std() < 1e-9:
        return 0.0
    return float(abs(np.corrcoef(first, second)[0, 1]))


def _round(value):
    return round(float(value), 5)


def analyze_transfer(rows, parameter, base_rows):
    """Blend new-board readings through an old-board demixer.

    ``rows`` is the paired calibration dataset; ``base_rows`` holds the old
    board's reference beats used to fit the demixing model.
    """
    fit = _split(rows, "参考")
    holdout = _split(rows, "留出")
    pending = _split(rows, "待处理")
    if len(fit) < CALIBRATION_MIN_FIT or len(holdout) < CALIBRATION_MIN_HOLDOUT or not pending:
        raise ValueError(
            f"跨板换算至少需要 {CALIBRATION_MIN_FIT} 个成对参考拍、"
            f"{CALIBRATION_MIN_HOLDOUT} 个新板留出拍及一个待处理拍。"
        )
    # Old-board channels are only meaningful on control pairs; holdout and
    # pending beats carry the successor board alone.
    if not _complete([row for row in fit if row["split"] == "参考"], BRIDGES + NEW_BRIDGES):
        raise ValueError("成对参考拍必须同时包含两块板的四路读数。")
    if not _complete(holdout, NEW_BRIDGES + REFERENCES):
        raise ValueError("留出拍必须包含新板四路读数及左右独立压力垫。")
    if not _complete(pending, NEW_BRIDGES):
        raise ValueError("待处理拍缺少新板四路读数。")

    old_fit = _split(base_rows, "参考")
    if len(old_fit) < 40:
        raise ValueError("旧板参考拍不足 40 条，无法建立解混模型。")
    if not _complete(old_fit, BRIDGES + REFERENCES):
        raise ValueError("旧板参考拍必须包含四路读数及左右独立压力垫。")
    demixer, _ = fit_demixer(matrix(old_fit, BRIDGES), matrix(old_fit, REFERENCES))

    x_old_fit = matrix(fit, BRIDGES)
    x_new_fit = matrix(fit, NEW_BRIDGES)
    x_new_holdout = matrix(holdout, NEW_BRIDGES)
    refs_holdout = matrix(holdout, REFERENCES)
    x_new_pending = matrix(pending, NEW_BRIDGES)

    candidates = []
    for fit_hypothesis in _fits(x_new_fit, x_old_fit):
        mapped_holdout = _to_old(fit_hypothesis, x_new_holdout)
        mapped_pending = _to_old(fit_hypothesis, x_new_pending)
        for swapped in (False, True):
            holdout_prediction = demixer.predict_matrix(mapped_holdout)
            pending_prediction = demixer.predict_matrix(mapped_pending)
            if swapped:
                holdout_prediction = holdout_prediction[:, ::-1]
                pending_prediction = pending_prediction[:, ::-1]
            candidates.append({
                **fit_hypothesis,
                "swapped": swapped,
                "wiring": _wiring(fit_hypothesis, swapped),
                "mae": _mae(holdout_prediction, refs_holdout),
                "holdout": holdout_prediction,
                "pending": pending_prediction,
            })

    accepted = [item for item in candidates if (item["mae"] <= HOLDOUT_MAE_LIMIT).all()]
    if not accepted:
        best = min(candidates, key=lambda item: float(item["mae"].max()))
        raise ValueError(
            "换板标定未通过新板留出验收："
            f"最佳接法 MAE 为 {best['mae'][0]:.3f} / {best['mae'][1]:.3f}，"
            f"要求左、右区各不超过 {HOLDOUT_MAE_LIMIT}。请补充成对参考拍或核对现场接线。"
        )

    conflict = _disagreement(accepted, pending, parameter)
    if conflict is not None:
        return _held(pending, conflict, candidates, demixer, parameter)

    chosen = min(accepted, key=lambda item: float(item["mae"].max()))
    pressures = chosen["pending"]
    result_rows = [classify(row["sample_id"], left, right, parameter)
                   for row, (left, right) in zip(pending, pressures)]
    alignment = [_corr(chosen["holdout"][:, index], refs_holdout[:, index]) for index in range(2)]
    calibration = {
        "mode": "transfer",
        "wiring": chosen["wiring"],
        "permutation": list(chosen["perm"]),
        "slopes": [_round(value) for value in chosen["slopes"]],
        "offsets": [_round(value) for value in chosen["offsets"]],
        "holdout_mae": {"左区": _round(chosen["mae"][0]), "右区": _round(chosen["mae"][1])},
        "holdout_alignment": {"左区": _round(alignment[0]), "右区": _round(alignment[1])},
        "accepted_wirings": len(accepted),
        "model": _snapshot(demixer),
    }
    return {
        "status": "ready",
        "reason": "",
        "rows": result_rows,
        "summary": f"{len(result_rows)} 条 cue 已用旧板解混模型经换板标定换算。",
        "metrics": [
            {"label": "换板留出 MAE·左区", "value": _round(chosen["mae"][0])},
            {"label": "换板留出 MAE·右区", "value": _round(chosen["mae"][1])},
            {"label": "换板对齐绝对相关·左区", "value": _round(alignment[0])},
            {"label": "换板对齐绝对相关·右区", "value": _round(alignment[1])},
        ],
        "notes": [
            f"采用接法：{chosen['wiring']}；留出 MAE 左 {chosen['mae'][0]:.3f}、右 {chosen['mae'][1]:.3f}。",
            "换算仅在本次标定源下有效；标定源更新后需重新提交计算。",
        ],
        "calibration": calibration,
    }


def _decisions(pending, pressures, parameter):
    return [classify(row["sample_id"], left, right, parameter)["decision"]
            for row, (left, right) in zip(pending, pressures)]


def _disagreement(accepted, pending, parameter):
    for index, first in enumerate(accepted):
        for second in accepted[index + 1:]:
            if float(np.abs(first["pending"] - second["pending"]).max()) > DISAGREEMENT_LIMIT:
                return first, second
            if _decisions(pending, first["pending"], parameter) != \
                    _decisions(pending, second["pending"], parameter):
                return first, second
    return None


def _held(pending, conflict, candidates, demixer, parameter):
    first, second = conflict
    reason = (
        f"接法「{first['wiring']}」与「{second['wiring']}」都符合标定留出，"
        "但在待处理拍上给出不同的左右压力，新板停算。"
    )
    return {
        "status": "stopped",
        "reason": reason,
        "rows": [blocked(row["sample_id"], reason) for row in pending],
        "summary": "新板接法存在歧义，未生成左右区 cue。",
        "metrics": [
            {"label": "合格接法数", "value": len([item for item in candidates
                                                if (item["mae"] <= HOLDOUT_MAE_LIMIT).all()])},
            {"label": "歧义接法留出 MAE·左区", "value": _round(min(first["mae"][0], second["mae"][0]))},
            {"label": "歧义接法留出 MAE·右区", "value": _round(min(first["mae"][1], second["mae"][1]))},
        ],
        "notes": [
            "旧板解混不受影响，仍可照常运行。",
            "请核对接线或补充能区分接法的成对参考拍后重新提交。",
        ],
        "calibration": {
            "mode": "transfer",
            "status": "stopped",
            "reason": reason,
            "conflicts": [first["wiring"], second["wiring"]],
            "model": _snapshot(demixer),
        },
    }
