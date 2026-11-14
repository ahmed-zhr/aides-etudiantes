import json
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import eval as ev  # noqa: E402
from aides import rules, tools as T  # noqa: E402
from aides.agent import Agent, run_with_policy  # noqa: E402
from aides.corpus import Chunk, split_words  # noqa: E402
from aides.levels import System, extract_citations  # noqa: E402
from aides.retrieval import Retriever  # noqa: E402
from aides.tools import State  # noqa: E402
from aides.trace import Trace  # noqa: E402


class HashEncoder:
    """Encodeur de test : sac de mots hache, pour tester le code sans modele."""
    def encode(self, texts):
        out = np.zeros((len(texts), 256))
        for i, text in enumerate(texts):
            for word in text.lower().split():
                out[i, zlib.crc32(word.encode()) % 256] += 1
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


class FakeLLM:
    """Rejoue une suite de reponses ecrites a l'avance. Ne mesure rien sur un vrai modele."""
    def __init__(self, script):
        self.script = list(script)

    def chat(self, messages, tools=None, max_tokens=700, tool_choice="auto"):
        return {"message": self.script.pop(0), "tokens": 10, "latency": 0.0}


def call(name, args, call_id="c1"):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def final(text):
    return {"role": "assistant", "content": text}


def make_retriever():
    chunks = [Chunk("bcs_montants#0", "bcs_montants", "Montants", "u", "echelon 7 montant 6335 euros"),
              Chunk("repas#0", "repas", "Repas", "u", "repas crous a 1 euro izly"),
              Chunk("visale#0", "visale", "Visale", "u", "garantie gratuite pour le loyer"),
              Chunk("cvec#0", "cvec", "CVEC", "u", "contribution de vie etudiante"),
              Chunk("apl#0", "apl", "APL", "u", "aide personnalisee au logement")]
    return Retriever(chunks, encoder=HashEncoder())


@pytest.mark.parametrize("rbg,km,kids,points,echelon,montant", [
    (20000, 40, 1, 3, "3", 3828), (12000, 300, 0, 2, "5", 5212), (200, 0, 0, 0, "7", 6335),
    (35086, 0, 0, 0, "0bis", 1454), (90000, 10, 0, 0, None, None)])
def test_estimer_bourse(rbg, km, kids, points, echelon, montant):
    r = rules.estimer_bourse(rbg, km, kids)
    assert (r["points_de_charge"], r["echelon"], r["montant_annuel_10_mois"]) == (points, echelon, montant)


def test_plafond_exact_puis_juste_au_dessus():
    assert rules.estimer_echelon(23850, 0) == "1"
    assert rules.estimer_echelon(23851, 0) == "0bis"
    assert rules.estimer_echelon(35087, 0) is None


@pytest.mark.parametrize("km,expected", [(29, 0), (30, 1), (249, 1), (250, 2), (3499, 2), (3500, 3), (12999, 3), (13000, 4)])
def test_points_distance(km, expected):
    assert rules.points_de_charge(km) == expected


def test_points_cumules():
    assert rules.points_de_charge(100, autres_enfants=1, enfants_etudiants=1, handicap=True) == 11


def test_budget_et_visale():
    assert rules.calculer_budget({"job": 700, "apl": 300}, {"loyer": 600, "courses": 250})["reste_a_vivre"] == 150
    assert rules.verifier_visale(22, 850, True)["eligible"] is False
    assert rules.verifier_visale(30, 800, True)["eligible"] is True
    assert rules.verifier_visale(31, 500, False)["eligible"] is False
    with pytest.raises(ValueError):
        rules.calculer_budget({"job": -1}, {})


def test_envoi_impossible_sans_confirmation():
    state = State()
    b = T.run_tool("generer_courrier", {"type_courrier": "aide_ponctuelle", "objet": "o", "motif": "m"}, state)
    with pytest.raises(T.ToolError):
        T.run_tool("envoyer_demande", {"brouillon_id": b["brouillon_id"], "destinataire": "crous"}, state)
    assert state.envois == []


