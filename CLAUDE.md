# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

**Run the app:**
```powershell
streamlit run streamlit_app.py
```

**Install dependencies (Windows — requires `--native-tls` due to SSL cert issues on this machine):**
```powershell
uv venv
uv pip install --native-tls -r requirements.txt
```

**Install a new package:**
```powershell
uv pip install --native-tls <package>
```
Then add it to `requirements.txt` manually.

## Architecture

The app is a 4-stage research pipeline where **Python controls all flow logic** — the LLM agents only judge and write. There is no manager/orchestrator agent.

```
run_research_assistant()   ← entry point in research_assistant.py
    │
    ├── Stage 1: _fetch_initial_answer()     DuckDuckGo instant answer / top 5 results
    ├── Stage 2: _judge()                    judge_agent scores evidence (threshold 0.80)
    ├── Stage 3: _fetch_search_with_scrape() DuckDuckGo + scrape top 4 pages (if score < 0.80)
    ├── Stage 3: _judge()                    re-score combined evidence
    ├── Stage 4: _fetch_web_search()         targeted gap searches + scrape top 3 URLs (if still < 0.80)
    └── Stage 5: _write_report()             analyst_agent writes MarkdownResearchReport
```

**Key files:**

| File | Role |
|---|---|
| `research_assistant.py` | All pipeline logic, both agents, all data-fetching helpers |
| `streamlit_app.py` | Streamlit UI — query input, progress display, report rendering, PDF download |
| `app/report_formatting.py` | Markdown → HTML conversion and CSS for report display |
| `app/pdf_export.py` | ReportLab-based PDF generation from Markdown |
| `app/` (rest) | Original Reflex/Olostep implementation — kept for reference only, not used |

**Two agents in `research_assistant.py`:**
- `judge_agent` — returns `Judgment` (score 0–1, missing_information list). Threshold `_SCORE_THRESHOLD = 0.80`.
- `analyst_agent` — returns `MarkdownResearchReport` (structured Pydantic model with markdown_report, citations, confidence, method_used).

**LLM provider:** OpenRouter via `openai-agents` SDK. The SDK is pointed at OpenRouter using `set_default_openai_client()` with `base_url="https://openrouter.ai/api/v1"`. OpenAI tracing is disabled via `set_tracing_disabled(True)`.

**SSL workaround:** This machine has SSL certificate verification issues. The `httpx.AsyncClient(verify=False)` is intentional for the OpenRouter client. The `--native-tls` flag is required for `uv pip install`.

## Environment

`.env` file (never commit):
```
OPENROUTER_API_KEY=sk-or-v1-...
OPENROUTER_MODEL=openai/gpt-4o-mini
```

Any OpenRouter model supporting function calling and structured outputs works. `openai/gpt-4o-mini` is the default. Models that don't support structured outputs will break the Pydantic output parsing.

## Key design decisions

- **No manager agent** — an earlier version used a manager agent to orchestrate the pipeline via tool calls. `gpt-4o-mini` was unreliable at following multi-step tool-call policies and consistently hit max_turns limits. The pipeline is now hardcoded in Python.
- **`ddgs` not `duckduckgo-search`** — the `duckduckgo-search` package was renamed to `ddgs`. Import as `from ddgs import DDGS`.
- **Score threshold** — `_SCORE_THRESHOLD = 0.80` in `research_assistant.py`. Lower = faster (fewer stages), higher = more thorough (more web fetching).
- **Evidence cap** — final evidence passed to the analyst is capped at 15,000 chars to stay within context limits.
