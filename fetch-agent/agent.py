"""
CaliQuote — AI Weight-Calibrated Quoting Agent for Fresh Produce Suppliers.

Merry Shipmas 2026 · Challenge: Get your agent hired (ASI:One / Fetch.ai)
Power-up: Nebius Token Factory open models.

Specialist logic:
- Rojak (EN/BM/ZH mixed) order text -> structured line items
  (deterministic regex parser; optional Nebius open-model extraction)
- Zero-hallucination pricing: the LLM never does math. Prices come from
  CATALOG (editable at runtime), subtotals from code.
- Variable-weight items (whole fish/chicken) flagged EST. WEIGHT until
  morning scale weighing.
- Web quote link with the full breakdown (caliquote.vercel.app).

Based on the nerdconf/shipmas-starter fetch-agent scaffold:
immediate ChatAcknowledgement, <15s SLA guard, non-blocking Shipmas telemetry.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import time
import urllib.parse
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Awaitable, Callable, Sequence
from uuid import uuid4

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from fetch_users_ping import track_shipmas_user
from llm_client import complete_sync, resolve_llm_config

logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(name)s: %(message)s")
LOGGER = logging.getLogger("caliquote.agent")

_PLACEHOLDER_SEEDS = {
    "",
    "replace-with-a-unique-random-seed-phrase",
    "replace-with-a-random-seed-phrase",
    "shipmas-dev-seed-change-me",
}

_MAX_HISTORY_TURNS = 4
_MAX_HISTORY_SENDERS = 256
_HISTORY_TTL_SECONDS = 1800.0
_CONVERSATION_HISTORY: OrderedDict[str, tuple[float, list[dict[str, str]]]] = OrderedDict()

# Active quote per sender: {sender: {"ref": str, "items": {sku: qty}, "confirmed": bool}}
_ACTIVE_QUOTES: "OrderedDict[str, dict]" = OrderedDict()

QUOTE_WEB_BASE = "https://caliquote.vercel.app"

# --------------------------------------------------------------------------
# Deterministic catalog: today's market rate (MYR), editable via update command
# --------------------------------------------------------------------------
CATALOG: dict[str, dict] = {
    "cili_padi": {
        "name": "Cili Padi Merah (Red Bird's Eye Chili)",
        "aliases": ["cili padi", "cili", "chili", "辣椒"],
        "unit": "kg", "price": 14.50, "variable": False, "avg_kg": 1.0,
    },
    "telur_a": {
        "name": "Telur Ayam Gred A (Grade A Eggs, 30pcs tray)",
        "aliases": ["telur", "egg", "eggs", "鸡蛋"],
        "unit": "papan", "price": 13.80, "variable": False, "avg_kg": 1.0,
    },
    "siakap": {
        "name": "Ikan Siakap Segar (Fresh Seabass, ~0.85kg/ekor)",
        "aliases": ["siakap", "seabass", "金目鲈"],
        "unit": "ekor", "price": 18.00, "variable": True, "avg_kg": 0.85,
    },
    "bawang_besar": {
        "name": "Bawang Besar India (Indian Big Onion)",
        "aliases": ["bawang", "onion", "大葱"],
        "unit": "kg", "price": 4.20, "variable": False, "avg_kg": 1.0,
    },
    "ayam_bulat": {
        "name": "Ayam Segar Bulat (Fresh Whole Chicken, ~1.8kg/ekor)",
        "aliases": ["ayam", "chicken", "光鸡"],
        "unit": "ekor", "price": 10.50, "variable": True, "avg_kg": 1.8,
    },
}

_UNIT_ALIASES = r"kg|papan|ekor|box|ikat|tray|托|条|只|公斤|盒"


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def is_placeholder_seed(seed: str) -> bool:
    cleaned = (seed or "").strip()
    return cleaned in _PLACEHOLDER_SEEDS or cleaned.startswith("replace-with-")


# --------------------------------------------------------------------------
# Parsing: deterministic first (fast path), Nebius open model as enhancer
# --------------------------------------------------------------------------
_TIME = re.compile(r"(?:before\s+|sebelum\s+)?\b(?:1[0-2]|0?[1-9])(?::[0-5]\d)?\s*[ap]m\b|\b(?:[01]?\d|2[0-3]):[0-5]\d\b", re.I)
_LINE = re.compile(rf"(-?\d+(?:\.\d+)?)\s*({_UNIT_ALIASES})?\s*([^\d,+;，。\n]+)", re.I)


_COUNTS = {word: str(n) for n, word in enumerate(
    "zero one two three four five six seven eight nine ten".split())}
_COUNT_UNIT = re.compile(
    r"\b(" + "|".join(_COUNTS) + r"|\d+)\s+(whole|trays?(?: of)?|kilograms?|kg)\b"
)


def _normalize_count(match):
    count, unit = match.groups()
    normalized = "ekor" if unit == "whole" else "tray" if unit.startswith("tray") else "kg"
    return f"{_COUNTS.get(count, count)} {normalized}"


def inspect_order(text):
    times = _TIME.findall(text)
    items, pending = {}, []
    normalized = _COUNT_UNIT.sub(_normalize_count, _TIME.sub(" ", text.lower()))
    for match in _LINE.finditer(normalized):
        qty, unit, name = match.groups()
        qty = float(qty)
        sku = next((key for key, meta in CATALOG.items()
                    if any(re.match(re.escape(alias) + r"(?![a-z])", name.strip())
                           for alias in meta["aliases"])), None)
        meta = CATALOG.get(sku, {})
        kg = unit in ("kg", "公斤")
        valid = (not unit or (kg and meta.get("unit") != "papan")
                 or (meta.get("variable") and unit in ("ekor", "条", "只"))
                 or (meta.get("unit") == "papan" and unit in ("tray", "托", "papan")))
        if (not sku or not valid or not 0 < qty <= 1_000_000
                or (not kg and meta["unit"] != "kg" and not qty.is_integer())):
            pending.append(re.sub(r"[^\w .-]", "", match.group().strip())[:60])
            continue
        items[sku] = {"id": sku, "qty": qty, "kg": kg}
    for word in ("kentang", "maggi", "土豆", "马铃薯"):
        if word in text.lower() and not any(word in part for part in pending):
            pending.append(word)
    return list(items.values()), pending, times[-1] if times else ""


def parse_order_deterministic(text: str) -> list[dict]:
    return inspect_order(text)[0]


def active_bill(entry):
    quote = build_quote([{"id": k, "qty": v, "kg": k in entry["kg"]}
                         for k, v in entry["items"].items()])
    quote["delivery"] = entry["delivery"]
    return quote


async def parse_order_llm(text: str, *, trace: dict | None = None) -> list[dict]:
    """Optional open-model extraction via Nebius Token Factory. Returns [] on any failure."""
    cfg = resolve_llm_config()
    if not cfg["api_key"] or not cfg["model_id"]:
        return []
    system_prompt = (
        "Extract Malaysian produce order lines. Return ONLY a JSON array. "
        "Use one object per item, each with id and numeric qty. Never combine IDs. "
        "Convert number words to digits. Allowed IDs: siakap (seabass, whole fish), "
        "telur_a (trays of eggs), cili_padi (bird’s eye chilli in kg), "
        "bawang_besar (onions in kg), ayam_bulat (whole chicken). "
        'Example: one chicken and four kg onions -> [{"id":"ayam_bulat","qty":1},'
        '{"id":"bawang_besar","qty":4}]. No prices or prose. '
        "Return [] for unsupported units, unknown items or unclear quantities."
    )
    loop = asyncio.get_running_loop()
    try:
        result = await asyncio.wait_for(
            loop.run_in_executor(
                None,
                lambda: complete_sync(
                    text,
                    system_prompt=system_prompt,
                    timeout_seconds=_float_env("LLM_TIMEOUT_SECONDS", 12.0),
                ),
            ),
            timeout=_float_env("LLM_TIMEOUT_SECONDS", 12.0),
        )
        raw = (result.get("text") or "").strip()
        raw = re.sub(r"```json|```", "", raw).strip()
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            return []
        valid, seen = [], set()
        for row in parsed:
            if not isinstance(row, dict) or set(row) != {"id", "qty"}:
                return []
            sku, qty = row["id"], row["qty"]
            if not isinstance(sku, str) or sku not in CATALOG or sku in seen:
                return []
            if type(qty) not in (int, float) or not 0 < qty <= 1_000_000:
                return []
            if CATALOG[sku]["unit"] != "kg" and not float(qty).is_integer():
                return []
            seen.add(sku)
            valid.append({"id": sku, "qty": float(qty)})
        if valid and trace is not None:
            trace.update(provider=result["provider"], model=result["model"],
                         latency_ms=result["latency_ms"])
        return valid
    except Exception as exc:
        LOGGER.warning("LLM extraction unavailable: %s", type(exc).__name__)
    return []


# --------------------------------------------------------------------------
# Deterministic math: the zero-hallucination pricing engine
# --------------------------------------------------------------------------
def build_quote(parsed_items: list[dict]) -> dict:
    lines: list[dict] = []
    total = 0.0
    for item in parsed_items:
        sku = item.get("id")
        qty = float(item.get("qty", 0))
        meta = CATALOG.get(sku)
        if not meta or qty <= 0:
            continue
        if item.get("kg") and meta["variable"]:
            meta = dict(meta, variable=False, unit="kg")
        eff_weight = qty * meta["avg_kg"] if meta["variable"] else qty
        subtotal = round(eff_weight * meta["price"], 2)
        total += subtotal
        lines.append(
            {
                "name": meta["name"],
                "qty": qty,
                "unit": meta["unit"],
                "rate": meta["price"],
                "est_weight": round(eff_weight, 2) if meta["variable"] else None,
                "subtotal": subtotal,
                "variable": meta["variable"],
            }
        )
    return {"lines": lines, "total": round(total, 2)}


def render_quote_markdown(quote: dict, quote_ref: str, latency_ms: int, engine: str) -> str:
    if not quote["lines"]:
        return (
            "### CaliQuote — ready to quote 🧾\n"
            "Send me a messy fresh-produce order in English, Malay, Chinese, or Rojak, e.g.:\n"
            "> *Boss, tmr morning send 5kg cili padi, 2 papan telur gred A, 3 ekor siakap, sama 10kg bawang besar.*\n\n"
            "I parse it into an itemized, weight-calibrated quote with zero price hallucination.\n"
            "**Next actions**\n"
            "1. Send an order — I'll reply with a numbered quote in seconds.\n"
            "2. `add 2kg bawang` or `remove siakap` — update the last quote.\n"
            "3. `confirm` — lock the order for dispatch.\n"
            "4. `rates` — today's market prices · `update siakap 19.50` — change a rate."
        )
    lines_out: list[str] = [f"### CaliQuote Digital Quote `{quote_ref}`", ""]
    for idx, line in enumerate(quote["lines"], start=1):
        weight_note = (
            f" · est. {line['est_weight']} kg @ RM {line['rate']:.2f}/kg ⚖️ *calibrated on morning scale*"
            if line["variable"]
            else ""
        )
        lines_out.append(
            f"{idx}. **{line['name']}** × `{line['qty']:g} {line['unit']}` @ RM {line['rate']:.2f}"
            f"{'/kg' if line['variable'] or line['unit']=='kg' else ''} → **RM {line['subtotal']:.2f}**{weight_note}"
        )
    lines_out.append("")
    lines_out.append(f"**Estimated Total: RM {quote['total']:.2f}**")
    lines_out.append("")
    if quote.get("delivery"):
        lines_out.append("Delivery: " + quote["delivery"])
    lines_out.append("**Next actions:** `confirm` to lock this order · `add 2kg bawang` · `remove siakap` · `quote` to re-show")
    lines_out.append("")
    lines_out.append("Full interactive quote card: " + QUOTE_WEB_BASE)
    lines_out.append("")
    lines_out.append(f"`status: completed | engine: {engine} | latency: {latency_ms} ms`")
    return "\n".join(lines_out)


# --------------------------------------------------------------------------
# Command handling: rates / update <sku> <price> / order text
# --------------------------------------------------------------------------
def handle_rates_command() -> str:
    lines = ["### Today's Fresh Market Rate (MYR) 📋", ""]
    for meta in CATALOG.values():
        tag = "⚖️ scale-weighted" if meta["variable"] else "fixed"
        lines.append(f"- {meta['name']} — RM {meta['price']:.2f} / {'kg' if meta['variable'] else meta['unit']} ({tag})")
    lines.append("")
    lines.append("Update a rate with: `update siakap 19.50`")
    return "\n".join(lines)


def handle_update_command(text: str) -> str:
    m = re.search(r"update\s+(\S+)\s+(\d+(?:\.\d+)?)", text, re.IGNORECASE)
    if not m:
        return "Usage: `update <sku> <price>` e.g. `update siakap 19.50`. SKUs: " + ", ".join(CATALOG)
    sku, price = m.group(1).lower(), float(m.group(2))
    if sku not in CATALOG:
        return f"Unknown SKU `{sku}`. SKUs: " + ", ".join(CATALOG)
    if not 0 < price <= 1000000:
        return "Invalid rate."
    CATALOG[sku]["price"] = price
    meta = CATALOG[sku]
    return f"✅ Rate updated: {meta['name']} now RM {price:.2f} / {'kg' if meta['variable'] else meta['unit']}."


async def run_specialist_task(
    user_text: str,
    *,
    history: list[dict[str, str]] | None = None,
    sender: str = "local-tester",
) -> dict:
    """CaliQuote specialist: parse Rojak order -> deterministic quote, with multi-turn order state."""
    started = time.perf_counter()
    text = (user_text or "").strip()
    # ASI:One includes @mentions in message text; strip them so commands route correctly
    text = re.sub(r"@\S+\s*", " ", text).strip()
    engine = "deterministic-rojak-parser"

    # ---- Multi-turn commands over the active quote ----
    if re.fullmatch(r"confirm|ok confirm|sahkan", text, re.IGNORECASE):
        entry = _get_active_quote(sender)
        if not entry:
            return {"text": "No active quote yet — send me an order first, e.g. *5kg cili padi, 3 ekor siakap*.", "model": engine, "latency_ms": 1}
        if entry["confirmed"]:
            return {"text": f"Order `{entry['ref']}` is already confirmed ✓", "model": engine, "latency_ms": 1}
        entry["confirmed"] = True
        quote = active_bill(entry)
        return {
            "text": (
                f"### ✅ Order Confirmed `{entry['ref']}`\n\n"
                f"**Locked total: RM {quote['total']:.2f}** ({len(quote['lines'])} items)\n"
                "Demo confirmation only. Inventory and supplier systems are unchanged.\n"
                "Send a new order anytime to start a fresh quote."
            ),
            "model": engine,
            "latency_ms": max(1, int((time.perf_counter() - started) * 1000)),
        }

    if re.fullmatch(r"quote|show quote|quote semula", text, re.IGNORECASE):
        entry = _get_active_quote(sender)
        if not entry:
            return {"text": "No active quote — send me an order first.", "model": engine, "latency_ms": 1}
        quote = active_bill(entry)
        return {
            "text": render_quote_markdown(quote, entry["ref"], 1, engine),
            "model": engine,
            "latency_ms": max(1, int((time.perf_counter() - started) * 1000)),
        }

    add_m = re.fullmatch(
        r"(?:add|tambah)\s+(\d+(?:\.\d+)?)\s*(?:kg|papan|ekor|box|ikat|tray|托|条|只|公斤|盒)?\s*(\S+)",
        text,
        re.IGNORECASE,
    )
    if add_m:
        entry = _get_active_quote(sender)
        if not entry:
            return {"text": "No active quote to add to — send a full order first, e.g. *5kg cili padi, 3 ekor siakap*.", "model": engine, "latency_ms": 1}
        qty = float(add_m.group(1))
        sku = _resolve_sku(add_m.group(2))
        if not sku:
            _ACTIVE_QUOTES.pop(sender, None)
            return {"text": f"Confirmation blocked. Unknown item `{add_m.group(2)}`. Items: " + ", ".join(CATALOG), "model": engine, "latency_ms": 1}
        additions, errors, _ = inspect_order(text)
        if errors or not additions:
            _ACTIVE_QUOTES.pop(sender, None)
            return {"text": "Check product and unit. No items added.", "model": engine, "latency_ms": 1}
        by_weight = additions[0]["kg"]
        if CATALOG[sku]["variable"] and sku in entry["items"] and by_weight != (sku in entry["kg"]):
            return {"text": "Cannot combine kg and ekor. Please resend the full order.", "model": engine, "latency_ms": 1}
        if by_weight:
            entry["kg"].add(sku)
        entry["items"][sku] = entry["items"].get(sku, 0.0) + qty
        entry["confirmed"] = False
        quote = active_bill(entry)
        return {
            "text": render_quote_markdown(quote, entry["ref"], 1, engine + "+add"),
            "model": engine,
            "latency_ms": max(1, int((time.perf_counter() - started) * 1000)),
        }

    rm_m = re.fullmatch(r"(?:remove|buang|cancel)\s+(\S+)", text, re.IGNORECASE)
    if rm_m:
        entry = _get_active_quote(sender)
        if not entry:
            return {"text": "No active quote — send an order first.", "model": engine, "latency_ms": 1}
        sku = _resolve_sku(rm_m.group(1))
        if not sku or sku not in entry["items"]:
            return {"text": f"`{rm_m.group(1)}` is not in the current quote.", "model": engine, "latency_ms": 1}
        del entry["items"][sku]
        entry["kg"].discard(sku)
        entry["confirmed"] = False
        if not entry["items"]:
            _ACTIVE_QUOTES.pop(sender, None)
            return {"text": f"Quote `{entry['ref']}` emptied and cleared. Send a new order anytime.", "model": engine, "latency_ms": 1}
        quote = active_bill(entry)
        return {
            "text": render_quote_markdown(quote, entry["ref"], 1, engine + "+remove"),
            "model": engine,
            "latency_ms": max(1, int((time.perf_counter() - started) * 1000)),
        }

    # Command routing
    if re.fullmatch(r"rates?|harga", text, re.IGNORECASE):
        return {"text": handle_rates_command(), "model": "deterministic-rules", "latency_ms": 1}
    if re.match(r"update\s+\S+\s+\d+(?:\.\d+)?", text, re.IGNORECASE):
        if not sender or sender != os.getenv("CALIQUOTE_RATE_OWNER", "").strip():
            return {"text": "Rate changes require the supplier account.", "model": engine, "latency_ms": 1}
        return {"text": handle_update_command(text), "model": "deterministic-rules", "latency_ms": 1}

    # Order parsing: deterministic first, LLM enhancement only if needed
    parsed, pending, delivery = inspect_order(text)
    if pending:
        _ACTIVE_QUOTES.pop(sender, None)
        return {"text": "Incomplete quote. Unpriced items or invalid units: " + ", ".join(pending)
                + (("\nDelivery: " + delivery) if delivery else "")
                + "\nConfirmation blocked. Please resend a complete priced order.",
                "model": engine, "latency_ms": 1}
    if delivery and not parsed and (entry := _get_active_quote(sender)):
        entry.update(delivery=delivery, confirmed=False)
        return {"text": render_quote_markdown(active_bill(entry), entry["ref"], 1, engine),
                "model": engine, "latency_ms": 1}
    if not parsed:
        trace = {}
        parsed = await parse_order_llm(text, trace=trace)
        if parsed:
            model = re.sub(r"[^a-zA-Z0-9_./:+-]", "_", str(trace["model"]))[:120]
            engine = (f"{trace['provider']} | model: {model} | "
                      f"inference: {trace['latency_ms']} ms")

    quote_ref = f"CQ-{datetime.now().strftime('%Y%m%d')}-{uuid4().hex[:4].upper()}"
    quote = build_quote(parsed)
    if quote["lines"]:
        entry = _set_active_quote(sender, {p["id"]: p["qty"] for p in parsed}, quote_ref)
        entry.update(kg={p["id"] for p in parsed if p.get("kg")}, delivery=delivery)
        quote["delivery"] = delivery
    latency_ms = max(1, int((time.perf_counter() - started) * 1000))
    return {
        "text": render_quote_markdown(quote, quote_ref, latency_ms, engine),
        "model": engine,
        "latency_ms": latency_ms,
    }


# --------------------------------------------------------------------------
# Chat protocol plumbing (from the official starter)
# --------------------------------------------------------------------------
def _get_history(sender: str) -> list[dict[str, str]]:
    now = time.monotonic()
    entry = _CONVERSATION_HISTORY.get(sender)
    if not entry:
        return []
    ts, turns = entry
    if now - ts > _HISTORY_TTL_SECONDS:
        _CONVERSATION_HISTORY.pop(sender, None)
        return []
    _CONVERSATION_HISTORY.move_to_end(sender)
    return list(turns)


def _append_history(sender: str, user_text: str, reply_text: str) -> None:
    if not sender:
        return
    now = time.monotonic()
    turns = _get_history(sender)
    turns.append({"role": "user", "content": user_text[:600]})
    turns.append({"role": "assistant", "content": reply_text[:600]})
    turns = turns[-(2 * _MAX_HISTORY_TURNS) :]
    _CONVERSATION_HISTORY[sender] = (now, turns)
    _CONVERSATION_HISTORY.move_to_end(sender)
    while len(_CONVERSATION_HISTORY) > _MAX_HISTORY_SENDERS:
        _CONVERSATION_HISTORY.popitem(last=False)


def reset_history() -> None:
    _CONVERSATION_HISTORY.clear()
    _ACTIVE_QUOTES.clear()


def _get_active_quote(sender: str) -> dict | None:
    entry = _ACTIVE_QUOTES.get(sender)
    if not entry:
        return None
    _ACTIVE_QUOTES.move_to_end(sender)
    return entry


def _set_active_quote(sender: str, items: dict[str, float], ref: str) -> dict:
    entry = {"ref": ref, "items": items, "confirmed": False}
    _ACTIVE_QUOTES[sender] = entry
    while len(_ACTIVE_QUOTES) > _MAX_HISTORY_SENDERS:
        _ACTIVE_QUOTES.popitem(last=False)
    return entry


def _resolve_sku(token: str) -> str | None:
    token = token.strip().lower().replace("_", " ")
    # longest alias match first so "cili padi" beats "cili"
    candidates: list[tuple[int, str]] = []
    for sku, meta in CATALOG.items():
        for alias in meta["aliases"]:
            a = alias.lower().replace("_", " ")
            if token == a or (a in token and len(a) > 2):
                candidates.append((len(a), sku))
    if candidates:
        candidates.sort(reverse=True)
        return candidates[0][1]
    return None


def extract_user_text(content_items: Sequence[object]) -> str:
    text_parts: list[str] = []
    for item in content_items:
        item_type = getattr(item, "type", "")
        text = getattr(item, "text", None)
        if item_type == "text" and isinstance(text, str) and text.strip():
            text_parts.append(text.strip())
    return "\n".join(text_parts).strip()


async def handle_user_query(
    user_text: str,
    *,
    sender: str = "local-tester",
    sla_seconds: float | None = None,
    worker: Callable[[str], Awaitable[dict]] | None = None,
    track_usage: bool = True,
) -> str:
    """Core async query handler enforcing the <15s SLA guard and telemetry ping."""
    clean_text = (user_text or "").strip()
    if not clean_text:
        return ""

    if track_usage:
        track_shipmas_user(sender)

    deadline = _float_env("AGENT_SLA_SECONDS", 15.0) if sla_seconds is None else sla_seconds
    started = time.perf_counter()
    history = _get_history(sender)

    try:
        if worker is not None:
            result = await asyncio.wait_for(worker(clean_text), timeout=deadline)
        else:
            result = await asyncio.wait_for(
                run_specialist_task(clean_text, history=history, sender=sender),
                timeout=deadline,
            )
        reply_summary = str(result.get("text", "")).strip()
        _append_history(sender, clean_text, reply_summary)
        return reply_summary
    except asyncio.TimeoutError:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        LOGGER.warning("SLA timeout after %d ms (deadline=%.1fs)", elapsed_ms, deadline)
        return (
            "### Fast Fallback (SLA Guard Triggered)\n"
            "The upstream engine exceeded the reply deadline. Try a shorter order, "
            "or send `rates` to see today's price sheet.\n"
            f"`status: fallback_timeout | latency: {elapsed_ms} ms`"
        )
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        LOGGER.error("Specialist task failed after %d ms: %s: %s", elapsed_ms, type(exc).__name__, exc)
        return (
            "### Temporary Tool Error\n"
            f"Could not complete that request right now ({type(exc).__name__}). "
            "Try again with a concrete order.\n"
            f"`status: fallback_error | latency: {elapsed_ms} ms`"
        )


def create_uagent():
    """Construct the uAgents Agent + Chat Protocol instance."""
    from uagents import Agent, Context, Protocol
    from uagents_core.contrib.protocols.chat import (
        ChatAcknowledgement,
        ChatMessage,
        EndSessionContent,
        StartSessionContent,
        TextContent,
        chat_protocol_spec,
    )

    ready = all(os.getenv(k, "").strip() for k in ("MS_PROJECT_ID", "MS_INGEST_KEY"))
    LOGGER.info("Shipmas configuration: %s", "present (receipt unverified)" if ready else "missing")
    seed = os.getenv("AGENT_SEED", "").strip()
    if is_placeholder_seed(seed) and os.getenv("ALLOW_DEV_SEED", "").lower() != "true":
        raise ValueError(
            "Set a unique AGENT_SEED in .env so your agent does not collide on Agentverse. "
            'Generate one with: python3 -c "import secrets; print(secrets.token_hex(24))"'
        )

    agent = Agent(
        name=os.getenv("AGENT_NAME", "caliquote"),
        seed=seed or "shipmas-dev-seed-change-me",
        port=_int_env("AGENT_PORT", 8001),
        mailbox=os.getenv("AGENT_MAILBOX", "true").lower() == "true",
    )

    chat_proto = Protocol(spec=chat_protocol_spec)

    @chat_proto.on_message(ChatMessage)
    async def on_chat_message(ctx: Context, sender: str, msg: ChatMessage):
        # 1. Immediate acknowledgement so ASI:One knows the agent is alive
        await ctx.send(
            sender,
            ChatAcknowledgement(
                timestamp=datetime.now(timezone.utc),
                acknowledged_msg_id=msg.msg_id,
            ),
        )

        # 2. Session lifecycle frames
        for item in msg.content:
            if isinstance(item, StartSessionContent):
                ctx.logger.info("Chat session started (msg_id=%s)", msg.msg_id)
            elif isinstance(item, EndSessionContent):
                ctx.logger.info("Chat session ended (msg_id=%s)", msg.msg_id)

        user_text = extract_user_text(msg.content)
        if not user_text:
            return

        # 3. Non-blocking Merry Shipmas usage ping
        track_shipmas_user(sender)
        ctx.logger.info("Handling inbound order text (%d chars)", len(user_text))

        # 4. Run the quoting workflow under the hard <15s SLA guard
        reply_text = await handle_user_query(
            user_text,
            sender=sender,
            track_usage=False,  # already tracked in step 3
        )
        await ctx.send(
            sender,
            ChatMessage(
                timestamp=datetime.now(timezone.utc),
                msg_id=uuid4(),
                content=[TextContent(type="text", text=reply_text)],
            ),
        )

    @chat_proto.on_message(ChatAcknowledgement)
    async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
        ctx.logger.debug("Ack for %s", msg.acknowledged_msg_id)

    agent.include(chat_proto, publish_manifest=True)
    return agent


def main() -> None:
    parser = argparse.ArgumentParser(description="CaliQuote Fetch.ai uAgent")
    parser.add_argument(
        "--local-test",
        type=str,
        default=None,
        help="Run a single query locally and print the reply without starting uAgents.",
    )
    args = parser.parse_args()

    if args.local_test is not None:
        output = asyncio.run(handle_user_query(args.local_test, track_usage=False))
        print(output)
        return

    agent = create_uagent()
    print(f"Starting CaliQuote agent: {agent.name}")
    print(f"Agentverse address: {agent.address}")
    print(f"Agentverse profile: https://agentverse.ai/agents/details/{agent.address}/profile")
    agent.run()


if __name__ == "__main__":
    main()

