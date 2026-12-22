from datetime import date as Date
import math
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Operator = Literal["BETWEEN", "EQUALS", "NOT_EQUALS", "GREATER_THAN", "GREATER_OR_EQUAL",
                   "LESS_THAN", "LESS_OR_EQUAL", "IN", "NOT_IN", "WITHIN", "NOT_WITHIN", "UNSUPPORTED"]
Status = Literal["DRAFT", "VERIFIED", "NEEDS_REVIEW"]
_TIME_DAYS = {"day": 1, "week": 7, "month": 30.4375, "year": 365.25}
_MAX_WINDOW_DAYS = 36500  # 100 years max to avoid timedelta OverflowError

# Conservative PII/PHI detectors for synthetic-only free-text fields.
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\w)")


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _check_no_phi(text: str, field_label: str) -> str:
    if _EMAIL_RE.search(text) or _SSN_RE.search(text) or _PHONE_RE.search(text):
        raise ValueError(f"{field_label} appears to contain personal contact or ID info. Use synthetic data only.")
    return text


def _non_blank(v: str, label: str) -> str:
    if not v or not v.strip():
        raise ValueError(f"{label} cannot be blank.")
    return v


def _validate_criterion_fields(op, v, unit):
    if op == "UNSUPPORTED":
        return
    if op == "BETWEEN":
        if not (isinstance(v, list) and len(v) == 2 and all(_number(x) for x in v) and v[0] <= v[1]):
            raise ValueError("BETWEEN needs [low, high] finite numbers")
    elif op in ("GREATER_THAN", "GREATER_OR_EQUAL", "LESS_THAN", "LESS_OR_EQUAL"):
        if not _number(v):
            raise ValueError(f"{op} needs a finite number")
    elif op in ("WITHIN", "NOT_WITHIN"):
        if not _number(v) or v <= 0:
            raise ValueError(f"{op} needs a positive finite number")
        norm_u = (unit or "").lower().rstrip("s")
        if norm_u not in _TIME_DAYS:
            raise ValueError(f"{op} needs a time unit (days, weeks, months, years)")
        if v * _TIME_DAYS[norm_u] > _MAX_WINDOW_DAYS:
            raise ValueError(f"{op} time window exceeds 100 years")
    elif op in ("IN", "NOT_IN"):
        if not (isinstance(v, list) and v):
            raise ValueError(f"{op} needs a non-empty list")
        if any((isinstance(x, str) and not x.strip()) or (isinstance(x, float) and not math.isfinite(x)) for x in v):
            raise ValueError(f"{op} list contains blank or non-finite values")
    elif v is None or isinstance(v, list) or (isinstance(v, str) and not v.strip()) or (
        isinstance(v, (int, float)) and not _number(v)
    ):
        raise ValueError(f"{op} needs a single valid value")


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = ""
    kind: Literal["inclusion", "exclusion"]
    field: str = Field(min_length=1, max_length=100)
    operator: Operator
    value: float | str | list[float] | list[str] | None = None
    unit: str | None = Field(default=None, max_length=40)
    target: str | list[str] | None = None  # which medicine/treatment, for time windows
    source_text: str = Field(min_length=1, max_length=4000)
    status: Status = "DRAFT"
    critical: bool = True
    group: str | None = Field(default=None, max_length=50)
    group_logic: Literal["AND", "OR"] = "AND"
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("field", "source_text")
    @classmethod
    def check_non_blank(cls, v: str, info):
        return _non_blank(v, info.field_name)

    @model_validator(mode="after")
    def value_fits_operator(self):
        _validate_criterion_fields(self.operator, self.value, self.unit)
        return self


class ExtractedItem(BaseModel):
    """Exactly what the AI may return for one criterion. Anything else is rejected."""
    model_config = ConfigDict(extra="forbid")
    field: str = Field(min_length=1, max_length=100)
    operator: Operator
    value: float | str | list[float] | list[str] | None = None
    unit: str | None = Field(default=None, max_length=40)
    target: str | list[str] | None = None  # which medicine/treatment, for time windows
    source_text: str = Field(min_length=1, max_length=4000)
    group: str | None = Field(default=None, max_length=50)
    group_logic: Literal["AND", "OR"] = "AND"
    ambiguous: bool = False

    @field_validator("field", "source_text")
    @classmethod
    def check_non_blank(cls, v: str, info):
        return _non_blank(v, info.field_name)

    @model_validator(mode="after")
    def value_fits_operator(self):
        _validate_criterion_fields(self.operator, self.value, self.unit)
        return self


