from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import math
import re
import subprocess
import sys
import time
import urllib.request
import http.cookiejar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymysql
import pymysql.cursors

from backend.settings import get_app_config, get_crawler_config, get_mysql_config


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DEFAULT_CONFIG = ROOT / ".env"
SCHEMA_FILE = ROOT / "schema.sql"
BASE_URL = "https://recruitment.metax-tech.com"
LIST_API = f"{BASE_URL}/api/outer/ats-apply/website/jobs/v2"
DETAIL_API = f"{BASE_URL}/api/outer/ats-apply/website/job"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


@dataclass(frozen=True)
class Channel:
    key: str
    name: str
    table: str
    site_id: int
    url: str


class HttpClient:
    def __init__(self) -> None:
        cookie_jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))

    def text(self, url: str, timeout: int) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"})
        with self.opener.open(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace")

    def json(self, url: str, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "User-Agent": UA,
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Origin": BASE_URL,
                "Referer": BASE_URL,
            },
            method="POST",
        )
        with self.opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))


def load_config(path: Path) -> dict[str, Any]:
    return get_app_config()


def parse_init_data(page_html: str) -> dict[str, Any]:
    match = re.search(r'<input[^>]+id=["\']init-data["\'][^>]+value=["\'](.*?)["\']\s*>', page_html, re.S)
    if not match:
        raise RuntimeError("Could not find #init-data in recruitment page.")
    return json.loads(html.unescape(match.group(1)))


def decrypt_response(response: dict[str, Any], aes_iv: str) -> dict[str, Any]:
    if "necromancer" not in response:
        return response
    plaintext = aes_cbc_decrypt(response["data"], response["necromancer"], aes_iv)
    return json.loads(plaintext)


def aes_cbc_decrypt(ciphertext_b64: str, key: str, iv: str) -> str:
    try:
        from Crypto.Cipher import AES
        from Crypto.Util.Padding import unpad

        cipher = AES.new(key.encode("utf-8"), AES.MODE_CBC, iv.encode("utf-8"))
        plaintext = unpad(cipher.decrypt(base64.b64decode(ciphertext_b64)), AES.block_size)
        return plaintext.decode("utf-8")
    except ImportError:
        return aes_cbc_decrypt_with_node(ciphertext_b64, key, iv)


def aes_cbc_decrypt_with_node(ciphertext_b64: str, key: str, iv: str) -> str:
    node_script = r"""
const crypto = require('crypto');
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const decipher = crypto.createDecipheriv(
  'aes-128-cbc',
  Buffer.from(input.key, 'utf8'),
  Buffer.from(input.iv, 'utf8')
);
let out = decipher.update(input.data, 'base64', 'utf8');
out += decipher.final('utf8');
process.stdout.write(out);
"""
    proc = subprocess.run(
        ["node", "-e", node_script],
        input=json.dumps({"data": ciphertext_b64, "key": key, "iv": iv}),
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=True,
    )
    return proc.stdout


def normalize_response_data(response: dict[str, Any]) -> Any:
    if response.get("success") is False:
        raise RuntimeError(response.get("msg") or "Moka API request failed.")
    return response.get("data", response)


def parse_datetime(value: Any) -> str | None:
    if not value:
        return None
    if isinstance(value, str):
        cleaned = value.replace("Z", "+00:00")
        try:
            return dt.datetime.fromisoformat(cleaned).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    return None


