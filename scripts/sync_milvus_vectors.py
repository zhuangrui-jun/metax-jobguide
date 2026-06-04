from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.db import get_connection
from backend.milvus_store import (
    SYNC_COLUMNS,
    build_embedding_text,
    embed_texts,
    ensure_collection,
    get_milvus_client,
    preflight_embedding,
    to_milvus_entity,
)
from backend.repositories import CHANNELS
from backend.settings import get_embedding_config, get_milvus_config


CHANNEL_LABELS = {
    "social": "社会招聘",
    "campus": "校园招聘",
    "referral": "内部推荐",
}


def fetch_rows(channel: str, limit: int | None = None) -> list[dict[str, Any]]:
    collection = get_milvus_config()["collections"][channel]
    table = collection["mysql_table"]
    columns = columns_for_channel(channel)
    sql = f"SELECT {', '.join(columns)} FROM {table} ORDER BY id"
    params: list[Any] = []
    if limit:
        sql += " LIMIT %s"
        params.append(limit)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())


def columns_for_channel(channel: str) -> list[str]:
    columns = SYNC_COLUMNS[:]
    filters = CHANNELS[channel]["filters"]
    for field in ["education", "commitment", "experience"]:
        if field in filters and field not in columns:
            columns.insert(-3, field)
    return columns


def recreate_collections(channels: list[str]) -> None:
    client = get_milvus_client()
    config = get_milvus_config()
    for channel in channels:
        name = config["collections"][channel]["name"]
        if client.has_collection(name):
            client.drop_collection(collection_name=name)
            print(f"{channel}: dropped existing collection {name}")


def sync_channel(channel: str, dry_run: bool, limit: int | None) -> int:
    config = get_milvus_config()
    embedding = get_embedding_config()
    collection = config["collections"][channel]
    rows = fetch_rows(channel, limit=limit)
    print(f"{channel}: read {len(rows)} rows from {collection['mysql_table']}")

    prepared = []
    for row in rows:
        text = build_embedding_text(row, CHANNEL_LABELS[channel])
        prepared.append((row, text))

    if dry_run:
        if prepared:
            row, text = prepared[0]
            print(f"{channel}: collection={collection['name']} sample_id={row['id']} text_chars={len(text)}")
            print(safe_console(text[:500].replace("\n", " ")))
        return len(prepared)

    client = get_milvus_client()
    ensure_collection(client, channel)

    batch_size = int(embedding["batch_size"])
    vector_field = config["milvus"]["vector_field"]
    total = 0
    for start in range(0, len(prepared), batch_size):
        batch = prepared[start : start + batch_size]
        texts = [text for _, text in batch]
        vectors = embed_texts(texts, text_type="document")
        entities = [
            to_milvus_entity(channel, row, text, vector)
            for (row, text), vector in zip(batch, vectors, strict=True)
        ]
        for entity in entities:
            if len(entity[vector_field]) != int(embedding["dimension"]):
                raise RuntimeError(
                    f"Embedding dimension mismatch: got {len(entity[vector_field])}, "
                    f"expected {embedding['dimension']}"
                )
        client.upsert(collection_name=collection["name"], data=entities)
        total += len(entities)
        print(f"{channel}: upserted {total}/{len(prepared)}")
    return total


def safe_console(text: str) -> str:
    return text.replace("\xa0", " ").encode("gbk", errors="replace").decode("gbk")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync MySQL job rows into Milvus collections.")
    parser.add_argument("--channel", action="append", choices=["social", "campus", "referral"])
    parser.add_argument("--dry-run", action="store_true", help="Build embedding text without connecting to Milvus.")
    parser.add_argument("--limit", type=int, default=None, help="Limit rows per channel, useful for testing.")
    parser.add_argument("--recreate", action="store_true", help="Drop selected Milvus collections after embedding preflight.")
    args = parser.parse_args()

    channels = args.channel or ["social", "campus", "referral"]
    if args.recreate and args.dry_run:
        raise SystemExit("--recreate cannot be used with --dry-run")
    if not args.dry_run:
        preflight_embedding()
    if args.recreate:
        recreate_collections(channels)

    total = 0
    for channel in channels:
        total += sync_channel(channel, dry_run=args.dry_run, limit=args.limit)
    print(f"done: {total} rows")


if __name__ == "__main__":
    main()
