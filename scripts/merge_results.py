"""Fusionne les resultats de deux ordinateurs (par exemple niveau 2 et niveau 3).

python scripts/merge_results.py chemin/vers/autre/aides-etudiantes
Les lignes deja presentes (meme niveau, cas et essai) ne sont pas dupliquees.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []


def main():
    other = Path(sys.argv[1]).resolve()
    raw_path = ROOT / "results" / "raw_results.jsonl"
    rows = read(raw_path)
    seen = {(r["level"], r["case_id"], r["run"]) for r in rows}
    added = [r for r in read(other / "results" / "raw_results.jsonl") if (r["level"], r["case_id"], r["run"]) not in seen]
    raw_path.parent.mkdir(exist_ok=True)
    with open(raw_path, "a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in added)

    trace_path = ROOT / "traces" / "runs.jsonl"
    known = {t["run_id"] for t in read(trace_path)}
    traces = [t for t in read(other / "traces" / "runs.jsonl") if t["run_id"] not in known]
    trace_path.parent.mkdir(exist_ok=True)
    with open(trace_path, "a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(t, ensure_ascii=False) + "\n" for t in traces)
    print(f"{len(added)} resultats et {len(traces)} traces ajoutes. Lancez : python eval.py --report-only")


if __name__ == "__main__":
    main()
