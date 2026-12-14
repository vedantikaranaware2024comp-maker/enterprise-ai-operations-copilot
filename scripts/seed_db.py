"""CLI script to initialize and seed the Enterprise AI Operations Copilot database."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings, validate_startup_config
from app.database.etl import seed_database


def main() -> None:
    cfg = get_settings()
    status = validate_startup_config(cfg)
    for w in status.warnings:
        print(f"[WARN] {w}")
    if not status.is_valid:
        for e in status.errors:
            print(f"[ERROR] {e}")
        sys.exit(1)

    counts = seed_database(cfg)
    print("Database seeding result:", counts)


if __name__ == "__main__":
    main()
