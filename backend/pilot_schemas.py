from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from backend.schemas import Finite, Input, Polymer, Text

Id = Annotated[str, StringConstraints(min_length=1, max_length=36)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Mass = Annotated[Finite, Field(gt=0, le=10_000_000)]
Percent = Annotated[Finite, Field(ge=0, le=100)]
MeltFlow = Annotated[Finite, Field(gt=0, le=1000)]


class Allocation(Input):
    intake_id: Id
    batch_id: Id
    mass_kg: Mass


class Grade(Input):
    polymer: Polymer
    grade: Text
    revision: Annotated[int, Field(ge=1, le=10000)]
    max_moisture_pct: Percent
    min_mfr: MeltFlow
    max_mfr: MeltFlow
    test_temperature_c: Annotated[Finite, Field(gt=0, le=500)]
    test_load_kg: Annotated[Finite, Field(gt=0, le=100)]

    @model_validator(mode="after")
    def ordered_limits(self):
        if self.min_mfr > self.max_mfr:
            raise ValueError("Melt flow limits are reversed")
        return self


class Review(Input):
    spec_id: Id
    moisture_pct: Percent
    mfr: MeltFlow
    decision: Literal["hold", "release"]
    note: Note = ""


class Shift(Input):
    machine_id: Id
    worked_on: date
    name: Text
    planned_minutes: Annotated[int, Field(gt=0, le=1440)]
    run_minutes: Annotated[int, Field(ge=0, le=1440)]
    ideal_kg_per_hour: Mass | None = None
    downtime_reason: Note = ""
    output_complete: bool = False
    batch_ids: Annotated[list[Id], Field(max_length=100)] = []

    @model_validator(mode="after")
    def valid_shift(self):
        if self.worked_on > date.today() or self.run_minutes > self.planned_minutes:
            raise ValueError("Invalid shift date or run time")
        if self.run_minutes < self.planned_minutes and not self.downtime_reason:
            raise ValueError("A downtime reason is required for lost time")
        if len(set(self.batch_ids)) != len(self.batch_ids) or (self.batch_ids and not self.run_minutes):
            raise ValueError("Batches must be distinct and require run time")
        return self


class AlertCase(Input):
    code: Literal["above_target", "reject_drift", "low_availability", "mass_imbalance", "no_recent_batches", "insufficient_verified"]
    machine_id: Id | None = None
    owner: Text


class Resolution(Input):
    action: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Outcome(Input):
    batch_id: Id
