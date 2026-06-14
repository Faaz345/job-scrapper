# Job Agent — Project Context & Architecture

---

## Problem Statement

Job searching is a tedious, repetitive process. Candidates must manually visit multiple job portals, search for relevant titles, scroll through listings, and copy-paste details into a spreadsheet — often across **several platforms every day**. This leads to:

- **Missed opportunities** — listings expire or get buried before they're seen.
- **Duplicated effort** — the same search is repeated on Naukri, RemoteOK, Wellfound, etc.
- **No single source of truth** — results are scattered across browser tabs and bookmarks.

## Solution

**Job Agent** is a Python-based automation tool that:

1. **Accepts a natural language query** containing a **job role** and optional **location**, e.g.:
   - `"Find product manager roles in Mumbai"`
   - `"Backend developer jobs in Bangalore"`
   - `"Data Scientist remote"`
   - `"Frontend Engineer"` (no location — searches all locations)
2. **Parses the query** using a deterministic rule-based parser to extract **job title** and **location**.
3. **Triggers all three job boards simultaneously** by default:
   | # | Platform | URL | Focus | Scraping Method |
   |---|----------|-----|-------|------------------|
   | 1 | **Naukri** | naukri.com | India's largest job board | Browser automation (`Playwright` — headed or headless Chrome) |
   | 2 | **RemoteOK** | remoteok.com | Remote-first roles worldwide | Public JSON API (`httpx`) |
   | 3 | **Wellfound** (formerly AngelList Talent) | wellfound.com | Startup & tech jobs | Firecrawl (`firecrawl-py` SDK) |
4. **Normalises** the data into a consistent schema.
5. **Deduplicates** across sources by `(title, company, url)` key.
6. **Stores** all results in a **CSV file** for easy filtering, sharing, and analysis.

## Query Parsing

The user provides a **freeform natural language query**. The agent parses it to extract:

| Extracted Field | Description | Example |
|-----------------|-------------|---------|
| `job_title` | The role being searched for | `"Product Manager"` |
| `location` | City / region filter (optional) | `"Mumbai"` |

**Example queries → parsed output:**

| User Query | → `job_title` | → `location` |
|------------|---------------|--------------|
| `"Find product manager roles in Mumbai"` | Product Manager | Mumbai |
| `"Backend developer jobs in Bangalore"` | Backend Developer | Bangalore |
| `"Data Scientist remote"` | Data Scientist | Remote |
| `"Frontend Engineer"` | Frontend Engineer | *(none)* |

### How Each Platform Uses the Parsed Query

| Platform | URL Pattern | Example for `"Product Manager"` + `"Mumbai"` |
|----------|-------------|-----------------------------------------------|
| **Naukri** | `/{title}-jobs-in-{location}` | `naukri.com/product-manager-jobs-in-mumbai` |
| **RemoteOK** | `/api` → filter by title + location | Filter `position` field for "Product Manager" |
| **Wellfound** | `/role/l/{title}/{location}` | `wellfound.com/role/l/product-manager/mumbai` |

> When no location is provided, scrapers omit the location filter and return results from all locations.

## Data Schema (CSV Columns)

| Column | Description |
|--------|-------------|
| `title` | Job title as listed |
| `company` | Company / organisation name |
| `location` | Job location or "Remote" |
| `salary` | Salary / compensation info (if available) |
| `url` | Direct link to the job posting |
| `source` | Platform the job was scraped from (`naukri` / `remoteok` / `wellfound`) |
| `date_posted` | Date the job was posted (if available) |
| `scraped_at` | Timestamp when the agent collected the listing |

## Tech Stack

| Layer | Choice |
|-------|--------|
| Language | Python 3.10+ |
| Naukri — Browser Automation | `Playwright` — headed Chromium or headless installed Chrome with anti-detection stealth |
| RemoteOK — Public API | `httpx` — call the public JSON endpoint (`remoteok.com/api`) |
| Wellfound — Firecrawl | `firecrawl-py` SDK — crawl & extract structured data from JS-heavy pages |
| Data Storage | CSV via `csv` / `pandas` |
| Configuration | CLI arguments or a simple config file |

