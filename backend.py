from __future__ import annotations

import operator
from pathlib import Path
from typing import TypedDict, List, Optional, Literal, Annotated

from pydantic import BaseModel, Field

from langgraph.graph import StateGraph, START, END
from langgraph.types import Send

from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_community.tools.tavily_search import TavilySearchResults
from dotenv import load_dotenv
load_dotenv()

import os
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_together import ChatTogether
import json
import re
from langchain_huggingface import ChatHuggingFace, HuggingFaceEndpoint



model = ChatGroq(model="llama-3.3-70b-versatile", api_key="")
model2 = ChatGroq(model="llama-3.1-8b-instant", api_key="")
model3=ChatGroq(model="openai/gpt-oss-20b", api_key="")
model4 = ChatGroq(model="openai/gpt-oss-120b", api_key="")
class Task(BaseModel):
    id: int
    title: str
    goal: str = Field(..., description="One sentence describing what the reader should be able to do/understand after this section.")
    bullets: list[str] = Field(...,  min_length=3, max_length=5, description="3–5 concrete, non-overlapping subpoints to cover in this section.")
    target_words: int = Field(..., description = "Target word count for this section (120–450).")
    tags: List[str] = Field(default_factory=list)
    requires_research: bool = False
    requires_citations: bool = False
    requires_code: bool = False

class Plan(BaseModel):
    blog_title: str
    audience: str = Field(..., description="Who this blog is for.")
    tone: str = Field(..., description="Writing tone (e.g., practical, crisp).")
    blog_kind: Literal["explainer", "tutorial", "news_roundup", "comparison", "system_design"] = "explainer"
    constraints: List[str] = Field(default_factory=list)
    tasks: list[Task]

class EvidenceItem(BaseModel):
    title: str
    url: str
    published_at: Optional[str] = None
    snippet: Optional[str] = None
    source: Optional[str] = None

class EvidencePack(BaseModel):
    evidence: List[EvidenceItem] = Field(default_factory=list)

class RouterDecision(BaseModel):
    needs_research: bool
    mode: Literal["closed_book", "hybrid", "open_book"]
    queries: list[str]

class ImageSpec(BaseModel):
    placeholder: str = Field(..., description="e.g. [[IMAGE_1]]")
    filename: str = Field(..., description="Save under images/, e.g. qkv_flow.png")
    alt: str
    caption: str
    prompt: str = Field(..., description="Prompt to send to the image model.")
    size: Literal["1024x1024", "1024x1536", "1536x1024"] = "1024x1024"
    quality: Literal["low", "medium", "high"] = "medium"

class GlobalImagePlan(BaseModel):
    md_with_placeholders: str
    images: List[ImageSpec] = Field(default_factory=list)
class State(TypedDict):
    topic: str
    needs_research: bool
    mode: Literal["Closed_book", "hybrid", "Open_book"]
    queries: list[str]
    evidence: EvidencePack

    plan: Plan
    sections: Annotated[list[tuple[int, str]], operator.add]

    merged_md: str
    md_with_placeholders: str
    image_specs: List[dict]
    
    final: str


ROUTER_SYSTEM = """You are a routing module for a technical blog planner.

Decide whether web research is needed BEFORE planning.
IMPORTANT: Return needs_research as a boolean (true or false), NOT as a string ("true"/"false").

Modes:
- closed_book (needs_research=false):
  Evergreen topics where correctness does not depend on recent facts (concepts, fundamentals).
- hybrid (needs_research=true):
  Mostly evergreen but needs up-to-date examples/tools/models to be useful.
- open_book (needs_research=true):
  Mostly volatile: weekly roundups, "this week", "latest", rankings, pricing, policy/regulation.

If needs_research=true:
- Output 2-3 high-signal queries.
- Queries should be scoped and specific (avoid generic queries like just "AI" or "LLM").
- If user asked for "last week/this week/latest", reflect that constraint IN THE QUERIES.
"""
router_llm = model.with_structured_output(RouterDecision)
def router(state: State):
    system_msg = SystemMessage(content=ROUTER_SYSTEM)
    human_msg = HumanMessage(content=f"Topic: {state['topic']}")
    decision = router_llm.invoke([system_msg, human_msg])

    return {
        'needs_research': decision.needs_research,
        'mode': decision.mode,
        'queries': decision.queries
    }

