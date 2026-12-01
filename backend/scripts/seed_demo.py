import json

from sqlalchemy import func, select

from migrations.bootstrap import migrate
from src.business.calibration_demo import calibration_rows
from src.business.demo import demo_rows
from src.business.profile import CALIBRATION_PROFILE, PROFILE
from src.config.settings import Session, engine
from src.constants.workflow import DatasetKind, Role
from src.models.account import Account
from src.models.dataset import Dataset
from src.services.datasets import save_in
from src.utils.csv_data import parse_csv, render_csv
from src.utils.passwords import hash_password

PASSWORD = "Yangfan-demo-2026"
BOARD_LINEAGE = "demo-board-lineage"
CALIBRATION_LINEAGE = "demo-calibration-lineage"


def _rows(rows, columns):
    return parse_csv(render_csv(rows, [column["key"] for column in columns]), columns)


def seed():
    board = _rows(demo_rows(), PROFILE["columns"])
    calibration = _rows(calibration_rows(), CALIBRATION_PROFILE["columns"])
    with Session.begin() as db:
        for role in Role:
            email = f"{role.value}@demo.local"
            if db.get(Account, email) is None:
                db.add(Account(email=email, role=role.value, password_hash=hash_password(PASSWORD)))
        db.flush()
        board_item, board_created = save_in(
            db, PROFILE["seed_name"], board, "seed", kind=DatasetKind.BOARD.value,
            lineage=BOARD_LINEAGE, audit=False,
        )
        calibration_item, calibration_created = save_in(
            db, CALIBRATION_PROFILE["seed_name"], calibration, "seed",
            kind=DatasetKind.CALIBRATION.value, lineage=CALIBRATION_LINEAGE, audit=False,
        )
        return {
            "accounts": db.scalar(select(func.count()).select_from(Account)),
            "datasets": db.scalar(select(func.count()).select_from(Dataset)),
            "board": {"rows": len(board_item.rows), "checksum": board_item.checksum, "created": board_created},
            "calibration": {"rows": len(calibration_item.rows), "checksum": calibration_item.checksum,
                            "created": calibration_created},
        }


if __name__ == "__main__":
    migrate(engine)
    print(json.dumps(seed(), ensure_ascii=False))
