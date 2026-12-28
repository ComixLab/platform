"""HTTP route modules; each exposes one APIRouter included by ``apps.api.main``."""

from apps.api.routers.exports import exports_router
from apps.api.routers.health import health_router
from apps.api.routers.jobs import jobs_router
from apps.api.routers.page_plan import page_plan_router
from apps.api.routers.projects import projects_router
from apps.api.routers.publication import publication_router
from apps.api.routers.speakers import speakers_router
from apps.api.routers.story import story_router
from apps.api.routers.stylized_panels import stylized_panels_router
from apps.api.routers.uploads import uploads_router

__all__ = [
    "exports_router",
    "health_router",
    "jobs_router",
    "page_plan_router",
    "projects_router",
    "publication_router",
    "speakers_router",
    "story_router",
    "stylized_panels_router",
    "uploads_router",
]
