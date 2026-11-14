"""Chargement du corpus et decoupage en passages."""
import json
import re
from dataclasses import dataclass
from . import config


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    url: str
    text: str


def split_words(text, size=None, overlap=None):
    """Decoupe par paragraphes, puis complete jusqu'a la taille voulue."""
    size = size or config.CHUNK_WORDS
    overlap = config.CHUNK_OVERLAP if overlap is None else overlap
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, current = [], []
    for paragraph in paragraphs:
        words = paragraph.split()
        while len(words) > size:                # paragraphe tres long : coupe stricte
            if current:
                chunks.append(current)
                current = current[-overlap:]
            room = size - len(current)
            chunks.append(current + words[:room])
            current, words = [], words[max(room - overlap, 1):]
        if len(current) + len(words) > size and current:
            chunks.append(current)
            current = current[-overlap:]
        current = current + words
    if current:
        chunks.append(current)
    return [" ".join(c) for c in chunks]


def load_chunks(corpus_dir=None, size=None, overlap=None):
    corpus_dir = corpus_dir or config.CORPUS_DIR
    chunks = []
    for path in sorted(corpus_dir.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for index, text in enumerate(split_words(doc["text"], size, overlap)):
            chunks.append(Chunk(f"{doc['doc_id']}#{index}", doc["doc_id"], doc["title"], doc["url"], text))
    if not chunks:
        raise FileNotFoundError("Corpus vide : lancez python scripts/build_corpus.py")
    return chunks
