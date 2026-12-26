# /// script
# requires-python = ">=3.12"
# dependencies = ["requests>=2.31"]
# ///
"""End-to-end smoke test against a running API (dev): upload -> validate -> normalize -> transcribe.

Usage:
    E2E_API=https://api-dev.comixlab.dpdns.org E2E_PROJECT=prj_... \
    E2E_TOKEN_CMD='<program + args that print a fresh Clerk JWT>' \
    uv run scripts/e2e_smoke.py

Clerk tokens live ~60 s, so the token is fetched by E2E_TOKEN_CMD before every API call
(run without a shell: a program and arguments, no pipes).
If the API sits behind Cloudflare Access, also set E2E_CF_ACCESS_ID / E2E_CF_ACCESS_SECRET
(service token headers). Parts are PUT to the presigned URLs the API returns, so no storage
credentials are needed. Exits non-zero unless the job reaches `succeeded`.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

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


def main() -> int:
    api, project = os.environ["E2E_API"].rstrip("/"), os.environ["E2E_PROJECT"]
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
    job_id = done.json()["job_id"]
    print(f"job {job_id} queued; polling (KEDA starts the workers unattended)")
    deadline = time.monotonic() + TIMEOUT_S
    while time.monotonic() < deadline:
        job = requests.get(f"{api}/v1/jobs/{job_id}", headers=_headers(), timeout=30).json()
        stages = ", ".join(f"{s['stage'].rsplit('.', 1)[-1]}:{s['status']}" for s in job["stages"])
        print(f"  {job['state']}  [{stages}]")
        if job["state"] == "waiting_for_user":
            spk_resp = requests.get(
                f"{api}/v1/jobs/{job_id}/speakers", headers=_headers(), timeout=30
            )
            spk_resp.raise_for_status()
            detected = spk_resp.json().get("speakers", [])
            characters = [
                {"id": f"char_{i + 1}", "name": s["suggested_name"], "aliases": []}
                for i, s in enumerate(detected)
            ] or [{"id": "char_1", "name": "Speaker 1", "aliases": []}]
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
            print(f"  confirmed {len(mappings)} speaker(s)")
            continue
        if job["state"] == "succeeded":
            return 0
        if job["state"] in {"failed", "cancelled"}:
            return 1
        time.sleep(POLL_S)
    print("timed out")
    return 2


if __name__ == "__main__":
    sys.exit(main())
