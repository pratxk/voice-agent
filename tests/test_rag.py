"""Retrieval quality on the real Qdrant collections (free: local embeddings, Qdrant free tier). Run `python ingest.py` first."""
import pytest

from core import config

pytestmark = pytest.mark.skipif(not config.QDRANT_URL, reason="no Qdrant configured")


@pytest.fixture(scope="module")
def rag():
    from core.rag import Rag
    return Rag()


@pytest.mark.parametrize("domain,query,heading", [
    ("bank", "how long will my new card take to arrive", "Replacement card"),
    ("bank", "someone took money from my account with my card, will I get it back", "RBI"),
    ("bank", "मेरा कार्ड खो गया है, ब्लॉक कर दो", "Lost or stolen card"),
    ("hospital", "when will my father be discharged, waiting for insurance", "Insurance and cashless"),
    ("hospital", "papa ko kab discharge milega", "Discharge process"),
    ("hospital", "insurance wale ne query lagayi hai kya karna hai", "Insurance queries"),
    ("hospital", "what are the ICU visiting timings", "Visiting hours"),
])
def test_in_scope_hits(rag, domain, query, heading):
    headings = [h["heading"] for h in rag.search(domain, query)]
    assert any(heading in h for h in headings), headings


@pytest.mark.parametrize("domain,query", [
    ("bank", "who won the cricket match yesterday"),
    ("bank", "write me a poem about the sea"),
    ("hospital", "what is the capital of France"),
    ("hospital", "python code to sort a list"),
])
def test_off_topic_gets_no_context(rag, domain, query):
    assert rag.search(domain, query) == []
