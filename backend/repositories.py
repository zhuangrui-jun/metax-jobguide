from __future__ import annotations

from typing import Any

from backend.db import get_connection


CHANNELS = {
    "social": {
        "name": "社会招聘",
        "table": "social_jobs",
        "filters": ["city", "department", "job_function", "experience"],
    },
    "campus": {
        "name": "校园招聘",
        "table": "campus_jobs",
        "filters": ["city", "department", "job_function", "education", "commitment", "experience"],
    },
    "referral": {
        "name": "内部推荐",
        "table": "referral_jobs",
        "filters": ["city", "department", "job_function", "education", "experience"],
    },
}

PUBLIC_COLUMNS = [
    "id",
    "source_job_id",
    "site_id",
    "job_name",
    "job_code",
    "status",
    "city",
    "address",
    "department",
    "job_function",
    "published_at",
    "updated_at",
    "job_detail",
]


def get_channel(channel: str) -> dict[str, Any]:
    if channel not in CHANNELS:
        raise ValueError(f"Unknown channel: {channel}")
    return CHANNELS[channel]


def list_channels() -> list[dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            result = []
            for key, meta in CHANNELS.items():
                cur.execute(f"SELECT COUNT(*) AS total FROM {meta['table']}")
                result.append({"key": key, "name": meta["name"], "total": cur.fetchone()["total"]})
            return result


def get_filters(channel: str) -> dict[str, list[str]]:
    meta = get_channel(channel)
    filters: dict[str, list[str]] = {}
    with get_connection() as conn:
        with conn.cursor() as cur:
            for field in meta["filters"]:
                cur.execute(
                    f"""
                    SELECT DISTINCT {field} AS value
                    FROM {meta['table']}
                    WHERE {field} IS NOT NULL AND {field} <> ''
                    ORDER BY {field}
                    """
                )
                values = []
                for row in cur.fetchall():
                    value = row["value"]
                    if field in {"city", "address"} and isinstance(value, str):
                        for item in split_multi_value(value):
                            if item not in values:
                                values.append(item)
                    elif value not in values:
                        values.append(value)
                filters[field] = values
    return filters


def search_jobs(channel: str, filters: dict[str, Any], keyword: str | None, limit: int, offset: int) -> dict[str, Any]:
    meta = get_channel(channel)
    where, params = _build_where(meta, filters, keyword)
    select_columns = _select_columns(meta)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS total FROM {meta['table']} {where}", params)
            total = cur.fetchone()["total"]
            cur.execute(
                f"""
                SELECT {select_columns}
                FROM {meta['table']}
                {where}
                ORDER BY published_at DESC, id DESC
                LIMIT %s OFFSET %s
                """,
                params + [limit, offset],
            )
            rows = [_normalize_job_row(row, channel) for row in cur.fetchall()]
    return {"total": total, "items": rows}


def jobs_for_recommendation(
    channel: str,
    filters: dict[str, Any],
    keyword: str | None,
    limit: int = 300,
) -> dict[str, Any]:
    return search_jobs(channel, filters, keyword, limit=limit, offset=0)


def jobs_by_ids(channel: str, job_ids: list[int]) -> list[dict[str, Any]]:
    if not job_ids:
        return []

    meta = get_channel(channel)
    select_columns = _select_columns(meta)
    normalized_ids = [int(job_id) for job_id in job_ids]
    placeholders = ", ".join(["%s"] * len(normalized_ids))
    order_expr = ", ".join(str(job_id) for job_id in normalized_ids)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {select_columns}
                FROM {meta['table']}
                WHERE id IN ({placeholders})
                ORDER BY FIELD(id, {order_expr})
                """,
                normalized_ids,
            )
            return [_normalize_job_row(row, channel) for row in cur.fetchall()]


def split_multi_value(value: str) -> list[str]:
    normalized = value.replace("，", ",").replace("、", ",").replace("；", ",").replace(";", ",")
    return [item.strip() for item in normalized.split(",") if item.strip()]


def _select_columns(meta: dict[str, Any]) -> str:
    columns = PUBLIC_COLUMNS[:]
    for field in ["education", "commitment", "experience"]:
        if field in meta["filters"]:
            columns.insert(-3, field)
    return ", ".join(columns)


def _build_where(meta: dict[str, Any], filters: dict[str, Any], keyword: str | None) -> tuple[str, list[Any]]:
    clauses = []
    params: list[Any] = []
    for field in meta["filters"]:
        value = filters.get(field)
        if value:
            clauses.append(f"{field} LIKE %s")
            params.append(f"%{value}%")
    if keyword:
        clauses.append("(job_name LIKE %s OR job_detail LIKE %s OR department LIKE %s OR job_function LIKE %s)")
        like = f"%{keyword}%"
        params.extend([like, like, like, like])
    if not clauses:
        return "", params
    return "WHERE " + " AND ".join(clauses), params


def _normalize_job_row(row: dict[str, Any], channel: str) -> dict[str, Any]:
    row["channel"] = channel
    for key in ["published_at", "updated_at"]:
        if row.get(key):
            row[key] = row[key].strftime("%Y-%m-%d")
    detail = row.get("job_detail") or ""
    row["job_detail_preview"] = detail[:220]
    return row
