from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
LEGACY_YAML_PATH = ROOT / "config" / "database.yaml"
MILVUS_YAML_PATH = ROOT / "config" / "milvus.yaml"


CHANNELS_CONFIG = {
    "social": {
        "name": "社会招聘",
        "table": "social_jobs",
        "site_id": 58147,
        "url": "https://recruitment.metax-tech.com/social-recruitment/metax-tech/58147",
    },
    "campus": {
        "name": "校园招聘",
        "table": "campus_jobs",
        "site_id": 58131,
        "url": "https://recruitment.metax-tech.com/campus-recruitment/metax-tech/58131",
    },
    "referral": {
        "name": "内部推荐",
        "table": "referral_jobs",
        "site_id": 58132,
        "url": "https://recruitment.metax-tech.com/recommendation-recruitment/metax-tech/58132",
    },
}


def load_dotenv(path: Path = ENV_PATH) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def load_legacy_yaml(path: Path = LEGACY_YAML_PATH) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def env(name: str, default: Any = None) -> Any:
    load_dotenv()
    return os.getenv(name, default)


def env_int(name: str, default: int) -> int:
    return int(env(name, default))


def get_mysql_config() -> dict[str, Any]:
    load_dotenv()
    legacy = load_legacy_yaml().get("mysql", {})
    return {
        "host": os.getenv("MYSQL_HOST", legacy.get("host", "127.0.0.1")),
        "port": int(os.getenv("MYSQL_PORT", legacy.get("port", 3306))),
        "user": os.getenv("MYSQL_USER", legacy.get("user", "root")),
        "password": os.getenv("MYSQL_PASSWORD", legacy.get("password", "")),
        "database": os.getenv("MYSQL_DATABASE", legacy.get("database", "campus_recruitment")),
        "charset": os.getenv("MYSQL_CHARSET", legacy.get("charset", "utf8mb4")),
    }


def get_crawler_config() -> dict[str, Any]:
    load_dotenv()
    legacy = load_legacy_yaml().get("crawler", {})
    return {
        "org_id": os.getenv("CRAWLER_ORG_ID", legacy.get("org_id", "metax-tech")),
        "page_size": int(os.getenv("CRAWLER_PAGE_SIZE", legacy.get("page_size", 50))),
        "request_timeout_seconds": int(
            os.getenv("CRAWLER_REQUEST_TIMEOUT_SECONDS", legacy.get("request_timeout_seconds", 30))
        ),
        "sleep_seconds": float(os.getenv("CRAWLER_SLEEP_SECONDS", legacy.get("sleep_seconds", 0.2))),
        "channels": CHANNELS_CONFIG,
    }


def get_milvus_config() -> dict[str, Any]:
    config = load_yaml(MILVUS_YAML_PATH)
    milvus = config.setdefault("milvus", {})
    embedding = config.setdefault("embedding", {})
    milvus.setdefault("uri", "http://127.0.0.1:19530")
    milvus.setdefault("token", "")
    milvus.setdefault("database", "default")
    milvus.setdefault("vector_field", "embedding")
    milvus.setdefault("metric_type", "COSINE")
    milvus.setdefault("index_type", "AUTOINDEX")
    milvus.setdefault("top_k", 20)

    embedding.setdefault("provider", "dashscope")
    embedding.setdefault("base_url", "https://dashscope.aliyuncs.com/api/v1")
    embedding.setdefault("model", "text-embedding-v4")
    embedding.setdefault("dimension", 2048)
    embedding.setdefault("batch_size", 10)
    embedding.setdefault("request_timeout_seconds", 120)
    embedding.setdefault("max_retries", 3)
    embedding.setdefault("retry_sleep_seconds", 2)
    embedding.setdefault("query_instruct", "Given a job seeker preference, retrieve relevant job descriptions")

    config.setdefault("collections", {})
    config.setdefault("schema", {})
    return config


def get_embedding_config() -> dict[str, Any]:
    load_dotenv()
    embedding = get_milvus_config()["embedding"]
    return {
        "provider": os.getenv("EMBEDDING_PROVIDER", embedding.get("provider", "dashscope")).lower(),
        "api_key": os.getenv("EMBEDDING_API_KEY", ""),
        "base_url": os.getenv("EMBEDDING_BASE_URL", embedding.get("base_url", "https://dashscope.aliyuncs.com/api/v1")),
        "model": os.getenv("EMBEDDING_MODEL", embedding.get("model", "text-embedding-v4")),
        "dimension": int(os.getenv("EMBEDDING_DIMENSION", embedding.get("dimension", 2048))),
        "batch_size": int(os.getenv("EMBEDDING_BATCH_SIZE", embedding.get("batch_size", 10))),
        "request_timeout_seconds": int(
            os.getenv("EMBEDDING_REQUEST_TIMEOUT_SECONDS", embedding.get("request_timeout_seconds", 120))
        ),
        "max_retries": int(os.getenv("EMBEDDING_MAX_RETRIES", embedding.get("max_retries", 3))),
        "retry_sleep_seconds": float(
            os.getenv("EMBEDDING_RETRY_SLEEP_SECONDS", embedding.get("retry_sleep_seconds", 2))
        ),
        "query_instruct": os.getenv(
            "EMBEDDING_QUERY_INSTRUCT",
            embedding.get("query_instruct", "Given a job seeker preference, retrieve relevant job descriptions"),
        ),
    }


def get_app_config() -> dict[str, Any]:
    legacy = load_legacy_yaml()
    server = legacy.get("server", {})
    return {
        "mysql": get_mysql_config(),
        "crawler": get_crawler_config(),
        "milvus": get_milvus_config(),
        "embedding": get_embedding_config(),
        "llm": {
            "api_key": env("OPENAI_API_KEY", ""),
            "base_url": env("OPENAI_BASE_URL", ""),
            "model": env("OPENAI_MODEL", "gpt-4.1-mini"),
        },
        "openai": {
            "api_key": env("OPENAI_API_KEY", ""),
            "base_url": env("OPENAI_BASE_URL", ""),
            "model": env("OPENAI_MODEL", "gpt-4.1-mini"),
        },
        "server": {
            "host": server.get("host", env("BACKEND_HOST", "127.0.0.1")),
            "port": int(server.get("port", env_int("BACKEND_PORT", 8001))),
            "allowed_origins": [
                item.strip()
                for item in str(
                    ",".join(
                        server.get(
                            "allowed_origins",
                            [env("ALLOWED_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173")],
                        )
                    )
                ).split(",")
                if item.strip()
            ],
        },
    }
