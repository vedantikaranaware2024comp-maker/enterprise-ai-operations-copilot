"""Persistent, SHA-256 versioned, role-filtered RAG pipeline."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import chromadb
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader
from sqlalchemy import select

from app.core.config import BASE_DIR, Settings, ensure_runtime_directories, get_settings
from app.core.exceptions import CopilotError
from app.core.logging_utils import get_logger
from app.database.models import DocumentRecord
from app.database.session import get_session, init_db
from app.services.llm import BaseLLMClient, get_llm_client

logger = get_logger(__name__)

ALL_ROLES = ("employee", "manager", "hr", "administrator")
SUPPORTED_EXTENSIONS = {".pdf", ".md", ".txt"}
GENERIC_QUERY_STOPWORDS = {
    "what", "when", "where", "which", "whom", "whose", "does", "have", "with",
    "from", "that", "this", "they", "their", "there", "about", "into", "over",
    "company", "policy", "policies", "guideline", "guidelines", "rule", "rules",
    "employee", "employees", "please", "many", "much", "happens", "asks",
    "used", "using", "your", "should", "would", "could", "between",
}


def _content_tokens(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9]{4,}", text.lower()))
    return tokens - GENERIC_QUERY_STOPWORDS


@dataclass
class RetrievedChunk:
    """Single retrieved passage with provenance metadata."""

    chunk_id: str
    text: str
    filename: str
    doc_id: str
    page_number: int
    department: str
    distance: float


@dataclass
class RAGAnswer:
    """Grounded RAG response with citations and abstention status."""

    answer: str
    citations: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_chunks: List[RetrievedChunk] = field(default_factory=list)
    abstained: bool = False
    llm_provider: str = "unknown"
    latency_ms: float = 0.0
    is_fallback: bool = False


def clean_text(raw: str) -> str:
    """Normalize extracted document text while keeping paragraph breaks."""
    text = raw.replace("\x00", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def compute_file_hash(file_path: Path) -> str:
    """Compute SHA-256 hash of a file for deduplication and versioning."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_document_pages(file_path: Path) -> List[Dict[str, Any]]:
    """Extract cleaned page-level text from PDF, Markdown, or TXT files."""
    ext = file_path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise CopilotError(
            f"Unsupported document format '{ext}'. Supported: {sorted(SUPPORTED_EXTENSIONS)}"
        )

    if ext == ".pdf":
        try:
            reader = PdfReader(str(file_path))
            pages = []
            for idx, page in enumerate(reader.pages, start=1):
                extracted = clean_text(page.extract_text() or "")
                if extracted:
                    pages.append({"page_number": idx, "text": extracted})
            if not pages:
                raise CopilotError(f"PDF '{file_path.name}' contains no extractable text.")
            return pages
        except CopilotError:
            raise
        except Exception as exc:
            raise CopilotError(f"Failed to parse PDF '{file_path.name}': {exc}") from exc

    # Markdown or plain text
    try:
        raw = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = file_path.read_text(encoding="latin-1")

    cleaned = clean_text(raw)
    if not cleaned:
        raise CopilotError(f"Document '{file_path.name}' is empty.")

    # Split long Markdown files by major headings or ~3000-char sections for page-like provenance
    sections = re.split(r"(?=\n## )", cleaned)
    pages = []
    for idx, sec in enumerate(sections, start=1):
        sec_clean = sec.strip()
        if sec_clean:
            pages.append({"page_number": idx, "text": sec_clean})
    return pages


def infer_document_policy_metadata(filename: str) -> Dict[str, Any]:
    """Assign default department and RBAC roles based on document conventions."""
    low = filename.lower()
    if "confidential" in low or "compensation" in low:
        return {
            "department": "Human Resources",
            "allowed_roles": ["hr", "administrator"],
        }
    if "security" in low or "governance" in low:
        return {
            "department": "Security & IT",
            "allowed_roles": list(ALL_ROLES),
        }
    if "hr" in low or "leave" in low:
        return {
            "department": "Human Resources",
            "allowed_roles": list(ALL_ROLES),
        }
    if "sop" in low or "operations" in low:
        return {
            "department": "Operations & Engineering",
            "allowed_roles": list(ALL_ROLES),
        }
    return {
        "department": "General",
        "allowed_roles": list(ALL_ROLES),
    }


