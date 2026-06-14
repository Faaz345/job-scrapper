# Job Agent

Python CLI for collecting job listings from Naukri, RemoteOK, and Wellfound into CSV files.

## Setup

```powershell
cd "C:\Users\faazr\OneDrive\Desktop\job-agent"
python -m pip install -e .
```

For Naukri headless mode, install Playwright's Chrome dependencies if needed:

```powershell
python -m playwright install chrome
```

For Wellfound, create `.env` from `.env.example` and set:

```text
FIRECRAWL_API_KEY=your_key_here
```

For AI natural-language parsing with DeepSeek, also set:

```text
DEEPSEEK_API_KEY=your_key_here
```

## Commands

RemoteOK only, no browser:

```powershell
python -m job_agent "Backend Developer" --sources remoteok --limit 25 --output output\backend_developer_remoteok.csv
```

Naukri headless:

```powershell
python -m job_agent "Product Manager roles in Mumbai" --sources naukri --headless --pages 3 --limit 30 --output output\product_manager_mumbai.csv
```

Naukri + RemoteOK headless:

```powershell
python -m job_agent "Backend Developer" --sources naukri,remoteok --headless --pages 3 --limit 50 --output output\backend_developer_all.csv
```

Wellfound after adding `FIRECRAWL_API_KEY`:

```powershell
python -m job_agent "Product Manager roles in Mumbai" --sources wellfound --limit 10 --output output\wellfound_product_manager_mumbai.csv
```

All implemented sources:

```powershell
python -m job_agent "Data Scientist remote" --sources naukri,remoteok,wellfound --headless --pages 3 --limit 75 --output output\data_scientist_all.csv
```

AI natural-language mode with DeepSeek:

```powershell
python -m job_agent "I want 300 frontend jobs in India from all platforms" --ai --headless
```

Explicit CLI flags still win over AI-inferred values:

```powershell
python -m job_agent "find remote frontend jobs" --ai --sources remoteok --limit 100 --output output\remoteok_frontend_ai.csv
```

The CLI summary prints:

- `Requested limit`: what you asked for with `--limit`
- `Fetched jobs`: how many jobs the scrapers returned
- `Saved jobs`: how many rows were written after deduplication
- Per-source counts

## Query Parsing

The CLI accepts natural language queries and extracts `job_title` plus optional `location`.

Examples:

- `Find product manager roles in Mumbai` -> `Product Manager`, `Mumbai`
- `Backend developer jobs in Bangalore` -> `Backend Developer`, `Bangalore`
- `Data Scientist remote` -> `Data Scientist`, `Remote`
- `PM roles in Mumbai` -> `Product Manager`, `Mumbai`

With `--ai`, the CLI asks DeepSeek to infer a richer search intent:

- corrected role title
- location or remote intent
- sources when the prompt mentions all platforms or a specific platform
- limit when the prompt includes a number
- related search terms for future expansion

## Tests

```powershell
python -m pytest tests/ -v
```

The Wellfound tests mock Firecrawl and do not consume API credits.

## Web App

Install Python and web dependencies:

```powershell
python -m pip install -e .
cd web
npm install
```

Start the API:

```powershell
python -m uvicorn job_agent.web_api:app --reload --host 127.0.0.1 --port 8000
```

Start the React app in a second terminal:

```powershell
cd web
npm run dev -- --port 5173
```

Open:

```text
http://127.0.0.1:5173
```

For cloud memory, set `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` in `.env`.
Create this Supabase table:

```sql
create table if not exists job_user_memory (
  user_id text primary key,
  payload jsonb not null,
  updated_at timestamptz not null default now()
);
```
