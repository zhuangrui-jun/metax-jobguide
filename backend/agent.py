from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from openai import OpenAI

from backend.milvus_store import search_milvus_jobs
from backend.repositories import CHANNELS, jobs_by_ids, jobs_for_recommendation
from backend.settings import get_app_config


MAX_MYSQL_CANDIDATES = 300
MAX_VECTOR_CANDIDATES = 12


class RecommendState(TypedDict):
    channel: str
    filters: dict[str, Any]
    keyword: str | None
    message: str
    candidate_total: int
    candidate_jobs: list[dict[str, Any]]
    vector_hits: list[dict[str, Any]]
    jobs: list[dict[str, Any]]
    recommendation: str
    retrieval_note: str


def make_initial_state(channel: str, filters: dict[str, Any], keyword: str | None, message: str) -> RecommendState:
    return {
        "channel": channel,
        "filters": filters,
        "keyword": keyword,
        "message": message,
        "candidate_total": 0,
        "candidate_jobs": [],
        "vector_hits": [],
        "jobs": [],
        "recommendation": "",
        "retrieval_note": "",
    }


def load_candidates(state: RecommendState) -> dict[str, Any]:
    result = jobs_for_recommendation(
        state["channel"],
        state.get("filters") or {},
        state.get("keyword"),
        limit=MAX_MYSQL_CANDIDATES,
    )
    return {
        "candidate_total": result["total"],
        "candidate_jobs": result["items"],
    }


def retrieve_with_milvus(state: RecommendState) -> dict[str, Any]:
    candidates = state.get("candidate_jobs") or []
    if not candidates:
        return {"jobs": [], "vector_hits": [], "retrieval_note": "MySQL 初筛没有候选岗位。"}

    query_text = build_query_text(state)
    if not query_text:
        return {
            "jobs": candidates[:MAX_VECTOR_CANDIDATES],
            "vector_hits": [],
            "retrieval_note": "用户没有补充偏好，使用 MySQL 初筛结果按发布时间推荐。",
        }

    candidate_ids = [int(job["id"]) for job in candidates]
    try:
        hits = search_milvus_jobs(
            state["channel"],
            query_text,
            candidate_ids,
            limit=min(MAX_VECTOR_CANDIDATES, len(candidate_ids)),
        )
    except Exception as exc:
        return {
            "jobs": candidates[:MAX_VECTOR_CANDIDATES],
            "vector_hits": [],
            "retrieval_note": f"Milvus 检索失败，已回退到 MySQL 初筛结果：{exc.__class__.__name__}",
        }

    hit_ids = [int(hit["job_id"]) for hit in hits if hit.get("job_id")]
    ranked_jobs = jobs_by_ids(state["channel"], hit_ids)
    score_by_id = {int(hit["job_id"]): hit.get("score") for hit in hits if hit.get("job_id")}
    for job in ranked_jobs:
        job["semantic_score"] = score_by_id.get(int(job["id"]))

    if not ranked_jobs:
        return {
            "jobs": candidates[:MAX_VECTOR_CANDIDATES],
            "vector_hits": hits,
            "retrieval_note": "Milvus 没有命中候选岗位，已回退到 MySQL 初筛结果。",
        }

    return {
        "jobs": ranked_jobs,
        "vector_hits": hits,
        "retrieval_note": f"MySQL 初筛 {state.get('candidate_total', len(candidates))} 条，Milvus 语义召回 {len(ranked_jobs)} 条。",
    }


def prepare_recommendation_context(state: RecommendState) -> RecommendState:
    state.update(load_candidates(state))
    state.update(retrieve_with_milvus(state))
    return state


def recommendation_meta(state: RecommendState) -> dict[str, Any]:
    return {
        "candidate_total": state.get("candidate_total", 0),
        "retrieved_total": len(state.get("jobs", [])),
        "retrieval_note": state.get("retrieval_note", ""),
    }


def call_llm(state: RecommendState) -> dict[str, Any]:
    api_key = get_llm_api_key()
    if not state.get("jobs"):
        return {"recommendation": "当前筛选条件下没有找到岗位。可以放宽城市、部门、学历或经验条件后再试。"}
    if not api_key:
        return {"recommendation": fallback_recommendation(state, "还没有配置 OPENAI_API_KEY，先返回语义检索候选。")}

    client = get_llm_client(api_key)
    model = get_llm_model()
    try:
        response = client.chat.completions.create(model=model, messages=build_llm_messages(state), stream=False)
    except Exception as exc:
        return {"recommendation": fallback_recommendation(state, f"LLM 调用失败，先返回语义检索候选：{exc.__class__.__name__}")}

    text = response.choices[0].message.content if response.choices else None
    if text:
        return {"recommendation": text}
    return {"recommendation": fallback_recommendation(state, "模型返回为空，先返回语义检索候选。")}


