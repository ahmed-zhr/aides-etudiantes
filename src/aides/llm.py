"""Client minimal compatible OpenAI (Groq par defaut), sans SDK ni framework."""
import time
import httpx
from . import config


class LLMError(RuntimeError):
    pass


class ToolUseFailed(LLMError):
    """Le modele a produit un appel d'outil invalide : l'agent peut s'en remettre."""


class LLM:
    def __init__(self, model=None, base_url=None, api_key=None, temperature=0.0, timeout=60):
        self.model = model or config.LLM_MODEL
        self.base_url = (base_url or config.LLM_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else config.LLM_API_KEY
        self.temperature = temperature
        self.timeout = timeout

    def chat(self, messages, tools=None, max_tokens=700, tool_choice="auto"):
        """Renvoie {'message', 'tokens', 'latency'}. Attend et reessaie si le quota est atteint."""
        if not self.api_key:
            raise LLMError("LLM_API_KEY manquante : copiez .env.example vers .env")
        body = {"model": self.model, "messages": messages, "temperature": self.temperature,
                "max_tokens": max_tokens, "seed": 42}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice
        headers = {"Authorization": f"Bearer {self.api_key}"}
        start, waited = time.time(), 0.0
        for attempt in range(12):
            try:
                response = httpx.post(f"{self.base_url}/chat/completions", json=body,
                                      headers=headers, timeout=self.timeout)
            except httpx.HTTPError as exc:
                if attempt == 11:
                    raise LLMError(f"Appel impossible : {exc}") from exc
                time.sleep(2 ** attempt)
                waited += 2 ** attempt
                continue
            if response.status_code in (429, 500, 502, 503):
                wait = float(response.headers.get("retry-after", 2 ** attempt))
                # Limite par jour glissante : on attend sur place au lieu d'abandonner l'execution,
                # sinon les appels deja faits pour ce cas sont perdus et le quota ne se libere jamais.
                if wait > 3600:
                    raise LLMError(f"Quota epuise pour {wait:.0f} s : relancez python eval.py plus tard\n"
                                   f"Detail Groq : {response.text[:400]}")
                time.sleep(wait)
                waited += wait
                continue
            if response.status_code == 400 and "tool_use_failed" in response.text:
                raise ToolUseFailed(response.text[:300])
            if response.status_code != 200:
                raise LLMError(f"Erreur {response.status_code} : {response.text[:300]}")
            data = response.json()
            return {"message": data["choices"][0]["message"],
                    "tokens": data.get("usage", {}).get("total_tokens", 0),
                    "latency": time.time() - start - waited, "waited": waited}
        raise LLMError("Service indisponible apres 12 essais")