## Constraints & Considerations

- **Rate limiting** — respect each platform's `robots.txt` and add polite delays.
- **Anti-bot measures** — Naukri and Wellfound are JS-heavy; may need headless browser.
- **Data freshness** — listings change rapidly; the agent captures a point-in-time snapshot.
- **Legal / ethical** — this tool is for personal use; scraping must comply with each site's ToS.

---

## Project Structure

```
job-agent/
├── docs/
│   └── context.md                 # This file — context + architecture
├── src/
│   └── job_agent/
│       ├── __init__.py
│       ├── __main__.py            # CLI entry point
│       ├── config.py              # Settings, API keys, constants
│       ├── models.py              # JobListing dataclass / schema
│       ├── query_parser.py        # NLP query parser (role + location)
│       ├── orchestrator.py        # Runs scrapers, merges, deduplicates
│       ├── csv_writer.py          # Writes normalised results to CSV
│       └── scrapers/
│           ├── __init__.py
│           ├── base.py            # Abstract BaseScraper interface
│           ├── remoteok.py        # RemoteOK — public JSON API
│           ├── naukri.py          # Naukri — Playwright browser automation
│           └── wellfound.py       # Wellfound — Firecrawl SDK
├── output/                        # Generated CSV files land here
├── tests/
│   ├── __init__.py
│   ├── test_remoteok.py
│   ├── test_naukri.py
│   ├── test_wellfound.py
│   ├── test_orchestrator.py
│   └── test_query_parser.py
├── .env.example                   # Template for API keys (Firecrawl)
├── pyproject.toml                 # Package config for pip install -e .
├── requirements.txt
└── README.md
```

## High-Level Architecture

```
  User Query
  "Find product manager roles in Mumbai"
       │
       ▼
 ┌──────────────┐
 │ Query Parser │  → job_title = "Product Manager"
 └──────┬───────┘    location  = "Mumbai"
        │
        ▼
 ┌─────────────┐
 │ Orchestrator │  (triggers all 3 boards by default)
 └──────┬──────┘
        │
   ┌────┼────────────┐
   ▼    ▼            ▼
 Naukri RemoteOK  Wellfound
   │    │            │
   │    │  ┌─────────┘
   ▼    ▼  ▼
 ┌──────────────┐
 │   Merge &    │
 │  Deduplicate │
 └──────┬───────┘
        ▼
 ┌──────────────┐
 │  CSV Writer  │  → output/Product_Manager_Mumbai_2026-06-11.csv
 └──────────────┘
        ▼
 ┌──────────────┐
 │   Console    │  → "Saved 85 jobs (Naukri: 60, RemoteOK: 15, Wellfound: 10)"
 │   Summary    │
 └──────────────┘
```

---

## Current Implementation Status

**All 5 phases are complete.** The agent takes a job role and optional location from the user and triggers all three boards (Naukri, RemoteOK, Wellfound) by default.

| Phase | Component | Status |
|-------|-----------|--------|
| 1 | Foundation & Data Model | ✅ Complete |
| 2 | RemoteOK Scraper (httpx + role-specific feeds) | ✅ Complete |
| 3 | Naukri Scraper (Playwright, headed/headless) | ✅ Complete |
| 4 | Wellfound Scraper (Firecrawl markdown parsing) | ✅ Complete |
| 5 | Orchestrator, Query Parser, CSV Writer & CLI | ✅ Complete |

### Test Suite — 47/47 Passing

| Test File | Tests | Status |
|-----------|-------|--------|
| `test_naukri.py` | 16 | ✅ |
| `test_remoteok.py` | 15 | ✅ |
| `test_wellfound.py` | 9 | ✅ |
| `test_query_parser.py` | 6 | ✅ |
| `test_orchestrator.py` | 2 | ✅ |

### Verified Live Scraping Scenarios

All scenarios output successfully to the `output/` directory:

