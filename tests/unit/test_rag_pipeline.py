"""Unit tests for persistent ChromaDB RAG ingestion, deduplication, RBAC, citations, and abstention."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.exceptions import CopilotError
from app.rag.pipeline import PersistentRAGPipeline


def test_rag_deduplication_and_update(isolated_settings, tmp_path: Path) -> None:
    rag = PersistentRAGPipeline(isolated_settings)
    doc = tmp_path / "sample_policy.md"
    doc.write_text("## Travel Policy\nEmployees fly economy class.", encoding="utf-8")

    res1 = rag.ingest_file(doc, department="Ops", allowed_roles=["employee", "hr"])
    res2 = rag.ingest_file(doc, department="Ops", allowed_roles=["employee", "hr"])
    assert res1["status"] == "ingested"
    assert res2["status"] == "skipped_unchanged"

    # Modify file -> SHA-256 changes -> re-ingests cleanly without duplicate chunk growth
    count_before = rag.count_chunks()
    doc.write_text("## Travel Policy\nEmployees fly economy class and book 7 days early.", encoding="utf-8")
    res3 = rag.ingest_file(doc, department="Ops", allowed_roles=["employee", "hr"])
    assert res3["status"] == "ingested"
    assert rag.count_chunks() == count_before

    assert rag.delete_document("sample_policy")
    assert rag.count_chunks() == 0


def test_rag_reingests_when_role_metadata_changes(isolated_settings, tmp_path: Path) -> None:
    rag = PersistentRAGPipeline(isolated_settings)
    doc = tmp_path / "role_change_policy.md"
    doc.write_text("## Restricted Note\nOnly HR should read this.", encoding="utf-8")

    r1 = rag.ingest_file(doc, department="HR", allowed_roles=["hr", "administrator"])
    assert r1["status"] == "ingested"
    assert rag.retrieve("Restricted Note", user_role="employee") == []

    # Same file content, updated allowed_roles -> must re-ingest instead of skipping
    r2 = rag.ingest_file(doc, department="HR", allowed_roles=["employee", "hr", "administrator"])
    assert r2["status"] == "ingested"
    assert len(rag.retrieve("Restricted Note", user_role="employee")) > 0


def test_no_android_guide_in_enterprise_documents(isolated_settings, tmp_path: Path) -> None:
    from app.core.config import BASE_DIR

    docs = [p.name for p in (BASE_DIR / "data" / "documents").iterdir()]
    assert "Android_guide.pdf" not in docs

    # Verify purge_stale_chunks removes legacy android_guide chunks without deleting valid enterprise chunks
    rag = PersistentRAGPipeline(isolated_settings)
    valid_doc = tmp_path / "leave_summary.md"
    valid_doc.write_text("**Access Level:** All Employees\n## Leave\nCasual leave is 12 days.", encoding="utf-8")
    rag.ingest_file(valid_doc, department="HR", allowed_roles=["employee", "hr"])
    before = rag.count_chunks()
    assert before >= 1
    rag._collection.add(
        documents=["Legacy prototype wallpaper guide chunk"],
        ids=["android_guide__p1__c0"],
        metadatas=[{"doc_id": "android_guide", "filename": "legacy_proto.pdf", "page_number": 1, "department": "General", "role_employee": True}],
    )
    assert rag.count_chunks() == before + 1
    removed = rag.purge_stale_chunks()
    assert removed >= 1
    assert rag.count_chunks() == before
    assert len(rag.retrieve("Casual leave 12 days", user_role="employee")) == 1


def test_rag_permissions_do_not_rely_only_on_filename(isolated_settings, tmp_path: Path) -> None:
    rag = PersistentRAGPipeline(isolated_settings)

    # Neutral filename but sensitive executive compensation body -> MUST still restrict to HR & Admin
    disguised_doc = tmp_path / "notes_2026.md"
    disguised_doc.write_text(
        "## Annual Review Notes\n"
        "**Department:** Human Resources\n"
        "Retention bonuses up to 15% and executive compensation merit salary hikes apply.",
        encoding="utf-8",
    )
    res = rag.ingest_file(disguised_doc)
    assert res["allowed_roles"] == ["hr", "administrator"]
    assert rag.retrieve("Retention bonuses merit salary", user_role="employee") == []
    assert len(rag.retrieve("Retention bonuses merit salary", user_role="hr")) == 1

    # Unlisted document without explicit public header -> fail-closed default (hr, administrator)
    unlisted = tmp_path / "unclassified_memo.md"
    unlisted.write_text("## Internal Memo\nQuarter 3 planning discussion items.", encoding="utf-8")
    res2 = rag.ingest_file(unlisted)
    assert res2["allowed_roles"] == ["hr", "administrator"]
    assert res2["permission_source"] == "fail_closed_default"

    # Empty or invalid role lists must be rejected explicitly (never silently fall back to ALL_ROLES)
    with pytest.raises(CopilotError):
        rag.ingest_file(unlisted, allowed_roles=[])
    with pytest.raises(CopilotError):
        rag.ingest_file(unlisted, allowed_roles=["superadmin"])


def test_rag_rbac_filtering_blocks_confidential_docs(seeded_rag, mock_llm) -> None:
    emp_chunks = seeded_rag.retrieve("retention bonus 15% merit hike", user_role="employee", top_k=5)
    assert "hr_executive_compensation_guidelines.md" not in [c.filename for c in emp_chunks]

    hr_chunks = seeded_rag.retrieve("retention bonus 15% merit hike", user_role="hr", top_k=5)
    assert "hr_executive_compensation_guidelines.md" in [c.filename for c in hr_chunks]

    ans = seeded_rag.answer_question("How many Casual Leave days per year?", user_role="employee", llm_client=mock_llm)
    assert not ans.abstained
    assert any(c["filename"] == "enterprise_leave_and_attendance_policy.md" for c in ans.citations)


def test_rag_abstains_on_empty_or_unanswerable(seeded_rag, mock_llm) -> None:
    assert seeded_rag.retrieve("   ", user_role="employee") == []
    assert seeded_rag.retrieve("leave policy", user_role="invalid_role") == []

    ans = seeded_rag.answer_question(
        "What is the company lunar colony travel stipend?",
        user_role="employee",
        llm_client=mock_llm,
    )
    assert ans.abstained is True


def test_rag_rejects_corrupted_or_unsupported_files(isolated_settings, tmp_path: Path) -> None:
    rag = PersistentRAGPipeline(isolated_settings)
    bad_pdf = tmp_path / "broken.pdf"
    bad_pdf.write_bytes(b"not a pdf")
    with pytest.raises(CopilotError):
        rag.ingest_file(bad_pdf)

    bad_ext = tmp_path / "script.exe"
    bad_ext.write_text("binary")
    with pytest.raises(CopilotError):
        rag.ingest_file(bad_ext)
