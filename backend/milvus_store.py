from __future__ import annotations

import hashlib
import time
from typing import Any

import requests
from requests import RequestException
from openai import OpenAI

from backend.settings import get_embedding_config, get_milvus_config


SYNC_COLUMNS = [
    "id",
    "source_job_id",
    "job_name",
    "status",
    "city",
    "address",
    "department",
    "job_function",
    "published_at",
    "updated_at",
    "job_detail",
]


def build_embedding_text(row: dict[str, Any], recruit_type_label: str) -> str:
    parts = [
        f"岗位名称：{row.get('job_name') or ''}",
        f"招聘类型：{recruit_type_label}",
        f"城市：{row.get('city') or ''}",
        f"地址：{row.get('address') or ''}",
        f"部门：{row.get('department') or ''}",
        f"职能：{row.get('job_function') or ''}",
        f"学历：{row.get('education') or ''}",
        f"经验：{row.get('experience') or ''}",
        f"职位性质：{row.get('commitment') or ''}",
        "",
        "岗位详情：",
        row.get("job_detail") or "",
    ]
    return "\n".join(parts).strip()


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def collection_for_channel(channel: str) -> dict[str, Any]:
    collections = get_milvus_config()["collections"]
    if channel not in collections:
        raise ValueError(f"Unknown Milvus channel: {channel}")
    return collections[channel]


def get_milvus_client():
    try:
        from pymilvus import MilvusClient
    except ImportError as exc:
        raise RuntimeError("pymilvus is not installed. Run: python -m pip install pymilvus") from exc

    config = get_milvus_config()["milvus"]
    kwargs = {"uri": config["uri"]}
    if config.get("token"):
        kwargs["token"] = config["token"]
    if config.get("database"):
        kwargs["db_name"] = config["database"]
    return MilvusClient(**kwargs)


def ensure_collection(client: Any, channel: str) -> None:
    from pymilvus import DataType

    config = get_milvus_config()
    milvus = config["milvus"]
    embedding = get_embedding_config()
    collection = config["collections"][channel]
    name = collection["name"]

    if client.has_collection(name):
        return

    schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field(field_name="pk", datatype=DataType.VARCHAR, is_primary=True, max_length=128)
    schema.add_field(field_name="job_id", datatype=DataType.INT64)
    schema.add_field(field_name="source_job_id", datatype=DataType.VARCHAR, max_length=128, nullable=True)
    schema.add_field(field_name="job_name", datatype=DataType.VARCHAR, max_length=512, nullable=True)
    schema.add_field(field_name="city", datatype=DataType.VARCHAR, max_length=1024, nullable=True)
    schema.add_field(field_name="department", datatype=DataType.VARCHAR, max_length=512, nullable=True)
    schema.add_field(field_name="job_function", datatype=DataType.VARCHAR, max_length=256, nullable=True)
    schema.add_field(field_name="education", datatype=DataType.VARCHAR, max_length=128, nullable=True)
    schema.add_field(field_name="commitment", datatype=DataType.VARCHAR, max_length=128, nullable=True)
    schema.add_field(field_name="experience", datatype=DataType.VARCHAR, max_length=128, nullable=True)
    schema.add_field(field_name="status", datatype=DataType.VARCHAR, max_length=64, nullable=True)
    schema.add_field(field_name="content_hash", datatype=DataType.VARCHAR, max_length=64)
    schema.add_field(field_name="embedding_text", datatype=DataType.VARCHAR, max_length=65535)
    schema.add_field(
        field_name=milvus["vector_field"],
        datatype=DataType.FLOAT_VECTOR,
        dim=int(embedding["dimension"]),
    )

    index_params = client.prepare_index_params()
    index_params.add_index(
        field_name=milvus["vector_field"],
        index_type=milvus["index_type"],
        metric_type=milvus["metric_type"],
    )
    client.create_collection(collection_name=name, schema=schema, index_params=index_params)


def embed_texts(texts: list[str], text_type: str = "document") -> list[list[float]]:
    embedding = get_embedding_config()
    provider = embedding["provider"]
    if provider == "dashscope":
        return embed_texts_dashscope(texts, text_type=text_type)
    if provider == "openai":
        return embed_texts_openai(texts)
    raise RuntimeError(f"Unsupported embedding provider: {provider}")