| Scenario | Command | Result |
|----------|---------|--------|
| **All 3 boards** | `python -m job_agent "Backend Developer"` | ✅ ~90 jobs (Naukri + RemoteOK + Wellfound) |
| **With location** | `python -m job_agent "Product Manager in Mumbai"` | ✅ Location-filtered across all boards |
| **RemoteOK Only** | `python -m job_agent "Backend Developer" --sources remoteok` | ✅ ~5 jobs |
| **Naukri Only** | `python -m job_agent "Product Manager" --sources naukri` | ✅ ~60 jobs |
| **Wellfound Only** | `python -m job_agent "Data Scientist" --sources wellfound` | ✅ Firecrawl-extracted jobs |
| **Wellfound + Location** | `python -m job_agent "Software Engineer in Mumbai" --sources wellfound` | ✅ Mumbai-filtered results |
| **With limit** | `python -m job_agent "Data Scientist" --limit 20` | ✅ Caps at 20 unique jobs |
| **Custom output** | `python -m job_agent "Frontend Engineer" --output output/frontend.csv` | ✅ Custom path |

### Sample Scraped Output

| CSV File | Source | Sample Companies |
|----------|--------|------------------|
| `backend_developer_all.csv` | All 3 | Docker, Gameplay Galaxy, Obsidian Security |
| `wellfound_data_scientist.csv` | Wellfound | iSpot.TV ($113k–$142k), Prescient AI ($100k–$125k) |
| `wellfound_software_engineer_mumbai.csv` | Wellfound | ReThink (₹2L), Canopi (₹8L–₹25L) |
| `product_manager_2026-06-10.csv` | Naukri | Google, Adobe, Wells Fargo, IndiaMART |

---

## Phase-Wise Implementation Plan

### Phase 1 — Foundation & Data Model

**Goal:** Set up the project skeleton, define the shared data model, and create the base scraper interface.

| File | Purpose |
|------|---------|
| `src/job_agent/__init__.py` | Package marker |
| `src/job_agent/models.py` | `JobListing` dataclass matching the CSV schema |
| `src/job_agent/config.py` | Centralised settings — output dir, user-agent, API keys from env |
| `src/job_agent/scrapers/base.py` | `BaseScraper` ABC with `scrape(title: str) → list[JobListing]` |
| `requirements.txt` | Initial dependencies |
| `.env.example` | Template for `FIRECRAWL_API_KEY` |

**Data Model:**

```python
@dataclass
class JobListing:
    title: str
    company: str
    location: str
    salary: str          # empty string if unavailable
    url: str
    source: str          # "naukri" | "remoteok" | "wellfound"
    date_posted: str     # ISO date or empty string
    scraped_at: str      # ISO timestamp — auto-filled
```

**Base Scraper Interface:**

```python
class BaseScraper(ABC):
    SOURCE: str  # e.g. "remoteok"

    @abstractmethod
    def scrape(self, job_title: str) -> list[JobListing]:
        """Return normalised job listings for the given title."""
        ...
```

**Deliverables:**
- ✅ Virtual env & dependencies installable (`pip install -r requirements.txt`)
- ✅ `JobListing` importable and unit-testable
- ✅ `BaseScraper` contract defined

---

### Phase 2 — RemoteOK Scraper (Public JSON API)

**Goal:** Build the easiest scraper first to validate the full data pipeline end-to-end.

**Why First?**
RemoteOK exposes a **public JSON API** at `https://remoteok.com/api` — no auth, no JS rendering, minimal anti-bot. This lets us prove the architecture quickly.

**How It Works:**

```
GET https://remoteok.com/api
    ↓
JSON array of all jobs
    ↓
Filter by job_title (case-insensitive substring match)
    ↓
Map each matching entry → JobListing
    ↓
Return list[JobListing]
```

| Concern | Approach |
|---------|----------|
| HTTP client | `httpx` (async-ready, modern) |
| Filtering | Case-insensitive title match on `position` field |
| Rate limiting | 1 request per run (API returns all jobs in one call) |
| Error handling | Retry on 429/5xx with exponential backoff |
| User-Agent | Set a polite custom header |

**API Response → JobListing Mapping:**

