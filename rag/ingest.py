"""Document ingestion pipeline — import chat logs, text files, etc. into RAG."""

from __future__ import annotations
import csv
import json
import re
import uuid
from pathlib import Path
from typing import Optional

from sentence_transformers import SentenceTransformer

from rag.store import VectorStore
from utils.config import Config
from utils.logger import log


class EmbeddingModel:
    """Local sentence-transformers embedding model wrapper."""

    _instance: Optional[SentenceTransformer] = None

    @classmethod
    def get(cls, model_name: str = "paraphrase-multilingual-MiniLM-L12-v2") -> SentenceTransformer:
        if cls._instance is None:
            log.info(f"Loading embedding model: {model_name} ...")
            cls._instance = SentenceTransformer(model_name)
            log.info("Embedding model loaded.")
        return cls._instance


class DocumentIngestor:
    """Ingest various document formats into the vector store."""

    def __init__(self, vector_store: VectorStore | None = None, config: Config | None = None):
        self.config = config or Config.get_instance()
        self.store = vector_store or VectorStore(self.config)
        self.chunk_size = self.config.rag_chunk_size
        self.chunk_overlap = self.config.rag_chunk_overlap

    def _chunk_text(self, text: str) -> list[str]:
        """Split text into overlapping chunks."""
        if len(text) <= self.chunk_size:
            return [text]

        chunks = []
        start = 0
        while start < len(text):
            end = min(start + self.chunk_size, len(text))
            # Try to break at a sentence boundary
            chunk = text[start:end]
            if end < len(text):
                # Look for last sentence-ending character
                for sep in ["\n\n", "\n", "。", "！", "？", ". ", "! ", "? "]:
                    last = chunk.rfind(sep)
                    if last > self.chunk_size // 2:
                        end = start + last + len(sep)
                        chunk = text[start:end]
                        break

            chunks.append(chunk.strip())
            start = end - self.chunk_overlap

        return [c for c in chunks if c]

    # ---- Chat log parsers ----

    def _parse_wechat_txt(self, content: str) -> list[dict]:
        """Parse WeChat chat export (.txt format).

        Common WeChat export format:
        2024-01-15 14:30:25 张三
        这是一条消息

        2024-01-15 14:30:30 李四
        这是回复
        """
        messages = []
        # Pattern: timestamp + username
        pattern = r'^(\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}:\d{2})\s+(.+?)$'

        lines = content.strip().split("\n")
        current_speaker = ""
        current_time = ""
        current_text = []

        for line in lines:
            match = re.match(pattern, line.strip())
            if match:
                # Save previous message
                if current_text and current_speaker:
                    messages.append({
                        "time": current_time,
                        "speaker": current_speaker,
                        "text": "\n".join(current_text).strip(),
                    })
                current_time = match.group(1)
                current_speaker = match.group(2).strip()
                current_text = []
            else:
                if line.strip():
                    current_text.append(line.strip())

        # Last message
        if current_text and current_speaker:
            messages.append({
                "time": current_time,
                "speaker": current_speaker,
                "text": "\n".join(current_text).strip(),
            })

        return messages

    def _parse_wechat_csv(self, content: str) -> list[dict]:
        """Parse WeChat chat export (.csv format)."""
        messages = []
        reader = csv.reader(content.strip().split("\n"))
        for row in reader:
            if len(row) >= 3:
                messages.append({
                    "time": row[0].strip() if len(row) > 0 else "",
                    "speaker": row[1].strip() if len(row) > 1 else "",
                    "text": row[2].strip() if len(row) > 2 else "",
                })
        return messages

    def _parse_generic_chat(self, content: str, format_type: str = "auto") -> list[dict]:
        """Auto-detect format and parse."""
        if format_type == "txt" or (format_type == "auto" and self._looks_like_wechat_format(content)):
            return self._parse_wechat_txt(content)
        elif format_type == "csv":
            return self._parse_wechat_csv(content)
        else:
            # Treat as plain text, return as single document
            return [{"text": content}]

    def _looks_like_wechat_format(self, content: str) -> bool:
        """Check if content looks like WeChat chat export."""
        first_lines = content.strip().split("\n")[:5]
        for line in first_lines:
            if re.match(r'\d{4}[-/]\d{1,2}[-/]\d{1,2}', line.strip()):
                return True
        return False

    # ---- Main ingest method ----

    async def ingest_chat_log(
        self,
        content: str,
        file_name: str = "chat_export",
        user_id: str = "default",
        format_type: str = "auto",
        your_name: str = "",
    ) -> dict:
        """Ingest a chat log file.

        Args:
            content: Raw file content.
            file_name: Original file name (for metadata).
            user_id: Associated user/contact ID.
            format_type: 'auto', 'txt', 'csv', or 'plain'.
            your_name: Your own name in the chat (to identify your messages).

        Returns:
            {"status": "ok", "chunks": int, "messages": int}
        """
        # Step 1: Parse messages
        messages = self._parse_generic_chat(content, format_type)

        if not messages:
            return {"status": "error", "error": "No messages found in content"}

        # Step 2: Build training documents from messages
        # For each exchange pair (other person → you), create a training example
        documents = []
        doc_metas = []
        doc_ids = []

        # Strategy: group consecutive messages from the same speaker
        # Then create context from the pairs
        conversation_parts = []
        for i, msg in enumerate(messages):
            speaker = msg.get("speaker", "unknown")
            text = msg.get("text", "")
            time_str = msg.get("time", "")

            is_me = your_name and your_name in speaker

            conversation_parts.append({
                "role": "assistant" if is_me else "user",
                "content": text,
                "speaker": speaker,
                "time": time_str,
            })

        # Chunk conversation into contextual segments (3 messages each, sliding)
        window = 5
        for i in range(0, len(conversation_parts), 2):
            segment = conversation_parts[i:i + window]
            if len(segment) < 2:
                continue

            # Format as a dialogue
            dialogue = []
            for turn in segment:
                role_tag = "我" if turn["role"] == "assistant" else turn["speaker"]
                dialogue.append(f"[{turn['time']}] {role_tag}: {turn['content']}")

            doc_text = "\n".join(dialogue)

            # Only chunk long segments
            chunks = self._chunk_text(doc_text) if len(doc_text) > self.chunk_size else [doc_text]

            for chunk in chunks:
                documents.append(chunk)
                doc_metas.append({
                    "source": file_name,
                    "user_id": user_id,
                    "type": "chat_log",
                    "speaker_count": len(set(t["speaker"] for t in segment)),
                })
                doc_ids.append(str(uuid.uuid4()))

        # Step 3: Add to vector store
        if documents:
            self.store.add(texts=documents, metadatas=doc_metas, ids=doc_ids)

        return {
            "status": "ok",
            "chunks": len(documents),
            "messages": len(messages),
        }

    async def ingest_text(
        self,
        content: str,
        file_name: str = "document",
        user_id: str = "default",
        title: str = "",
    ) -> dict:
        """Ingest a plain text document (notes, articles, etc.)."""
        chunks = self._chunk_text(content)

        documents = []
        doc_metas = []
        doc_ids = []

        for chunk in chunks:
            documents.append(chunk)
            doc_metas.append({
                "source": file_name,
                "user_id": user_id,
                "type": "document",
                "title": title or file_name,
            })
            doc_ids.append(str(uuid.uuid4()))

        if documents:
            self.store.add(texts=documents, metadatas=doc_metas, ids=doc_ids)

        return {
            "status": "ok",
            "chunks": len(documents),
        }
