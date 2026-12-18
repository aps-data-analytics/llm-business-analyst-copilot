"""RAG-style retrieval over local business documents.

Offline implementation: paragraph chunking + TF-IDF cosine similarity built
from scratch (standard library only). The interface mirrors a vector-store
retriever, so chunks can later be embedded with an LLM provider and stored in
FAISS/Chroma/pgvector without changing the copilot's answer layer.
Every result carries its source file so answers are citable, not invented.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "is", "are", "what",
    "how", "why", "when", "which", "for", "on", "by", "with", "our", "we",
    "do", "does", "can", "should", "me", "show", "tell", "give",
}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower())
            if t not in STOPWORDS and len(t) > 2]


@dataclass
class Chunk:
    source: str
    heading: str
    text: str


@dataclass
class Retrieved:
    chunk: Chunk
    score: float


class DocumentIndex:
    def __init__(self, docs_dir: str | Path):
        self.chunks: list[Chunk] = []
        for path in sorted(Path(docs_dir).glob("*.md")):
            heading = path.stem.replace("_", " ").title()
            for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")):
                lines = [ln.strip() for ln in block.strip().splitlines() if ln.strip()]
                body = []
                for line in lines:
                    if line.startswith("#"):
                        heading = line.lstrip("# ").strip()
                    else:
                        body.append(line)
                text = " ".join(body)
                if len(text) >= 40:  # skip fragments
                    self.chunks.append(Chunk(path.name, heading, text))
        if not self.chunks:
            raise ValueError(f"No document chunks found in {docs_dir}")
        self._build_tfidf()

    def _build_tfidf(self) -> None:
        df: Counter[str] = Counter()
        self._tf: list[Counter[str]] = []
        for chunk in self.chunks:
            counts = Counter(_tokens(chunk.heading + " " + chunk.text))
            self._tf.append(counts)
            df.update(counts.keys())
        n = len(self.chunks)
        self._idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}
        self._vectors = [self._vectorise(c) for c in self._tf]

    def _vectorise(self, counts: Counter[str]) -> dict[str, float]:
        vec = {t: (1 + math.log(c)) * self._idf.get(t, 1.0)
               for t, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / norm for t, v in vec.items()}

    def search(self, query: str, top_k: int = 3) -> list[Retrieved]:
        qvec = self._vectorise(Counter(_tokens(query)))
        scored = []
        for chunk, vec in zip(self.chunks, self._vectors):
            score = sum(qvec.get(t, 0.0) * v for t, v in vec.items())
            if score > 0:
                scored.append(Retrieved(chunk, round(score, 4)))
        scored.sort(key=lambda r: r.score, reverse=True)
        return scored[:top_k]
