# Metax Jobs Crawler

This project crawls Metax Moka recruitment jobs into three MySQL tables:

- `social_jobs`
- `campus_jobs`
- `referral_jobs`

## Configure Environment

Runtime configuration is centralized in `.env`. A template is available at `.env.example`.

```bash
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_password
MYSQL_DATABASE=campus_recruitment

OPENAI_API_KEY=
OPENAI_BASE_URL=
OPENAI_MODEL=gpt-4.1-mini

BACKEND_HOST=127.0.0.1
BACKEND_PORT=8001
VITE_API_BASE_URL=http://127.0.0.1:8001
```

Backend server settings are read from `config/database.yaml` first, then fall back to `.env`:

```yaml
server:
  host: "127.0.0.1"
  port: 8001
```

Milvus vector database settings are stored in `config/milvus.yaml`.

The project uses three Milvus collections to match the three MySQL job tables:

```text
social_jobs   -> metax_social_jobs
campus_jobs   -> metax_campus_jobs
referral_jobs -> metax_referral_jobs
```

Each vector record stores a Milvus primary key, MySQL `job_id`, lightweight filter fields, `embedding_text`, `content_hash`, and the dense vector field `embedding`.

Preview vector sync without connecting to Milvus:

```bash
python scripts/sync_milvus_vectors.py --dry-run --limit 2
```

Sync all three collections after Milvus is running and `pymilvus` is installed:

```bash
python scripts/sync_milvus_vectors.py
```

To use DeepSeek or another OpenAI-compatible API, fill the same three keys:

```bash
OPENAI_API_KEY=your_deepseek_key
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_MODEL=deepseek-v4-flash
```

DeepSeek also supports `deepseek-v4-pro`. The older aliases `deepseek-chat` and `deepseek-reasoner` are still available for now, but the current DeepSeek docs recommend the V4 model names.

## Install Dependencies

```bash
python -m pip install -r requirements.txt
```

`pycryptodome` is recommended for AES decryption. If it is not installed, the crawler falls back to local Node.js `crypto`.

## Create Tables And Import

```bash
python scripts/crawl_jobs_to_mysql.py --init-db
```

Import one channel only:

```bash
python scripts/crawl_jobs_to_mysql.py --init-db --channel social
python scripts/crawl_jobs_to_mysql.py --init-db --channel campus
python scripts/crawl_jobs_to_mysql.py --init-db --channel referral
```

Test crawling without writing MySQL:

```bash
python scripts/crawl_jobs_to_mysql.py --channel social --dry-run
```

## Run MVP

Backend:

```bash
python -m backend.run
```

Frontend:

```bash
npm.cmd run dev -- --host 127.0.0.1 --port 5173
```