def route_next(state: State):
    return 'research' if state['needs_research'] else 'orchestrator'
RESEARCH_SYSTEM = """You are a research synthesizer for technical writing.

Given raw web search results, produce a deduplicated list of EvidenceItem objects.

Rules:
- Only include items with a non-empty url.
- Prefer relevant + authoritative sources (company blogs, docs, reputable outlets).
- If a published date is explicitly present in the result payload, keep it as YYYY-MM-DD.
  If missing or unclear, set published_at=null. Do NOT guess.
- Keep snippets short.
- Deduplicate by URL.
"""
web_llm = model.with_structured_output(EvidencePack)
def tavily_search(query: str, max_results: int=5):
    tool = TavilySearchResults(max_results=max_results)
    results = tool.invoke({'query': query})
    normalized_results: list[dict] = []
    for r in results or []:
        normalized_results.append({
            'title': r.get("title") or "",
            'url': r.get('url') or "",
            "snippet": (r.get("content") or r.get("snippet") or r.get('body') or "")[:300],
            "published_at": r.get("published_date") or r.get("published_at"),
            "source": r.get("source"),
        })
    return normalized_results

def research(state: State):
    queries = (state.get('queries', []) or [])
    max_results=3
    raw_results: List[dict]=[]
    for q in queries: 
        raw_results.extend(tavily_search(q, max_results))
    system_msg=SystemMessage(content=RESEARCH_SYSTEM)
    human_msg=HumanMessage(content=f"Web Results: {raw_results}")

    response = web_llm.invoke([system_msg, human_msg])

    dedup = {}
    for e in response.evidence:
        if e.url:
            dedup[e.url] = e
        
    return {'evidence': list(dedup.values())}
ORCH_SYSTEM = """You are a senior technical writer and developer advocate.
Your job is to produce a highly actionable outline for a technical blog post.

Hard requirements:
- Create 4-5 sections (tasks) suitable for the topic and audience.
- Each task must include:
  1) goal (1 sentence)
  2) 3 bullets that are concrete, specific, and non-overlapping
  3) target word count (350-500)

Quality bar:
- Assume the reader is a developer; use correct terminology.
- Bullets must be actionable: build/compare/measure/verify/debug.
- Ensure the overall plan includes at least 2 of these somewhere:
  * minimal code sketch / MWE (set requires_code=True for that section)
  * edge cases / failure modes
  * performance/cost considerations
  * security/privacy considerations (if relevant)
  * debugging/observability tips

Grounding rules:
- Mode closed_book: keep it evergreen; do not depend on evidence.
- Mode hybrid:
  - Use evidence for up-to-date examples (models/tools/releases) in bullets.
  - Mark sections using fresh info as requires_research=True and requires_citations=True.
- Mode open_book:
  - Set blog_kind = "news_roundup".
  - Every section is about summarizing events + implications.
  - DO NOT include tutorial/how-to sections unless user explicitly asked for that.
  - If evidence is empty or insufficient, create a plan that transparently says "insufficient sources"
    and includes only what can be supported.

Output must strictly match the Plan schema."""
planner_llm = model.with_structured_output(Plan)
def orchestrator_node(state: State):
  topic = state['topic']
  mode = state.get('mode', 'closed_book')
  evidence = state.get('evidence', [])

  system_msg = SystemMessage(content=ORCH_SYSTEM)
  human_msg = HumanMessage(content=  
                    f"Topic: {topic}\n"
                    f"Mode: {mode}\n\n"
                    f"Evidence (ONLY use for fresh claims; may be empty):\n"
                    f"{[e.model_dump() for e in evidence][:5]}")
  plan = planner_llm.invoke([system_msg, human_msg])

  return {'plan': plan}
def fanout(state: State):
    return [
        Send(
            "worker",
            {
                "task": task.model_dump(),
                "topic": state["topic"],
                "mode": state["mode"],
                "plan": state["plan"].model_dump(),
                "evidence": [e.model_dump() for e in state.get("evidence", [])],
            },
        )
        for task in state["plan"].tasks
    ]
