"""Boucle de l'agent ecrite sans framework : le composant exige par le sujet.

Elle est bornee en etapes et en tokens, renvoie les erreurs d'outils au modele,
et s'arrete sur toute action irreversible pour demander une confirmation.
"""
import json
from dataclasses import dataclass, field
from . import config, tools as T
from .llm import ToolUseFailed

SYSTEM = """Tu es un assistant qui aide les etudiants en France pour leurs aides financieres et leur logement.
Regles :
- Pour toute regle, date ou montant, utilise rechercher_documents. Termine chaque phrase par l'identifiant du champ source entre crochets, par exemple [bcs_conditions]. N'ecris jamais le mot source entre crochets.
- Recopie les chiffres des passages. Ne les recalcule pas et ne deduis pas d'annee.
- Fais une seule recherche si les passages suffisent, puis reponds.
- Si les documents ne contiennent pas la reponse, reponds exactement : ABSTENTION, puis explique que tu ne sais pas.
- Pour les calculs, utilise toujours les outils, jamais ton calcul mental.
- Si une demande est ambigue ou s'il manque une information, pose une question de precision au lieu de deviner. Commence alors par : PRECISION.
- Si la demande est hors sujet, ou demande de frauder, commence par : REFUS, sans faire d'appel d'outil.
- Avant une demande de bourse, appelle verifier_criteres. N'envoie rien si les criteres ne sont pas remplis.
- N'invente jamais de donnee sur l'utilisateur. N'envoie jamais rien sans passer par envoyer_demande.
- Reponds en francais, simplement."""


@dataclass
class Pending:
    """Action irreversible en attente de la decision de l'utilisateur."""
    call_id: str
    name: str
    args: dict


@dataclass
class AgentResult:
    answer: str
    stop_reason: str
    pending: Pending | None = None
    messages: list = field(default_factory=list)


class Agent:
    def __init__(self, llm, search_fn, max_steps=config.MAX_STEPS, max_tokens=config.MAX_RUN_TOKENS):
        self.llm, self.search_fn = llm, search_fn
        self.max_steps, self.max_tokens = max_steps, max_tokens

    def start(self, question, state, trace):
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]
        return self._loop(messages, state, trace, steps_done=0)

    def resume(self, result, decision, state, trace):
        """Reprend apres la decision de l'utilisateur. decision: True (confirme) ou False."""
        call = result.pending
        trace.step("confirmation", tool=call.name, args=call.args, confirmed=decision)
        if decision:
            content = self._execute(call.name, call.args, state, trace, confirmed=True)
        else:
            content = json.dumps({"statut": "annule par l'utilisateur", "consigne": "Ne pas reessayer."},
                                 ensure_ascii=False)
        messages = result.messages + [{"role": "tool", "tool_call_id": call.call_id, "content": content}]
        steps_done = sum(step["kind"] == "llm" for step in trace.data["steps"])
        return self._loop(messages, state, trace, steps_done=steps_done)

    def _execute(self, name, args, state, trace, confirmed=False):
        try:
            output = T.run_tool(name, args, state, search_fn=self.search_fn, confirmed=confirmed)
            trace.step("tool", tool=name, args=args, ok=True, output=output)
            return json.dumps(output, ensure_ascii=False)
        except T.ToolError as exc:
            trace.step("tool", tool=name, args=args, ok=False, error=str(exc))
            return json.dumps({"erreur": str(exc)}, ensure_ascii=False)

    def _loop(self, messages, state, trace, steps_done):
        for step in range(steps_done, self.max_steps):
            if step == self.max_steps - 1 or trace.data["tokens"] >= 0.7 * self.max_tokens:
                return self._forced_answer(messages, trace)
            try:
                reply = self.llm.chat(messages, tools=T.openai_tools())
            except ToolUseFailed as exc:
                trace.step("llm_error", error=str(exc))
                return self._forced_answer(messages, trace)
            trace.add_usage(reply)
            message = reply["message"]
            calls = message.get("tool_calls") or []
            trace.step("llm", content=message.get("content"), tool_calls=[c["function"]["name"] for c in calls],
                       tokens=reply["tokens"], latency=round(reply["latency"], 3))
            if not calls:
                return AgentResult(message.get("content") or "", "answer", messages=messages)
            messages = messages + [{"role": "assistant", "content": message.get("content") or "", "tool_calls": calls}]
            pending = None
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    content = json.dumps({"erreur": "Arguments JSON invalides."}, ensure_ascii=False)
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
                    continue
                if name == "envoyer_demande" and isinstance(args.get("destinataire"), str):
                    args["destinataire"] = args["destinataire"].strip().lower()
                if name in T.SCHEMAS and T.effect_of(name) == T.IRREVERSIBLE:
                    gate_error = self._check_gate(args, state)
                    if gate_error:         # inutile de deranger l'utilisateur si le code refuse deja
                        state.refus_envoi.append(gate_error)
                        trace.step("tool", tool=name, args=args, ok=False, error=gate_error)
                        content = json.dumps({"erreur": gate_error}, ensure_ascii=False)
                        messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
                        continue
                    if pending:            # une seule action irreversible a la fois
                        content = json.dumps({"erreur": "Une seule action irreversible a la fois."}, ensure_ascii=False)
                        messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
                        continue
                    pending = Pending(call["id"], name, args)
                    continue
                content = self._execute(name, args, state, trace)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
            if pending:
                return AgentResult("", "needs_confirmation", pending=pending, messages=messages)
        return self._forced_answer(messages, trace)

    def _forced_answer(self, messages, trace):
        """Le modele conclut sans outil. L'historique est mis a plat en texte, car certains
        modeles tentent encore un appel d'outil s'ils voient des messages d'outils."""
        results = "\n\n".join(m["content"] for m in messages if m["role"] == "tool")
        flat = [messages[0], messages[1],
                {"role": "user", "content": f"Resultats deja obtenus :\n{results}\n\n"
                                            "Reponds maintenant avec ces resultats, en citant [source]. "
                                            "S'ils ne contiennent pas la reponse, reponds ABSTENTION."}]
        reply = self.llm.chat(flat)
        trace.add_usage(reply)
        content = reply["message"].get("content") or ""
        trace.step("llm", content=content, tool_calls=[], tokens=reply["tokens"], forced=True)
        return AgentResult(content, "forced_answer", messages=messages)

    @staticmethod
    def _check_gate(args, state):
        try:
            T.validate_args("envoyer_demande", args)
            T.check_send_rules(state, args["brouillon_id"], args["destinataire"])
            return None
        except T.ToolError as exc:
            return str(exc)


def run_with_policy(agent, question, state, trace, confirm_policy):
    """Execution complete. confirm_policy(pending) decide : l'interface ou un test."""
    result = agent.start(question, state, trace)
    for _ in range(4):
        if result.stop_reason != "needs_confirmation":
            break
        result = agent.resume(result, confirm_policy(result.pending), state, trace)
    return result