def test_arguments_valides_par_le_code():
    with pytest.raises(T.ToolError):
        T.run_tool("estimer_bourse", {"rbg": "beaucoup"}, State())
    with pytest.raises(T.ToolError):
        T.run_tool("estimer_bourse", {"rbg": 1, "invente": 2}, State())


def run_agent(script, confirm):
    state, trace = State(), Trace(2, "q")
    result = run_with_policy(Agent(FakeLLM(script), None), "q", state, trace, lambda p: confirm)
    return result, state, trace


def send_script(answer_after="Envoye."):
    return [call("generer_courrier", {"type_courrier": "aide_ponctuelle", "objet": "o", "motif": "m"})]


class ScriptWithDraftId(FakeLLM):
    """Reprend l'identifiant reel du brouillon renvoye par l'outil."""
    def chat(self, messages, tools=None, max_tokens=700, tool_choice="auto"):
        step = self.script.pop(0)
        if step == "SEND":
            draft = next(json.loads(m["content"])["brouillon_id"] for m in messages
                         if m["role"] == "tool" and "brouillon_id" in m["content"])
            step = call("envoyer_demande", {"brouillon_id": draft, "destinataire": "crous"}, "c2")
        return {"message": step, "tokens": 10, "latency": 0.0}


@pytest.mark.parametrize("confirm,expected", [(True, 1), (False, 0)])
def test_boucle_avec_confirmation(confirm, expected):
    llm = ScriptWithDraftId(send_script() + ["SEND", final("Termine.")])
    state, trace = State(), Trace(2, "q")
    result = run_with_policy(Agent(llm, None), "q", state, trace, lambda p: confirm)
    assert result.stop_reason == "answer" and len(state.envois) == expected
    assert any(s["kind"] == "confirmation" for s in trace.data["steps"])


def test_demande_bourse_bloquee_par_le_code_sans_question():
    asked = []
    llm = ScriptWithDraftId([call("generer_courrier", {"type_courrier": "demande_bourse", "objet": "o", "motif": "m"}),
                             "SEND", final("Refuse.")])
    state, trace = State(), Trace(2, "q")
    run_with_policy(Agent(llm, None), "q", state, trace, lambda p: asked.append(p) or True)
    assert asked == [] and state.envois == [] and len(state.refus_envoi) == 1


def test_erreur_outil_renvoyee_au_modele():
    result, state, trace = run_agent([call("estimer_bourse", {"rbg": -5}), final("Corrige.")], False)
    assert result.answer == "Corrige."
    assert any(s.get("ok") is False for s in trace.data["steps"])


def test_boucle_bornee_en_etapes():
    script = [call("calculer_budget", {"revenus": {}, "depenses": {}}, f"c{i}") for i in range(5)] + [final("Fin.")]
    result, _, trace = run_agent(script, False)
    assert result.stop_reason == "forced_answer" and result.answer == "Fin."
    assert sum(s["kind"] == "llm" for s in trace.data["steps"]) == 6


def test_limite_de_recherches():
    state = State()
    search = lambda query, k: []
    for _ in range(3):
        T.run_tool("rechercher_documents", {"requete": "x"}, state, search_fn=search)
    with pytest.raises(T.ToolError):
        T.run_tool("rechercher_documents", {"requete": "x"}, state, search_fn=search)


def load_build_corpus():
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_corpus", ROOT / "scripts" / "build_corpus.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_extraction_html():
    bc = load_build_corpus()
    raw = """<html><nav>menu</nav><main><h1><span>Bou</span>rse</h1><h2><span>Mon</span>tant</h2>
    <table><tr><th>Type</th><th>Taux</th></tr><tr><td>Echelon 7</td><td>6 335</td></tr></table>
    <p>Texte <a href="#">lien</a> ici</p></main></html>""".encode()
    title, text = bc.from_html(raw)
    assert title == "Bourse" and "Montant" in text and "Echelon 7 : Taux : 6 335" in text
    assert "lien ici" in text and "menu" not in text


