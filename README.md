# Mission Engine

One engine, many research missions defined by config. Competitor intelligence (primary) and product
intelligence (second domain) are two JSON files that run through the same code.

```
Configure -> Discover -> Extract & match -> Assess -> Decide (human) -> Store / trends
```

## Setup: (Windows PowerShell / macOS / Linux)

```bash
python -m venv .venv
# Windows:  .venv\Scripts\Activate.ps1      macOS/Linux:  source .venv/bin/activate
pip install -e ".[dev,ui]"
cp .env.example .env        # Windows: copy .env.example .env   -> then add your API key
pytest                      # 9 offline tests, no key needed
```

## Use

```bash
mission configure missions/competitor_intelligence.md -o missions/my_config.json   # prose -> JSON (LLM)
mission run missions/competitor_intelligence.json     # discover, extract, match, assess
mission review 1                                      # accept / reject in the terminal
streamlit run app/review_app.py                       # or review + trends in the browser
mission runs
mission trend competitor_intelligence employee_count
mission run missions/product_intelligence.json        # second domain, zero code changes
```

## Layout

| File | Step |
|---|---|
| `config.py` | the mission config contract (Pydantic) |
| `configure.py` | prose mission -> validated JSON config |
| `discover.py` | search + scope filters (Tavily, or DuckDuckGo without a key) |
| `fetch.py` | polite fetch (robots.txt, delay, cache) + text extraction |
| `extract.py` | LLM extraction, one verbatim evidence quote per field |
| `assess.py` | evidence quote must appear in the source text, else unverified |
| `match.py` | entity matching (domain + fuzzy name), merge, conflict flags |
| `store.py` | SQLite: runs, pending/accepted/rejected records, trends |
| `pipeline.py` | wires the steps, enforces limits |
