from __future__ import annotations

import os
import threading

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from packages.adapters.postgres import (
    PostgresExportRepository,
    PostgresJobRepository,
    PostgresProjectRepository,
    create_db_engine,
)
from packages.adapters.postgres.models import SourceAssetModel
from packages.core.domain import (
    ExportRecord,
    ExportStatus,
    Job,
    JobState,
    Project,
    SourceAsset,
    StageName,
    StageRun,
)

TEST_DB_URL = os.getenv("COMIXLAB_TEST_DATABASE_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not TEST_DB_URL,
    reason="COMIXLAB_TEST_DATABASE_URL not set; skipping PostgreSQL integration tests",
)


def _psycopg_url(db_url: str) -> str:
    """Normalize postgres:// and postgresql:// URLs to the psycopg3 SQLAlchemy driver."""
    for scheme in ("postgres://", "postgresql://"):
        if db_url.startswith(scheme):
            return "postgresql+psycopg://" + db_url.removeprefix(scheme)
    return db_url


def _alembic_config(db_url: str) -> Config:
    db_name = make_url(db_url).database or ""
    if not db_name.endswith("_test"):
        pytest.fail(
            "COMIXLAB_TEST_DATABASE_URL must target a database ending in '_test'; "
            f"refusing destructive Alembic reset on {db_name!r}"
        )
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", _psycopg_url(db_url).replace("%", "%%"))
    return cfg


