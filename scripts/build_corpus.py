"""Telecharge les pages officielles et cree data/corpus/*.json.

A lancer sur votre ordinateur : python scripts/build_corpus.py
Si un site bloque le script, enregistrez la page dans data/raw/<doc_id>.html
(ou .pdf), puis relancez : le fichier local est utilise en priorite.
"""
import io
import json
import re
import sys
import time
from pathlib import Path

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
RAW, OUT = ROOT / "data" / "raw", ROOT / "data" / "corpus"
SP = "https://www.service-public.gouv.fr/particuliers/vosdroits"
EG = "https://www.etudiant.gouv.fr/fr"

SOURCES = {
    "bcs_conditions": f"{SP}/F12214",
    "bcs_montants": f"{EG}/bourse-sur-criteres-sociaux-quels-montants-2986",
    "bcs_droits_obligations": f"{EG}/droits-et-obligations-des-boursiers-2971",
    "aides_panorama": f"{SP}/F38579",
    "aides_specifiques": f"{EG}/aides-specifiques-1306",
    "aides_diverses": f"{EG}/aides-financieres-diverses",
    "boursiers_rentree": f"{EG}/boursiers-ce-qui-change-des-la-rentree",
    "logement_aides_etudiant": f"{SP}/F1563",
    "logement_apl": f"{SP}/F12006",
    "logement_crous": f"{SP}/F31912",
    "logement_attribution": f"{EG}/comment-se-passe-l-attribution-des-logements-en-residence-73",
    "logement_caution": f"{EG}/aide-pour-la-caution-visale-se-porte-garant-pour-les-etudiants-739",
    "repas_1_euro": "https://www.service-public.gouv.fr/particuliers/actualites/A18811",
    "repas_crous": f"{EG}/comment-beneficier-du-repas-crous-1-eu-3123",
    "inscription_boursier": f"{SP}/F36520/0",
    "cvec": f"{EG}/cvec-une-contribution-pour-de-multiples-actions-3077",
    "cvec_faq": f"{EG}/faq-cvec-2402",
    "circulaire_bourses": "https://www.enseignementsup-recherche.gouv.fr/sites/default/files/bulletin-officiel-n-9-du-26-f-vrier-2026-39525.pdf",
}


def clean(text):
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def table_lines(table):
    """Une ligne par rangee, chaque valeur restant liee a son en-tete de colonne."""
    rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])] for tr in table.find_all("tr")]
    rows = [r for r in rows if any(r)]
    if len(rows) < 2:
        return "\n\n".join(" ".join(r) for r in rows)
    header = rows[0]
    lines = []
    for row in rows[1:]:
        if len(row) == len(header):
            lines.append(f"{row[0]} : " + " ; ".join(f"{h} : {v}" for h, v in zip(header[1:], row[1:])))
        else:
            lines.append(" ; ".join(row))
    return "\n\n".join(lines)


def from_html(raw):
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "button"]):
        if tag.name != "header" or not tag.find("h1"):
            tag.decompose()
    for tag in soup.find_all(["span", "a", "strong", "b", "em", "i", "abbr", "sup", "sub"]):
        tag.unwrap()               # evite les mots coupes : "Bou rse" pour "Bourse"
    soup = BeautifulSoup(str(soup), "html.parser")
    heading = soup.find("h1") or soup.title
    title = heading.get_text(" ", strip=True) if heading else ""
    main = soup.find("main") or soup.find(id="main") or soup.body or soup
    for table in main.find_all("table"):
        table.replace_with("\n\n" + table_lines(table) + "\n\n")
    for block in main.find_all(["p", "li", "h2", "h3", "h4"]):
        block.append("\n\n")
    return title, clean(main.get_text(" "))


def trim(doc_id, text):
    """Retire menus, formulaires et articles lies, propres a chaque site."""
    text = text.replace("titleContent", " ").replace("\r", " ")
    if doc_id == "circulaire_bourses":
        starts = [m.start() for m in re.finditer("NOR : ESRS2604201C", text)]
        start = starts[1] if len(starts) > 1 else 0
        end = text.find("Mouvement du personnel", start)
        text = text[start:end if end > start else None]
        return clean(re.sub(r"esr\.gouv\.fr BO n° 9 \d+", " ", text))
    if doc_id == "repas_1_euro":   # actualite : tout est entre les deux premieres mentions "Publie le"
        dates = [m.start() for m in re.finditer("Publié le", text)]
        return clean(text[dates[0]:dates[1]]) if len(dates) > 1 else clean(text)
    verified = re.search(r"V[ée]rifi[ée] le \d", text)
    if verified:
        text = text[text.rfind("\n\n", 0, verified.start()) + 2:]
    index = text.find("Cette page vous a-t-elle été utile")
    text = text[:index] if index > 0 else text
    index = text.find("Node Footer Info")
    if index > 0 and doc_id != "cvec_faq":   # dans la FAQ, ce bloc precede le contenu
        text = text[:index]
    return clean(text.replace("Node Footer Info", " "))


def from_pdf(raw):
    pages = [page.extract_text() or "" for page in PdfReader(io.BytesIO(raw)).pages]
    return "", clean("\n\n".join(pages))


def fetch(doc_id, url):
    for suffix in (".html", ".pdf"):
        local = RAW / f"{doc_id}{suffix}"
        if local.exists():
            return local.read_bytes(), suffix
    response = httpx.get(url, follow_redirects=True, timeout=40,
                         headers={"User-Agent": "Mozilla/5.0 (projet etudiant ECE, corpus RAG)"})
    response.raise_for_status()
    return response.content, ".pdf" if url.endswith(".pdf") else ".html"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    failed = []
    for doc_id, url in SOURCES.items():
        try:
            raw, kind = fetch(doc_id, url)
            title, text = from_pdf(raw) if kind == ".pdf" else from_html(raw)
            text = trim(doc_id, text)
            if len(text.split()) < 80:
                raise ValueError("page presque vide")
            payload = {"doc_id": doc_id, "title": title or doc_id, "url": url,
                       "retrieved_at": time.strftime("%Y-%m-%d"), "text": text}
            (OUT / f"{doc_id}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"OK   {doc_id}: {len(text.split())} mots")
        except Exception as exc:
            failed.append(doc_id)
            print(f"ECHEC {doc_id}: {exc}")
        time.sleep(1)
    print(f"\n{len(SOURCES) - len(failed)}/{len(SOURCES)} documents. Echecs : {failed or 'aucun'}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
