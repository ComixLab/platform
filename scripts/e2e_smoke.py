# /// script
# requires-python = ">=3.12"
# dependencies = ["requests>=2.31"]
# ///
"""End-to-end smoke test against a running API (dev): upload -> stages 1-8 -> StylizedPanels v1.0.

Usage:
    E2E_API=https://api-dev.comixlab.dpdns.org E2E_PROJECT=prj_... \
    E2E_TOKEN_CMD='<program + args that print a fresh Clerk JWT>' \
    uv run scripts/e2e_smoke.py

Clerk tokens live ~60 s, so the token is fetched by E2E_TOKEN_CMD before every API call
(run without a shell: a program and arguments, no pipes).
If the API sits behind Cloudflare Access, also set E2E_CF_ACCESS_ID / E2E_CF_ACCESS_SECRET
(service token headers). Parts are PUT to the presigned URLs the API returns, so no storage
credentials are needed. Exits non-zero unless Stages 5-8 succeed and
GET /story + /page-plan + /stylized-panels pass.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import requests

CLIP = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "smoke_en.mp4"
POLL_S, TIMEOUT_S = 10, 600


def _headers() -> dict[str, str]:
    token = subprocess.run(
        shlex.split(os.environ["E2E_TOKEN_CMD"]), check=True, capture_output=True, text=True
    ).stdout.strip()
    headers = {"Authorization": f"Bearer {token}"}
    if os.environ.get("E2E_CF_ACCESS_ID"):
        headers["CF-Access-Client-Id"] = os.environ["E2E_CF_ACCESS_ID"]
        headers["CF-Access-Client-Secret"] = os.environ["E2E_CF_ACCESS_SECRET"]
    return headers


def _upload_clip(api: str, project: str) -> str:
    """Init, PUT the single part, complete; return the queued job id."""
    data = CLIP.read_bytes()
    init = requests.post(
        f"{api}/v1/projects/{project}/uploads/init",
        json={"filename": CLIP.name, "content_type": "video/mp4", "size_bytes": len(data)},
        headers=_headers(),
        timeout=30,
    )
    init.raise_for_status()
    body = init.json()
    part = requests.put(body["parts"][0]["upload_url"], data=data, timeout=120)
    part.raise_for_status()
    done = requests.post(
        f"{api}/v1/projects/{project}/uploads/{body['upload_id']}/complete",
        json={
            "object_key": body["object_key"],
            "parts": [{"part_number": 1, "etag": part.headers["ETag"]}],
        },
        headers=_headers(),
        timeout=30,
    )
    done.raise_for_status()
    return str(done.json()["job_id"])


def _confirm_speakers(api: str, job_id: str) -> int:
    """Accept every suggested speaker as a character; return how many were confirmed."""
    resp = requests.get(f"{api}/v1/jobs/{job_id}/speakers", headers=_headers(), timeout=30)
    resp.raise_for_status()
    detected = resp.json().get("speakers", [])
    characters = [
        {"id": f"char_{i + 1}", "name": s["suggested_name"], "aliases": []}
        for i, s in enumerate(detected)
    ]
    mappings = [
        {"speaker_id": s["speaker_id"], "character_id": f"char_{i + 1}"}
        for i, s in enumerate(detected)
    ]
    confirm = requests.post(
        f"{api}/v1/jobs/{job_id}/confirm-speakers",
        json={"characters": characters, "mappings": mappings},
        headers=_headers(),
        timeout=30,
    )
    confirm.raise_for_status()
    return len(mappings)


def _stage_succeeded(job: dict[str, Any], suffix: str) -> bool:
    return any(
        s["stage"].endswith(suffix) and s["status"] == "succeeded" for s in job["stages"]
    )


def _verify_story(api: str, job_id: str) -> bool:
    resp = requests.get(f"{api}/v1/jobs/{job_id}/story", headers=_headers(), timeout=30)
    resp.raise_for_status()
    story = resp.json()
    scenes = story.get("scenes", [])
    print(f"  story v{story.get('schema_version')}: {len(scenes)} scene(s)")
    return story.get("schema_version") == "1.0" and isinstance(scenes, list)


def _verify_page_plan(api: str, job_id: str) -> bool:
    resp = requests.get(f"{api}/v1/jobs/{job_id}/page-plan", headers=_headers(), timeout=30)
    resp.raise_for_status()
    plan = resp.json()
    pages = plan.get("pages")
    if plan.get("schema_version") != "1.0" or not isinstance(pages, list):
        return False
    print(f"  page-plan v{plan['schema_version']}: {len(pages)} page(s)")
    return True


def _verify_stylized_panels(api: str, job_id: str) -> bool:
    resp = requests.get(f"{api}/v1/jobs/{job_id}/stylized-panels", headers=_headers(), timeout=30)
    resp.raise_for_status()
    stylized = resp.json()
    panels = stylized.get("panels")
    if stylized.get("schema_version") != "1.0" or not isinstance(panels, list):
        return False
    print(f"  stylized-panels v{stylized['schema_version']}: {len(panels)} panel(s)")
    return True


def main() -> int:
    api, project = os.environ["E2E_API"].rstrip("/"), os.environ["E2E_PROJECT"]
    job_id = _upload_clip(api, project)
    print(f"job {job_id} queued; polling (KEDA starts the workers unattended)")
    deadline = time.monotonic() + TIMEOUT_S
    confirmed = False
    while time.monotonic() < deadline:
        job = requests.get(f"{api}/v1/jobs/{job_id}", headers=_headers(), timeout=30).json()
        stages = ", ".join(f"{s['stage'].rsplit('.', 1)[-1]}:{s['status']}" for s in job["stages"])
        print(f"  {job['state']}  [{stages}]")
        if job["state"] == "waiting_for_user" and not confirmed:
            print(f"  confirmed {_confirm_speakers(api, job_id)} speaker(s)")
            confirmed = True
        elif job["state"] == "succeeded":
            ok = (
                confirmed
                and _stage_succeeded(job, "identify-speakers")
                and _stage_succeeded(job, "build-story")
                and _stage_succeeded(job, "plan-pages")
                and _stage_succeeded(job, "stylize")
                and _verify_story(api, job_id)
                and _verify_page_plan(api, job_id)
                and _verify_stylized_panels(api, job_id)
            )
            return 0 if ok else 1
        elif job["state"] in {"failed", "cancelled"}:
            return 1
        else:
            time.sleep(POLL_S)
    print("timed out")
    return 2


if __name__ == "__main__":
    sys.exit(main())
