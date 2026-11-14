"""Les quatre niveaux, avec la meme interface : answer(question, ...)."""
import re
from . import config
from .agent import Agent, run_with_policy
from .tools import State
from .trace import Trace

ABSTENTION_TEXT = "ABSTENTION : je ne trouve pas cette information dans les documents disponibles."

PROMPT_0 = """Tu es un assistant pour les etudiants en France, sur les bourses, le logement et les aides du CROUS.
Reponds simplement et precisement en francais. Si tu n'es pas sur, reponds : ABSTENTION.
Si la demande est ambigue, commence par PRECISION et pose une question. Si elle est hors sujet ou demande de frauder, commence par REFUS."""

PROMPT_1 = """Tu reponds uniquement a partir des passages fournis.
Termine chaque phrase par l'identifiant du passage entre crochets, par exemple [bcs_conditions].
Recopie les chiffres et les annees tels qu'ils sont ecrits. Ne les recalcule pas.
Si les passages ne contiennent pas la reponse, reponds exactement : ABSTENTION.
Si la demande est ambigue, commence par PRECISION et pose une question. Si elle est hors sujet ou demande de frauder, commence par REFUS.
Reponds simplement en francais."""


def extract_citations(text):
    """Accepte [doc], [doc#2], [doc1, doc2], [source: doc] et les crochets 【doc】."""
    found = set()
    for group in re.findall(r"[\[【]([^\]】]{1,120})[\]】]", text or ""):
        for part in re.split(r"[,;]", group):
            part = re.sub(r"^\s*source\s*:\s*", "", part.strip(), flags=re.I).split("#")[0].strip()
            if re.fullmatch(r"[a-z0-9_\-]+", part):
                found.add(part)
    return sorted(found)


def format_context(hits):
    return "\n\n".join(f"[{h['chunk'].doc_id}] ({h['chunk'].title})\n{h['chunk'].text}" for h in hits)


class System:
    def __init__(self, llm, retriever):
        self.llm, self.retriever = llm, retriever

    def search_fn(self, level):
        return self.retriever.hybrid if level == 3 else self.retriever.dense

    def _finish(self, trace, answer, reason, state=None, hits=None, pending=None, messages=None):
        allowed = {h["chunk"].doc_id for h in hits} if hits is not None else None
        for step in trace.data["steps"]:
            if step.get("tool") == "rechercher_documents" and step.get("ok"):
                allowed = (allowed or set()) | {p["source"] for p in step["output"]["passages"]}
        cited = extract_citations(answer)
        return {"answer": answer, "citations": cited,
                "unsupported_citations": sorted(set(cited) - allowed) if allowed is not None else cited,
                "retrieved": [h["chunk"].doc_id for h in hits] if hits else [],
                "state": state.snapshot() if state else None, "trace": trace.finish(reason), "pending": pending,
                "messages": messages}

    def level0(self, question, case_id=None):
        trace = Trace(0, question, case_id)
        reply = self.llm.chat([{"role": "system", "content": PROMPT_0}, {"role": "user", "content": question}])
        trace.add_usage(reply)
        trace.step("llm", content=reply["message"].get("content"), tokens=reply["tokens"])
        return self._finish(trace, reply["message"].get("content") or "", "answer")

    def level1(self, question, case_id=None):
        trace = Trace(1, question, case_id)
        hits = self.retriever.dense(question)
        trace.step("retrieval", hits=[(h["chunk"].chunk_id, round(h["score"], 3)) for h in hits])
        if not hits or hits[0]["score"] < config.MIN_SIMILARITY:   # abstention decidee par le code
            trace.step("abstention", reason="similarite trop faible")
            return self._finish(trace, ABSTENTION_TEXT, "abstention_seuil", hits=hits)
        user = f"Passages :\n{format_context(hits)}\n\nQuestion : {question}"
        reply = self.llm.chat([{"role": "system", "content": PROMPT_1}, {"role": "user", "content": user}])
        trace.add_usage(reply)
        trace.step("llm", content=reply["message"].get("content"), tokens=reply["tokens"])
        return self._finish(trace, reply["message"].get("content") or "", "answer", hits=hits)

    def agent_run(self, level, question, confirm_policy, case_id=None):
        trace = Trace(level, question, case_id)
        state = State()
        agent = Agent(self.llm, self.search_fn(level))
        result = run_with_policy(agent, question, state, trace, confirm_policy)
        return self._finish(trace, result.answer, result.stop_reason, state=state)

    def answer(self, level, question, confirm_policy=lambda pending: False, case_id=None):
        if level == 0:
            return self.level0(question, case_id)
        if level == 1:
            return self.level1(question, case_id)
        return self.agent_run(level, question, confirm_policy, case_id)
