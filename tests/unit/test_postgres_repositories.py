from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import sessionmaker

from apps.api.config import Settings
from apps.api.dependencies import build_container
from packages.adapters.postgres import (
    Base,
    PostgresJobRepository,
    PostgresProjectRepository,
    create_db_engine,
)
from packages.adapters.postgres.models import StageRunModel
from packages.core.domain import (
    Job,
    JobState,
    Project,
    SourceAsset,
    StageName,
    StageRun,
    utc_now,
)
from packages.core.errors import PersistenceError


def _make_repos(tmp_path: Path) -> tuple[PostgresProjectRepository, PostgresJobRepository]:
    db_url = f"sqlite+pysqlite:///{tmp_path / 'comixlab_test.db'}"
    engine = create_db_engine(db_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return PostgresProjectRepository(factory), PostgresJobRepository(factory)


def test_project_repository_crud_and_tenant_isolation(tmp_path: Path) -> None:
    projects, _ = _make_repos(tmp_path)
    project = Project(
        id="prj_001",
        workspace_id="ws_alpha",
        title="Episode 1",
        description="First test comic",
        rights_attested=True,
        rights_attestation_version="v1",
    )
    projects.create(project)

    loaded = projects.get(workspace_id="ws_alpha", project_id="prj_001")
    assert loaded is not None
    assert loaded.title == "Episode 1"
    assert loaded.rights_attested is True

    # Cross-tenant access MUST return None
    assert projects.get(workspace_id="ws_beta", project_id="prj_001") is None

    asset = SourceAsset(
        id="src_001",
        workspace_id="ws_alpha",
        project_id="prj_001",
        object_key="ws_alpha/prj_001/source/clip.mp4",
        content_type="video/mp4",
        size_bytes=1024,
    )
    saved = projects.save_asset(asset)
    assert saved.id == "src_001"


def test_job_repository_idempotency_stage_updates_and_tenant_isolation(tmp_path: Path) -> None:
    projects, jobs = _make_repos(tmp_path)
    projects.create(
        Project(
            id="prj_002",
            workspace_id="ws_alpha",
            title="Episode 2",
            rights_attested=True,
            rights_attestation_version="v1",
        )
    )
    job = Job(
        id="job_001",
        workspace_id="ws_alpha",
        project_id="prj_002",
        idempotency_key="idem_key_1",
        state=JobState.QUEUED,
        stages=[
            StageRun(stage=StageName.VALIDATE),
            StageRun(stage=StageName.NORMALIZE),
        ],
    )
    jobs.create(job)

    by_key = jobs.get_by_idempotency_key(
        workspace_id="ws_alpha",
        project_id="prj_002",
        idempotency_key="idem_key_1",
    )
    assert by_key is not None
    assert by_key.id == "job_001"
    assert [s.stage for s in by_key.stages] == [StageName.VALIDATE, StageName.NORMALIZE]

    # Cross-tenant isolation
    assert jobs.get(workspace_id="ws_beta", job_id="job_001") is None
    assert (
        jobs.get_by_idempotency_key(
            workspace_id="ws_beta",
            project_id="prj_002",
            idempotency_key="idem_key_1",
        )
        is None
    )

    # Persist stage progression via save()
    job.state = JobState.RUNNING
    job.stages[0].status = JobState.SUCCEEDED
    job.stages[0].attempt = 1
    job.stages[0].output_key = "ws_alpha/prj_002/validate.json"
    jobs.save(job)

    reloaded = jobs.get(workspace_id="ws_alpha", job_id="job_001")
    assert reloaded is not None
    assert reloaded.state == JobState.RUNNING
    assert reloaded.stages[0].status == JobState.SUCCEEDED
    assert reloaded.stages[0].output_key == "ws_alpha/prj_002/validate.json"


def test_alembic_upgrade_and_downgrade_roundtrip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("COMIXLAB_DATABASE_URL", raising=False)
    db_url = f"sqlite+pysqlite:///{tmp_path / 'alembic_test.db'}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_build_container_wires_postgres_repositories(tmp_path: Path) -> None:
    db_url = f"sqlite+pysqlite:///{tmp_path / 'di_test.db'}"
    container = build_container(
        Settings(env="test", repository_backend="postgres", database_url=db_url)
    )
    assert isinstance(container.projects, PostgresProjectRepository)
    assert isinstance(container.jobs, PostgresJobRepository)

    with pytest.raises(ValueError, match="COMIXLAB_DATABASE_URL"):
        build_container(Settings(env="test", repository_backend="postgres", database_url=""))


def test_create_db_engine_normalizes_bare_postgresql_scheme() -> None:
    engine = create_db_engine("postgresql://user:pass@localhost:5432/comixlab")
    assert engine.url.drivername == "postgresql+psycopg"
    engine.dispose()


def test_job_create_recovers_concurrent_idempotency_conflict(tmp_path: Path) -> None:
    projects, jobs = _make_repos(tmp_path)
    projects.create(
        Project(
            id="prj_race",
            workspace_id="ws_alpha",
            title="Race Test",
            rights_attested=True,
            rights_attestation_version="v1",
        )
    )
    first = jobs.create(
        Job(
            id="job_winner",
            workspace_id="ws_alpha",
            project_id="prj_race",
            idempotency_key="same_key",
        )
    )
    second = jobs.create(
        Job(
            id="job_loser",
            workspace_id="ws_alpha",
            project_id="prj_race",
            idempotency_key="same_key",
        )
    )
    assert second.id == first.id == "job_winner"


def test_repository_translates_sqlalchemy_errors_to_persistence_error(tmp_path: Path) -> None:
    db_url = f"sqlite+pysqlite:///{tmp_path / 'empty.db'}"
    engine = create_db_engine(db_url)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    projects = PostgresProjectRepository(factory)
    with pytest.raises(PersistenceError):
        projects.get(workspace_id="ws_alpha", project_id="prj_missing")


def test_job_save_updates_stages_in_place_and_never_drops_rows(tmp_path: Path) -> None:
    projects, jobs = _make_repos(tmp_path)
    projects.create(
        Project(
            id="prj_003",
            workspace_id="ws_alpha",
            title="Episode 3",
            rights_attested=True,
            rights_attestation_version="v1",
        )
    )
    job = Job(
        id="job_002",
        workspace_id="ws_alpha",
        project_id="prj_003",
        idempotency_key="idem_key_2",
        state=JobState.QUEUED,
        stages=[StageRun(stage=StageName.VALIDATE), StageRun(stage=StageName.NORMALIZE)],
    )
    jobs.create(job)

    def stage_row_ids() -> list[int]:
        with jobs._session_factory() as session:
            rows = session.query(StageRunModel).order_by(StageRunModel.position).all()
            return [row.id for row in rows]

    ids_before = stage_row_ids()
    job.stages[0].attempt = 2
    jobs.save(job)
    assert stage_row_ids() == ids_before  # updated in place, no delete/insert churn

    job.stages = job.stages[:1]
    jobs.save(job)
    reloaded = jobs.get(workspace_id="ws_alpha", job_id="job_002")
    assert reloaded is not None
    assert [s.stage for s in reloaded.stages] == [StageName.VALIDATE, StageName.NORMALIZE]
    assert reloaded.stages[0].attempt == 2
    assert stage_row_ids() == ids_before  # stale copy cannot delete checkpointed rows


def test_alembic_requires_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COMIXLAB_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="COMIXLAB_DATABASE_URL"):
        command.upgrade(Config("alembic.ini"), "head")