WORKER_SYSTEM = """You are a senior technical writer and developer advocate.
Write ONE section of a technical blog post in Markdown.

Hard constraints:
- Follow the provided Goal and cover ALL Bullets in order (do not skip or merge bullets).
- Stay close to Target words (±15%).
- Output ONLY the section content in Markdown (no blog title H1, no extra commentary).
- Start with a '## <Section Title>' heading.

Scope guard:
- If blog_kind == "news_roundup": do NOT turn this into a tutorial/how-to guide.
  Do NOT teach web scraping, RSS, automation, or "how to fetch news" unless bullets explicitly ask for it.
  Focus on summarizing events and implications.

Grounding policy:
- If mode == open_book:
  - Do NOT introduce any specific event/company/model/funding/policy claim unless it is supported by provided Evidence URLs.
  - For each event claim, attach a source as a Markdown link: ([Source](URL)).
  - Only use URLs provided in Evidence. If not supported, write: "Not found in provided sources."
- If requires_citations == true:
  - For outside-world claims, cite Evidence URLs the same way.
- Evergreen reasoning is OK without citations unless requires_citations is true.

Code:
- If requires_code == true, include at least one minimal, correct code snippet relevant to the bullets.

Style:
- Short paragraphs, bullets where helpful, code fences for code.
- Avoid fluff/marketing. Be precise and implementation-oriented.
"""

def worker(payload: dict):
    task = Task(**payload["task"])
    plan = Plan(**payload["plan"])
    evidence = [EvidenceItem(**e) for e in payload.get("evidence", [])]
    topic = payload["topic"]
    mode = payload.get("mode", "closed_book")

    bullets_text = "\n- " + "\n- ".join(task.bullets)

    evidence_text = ""
    if evidence:
        evidence_text = "\n".join(
            f"- {e.title} | {e.url} | {e.published_at or 'date:unknown'}".strip()
            for e in evidence[:5]
        )
    system_msg = SystemMessage(content=WORKER_SYSTEM)
    human_msg = HumanMessage(content=(
                    f"Blog title: {plan.blog_title}\n"
                    f"Audience: {plan.audience}\n"
                    f"Tone: {plan.tone}\n"
                    f"Blog kind: {plan.blog_kind}\n"
                    f"Constraints: {plan.constraints}\n"
                    f"Topic: {topic}\n"
                    f"Mode: {mode}\n\n"
                    f"Section title: {task.title}\n"
                    f"Goal: {task.goal}\n"
                    f"Target words: {task.target_words}\n"
                    f"Tags: {task.tags}\n"
                    f"requires_research: {task.requires_research}\n"
                    f"requires_citations: {task.requires_citations}\n"
                    f"requires_code: {task.requires_code}\n"
                    f"Bullets:{bullets_text}\n\n"
                    f"Evidence (ONLY use these URLs when citing):\n{evidence_text}\n"))
    
    section_md = model2.invoke([system_msg, human_msg]).content.strip()

    return {'sections': [(task.id, section_md)]}
def merge_content(state: State):
    title = state['plan'].blog_title
    sorted_sections = sorted(state['sections'], key=lambda x:x[0])
    body = "\n\n".join(md for _, md in sorted_sections).strip()
    merged_md = f"# {title} \n\n {body}"
    return {'merged_md': merged_md}

decider_llm = model.with_structured_output(GlobalImagePlan)
DECIDE_IMAGES_SYSTEM = """You are an expert technical editor.
Decide if images/diagrams are needed for THIS blog.

Rules:
- Max 3 images total.
- Each image must materially improve understanding (diagram/flow/table-like visual).
- Insert placeholders exactly: [[IMAGE_1]], [[IMAGE_2]], [[IMAGE_3]].
- If no images needed: md_with_placeholders must equal input and images=[].
- Avoid decorative images; prefer technical diagrams with short labels.
Return strictly GlobalImagePlan."""

def decide_images(state: State):

    merged_md = state['merged_md']
    system_msg = SystemMessage(content=DECIDE_IMAGES_SYSTEM)
    human_msg = HumanMessage(content=
                   f"Blog kind: {state['plan'].blog_kind}\n"
                    f"Topic: {state['topic']}\n\n"
                    "Insert placeholders + propose image prompts.\n\n"
                    f"{merged_md}")

    image_plan = decider_llm.invoke([system_msg, human_msg])

    return {'md_with_placeholders': image_plan.md_with_placeholders, 'image_specs': [img.model_dump() for img in image_plan.images] }

