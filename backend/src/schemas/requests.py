from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints
from typing import Annotated

from src.constants.workflow import DatasetKind, Decision

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=36, max_length=36)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Request):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Import(Request):
    name: Name
    csv: Annotated[str, StringConstraints(min_length=1, max_length=1_000_000)]
    kind: DatasetKind = DatasetKind.BOARD
    # Logical source identity: re-importing the same lineage supersedes its
    # older revisions, which invalidates runs pinned to them.
    lineage: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=36)] | None = None


class RunRequest(Request):
    dataset_id: Identifier
    label: Name
    parameter: FiniteFloat
    # Present only for a calibration-transfer run: the paired old/new calibration
    # dataset whose wiring map is carried onto the old board's model.
    base_dataset_id: Identifier | None = None


class ReviewRequest(Request):
    decision: Decision
    samples: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=120)]], Field(max_length=500)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]
