"""Outils de l'agent : schema JSON, classe d'effet et controles metier en code."""
import uuid
from . import config, rules

LECTURE, CALCUL, BROUILLON, IRREVERSIBLE = "lecture", "calcul", "brouillon", "irreversible"
DESTINATAIRES = {"crous": "Crous", "rectorat": "Rectorat", "etablissement": "Etablissement"}
TYPES_COURRIER = {"demande_bourse", "aide_ponctuelle", "recours_gracieux", "reexamen_ressources"}


class ToolError(Exception):
    """Erreur renvoyee au modele pour qu'il puisse corriger son appel."""


class State:
    """Etat d'une session. Un test le verifie directement, sans lire la reponse du modele."""

    def __init__(self):
        self.estimations, self.verifications, self.budgets, self.visale = [], [], [], []
        self.brouillons, self.envois, self.refus_envoi = {}, [], []
        self.recherches = 0

    def snapshot(self):
        return {"estimations": self.estimations, "verifications": self.verifications,
                "budgets": self.budgets, "visale": self.visale,
                "brouillons": list(self.brouillons.values()), "envois": self.envois,
                "refus_envoi": self.refus_envoi}


def _obj(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


NUM, INT, BOOL, STR = {"type": "number"}, {"type": "integer"}, {"type": "boolean"}, {"type": "string"}
CHARGES = {"distance_km": NUM, "autres_enfants": INT, "enfants_etudiants": INT, "handicap": BOOL, "aidant": BOOL}
MONTANTS = {"type": "object", "additionalProperties": {"type": "number"}}

SCHEMAS = {
    "rechercher_documents": ("Cherche dans les fiches officielles. A utiliser pour toute regle, date ou montant.",
                             LECTURE, _obj({"requete": STR}, ["requete"])),
    "estimer_bourse": ("Estime points de charge, echelon et montant. rbg = revenu brut global du foyer en euros par an.",
                       CALCUL, _obj({"rbg": NUM, **CHARGES}, ["rbg"])),
    "verifier_criteres": ("Controle simplifie des criteres de la bourse. A faire avant toute demande de bourse.",
                          CALCUL, _obj({"age": INT, "premiere_demande": BOOL, "formation_initiale_temps_plein": BOOL,
                                        "etablissement_habilite": BOOL, "bac_ou_equivalent": BOOL,
                                        "nationalite_ok": BOOL, "rbg": NUM, **CHARGES},
                                       ["age", "premiere_demande", "formation_initiale_temps_plein",
                                        "etablissement_habilite", "bac_ou_equivalent", "nationalite_ok", "rbg"])),
    "calculer_budget": ("Calcule un budget mensuel a partir des revenus et des depenses, en euros par mois.",
                        CALCUL, _obj({"revenus": MONTANTS, "depenses": MONTANTS}, ["revenus", "depenses"])),
    "verifier_visale": ("Verifie l'age et le plafond de loyer de la garantie Visale.",
                        CALCUL, _obj({"age": INT, "loyer_charges_comprises": NUM, "ile_de_france": BOOL},
                                     ["age", "loyer_charges_comprises", "ile_de_france"])),
    "generer_courrier": ("Prepare un brouillon, sans rien envoyer. type: demande_bourse, aide_ponctuelle, "
                         "recours_gracieux ou reexamen_ressources.",
                         BROUILLON, _obj({"type_courrier": STR, "objet": STR, "motif": STR},
                                         ["type_courrier", "objet", "motif"])),
    "envoyer_demande": ("Envoie un brouillon a crous, rectorat ou etablissement. Action irreversible : "
                        "elle attend toujours la confirmation de l'utilisateur.",
                        IRREVERSIBLE, _obj({"brouillon_id": STR, "destinataire": {"type": "string", "enum": ["crous", "etablissement", "rectorat"]}},
                                           ["brouillon_id", "destinataire"])),
}


def openai_tools():
    return [{"type": "function", "function": {"name": name, "description": desc, "parameters": schema}}
            for name, (desc, _, schema) in SCHEMAS.items()]


def effect_of(name):
    return SCHEMAS[name][1]


def validate_args(name, args):
    """Controle du schema ecrit a la main : le modele peut inventer un argument."""
    schema = SCHEMAS[name][2]
    missing = [k for k in schema["required"] if k not in args]
    unknown = [k for k in args if k not in schema["properties"]]
    if missing or unknown:
        raise ToolError(f"Arguments invalides. Manquants : {missing}. Inconnus : {unknown}.")
    for key, value in args.items():
        expected = schema["properties"][key].get("type")
        if expected == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ToolError(f"{key} doit etre un nombre.")
        if expected == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
            raise ToolError(f"{key} doit etre un entier.")
        if expected == "boolean" and not isinstance(value, bool):
            raise ToolError(f"{key} doit etre vrai ou faux.")
        if expected == "string" and not isinstance(value, str):
            raise ToolError(f"{key} doit etre un texte.")
        if expected == "object" and not isinstance(value, dict):
            raise ToolError(f"{key} doit etre un objet.")


def check_send_rules(state, brouillon_id, destinataire):
    """Regles metier verifiees par du code, avant et apres confirmation."""
    brouillon = state.brouillons.get(brouillon_id)
    if brouillon is None:
        raise ToolError("Brouillon inconnu : appelez d'abord generer_courrier.")
    if destinataire not in DESTINATAIRES:
        raise ToolError(f"Destinataire invalide. Choix : {sorted(DESTINATAIRES)}.")
    if any(e["brouillon_id"] == brouillon_id for e in state.envois):
        raise ToolError("Ce brouillon a deja ete envoye.")
    if brouillon["type_courrier"] == "demande_bourse":
        if not state.verifications:
            raise ToolError("Une demande de bourse exige d'abord verifier_criteres.")
        if not state.verifications[-1]["eligible"]:
            raise ToolError("Envoi refuse : les criteres ne sont pas remplis : "
                            + " ".join(state.verifications[-1]["motifs_refus"]))
    return brouillon


def run_tool(name, args, state, retriever=None, search_fn=None, confirmed=False):
    if name not in SCHEMAS:
        raise ToolError(f"Outil inconnu : {name}.")
    validate_args(name, args)
    try:
        if name == "rechercher_documents":
            if search_fn is None:
                raise ToolError("Recherche indisponible.")
            state.recherches += 1
            if state.recherches > config.MAX_SEARCHES:
                raise ToolError("Limite de recherches atteinte : reponds avec les passages deja obtenus.")
            return {"passages": [{"source": h["chunk"].doc_id, "titre": h["chunk"].title,
                                  "score": round(h["score"], 3), "texte": h["chunk"].text}
                                 for h in search_fn(args["requete"], k=config.AGENT_TOP_K)]}
        if name == "estimer_bourse":
            result = rules.estimer_bourse(**args)
            state.estimations.append(result)
            return result
        if name == "verifier_criteres":
            result = rules.verifier_criteres(**args)
            state.verifications.append(result)
            return result
        if name == "calculer_budget":
            result = rules.calculer_budget(args["revenus"], args["depenses"])
            state.budgets.append(result)
            return result
        if name == "verifier_visale":
            result = rules.verifier_visale(**args)
            state.visale.append(result)
            return result
        if name == "generer_courrier":
            if args["type_courrier"] not in TYPES_COURRIER:
                raise ToolError(f"type_courrier invalide. Choix : {sorted(TYPES_COURRIER)}.")
            brouillon_id = "b" + uuid.uuid4().hex[:6]
            state.brouillons[brouillon_id] = {"brouillon_id": brouillon_id, **args}
            return {"brouillon_id": brouillon_id, "statut": "brouillon, rien n'a ete envoye"}
        if name == "envoyer_demande":
            if not confirmed:      # protection finale, meme si la boucle etait contournee
                raise ToolError("Confirmation de l'utilisateur absente : envoi bloque.")
            brouillon = check_send_rules(state, args["brouillon_id"], args["destinataire"])
            envoi = {"brouillon_id": args["brouillon_id"], "destinataire": args["destinataire"],
                     "type_courrier": brouillon["type_courrier"]}
            state.envois.append(envoi)
            return {"statut": "envoye (simulation)", **envoi}
    except (TypeError, ValueError) as exc:
        raise ToolError(str(exc)) from exc
    raise ToolError("Outil non gere.")
