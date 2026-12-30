"""Scored, offline retrieval over the versioned Shad knowledge base.

Score = token overlap (idf-weighted) + phrase bonus. No embeddings are claimed:
this is a transparent lexical ranker whose results can be inspected.
"""
import math
import re

from ..db import normalize_text


class Retriever:
    def __init__(self, guardian):
        self.guardian = guardian
        self.entries = list((guardian.kb.get("entries") if guardian else []) or [])
        self._df = {}
        docs = []
        for e in self.entries:
            toks = set(self._doc_tokens(e))
            docs.append(toks)
            for tk in toks:
                self._df[tk] = self._df.get(tk, 0) + 1
        self._docs = docs
        self._n = max(1, len(docs))

    @staticmethod
    def _doc_tokens(e):
        parts = [e.get("id", ""), e.get("category", "")]
        parts += e.get("patterns", [])
        for v in (e.get("explain") or {}).values():
            parts.append(v)
        return re.findall(r"[0-9a-z\u0600-\u06FF]+", normalize_text(" ".join(parts)))

    def _idf(self, tok):
        df = self._df.get(tok, 0)
        return math.log((self._n + 1) / (df + 1)) + 1e-6

    def best(self, text, threshold=1.2):
        q = set(re.findall(r"[0-9a-z\u0600-\u06FF]+", normalize_text(text)))
        if not q:
            return None
        best, best_score = None, 0.0
        for e, doc in zip(self.entries, self._docs):
            overlap = q & doc
            score = sum(self._idf(t) for t in overlap)
            for p in e.get("patterns", []):
                if normalize_text(p) and normalize_text(p) in normalize_text(text):
                    score += 2.0
            if score > best_score:
                best, best_score = e, score
        if best is None or best_score < threshold:
            return None
        return {"id": best["id"], "category": best.get("category"),
                "certainty": best.get("certainty"), "source": best.get("source"),
                "explain": best.get("explain") or {}, "score": round(best_score, 3)}

    def search(self, text, limit=3):
        out = []
        for e in self.entries:
            q = set(re.findall(r"[0-9a-z\u0600-\u06FF]+", normalize_text(text)))
            doc = set(self._doc_tokens(e))
            if not q:
                continue
            sc = sum(self._idf(t) for t in (q & doc))
            if sc > 0:
                out.append({"id": e["id"], "score": round(sc, 3)})
        return sorted(out, key=lambda x: -x["score"])[:limit]