def test_job_save_is_monotonic_for_stale_writers(tmp_path: Path) -> None:
    projects, jobs = _make_repos(tmp_path)
    projects.create(
        Project(
            id="prj_m",
            workspace_id="ws_alpha",
            title="M",
            rights_attested=True,
            rights_attestation_version="v1",
        )
    )

    def _job(state: JobState, status: JobState) -> Job:
        return Job(
            id="job_m",
            workspace_id="ws_alpha",
            project_id="prj_m",
            idempotency_key="k",
            state=state,
            stages=[StageRun(stage=StageName.VALIDATE, status=status)],
        )

    jobs.create(_job(JobState.QUEUED, JobState.QUEUED))
    jobs.save(_job(JobState.RUNNING, JobState.SUCCEEDED))
    # Stale copy tries to regress the stage and the job.
    jobs.save(_job(JobState.RUNNING, JobState.RUNNING))
    saved = jobs.get(workspace_id="ws_alpha", job_id="job_m")
    assert saved is not None and saved.stages[0].status == JobState.SUCCEEDED

    jobs.save(_job(JobState.CANCELLED, JobState.SUCCEEDED))
    jobs.save(_job(JobState.RUNNING, JobState.SUCCEEDED))
    saved = jobs.get(workspace_id="ws_alpha", job_id="job_m")
    assert saved is not None and saved.state == JobState.CANCELLED


