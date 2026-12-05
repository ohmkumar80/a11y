import asyncio

from a11y_core.models import Base
from a11y_core.settings import get_settings
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context

target_metadata = Base.metadata

# Tables the Projects feature (migrations 0028 to 0036) reads and writes with SQL, so they have no ORM class. Alembic would
# otherwise report them as tables to drop. The foreign keys that point at them from tables that do have a class are skipped
# for the same reason. A column change on any of them still needs a migration; there is just no model to compare against.
_SQL_ONLY_TABLES = {
    "projects",
    "project_members",
    "project_pages",
    "discovery_runs",
    "scan_job_pages",
    "project_issues",
    "project_issue_pages",
    "project_issue_events",
    "project_share_links",
    "project_schedules",
    "project_logins",
}
_SQL_ONLY_FKS = {
    "documents_project_id_fkey",
    "reports_project_id_fkey",
    "vpat_reports_project_id_fkey",
    "scan_jobs_project_id_fkey",
    "scan_jobs_schedule_id_fkey",
}


def _include_object(obj, name, type_, reflected, compare_to) -> bool:
    if type_ == "table":
        return name not in _SQL_ONLY_TABLES
    if type_ in ("index", "unique_constraint", "foreign_key_constraint", "column"):
        table = getattr(obj, "table", None)
        if table is not None and table.name in _SQL_ONLY_TABLES:
            return False
    if type_ == "foreign_key_constraint" and name in _SQL_ONLY_FKS:
        return False
    return True


def _do_run(connection) -> None:
    context.configure(
        connection=connection, target_metadata=target_metadata, include_object=_include_object
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run() -> None:
    # Migrations run as the table owner, never as the app role.
    engine = create_async_engine(get_settings().owner_database_url)
    async with engine.connect() as conn:
        await conn.run_sync(_do_run)
    await engine.dispose()


asyncio.run(_run())
