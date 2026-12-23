"""PostgreSQL audit-log append-only triggers and deny-by-default RLS baseline.

Revision ID: 0002_pg_audit_rls
Revises: 0001_baseline
Create Date: 2026-12-22
"""
from __future__ import annotations

from alembic import op

revision = "0002_pg_audit_rls"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

_APP_TABLES = (
    "users",
    "clinical_trials",
    "trial_criteria",
    "patient_profiles",
    "matching_results",
    "criterion_evaluations",
    "human_reviews",
    "research_articles",
    "protocol_versions",
    "audit_logs",
    "api_cache",
)


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _enable_deny_all_rls(table_name: str, check_exists: bool = False) -> None:
    policy_name = f"deny_client_api_{table_name}"
    guard_open = f"IF to_regclass('public.{table_name}') IS NOT NULL THEN\n" if check_exists else ""
    guard_close = "END IF;\n" if check_exists else ""
    op.execute(
        f"""
        DO $$
        BEGIN
            {guard_open}
            ALTER TABLE public.{table_name} ENABLE ROW LEVEL SECURITY;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                EXECUTE 'REVOKE ALL ON TABLE public.{table_name} FROM anon';
                EXECUTE 'DROP POLICY IF EXISTS {policy_name}_anon ON public.{table_name}';
                EXECUTE 'CREATE POLICY {policy_name}_anon ON public.{table_name} AS RESTRICTIVE FOR ALL TO anon USING (false) WITH CHECK (false)';
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                EXECUTE 'REVOKE ALL ON TABLE public.{table_name} FROM authenticated';
                EXECUTE 'DROP POLICY IF EXISTS {policy_name}_authenticated ON public.{table_name}';
                EXECUTE 'CREATE POLICY {policy_name}_authenticated ON public.{table_name} AS RESTRICTIVE FOR ALL TO authenticated USING (false) WITH CHECK (false)';
            END IF;
            {guard_close}
        END
        $$;
        """
    )


def _disable_rls(table_name: str, check_exists: bool = False) -> None:
    policy_name = f"deny_client_api_{table_name}"
    guard_open = f"IF to_regclass('public.{table_name}') IS NOT NULL THEN\n" if check_exists else ""
    guard_close = "END IF;\n" if check_exists else ""
    op.execute(
        f"""
        DO $$
        BEGIN
            {guard_open}
            EXECUTE 'DROP POLICY IF EXISTS {policy_name}_authenticated ON public.{table_name}';
            EXECUTE 'DROP POLICY IF EXISTS {policy_name}_anon ON public.{table_name}';
            ALTER TABLE public.{table_name} DISABLE ROW LEVEL SECURITY;
            {guard_close}
        END
        $$;
        """
    )


def upgrade() -> None:
    if not _is_postgres():
        return

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.prevent_audit_log_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only; % operations are prohibited', TG_OP
                USING ERRCODE = '42501';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_no_update_delete
        BEFORE UPDATE OR DELETE ON public.audit_logs
        FOR EACH ROW
        EXECUTE FUNCTION public.prevent_audit_log_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_no_truncate
        BEFORE TRUNCATE ON public.audit_logs
        FOR EACH STATEMENT
        EXECUTE FUNCTION public.prevent_audit_log_mutation();
        """
    )

    for table in _APP_TABLES:
        _enable_deny_all_rls(table, check_exists=False)
    _enable_deny_all_rls("alembic_version", check_exists=True)


def downgrade() -> None:
    if not _is_postgres():
        return

    _disable_rls("alembic_version", check_exists=True)
    for table in reversed(_APP_TABLES):
        _disable_rls(table, check_exists=False)

    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_truncate ON public.audit_logs;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_update_delete ON public.audit_logs;")
    op.execute("DROP FUNCTION IF EXISTS public.prevent_audit_log_mutation();")