def stream_llm_recommendation(state: RecommendState) -> Iterator[str]:
    api_key = get_llm_api_key()
    if not state.get("jobs"):
        yield "当前筛选条件下没有找到岗位。可以放宽城市、部门、学历或经验条件后再试。"
        return
    if not api_key:
        yield fallback_recommendation(state, "还没有配置 OPENAI_API_KEY，先返回语义检索候选。")
        return

    client = get_llm_client(api_key)
    stream = client.chat.completions.create(
        model=get_llm_model(),
        messages=build_llm_messages(state),
        stream=True,
    )

    reasoning_open = False
    for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        reasoning = getattr(delta, "reasoning_content", None)
        if reasoning:
            if not reasoning_open:
                reasoning_open = True
                yield "<think>"
            yield reasoning
        content = getattr(delta, "content", None)
        if content:
            if reasoning_open:
                reasoning_open = False
                yield "</think>\n"
            yield content
    if reasoning_open:
        yield "</think>\n"


def get_llm_api_key() -> str:
    config = get_app_config()
    return config["llm"]["api_key"] or os.getenv("OPENAI_API_KEY", "")


def get_llm_model() -> str:
    config = get_app_config()
    return config["llm"]["model"] or os.getenv("OPENAI_MODEL", "gpt-4.1-mini")


def get_llm_client(api_key: str) -> OpenAI:
    config = get_app_config()
    llm = config["llm"]
    client_args = {"api_key": api_key}
    if llm.get("base_url"):
        client_args["base_url"] = llm["base_url"]
    return OpenAI(**client_args)


def build_llm_messages(state: RecommendState) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "你是专业、谨慎的岗位推荐顾问。你只能根据输入的真实候选岗位做推荐，"
                "不能编造岗位、薪资、流程或公司信息。输出中文，简洁但有判断。"
            ),
        },
        {"role": "user", "content": build_llm_prompt(state)},
    ]


def build_query_text(state: RecommendState) -> str:
    parts = []
    if state.get("message"):
        parts.append(f"用户偏好：{state['message']}")
    if state.get("keyword"):
        parts.append(f"关键词：{state['keyword']}")
    active_filters = {key: value for key, value in (state.get("filters") or {}).items() if value}
    if active_filters:
        filter_text = "；".join(f"{key}={value}" for key, value in active_filters.items())
        parts.append(f"筛选条件：{filter_text}")
    return "\n".join(parts).strip()


def build_llm_prompt(state: RecommendState) -> str:
    channel_name = CHANNELS[state["channel"]]["name"]
    job_blocks = []
    for idx, job in enumerate(state["jobs"], start=1):
        job_blocks.append(
            "\n".join(
                [
                    f"{idx}. 岗位ID：{job.get('id')}",
                    f"岗位名称：{job.get('job_name')}",
                    f"招聘类型：{channel_name}",
                    f"城市：{job.get('city') or '未注明'}",
                    f"部门：{job.get('department') or '未注明'}",
                    f"职能：{job.get('job_function') or '未注明'}",
                    f"学历：{job.get('education') or '未注明'}",
                    f"经验：{job.get('experience') or '未注明'}",
                    f"职位性质：{job.get('commitment') or '未注明'}",
                    f"语义召回分：{format_score(job.get('semantic_score'))}",
                    f"岗位信息：{(job.get('job_detail') or job.get('job_detail_preview') or '')[:1000]}",
                ]
            )
        )

    return f"""
请根据用户偏好，从候选岗位中推荐最值得优先看的 3-5 个岗位。

推荐要求：
1. 只能推荐候选岗位里真实存在的岗位，必须带岗位ID和岗位名称。
2. 每个岗位说明“为什么匹配”“需要确认的风险/不确定点”“投递建议”。
3. 如果用户信息不足，先用一句话说明你做了哪些假设。
4. 不要输出候选列表之外的岗位，不要编造薪资、面试流程或福利。
5. 结尾给出一个“下一步可以补充的信息”。

用户偏好：
{state.get("message") or "用户没有额外描述，请结合筛选条件和岗位内容推荐。"}

关键词：
{state.get("keyword") or "无"}

筛选条件：
{state.get("filters") or {}}

召回说明：
{state.get("retrieval_note") or "无"}

候选岗位：
{chr(10).join(job_blocks)}
""".strip()


def fallback_recommendation(state: RecommendState, reason: str) -> str:
    lines = [reason, "", state.get("retrieval_note") or "已根据当前条件返回候选岗位。", "", "可优先查看："]
    for idx, job in enumerate((state.get("jobs") or [])[:5], start=1):
        tags = " / ".join(
            item
            for item in [
                job.get("city"),
                job.get("department"),
                job.get("job_function"),
                job.get("education"),
                job.get("experience"),
            ]
            if item
        )
        lines.append(f"{idx}. [{job.get('id')}] {job.get('job_name')}：{tags or '岗位信息较少，建议打开详情确认'}")
    return "\n".join(lines)


def format_score(score: Any) -> str:
    if score is None:
        return "无"
    try:
        return f"{float(score):.4f}"
    except (TypeError, ValueError):
        return str(score)


def build_recommend_graph():
    graph = StateGraph(RecommendState)
    graph.add_node("load_candidates", load_candidates)
    graph.add_node("retrieve_with_milvus", retrieve_with_milvus)
    graph.add_node("call_llm", call_llm)
    graph.add_edge(START, "load_candidates")
    graph.add_edge("load_candidates", "retrieve_with_milvus")
    graph.add_edge("retrieve_with_milvus", "call_llm")
    graph.add_edge("call_llm", END)
    return graph.compile()


recommend_graph = build_recommend_graph()
