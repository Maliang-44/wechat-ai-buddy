"""Vector store backed by ChromaDB."""

from __future__ import annotations
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from utils.config import Config
from utils.logger import log


class VectorStore:
    """ChromaDB-backed vector store for RAG."""

    def __init__(self, config: Config | None = None):
        self.config = config or Config.get_instance()
        persist_dir = Path(__file__).parent.parent / "data" / "chroma"

        self._client = chromadb.PersistentClient(
            path=str(persist_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._collection = None

    @property
    def collection(self):
        if self._collection is None:
            try:
                self._collection = self._client.get_or_create_collection(
                    name="knowledge_base",
                    metadata={"hnsw:space": "cosine"},
                )
            except Exception:
                self._collection = self._client.get_or_create_collection(
                    name="knowledge_base",
                )
        return self._collection

    @property
    def count(self) -> int:
        try:
            return self.collection.count()
        except Exception:
            return 0

    def search(
        self,
        query: str,
        top_k: int = 5,
        filter_user: str | None = None,
    ) -> list[dict]:
        """Search for relevant chunks.

        Returns list of {"text": str, "metadata": dict, "distance": float}.
        """
        try:
            where = None
            if filter_user:
                where = {"user_id": filter_user}

            results = self.collection.query(
                query_texts=[query],
                n_results=top_k,
                where=where,
            )

            if not results or not results.get("documents") or not results["documents"][0]:
                return []

            out = []
            docs = results["documents"][0]
            metas = results.get("metadatas", [[{}]])[0]
            distances = results.get("distances", [[0]] * len(docs))[0]

            for doc, meta, dist in zip(docs, metas, distances):
                out.append({
                    "text": doc,
                    "metadata": meta or {},
                    "distance": float(dist) if dist else 0,
                })
            return out

        except Exception as e:
            log.warning(f"Vector search failed: {e}")
            return []

    def add(
        self,
        texts: list[str],
        metadatas: list[dict] | None = None,
        ids: list[str] | None = None,
    ):
        """Add documents to the vector store."""
        if not texts:
            return

        if ids is None:
            import uuid
            ids = [str(uuid.uuid4()) for _ in texts]

        try:
            self.collection.add(
                documents=texts,
                metadatas=metadatas,
                ids=ids,
            )
            log.info(f"Added {len(texts)} chunks to vector store")
        except Exception as e:
            log.error(f"Failed to add to vector store: {e}")
            raise

    def delete_user_data(self, user_id: str):
        """Delete all data for a specific user."""
        try:
            results = self.collection.get(
                where={"user_id": user_id},
            )
            if results and results.get("ids"):
                self.collection.delete(ids=results["ids"])
                log.info(f"Deleted {len(results['ids'])} chunks for user {user_id}")
        except Exception as e:
            log.warning(f"Failed to delete user data: {e}")

    def get_all(self, limit: int = 100) -> list[dict]:
        """Get all documents (for listing in web panel)."""
        try:
            results = self.collection.get(limit=limit)
            if not results or not results.get("documents"):
                return []

            out = []
            docs = results["documents"]
            metas = results.get("metadatas") or [{}] * len(docs)
            ids = results.get("ids") or [""] * len(docs)

            for doc, meta, doc_id in zip(docs, metas, ids):
                out.append({
                    "id": doc_id,
                    "text": doc[:200] + "..." if len(doc) > 200 else doc,
                    "metadata": meta or {},
                })
            return out
        except Exception as e:
            log.warning(f"Failed to list documents: {e}")
            return []