def test_job_save_succeeded_is_terminal_and_keeps_later_stage_rows(tmp_path: Path) -> None:
    projects, jobs = _make_repos(tmp_path)
    projects.create(
        Project(
            id="prj_t",
            workspace_id="ws_alpha",
            title="T",
            rights_attested=True,
            rights_attestation_version="v1",
        )
    )
    full = Job(
        id="job_t",
        workspace_id="ws_alpha",
        project_id="prj_t",
        idempotency_key="k",
        state=JobState.QUEUED,
        stages=[StageRun(stage=StageName.VALIDATE)],
    )
    jobs.create(full)
    full.stages.append(StageRun(stage=StageName.TRANSCRIBE, status=JobState.SUCCEEDED))
    full.state = JobState.SUCCEEDED
    jobs.save(full)
    stale = Job(
        id="job_t",
        workspace_id="ws_alpha",
        project_id="prj_t",
        idempotency_key="k",
        state=JobState.RUNNING,
        stages=[StageRun(stage=StageName.VALIDATE, status=JobState.RUNNING)],
    )
    jobs.save(stale)
    saved = jobs.get(workspace_id="ws_alpha", job_id="job_t")
    assert saved is not None and saved.state == JobState.SUCCEEDED
    assert {s.stage for s in saved.stages} == {StageName.VALIDATE, StageName.TRANSCRIBE}


