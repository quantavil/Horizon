# AGENTS.md

A personal, trimmed fork of [Thysrael/Horizon](https://github.com/Thysrael/Horizon) that makes one daily news digest on the owner's machine. `origin` is the owner's **public** fork; `upstream` is the original. Sources, models and daily use are in `README.md`.

## Rules

- **Never read or print `.env`.** It holds API keys and a Reddit login cookie.
- `data/config.json`, `data/profiles/` and `data/summaries/` are the owner's own and untracked. Change settings only when asked.
- The fork is public: no keys or personal details in tracked files.
- Commit or push only when asked.
- `horizon.timer` runs `uv run horizon` from this folder at 08:00, so whatever is checked out is what runs. Leave it working.
- When sources or models change, update the tables in `README.md`.

## Commands

```bash
uv sync --extra dev
uv run --extra dev pytest   # run after any code change
uv build                    # CI runs this too
uv run horizon              # real run: calls the model APIs, rewrites today's digest
```

## Layout

| Path | Holds |
|---|---|
| `src/orchestrator.py` | The pipeline, in order |
| `src/models.py` | Config schema |
| `src/scrapers/` | One file per source |
| `src/ai/` | Model clients, scoring (`decision.py`), writing (`enricher.py`) |
| `src/processing/` | Deduplication, filtering, selection, linked pages |
| `src/services/html_page.py`, `html_page.css` | The HTML page (`tex.py` shows simple maths; `fonts/` holds its font and license) |
| `src/extractors/` | Full-text extraction |
| `profiles/` | Built-in scoring profiles |

## Staying mergeable with upstream

- Sync with `./scripts/sync-upstream.sh` (on `main`, clean tree).
- When you delete a file that upstream has, add it to `REMOVED` in that script, or the next sync brings it back.
- Keep edits to upstream files small. `README.md` and `AGENTS.md` always keep our version (`.gitattributes`).
- Don't bring back removed features unless asked (list in `README.md`).

## Pitfalls

- Keep `openai<3`. Version 3 uses `httpx2` and breaks the ChatGPT provider with `Invalid timeout`.
- The ChatGPT sign-in (`src/ai/chatgpt*.py`, `src/setup/chatgpt.py`) is kept on purpose.
- Reddit allows about 100 requests per 10 minutes, and one run uses 25 to 30. Repeated test runs hit the limit.
