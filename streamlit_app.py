from __future__ import annotations

import asyncio

import streamlit as st

from app.pdf_export import markdown_to_pdf_bytes
from app.report_formatting import MARKDOWN_CSS, markdown_to_html, plain_markdown
from research_assistant import MarkdownResearchReport, run_research_assistant

st.set_page_config(
    page_title="Research Assistant",
    page_icon="🔍",
    layout="wide",
)

EXAMPLE_QUERIES = [
    "What is supply chain resilience and how do companies build it?",
    "What are the latest AI tools for data analytics in 2026?",
    "How does lean manufacturing reduce operational costs?",
]


def _run_pipeline(query: str) -> tuple[MarkdownResearchReport | None, list[str], str | None]:
    logs: list[str] = []

    async def progress_callback(msg: str) -> None:
        logs.append(msg)

    try:
        report, _ = asyncio.run(run_research_assistant(query.strip(), progress_callback))
        return report, logs, None
    except Exception as exc:
        return None, logs, str(exc)


def main() -> None:
    st.title("Multi-Agent Research Assistant")
    st.caption("Powered by OpenRouter · DuckDuckGo search · openai-agents SDK")

    # --- Query input ---
    if "pending_query" in st.session_state:
        default_query = st.session_state.pop("pending_query")
    else:
        default_query = ""

    query = st.text_input(
        "Research question",
        value=default_query,
        placeholder="e.g. What is supply chain resilience?",
    )

    # Example prompt buttons
    st.write("Try an example:")
    cols = st.columns(len(EXAMPLE_QUERIES))
    for col, example in zip(cols, EXAMPLE_QUERIES):
        with col:
            label = example if len(example) <= 55 else example[:52] + "..."
            if st.button(label, use_container_width=True, key=f"ex_{example[:20]}"):
                st.session_state.pending_query = example
                st.rerun()

    st.divider()

    run_clicked = st.button("Run Research", type="primary", disabled=not query.strip())

    if run_clicked and query.strip():
        st.session_state.pop("report", None)
        st.session_state.pop("logs", None)
        st.session_state.pop("error", None)

        with st.status("Running research pipeline...", expanded=True) as status:
            st.write("Fetching evidence and running agents — this takes 1–3 minutes.")
            report, logs, error = _run_pipeline(query)

        if error:
            status.update(label="Research failed.", state="error")
            st.error(error)
            st.session_state.logs = logs
        else:
            status.update(label="Research complete!", state="complete", expanded=False)
            st.session_state.report = report
            st.session_state.logs = logs

    # --- Results panel ---
    if "report" in st.session_state:
        report: MarkdownResearchReport = st.session_state.report

        m1, m2, m3 = st.columns(3)
        m1.metric("Confidence", report.confidence.capitalize())
        m2.metric("Method", report.method_used)
        m3.metric("Citations", len(report.citations))

        logs = st.session_state.get("logs", [])
        if logs:
            with st.expander("Research activity log", expanded=False):
                for entry in logs:
                    st.text(entry)

        st.divider()
        md_text = plain_markdown(report)
        html = markdown_to_html(md_text)
        st.markdown(MARKDOWN_CSS, unsafe_allow_html=True)
        st.markdown(f'<div class="md-report">{html}</div>', unsafe_allow_html=True)

        st.divider()
        try:
            pdf_bytes = markdown_to_pdf_bytes(md_text)
            st.download_button(
                label="Download as PDF",
                data=pdf_bytes,
                file_name="research_report.pdf",
                mime="application/pdf",
            )
        except Exception as exc:
            st.warning(f"PDF export unavailable: {exc}")

    elif st.session_state.get("logs") and st.session_state.get("error"):
        with st.expander("Activity log (failed run)", expanded=True):
            for entry in st.session_state.get("logs", []):
                st.text(entry)


if __name__ == "__main__":
    main()