def test_transition_waiting_stage_contract_and_waiting_guard(tmp_path: Path) -> None:
    projects, jobs = _make_repos(tmp_path)
    projects.create(
        Project(
            id="prj_w",
            workspace_id="ws_alpha",
            title="W",
            rights_attested=True,
            rights_attestation_version="v1",
        )
    )
    job = Job(
        id="job_w",
        workspace_id="ws_alpha",
        project_id="prj_w",
        idempotency_key="k_w",
        state=JobState.WAITING_FOR_USER,
        stages=[
            StageRun(
                stage=StageName.IDENTIFY_SPEAKERS,
                status=JobState.WAITING_FOR_USER,
                attempt=1,
                output_key="ws_alpha/prj_w/speakers/job_w/speakers.aaa.v1.json",
            )
        ],
    )
    jobs.create(job)

    # Stale RUNNING save must not regress WAITING_FOR_USER.
    stale = Job(
        id="job_w",
        workspace_id="ws_alpha",
        project_id="prj_w",
        idempotency_key="k_w",
        state=JobState.RUNNING,
        stages=[
            StageRun(
                stage=StageName.IDENTIFY_SPEAKERS,
                status=JobState.RUNNING,
                attempt=1,
                output_key="ws_alpha/prj_w/speakers/job_w/speakers.stale.v1.json",
            )
        ],
    )
    jobs.save(stale)
    preserved = jobs.get(workspace_id="ws_alpha", job_id="job_w")
    assert preserved is not None
    assert preserved.state == JobState.WAITING_FOR_USER
    assert preserved.stages[0].status == JobState.WAITING_FOR_USER
    assert preserved.stages[0].output_key == "ws_alpha/prj_w/speakers/job_w/speakers.aaa.v1.json"

    # A duplicate delivery that exhausts retries (stale FAILED snapshot) must not strand the review.
    failed = Job(
        id="job_w",
        workspace_id="ws_alpha",
        project_id="prj_w",
        idempotency_key="k_w",
        state=JobState.FAILED,
        stages=[
            StageRun(
                stage=StageName.IDENTIFY_SPEAKERS,
                status=JobState.FAILED,
                attempt=3,
                error_code="stage_failed",
            )
        ],
    )
    jobs.save(failed)
    still_waiting = jobs.get(workspace_id="ws_alpha", job_id="job_w")
    assert still_waiting is not None
    assert still_waiting.state == JobState.WAITING_FOR_USER
    assert still_waiting.stages[0].status == JobState.WAITING_FOR_USER
    assert still_waiting.stages[0].error_code is None

    # Wrong workspace or missing stage returns None.
    assert (
        jobs.transition_waiting_stage(
            workspace_id="ws_other",
            job_id="job_w",
            stage=StageName.IDENTIFY_SPEAKERS,
            new_stage_status=JobState.SUCCEEDED,
            new_job_state=JobState.SUCCEEDED,
        )
        is None
    )
    assert (
        jobs.transition_waiting_stage(
            workspace_id="ws_alpha",
            job_id="job_w",
            stage=StageName.BUILD_STORY,
            new_stage_status=JobState.SUCCEEDED,
            new_job_state=JobState.SUCCEEDED,
        )
        is None
    )

    # First valid transition succeeds and updates output_key atomically.
    confirmed_key = "ws_alpha/prj_w/speakers/job_w/speakers.confirmed.111.v1.json"
    won = jobs.transition_waiting_stage(
        workspace_id="ws_alpha",
        job_id="job_w",
        stage=StageName.IDENTIFY_SPEAKERS,
        new_stage_status=JobState.SUCCEEDED,
        new_job_state=JobState.SUCCEEDED,
        new_output_key=confirmed_key,
    )
    assert won is not None
    assert won.state == JobState.SUCCEEDED
    assert won.stages[0].output_key == confirmed_key
    assert won.stages[0].status == JobState.SUCCEEDED
    persisted = jobs.get(workspace_id="ws_alpha", job_id="job_w")
    assert persisted is not None
    assert persisted.state == JobState.SUCCEEDED
    assert persisted.stages[0].status == JobState.SUCCEEDED
    assert persisted.stages[0].output_key == confirmed_key

    # Second confirmation returns None.
    assert (
        jobs.transition_waiting_stage(
            workspace_id="ws_alpha",
            job_id="job_w",
            stage=StageName.IDENTIFY_SPEAKERS,
            new_stage_status=JobState.SUCCEEDED,
            new_job_state=JobState.SUCCEEDED,
            new_output_key="ws_alpha/prj_w/speakers/job_w/speakers.confirmed.222.v1.json",
        )
        is None
    )


