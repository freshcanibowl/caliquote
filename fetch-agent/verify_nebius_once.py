"""Explicit, single synthetic order for the CaliQuote agent. No user telemetry."""
import asyncio
import json
import logging
import sys
import urllib.request
from pathlib import Path
from unittest.mock import patch

from dotenv import dotenv_values

MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507"
BASE = "https://api.tokenfactory.nebius.com/v1"
QUESTION = "Please quote a trio of whole seabass."


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def verify(agent, opener):
    cfg = agent.resolve_llm_config()
    if (cfg["provider"] != "nebius-token-factory" or cfg["base_url"] != BASE
            or cfg["model_id"] != MODEL or not cfg["api_key"]):
        raise SystemExit("CONFIG_MISMATCH")
    sent = False

    def guarded(req, timeout):
        nonlocal sent
        if sent or req.full_url != BASE + "/chat/completions" or req.get_method() != "POST":
            raise SystemExit("REQUEST_BLOCKED")
        body = json.loads(req.data)
        if (body["model"] != MODEL or len(req.data) > 2048
                or body["messages"][-1]["content"] != QUESTION
                or set(body) != {"model", "messages", "max_tokens", "temperature"}):
            raise SystemExit("PAYLOAD_BLOCKED")
        body["max_tokens"] = 96
        req.data = json.dumps(body).encode()
        sent = True
        return opener.open(req, timeout=min(12, timeout))

    with patch.object(urllib.request, "urlopen", guarded), patch.object(
        agent, "track_shipmas_user", side_effect=RuntimeError("Telemetry forbidden")
    ) as telemetry:
        reply = asyncio.run(agent.handle_user_query(QUESTION, track_usage=False, sla_seconds=15))
        telemetry.assert_not_called()
    trace = next((line for line in reply.splitlines() if "status: completed" in line), "")
    if not sent or f"engine: nebius-token-factory | model: {MODEL} |" not in trace:
        raise SystemExit("MODEL_TRACE_UNVERIFIED")
    if "RM 45.90" not in reply or "2.55 kg" not in reply or "3 ekor" not in reply:
        raise SystemExit("QUOTE_MISMATCH")
    print(trace)
    print("QUOTE=3 fish, 2.55 kg, RM45.90")
    print("REQUESTS=1 TELEMETRY=OFF BUILD08_2=PASS")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--live-once":
        raise SystemExit("Usage: verify_nebius_once.py --live-once PATH_TO_ENV")
    import os
    values = dotenv_values(Path(sys.argv[2]), interpolate=False)
    if values.get("NEBIUS_MODEL_ID") != MODEL or not values.get("NEBIUS_API_KEY"):
        raise SystemExit("ENV_MISMATCH")
    os.environ.update(NEBIUS_API_KEY=values["NEBIUS_API_KEY"], NEBIUS_MODEL_ID=MODEL,
                      NEBIUS_BASE_URL=BASE, OPENAI_API_KEY="", MS_INGEST_KEY="",
                      MS_PROJECT_ID="", LLM_TIMEOUT_SECONDS="12")
    logging.disable(logging.CRITICAL)
    import agent
    verify(agent, urllib.request.build_opener(NoRedirect()))
