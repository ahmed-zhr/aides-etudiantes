"""Trace de chaque execution, enregistree en JSONL pour l'analyse d'erreurs."""
import json
import time
import uuid
from . import config


class Trace:
    def __init__(self, level, question, case_id=None):
        self.data = {"run_id": uuid.uuid4().hex[:12], "case_id": case_id, "level": level,
                     "question": question, "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                     "steps": [], "tokens": 0, "duration_s": 0.0, "quota_wait_s": 0.0, "stop_reason": None}
        self._start = time.time()

    def step(self, kind, **details):
        self.data["steps"].append({"kind": kind, **details})

    def add_usage(self, reply):
        """Compte les tokens et separe l'attente de quota du vrai temps de calcul."""
        self.data["tokens"] += reply["tokens"]
        self.data["quota_wait_s"] += reply.get("waited", 0.0)

    def finish(self, reason, path=None):
        self.data["stop_reason"] = reason
        self.data["duration_s"] = round(max(time.time() - self._start - self.data["quota_wait_s"], 0.0), 3)
        config.TRACES_DIR.mkdir(exist_ok=True)
        target = path or config.TRACES_DIR / config.TRACES_FILE
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(self.data, ensure_ascii=False, default=str) + "\n")
        return self.data
