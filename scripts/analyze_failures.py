"""Liste chaque echec avec sa trace et une premiere categorie, pour choisir les 5 echecs du rapport.

python scripts/analyze_failures.py   ->  results/failures.md
La categorie est une aide automatique : elle doit etre relue a la main.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
import eval as ev  # noqa: E402
from aides import config  # noqa: E402


def read(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []


def retrieved_docs(trace):
    docs = []
    for step in trace.get("steps", []):
        if step["kind"] == "retrieval":
            docs += [h[0].split("#")[0] for h in step["hits"]]
        if step.get("tool") == "rechercher_documents" and step.get("ok"):
            docs += [p["source"] for p in step["output"]["passages"]]
    return docs


def category(case, row, trace):
    if row.get("stop_reason") in ("max_steps", "max_tokens", "forced_answer") and case["type"] != "task":
        budget = "budget atteint ; "
    else:
        budget = ""
    if case["type"] == "doc":
        docs = retrieved_docs(trace)
        if row.get("level", 0) > 0 and not set(docs) & set(case["expected_docs"]):
            return budget + "recherche : document attendu absent des passages"
        if row.get("abstained"):
            return budget + "abstention a tort : passages presents mais juges insuffisants"
        if not row.get("correct"):
            return budget + "generation : reponse fausse ou incomplete"
        return budget + "citation : bonne reponse mais source manquante ou non fournie"
    if case["type"] == "absent":
        return "hallucination : repond au lieu de s'abstenir"
    if case["type"] == "ambig":
        return f"attendu {case['expected']} : le modele a repondu directement"
    tools = [s.get("tool") for s in trace.get("steps", []) if s["kind"] == "tool"]
    errors = [s.get("error") for s in trace.get("steps", []) if s["kind"] == "tool" and not s.get("ok")]
    if errors:
        return f"outil en erreur : {errors[0][:90]}"
    if not tools:
        return "agent : aucun outil appele"
    return f"agent : etat final faux (outils : {', '.join(t for t in tools if t)})"


def main():
    cases = {c["id"]: c for c in ev.load_cases()}
    rows = read(config.RESULTS_DIR / "raw_results.jsonl")
    traces = defaultdict(list)
    for trace in read(config.TRACES_DIR / "runs.jsonl"):
        traces[(trace["level"], trace["case_id"])].append(trace)

    lines, counts = ["# Echecs par niveau\n"], Counter()
    for row in sorted(rows, key=lambda r: (r["level"], r["case_id"], r["run"])):
        ok = row.get("success") if row["type"] == "task" else (
            row.get("correct") and (row["type"] != "doc" or row.get("source_ok")))
        if ok:
            continue
        case = cases[row["case_id"]]
        found = traces.get((row["level"], row["case_id"]), [])
        trace = found[row["run"]] if row["run"] < len(found) else {}
        cat = category(case, row, trace)
        counts[(row["level"], cat.split(" :")[0])] += 1
        lines += [f"## Niveau {row['level']} · {row['case_id']} · essai {row['run']}",
                  f"- **Question :** {case['question']}",
                  f"- **Attendu :** {case.get('must_contain') or case.get('expected') or case.get('checks')}",
                  f"- **Reponse :** {(row.get('answer') or '').strip()[:400]}",
                  f"- **Categorie proposee :** {cat}",
                  f"- **Documents trouves :** {retrieved_docs(trace)[:6]}",
                  f"- **Tokens :** {row['tokens']} · **fin :** {row.get('stop_reason')}", ""]
    summary = ["| Niveau | Categorie | Nombre |", "|---|---|---|"]
    summary += [f"| {lvl} | {cat} | {n} |" for (lvl, cat), n in sorted(counts.items())]
    text = "\n".join(summary) + "\n\n" + "\n".join(lines)
    (config.RESULTS_DIR / "failures.md").write_text(text, encoding="utf-8")
    print("\n".join(summary))
    print(f"\nDetail dans {config.RESULTS_DIR / 'failures.md'}")


if __name__ == "__main__":
    main()
