from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.agent import (
    make_initial_state,
    prepare_recommendation_context,
    recommend_graph,
    recommendation_meta,
    stream_llm_recommendation,
)
from backend.repositories import CHANNELS, get_filters, list_channels, search_jobs
from backend.settings import get_app_config


app = FastAPI(title="Metax Job Recommendation MVP")
config = get_app_config()

app.add_middleware(
    CORSMiddleware,
    allow_origins=config["server"]["allowed_origins"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RecommendRequest(BaseModel):
    channel: str
    filters: dict[str, Any] = Field(default_factory=dict)
    keyword: str | None = None
    message: str = ""


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/channels")
def channels():
    return {"items": list_channels()}


@app.get("/api/filters/{channel}")
def filters(channel: str):
    _ensure_channel(channel)
    return {"filters": get_filters(channel)}


@app.get("/api/jobs/{channel}")
def jobs(
    channel: str,
    city: str | None = None,
    department: str | None = None,
    job_function: str | None = None,
    education: str | None = None,
    commitment: str | None = None,
    experience: str | None = None,
    keyword: str | None = None,
    limit: int = Query(default=12, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
):
    _ensure_channel(channel)
    filters = {
        "city": city,
        "department": department,
        "job_function": job_function,
        "education": education,
        "commitment": commitment,
        "experience": experience,
    }
    return search_jobs(channel, filters, keyword, limit=limit, offset=offset)


@app.post("/api/recommend")
def recommend(request: RecommendRequest):
    _ensure_channel(request.channel)
    try:
        result = recommend_graph.invoke(
            make_initial_state(request.channel, request.filters, request.keyword, request.message)
        )
        return {
            "recommendation": result["recommendation"],
            "jobs": result["jobs"],
            "meta": recommendation_meta(result),
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/recommend/stream")
def recommend_stream(request: RecommendRequest):
    _ensure_channel(request.channel)
    headers = {
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(
        stream_recommendation_events(request),
        media_type="application/x-ndjson",
        headers=headers,
    )


def stream_recommendation_events(request: RecommendRequest) -> Iterator[str]:
    try:
        yield ndjson({"type": "status", "message": "正在进行 MySQL 初筛..."})
        state = make_initial_state(request.channel, request.filters, request.keyword, request.message)

        yield ndjson({"type": "status", "message": "正在进行 Milvus 语义召回..."})
        state = prepare_recommendation_context(state)

        yield ndjson({"type": "meta", "meta": recommendation_meta(state), "jobs": state["jobs"]})
        yield ndjson({"type": "status", "message": "LLM 开始生成推荐..."})

        for content in stream_llm_recommendation(state):
            if content:
                yield ndjson({"type": "delta", "content": content})
        yield ndjson({"type": "done"})
    except Exception as exc:
        yield ndjson({"type": "error", "message": str(exc)})


def ndjson(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str) + "\n"


def _ensure_channel(channel: str) -> None:
    if channel not in CHANNELS:
        raise HTTPException(status_code=404, detail=f"Unknown channel: {channel}")
