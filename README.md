# Horizon (my setup)

A personal fork of [Thysrael/Horizon](https://github.com/Thysrael/Horizon). Every morning it collects the last 24 hours of news, scores each item with AI, and writes a page with the 10 best stories or fewer.

## Sources I use

| Topic | Sources |
|---|---|
| General tech | [Hacker News](https://news.ycombinator.com) (top 40 stories, 100+ points) |
| AI | [Anthropic News](https://www.anthropic.com/news), [Anthropic Research](https://www.anthropic.com/research), [Claude Blog](https://claude.com/blog), [The Decoder](https://the-decoder.com), [OpenAI News](https://openai.com/news/), [Google DeepMind](https://deepmind.google/blog/) |
| Security | [The Hacker News](https://thehackernews.com), [BleepingComputer](https://www.bleepingcomputer.com) |
| India | [MediaNama](https://www.medianama.com), [Indian Express Technology](https://indianexpress.com/section/technology/) |

Everything except Hacker News is an RSS feed; the two Anthropic feeds come from the community mirror [Olshansk/rss-feeds](https://github.com/Olshansk/rss-feeds). Reddit, GitHub, Google News, Bluesky and Telegram also work but are turned off.

## What one run does

1. Collects from the sources and merges copies of the same story.
2. Scores each item from 0 to 10 against my rules.
3. Keeps items scoring 5.0 or more, drops repeats of a topic and takes the top 10.
4. Reads the linked article when a post has little text.
5. Writes a summary and background for each story, plus impact and discussion when there is something to say.
6. Saves Markdown and an HTML page in `data/summaries/`.

## Models

| Job | First | Backup |
|---|---|---|
| Scoring | `gemini-decision-2` (Google) | `subquadratic/subq-snap-1.3` (OpenRouter) |
| Writing and topic deduplication | `gemini-3.5-flash-lite` (Google) | `deepseek/deepseek-v4.1-flash-1214` (OpenRouter, capped at $0.29 per million tokens) |

The backup is used when the first model fails.

## Daily use

```bash
uv run horizon             # make today's digest
uv run horizon --hours 72  # cover the last three days
```

A systemd user timer runs it at 08:00, or at the next start if the computer was off.

```bash
systemctl --user start horizon      # run now
systemctl --user list-timers horizon.timer
journalctl --user -u horizon -e     # see what happened
```

## Change something

| To change | Edit |
|---|---|
| Sources | `sources` in `data/config.json` |
| What counts as important | `data/profiles/my-news/analysis.md` |
| How picky it is | `processing.profile_settings.my-news.threshold` |
| Stories per day | `digest.max_items` |
| Models | `ai.models` (writing) and `decision_scoring` (scoring) |
| Keys | `.env` |

`.env`, `data/config.json` and `data/profiles/` are not tracked by git. Back them up, because a fresh clone won't have them.

## Set up from scratch

```bash
uv sync
cp .env.example .env    # fill in GOOGLE_API_KEY and OPENROUTER_API_KEY
```

Then create `data/config.json`. This is a short version with two sources:

```json
{
  "ai": {
    "models": [
      {"provider": "gemini", "model": "gemini-3.5-flash-lite", "api_key_env": "GOOGLE_API_KEY"},
      {"provider": "openai", "model": "deepseek/deepseek-v4.1-flash-1214",
       "base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY"}
    ],
    "languages": ["en"]
  },
  "decision_scoring": {
    "models": [
      {"api": "google", "model": "gemini-decision-2", "api_key_env": "GOOGLE_API_KEY"},
      {"api": "openrouter", "model": "subquadratic/subq-snap-1.3", "api_key_env": "OPENROUTER_API_KEY", "offset": -0.25}
    ]
  },
  "processing": {
    "default_profile": "tech-news",
    "profile_settings": {"tech-news": {"threshold": 6.0, "topic_dedup": true}},
    "read_linked_pages": true
  },
  "digest": {"max_items": 10, "html": true},
  "sources": {
    "hackernews": {"enabled": true, "fetch_top_stories": 20, "min_score": 100},
    "rss": [{"name": "Simon Willison", "url": "https://simonwillison.net/atom/everything/"}]
  }
}
```

For your own scoring rules, copy a folder from `profiles/` to `data/profiles/`, change its `id`, and set `processing.profiles_dir` to `data/profiles` and `default_profile` to the new `id`.

To run it every morning, create `~/.config/systemd/user/horizon.service`:

```ini
[Unit]
Description=Horizon daily news digest

[Service]
Type=oneshot
WorkingDirectory=%h/Documents/Horizon
ExecStartPre=-/usr/bin/nm-online -q -t 60
ExecStart=/usr/bin/uv run horizon
TimeoutStartSec=900
```

and `~/.config/systemd/user/horizon.timer`:

```ini
[Unit]
Description=Run Horizon every morning

[Timer]
OnCalendar=*-*-* 08:00
Persistent=true

[Install]
WantedBy=timers.target
```

Then:

```bash
systemctl --user daemon-reload
systemctl --user enable --now horizon.timer
```

## Use a ChatGPT plan

Plus and Pro accounts can sign in instead of using an API key:

```bash
uv run horizon-chatgpt login
uv run horizon-chatgpt models
uv run horizon-chatgpt check --model MODEL_SLUG
```

Then add `{"provider": "openai-chatgpt", "model": "MODEL_SLUG"}` to `ai.models`. Tokens are saved in `~/.config/horizon/chatgpt/`. This provider ignores `temperature` and `max_tokens`. When the plan limit is reached, the run stops instead of moving to the next model.

## What differs from the original

Added: Reddit login by cookie (set `REDDIT_SESSION` in `.env` to use it), scoring with decision models, an HTML page with a picture per story, and reading the linked article.

Removed: X/Twitter, email, webhooks, WeChat, GitHub Pages publishing, the MCP server, the setup wizard, and the Anthropic, MiniMax, LiteLLM, OpenBB and GDELT integrations.

## Update from the original

```bash
./scripts/sync-upstream.sh
git push
```

The script merges `upstream/main`, keeps the removed files removed, keeps this README, and runs the tests before committing. If both sides changed the same code, it lists the files to fix. Don't use GitHub's "Sync fork" button, which doesn't know these rules.

The [original docs](https://github.com/Thysrael/Horizon/tree/main/docs) describe every source and setting, including the features removed here.

## License

[MIT](LICENSE), as in the original project. The font in `src/services/fonts/` is STIX Two Text, under the [SIL Open Font License](src/services/fonts/OFL.txt).