def embed_texts_dashscope(texts: list[str], text_type: str) -> list[list[float]]:
    embedding = get_embedding_config()
    api_key = embedding["api_key"]
    if not api_key:
        raise RuntimeError("EMBEDDING_API_KEY is required for DashScope embeddings.")

    url = embedding["base_url"].rstrip("/") + "/services/embeddings/text-embedding/text-embedding"
    parameters: dict[str, Any] = {
        "text_type": text_type,
        "dimension": int(embedding["dimension"]),
    }
    if text_type == "query" and embedding.get("query_instruct"):
        parameters["instruct"] = embedding["query_instruct"]

    timeout = int(embedding["request_timeout_seconds"])
    max_retries = int(embedding["max_retries"])
    retry_sleep = float(embedding["retry_sleep_seconds"])
    response = None
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": embedding["model"],
                    "input": {"texts": texts},
                    "parameters": parameters,
                },
                timeout=timeout,
            )
            break
        except RequestException as exc:
            if attempt >= max_retries:
                raise RuntimeError(
                    f"DashScope embedding request failed after {max_retries} attempts "
                    f"(batch_size={len(texts)}, timeout={timeout}s): {exc}"
                ) from exc
            time.sleep(retry_sleep * attempt)

    if response is None:
        raise RuntimeError("DashScope embedding request did not return a response.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError(f"DashScope embedding returned non-JSON response: HTTP {response.status_code}") from exc
    if response.status_code != 200:
        message = payload.get("message") or payload.get("code") or response.text[:300]
        raise RuntimeError(f"DashScope embedding failed: HTTP {response.status_code} {message}")

    embeddings = payload.get("output", {}).get("embeddings", [])
    if len(embeddings) != len(texts):
        raise RuntimeError(f"DashScope returned {len(embeddings)} embeddings for {len(texts)} texts.")

    ordered = sorted(enumerate(embeddings), key=lambda item: item[1].get("text_index", item[0]))
    vectors = [item["embedding"] for _, item in ordered]
    validate_embedding_dimensions(vectors, int(embedding["dimension"]))
    return vectors


def embed_texts_openai(texts: list[str]) -> list[list[float]]:
    embedding = get_embedding_config()
    api_key = embedding["api_key"]
    if not api_key:
        raise RuntimeError("EMBEDDING_API_KEY is required for OpenAI-compatible embeddings.")

    client_args = {"api_key": api_key}
    if embedding.get("base_url"):
        client_args["base_url"] = embedding["base_url"]
    client = OpenAI(**client_args)
    response = client.embeddings.create(
        model=embedding["model"],
        input=texts,
        dimensions=int(embedding["dimension"]),
    )
    vectors = [item.embedding for item in response.data]
    validate_embedding_dimensions(vectors, int(embedding["dimension"]))
    return vectors


def validate_embedding_dimensions(vectors: list[list[float]], expected_dimension: int) -> None:
    for vector in vectors:
        if len(vector) != expected_dimension:
            raise RuntimeError(
                f"Embedding dimension mismatch: got {len(vector)}, expected {expected_dimension}."
            )


def preflight_embedding() -> None:
    embed_texts(["岗位推荐向量库配置检查"], text_type="query")


def to_milvus_entity(
    channel: str,
    row: dict[str, Any],
    embedding_text: str,
    vector: list[float],
) -> dict[str, Any]:
    collection = collection_for_channel(channel)
    pk = f"{collection['primary_key_prefix']}:{row['id']}"
    return {
        "pk": pk,
        "job_id": int(row["id"]),
        "source_job_id": row.get("source_job_id") or "",
        "job_name": row.get("job_name") or "",
        "city": row.get("city") or "",
        "department": row.get("department") or "",
        "job_function": row.get("job_function") or "",
        "education": row.get("education") or "",
        "commitment": row.get("commitment") or "",
        "experience": row.get("experience") or "",
        "status": row.get("status") or "",
        "content_hash": content_hash(embedding_text),
        "embedding_text": embedding_text,
        get_milvus_config()["milvus"]["vector_field"]: vector,
    }


def build_candidate_filter(job_ids: list[int]) -> str:
    if not job_ids:
        return "job_id in []"
    ids = ", ".join(str(int(job_id)) for job_id in job_ids)
    return f"job_id in [{ids}]"


def search_milvus_jobs(
    channel: str,
    query_text: str,
    candidate_job_ids: list[int],
    limit: int | None = None,
) -> list[dict[str, Any]]:
    if not candidate_job_ids:
        return []

    config = get_milvus_config()
    collection = collection_for_channel(channel)
    milvus = config["milvus"]
    query_vector = embed_texts([query_text], text_type="query")[0]
    client = get_milvus_client()
    results = client.search(
        collection_name=collection["name"],
        data=[query_vector],
        anns_field=milvus["vector_field"],
        limit=limit or int(milvus["top_k"]),
        filter=build_candidate_filter(candidate_job_ids),
        output_fields=[
            "job_id",
            "source_job_id",
            "job_name",
            "city",
            "department",
            "job_function",
            "education",
            "commitment",
            "experience",
            "status",
        ],
    )
    hits = []
    for hit in results[0] if results else []:
        entity = hit.get("entity", {})
        hits.append(
            {
                "job_id": entity.get("job_id"),
                "score": hit.get("distance"),
                "entity": entity,
            }
        )
    return hits