def strip_html(value: Any) -> str:
    if not value:
        return ""
    text = re.sub(r"(?i)<br\s*/?>", "\n", str(value))
    text = re.sub(r"(?i)</p\s*>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def join_unique(values: list[Any]) -> str | None:
    seen: list[str] = []
    for value in values:
        if value is None:
            continue
        item = str(value).strip()
        if item and item not in seen:
            seen.append(item)
    return "；".join(seen) if seen else None


def experience_label(job: dict[str, Any], channel_key: str) -> str | None:
    if channel_key == "campus":
        return "应届毕业生"
    min_exp = job.get("minExperience")
    max_exp = job.get("maxExperience")
    if min_exp is None and max_exp is None:
        return None
    if min_exp is None:
        return f"{max_exp}年以下"
    if max_exp is None:
        return f"{min_exp}年以上"
    return f"{min_exp}-{max_exp}年"


def build_location_city_map(init: dict[str, Any]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    for group in init.get("jobsGroupedByLocation") or []:
        label = group.get("label")
        for row in group.get("locationRows") or []:
            if label and row.get("id") is not None:
                mapping[int(row["id"])] = label
    return mapping


def job_locations(job: dict[str, Any], location_city_map: dict[int, str]) -> tuple[str | None, str | None]:
    locations = job.get("locations") or []
    cities = []
    addresses = []
    for loc in locations:
        loc_id = loc.get("id")
        mapped_city = location_city_map.get(int(loc_id)) if loc_id is not None else None
        cities.append(mapped_city or loc.get("cityName") or loc.get("city") or loc.get("label") or city_from_address(loc.get("address")))
        addresses.append(loc.get("address"))
    return join_unique(cities), join_unique(addresses)


def city_from_address(address: Any) -> str | None:
    if not address:
        return None
    text = str(address)
    for city in ["北京市", "上海市", "南京市", "杭州市", "武汉市", "长沙市", "深圳市", "成都市", "绵阳市"]:
        if city[:2] in text or city in text:
            return city
    return None


def build_job_detail(detail: dict[str, Any], fallback: dict[str, Any]) -> str:
    parts = []
    source = detail or fallback
    for label, keys in [
        ("岗位职责", ["jobDescription", "description", "responsibility", "responsibilities"]),
        ("任职要求", ["requirement", "jobRequirement", "requirements", "qualification"]),
        ("职位介绍", ["summary", "intro", "content"]),
    ]:
        values = [strip_html(source.get(key)) for key in keys if source.get(key)]
        text = "\n".join(v for v in values if v)
        if text:
            parts.append(f"{label}：\n{text}")
    if parts:
        return "\n\n".join(parts)
    return strip_html(json.dumps(source, ensure_ascii=False))


def fetch_detail(
    client: HttpClient,
    job: dict[str, Any],
    org_id: str,
    site_id: int,
    aes_iv: str,
    timeout: int,
) -> dict[str, Any]:
    payload = {"orgId": org_id, "siteId": site_id, "jobId": job["id"], "locale": "zh-CN"}
    encrypted = client.json(DETAIL_API, payload, timeout)
    decrypted = decrypt_response(encrypted, aes_iv)
    data = normalize_response_data(decrypted)
    return data if isinstance(data, dict) else {}


def fetch_jobs(channel: Channel, org_id: str, page_size: int, timeout: int, sleep_seconds: float) -> list[dict[str, Any]]:
    client = HttpClient()
    init = parse_init_data(client.text(channel.url, timeout))
    aes_iv = init["aesIv"]
    total = (init.get("jobStats") or {}).get("total") or len(init.get("jobs") or [])
    pages = max(1, math.ceil(total / page_size))
    jobs_by_id: dict[str, dict[str, Any]] = {}

    location_city_map = build_location_city_map(init)
    for page in range(1, pages + 1):
        payload = {
            "orgId": org_id,
            "siteId": channel.site_id,
            "limit": page_size,
            "offset": (page - 1) * page_size,
            "needStat": True,
            "locale": "zh-CN",
        }
        encrypted = client.json(LIST_API, payload, timeout)
        decrypted = decrypt_response(encrypted, aes_iv)
        data = normalize_response_data(decrypted)
        rows = extract_job_rows(data)
        for row in rows:
            if row.get("id"):
                jobs_by_id[row["id"]] = row
        time.sleep(sleep_seconds)

    # If the paging endpoint shape changes, keep the first page from init-data.
    for row in init.get("jobs") or []:
        if row.get("id"):
            jobs_by_id.setdefault(row["id"], row)

    result = []
    for job in jobs_by_id.values():
        detail = fetch_detail(client, job, org_id, channel.site_id, aes_iv, timeout)
        result.append(to_record(job, detail, channel, location_city_map))
        time.sleep(sleep_seconds)
    return result


def extract_job_rows(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if not isinstance(data, dict):
        return []
    for key in ["jobs", "list", "rows", "items", "records"]:
        value = data.get(key)
        if isinstance(value, list):
            return [x for x in value if isinstance(x, dict)]
    for value in data.values():
        rows = extract_job_rows(value)
        if rows:
            return rows
    return []


def to_record(
    job: dict[str, Any],
    detail: dict[str, Any],
    channel: Channel,
    location_city_map: dict[int, str],
) -> dict[str, Any]:
    merged = {**job, **detail}
    city, address = job_locations(merged, location_city_map)
    department = merged.get("department") or {}
    zhineng = merged.get("zhineng") or {}
    record = {
        "source_job_id": merged.get("id") or job.get("id"),
        "site_id": channel.site_id,
        "job_name": merged.get("title") or job.get("title"),
        "job_code": merged.get("mjCode"),
        "status": merged.get("status"),
        "city": city,
        "address": address,
        "department": department.get("name") if isinstance(department, dict) else department,
        "job_function": zhineng.get("name") if isinstance(zhineng, dict) else zhineng,
        "education": merged.get("education"),
        "commitment": merged.get("commitment"),
        "experience": experience_label(merged, channel.key),
        "published_at": parse_datetime(merged.get("publishedAt")),
        "updated_at": parse_datetime(merged.get("updatedAt")),
        "job_detail": build_job_detail(detail, merged),
        "raw_json": json.dumps(merged, ensure_ascii=False),
    }
    return record


def connect_mysql(config: dict[str, Any], database: str | None = None):
    mysql = get_mysql_config()
    return pymysql.connect(
        host=mysql["host"],
        port=int(mysql.get("port", 3306)),
        user=mysql["user"],
        password=mysql["password"],
        database=database if database is not None else mysql["database"],
        charset=mysql.get("charset", "utf8mb4"),
        cursorclass=pymysql.cursors.DictCursor,
    )


def ensure_database(config: dict[str, Any]) -> None:
    database = config["mysql"]["database"]
    charset = config["mysql"].get("charset", "utf8mb4")
    with connect_mysql(config, database=None) as conn:
        with conn.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{database}` DEFAULT CHARACTER SET {charset}")
        conn.commit()


def apply_schema(config: dict[str, Any]) -> None:
    ensure_database(config)
    statements = [s.strip() for s in SCHEMA_FILE.read_text(encoding="utf-8").split(";") if s.strip()]
    with connect_mysql(config) as conn:
        with conn.cursor() as cur:
            for statement in statements:
                cur.execute(statement)
        conn.commit()


def upsert_records(config: dict[str, Any], table: str, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    columns = table_columns(table)
    assignments = ", ".join(f"{col}=VALUES({col})" for col in columns if col not in {"source_job_id", "site_id"})
    sql = f"""
        INSERT INTO {table} ({", ".join(columns)})
        VALUES ({", ".join(["%s"] * len(columns))})
        ON DUPLICATE KEY UPDATE {assignments}
    """
    values = [tuple(row.get(col) for col in columns) for row in rows]
    with connect_mysql(config) as conn:
        with conn.cursor() as cur:
            cur.executemany(sql, values)
        conn.commit()
    return len(rows)


def table_columns(table: str) -> list[str]:
    base = [
        "source_job_id",
        "site_id",
        "job_name",
        "job_code",
        "status",
        "city",
        "address",
        "department",
        "job_function",
    ]
    if table == "social_jobs":
        extra = ["experience"]
    elif table == "campus_jobs":
        extra = ["education", "commitment", "experience"]
    elif table == "referral_jobs":
        extra = ["education", "experience"]
    else:
        raise ValueError(f"Unknown jobs table: {table}")
    return base + extra + ["published_at", "updated_at", "job_detail", "raw_json"]


def channels_from_config(config: dict[str, Any], selected: list[str] | None) -> list[Channel]:
    channels = []
    raw_channels = get_crawler_config()["channels"]
    for key, item in raw_channels.items():
        if selected and key not in selected:
            continue
        channels.append(
            Channel(
                key=key,
                name=item["name"],
                table=item["table"],
                site_id=int(item["site_id"]),
                url=item["url"],
            )
        )
    return channels


def main() -> None:
    parser = argparse.ArgumentParser(description="Crawl Metax Moka jobs into MySQL.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--channel", action="append", choices=["social", "campus", "referral"])
    parser.add_argument("--init-db", action="store_true", help="Create database and tables before crawling.")
    parser.add_argument("--dry-run", action="store_true", help="Crawl and print counts without writing MySQL.")
    args = parser.parse_args()

    config = load_config(args.config)
    crawler = config["crawler"]
    channels = channels_from_config(config, args.channel)
    timeout = int(crawler.get("request_timeout_seconds", 30))
    page_size = int(crawler.get("page_size", 50))
    sleep_seconds = float(crawler.get("sleep_seconds", 0.2))

    if args.init_db and not args.dry_run:
        apply_schema(config)

    for channel in channels:
        print(f"Crawling {channel.name} ({channel.site_id})...")
        rows = fetch_jobs(channel, crawler["org_id"], page_size, timeout, sleep_seconds)
        if args.dry_run:
            print(f"  fetched {len(rows)} rows; first={rows[0]['job_name'] if rows else '-'}")
        else:
            count = upsert_records(config, channel.table, rows)
            print(f"  upserted {count} rows into {channel.table}")


if __name__ == "__main__":
    main()
