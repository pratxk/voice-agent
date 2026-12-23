"""Load domains/*/kb/*.md into Qdrant (local embeddings, no paid API). Re-run after editing KB files."""
from core import config
from core.rag import Rag

if __name__ == "__main__":
    rag = Rag()
    for kb in sorted((config.ROOT / "domains").glob("*/kb")):
        print(f"{kb.parent.name}: {rag.ingest(kb.parent.name, kb)} chunks")
