from __future__ import annotations

import asyncio
import contextvars
import json
import os
import re
import time
import warnings
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import httpx
import requests
from agents import Agent, Runner, set_default_openai_client, set_tracing_disabled
from bs4 import BeautifulSoup
from ddgs import DDGS
from dotenv import load_dotenv
from markdownify import markdownify as md_convert
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")

set_tracing_disabled(True)

_http_client = httpx.AsyncClient(verify=False)
_client = AsyncOpenAI(
    api_key=OPENROUTER_API_KEY or "placeholder",
    base_url="https://openrouter.ai/api/v1",
    http_client=_http_client,
    default_headers={
        "HTTP-Referer": "https://github.com/kingabzpro/Multi-Agent-Research-Assistant",
        "X-Title": "Multi-Agent Research Assistant",
    },
)
set_default_openai_client(_client)

warnings.filterwarnings("ignore")

ProgressCallback = Callable[[str], Awaitable[None]]
_progress_callback: contextvars.ContextVar[ProgressCallback | None] = contextvars.ContextVar(
    "progress_callback", default=None
)

_SCRAPE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}
_SCORE_THRESHOLD = 0.80


class Judgment(BaseModel):
    is_good_enough: bool = Field(description="Whether score >= threshold.")
    score: float = Field(ge=0, le=1, description="Quality score from 0 to 1.")
    reason: str = Field(description="Short explanation of the decision.")
    missing_information: list[str] = Field(
        default_factory=list, description="Important gaps to fill."
    )


class MarkdownResearchReport(BaseModel):
    title: str = Field(description="Research report title.")
    executive_summary: str = Field(description="Short answer-first summary.")
    key_findings: list[str] = Field(description="Most important findings.")
    markdown_report: str = Field(
        description="Complete Markdown report with polished headings, clear analysis, and citations."
    )
    citations: list[str] = Field(default_factory=list, description="Source URLs used.")
    confidence: str = Field(description="Low, medium, or high confidence.")
    method_used: str = Field(description="Which retrieval steps were used.")


async def emit_progress(message: str) -> None:
    callback = _progress_callback.get()
    if callback is not None:
        await callback(message)


def compact_json(data: Any, max_chars: int = 8000) -> str:
    text = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    return text if len(text) <= max_chars else text[:max_chars] + "\n... [truncated]"


def current_year() -> str:
    return str(datetime.now().year)


# ---------------------------------------------------------------------------
# Data-fetching helpers — plain Python, no agent involvement
# ---------------------------------------------------------------------------

def _scrape_url_raw(url: str, max_chars: int = 5000) -> str:
    try:
        resp = requests.get(url, headers=_SCRAPE_HEADERS, timeout=12)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()
        body = soup.body or soup
        text = md_convert(str(body), heading_style="ATX", strip=["a", "img"])
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text[:max_chars]
    except Exception as exc:
        return f"[Scrape failed: {exc}]"


async def _fetch_initial_answer(query: str) -> str:
    await emit_progress("Step 1: Getting initial answer from DuckDuckGo.")
    def _impl() -> str:
        try:
            answers = list(DDGS().answers(query))
            if answers:
                return compact_json({"query": query, "instant_answers": answers[:3]})
        except Exception:
            pass
        try:
            results = list(DDGS().text(query, max_results=5))
            return compact_json({"query": query, "top_results": results})
        except Exception as exc:
            return compact_json({"query": query, "error": str(exc)})
    result = await asyncio.to_thread(_impl)
    await emit_progress("Initial answer retrieved.")
    return result


async def _fetch_search_with_scrape(query: str, limit: int = 4) -> str:
    await emit_progress(f"Step 3: Search + scrape for: {query}")
    def _impl() -> str:
        try:
            results = list(DDGS().text(query, max_results=limit))
            enriched = []
            for r in results:
                url = r.get("href", "")
                scraped = _scrape_url_raw(url) if url else ""
                enriched.append({
                    "title": r.get("title", ""),
                    "url": url,
                    "description": r.get("body", ""),
                    "page_content": scraped[:2000],
                })
                time.sleep(0.4)
            return compact_json({"query": query, "results": enriched}, max_chars=10000)
        except Exception as exc:
            return compact_json({"query": query, "error": str(exc)})
    result = await asyncio.to_thread(_impl)
    await emit_progress("Search + scrape complete.")
    return result


async def _fetch_web_search(query: str, limit: int = 8) -> str:
    await emit_progress(f"Step 4: Web search for: {query}")
    def _impl() -> str:
        try:
            results = list(DDGS().text(query, max_results=limit))
            return compact_json({
                "query": query,
                "results": [
                    {"title": r.get("title", ""), "url": r.get("href", ""), "description": r.get("body", "")}
                    for r in results
                ],
            })
        except Exception as exc:
            return compact_json({"query": query, "error": str(exc)})
    result = await asyncio.to_thread(_impl)
    await emit_progress("Web search returned results.")
    return result


async def _fetch_scrape_url(url: str) -> str:
    await emit_progress(f"Scraping: {url}")
    result = await asyncio.to_thread(_scrape_url_raw, url)
    await emit_progress("Scrape done.")
    return compact_json({"url": url, "content": result}, max_chars=8000)


