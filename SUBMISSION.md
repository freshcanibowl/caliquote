# CaliQuote — Final Submission Content (Merry Shipmas 2026)

Challenge: Fetch.ai · Get your agent hired (ASI:One) | Power-Ups: Nebius open models + Shelled AI

## Core links
- Live app: https://caliquote.vercel.app
- ASI:One agent (direct): https://asi1.ai/ai/agent1qvde6qgt07eqtpe24fycaah9pymykh4fu69z7gzwsxajvqfggc20sz04e56
- Agentverse profile: https://agentverse.ai/agents/details/agent1qvde6qgt07eqtpe24fycaah9pymykh4fu69z7gzwsxajvqfggc20sz04e56/profile
- Agent address: agent1qvde6qgt07eqtpe24fycaah9pymykh4fu69z7gzwsxajvqfggc20sz04e56
- Public repo: https://github.com/freshcanibowl/caliquote

## One-line example prompt (for submission card)
"Boss, tmr morning send 5kg cili padi, 2 papan telur gred A, 3 ekor siakap, sama 10kg bawang besar."
(then: "add 10kg bawang" · "confirm" — multi-turn, replies in ms)

## What it does
AI weight-calibrated quoting agent for fresh produce suppliers in Malaysia/SEA who take daily
orders via WhatsApp in mixed English/Malay/Chinese (Rojak). Parses messy orders into itemized,
zero-hallucination quotes: LLM extracts intent, deterministic code does all math from the
merchant's live rate table, variable-weight items (whole fish/chicken) flagged for morning
scale calibration. Multi-turn: add items, remove items, confirm order — the full
quote-to-lock flow in one chat.

## Verifiable proof points
- Live on ASI:One, mailbox-connected, replies in milliseconds (well under the 20s bar)
- v1 + v2 shipped on Merry Shipmas (v2: multi-turn orders, per-kg label fix from review, SEO/AI-crawlability pack)
- Peer feedback loop: 2/2 reviews given, 1/1 feedback-linked fix, review from @alen
- Stack: uAgents + Chat Protocol, Nebius Token Factory (open models) for extraction, single-file web app
