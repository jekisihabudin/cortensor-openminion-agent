# Cortensor OpenMinion Agent — Research Brief

A small, working agent built with the **OpenMinion 0.1 Python SDK** for
**Cortensor Hackathon #5** ($1,150 in $COR, 5 places, deadline 19 Dec 2026).

## What it does

One useful, repeatable workflow: give it a topic, it searches the public
web, opens the most relevant pages, and returns one **cited research
brief** as Markdown + JSON.

```bash
python main.py "Perkembangan Solana meme coin 2026"
# Title: ...
# Sources: 5
# Markdown: output/brief-perkembangan-solana-meme-coin-2026.md
# JSON: output/brief-perkembangan-solana-meme-coin-2026.json
```

## Demo video

[demo/demo-video.mp4](demo/demo-video.mp4) — 86 seconds, 1280×720.
Shows the agent, the run command, and the verified brief with its sources.
The video never shows an API key (the command is shown with
`GEMINI_API_KEY=***`).

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

No API key is needed for the default model. The agent is configured in
`agents.json` to use a free, keyless OpenAI-compatible endpoint
(Pollinations, model `openai` — served as gpt-oss-20b). The SDK requires
the credential variable to exist, so set it to any value; the endpoint
ignores it:

```bash
export OPENAI_COMPATIBLE_API_KEY=free
```

## How it works

- `brief_agent/tools.py` — two read-only tools, no keys, stdlib only:
  `search_web` (Bing HTML results) and `fetch_url` (plain HTTP GET).
- `brief_agent/agent.py` — the `Agent` wiring, the `Brief` output schema,
  and the Markdown/JSON artifact writer.
- `main.py` — thin CLI: topic in, brief files out.
- `agents.json` — OpenMinion config: provider `openai` with a custom
  `base_url` (the free endpoint), agent `brief-agent`, 300 s timeout,
  `tool_call_strategy: hybrid`.

## Switching the model

To use a real provider instead of the free endpoint, edit `agents.json`
and set the matching credential variable. Free-key options (no payment,
key created by the account owner in a few minutes):

- **Gemini** — provider `openai` + `base_url` override to Google's
  OpenAI-compatible endpoint, `GEMINI_API_KEY` (free tier from Google
  AI Studio). Model `gemini-3.5-flash-lite` is the verified one
  (`agents-gemini.json`); `gemini-3.6-flash` hit its free-tier quota
  (20 requests/day) and `gemini-3.5-flash` hit HTTP 429 on this project.
- **OpenRouter free models** — provider `openrouter`, key from
  openrouter.ai (free account, no card).
- **Ollama (local, no key)** — provider `ollama`, needs Ollama running
  locally with a small model; needs roughly 1 GB+ free RAM.

## Current status (9 Dec 2026)

**Verified end-to-end.** A live run with `agents-gemini.json`
(model `gemini-3.5-flash-lite`, free tier) produced a real cited brief
for "Perkembangan Solana meme coin 2026" on 9 Dec 2026 07:50 UTC —
see `output/brief-perkembangan-solana-meme-coin-2026.md`:
4 key points, 5 real source URLs returned by the tools
(solana.com, coinmarketcap.com, tradingview.com, solana.com/learn,
en.wikipedia.org). The run uses the read-only `search_web` /
`fetch_url` tools, 3 searches, no wallet, no spending.

Getting there took three fixes (details in `WHAT_WE_LEARNED.md`):

1. **Freshness gate** — the SDK refuses current-events answers unless
   tool outputs carry dated evidence, so both tools now return
   `{"data": ..., "retrieved_at": "<UTC ISO timestamp>"}`.
2. **Closure judge** — the turn's closure judge copies the final answer
   into a string field, so a JSON-object final answer fails its schema
   validation and the turn is marked unverified. The agent now returns
   Markdown prose (parsed back into a `Brief` by
   `_brief_from_raw_text`) and takes its citations from the URLs the
   tools actually recorded (`recorded_urls()`).
3. **Entry task_update** — the SDK's tool-calling contract asks the
   model to attach a `task_update` to its first tool call, but the
   small model often emits a malformed one (wrong operation/revision,
   missing objective), which kills the whole turn with "I could not
   safely update the task conditions." The instructions tell the model
   to omit `task_update`; the run is still flaky at entry (about 1 in
   3 attempts fails there) and a retry is the current workaround.

On this VM also set `NO_PROXY=localhost,127.0.0.1` **and**
`no_proxy=localhost,127.0.0.1` — the default entries containing `[::1]`
break httpx URL parsing (`Invalid port: ':1]'`).

Next steps: the submission PR (the dedicated Hackathon #5 submission-repo
URL has not been published yet). The repo is public at
https://github.com/jekisihabudin/cortensor-openminion-agent and the
1–5 min demo video is in `demo/demo-video.mp4`.

## License

Apache License 2.0. See `LICENSE`.