def _extract_urls(search_json: str, limit: int = 3) -> list[str]:
    try:
        data = json.loads(search_json)
        return [r["url"] for r in data.get("results", []) if r.get("url")][:limit]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Agent definitions — judge and analyst only; no manager agent
# ---------------------------------------------------------------------------

judge_agent = Agent(
    name="Judge",
    model=MODEL,
    instructions=(
        "You evaluate whether the given evidence is sufficient to answer the research question. "
        f"Score >= {_SCORE_THRESHOLD} means sufficient. Be pragmatic: reward evidence that directly "
        "addresses the question with concrete detail. For conceptual or educational questions, "
        "well-explained definitions and examples are sufficient even without recent news sources. "
        "For current events or data-driven questions, require recent and specific sources. "
        "Scoring guide: 0.85-1.0 sufficient, no critical gaps; 0.70-0.84 mostly covered, minor gaps; "
        "0.50-0.69 partial, needs more; below 0.50 thin or off-topic. "
        "Return only the structured Judgment."
    ),
    output_type=Judgment,
)

analyst_agent = Agent(
    name="Analyst",
    model=MODEL,
    instructions=(
        "Write a polished Markdown research report from the provided evidence. "
        "Use only these sections: Executive Summary, Key Findings, Context, Detailed Analysis, "
        "Implications, Source Notes, References. "
        "For conceptual questions, use clear definitions and real-world examples. "
        "For comparative topics, use a table in Detailed Analysis. "
        "Do not add Limitations, Next Steps, Recommendations, or Action Items sections. "
        "Use short paragraphs and bullets where helpful. Cite sources as Markdown links. "
        "Do not use emoji or decorative icons. "
        "Return only the structured MarkdownResearchReport."
    ),
    output_type=MarkdownResearchReport,
)


async def _judge(question: str, evidence: str, stage: str) -> Judgment:
    await emit_progress(f"Judge evaluating: {stage}.")
    prompt = (
        f"Research question: {question}\n\n"
        f"Stage: {stage}\n\n"
        f"Evidence:\n{evidence}\n\n"
        "Return a structured Judgment."
    )
    result = await Runner.run(judge_agent, prompt, max_turns=5)
    j = result.final_output
    await emit_progress(
        f"Judge score: {j.score:.2f} ({'sufficient' if j.score >= _SCORE_THRESHOLD else 'needs more'}). {j.reason}"
    )
    if j.missing_information:
        await emit_progress(f"Gaps identified: {'; '.join(j.missing_information[:3])}")
    return j


async def _write_report(question: str, evidence: str) -> MarkdownResearchReport:
    await emit_progress("Analyst writing final report.")
    prompt = (
        f"Research question: {question}\n\n"
        f"Evidence collected:\n{evidence}\n\n"
        "Write a complete, polished Markdown research report. "
        "Do not include Limitations or Next Steps sections."
    )
    result = await Runner.run(analyst_agent, prompt, max_turns=5)
    await emit_progress("Report complete.")
    return result.final_output


# ---------------------------------------------------------------------------
# Main pipeline — Python-controlled, 4 clear stages
# ---------------------------------------------------------------------------

async def run_research_assistant(
    query: str, progress: ProgressCallback | None = None
) -> tuple[MarkdownResearchReport, str]:
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY is not set. Add it to .env and restart the app.")

    token = _progress_callback.set(progress)
    try:
        yr = current_year()
        timed = f"{query} {yr}" if not any(str(y) in query for y in range(2020, 2031)) else query

        # Stage 1 — quick answer
        evidence_parts: list[str] = []
        answer = await _fetch_initial_answer(timed)
        evidence_parts.append(f"[Initial answer]\n{answer}")
        evidence = "\n\n".join(evidence_parts)

        # Stage 2 — first judge
        judgment = await _judge(query, evidence, "initial answer")

        if judgment.score < _SCORE_THRESHOLD:
            # Stage 3 — search + scrape
            scraped = await _fetch_search_with_scrape(timed)
            evidence_parts.append(f"[Search + scrape]\n{scraped}")
            evidence = "\n\n".join(evidence_parts)
            judgment = await _judge(query, evidence, "search + scrape results")

        if judgment.score < _SCORE_THRESHOLD:
            # Stage 4 — targeted web search on identified gaps + scrape top 3 URLs
            gaps = judgment.missing_information[:2] or [timed]
            for gap in gaps:
                web = await _fetch_web_search(gap)
                evidence_parts.append(f"[Web search: {gap}]\n{web}")
                urls = _extract_urls(web, limit=3)
                for url in urls:
                    page = await _fetch_scrape_url(url)
                    evidence_parts.append(f"[Scraped page: {url}]\n{page}")
            evidence = "\n\n".join(evidence_parts)

        # Stage 5 — analyst writes final report
        capped_evidence = evidence if len(evidence) <= 15000 else evidence[:15000] + "\n... [truncated]"
        report = await _write_report(query, capped_evidence)
        return report, ""

    finally:
        _progress_callback.reset(token)