def test_job_save_keeps_the_first_recorded_stage_output(tmp_path: Path) -> None:
    projects, jobs = _make_repos(tmp_path)
    projects.create(
        Project(
            id="prj_o",
            workspace_id="ws_alpha",
            title="O",
            rights_attested=True,
            rights_attestation_version="v1",
        )
    )

    def _job(output_key: str | None, status: JobState) -> Job:
        return Job(
            id="job_o",
            workspace_id="ws_alpha",
            project_id="prj_o",
            idempotency_key="k",
            state=JobState.RUNNING,
            stages=[StageRun(stage=StageName.BUILD_STORY, status=status, output_key=output_key)],
        )

    jobs.create(_job(None, JobState.QUEUED))
    jobs.save(_job("ws/first.v1.json", JobState.RUNNING))
    jobs.save(_job(None, JobState.FAILED))  # stale writer must not erase the checkpoint
    jobs.save(_job("ws/second.v1.json", JobState.RUNNING))  # duplicate must not replace it
    saved = jobs.get(workspace_id="ws_alpha", job_id="job_o")
    assert saved is not None and saved.stages[0].output_key == "ws/first.v1.json"


def test_job_save_clears_completed_at_for_a_retried_attempt(tmp_path: Path) -> None:
    projects, jobs = _make_repos(tmp_path)
    projects.create(
        Project(
            id="prj_t",
            workspace_id="ws_alpha",
            title="T",
            rights_attested=True,
            rights_attestation_version="v1",
        )
    )
    ended = utc_now()

    def _job(attempt: int, completed_at: datetime | None, status: JobState) -> Job:
        return Job(
            id="job_t",
            workspace_id="ws_alpha",
            project_id="prj_t",
            idempotency_key="k",
            state=JobState.RUNNING,
            stages=[
                StageRun(
                    stage=StageName.STYLIZE,
                    status=status,
                    attempt=attempt,
                    started_at=ended,
                    completed_at=completed_at,
                )
            ],
        )

    jobs.create(_job(0, None, JobState.QUEUED))
    jobs.save(_job(1, ended, JobState.FAILED))
    jobs.save(_job(2, None, JobState.RUNNING))  # the retry clears the failed attempt's end time
    retried = jobs.get(workspace_id="ws_alpha", job_id="job_t")
    assert retried is not None and retried.stages[0].completed_at is None
    jobs.save(_job(1, ended, JobState.FAILED))  # a stale writer from attempt 1 must not restore it
    stale = jobs.get(workspace_id="ws_alpha", job_id="job_t")
    assert stale is not None and stale.stages[0].completed_at is None


@pytest.mark.parametrize("terminal", [JobState.SUCCEEDED, JobState.WAITING_FOR_USER])
def test_runner_end_time_is_persisted_for_succeeded_and_waiting_stages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, terminal: JobState
) -> None:
    from apps.worker.runner import StageRunner
    from packages.adapters.in_memory import InMemoryStorageAdapter, InMemoryWorkflowAdapter
    from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
    from packages.core.domain import StageMessage

    projects, jobs = _make_repos(tmp_path)
    projects.create(
        Project(
            id="prj_e",
            workspace_id="ws_alpha",
            title="E",
            rights_attested=True,
            rights_attestation_version="v1",
        )
    )
    jobs.create(
        Job(
            id="job_e",
            workspace_id="ws_alpha",
            project_id="prj_e",
            idempotency_key="k",
            state=JobState.QUEUED,
            stages=[StageRun(stage=StageName.NORMALIZE)],
        )
    )
    runner = StageRunner(
        jobs=jobs,
        workflow=InMemoryWorkflowAdapter(),
        storage=InMemoryStorageAdapter(),
        media=FFmpegMediaAdapter(),
    )

    def _handler(job: Job, stage_run: StageRun, _message: StageMessage) -> None:
        stage_run.status = terminal  # the handler persists its terminal status first
        jobs.save(job)

    monkeypatch.setattr(runner._handlers, "execute", _handler)
    runner.handle(
        StageMessage("job_e", "ws_alpha", "prj_e", StageName.NORMALIZE, "job_e:normalize", {}),
        final_attempt=False,
    )
    saved = jobs.get(workspace_id="ws_alpha", job_id="job_e")
    assert saved is not None
    stage = saved.stages[0]
    assert stage.status == terminal
    assert stage.started_at is not None and stage.completed_at is not None
