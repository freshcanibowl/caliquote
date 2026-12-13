# CaliQuote ⚖️🧾

**AI Weight-Calibrated Quoting Agent for Fresh Produce Suppliers**

Live app: **https://caliquote.vercel.app**

Built for [Merry Shipmas 2026](https://merryshipmas.com) — Challenge: **Get your agent hired (ASI:One · Fetch.ai)** + Power-up: **Run it on open models (Nebius)**.

## What CaliQuote Does

Fresh produce wholesalers, seafood distributors, and central kitchens in Southeast Asia receive hundreds of messy **WhatsApp orders** every night written in multilingual slang (*Rojak*: English + Bahasa Melayu + Chinese). Manual calculation causes pricing mistakes and disputes over variable-weight items (whole fish or poultry sold by count, billed by weight).

**CaliQuote** solves this in 3 seconds:

1. **Rojak Intent Extraction** — parses unstructured multilingual messages into structured SKUs and quantities (local deterministic engine, optional LLM extraction via Nebius open models like Qwen2.5-72B).
2. **Zero-Hallucination Deterministic Pricing** — the LLM never does math. Prices, subtotals, and totals are computed by code from the merchant's editable "Today's Market Rate" table.
3. **Dynamic Scale-Weight Tagging** — variable-weight items (`ekor` / whole fish & chicken) are locked by count and flagged `EST. WEIGHT` until exact morning scale weighing before dispatch.

## Try It

Paste a messy order like:

```
Boss, tmr morning hantar kedai before 7am: 5kg cili padi merah, 2 papan telur gred A, 3 ekor siakap segar, sama 10kg bawang besar india.
```

CaliQuote returns an itemized quote with per-unit rates, estimated weights, and a grand total — copyable as a formatted WhatsApp reply, with a buyer confirmation action.

## Multilingual

English (default) · Bahasa Melayu · 中文 — switchable in-app; quotes and product names are localized.

## Tech

- Single-file static web app (`index.html`) — zero backend, zero dependencies at runtime
- Design system: ledger-paper aesthetic (ruled rows, tabular mono numerals, double-rule totals, rubber-stamp status) fused with terminal/tech cues
- Optional Nebius Token Factory integration for open-model parsing (bring your own API key in-app)
- Deployed on Vercel

## License

MIT
