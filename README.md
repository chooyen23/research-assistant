# Multi-Agent Research Assistant

A multi-agent research assistant built with the OpenAI Agents SDK, DuckDuckGo search, and Streamlit. Uses [OpenRouter](https://openrouter.ai) as the LLM provider — bring any model you like.

## How it works

Enter a research question. The pipeline fetches evidence in up to four stages, with a Judge agent scoring quality at each step. Once the evidence is strong enough, an Analyst agent writes a polished, source-backed Markdown report.

## Pipeline

```text
User question
    |
    v
Stage 1 — DuckDuckGo instant answer / top results
    |
    v
Stage 2 — Judge scores evidence (threshold 0.80)
    |
    +--> score >= 0.80 ──────────────────────────────┐
    |                                                 |
    +--> score < 0.80                                 |
              |                                       |
              v                                       |
        Stage 3 — DuckDuckGo search + scrape top pages|
              |                                       |
              v                                       |
        Judge scores again                            |
              |                                       |
              +--> score >= 0.80 ────────────────────┤
              |                                       |
              +--> score < 0.80                       |
                        |                             |
                        v                             |
                  Stage 4 — Targeted web searches     |
                  based on judge's identified gaps     |
                  + scrape top 3 URLs                 |
                        |                             |
                        v                             |
              ┌─────────────────────────────────────┘
              |
              v
        Analyst agent → Markdown report + citations
```

## Agents

| Agent | Role |
|---|---|
| **Judge** | Scores evidence quality 0–1. Threshold 0.80 — if met, the pipeline stops fetching and moves to the report. |
| **Analyst** | Writes the final structured Markdown research report from all collected evidence. |

> The original Manager agent has been replaced by Python-controlled orchestration for reliability. The LLM is only used for judging and writing.

## Retrieval stages

| Stage | What happens |
|---|---|
| 1 | DuckDuckGo instant answers or top 5 search results |
| 2 | Judge evaluates — stops here if score ≥ 0.80 |
| 3 | DuckDuckGo search + scrape top 4 pages — judge evaluates again |
| 4 | Targeted searches on identified gaps + scrape top 3 URLs (only if stage 3 score < 0.80) |

## Setup

**1. Create and activate a virtual environment using `uv`:**

```bash
uv venv
.venv\Scripts\activate   # Windows
source .venv/bin/activate  # macOS / Linux
```

**2. Install dependencies:**

```bash
uv pip install --native-tls -r requirements.txt
```

**3. Create a `.env` file:**

```bash
OPENROUTER_API_KEY=your_openrouter_api_key
OPENROUTER_MODEL=openai/gpt-4o-mini
```

Get a free API key at [openrouter.ai](https://openrouter.ai). Any model that supports function calling and structured outputs works — `openai/gpt-4o-mini` is the recommended default.

## Run

```bash
streamlit run streamlit_app.py
```

Then open the local URL printed by Streamlit, usually:

```
http://localhost:8501
```

## File structure

| File | Purpose |
|---|---|
| `research_assistant.py` | Pipeline logic, Judge and Analyst agents, DuckDuckGo + scraping tools. |
| `streamlit_app.py` | Streamlit UI — query input, progress log, report display, PDF download. |
| `app/report_formatting.py` | Markdown cleanup, HTML rendering, and report CSS. |
| `app/pdf_export.py` | ReportLab-based PDF generation with headings, bullets, tables, and links. |
| `app/research_assistant.py` | Original Reflex/Olostep implementation (kept for reference). |

## Features

- **Python-orchestrated pipeline** — reliable multi-stage retrieval with no LLM loops or turn-limit issues.
- **Free web search** — DuckDuckGo via the `ddgs` package; no paid search API needed.
- **Any OpenRouter model** — swap models by changing one line in `.env`.
- **Live progress log** — every pipeline step is logged and shown in the UI after the run.
- **Styled Markdown report** — headings, bullets, tables, and citation links render properly in the browser.
- **PDF export** — download the full report as a formatted PDF via ReportLab.

## Adjusting research depth

The score threshold is defined in `research_assistant.py`:

```python
_SCORE_THRESHOLD = 0.80
```

| Value | Effect |
|---|---|
| 0.70 | Faster — simple queries finish at Stage 2 |
| **0.80** | Balanced — good depth without over-fetching (default) |
| 0.85 | Most thorough — nearly always triggers Stage 3 and 4 |