| API Field | → | CSV Column |
|-----------|---|------------|
| `position` | → | `title` |
| `company` | → | `company` |
| `location` | → | `location` (default: `"Remote"`) |
| `salary` | → | `salary` |
| `url` | → | `url` (prepend `https://remoteok.com`) |
| `date` | → | `date_posted` |
| — | → | `source = "remoteok"` |
| — | → | `scraped_at = now()` |

**Deliverables:**
- ✅ `scrapers/remoteok.py` — fully functional
- ✅ `tests/test_remoteok.py` — unit test with mocked API response
- ✅ Can run standalone: `python -c "from job_agent.scrapers.remoteok import ..."`

---

### Phase 3 — Naukri Scraper (Playwright Browser Automation)

**Goal:** Scrape Naukri using Playwright to bypass Akamai CDN-level anti-bot protection.

**Why Playwright?** Naukri is a JS-heavy SPA protected by Akamai. Standard `requests`+`BeautifulSoup` returns 403 or an empty shell. Only a real browser with anti-detection stealth works.

**How It Works:**

```
Playwright launches headed/headless Chromium
    ↓
Navigate to https://www.naukri.com/{title}-jobs-in-{location}
    ↓
Wait for .srp-jobtuple-wrapper cards to render
    ↓
Extract fields via page.evaluate() on the live DOM
    ↓
Paginate (page 2, 3, ... up to MAX_PAGES)
    ↓
Map → JobListing
    ↓
Return list[JobListing]
```

| Concern | Approach |
|---------|----------|
| Browser | Playwright with headed Chromium (or `--headless` via Chrome) |
| Anti-detection | `webdriver` property removal, fake plugins/languages, `window.chrome` |
| URL construction | `/{title-slug}-jobs-in-{location-slug}` |
| Pagination | Append page number to URL, up to `MAX_PAGES` |
| Rate limiting | 2.5 second delay between page requests |
| Error handling | Handle 403 (IP blocked), no cards (empty results), timeouts |

**DOM → JobListing Mapping:**

| DOM Selector | → | CSV Column |
|--------------|---|------------|
| `a.title` text | → | `title` |
| `.comp-name` text | → | `company` |
| `.locWdth` / `.loc-wrap` span | → | `location` |
| `.sal-wrap span` | → | `salary` |
| `a.title` href | → | `url` |
| `.job-post-day` text | → | `date_posted` |
| — | → | `source = "naukri"` |
| — | → | `scraped_at = now()` |

**Deliverables:**
- ✅ `scrapers/naukri.py` — Playwright with pagination and location URLs
- ✅ `tests/test_naukri.py` — 16 unit tests with mocked Playwright page objects
- ✅ Handles 403, empty results, and configurable headless/headed mode

---

### Phase 4 — Wellfound Scraper (Firecrawl)

**Goal:** Use Firecrawl's SDK to crawl Wellfound's JS-heavy pages and extract structured job data.

**Why Firecrawl?**
Wellfound is a **React SPA** — traditional HTTP requests get an empty shell. Firecrawl handles JS rendering, anti-bot, and returns clean markdown/structured data.

**How It Works:**

```
firecrawl.scrape_url(
    url = "https://wellfound.com/role/{job-title}",
    formats = ["extract"],
    extract = { schema: JobListingSchema }
)
    ↓
Firecrawl renders the JS page, extracts structured data
    ↓
Map extracted fields → JobListing
    ↓
Return list[JobListing]
```

| Concern | Approach |
|---------|----------|
| SDK | `firecrawl-py` (official Python SDK) |
| Auth | `FIRECRAWL_API_KEY` from `.env` |
| Extraction mode | LLM-based `extract` with a JSON schema |
| URL pattern | `https://wellfound.com/role/l/{job-title}` |
| Pagination | Firecrawl's `crawl` mode if needed (follows links) |
| Rate limiting | Handled by Firecrawl's API (built-in) |
| Error handling | API errors, empty extractions, key quota |

**Extraction Schema (passed to Firecrawl):**

