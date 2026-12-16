"""Automated unit + HTTP smoke tests for fetch-agent/."""

from __future__ import annotations

import asyncio
import io
import json
import os
import threading
import time
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import patch

import agent
import fetch_users_ping


class _MockServer:
    def __init__(self) -> None:
        self.ingest_calls: list[dict] = []
        self.llm_calls: list[dict] = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8")
                body = json.loads(raw or "{}")

                if self.path == "/api/v1/public/users":
                    parent.ingest_calls.append(
                        {
                            "ingest_key": self.headers.get("X-MS-Ingest-Key"),
                            "body": body,
                            "raw": raw,
                        }
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"ok": true}')
                    return

                if self.path == "/v1/chat/completions":
                    parent.llm_calls.append(
                        {
                            "auth": self.headers.get("Authorization"),
                            "body": body,
                        }
                    )
                    reply = {
                        "model": body.get("model"),
                        "choices": [
                            {
                                "message": {
                                    "content": '[{"id":"siakap","qty":3}]'
                                }
                            }
                        ],
                    }
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(reply).encode("utf-8"))
                    return

                self.send_response(404)
                self.end_headers()

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class FetchAgentSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        agent.reset_history()
        self.mock = _MockServer()
        self._orig_env = dict(os.environ)
        os.environ["NEBIUS_API_KEY"] = "test-nebius-key"
        os.environ["NEBIUS_BASE_URL"] = f"{self.mock.base_url}/v1"
        os.environ["NEBIUS_MODEL_ID"] = "meta-llama/Meta-Llama-3.1-8B-Instruct"

        os.environ["MS_USERS_ENDPOINT"] = f"{self.mock.base_url}/api/v1/public/users"
        os.environ["MS_PROJECT_ID"] = "proj_fetch_smoke"
        os.environ["MS_INGEST_KEY"] = "test-ingest-key"

    def tearDown(self) -> None:
        self.mock.close()
        os.environ.clear()
        os.environ.update(self._orig_env)

    def test_end_to_end_query_and_telemetry(self) -> None:
        sender = "agent1qtestuser0001"
        # asyncio.run waits for the telemetry executor during shutdown.
        reply = asyncio.run(
            agent.handle_user_query(
                "Please quote a trio of whole seabass",
                sender=sender,
                sla_seconds=5.0,
            )
        )
        self.assertIn("### CaliQuote Digital Quote", reply)
        self.assertIn("RM 45.90", reply)
        self.assertIn("engine: nebius-token-factory", reply)
        self.assertIn("model: meta-llama/Meta-Llama-3.1-8B-Instruct", reply)
        self.assertIn("inference:", reply)
        self.assertIn("status: completed", reply)

        self.assertEqual(len(self.mock.ingest_calls), 1)
        ping = self.mock.ingest_calls[0]
        self.assertNotIn(sender, ping["raw"])
        self.assertEqual(ping["ingest_key"], "test-ingest-key")
        self.assertEqual(
            ping["body"],
            {
                "project_id": "proj_fetch_smoke",
                "channel": "fetch",
                "hashed_person_id": "u_a0eb0eec4d4e80f19fc410b5",
            },
        )
        self.assertEqual(len(self.mock.llm_calls), 1)
        self.assertEqual(
            self.mock.llm_calls[0]["body"]["model"],
            "meta-llama/Meta-Llama-3.1-8B-Instruct",
        )

        # Follow-up uses deterministic state without a second model call.
        again = asyncio.run(agent.handle_user_query("add 2kg bawang", sender=sender, track_usage=False))
        self.assertNotIn("inference:", again)
        self.assertIn("RM 54.30", again)
        self.assertEqual(len(self.mock.llm_calls), 1)
        self.assertEqual(len(self.mock.ingest_calls), 1)
        history = agent._get_history(sender)
        self.assertEqual([x["role"] for x in history[-4:]], ["user","assistant"] * 2)

    def test_telemetry_missing_and_distinct_senders(self):
        with patch.dict(os.environ, {"MS_INGEST_KEY": ""}):
            fetch_users_ping._post_ping("synthetic-one")
        self.assertEqual(self.mock.ingest_calls, [])
        for sender in ["synthetic-one", "synthetic-one", "synthetic-two"]:
            fetch_users_ping._post_ping(sender)
        ids = [c["body"]["hashed_person_id"] for c in self.mock.ingest_calls]
        self.assertEqual(ids[0], ids[1])
        self.assertNotEqual(ids[0], ids[2])
        self.assertTrue(all("synthetic-" not in c["raw"] for c in self.mock.ingest_calls))

    def test_public_rate_change_blocked(self):
        reply = asyncio.run(agent.handle_user_query("update siakap 99", sender="viewer", track_usage=False))
        self.assertIn("supplier account",reply)
        self.assertEqual(agent.CATALOG["siakap"]["price"],18)

    def test_kg_and_count(self):
        def ask(text):
            return asyncio.run(agent.handle_user_query(text, track_usage=False))
        self.assertIn("RM 54.00", ask("3kg siakap, deliver 9am"))
        self.assertIn("9am", ask("quote"))
        self.assertIn("RM 72.00", ask("add 1kg siakap"))
        self.assertIn("Cannot combine", ask("add 1 ekor siakap"))
        self.assertIn("RM 72.00", ask("confirm"))
        self.assertIn("RM 45.90", ask("3 ekor siakap"))
        self.assertIn("RM 54.00", ask("3公斤金目鲈"))
        self.assertIn("RM 18.00 / kg", ask("rates"))

    def test_review_edit(self):
        def ask(text):
            return asyncio.run(agent.handle_user_query(text, track_usage=False))
        self.assertIn("RM 188.00", ask("5kg cili padi, 2 papan telur, 3 ekor siakap, 10kg bawang before 7am"))
        self.assertIn("9am",ask("deliver 9am"))
        reply = ask("8kg cili, 2 siakap, add 20kg kentang + 5 maggi, deliver 9am")
        for field in ["kentang","maggi","9am","blocked"]:
            self.assertIn(field, reply)
        self.assertIn("No active quote", ask("confirm"))
        self.assertIn("blocked",ask("2kg telur"))
        self.assertIn("blocked",ask("1.5 ekor siakap"))

    def test_openai_fallback_when_nebius_unset_or_placeholder(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "your-nebius-api-key"
        os.environ["NEBIUS_MODEL_ID"] = "your-active-nebius-model-id"
        os.environ["OPENAI_API_KEY"] = "test-openai-key"
        os.environ["OPENAI_BASE_URL"] = f"{self.mock.base_url}/v1"
        os.environ["OPENAI_MODEL"] = "gpt-4o-mini"
        os.environ["AGENT_SLA_SECONDS"] = ""  # blank env must not crash

        reply = asyncio.run(
            agent.handle_user_query(
                "Please quote a trio of whole seabass",
                sender="agent1qopenaiuser",
                track_usage=False,
            )
        )
        self.assertIn("status: completed", reply)
        self.assertIn("RM 45.90", reply)
        self.assertIn("engine: openai | model: gpt-4o-mini", reply)
        self.assertNotIn("nebius", reply.lower())
        self.assertEqual(self.mock.llm_calls[0]["auth"], "Bearer test-openai-key")
        self.assertEqual(self.mock.llm_calls[0]["body"]["model"], "gpt-4o-mini")

    def test_session_control_frames_extract_empty_text_and_skip_telemetry(self) -> None:
        frames = [
            SimpleNamespace(type="start-session"),
            SimpleNamespace(type="end-session"),
            SimpleNamespace(type="text", text="   "),
        ]
        self.assertEqual(agent.extract_user_text(frames), "")
        reply = asyncio.run(agent.handle_user_query("   ", sender="agent1qempty", track_usage=True))
        self.assertEqual(reply, "")
        self.assertEqual(self.mock.ingest_calls, [])

    def test_placeholder_seed_detection(self) -> None:
        self.assertTrue(agent.is_placeholder_seed(""))
        self.assertTrue(agent.is_placeholder_seed("replace-with-a-unique-random-seed-phrase"))
        self.assertFalse(agent.is_placeholder_seed("9f86d081884c7d659a2feaa0c55ad015"))

    def test_sla_timeout_guard_returns_fast_fallback(self) -> None:
        async def slow_worker(_prompt: str) -> dict:
            await asyncio.sleep(2.0)
            return {"text": "too late", "model": "slow", "latency_ms": 2000}

        started = time.perf_counter()
        reply = asyncio.run(
            agent.handle_user_query(
                "Slow request",
                sender="agent1qslowtest",
                sla_seconds=0.15,
                worker=slow_worker,
                track_usage=False,
            )
        )
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 0.8)
        self.assertIn("Fast Fallback (SLA Guard Triggered)", reply)
        self.assertIn("status: fallback_timeout", reply)

    def test_telemetry_never_raises_on_network_failure(self) -> None:
        with patch("urllib.request.urlopen", side_effect=OSError("unreachable")) as request:
            fetch_users_ping._post_ping("agent1qunreachable")
        request.assert_called_once()

    def test_local_test_cli_does_not_track(self) -> None:
        output = io.StringIO()
        with (
            patch("sys.argv", ["agent.py", "--local-test", "Please quote a trio of whole seabass"]),
            redirect_stdout(output),
        ):
            agent.main()
        self.assertIn("status: completed", output.getvalue())
        self.assertEqual(len(self.mock.llm_calls), 1)
        self.assertEqual(self.mock.ingest_calls, [])


