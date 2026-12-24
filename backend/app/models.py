from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)


class ClinicalTrial(Base):
    __tablename__ = "clinical_trials"
    __table_args__ = (
        Index("ix_clinical_trials_discovered_at", "discovered_at"),
        Index("ix_clinical_trials_is_sample", "is_sample"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)  # NCT ID or SAMPLE-*
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    phase: Mapped[str] = mapped_column(String, default="NA")
    status: Mapped[str] = mapped_column(String, default="UNKNOWN")
    sponsor: Mapped[str] = mapped_column(String, default="")
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    locations: Mapped[list] = mapped_column(JSON, default=list)
    eligibility_text: Mapped[str] = mapped_column(Text, default="")
    eligibility_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    source_url: Mapped[str] = mapped_column(String, default="")
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    discovered_at: Mapped[str] = mapped_column(String, default=now)


class TrialCriteria(Base):
    """One immutable version of a trial's structured criteria."""
    __tablename__ = "trial_criteria"
    __table_args__ = (UniqueConstraint("trial_id", "version", name="uq_trial_criteria_trial_id_version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trial_id: Mapped[str] = mapped_column(ForeignKey("clinical_trials.id"))
    version: Mapped[int] = mapped_column(Integer)
    origin: Mapped[str] = mapped_column(String)  # gemini | rules | sample | human
    criteria: Mapped[list] = mapped_column(JSON)
    text_hash: Mapped[str] = mapped_column(String, default="")  # eligibility text these came from
    created_at: Mapped[str] = mapped_column(String, default=now)


class PatientProfile(Base):
    __tablename__ = "patient_profiles"
    __table_args__ = (Index("ix_patient_profiles_is_deleted", "is_deleted"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String, default=now)
    updated_at: Mapped[str] = mapped_column(String, default=now)


class MatchingResult(Base):
    __tablename__ = "matching_results"
    __table_args__ = (
        Index("ix_matching_results_trial_patient", "trial_id", "patient_id"),
        Index("ix_matching_results_patient_id", "patient_id"),
        Index("ix_matching_results_criteria_id", "criteria_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trial_id: Mapped[str] = mapped_column(ForeignKey("clinical_trials.id"))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patient_profiles.id"))
    criteria_id: Mapped[int] = mapped_column(ForeignKey("trial_criteria.id"))
    classification: Mapped[str] = mapped_column(String)
    reasons: Mapped[list] = mapped_column(JSON)
    patient_snapshot: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String, default=now)
    evaluations: Mapped[list["CriterionEvaluation"]] = relationship(order_by="CriterionEvaluation.id")
    reviews: Mapped[list["HumanReview"]] = relationship(order_by="HumanReview.id")
    criteria: Mapped[TrialCriteria] = relationship()


class CriterionEvaluation(Base):
    __tablename__ = "criterion_evaluations"
    __table_args__ = (Index("ix_criterion_evaluations_result_id", "result_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    result_id: Mapped[int] = mapped_column(ForeignKey("matching_results.id"))
    criterion_id: Mapped[str] = mapped_column(String)
    detail: Mapped[dict] = mapped_column(JSON)


class HumanReview(Base):
    __tablename__ = "human_reviews"
    __table_args__ = (
        Index("ix_human_reviews_result_id", "result_id"),
        Index("ix_human_reviews_reviewer_id", "reviewer_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    result_id: Mapped[int] = mapped_column(ForeignKey("matching_results.id"))
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String)
    criterion_marks: Mapped[dict] = mapped_column(JSON, default=dict)
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String, default=now)


class ResearchArticle(Base):
    __tablename__ = "research_articles"
    pmid: Mapped[str] = mapped_column(String, primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    fetched_at: Mapped[str] = mapped_column(String, default=now)


class ProtocolVersion(Base):
    __tablename__ = "protocol_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    text_a: Mapped[str] = mapped_column(Text)
    text_b: Mapped[str] = mapped_column(Text)
    comparison: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String, default=now)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_trial_id", "trial_id"),
        Index("ix_audit_logs_patient_id", "patient_id"),
        Index("ix_audit_logs_module", "module"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    module: Mapped[str] = mapped_column(String)
    trial_id: Mapped[str | None] = mapped_column(String, nullable=True)
    patient_id: Mapped[str | None] = mapped_column(String, nullable=True)
    reviewer_id: Mapped[str | None] = mapped_column(String, nullable=True)
    details: Mapped[str] = mapped_column(Text, default="")
    prev_hash: Mapped[str] = mapped_column(String)
    hash: Mapped[str] = mapped_column(String)


class ApiCache(Base):
    __tablename__ = "api_cache"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)
    fetched_at: Mapped[str] = mapped_column(String, default=now)