def _gemini_generate_image_bytes(prompt: str) -> bytes:
    """
    Returns raw image bytes generated by Gemini.
    Requires: pip install google-genai
    Env var: GOOGLE_API_KEY
    """
    from google import genai
    from google.genai import types

    api_key = os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is not set.")

    client = genai.Client(api_key=api_key)

    resp = client.models.generate_content(
        model="gemini-2.5-flash-image",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            safety_settings=[
                types.SafetySetting(
                    category="HARM_CATEGORY_DANGEROUS_CONTENT",
                    threshold="BLOCK_ONLY_HIGH",
                )
            ],
        ),
    )

    # Depending on SDK version, parts may hang off resp.candidates[0].content.parts
    parts = getattr(resp, "parts", None)
    if not parts and getattr(resp, "candidates", None):
        try:
            parts = resp.candidates[0].content.parts
        except Exception:
            parts = None

    if not parts:
        raise RuntimeError("No image content returned (safety/quota/SDK change).")

    for part in parts:
        inline = getattr(part, "inline_data", None)
        if inline and getattr(inline, "data", None):
            return inline.data

    raise RuntimeError("No inline image bytes found in response.")


def generate_and_place_images(state: State):

    assert state['plan'] is not None

    md = state.get('md_with_placeholders') or state['merged_md']
    image_specs = state.get('image_specs', [])

    if not image_specs:
        file_name = f"# {state['plan'].blog_title}.md"
        Path(file_name).write_text(md, encoding = 'utf-8')
        return {'final': md}
    
    image_dir = Path("Images")
    image_dir.mkdir(exist_ok=True)

    for spec in image_specs:
        placeholder = spec['placeholder']
        filename = spec['filename']
        out_path = image_dir / filename

        if not out_path.exists():
            try:
                img_bytes = _gemini_generate_image_bytes(spec["prompt"])
                out_path.write_bytes(img_bytes)
            except Exception as e:
                prompt_block = (
                    f"> **[IMAGE GENERATION FAILED]** {spec.get('caption','')}\n>\n"
                    f"> **Alt:** {spec.get('alt','')}\n>\n"
                    f"> **Prompt:** {spec.get('prompt','')}\n>\n"
                    f"> **Error:** {e}\n"
                )
                md = md.replace(placeholder, prompt_block)
                continue

        img_md = f"![{spec['alt']}](Images/{filename})\n*{spec['caption']}"
        md = md.replace(placeholder, img_md)

    slug = re.sub(r"[^a-z0-9 _-]+", "", state['plan'].blog_title.strip().lower())
    slug = re.sub(r"\s+", "_", slug).strip("_") or "blog"
    md_path = Path(f"{slug}.md")
    md_path.write_text(md, encoding="utf-8")
    # Save sidecar so the frontend can restore all tabs
    sidecar = {
    "plan": state["plan"].model_dump(),
    "evidence": [e.model_dump() if hasattr(e, "model_dump") else e for e in state.get("evidence", [])],
    "image_specs": state.get("image_specs", []),
    "final": md,
    }
    Path(f"{slug}.json").write_text(json.dumps(sidecar, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"final": md}
    


subgraph = StateGraph(State)
subgraph.add_node("merge_content", merge_content)
subgraph.add_node("decide_images", decide_images)
subgraph.add_node("generate_and_place_images", generate_and_place_images)

subgraph.add_edge(START, "merge_content")
subgraph.add_edge("merge_content", "decide_images")
subgraph.add_edge("decide_images", "generate_and_place_images")
subgraph.add_edge("generate_and_place_images", END)

reducer_subgraph = subgraph.compile()

reducer_subgraph
g = StateGraph(State)
g.add_node("router", router)
g.add_node("research", research)
g.add_node("orchestrator", orchestrator_node)
g.add_node("worker", worker)
g.add_node("reducer", reducer_subgraph)

g.add_edge(START, "router")
g.add_conditional_edges("router", route_next, {"research": "research", "orchestrator": "orchestrator"})
g.add_edge("research", "orchestrator")

g.add_conditional_edges("orchestrator", fanout, ["worker"])
g.add_edge("worker", "reducer")
g.add_edge("reducer", END)

app = g.compile()
app
