"""Local embeddings (fastembed) + Qdrant Cloud. No paid API.

Two small embedders searched together: an English one (best on English) and a multilingual one
(catches Hindi / romanized Hinglish). A chunk counts if it clears its own model's threshold.
"""
import re
from pathlib import Path

from fastembed import TextEmbedding
from qdrant_client import QdrantClient, models

from core import config

NO_CONTEXT = "NO_RELEVANT_POLICY"

# tag -> (model, dim, min cosine score); thresholds tuned on probe queries (see tests/test_rag.py)
EMBEDDERS = {
    "en": ("BAAI/bge-small-en-v1.5", 384, 0.58),
    "ml": ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", 384, 0.30),
}


def collection(domain: str, tag: str) -> str:
    return f"kb_{domain}_{tag}"


class Rag:
    def __init__(self) -> None:
        config.require("QDRANT_URL", "QDRANT_API_KEY")
        self.embedders = {tag: TextEmbedding(m) for tag, (m, _, _) in EMBEDDERS.items()}
        self.client = QdrantClient(url=config.QDRANT_URL, api_key=config.QDRANT_API_KEY, timeout=5)

    def embed(self, tag: str, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self.embedders[tag].embed(texts)]

    def search(self, domain: str, query: str) -> list[dict]:
        best: dict[str, dict] = {}
        for tag, (_, _, min_score) in EMBEDDERS.items():
            for h in self.client.query_points(collection(domain, tag), query=self.embed(tag, [query])[0],
                                              limit=config.RAG_TOP_K, with_payload=True).points:
                if h.score < min_score:
                    continue
                rel = h.score / min_score  # comparable across models
                key = h.payload["heading"]
                if key not in best or rel > best[key]["rel"]:
                    best[key] = {"rel": round(rel, 3), "model": tag, **h.payload}
        return sorted(best.values(), key=lambda h: -h["rel"])[: config.RAG_TOP_K]

    def context(self, domain: str, query: str) -> str:
        hits = self.search(domain, query)
        if not hits:
            return NO_CONTEXT
        return "\n\n".join(f"[{h['heading']}] {h['text']}" for h in hits)

    def ingest(self, domain: str, kb_dir: Path) -> int:
        chunks = [c for f in sorted(kb_dir.glob("*.md")) for c in chunk_markdown(f)]
        texts = [f"{c['heading']}: {c['text']}" for c in chunks]
        for tag, (_, dim, _) in EMBEDDERS.items():
            name = collection(domain, tag)
            if self.client.collection_exists(name):
                self.client.delete_collection(name)
            self.client.create_collection(
                name, vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE))
            self.client.upsert(name, points=[models.PointStruct(id=i, vector=v, payload=c)
                                             for i, (v, c) in enumerate(zip(self.embed(tag, texts), chunks))])
        return len(chunks)


def chunk_markdown(path: Path, max_chars: int = 1200) -> list[dict]:
    """One chunk per '##' section; long sections split on paragraphs."""
    out = []
    for section in re.split(r"\n(?=## )", path.read_text()):
        lines = section.strip().splitlines()
        if not lines or not lines[0].startswith("## "):
            continue  # skip the '# title' preamble
        heading = lines[0].lstrip("# ").strip()
        body, buf = "\n".join(lines[1:]).strip(), ""
        for para in body.split("\n\n"):
            if buf and len(buf) + len(para) > max_chars:
                out.append({"heading": heading, "text": buf.strip(), "source": path.name})
                buf = ""
            buf += para + "\n\n"
        if buf.strip():
            out.append({"heading": heading, "text": buf.strip(), "source": path.name})
    return out