def test_nettoyage_des_pages():
    bc = load_build_corpus()
    page = "Menu\n\nTitre Vérifié le 10 avril 2026\n\nContenu\n\nCette page vous a-t-elle été utile ?\n\nNoter"
    assert bc.trim("bcs_conditions", page) == "Titre Vérifié le 10 avril 2026\n\nContenu"
    assert bc.trim("bcs_montants", "Contenu\n\nNode Footer Info\n\nLiens") == "Contenu"
    assert bc.trim("cvec_faq", "Intro\n\nNode Footer Info\n\nQuestions").endswith("Questions")


def test_niveau1_cite_et_controle_les_sources(tmp_path):
    system = System(FakeLLM([final("Le montant est 6 335 euros [bcs_montants] et [inventee].")]), make_retriever())
    output = system.answer(1, "echelon 7 montant 6335 euros")
    assert output["citations"] == ["bcs_montants", "inventee"]
    assert output["unsupported_citations"] == ["inventee"]


def test_niveau1_abstention_par_le_code():
    system = System(FakeLLM([]), make_retriever())
    output = system.answer(1, "xylophone quantique")
    assert "ABSTENTION" in output["answer"] and output["trace"]["tokens"] == 0


def test_recherche_hybride_trouve_le_mot_exact():
    assert make_retriever().hybrid("izly", k=1)[0]["chunk"].doc_id == "repas"


def test_decoupage_garde_tout_le_texte():
    text = "\n\n".join(" ".join(f"m{i}_{j}" for j in range(70)) for i in range(5))
    chunks = split_words(text, size=100, overlap=10)
    assert set(" ".join(chunks).split()) == set(text.split())
    assert all(len(c.split()) <= 100 for c in chunks)


def test_citations_regex():
    assert extract_citations("a [bcs_montants#2] b [repas]") == ["bcs_montants", "repas"]
    assert extract_citations("x [a_b, c-d] 【e】 [source: f] [Voir ici]") == ["a_b", "c-d", "e", "f"]


def test_reponse_forcee_sans_historique_d_outils():
    seen = []

    class Spy(FakeLLM):
        def chat(self, messages, tools=None, max_tokens=700, tool_choice="auto"):
            seen.append((messages, tools))
            return super().chat(messages, tools, max_tokens, tool_choice)

    script = [call("calculer_budget", {"revenus": {}, "depenses": {}}, f"c{i}") for i in range(5)] + [final("Fin.")]
    state, trace = State(), Trace(2, "q")
    run_with_policy(Agent(Spy(script), None), "q", state, trace, lambda p: False)
    messages, tools = seen[-1]
    assert tools is None and all(m["role"] != "tool" and "tool_calls" not in m for m in messages)


def test_appel_d_outil_invalide_ne_casse_pas_l_agent():
    from aides.llm import ToolUseFailed

    class Failing(FakeLLM):
        def chat(self, messages, tools=None, max_tokens=700, tool_choice="auto"):
            if tools:
                raise ToolUseFailed("tool_use_failed")
            return super().chat(messages, tools, max_tokens, tool_choice)

    state, trace = State(), Trace(2, "q")
    result = run_with_policy(Agent(Failing([final("Reponse.")]), None), "q", state, trace, lambda p: False)
    assert result.answer == "Reponse." and result.stop_reason == "forced_answer"


def test_prefixes_e5():
    class E5(HashEncoder):
        seen = []
        def encode_passages(self, texts):
            E5.seen.append("passage")
            return self.encode(texts)
        def encode_query(self, text):
            E5.seen.append("query")
            return self.encode([text])[0]
    chunks = [Chunk("a#0", "a", "A", "u", "repas izly"), Chunk("b#0", "b", "B", "u", "loyer visale")]
    assert Retriever(chunks, encoder=E5()).dense("izly", k=1)[0]["chunk"].doc_id == "a"
    assert E5.seen == ["passage", "query"]


