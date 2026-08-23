"""Forward-only PostgreSQL schema statements. Application startup never applies them."""

from __future__ import annotations

from typing import Tuple

MIGRATIONS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "0001_init_rls",
        (
            """
            CREATE TABLE analysis_runs (
                tenant_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                payload JSONB NOT NULL,
                version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
                PRIMARY KEY (tenant_id, run_id)
            )
            """,
            """
            CREATE INDEX idx_analysis_runs_tenant_updated
                ON analysis_runs (tenant_id, version)
            """,
            "ALTER TABLE analysis_runs ENABLE ROW LEVEL SECURITY",
            "ALTER TABLE analysis_runs FORCE ROW LEVEL SECURITY",
            """
            CREATE POLICY analysis_runs_tenant_isolation ON analysis_runs
                USING (tenant_id = current_setting('app.tenant_id', true))
                WITH CHECK (tenant_id = current_setting('app.tenant_id', true))
            """,
        ),
    ),
    (
        "0002_durable_queue",
        (
            "ALTER TABLE analysis_runs ADD COLUMN state TEXT",
            "ALTER TABLE analysis_runs ADD COLUMN created_at TIMESTAMPTZ",
            "ALTER TABLE analysis_runs ADD COLUMN lease_owner TEXT",
            "ALTER TABLE analysis_runs ADD COLUMN lease_expires_at TIMESTAMPTZ",
            """
            ALTER TABLE analysis_runs
                ADD COLUMN lease_attempt INTEGER NOT NULL DEFAULT 0
            """,
            """
            UPDATE analysis_runs
            SET state = payload->>'state',
                created_at = (payload->>'created_at')::timestamptz
            """,
            """
            ALTER TABLE analysis_runs
                ALTER COLUMN state SET NOT NULL
            """,
            """
            CREATE INDEX idx_analysis_runs_queue
                ON analysis_runs (state, lease_expires_at, created_at)
            """,
            """
            CREATE OR REPLACE FUNCTION claim_next_analysis_run(
                p_worker_id TEXT,
                p_application_version TEXT,
                p_lease_seconds INTEGER,
                p_now TIMESTAMPTZ
            )
            RETURNS TABLE(tenant_id TEXT, run_id TEXT, payload JSONB)
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = public
            AS $$
            DECLARE
                claimed RECORD;
                next_attempt INTEGER;
                expires TIMESTAMPTZ;
            BEGIN
                SELECT ar.tenant_id, ar.run_id, ar.payload, ar.lease_attempt
                INTO claimed
                FROM analysis_runs AS ar
                WHERE ar.state NOT IN ('COMPLETED', 'PARTIAL', 'FAILED')
                  AND (ar.lease_expires_at IS NULL OR ar.lease_expires_at <= p_now)
                ORDER BY ar.created_at ASC
                FOR UPDATE SKIP LOCKED
                LIMIT 1;
                IF NOT FOUND THEN
                    RETURN;
                END IF;
                next_attempt := claimed.lease_attempt + 1;
                expires := p_now + make_interval(secs => p_lease_seconds);
                RETURN QUERY
                UPDATE analysis_runs
                SET lease_owner = p_worker_id,
                    lease_expires_at = expires,
                    lease_attempt = next_attempt,
                    payload = claimed.payload || jsonb_build_object(
                        'lease', jsonb_build_object(
                            'owner_id', p_worker_id,
                            'expires_at', expires,
                            'attempt', next_attempt,
                            'application_version', p_application_version
                        )
                    )
                WHERE analysis_runs.tenant_id = claimed.tenant_id
                  AND analysis_runs.run_id = claimed.run_id
                RETURNING
                    analysis_runs.tenant_id,
                    analysis_runs.run_id,
                    analysis_runs.payload;
            END;
            $$
            """,
            """
            CREATE OR REPLACE FUNCTION count_unfinished_analysis_runs()
            RETURNS INTEGER
            LANGUAGE sql
            SECURITY DEFINER
            SET search_path = public
            AS $$
                SELECT COUNT(*)::INTEGER FROM analysis_runs
                WHERE state NOT IN ('COMPLETED', 'PARTIAL', 'FAILED')
            $$
            """,
            """
            CREATE OR REPLACE FUNCTION count_active_analysis_run_leases(
                p_now TIMESTAMPTZ
            )
            RETURNS INTEGER
            LANGUAGE sql
            SECURITY DEFINER
            SET search_path = public
            AS $$
                SELECT COUNT(*)::INTEGER FROM analysis_runs
                WHERE lease_expires_at IS NOT NULL AND lease_expires_at > p_now
            $$
            """,
            """
            CREATE OR REPLACE FUNCTION list_analysis_run_payloads()
            RETURNS TABLE(payload JSONB)
            LANGUAGE sql
            SECURITY DEFINER
            SET search_path = public
            AS $$
                SELECT payload FROM analysis_runs
            $$
            """,
        ),
    ),
)