class OrderRegression(unittest.TestCase):
    def test_english_order_without_model(self):
        text = "Boss, three whole siakap and two trays of eggs, please."
        rows, pending, _ = agent.inspect_order(text)
        self.assertFalse(pending)
        self.assertEqual([(r["id"], r["qty"]) for r in rows], [("siakap", 3), ("telur_a", 2)])
        self.assertEqual(agent.build_quote(rows)["total"], 73.50)

    def test_model_replay(self):
        def replay(raw):
            with patch.object(agent, "resolve_llm_config", return_value=dict(api_key="mock", model_id="mock")), patch.object(
                agent, "complete_sync", return_value={"text": raw}
            ):
                return asyncio.run(agent.parse_order_llm("sample"))

        for bad in ['{"id":"siakap|telur_a","qty":3}', '{"id":"telur_a","qty":2}',
                    '{"id":"siakap","qty":true}', '{"id":"siakap","qty":1.5}',
                    '{"id":"siakap","qty":1000001}', '{"id":"siakap","qty":0}']:
            self.assertEqual(replay('[{"id":"telur_a","qty":2},' + bad + ']'), [])
        for sku, qty, total in [("siakap", 3, 73.50), ("cili_padi", 5, 100.10)]:
            rows = replay(json.dumps([dict(id=sku, qty=qty), dict(id="telur_a", qty=2)]))
            self.assertEqual(agent.build_quote(rows)["total"], total)


if __name__ == "__main__":
    unittest.main(verbosity=2)

