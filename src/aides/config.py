"""Reglages centralises. Les valeurs sensibles viennent du fichier .env."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

ROOT = Path(__file__).resolve().parents[2]
CORPUS_DIR = ROOT / "data" / "corpus"
RULES_PATH = ROOT / "data" / "rules" / "bareme_2026_27.json"
TESTS_PATH = ROOT / "data" / "tests.jsonl"
RESULTS_DIR = ROOT / "results"
TRACES_DIR = ROOT / "traces"
TRACES_FILE = "runs.jsonl"      # l'interface ecrit dans un autre fichier

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-20b")

# e5 lit jusqu'a 512 tokens et distingue question et passage ; MiniLM coupe a 128 tokens.
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "intfloat/multilingual-e5-small")
RERANK_MODEL = os.getenv("RERANK_MODEL", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")

CHUNK_WORDS = int(os.getenv("CHUNK_WORDS", "80"))      # choix mesure par scripts/compare_retrieval.py
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "20"))   # recouvrement pour ne pas couper une regle
TOP_K = 5
MIN_SIMILARITY = float(os.getenv("MIN_SIMILARITY", "0.80"))  # garde-fou seulement : les scores valides et absents se recouvrent

MAX_STEPS = 6           # borne de la boucle de l'agent
AGENT_TOP_K = 3         # passages renvoyes a l'agent : son contexte grossit a chaque etape
MAX_SEARCHES = 3        # recherches par execution
MAX_RUN_TOKENS = 12000  # borne de tokens par execution
