from .handoff import classify
from .separation import separate
from .transfer import analyze_transfer


def analyze(rows, parameter, base_rows=None):
    """Plain board run when ``base_rows`` is None, else calibration transfer.

    A transfer run is given the paired calibration dataset as ``rows`` (new board
    readings plus the old board on the control beats) and the old board dataset
    as ``base_rows``, whose demixing model is carried over.
    """
    if base_rows is not None:
        return analyze_transfer(rows, parameter, base_rows)
    pending, pressures, mae, correlation = separate(rows)
    result = [classify(row["sample_id"], left, right, parameter)
              for row, (left, right) in zip(pending, pressures)]
    return {
        "status": "ready",
        "reason": "",
        "rows": result,
        "summary": f"{len(result)} 条 cue 已按去串扰后的两区压力分派。",
        "metrics": [{"label": f"{side}留出 MAE", "value": round(float(value), 5)}
                    for side, value in zip(("左区", "右区"), mae)] +
                   [{"label": f"{side}对齐绝对相关", "value": round(float(value), 5)}
                    for side, value in zip(("左区", "右区"), correlation)],
        "notes": ["接线变更后需重新采集参考拍。", "压力为去零后估计，微小负值保留以便核对偏置。"],
        "calibration": {
            "mode": "board",
            "method": "FastICA 两源分离与独立参考对齐",
        },
    }