class ExtractedCriteria(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inclusion: list[ExtractedItem]
    exclusion: list[ExtractedItem]


class ArticleSummary(BaseModel):
    """Strict schema for AI-generated PubMed abstract summaries."""
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=1, max_length=10_000)
    key_findings: list[str] = Field(default_factory=list, max_length=50)
    not_reported: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("summary")
    @classmethod
    def summary_not_blank(cls, v: str):
        return _non_blank(v, "summary")

    @field_validator("key_findings", "not_reported")
    @classmethod
    def items_bounded(cls, items: list[str]):
        return [s.strip() for s in items if isinstance(s, str) and s.strip()][:50]


class Lab(BaseModel):
    value: float
    unit: str = Field(default="", max_length=40)
    date: Date | None = None

    @field_validator("value")
    @classmethod
    def finite_value(cls, v: float):
        if not math.isfinite(v):
            raise ValueError("Lab value must be a finite number.")
        return v


class Medication(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    drug_class: str = Field(default="", max_length=100)
    status: Literal["current", "past", "unknown"] = "unknown"
    start_date: Date | None = None
    end_date: Date | None = None

    @field_validator("name")
    @classmethod
    def non_blank_name(cls, v: str):
        return _non_blank(v, "medication name")


class Treatment(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    date: Date | None = None

    @field_validator("name")
    @classmethod
    def non_blank_name(cls, v: str):
        return _non_blank(v, "treatment name")


class PatientData(BaseModel):
    age: int | None = Field(default=None, ge=0, le=120)
    gender: str | None = Field(default=None, max_length=40)
    diagnosis: str | None = Field(default=None, max_length=200)
    medical_history: list[str] = Field(default_factory=list, max_length=100)
    conditions: list[str] = Field(default_factory=list, max_length=100)
    labs: dict[str, Lab] = Field(default_factory=dict, max_length=100)
    medications: list[Medication] = Field(default_factory=list, max_length=100)
    treatments: list[Treatment] = Field(default_factory=list, max_length=100)
    # Only a complete history lets "not listed" count as "never had it".
    conditions_complete: bool = False
    medications_complete: bool = False
    treatments_complete: bool = False
    scenario: str = Field(default="", max_length=300)

    @field_validator("diagnosis", "scenario")
    @classmethod
    def phi_check_text(cls, v: str | None, info):
        if v:
            return _check_no_phi(v, info.field_name)
        return v

    @field_validator("conditions", "medical_history")
    @classmethod
    def phi_check_list(cls, items: list[str], info):
        for item in items:
            if len(item) > 200:
                raise ValueError(f"{info.field_name} entry is too long (max 200 chars).")
            _check_no_phi(item, info.field_name)
        return items


class PatientIn(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,20}$")
    data: PatientData
    synthetic_confirmed: bool = True

    @field_validator("synthetic_confirmed")
    @classmethod
    def require_synthetic(cls, v: bool):
        if not v:
            raise ValueError("Only synthetic patient data is permitted. Confirm synthetic data before saving.")
        return v


class CriteriaSave(BaseModel):
    criteria: list[Criterion] = Field(max_length=300)
    reviewer_id: str = Field(default="R001", min_length=1, max_length=40)


class MatchRequest(BaseModel):
    trial_id: str = Field(min_length=1, max_length=64)
    patient_ids: list[str] | None = Field(default=None, max_length=500)
    reviewer_id: str = Field(default="R001", min_length=1, max_length=40)


class ReviewIn(BaseModel):
    result_id: int = Field(ge=1)
    reviewer_id: str = Field(default="R001", min_length=1, max_length=40)
    decision: Literal["CONFIRMED_FOR_FOLLOW_UP", "CONFIRMED_NOT_SUITABLE", "MORE_INFORMATION_NEEDED", "UNRESOLVED"]
    criterion_marks: dict[str, Literal["VERIFIED", "UNRESOLVED"]] = {}
    comment: str = Field(default="", max_length=4000)


class ProtocolIn(BaseModel):
    name: str = Field(default="Protocol comparison", min_length=1, max_length=200)
    text_a: str = Field(min_length=1, max_length=200_000)
    text_b: str = Field(min_length=1, max_length=200_000)