class PersistentRAGPipeline:
    """Manages persistent ChromaDB storage, document versioning, and RBAC retrieval."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        ensure_runtime_directories(self.settings)
        init_db(self.settings)
        self._client = chromadb.PersistentClient(path=self.settings.chroma_persist_dir)
        self._collection = self._client.get_or_create_collection(
            name=self.settings.chroma_collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def count_chunks(self) -> int:
        return self._collection.count()

    def list_documents(self) -> List[DocumentRecord]:
        with get_session(self.settings) as session:
            return list(
                session.scalars(
                    select(DocumentRecord).order_by(DocumentRecord.filename)
                ).all()
            )

    def ingest_file(
        self,
        file_path: Path,
        department: Optional[str] = None,
        allowed_roles: Optional[Sequence[str]] = None,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Ingest or update a document using SHA-256 content hashing."""
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            raise CopilotError(f"Document file not found: {path}")

        content_hash = compute_file_hash(path)
        doc_id = path.stem.lower().replace(" ", "_")
        inferred = infer_document_policy_metadata(path.name)
        dept = department or inferred["department"]
        roles = [r.lower() for r in (allowed_roles or inferred["allowed_roles"])]
        roles = [r for r in roles if r in ALL_ROLES] or list(ALL_ROLES)

        roles_str = ",".join(roles)
        with get_session(self.settings) as session:
            existing = session.scalar(
                select(DocumentRecord).where(DocumentRecord.doc_id == doc_id)
            )
            if (
                existing
                and existing.content_hash == content_hash
                and existing.allowed_roles == roles_str
                and existing.department == dept
                and existing.status == "active"
            ):
                chroma_ids = (self._collection.get(where={"doc_id": doc_id}).get("ids") or [])
                if len(chroma_ids) > 0:
                    return {
                        "doc_id": doc_id,
                        "filename": path.name,
                        "status": "skipped_unchanged",
                        "chunk_count": existing.chunk_count,
                    }

        pages = parse_document_pages(path)
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size or self.settings.rag_chunk_size,
            chunk_overlap=chunk_overlap or self.settings.rag_chunk_overlap,
        )

        docs: List[str] = []
        ids: List[str] = []
        metadatas: List[Dict[str, Any]] = []
        chunk_idx = 0

        for page in pages:
            page_chunks = splitter.split_text(page["text"])
            for text in page_chunks:
                ids.append(f"{doc_id}__p{page['page_number']}__c{chunk_idx}")
                docs.append(text)
                meta: Dict[str, Any] = {
                    "doc_id": doc_id,
                    "filename": path.name,
                    "page_number": int(page["page_number"]),
                    "department": dept,
                    "content_hash": content_hash,
                    "allowed_roles": ",".join(roles),
                }
                for role_name in ALL_ROLES:
                    meta[f"role_{role_name}"] = role_name in roles
                metadatas.append(meta)
                chunk_idx += 1

        # Delete previous chunks for this doc_id before inserting updated version
        self._delete_doc_chunks(doc_id)
        if docs:
            self._collection.add(documents=docs, ids=ids, metadatas=metadatas)

        with get_session(self.settings) as session:
            existing = session.scalar(
                select(DocumentRecord).where(DocumentRecord.doc_id == doc_id)
            )
            if existing:
                existing.filename = path.name
                existing.department = dept
                existing.allowed_roles = ",".join(roles)
                existing.content_hash = content_hash
                existing.chunk_count = len(docs)
                existing.status = "active"
            else:
                session.add(
                    DocumentRecord(
                        doc_id=doc_id,
                        filename=path.name,
                        department=dept,
                        allowed_roles=",".join(roles),
                        content_hash=content_hash,
                        chunk_count=len(docs),
                        status="active",
                    )
                )

        return {
            "doc_id": doc_id,
            "filename": path.name,
            "status": "ingested",
            "chunk_count": len(docs),
            "allowed_roles": roles,
        }

    def ingest_directory(self, directory: Optional[Path] = None) -> List[Dict[str, Any]]:
        """Ingest all supported documents in a folder incrementally."""
        target = Path(directory or (BASE_DIR / "data" / "documents"))
        if not target.exists():
            return []
        results = []
        for file_path in sorted(target.iterdir()):
            if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_EXTENSIONS:
                try:
                    results.append(self.ingest_file(file_path))
                except Exception as exc:
                    logger.error("Failed to ingest %s: %s", file_path.name, exc)
                    results.append(
                        {
                            "doc_id": file_path.stem.lower(),
                            "filename": file_path.name,
                            "status": "error",
                            "error": str(exc),
                        }
                    )
        return results

    def delete_document(self, doc_id: str) -> bool:
        """Remove a document from ChromaDB and the DocumentRecord table."""
        deleted_chunks = self._delete_doc_chunks(doc_id)
        with get_session(self.settings) as session:
            rec = session.scalar(
                select(DocumentRecord).where(DocumentRecord.doc_id == doc_id)
            )
            if rec:
                session.delete(rec)
                return True
        return deleted_chunks > 0

    def _delete_doc_chunks(self, doc_id: str) -> int:
        existing = self._collection.get(where={"doc_id": doc_id})
        ids = existing.get("ids") or []
        if ids:
            self._collection.delete(ids=ids)
        return len(ids)

    def retrieve(
        self,
        query: str,
        user_role: str,
        top_k: Optional[int] = None,
        department: Optional[str] = None,
        max_distance: float = 0.68,
    ) -> List[RetrievedChunk]:
        """Retrieve relevant passages filtered strictly by user role and hybrid grounding."""
        if not query or not query.strip():
            return []
        role_key = user_role.strip().lower()
        if role_key not in ALL_ROLES:
            return []

        total = self._collection.count()
        if total == 0:
            return []

        where_clause: Dict[str, Any] = {f"role_{role_key}": True}
        if department:
            where_clause = {
                "$and": [
                    {f"role_{role_key}": True},
                    {"department": department},
                ]
            }

        k = min(top_k or self.settings.rag_top_k, total)
        try:
            raw = self._collection.query(
                query_texts=[query],
                n_results=k,
                where=where_clause,
            )
        except Exception as exc:
            logger.warning("Chroma retrieval returned no matches or failed: %s", exc)
            return []

        ids = (raw.get("ids") or [[]])[0]
        docs = (raw.get("documents") or [[]])[0]
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]

        query_tokens = _content_tokens(query)
        chunks: List[RetrievedChunk] = []
        for cid, text, meta, dist in zip(ids, docs, metas, dists):
            distance_val = float(dist)
            if distance_val > max_distance:
                continue
            # Hybrid check on borderline semantic matches to prevent false positives on out-of-scope queries
            if distance_val > 0.58 and query_tokens:
                chunk_tokens = _content_tokens(text)
                overlap = len(query_tokens & chunk_tokens) / len(query_tokens)
                if overlap < 0.55:
                    continue
            chunks.append(
                RetrievedChunk(
                    chunk_id=cid,
                    text=text,
                    filename=str(meta.get("filename", "unknown")),
                    doc_id=str(meta.get("doc_id", "unknown")),
                    page_number=int(meta.get("page_number", 1)),
                    department=str(meta.get("department", "General")),
                    distance=round(distance_val, 4),
                )
            )
        return chunks

    def answer_question(
        self,
        query: str,
        user_role: str,
        llm_client: Optional[BaseLLMClient] = None,
        top_k: Optional[int] = None,
        department: Optional[str] = None,
    ) -> RAGAnswer:
        """Retrieve authorized evidence and generate a cited, abstention-safe answer."""
        chunks = self.retrieve(
            query=query,
            user_role=user_role,
            top_k=top_k,
            department=department,
        )
        if not chunks:
            return RAGAnswer(
                answer=(
                    "I could not find sufficient authorized evidence in the enterprise "
                    "knowledge base to answer that question."
                ),
                citations=[],
                retrieved_chunks=[],
                abstained=True,
                llm_provider="none",
                latency_ms=0.0,
            )

        context_blocks = []
        citations = []
        seen_cites = set()
        for ch in chunks:
            context_blocks.append(
                f"[Source: {ch.filename}, Section/Page: {ch.page_number}]\n{ch.text}"
            )
            cite_key = (ch.filename, ch.page_number)
            if cite_key not in seen_cites:
                seen_cites.add(cite_key)
                citations.append(
                    {
                        "filename": ch.filename,
                        "page_number": ch.page_number,
                        "department": ch.department,
                        "distance": ch.distance,
                    }
                )

        system_prompt = (
            "You are an enterprise policy assistant. Answer ONLY using the retrieved "
            "document context provided below.\n"
            "Rules:\n"
            "1. Cite source filenames and page/section numbers inline like [filename, p.X].\n"
            "2. Never extrapolate or invent policy numbers, dates, or procedures not in Context.\n"
            "3. If Context does not answer the question, reply exactly: "
            "'I could not find sufficient authorized evidence in the provided documents to answer that question.'"
        )
        user_prompt = (
            f"Question: {query}\n\n"
            f"Context:\n" + "\n\n---\n\n".join(context_blocks)
        )

        client = llm_client or get_llm_client(self.settings)
        llm_resp = client.generate(system_prompt=system_prompt, user_prompt=user_prompt)

        abstained = (
            "could not find sufficient authorized evidence" in llm_resp.content.lower()
            or "cannot find the answer in the authorized documents" in llm_resp.content.lower()
        )
        return RAGAnswer(
            answer=llm_resp.content,
            citations=[] if abstained else citations,
            retrieved_chunks=chunks,
            abstained=abstained,
            llm_provider=llm_resp.provider,
            latency_ms=llm_resp.latency_ms,
            is_fallback=llm_resp.is_fallback,
        )
