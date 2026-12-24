"""CLI entrypoint for ComixLab event-driven Container Apps Job workers."""

from __future__ import annotations

import json
import logging
import os


def main() -> None:
    """Log worker pool startup; queue consumer loop will be wired in R1-Alpha."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logger = logging.getLogger("comixlab.worker")
    logger.info(
        json.dumps(
            {
                "event": "worker_entrypoint_ready",
                "env": os.getenv("COMIXLAB_ENV", "local"),
            }
        )
    )


if __name__ == "__main__":
    main()
