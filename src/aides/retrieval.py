"""Recherche dense (niveaux 1 et 2) et hybride avec reclassement (niveau 3)."""
import re
import numpy as np
from rank_bm25 import BM25Okapi
from . import config


def tokenize(text):
    return re.findall(r"[a-zà-ÿ0-9]+", text.lower())


class SentenceEncoder:
    """Modele charge a la demande : les tests utilisent un encodeur factice."""

    def __init__(self, name=None):
        from sentence_transformers import SentenceTransformer
        self.name = name or config.EMBEDDING_MODEL
        self.model = SentenceTransformer(self.name)
        self.is_e5 = "e5" in self.name      # e5 exige un prefixe different pour chaque role

    def encode(self, texts):
        return np.asarray(self.model.encode(list(texts), batch_size=32, normalize_embeddings=True,
                                            show_progress_bar=False))

    def encode_passages(self, texts):
        return self.encode([f"passage: {t}" for t in texts] if self.is_e5 else texts)

    def encode_query(self, text):
        return self.encode([f"query: {text}" if self.is_e5 else text])[0]


class CrossEncoderReranker:
    def __init__(self, name=None):
        from sentence_transformers import CrossEncoder
        self.model = CrossEncoder(name or config.RERANK_MODEL)

    def score(self, query, texts):
        return np.asarray(self.model.predict([(query, t) for t in texts]))


class Retriever:
    def __init__(self, chunks, encoder=None, reranker=None):
        self.chunks = chunks
        self.encoder = encoder or SentenceEncoder()
        self.reranker = reranker
        passages = [f"{c.title}. {c.text}" for c in chunks]
        encode = getattr(self.encoder, "encode_passages", self.encoder.encode)
        self.embeddings = encode(passages)
        self.bm25 = BM25Okapi([tokenize(f"{c.title} {c.text}") for c in chunks])

    def _query_vector(self, query):
        if hasattr(self.encoder, "encode_query"):
            return self.encoder.encode_query(query)
        return self.encoder.encode([query])[0]

    def _result(self, indices, scores):
        return [{"chunk": self.chunks[i], "score": float(s)} for i, s in zip(indices, scores)]

    def dense(self, query, k=config.TOP_K):
        scores = self.embeddings @ self._query_vector(query)
        top = np.argsort(-scores)[:k]
        return self._result(top, scores[top])

    def hybrid(self, query, k=config.TOP_K, pool=30, rrf_k=60):
        """Fusion des rangs (RRF), puis reclassement du haut de liste s'il y a un reranker."""
        dense_scores = self.embeddings @ self._query_vector(query)
        bm25_scores = self.bm25.get_scores(tokenize(query))
        fused = np.zeros(len(self.chunks))
        for scores in (dense_scores, bm25_scores):
            for rank, index in enumerate(np.argsort(-scores)):
                fused[index] += 1 / (rrf_k + rank + 1)
        top = np.argsort(-fused)[:pool]
        if self.reranker is not None:
            rerank = self.reranker.score(query, [self.chunks[i].text for i in top])
            top = top[np.argsort(-rerank)]
        top = top[:k]
        # On garde la similarite dense pour que le seuil d'abstention reste comparable.
        return self._result(top, dense_scores[top])
