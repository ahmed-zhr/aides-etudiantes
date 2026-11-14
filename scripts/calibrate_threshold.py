"""Compare le meilleur score de recherche selon le type de cas, sans appeler le LLM."""
import sys
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
import eval as ev  # noqa: E402
from aides.corpus import load_chunks  # noqa: E402
from aides.retrieval import Retriever  # noqa: E402


def main():
    retriever = Retriever(load_chunks())
    scores = {"doc": [], "absent": [], "ambig": []}
    for case in ev.load_cases():
        if case["type"] in scores:
            best = retriever.dense(case["question"], k=1)[0]["score"]
            scores[case["type"]].append((round(best, 3), case["id"]))
    for kind, values in scores.items():
        numbers = [v for v, _ in values]
        print(f"{kind:7} min {min(numbers):.3f} | mediane {median(numbers):.3f} | max {max(numbers):.3f}")
    low_doc = sorted(scores["doc"])[:3]
    high_other = sorted(scores["absent"] + scores["ambig"], reverse=True)[:3]
    print("Questions valides les plus basses :", low_doc)
    print("Absentes ou ambigues les plus hautes :", high_other)


if __name__ == "__main__":
    main()
