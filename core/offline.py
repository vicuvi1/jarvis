"""Simple answers without internet: a small model the user runs on this PC with Ollama answers when Claude
can't be reached (setting "offline_model", its name in Ollama; empty is off). It gets the question
only: no tools, no history, and Jarvis says that the answer comes from it."""
import time

from core import llm

OLLAMA = "http://localhost:11434/v1"
TIMEOUT_SECS = 40
SAID = "I'm offline, so this is from the small model on this PC: "
SYSTEM = ("You are Jarvis, a voice assistant that is offline now. Answer in one or two short spoken sentences, in the "
          "language of the question. You can't look anything up or do anything on the PC. If you aren't sure, or it needs "
          "today's news, email or the web, say that it has to wait until the internet is back.")


def provider(model: str) -> dict:
    return {"id": "offline", "name": "This PC", "base_url": OLLAMA, "model": model, "price_in": None, "price_out": None}


async def answer(question: str, model: str, client=None) -> str:
    """"" when the local model isn't there or fails."""
    try:
        reply = await llm.complete([{"role": "user", "content": question}], system=SYSTEM, model=model, max_tokens=300,
                                   provider=provider(model), client=client, timeout=TIMEOUT_SECS, retries=0)
    except llm.LLMError:
        return ""
    return " ".join(reply.text.split())


async def try_it(model: str, client=None) -> dict:
    """For the settings page: {"ok", "message"} with the time it really took on this PC."""
    began = time.perf_counter()
    said = await answer("What is the capital of France?", model, client)
    if not said:
        return {"ok": False, "message": f"“{model}” didn't answer. Is Ollama running, and did you run “ollama pull {model}”?"}
    return {"ok": True, "message": f"It answered in {time.perf_counter() - began:.1f} s: {said[:120]}"}


def private_answer(question: str, model: str) -> str:
    """One typed turn, with no proxy, redirect, cloud fallback, tools, or Jarvis history."""
    import http.client
    import json
    import re

    refused = "No local answer. Check the saved Ollama model in Settings. No cloud fallback was used."
    if (not isinstance(question, str) or not question.strip() or len(question) > 8000
            or not isinstance(model, str) or not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*(?::[\w.-]+)?", model)
            or model.lower().endswith(("-cloud", ":cloud"))):
        return refused

    def post(path, **values):
        connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=TIMEOUT_SECS)
        try:
            connection.request("POST", path, json.dumps({"model": model, **values}),
                               {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                return {}
            data = json.loads(response.read(2_000_000))
            return data if isinstance(data, dict) else {}
        finally:
            connection.close()

    try:
        info = post("/api/show")
        if not info.get("model_info") or info.get("remote_host") or info.get("remote_model"):
            return refused
        reply = post("/api/generate", prompt=question, system=SYSTEM, stream=False,
                     options={"num_predict": 500}).get("response")
        return reply.strip() if isinstance(reply, str) and reply.strip() else refused
    except (OSError, http.client.HTTPException, ValueError):
        return refused
