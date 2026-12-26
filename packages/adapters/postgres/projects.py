"""Tenant-scoped SQLAlchemy implementation of ProjectRepositoryPort."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from packages.adapters.postgres.engine import translate_db_errors
from packages.adapters.postgres.mappers import to_asset, to_project
from packages.adapters.postgres.models import ProjectModel, SourceAssetModel
from packages.core.domain import Project, SourceAsset


class PostgresProjectRepository:
    """Every query filters by ``workspace_id`` (AGENTS.md law 6)."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @translate_db_errors
    def create(self, project: Project) -> Project:
        with self._session_factory() as session:
            session.add(
                ProjectModel(
                    id=project.id,
                    workspace_id=project.workspace_id,
                    title=project.title,
                    description=project.description,
                    rights_attested=project.rights_attested,
                    rights_attestation_version=project.rights_attestation_version,
                    character_notes=project.character_notes,
                    style_notes=project.style_notes,
                    created_at=project.created_at,
                )
            )
            session.commit()
            return project

    @translate_db_errors
    def get(self, *, workspace_id: str, project_id: str) -> Project | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(ProjectModel).where(
                    ProjectModel.workspace_id == workspace_id,
                    ProjectModel.id == project_id,
                )
            )
            return to_project(row) if row is not None else None

    @translate_db_errors
    def save_asset(self, asset: SourceAsset) -> SourceAsset:
        with self._session_factory() as session:
            session.add(
                SourceAssetModel(
                    id=asset.id,
                    workspace_id=asset.workspace_id,
                    project_id=asset.project_id,
                    object_key=asset.object_key,
                    content_type=asset.content_type,
                    size_bytes=asset.size_bytes,
                    sha256=asset.sha256,
                    created_at=asset.created_at,
                )
            )
            session.commit()
            return asset

    @translate_db_errors
    def get_latest_asset(self, *, workspace_id: str, project_id: str) -> SourceAsset | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(SourceAssetModel)
                .where(
                    SourceAssetModel.workspace_id == workspace_id,
                    SourceAssetModel.project_id == project_id,
                )
                .order_by(SourceAssetModel.created_at.desc())
                .limit(1)
            )
            return to_asset(row) if row is not None else None
