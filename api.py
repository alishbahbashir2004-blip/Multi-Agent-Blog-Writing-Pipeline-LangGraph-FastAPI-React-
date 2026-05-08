"""
api.py  –  FastAPI wrapper around the LangGraph backend.
Run with:  uvicorn api:api --reload --port 8000
"""
from __future__ import annotations

import asyncio
import json
import queue
import re
import threading
from datetime import date
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ── import the compiled LangGraph app ──────────────────────────────────────
from backend import app as langgraph_app

api = FastAPI(title="Blog Writer API")

api.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── request / response schemas ─────────────────────────────────────────────
class GenerateRequest(BaseModel):
    topic: str
    as_of: str = ""

    def model_post_init(self, __context: Any) -> None:
        if not self.as_of:
            self.as_of = date.today().isoformat()


# ── serialisation helpers ──────────────────────────────────────────────────
def _serialize(obj: Any) -> Any:
    """Recursively make obj JSON-safe."""
    if obj is None:
        return None
    if hasattr(obj, "model_dump"):
        return _serialize(obj.model_dump())
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_serialize(i) for i in obj]
    if isinstance(obj, (str, int, float, bool)):
        return obj
    return str(obj)


def _summarize_state(state: dict) -> dict:
    """Return a lightweight snapshot for progress events."""
    plan = state.get("plan") or {}
    if hasattr(plan, "model_dump"):
        plan = plan.model_dump()
    evidence = state.get("evidence") or []
    sections = state.get("sections") or []
    return {
        "mode": state.get("mode"),
        "needs_research": state.get("needs_research"),
        "queries": (state.get("queries") or [])[:5],
        "evidence_count": len(evidence),
        "task_count": len((plan.get("tasks") or []) if isinstance(plan, dict) else []),
        "sections_done": len(sections),
        "has_final": bool(state.get("final")),
    }


# ── graph runner (blocking – executed in a thread) ─────────────────────────
def _run_graph(inputs: dict, q: "queue.Queue[Optional[dict]]") -> None:
    try:
        last_state: dict = {}
        streamed_ok = False

        # ── try streaming first ────────────────────────────────────────────
        try:
            for chunk in langgraph_app.stream(inputs, stream_mode="updates"):
                streamed_ok = True
                if isinstance(chunk, dict):
                    for node_name, node_output in chunk.items():
                        if isinstance(node_output, dict):
                            last_state.update(node_output)
                        q.put({
                            "type": "node_done",
                            "node": str(node_name),
                            "summary": _summarize_state(last_state),
                        })
        except Exception as stream_err:
            q.put({"type": "log", "msg": f"[stream] {stream_err} – falling back to invoke"})

        # ── if streaming gave us a valid final state, use it; else invoke ──
        if streamed_ok and last_state.get("final"):
            q.put({"type": "final", "data": _serialize(last_state)})
        else:
            q.put({"type": "log", "msg": "Invoking graph (full run)…"})
            result = langgraph_app.invoke(inputs)
            q.put({"type": "final", "data": _serialize(result)})

    except Exception as e:
        q.put({"type": "error", "message": str(e)})
    finally:
        q.put(None)  # sentinel – tells the SSE loop to stop


# ── /api/generate  (SSE endpoint) ─────────────────────────────────────────
@api.post("/api/generate")
async def generate_blog(request: GenerateRequest):
    if not request.topic.strip():
        raise HTTPException(status_code=400, detail="topic is required")

    inputs: dict = {
        "topic": request.topic.strip(),
        "mode": "",
        "needs_research": False,
        "queries": [],
        "evidence": [],
        "plan": None,
        "as_of": request.as_of,
        "recency_days": 7,
        "sections": [],
        "merged_md": "",
        "md_with_placeholders": "",
        "image_specs": [],
        "final": "",
    }

    q: "queue.Queue[Optional[dict]]" = queue.Queue()
    thread = threading.Thread(target=_run_graph, args=(inputs, q), daemon=True)
    thread.start()

    async def event_stream():
        while True:
            try:
                # wait up to 3 min for the next item
                item = await asyncio.to_thread(q.get, True, 180)
            except Exception:
                yield _sse({"type": "error", "message": "Timeout waiting for graph result"})
                break

            if item is None:
                yield _sse({"type": "done"})
                break

            yield _sse(item)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, default=str)}\n\n"


# ── /api/blogs  – list saved .md files ────────────────────────────────────
@api.get("/api/blogs")
async def list_blogs():
    cwd = Path(".")
    files = sorted(
        [p for p in cwd.glob("*.md") if p.is_file()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    result = []
    for p in files[:50]:
        try:
            md = p.read_text(encoding="utf-8", errors="replace")
            title = _extract_md_title(md, p.stem)
        except Exception:
            title = p.stem
        result.append({
            "slug": p.stem,
            "filename": p.name,
            "title": title,
            "mtime": p.stat().st_mtime,
        })
    return result


# ── /api/blog/{slug}  – load one blog ─────────────────────────────────────
@api.get("/api/blog/{slug}")
async def get_blog(slug: str):
    # basic path traversal guard
    if re.search(r"[/\\]", slug):
        raise HTTPException(status_code=400, detail="Invalid slug")

    md_path = Path(f"{slug}.md")
    if not md_path.exists():
        raise HTTPException(status_code=404, detail="Blog not found")

    md = md_path.read_text(encoding="utf-8", errors="replace")
    sidecar = None
    sidecar_path = Path(f"{slug}.json")
    if sidecar_path.exists():
        try:
            sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    return {"markdown": md, "sidecar": sidecar}


# ── static image serving ───────────────────────────────────────────────────
_images_dir = Path("Images")
if _images_dir.exists():
    api.mount("/images", StaticFiles(directory=str(_images_dir)), name="images")


# ── helpers ────────────────────────────────────────────────────────────────
def _extract_md_title(md: str, fallback: str) -> str:
    for line in md.splitlines():
        if line.startswith("# "):
            return line[2:].strip() or fallback
    return fallback


# ── dev entry point ────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(api, host="0.0.0.0", port=8000, reload=False)