def _verify_export_dedup(exports: PostgresExportRepository, job: Job) -> None:
    """Concurrent claims of identical inputs must yield one live export (partial index)."""

    def _record(export_id: str) -> ExportRecord:
        return ExportRecord(
            export_id=export_id,
            workspace_id=job.workspace_id,
            project_id=job.project_id,
            job_id=job.id,
            publication_key="publication.v1.json",
            target="screen",
            formats=("pdf",),
        )

    records = [_record(f"exp_00000000000{i}") for i in range(4)]
    winners: list[str] = []
    threads = [
        threading.Thread(target=lambda r=r: winners.append(exports.claim(r).export_id))
        for r in records
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(winners) == 4 and len(set(winners)) == 1

    winner = next(r for r in records if r.export_id == winners[0])
    assert exports.save(winner.transition(ExportStatus.FAILED, error_code="ExportStale"))
    retry = _record("exp_00000000000f")
    assert exports.claim(retry).export_id == retry.export_id
    # Reviving the expired one would break the partial unique index: refused, not raised.
    assert not exports.save(winner.transition(ExportStatus.RUNNING))


def test_postgres_migrations_and_repository_roundtrip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("COMIXLAB_DATABASE_URL", raising=False)
    cfg = _alembic_config(TEST_DB_URL)

    # Start clean, upgrade to head, verify tables exist in PostgreSQL
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    engine = create_db_engine(_psycopg_url(TEST_DB_URL))
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"projects", "source_assets", "jobs", "stage_runs"}.issubset(tables)

        factory = sessionmaker(bind=engine, expire_on_commit=False)
        projects = PostgresProjectRepository(factory)
        jobs = PostgresJobRepository(factory)

        # Create project & verify tenant isolation
        project = Project(
            id="prj_pg_001",
            workspace_id="ws_pg_alpha",
            title="Postgres Integration Episode",
            description="Verified against real PostgreSQL 16",
            rights_attested=True,
            rights_attestation_version="v1-" + ("x" * 80),
        )
        projects.create(project)

        loaded = projects.get(workspace_id="ws_pg_alpha", project_id="prj_pg_001")
        assert loaded is not None
        assert loaded.title == "Postgres Integration Episode"
        assert projects.get(workspace_id="ws_pg_beta", project_id="prj_pg_001") is None

        # Verify long (>512 char) object_key persists cleanly in Text column
        long_key = f"ws_pg_alpha/prj_pg_001/source/{'a' * 520}.mp4"
        asset = SourceAsset(
            id="src_pg_001",
            workspace_id="ws_pg_alpha",
            project_id="prj_pg_001",
            object_key=long_key,
            content_type="video/mp4",
            size_bytes=2048,
        )
        projects.save_asset(asset)
        with factory() as session:
            reloaded_asset = session.get(SourceAssetModel, asset.id)
        assert reloaded_asset is not None
        assert reloaded_asset.object_key == long_key

        # Verify concurrent idempotency conflict recovery & stage updates
        job = Job(
            id="job_pg_winner",
            workspace_id="ws_pg_alpha",
            project_id="prj_pg_001",
            idempotency_key="idem-" + ("k" * 140),
            state=JobState.QUEUED,
            stages=[
                StageRun(stage=StageName.VALIDATE),
                StageRun(stage=StageName.NORMALIZE),
            ],
        )
        created = jobs.create(job)
        duplicate = jobs.create(
            Job(
                id="job_pg_loser",
                workspace_id="ws_pg_alpha",
                project_id="prj_pg_001",
                idempotency_key=job.idempotency_key,
                state=JobState.QUEUED,
            )
        )
        assert duplicate.id == created.id == "job_pg_winner"

        created.state = JobState.RUNNING
        created.stages[0].status = JobState.SUCCEEDED
        created.stages[0].attempt = 1
        created.stages[0].output_key = long_key
        jobs.save(created)

        reloaded = jobs.get(workspace_id="ws_pg_alpha", job_id="job_pg_winner")
        assert reloaded is not None
        assert reloaded.state == JobState.RUNNING
        assert reloaded.stages[0].status == JobState.SUCCEEDED
        assert reloaded.stages[0].output_key == long_key

        # Verify concurrent transition_waiting_stage single-winner lock in PostgreSQL
        wait_job = jobs.create(
            Job(
                id="job_pg_wait",
                workspace_id="ws_pg_alpha",
                project_id="prj_pg_001",
                idempotency_key="idem-pg-wait",
                state=JobState.WAITING_FOR_USER,
                stages=[
                    StageRun(
                        stage=StageName.IDENTIFY_SPEAKERS,
                        status=JobState.WAITING_FOR_USER,
                        attempt=1,
                        output_key="ws_pg_alpha/prj_pg_001/speakers/job_pg_wait/s.v1.json",
                    )
                ],
            )
        )
        # Hold the row lock in an open transaction; the confirm call must BLOCK on it
        # (proves transition_waiting_stage uses SELECT ... FOR UPDATE), then exactly one
        # of two sequential confirmations wins.
        blocked_result: list[Job | None] = []

        def _confirm(idx: int) -> None:
            blocked_result.append(
                jobs.transition_waiting_stage(
                    workspace_id="ws_pg_alpha",
                    job_id=wait_job.id,
                    stage=StageName.IDENTIFY_SPEAKERS,
                    new_stage_status=JobState.SUCCEEDED,
                    new_job_state=JobState.SUCCEEDED,
                    new_output_key=f"ws_pg_alpha/prj_pg_001/speakers/job_pg_wait/c.{idx}.v1.json",
                )
            )

        with engine.connect() as lock_conn:
            lock_conn.execute(
                text("SELECT id FROM jobs WHERE id = :id FOR UPDATE"), {"id": wait_job.id}
            )
            t1 = threading.Thread(target=_confirm, args=(1,))
            t1.start()
            t1.join(timeout=1.0)
            assert t1.is_alive(), "transition did not block on the row lock"
            lock_conn.rollback()
        t1.join(timeout=10)
        assert not t1.is_alive()
        t2 = threading.Thread(target=_confirm, args=(2,))
        t2.start()
        t2.join(timeout=10)
        assert len(blocked_result) == 2
        assert sum(1 for o in blocked_result if o is not None) == 1
        assert blocked_result.count(None) == 1

        _verify_export_dedup(PostgresExportRepository(factory), created)

        # Verify DB connectivity & clean downgrade/upgrade cycle
        with engine.connect() as conn:
            assert conn.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()

    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