```python
extract_schema = {
    "type": "object",
    "properties": {
        "jobs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title":       {"type": "string"},
                    "company":     {"type": "string"},
                    "location":    {"type": "string"},
                    "salary":      {"type": "string"},
                    "url":         {"type": "string"},
                    "date_posted": {"type": "string"}
                }
            }
        }
    }
}
```

**Deliverables:**
- ✅ `scrapers/wellfound.py` — functional with Firecrawl extract
- ✅ `tests/test_wellfound.py` — unit test with mocked Firecrawl response
- ✅ `.env.example` documents required API key

---

### Phase 5 — Orchestrator, Query Parser, CSV Writer & CLI

**Goal:** Wire everything together — parse user query, run all scrapers with role + location, merge, deduplicate, write CSV, and expose a CLI.

**Query Parser (`query_parser.py`):**

```python
parse_query("Find PM roles in Mumbai")
# → ParsedQuery(job_title="Product Manager", location="Mumbai")

parse_query("Data Scientist remote")
# → ParsedQuery(job_title="Data Scientist", location="Remote")
```

Features: strips noise words, expands acronyms (PM → Product Manager), fixes typos (prodcut → product), normalises tech casing (DevOps, iOS, SQL).

**Orchestrator (`orchestrator.py`):**

```python
class Orchestrator:
    def run(self, job_title: str, location: str | None = None, limit: int | None = None) -> list[JobListing]:
        # Passes job_title + location + limit to each scraper
        # Merges results, deduplicates by (title, company, url)
        # Tracks per-source counts for the summary
```

**CSV Writer (`csv_writer.py`):**

| Feature | Detail |
|---------|--------|
| Output path | `output/{title_slug}_{date}.csv` |
| Encoding | UTF-8 with BOM (Excel-friendly) |
| Columns | Ordered per schema in `context.md` |

**CLI Entry Point (`__main__.py`):**

```
python -m job_agent "Find product manager roles in Mumbai"

Options:
  --sources naukri,remoteok,wellfound   # pick platforms (default: naukri,remoteok)
  --output  ./my_results.csv            # custom output path
  --pages   3                           # max pages for paginated scrapers
  --limit   50                          # max total jobs to save after deduplication
  --headless                            # run browser-based scrapers without a visible window
```

The CLI:
1. Parses the query → extracts `job_title` and `location`
2. Triggers all requested boards (default: all 3) with the parsed role + location
3. Merges, deduplicates, writes CSV
4. Prints a summary: requested limit, fetched jobs, saved jobs, and per-source breakdown

**Deliverables:**
- ✅ `query_parser.py` — deterministic NLP parser with typo/acronym handling
- ✅ `orchestrator.py` — runs scrapers with location + limit, merges, deduplicates
- ✅ `csv_writer.py` — writes clean CSV output
- ✅ `__main__.py` — CLI with `argparse`
- ✅ End-to-end verified: query in → CSV out across all 3 boards

---

## Phase Summary

| Phase | What | Key Files | Depends On |
|-------|------|-----------|------------|
| **1** | Foundation & Data Model | `models.py`, `config.py`, `base.py` | — |
| **2** | RemoteOK Scraper | `scrapers/remoteok.py` | Phase 1 |
| **3** | Naukri Scraper | `scrapers/naukri.py` | Phase 1 |
| **4** | Wellfound Scraper | `scrapers/wellfound.py` | Phase 1 |
| **5** | Orchestrator, CSV & CLI | `orchestrator.py`, `csv_writer.py`, `__main__.py` | Phases 1–4 |

> **Phases 2, 3, 4** are independent of each other and can be built in parallel.  
> **Phase 5** ties them all together and requires all scrapers to be complete.

## Dependency Graph

```mermaid
graph TD
    P1["Phase 1: Foundation & Data Model"]
    P2["Phase 2: RemoteOK Scraper"]
    P3["Phase 3: Naukri Scraper"]
    P4["Phase 4: Wellfound Scraper"]
    P5["Phase 5: Orchestrator, CSV & CLI"]

    P1 --> P2
    P1 --> P3
    P1 --> P4
    P2 --> P5
    P3 --> P5
    P4 --> P5
```
