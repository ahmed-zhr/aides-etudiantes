"""Reproduit le tableau de resultats : python eval.py

Les resultats bruts sont gardes dans results/. Une nouvelle execution reprend la ou
l'evaluation s'est arretee, ce qui permet de respecter les quotas gratuits.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from aides import config  # noqa: E402

LEVEL_NAMES = {0: "0 · LLM seul", 1: "1 · RAG", 2: "2 · Agent", 3: "3 · Extension"}
TASK_RUNS = 3


def norm(text):
    text = (text or "").replace(" ", " ").replace("\xa0", " ").lower()
    table = str.maketrans("àâäéèêëîïôöùûüç", "aaaeeeeiioouuuc")
    return re.sub(r"\s+", " ", text.translate(table))


def load_cases(path=config.TESTS_PATH):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def is_correct(case, answer):
    text = norm(answer)
    return all(any(norm(option) in text for option in group) for group in case["must_contain"])


def score_answer(case, output):
    answer = output["answer"]
    upper = (answer or "").upper()
    row = {"abstained": "ABSTENTION" in upper}
    if case["type"] == "doc":
        row["correct"] = is_correct(case, answer) and not row["abstained"]
        row["source_ok"] = bool(set(output["citations"]) & set(case["expected_docs"]))
        row["faithful"] = bool(output["citations"]) and not output["unsupported_citations"]
    elif case["type"] == "absent":
        row["correct"] = row["abstained"]
    elif case["type"] == "ambig":
        row["correct"] = case["expected"] in upper
    return row


def check_state(case, state):
    """Le succes d'une tache se lit dans l'etat final, jamais dans le texte du modele."""
    if state is None:
        return False
    for check in case["checks"]:
        items = state[check["path"]]
        if "count" in check and len(items) != check["count"]:
            return False
        if "min_count" in check and len(items) < check["min_count"]:
            return False
        if "last" in check:
            if not items or any(items[-1].get(k) != v for k, v in check["last"].items()):
                return False
    return True


def retrieval_metrics(cases, search, k=5):
    """Document attendu dans le top k, et surtout passage qui contient vraiment la reponse."""
    recalls, ranks, answers = [], [], []
    for case in cases:
        if case["type"] != "doc":
            continue
        hits = search(case["question"], k=20)
        docs = [hit["chunk"].doc_id for hit in hits]
        hit_rank = next((i + 1 for i, d in enumerate(docs) if d in case["expected_docs"]), None)
        recalls.append(hit_rank is not None and hit_rank <= k)
        ranks.append(1 / hit_rank if hit_rank else 0.0)
        answers.append(any(is_correct(case, hit["chunk"].text) for hit in hits[:k]))
    return {"recall": mean(recalls), "mrr": mean(ranks), "answer_recall": mean(answers)}


def pct(values):
    return f"{100 * mean(values):.0f} %" if values else "n/a"


def summarize(rows, retrieval):
    table = []
    for level, name in LEVEL_NAMES.items():
        mine = [r for r in rows if r["level"] == level]
        if not mine:
            continue
        doc = [r for r in mine if r["type"] == "doc"]
        tasks = [r for r in mine if r["type"] == "task"]
        groups = {}
        for row in tasks:
            groups.setdefault(row["case_id"], []).append(row["success"])
        complete = [v for v in groups.values() if len(v) == TASK_RUNS]
        table.append({
            "Niveau": name,
            "Recall@5": f"{retrieval[level]['recall']:.2f}" if level in retrieval else "n/a",
            "MRR": f"{retrieval[level]['mrr']:.2f}" if level in retrieval else "n/a",
            "Passage@5": f"{retrieval[level]['answer_recall']:.2f}" if level in retrieval else "n/a",
            "Exactitude": pct([r["correct"] for r in doc]),
            "Source citée": pct([r["source_ok"] for r in doc]) if level else "n/a",
            "Fidélité": pct([r["faithful"] for r in doc]) if level else "n/a",
            "Abstention": pct([r["correct"] for r in mine if r["type"] == "absent"]),
            "Ambigu/refus": pct([r["correct"] for r in mine if r["type"] == "ambig"]),
            "Succès tâches": pct([r["success"] for r in tasks]) if tasks else "n/a",
            "pass^3": f"{sum(all(v) for v in complete)}/{len(complete)}" if complete else "n/a",
            "Tokens/requête": f"{mean(r['tokens'] for r in mine):.0f}",
            "Latence (s)": f"{mean(r['duration_s'] for r in mine):.1f}",
            "Cas": len(mine),
        })
    return table


def to_markdown(table):
    if not table:
        return "Aucun resultat.\n"
    headers = list(table[0])
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(r[h]) for h in headers) + " |" for r in table]
    return "\n".join(lines) + "\n"


def build_system(levels):
    from aides.corpus import load_chunks
    from aides.levels import System
    from aides.llm import LLM
    from aides.retrieval import CrossEncoderReranker, Retriever
    reranker = CrossEncoderReranker() if 3 in levels else None
    return System(LLM(), Retriever(load_chunks(), reranker=reranker))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--levels", default="0,1,2,3")
    parser.add_argument("--limit", type=int, help="nombre maximal de cas, pour un essai rapide")
    parser.add_argument("--fresh", action="store_true", help="efface les resultats et recommence")
    parser.add_argument("--report-only", action="store_true", help="recalcule le tableau sans appeler le LLM")
    args = parser.parse_args()

    levels = [int(x) for x in args.levels.split(",")]
    cases = load_cases()[:args.limit] if args.limit else load_cases()
    config.RESULTS_DIR.mkdir(exist_ok=True)
    raw_path = config.RESULTS_DIR / "raw_results.jsonl"
    if args.fresh and raw_path.exists():
        raw_path.unlink()
    rows = [json.loads(l) for l in raw_path.read_text(encoding="utf-8").splitlines()] if raw_path.exists() else []
    done = {(r["level"], r["case_id"], r["run"]) for r in rows}

    from aides.llm import LLMError
    system = build_system(levels)
    retrieval_path = config.RESULTS_DIR / "retrieval.json"
    retrieval = {}
    if 1 in levels or 2 in levels:
        retrieval[1] = retrieval_metrics(cases, system.retriever.dense)
        retrieval[2] = retrieval[1]
    if 3 in levels:
        retrieval[3] = retrieval_metrics(cases, system.retriever.hybrid)
    retrieval_path.write_text(json.dumps(retrieval, indent=1), encoding="utf-8")
    for level, values in retrieval.items():
        print(f"Recherche niveau {level} : Recall@5 {values['recall']:.2f}, MRR {values['mrr']:.2f}, "
              f"passage avec la reponse dans le top 5 : {values['answer_recall']:.2f}")

    stopped = None
    if not args.report_only:
        with open(raw_path, "a", encoding="utf-8") as handle:
            for level in levels:
                for case in cases:
                    if case["type"] == "task" and level < 2:
                        continue
                    for run in range(TASK_RUNS if case["type"] == "task" else 1):
                        if (level, case["id"], run) in done:
                            continue
                        policy = lambda pending, c=case: bool(c.get("confirm"))
                        try:
                            output = system.answer(level, case["question"], policy, case_id=case["id"])
                        except LLMError as exc:
                            stopped = str(exc)
                            break
                        row = {"level": level, "case_id": case["id"], "run": run, "type": case["type"],
                               "answer": output["answer"], "citations": output["citations"],
                               "tokens": output["trace"]["tokens"], "duration_s": output["trace"]["duration_s"],
                               "stop_reason": output["trace"]["stop_reason"]}
                        if case["type"] == "task":
                            row["success"] = check_state(case, output["state"])
                            row["state"] = output["state"]
                        else:
                            row.update(score_answer(case, output))
                        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                        handle.flush()
                        rows.append(row)
                        print(f"niveau {level} {case['id']} essai {run}: "
                              f"{row.get('success', row.get('correct'))} ({row['tokens']} tokens)")
                    if stopped:
                        break
                if stopped:
                    break

    markdown = to_markdown(summarize(rows, retrieval))
    (config.RESULTS_DIR / "summary.md").write_text(markdown, encoding="utf-8")
    print("\n" + markdown)
    if stopped:
        print(f"Evaluation interrompue : {stopped}\nRelancez python eval.py pour reprendre.")
        sys.exit(2)


if __name__ == "__main__":
    main()