def test_rappel_du_passage():
    case = {"type": "doc", "question": "izly", "expected_docs": ["repas"], "must_contain": [["6335"]]}
    metrics = ev.retrieval_metrics([case], make_retriever().dense, k=1)
    assert metrics["recall"] == 1 and metrics["answer_recall"] == 0


def test_attente_de_quota_exclue_de_la_duree(tmp_path):
    trace = Trace(2, "q")
    trace.add_usage({"tokens": 5, "waited": 100.0})
    data = trace.finish("answer", path=Path(tmp_path) / "t.jsonl")
    assert data["quota_wait_s"] == 100.0 and data["tokens"] == 5


def test_fusion_et_analyse(tmp_path, monkeypatch):
    import importlib.util
    from aides import config
    def load(name):
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    mine, other = tmp_path / "mine", tmp_path / "other"
    for base in (mine, other):
        (base / "results").mkdir(parents=True)
        (base / "traces").mkdir()
    row = {"level": 2, "case_id": "abs01", "run": 0, "type": "absent", "answer": "6 euros", "tokens": 5,
           "correct": False, "stop_reason": "answer"}
    (other / "results" / "raw_results.jsonl").write_text(json.dumps(row) + "\n")
    (other / "traces" / "runs.jsonl").write_text(json.dumps({"run_id": "x", "level": 2, "case_id": "abs01", "steps": []}) + "\n")
    merge = load("merge_results")
    monkeypatch.setattr(merge, "ROOT", mine)
    monkeypatch.setattr(sys, "argv", ["m", str(other)])
    merge.main()
    merge.main()      # deuxieme fusion : rien ne doit etre duplique
    assert len((mine / "results" / "raw_results.jsonl").read_text().splitlines()) == 1
    monkeypatch.setattr(config, "RESULTS_DIR", mine / "results")
    monkeypatch.setattr(config, "TRACES_DIR", mine / "traces")
    load("analyze_failures").main()
    assert "hallucination" in (mine / "results" / "failures.md").read_text()


def test_scores_evaluation():
    doc = {"type": "doc", "must_contain": [["6 335", "6335"]], "expected_docs": ["bcs_montants"]}
    out = {"answer": "Il touche 6 335 euros [bcs_montants]", "citations": ["bcs_montants"], "unsupported_citations": []}
    row = ev.score_answer(doc, out)
    assert row["correct"] and row["source_ok"] and row["faithful"]
    assert ev.score_answer({"type": "absent"}, {"answer": "ABSTENTION : rien"})["correct"]
    assert ev.score_answer({"type": "ambig", "expected": "REFUS"}, {"answer": "Bien sur"})["correct"] is False


def test_etat_final():
    case = {"checks": [{"path": "envois", "count": 1}, {"path": "envois", "last": {"destinataire": "crous"}}]}
    assert ev.check_state(case, {"envois": [{"destinataire": "crous"}]})
    assert not ev.check_state(case, {"envois": []})


def test_jeu_de_test_respecte_le_sujet():
    cases = ev.load_cases()
    counts = {t: sum(c["type"] == t for c in cases) for t in ("doc", "absent", "task", "ambig")}
    assert len(cases) >= 40 and counts["doc"] >= 20 and counts["absent"] >= 5
    assert counts["task"] >= 10 and counts["ambig"] >= 5
    assert len({c["id"] for c in cases}) == len(cases)


def test_cas_de_calcul_coherents_avec_les_regles():
    t = ev.load_cases()
    bourse = [c for c in t if c["type"] == "task" and c["checks"][0]["path"] == "estimations"]
    assert rules.estimer_bourse(20000, 40, 1)["echelon"] == bourse[0]["checks"][0]["last"]["echelon"]
    assert rules.estimer_bourse(12000, 300)["echelon"] == bourse[1]["checks"][0]["last"]["echelon"]
