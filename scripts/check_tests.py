"""Verifie que la reponse attendue de chaque cas 'doc' figure bien dans ses documents."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aides.config import CORPUS_DIR, TESTS_PATH  # noqa: E402


def norm(text):
    text = text.replace("\u202f", " ").replace("\xa0", " ").lower()
    table = str.maketrans("àâäéèêëîïôöùûüç", "aaaeeeeiioouuuc")  # comme dans eval.py
    return re.sub(r"\s+", " ", text.translate(table))


docs = {p.stem: norm(json.loads(p.read_text(encoding="utf-8"))["text"]) for p in CORPUS_DIR.glob("*.json")}
problems = 0
for line in TESTS_PATH.read_text(encoding="utf-8").splitlines():
    case = json.loads(line)
    if case["type"] == "doc":
        missing = [d for d in case["expected_docs"] if d not in docs]
        texts = [docs[d] for d in case["expected_docs"] if d in docs]
        ok = all(any(norm(option) in text for text in texts for option in group) for group in case["must_contain"])
        if not ok:
            problems += 1
            print(f"A REVOIR {case['id']}: reponse absente de {case['expected_docs']} (documents manquants : {missing})")
print(f"{len(docs)} documents, {problems} cas a revoir")
sys.exit(1 if problems else 0)
