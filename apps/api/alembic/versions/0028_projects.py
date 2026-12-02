"""Projects: a site with its defaults, its people and its audits (ADR 0030, PROJECT_PLAN 3.25 slice A).

Revision ID: 0028
Revises: 0027

Additive: two new tables, one nullable column on scan_jobs, and a data step that groups existing audits into projects.

Row-level security
------------------
* ``projects`` has the organisation rule AND a visibility rule: organisation-wide, or the person is an organisation
  administrator, or the person is named in ``projects.member_ids``.
* ``member_ids`` repeats the user ids of ``project_members`` on purpose. A policy on ``projects`` that looked into
  ``project_members`` (whose own policy looks back at ``projects``) would be a loop that Postgres refuses. The API keeps both in
  step in one transaction and a test checks they agree.
* ``project_members`` rows are visible exactly when their project is (the subquery is itself filtered by the policy above).
* Only an organisation administrator can insert a project. Nobody deletes one: it is archived.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)

# Grouping of what exists (decision 33). Written as a function so the migration test can run it on seeded data.
# A site (organisation + host without "www.") becomes a project when it has two or more audits or any crawl; sites with a single
# one-page audit go to an organisation-wide "Quick checks" project. Nothing is deleted.
SCHEME_RE = "'^([A-Za-z][A-Za-z0-9+.-]*)://'"
HOSTPORT_RE = "'^[A-Za-z][A-Za-z0-9+.-]*://(?:[^/?#@]*@)?([^/?#]+)'"


def group_existing_audits(conn, only_orgs: list | None = None) -> None:
    """Group audits that belong to no project yet. ``conn`` must be allowed past row-level security (the owner role after
    ``NO FORCE``, see ``upgrade``). ``only_orgs`` limits it to some organisations (the test uses it)."""
    scope = "AND organization_id = ANY(CAST(:orgs AS uuid[]))" if only_orgs else ""
    params = {"orgs": only_orgs} if only_orgs else {}

    def run(sql: str) -> None:
        conn.execute(sa.text(sql), params)

    # One row per audit that has no project: the host (lower case, no port), the host without "www." (the grouping key) and
    # the site address as scheme plus host and port.
    run(f"""
        CREATE TEMP TABLE _sites ON COMMIT DROP AS
        SELECT id, organization_id, created_by, mode, created_at,
               lower(substring(hp from '^([^:]+)')) AS host,
               regexp_replace(lower(substring(hp from '^([^:]+)')), '^www[.]', '') AS host_key,
               lower(scheme) || '://' || lower(hp) AS base_url
        FROM (SELECT id, organization_id, created_by, mode, created_at,
                     substring(start_url from {SCHEME_RE}) AS scheme,
                     substring(start_url from {HOSTPORT_RE}) AS hp
              FROM scan_jobs WHERE project_id IS NULL {scope}) x
        """)
    run("""
        CREATE TEMP TABLE _new_projects ON COMMIT DROP AS
        SELECT gen_random_uuid() AS id, organization_id, host_key,
               (array_agg(host ORDER BY created_at))[1] AS host,
               (array_agg(base_url ORDER BY created_at))[1] AS base_url,
               (array_agg(created_by ORDER BY created_at) FILTER (WHERE created_by IS NOT NULL))[1] AS created_by
        FROM _sites WHERE host_key IS NOT NULL AND host_key <> ''
        GROUP BY organization_id, host_key
        HAVING count(*) >= 2 OR bool_or(mode = 'crawl')
        """)
    # The slug is the host with anything but letters and digits turned into dashes; a rare clash (or the reserved name) gets a number.
    run("""
        INSERT INTO projects (id, organization_id, name, slug, base_url, host, created_by)
        SELECT id, organization_id, host_key,
               CASE WHEN n > 1 OR clean = 'quick-checks' THEN clean || '-' || greatest(n, 2) ELSE clean END,
               base_url, host, created_by
        FROM (SELECT *, regexp_replace(host_key, '[^a-z0-9]+', '-', 'g') AS clean,
                     row_number() OVER (PARTITION BY organization_id, regexp_replace(host_key, '[^a-z0-9]+', '-', 'g')
                                        ORDER BY host_key) AS n
              FROM _new_projects) q
        """)
    run("""
        UPDATE scan_jobs j SET project_id = np.id
        FROM _sites s JOIN _new_projects np ON np.organization_id = s.organization_id AND np.host_key = s.host_key
        WHERE j.id = s.id
        """)
    run("""
        INSERT INTO projects (id, organization_id, name, slug)
        SELECT gen_random_uuid(), s.organization_id, 'Quick checks', 'quick-checks'
        FROM _sites s
        WHERE NOT EXISTS (SELECT 1 FROM _new_projects np
                          WHERE np.organization_id = s.organization_id AND np.host_key = s.host_key)
        GROUP BY s.organization_id
        ON CONFLICT (organization_id, slug) DO NOTHING
        """)
    run("""
        UPDATE scan_jobs j SET project_id = q.id
        FROM _sites s JOIN projects q ON q.organization_id = s.organization_id AND q.slug = 'quick-checks'
        WHERE j.id = s.id AND j.project_id IS NULL
        """)


def upgrade() -> None:
    op.execute(
        "CREATE FUNCTION app_user_id() RETURNS uuid LANGUAGE sql STABLE AS "
        "$$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$"
    )
    op.execute(
        "CREATE FUNCTION app_is_org_admin() RETURNS boolean LANGUAGE sql STABLE AS "
        "$$ SELECT COALESCE(current_setting('app.org_admin', true) = 'true', false) $$"
    )
    op.create_table(
        "projects",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("slug", sa.String(140), nullable=False),
        sa.Column("type", sa.String(12), server_default="website", nullable=False),
        # The site. Empty only for the "Quick checks" project that the migration creates.
        sa.Column("base_url", sa.Text),
        sa.Column("host", sa.String(253)),
        sa.Column("standards", pg.ARRAY(sa.String), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "crawl_settings", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("product_info", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("branding", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("logo", sa.LargeBinary),
        sa.Column("logo_mime", sa.String(20)),
        sa.Column("visibility", sa.String(12), server_default="organisation", nullable=False),
        # Repeats project_members.user_id so the visibility rule needs no lookup into another policy (see the note above).
        sa.Column(
            "member_ids",
            pg.ARRAY(pg.UUID(as_uuid=True)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("archived_at", TS),
        sa.Column("created_by", pg.UUID(as_uuid=True)),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("type IN ('website')", name="ck_project_type"),
        sa.CheckConstraint(
            "visibility IN ('organisation', 'members')", name="ck_project_visibility"
        ),
        sa.UniqueConstraint("organization_id", "slug", name="uq_project_slug"),
    )
    op.create_index("ix_projects_organization_id", "projects", ["organization_id"])
    op.create_table(
        "project_members",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("added_by", pg.UUID(as_uuid=True)),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "role IN ('manager', 'contributor', 'viewer')", name="ck_project_member_role"
        ),
        sa.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    )
    op.create_index("ix_project_members_organization_id", "project_members", ["organization_id"])
    op.create_index("ix_project_members_user", "project_members", ["user_id"])
    op.add_column(
        "scan_jobs",
        sa.Column(
            "project_id", pg.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="SET NULL")
        ),
    )
    op.create_index("ix_scan_jobs_project", "scan_jobs", ["project_id", "created_at"])

    for t in ("projects", "project_members"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    visible = (
        "organization_id = app_org_id() AND (visibility = 'organisation' OR app_is_org_admin() "
        "OR app_user_id() = ANY(member_ids))"
    )
    op.execute(f"CREATE POLICY project_select ON projects FOR SELECT USING ({visible})")
    op.execute(
        "CREATE POLICY project_insert ON projects FOR INSERT "
        "WITH CHECK (organization_id = app_org_id() AND app_is_org_admin())"
    )
    op.execute(
        f"CREATE POLICY project_update ON projects FOR UPDATE USING ({visible}) "
        "WITH CHECK (organization_id = app_org_id())"
    )
    # No DELETE policy: a project is archived, never removed, and the app role is not granted DELETE either.
    op.execute("REVOKE DELETE ON projects FROM a11y_app")
    in_org_and_visible = "organization_id = app_org_id() AND EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id)"
    op.execute(
        f"CREATE POLICY member_select ON project_members FOR SELECT USING ({in_org_and_visible})"
    )
    op.execute(
        "CREATE POLICY member_insert ON project_members FOR INSERT "
        "WITH CHECK (organization_id = app_org_id() AND EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id))"
    )
    op.execute(
        f"CREATE POLICY member_update ON project_members FOR UPDATE USING ({in_org_and_visible}) "
        "WITH CHECK (organization_id = app_org_id())"
    )
    op.execute(
        f"CREATE POLICY member_delete ON project_members FOR DELETE USING ({in_org_and_visible})"
    )

    # Group what exists. The owner is bound by FORCE, so it is lifted for these tables for the length of this transaction only
    # (the app role is never affected, it is not the owner). Product is in development: no undo and no admin button.
    conn = op.get_bind()
    tables = ("organizations", "users", "scan_jobs", "projects")
    for t in tables:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    group_existing_audits(conn)
    for t in tables:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_index("ix_scan_jobs_project", table_name="scan_jobs")
    op.drop_column("scan_jobs", "project_id")
    op.drop_table("project_members")
    op.drop_table("projects")
    op.execute("DROP FUNCTION app_is_org_admin()")
    op.execute("DROP FUNCTION app_user_id()")
