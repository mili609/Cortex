# Cortex

Cortex is a strategic content advisor for professionals who want high-impact LinkedIn topic ideas.
It recommends what to talk about next by combining:

- Professional identity signals (headline + past posts)
- Current ecosystem momentum (recent discussions)
- Content gap analysis (novelty vs what has already been posted)
- Optional Groq-based rewriting to make topic titles/reasons more concise

It does **not** generate full posts.

## What the MVP does

- Builds an intellectual profile:
  - Primary expertise
  - Secondary focus areas
  - Audience type
  - Content style pattern
- Extracts trend themes from recent discussion text using recency and engagement weighting.
- Scores candidate topics by:
  - Relevance to expertise
  - Momentum in current discussions
  - Novelty vs prior content
  - Engagement potential
- Returns top `N` ranked topic ideas with reasons.
- Supports live trend ingestion via RSS and API connectors.
- Includes a local web UI to run analyses, save runs, and compare runs over time.

## Project structure

- `cortex/profiler.py`: identity understanding
- `cortex/trend_analyzer.py`: current relevance awareness
- `cortex/engine.py`: intersection and ranking logic
- `cortex/main.py`: CLI entrypoint
- `cortex/ingestion.py`: connector orchestration for live trend sources
- `cortex/connectors.py`: RSS + News/API connector implementations
- `cortex/web.py`: local web server and JSON endpoints
- `cortex/history.py`: run persistence and recommendation comparison
- `cortex/web_assets/index.html`: web dashboard UI
- `examples/`: sample input files
- `tests/`: basic verification tests

## Run

```powershell
py -3 -m cortex.main --profile examples/profile.json --discussions examples/discussions.json --top-n 5
```

## Run with live ingestion

```powershell
py -3 -m cortex.main --profile examples/profile.json --live-config examples/live_config.json --top-n 5
```

Optional:

- `--live-query "your query"` overrides query terms from config.
- `--max-live-items 150` controls total collected discussions.
- `--max-items-per-connector 50` controls connector fetch cap.

`examples/live_config.json` includes:
- RSS sources (enabled by default)
- NewsAPI connector (disabled by default, set `NEWSAPI_KEY` or inline `api_key`)
- Hacker News Algolia connector (disabled by default)

## Web UI

```powershell
py -3 -m cortex.web --host 127.0.0.1 --port 8080
```

Then open `http://127.0.0.1:8080`.

UI features:
- Two-button automated flow:
  - `Fetch LinkedIn`
  - `Suggest New Post Topics`
- LinkedIn profile + recent post extraction (session persisted locally)
- Ranked recommendations with expertise summary from your fetched profile
- Optional automatic Groq refinement of recommendation wording (when `GROQ_API_KEY` is set)
- Persistent run history (`data/runs.jsonl`)
- Run-to-run comparison (added/removed topics and score deltas)

### Groq integration (optional)

Set your API key:

```powershell
$env:GROQ_API_KEY="your-groq-api-key"
```

Behavior:
- Web analysis endpoints (`/api/analyze` and `/api/suggest`) try Groq refinement automatically when `GROQ_API_KEY` exists.
- If Groq is unavailable or errors, Cortex falls back to deterministic recommendations and records a warning in the run.
- You can disable per request with `"use_groq": false` in the JSON payload.

### LinkedIn automation prerequisites

Install Playwright once:

```powershell
py -3 -m pip install playwright
py -3 -m playwright install chromium
```

Optional environment variables for automated login:

```powershell
$env:LINKEDIN_EMAIL="you@example.com"
$env:LINKEDIN_PASSWORD="your-password"
```

Notes:
- If credentials are not provided (or MFA/captcha appears), Cortex opens a real browser and waits for you to complete login.
- Session state is saved in `data/linkedin_storage_state.json` for future runs.
- LinkedIn page structure can change over time; selectors may need refresh if extraction degrades.

## Example output shape

```text
Primary Expertise: Translational Neuroscience Researcher
Secondary Focus: synaptic, plasticity, neurotechnology

Recommended Topics:
How Recent Advances in Adaptive Brain Interfaces ... Lens
Score: 0.87
Reason: strong expertise alignment + rising ecosystem momentum ...
```

## Notes

- Core scoring remains deterministic text heuristics.
- Live ingestion may fail per connector due to network/API limits; Cortex continues with available sources and returns warnings.
