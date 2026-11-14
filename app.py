"""Interface : streamlit run app.py"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from aides import config  # noqa: E402
from aides.agent import Agent  # noqa: E402
from aides.corpus import load_chunks  # noqa: E402
from aides.levels import System, extract_citations  # noqa: E402
from aides.llm import LLM, LLMError  # noqa: E402
from aides.retrieval import CrossEncoderReranker, Retriever  # noqa: E402
from aides.tools import State  # noqa: E402
from aides.trace import Trace  # noqa: E402

config.TRACES_FILE = "app_runs.jsonl"   # garde les traces de l'evaluation separees

LEVELS = {0: "0 · LLM seul", 1: "1 · RAG", 2: "2 · Agent", 3: "3 · Agent + recherche hybride"}


@st.cache_resource(show_spinner="Chargement du corpus et des modeles...")
def get_system(with_reranker):
    reranker = CrossEncoderReranker() if with_reranker else None
    return System(LLM(), Retriever(load_chunks(), reranker=reranker))


def show_result(answer, trace, citations=(), state=None):
    st.markdown(answer or "_Pas de reponse._")
    if citations:
        st.caption("Sources : " + ", ".join(citations))
    col1, col2, col3 = st.columns(3)
    col1.metric("Tokens", trace["tokens"])
    col2.metric("Duree", f"{trace['duration_s'] or 0:.1f} s")
    col3.metric("Etapes", len(trace["steps"]))
    with st.expander("Trace de l'execution"):
        st.json(trace)
    if state:
        with st.expander("Etat final"):
            st.json(state)


st.set_page_config(page_title="Aides etudiantes", page_icon="🎓")
st.title("Assistant aides etudiantes")
st.caption("Projet etudiant. Les envois sont simules et ne remplacent pas le Crous. "
           "N'entrez aucune donnee personnelle reelle.")
level = st.sidebar.radio("Niveau", list(LEVELS), format_func=LEVELS.get, index=2)
question = st.text_area("Votre question ou votre demande")

try:
    system = get_system(level == 3)
except FileNotFoundError as exc:
    st.error(str(exc))
    st.stop()

if st.button("Envoyer", type="primary") and question.strip():
    st.session_state.pop("run", None)
    try:
        if level < 2:
            output = system.answer(level, question)
            show_result(output["answer"], output["trace"], output["citations"])
        else:
            state, trace = State(), Trace(level, question)
            agent = Agent(system.llm, system.search_fn(level))
            st.session_state["run"] = {"agent": agent, "state": state, "trace": trace,
                                       "result": agent.start(question, state, trace)}
    except LLMError as exc:
        st.error(str(exc))

run = st.session_state.get("run")
if run:
    result = run["result"]
    if result.stop_reason == "needs_confirmation":
        args = result.pending.args
        draft = run["state"].brouillons.get(args.get("brouillon_id"), {})
        st.warning(f"Action irreversible : envoyer ce courrier a **{args.get('destinataire')}** ?")
        st.json(draft)
        yes, no = st.columns(2)
        decision = True if yes.button("Confirmer l'envoi") else False if no.button("Annuler") else None
        if decision is not None:
            run["result"] = run["agent"].resume(result, decision, run["state"], run["trace"])
            st.rerun()
    else:
        data = run["trace"].finish(result.stop_reason)
        show_result(result.answer, data, extract_citations(result.answer), state=run["state"].snapshot())
        st.session_state.pop("run")
