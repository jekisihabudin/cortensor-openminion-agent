"""Research-brief agent built on the OpenMinion 0.1 Python SDK.

Workflow (one useful, repeatable job): take a topic, search the public web
with the read-only tools, open the most relevant pages, and return one cited
brief as Markdown + JSON. The model is configured in agents.json; the
default provider is a free keyless OpenAI-compatible endpoint, so the agent
runs with no API key and no spending.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from openminion import Agent, AgentOutputValidationError, ProviderError
from pydantic import BaseModel, Field

from .tools import fetch_url, recorded_urls, search_web

MAX_TOOL_CALLS = 6
TURN_TIMEOUT_SECONDS = 600

INSTRUCTIONS = (
    "You are a careful research assistant. Research the user's topic with "
    "the read-only web tools, then return one cited brief. Your FIRST action "
    "must be a search_web call — never answer from memory and never refuse "
    "for lack of live data, because the tools give you the live data. Rules: "
    "call search_web 2-3 times with different angles; open the 2-3 most "
    "relevant pages with fetch_url; use at most 6 tool calls in total; "
    "cite ONLY URLs the tools actually returned; if a tool fails, say so "
    "briefly in the summary and use only what the tools returned; write "
    "the brief in the same language as the topic. "
    "IMPORTANT: call search_web and fetch_url with ONLY their normal "
    "arguments (query, count, url). Do NOT add a task_update field to any "
    "tool call — the task is already set and adding one breaks the run. "
    "YOUR FINAL ANSWER MUST BE PLAIN MARKDOWN PROSE — do NOT return JSON, "
    "a JSON object, or a code block. Format it exactly like this: a short "
    "title line, then a 3-5 sentence summary paragraph, then 3-6 numbered "
    "key points (one per line, starting with '1. ', '2. ', ...), then a "
    "line that says 'Sumber:' followed by the full URLs of every source "
    "you used, one URL per line. The brief is incomplete without the "
    "Sumber section — list at least 3 URLs there. Copy the URLs exactly "
    "as the tools returned them."
)


class Brief(BaseModel):
    """Structured brief returned by the agent."""

    title: str = Field(description="Short title of the brief.")
    summary: str = Field(description="3-5 sentence summary of the findings.")
    key_points: list[str] = Field(description="3-6 bullet findings.")
    citations: list[str] = Field(
        description="Source URLs actually returned by the tools."
    )


def slugify(text: str) -> str:
    """Make a filesystem-safe slug from a topic."""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:60] or "brief"


def _brief_from_raw_text(topic: str, raw_text: str) -> Brief:
    """Fallback when the model reply is not valid structured output.

    The agent instructions ask for Markdown prose: a title line, a summary
    paragraph, numbered key points, and a 'Sumber:' section with one URL
    per line. The runtime prefixes the final answer with the agent id
    (``brief-agent: ...``) and the closure judge may re-list the sources
    as numbered items, so strip both before parsing.
    """
    text = raw_text.strip()
    # Strip a leading "<agent-id>: " prefix added by the runtime.
    text = re.sub(r"^[A-Za-z][\w-]*:\s+", "", text, count=1)
    lines = [line.strip() for line in text.splitlines()]

    def _clean_heading(line: str) -> str:
        return line.lstrip("#").strip().strip("*").strip()

    title = topic.strip()
    for line in lines:
        if not line:
            continue
        if line.startswith("#"):
            candidate = _clean_heading(line)
            if candidate:
                title = candidate
            break
        if len(line) < 100:
            title = line.strip("*").strip()
        break

    # Key points: numbered or bulleted list items, markdown cleaned.
    # Items containing a URL are sources, not points. A plain line right
    # after a point line is that point's description.
    points: list[str] = []
    for index, line in enumerate(lines):
        match = re.match(r"^(?:\d+[.)]|[-*•])\s+(.+)$", line)
        if not match:
            continue
        point = match.group(1).strip()
        # Strip bold/italic markers (including unbalanced leftovers such
        # as "**" after a nested "*...*" title).
        point = re.sub(r"\*\*([^*]+)\*\*", r"\1", point)
        point = point.replace("**", "").strip("*").strip()
        if not point or "http" in point:
            continue
        if index + 1 < len(lines):
            nxt = lines[index + 1]
            if (
                nxt
                and not nxt.startswith(("#", "Sumber", "Sources"))
                and not re.match(r"^(?:\d+[.)]|[-*•])\s+", nxt)
                and not nxt.startswith(("http://", "https://"))
                and len(nxt) > 20
            ):
                title_part = point.rstrip(":").strip()
                desc = re.sub(r"\*\*([^*]+)\*\*", r"\1", nxt)
                desc = desc.replace("**", "").strip()
                point = f"{title_part}: {desc}"
        if point not in points:
            points.append(point)
    points = points[:6]

    # Summary: first substantial paragraph that is not a heading, list
    # item, or URL line.
    summary = ""
    for line in lines:
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith(("Sumber", "Sources")):
            continue
        if re.match(r"^(?:\d+[.)]|[-*•])\s+", line):
            continue
        if line.startswith(("http://", "https://")):
            continue
        if len(line) < 40:
            continue
        summary = re.sub(r"\*\*([^*]+)\*\*", r"\1", line)
        break
    if not summary:
        summary = text[:1500] or "The model returned no usable summary."

    urls: list[str] = []
    for url in re.findall(r"https?://[^\s\"')\]]+", text):
        url = url.rstrip(".,)")
        if url not in urls:
            urls.append(url)

    return Brief(
        title=title,
        summary=summary,
        key_points=points,
        citations=urls,
    )


def _render_markdown(topic: str, brief: Brief, model: str) -> str:
    lines = [f"# {brief.title}", ""]
    lines.append(f"**Topic:** {topic}")
    lines.append(
        "**Generated:** "
        + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        + f" | **Model:** {model} (via OpenMinion 0.1)"
    )
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(brief.summary)
    lines.append("")
    if brief.key_points:
        lines.append("## Key points")
        lines.append("")
        for point in brief.key_points:
            lines.append(f"- {point}")
        lines.append("")
    lines.append("## Sources")
    lines.append("")
    if brief.citations:
        for index, url in enumerate(brief.citations, start=1):
            lines.append(f"{index}. {url}")
    else:
        lines.append("No sources were returned by the tools for this run.")
    lines.append("")
    return "\n".join(lines)


def _model_label_from_config(config_path: str | Path) -> str:
    """Name the real model from the agent config (never hardcode one)."""
    try:
        config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unknown model"
    agents = config.get("agents") or {}
    default_agent = config.get("default_agent") or next(iter(agents), "")
    overrides = (agents.get(default_agent) or {}).get(
        "provider_config_overrides"
    ) or {}
    if not overrides:
        overrides = (config.get("providers") or {}).get("openai") or {}
    model = str(overrides.get("model") or "unknown model").strip()
    base_url = str(overrides.get("base_url") or "")
    if "generativelanguage.googleapis.com" in base_url:
        return f"Gemini {model} (free tier)"
    if "pollinations.ai" in base_url:
        return f"Pollinations {model} (free, no key)"
    return model


def run_brief(
    topic: str,
    *,
    config_path: str | Path,
    output_dir: str | Path,
    model_label: str | None = None,
) -> dict:
    """Run one research brief and write the Markdown + JSON artifacts."""
    topic = topic.strip()
    if not topic:
        raise ValueError("topic is empty")
    if model_label is None:
        model_label = _model_label_from_config(config_path)
    # The free endpoint ignores the credential, but the SDK requires the
    # credential variable to be set for a custom OpenAI-compatible provider.
    os.environ.setdefault("OPENAI_COMPATIBLE_API_KEY", "free")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    with Agent(
        instructions=INSTRUCTIONS,
        output_type=Brief,
        config_path=str(config_path),
        agent_id="brief-agent",
        tools=[search_web, fetch_url],
        session_id=f"brief-{slugify(topic)}",
    ) as agent:
        try:
            result = agent.run(
                f"Research this topic and return the brief: {topic}\n"
                f"Use at most {MAX_TOOL_CALLS} tool calls.",
                timeout_seconds=TURN_TIMEOUT_SECONDS,
            )
            brief = result.output
        except AgentOutputValidationError as exc:
            brief = _brief_from_raw_text(topic, exc.raw_text)
        except ProviderError:
            raise

    # Citations come from the URLs the tools actually returned during this
    # run (recorded by the tools themselves). The model sometimes forgets
    # to list its sources, so merge its citations with the recorded ones.
    seen: list[str] = []
    for url in list(brief.citations) + recorded_urls():
        if url not in seen:
            seen.append(url)
    brief = Brief(
        title=brief.title,
        summary=brief.summary,
        key_points=brief.key_points,
        citations=seen[:6],
    )

    slug = slugify(topic)
    markdown_path = output_dir / f"brief-{slug}.md"
    json_path = output_dir / f"brief-{slug}.json"
    markdown_path.write_text(
        _render_markdown(topic, brief, model_label), encoding="utf-8"
    )
    json_path.write_text(
        brief.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    return {
        "topic": topic,
        "brief": brief,
        "markdown_path": str(markdown_path),
        "json_path": str(json_path),
    }
