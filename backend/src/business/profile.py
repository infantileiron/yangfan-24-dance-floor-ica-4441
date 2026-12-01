import json
from pathlib import Path

PROFILE = json.loads(Path(__file__).with_name("profile.json").read_text(encoding="utf-8"))
CALIBRATION_PROFILE = json.loads(
    Path(__file__).with_name("calibration_profile.json").read_text(encoding="utf-8")
)
