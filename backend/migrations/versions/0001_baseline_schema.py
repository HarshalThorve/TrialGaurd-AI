"""Baseline 11-table schema with exact constraints and approved indexes.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-22
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "clinical_trials",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("phase", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("sponsor", sa.String(), nullable=False),
        sa.Column("conditions", sa.JSON(), nullable=False),
        sa.Column("locations", sa.JSON(), nullable=False),
        sa.Column("eligibility_text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.String(), nullable=False),
        sa.Column("is_sample", sa.Boolean(), nullable=False),
        sa.Column("discovered_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_clinical_trials_discovered_at", "clinical_trials", ["discovered_at"], unique=False)
    op.create_index("ix_clinical_trials_is_sample", "clinical_trials", ["is_sample"], unique=False)

    op.create_table(
        "patient_profiles",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_patient_profiles_is_deleted", "patient_profiles", ["is_deleted"], unique=False)

    op.create_table(
        "research_articles",
        sa.Column("pmid", sa.String(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("fetched_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("pmid"),
    )

    op.create_table(
        "protocol_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("text_a", sa.Text(), nullable=False),
        sa.Column("text_b", sa.Text(), nullable=False),
        sa.Column("comparison", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "api_cache",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("fetched_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("module", sa.String(), nullable=False),
        sa.Column("trial_id", sa.String(), nullable=True),
        sa.Column("patient_id", sa.String(), nullable=True),
        sa.Column("reviewer_id", sa.String(), nullable=True),
        sa.Column("details", sa.Text(), nullable=False),
        sa.Column("prev_hash", sa.String(), nullable=False),
        sa.Column("hash", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_trial_id", "audit_logs", ["trial_id"], unique=False)
    op.create_index("ix_audit_logs_patient_id", "audit_logs", ["patient_id"], unique=False)
    op.create_index("ix_audit_logs_module", "audit_logs", ["module"], unique=False)

    op.create_table(
        "trial_criteria",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("trial_id", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("criteria", sa.JSON(), nullable=False),
        sa.Column("text_hash", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["trial_id"], ["clinical_trials.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trial_id", "version", name="uq_trial_criteria_trial_id_version"),
    )

    op.create_table(
        "matching_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("trial_id", sa.String(), nullable=False),
        sa.Column("patient_id", sa.String(), nullable=False),
        sa.Column("criteria_id", sa.Integer(), nullable=False),
        sa.Column("classification", sa.String(), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("patient_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["criteria_id"], ["trial_criteria.id"]),
        sa.ForeignKeyConstraint(["patient_id"], ["patient_profiles.id"]),
        sa.ForeignKeyConstraint(["trial_id"], ["clinical_trials.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_matching_results_trial_patient", "matching_results", ["trial_id", "patient_id"], unique=False)
    op.create_index("ix_matching_results_patient_id", "matching_results", ["patient_id"], unique=False)
    op.create_index("ix_matching_results_criteria_id", "matching_results", ["criteria_id"], unique=False)

    op.create_table(
        "criterion_evaluations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("result_id", sa.Integer(), nullable=False),
        sa.Column("criterion_id", sa.String(), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["result_id"], ["matching_results.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_criterion_evaluations_result_id", "criterion_evaluations", ["result_id"], unique=False)

    op.create_table(
        "human_reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("result_id", sa.Integer(), nullable=False),
        sa.Column("reviewer_id", sa.String(), nullable=False),
        sa.Column("decision", sa.String(), nullable=False),
        sa.Column("criterion_marks", sa.JSON(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["result_id"], ["matching_results.id"]),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_human_reviews_result_id", "human_reviews", ["result_id"], unique=False)
    op.create_index("ix_human_reviews_reviewer_id", "human_reviews", ["reviewer_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_human_reviews_reviewer_id", table_name="human_reviews")
    op.drop_index("ix_human_reviews_result_id", table_name="human_reviews")
    op.drop_table("human_reviews")

    op.drop_index("ix_criterion_evaluations_result_id", table_name="criterion_evaluations")
    op.drop_table("criterion_evaluations")

    op.drop_index("ix_matching_results_criteria_id", table_name="matching_results")
    op.drop_index("ix_matching_results_patient_id", table_name="matching_results")
    op.drop_index("ix_matching_results_trial_patient", table_name="matching_results")
    op.drop_table("matching_results")

    op.drop_table("trial_criteria")

    op.drop_index("ix_audit_logs_module", table_name="audit_logs")
    op.drop_index("ix_audit_logs_patient_id", table_name="audit_logs")
    op.drop_index("ix_audit_logs_trial_id", table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_table("api_cache")
    op.drop_table("protocol_versions")
    op.drop_table("research_articles")

    op.drop_index("ix_patient_profiles_is_deleted", table_name="patient_profiles")
    op.drop_table("patient_profiles")

    op.drop_index("ix_clinical_trials_is_sample", table_name="clinical_trials")
    op.drop_index("ix_clinical_trials_discovered_at", table_name="clinical_trials")
    op.drop_table("clinical_trials")

    op.drop_table("users")
