"""CLI script to ingest enterprise documents into persistent ChromaDB."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.rag.pipeline import PersistentRAGPipeline


def main() -> None:
    rag = PersistentRAGPipeline()
    res1 = rag.ingest_directory()
    print("First ingestion run:", res1)
    res2 = rag.ingest_directory()
    print("Second ingestion run (dedup check):", res2)
    print("Total chunks in ChromaDB:", rag.count_chunks())

    emp_chunks = rag.retrieve("retention bonus 15% merit hike", user_role="employee", top_k=5)
    hr_chunks = rag.retrieve("retention bonus 15% merit hike", user_role="hr", top_k=5)
    print("Employee retrieved filenames:", [c.filename for c in emp_chunks])
    print("HR retrieved filenames:", [c.filename for c in hr_chunks])


if __name__ == "__main__":
    main()
