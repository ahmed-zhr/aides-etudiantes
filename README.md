# Assistant aides étudiantes

Projet de la mineure IA générative 2026, parcours Texte, thème Aides étudiantes.
Binôme : Ahmed Amine Zahraoui et Lionel Monteiro Wora.

L'assistant répond aux questions sur les bourses, le logement et les aides du Crous, à partir de documents officiels. Il peut aussi estimer une bourse, calculer un budget, préparer un courrier et l'envoyer après confirmation. Les envois sont simulés.

| Niveau | Contenu |
|---|---|
| 0 | LLM seul, la référence à battre |
| 1 | RAG : recherche dense, sources citées, abstention |
| 2 | Agent : 7 outils, boucle bornée, confirmation des actions irréversibles |
| 3 | Extension RAG avancé : recherche hybride BM25 + dense, puis reranking |

Le composant écrit sans framework est la boucle de l'agent (`src/aides/agent.py`). La validation des actions (`src/aides/tools.py`) et l'évaluation (`eval.py`) le sont aussi.

## Installation

Python 3.11 conseillé.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # puis mettez votre clé Groq dans .env
```

## Lancer le projet

```bash
python scripts/build_corpus.py   # télécharge les documents officiels
python scripts/check_tests.py    # vérifie le jeu de test contre le corpus
pytest -q                        # tests sans appel au LLM
python scripts/compare_retrieval.py   # compare modèles et tailles de passages
python scripts/analyze_failures.py    # liste les échecs avec leur trace
streamlit run app.py             # interface
python eval.py                   # reproduit le tableau de résultats
```

`eval.py` reprend là où il s'est arrêté si le quota gratuit est atteint : il suffit de le relancer. `python eval.py --report-only` refait le tableau sans appeler le LLM, et `python eval.py --levels 1 --limit 5` lance un essai rapide.

Pour répartir l'évaluation sur deux ordinateurs, chacun lance un niveau (`python eval.py --levels 3`), puis `python scripts/merge_results.py <dossier de l'autre>` réunit les résultats.

Si un site bloque `build_corpus.py`, enregistrez la page dans `data/raw/<doc_id>.html` ou `.pdf`, puis relancez le script.

## Structure

```
app.py                  interface Streamlit
eval.py                 évaluation complète
data/tests.jsonl        44 cas de test
data/rules/             barème utilisé par les outils
data/corpus/            documents, créés par build_corpus.py
src/aides/agent.py      boucle de l'agent
src/aides/tools.py      outils, schémas JSON, règles d'envoi
src/aides/rules.py      calculs métier en Python
src/aides/levels.py     les quatre niveaux
src/aides/retrieval.py  recherche dense et hybride
results/                résultats bruts et tableau
traces/                 traces JSONL
```

## Avant de rendre

- Vérifier les plafonds de `data/rules/bareme_2026_27.json` avec l'arrêté du 26 mars 2026.
- Calibrer `MIN_SIMILARITY` sur le jeu de test.
- Ne jamais publier le fichier `.env`.

## Limites

Cet assistant donne des estimations, pas des décisions : seul le Crous décide. Les règles sont simplifiées et le corpus doit être mis à jour chaque année.
