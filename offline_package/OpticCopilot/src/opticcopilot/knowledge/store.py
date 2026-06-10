"""Chroma vector store implementation for knowledge base."""

from __future__ import annotations

import time
import uuid
import gc
from pathlib import Path
from typing import TYPE_CHECKING

from opticcopilot.config.settings import get_settings
from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.text_encoding import repair_mojibake_text, repair_text_tree

if TYPE_CHECKING:
    from opticcopilot.core.types import KnowledgeEntry, KnowledgeQueryResult

logger = get_logger(__name__)


class ChromaKnowledgeStore:
    """Knowledge store backed by ChromaDB with ONNX embeddings."""

    def __init__(self, store_path: str | None = None) -> None:
        import chromadb
        from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

        self._settings = get_settings().knowledge
        self._store_path = store_path or self._settings.store_path
        Path(self._store_path).parent.mkdir(parents=True, exist_ok=True)

        self._client = chromadb.PersistentClient(path=self._store_path)
        self._embedding_fn = ONNXMiniLM_L6_V2()
        self._collection = self._client.get_or_create_collection(
            name="optical_engineering",
            embedding_function=self._embedding_fn,
        )
        logger.info(
            "ChromaKnowledgeStore initialized",
            store_path=self._store_path,
            collection="optical_engineering",
        )

    def search(self, query: str, n_results: int = 5) -> KnowledgeQueryResult:
        from opticcopilot.core.types import KnowledgeEntry, KnowledgeQueryResult

        start = time.perf_counter()
        results = self._collection.query(query_texts=[query], n_results=n_results)
        search_time_ms = (time.perf_counter() - start) * 1000

        entries: list[KnowledgeEntry] = []
        if results.get("ids") and results["ids"][0]:
            for i, entry_id in enumerate(results["ids"][0]):
                metadata = results["metadatas"][0][i] if results.get("metadatas") else {}
                document = results["documents"][0][i] if results.get("documents") else ""
                repaired_document = repair_mojibake_text(document)
                repaired_metadata = repair_text_tree(metadata)
                if repaired_document != document and isinstance(repaired_metadata, dict):
                    repaired_metadata = {**repaired_metadata, "encoding_repaired": True}
                entries.append(
                    KnowledgeEntry(
                        id=entry_id,
                        content=repaired_document,
                        metadata=repaired_metadata,
                        source=repaired_metadata.get("source", ""),
                        category=repaired_metadata.get("category", ""),
                    )
                )

        return KnowledgeQueryResult(
            query=query,
            results=entries,
            total_count=len(entries),
            search_time_ms=search_time_ms,
        )

    def ingest(self, entries: list[KnowledgeEntry]) -> int:
        if not entries:
            return 0

        ids = [e.id or str(uuid.uuid4()) for e in entries]
        documents = [repair_mojibake_text(e.content) for e in entries]
        metadatas = [
            repair_text_tree({**e.metadata, "source": e.source, "category": e.category})
            for e in entries
        ]

        self._collection.add(ids=ids, documents=documents, metadatas=metadatas)
        logger.info("Ingested entries", count=len(entries))
        return len(entries)

    def delete(self, entry_id: str) -> bool:
        try:
            self._collection.delete(ids=[entry_id])
            logger.info("Deleted entry", entry_id=entry_id)
            return True
        except Exception as e:
            logger.warning("Failed to delete entry", entry_id=entry_id, error=str(e))
            return False

    def count(self) -> int:
        return self._collection.count()

    def close(self) -> None:
        """Release Chroma resources so Windows can delete temp directories."""
        client = getattr(self, "_client", None)
        self._collection = None
        self._embedding_fn = None
        self._client = None
        if client is not None:
            try:
                close = getattr(client, "close", None)
                if callable(close):
                    close()
                else:
                    system = getattr(client, "_system", None)
                    stop = getattr(system, "stop", None)
                    if callable(stop):
                        stop()
            except Exception as exc:  # noqa: BLE001 - cleanup must not mask test results
                logger.debug("Failed to close Chroma client", error=str(exc))
        gc.collect()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass
