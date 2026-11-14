"""Compare modeles d'embeddings et tailles de passages, sans appeler le LLM.

Sortie : results/retrieval_comparison.md, pour justifier les choix dans le rapport.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
import eval as ev  # noqa: E402
from aides import config  # noqa: E402
from aides.corpus import load_chunks  # noqa: E402
from aides.retrieval import Retriever, SentenceEncoder  # noqa: E402

MODELS = ["sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", "intfloat/multilingual-e5-small"]
SIZES = [(80, 20), (120, 30), (180, 40)]


def main():
    cases = ev.load_cases()
    rows = []
    for model in MODELS:
        encoder = SentenceEncoder(model)
        for size, overlap in SIZES:
            chunks = load_chunks(size=size, overlap=overlap)
            metrics = ev.retrieval_metrics(cases, Retriever(chunks, encoder=encoder).dense)
            rows.append({"Modèle": model.split("/")[-1], "Mots": size, "Passages": len(chunks),
                         "Recall@5": f"{metrics['recall']:.2f}", "MRR": f"{metrics['mrr']:.2f}",
                         "Passage@5": f"{metrics['answer_recall']:.2f}"})
            print(rows[-1])
    table = ev.to_markdown(rows)
    config.RESULTS_DIR.mkdir(exist_ok=True)
    (config.RESULTS_DIR / "retrieval_comparison.md").write_text(table, encoding="utf-8")
    print("\n" + table)


if __name__ == "__main__":
    main()
