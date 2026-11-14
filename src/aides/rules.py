"""Regles metier en Python pur : aucun appel au LLM, donc verifiables par des tests."""
import json
from .config import RULES_PATH

_RULES = json.loads(RULES_PATH.read_text(encoding="utf-8"))
MAX_POINTS = max(int(p) for p in _RULES["plafonds_par_points"])


def points_de_charge(distance_km=0, autres_enfants=0, enfants_etudiants=0, handicap=False, aidant=False):
    """Points de la circulaire. Un enfant etudiant compte 4 points au lieu de 2."""
    for name, value in (("distance_km", distance_km), ("autres_enfants", autres_enfants),
                        ("enfants_etudiants", enfants_etudiants)):
        if value < 0:
            raise ValueError(f"{name} ne peut pas etre negatif")
    if distance_km >= 13000:
        points = 4
    elif distance_km >= 3500:
        points = 3
    elif distance_km >= 250:
        points = 2
    elif distance_km >= 30:
        points = 1
    else:
        points = 0
    points += 2 * autres_enfants + 4 * enfants_etudiants
    points += 4 if handicap else 0
    points += 4 if aidant else 0
    return points


def estimer_echelon(rbg, points):
    """Renvoie l'echelon le plus eleve dont le plafond couvre le revenu, ou None."""
    if rbg < 0:
        raise ValueError("le revenu ne peut pas etre negatif")
    plafonds = _RULES["plafonds_par_points"][str(min(points, MAX_POINTS))]
    meilleur = None
    for echelon, plafond in zip(_RULES["echelons"], plafonds):
        if rbg <= plafond:
            meilleur = echelon
    return meilleur


def estimer_bourse(rbg, distance_km=0, autres_enfants=0, enfants_etudiants=0, handicap=False, aidant=False):
    points = points_de_charge(distance_km, autres_enfants, enfants_etudiants, handicap, aidant)
    echelon = estimer_echelon(rbg, points)
    return {
        "points_de_charge": points,
        "echelon": echelon,
        "eligible_revenus": echelon is not None,
        "montant_annuel_10_mois": _RULES["montant_10_mois"].get(echelon),
        "montant_mensuel": round(_RULES["montant_10_mois"][echelon] / 10, 2) if echelon else None,
        "avertissement": "Estimation indicative. Seul le Crous decide.",
    }


def verifier_criteres(age, premiere_demande, formation_initiale_temps_plein, etablissement_habilite,
                      bac_ou_equivalent, nationalite_ok, rbg, distance_km=0, autres_enfants=0,
                      enfants_etudiants=0, handicap=False, aidant=False):
    """Controle simplifie : chaque motif de refus est explicite."""
    motifs = []
    if premiere_demande and age >= 28 and not handicap:
        motifs.append("Premiere demande a 28 ans ou plus, hors prolongations prevues par les textes.")
    if not formation_initiale_temps_plein:
        motifs.append("La formation doit etre initiale et a temps plein.")
    if not etablissement_habilite:
        motifs.append("L'etablissement doit etre habilite a recevoir des boursiers.")
    if not bac_ou_equivalent:
        motifs.append("Il faut le baccalaureat ou un diplome equivalent.")
    if not nationalite_ok:
        motifs.append("La condition de nationalite ou de residence n'est pas remplie.")
    estimation = estimer_bourse(rbg, distance_km, autres_enfants, enfants_etudiants, handicap, aidant)
    if not estimation["eligible_revenus"]:
        motifs.append("Les revenus depassent le plafond de l'echelon 0 bis.")
    return {"eligible": not motifs, "motifs_refus": motifs, "estimation": estimation}


def calculer_budget(revenus, depenses):
    """Budget mensuel. Les montants sont des euros par mois."""
    for groupe in (revenus, depenses):
        for poste, montant in groupe.items():
            if not isinstance(montant, (int, float)) or montant < 0:
                raise ValueError(f"montant invalide pour {poste}")
    total_revenus = round(sum(revenus.values()), 2)
    total_depenses = round(sum(depenses.values()), 2)
    return {"total_revenus": total_revenus, "total_depenses": total_depenses,
            "reste_a_vivre": round(total_revenus - total_depenses, 2)}


def verifier_visale(age, loyer_charges_comprises, ile_de_france):
    regle = _RULES["visale"]
    plafond = regle["loyer_max_idf"] if ile_de_france else regle["loyer_max_hors_idf"]
    motifs = []
    if not regle["age_min"] <= age <= regle["age_max"]:
        motifs.append("L'age doit etre entre 18 et 30 ans inclus.")
    if loyer_charges_comprises > plafond:
        motifs.append(f"Le loyer charges comprises depasse le plafond de {plafond} euros.")
    return {"eligible": not motifs, "plafond_loyer": plafond, "motifs_refus": motifs}
