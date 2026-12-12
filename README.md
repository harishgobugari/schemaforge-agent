# SchemaForge

Autonomous local Data Engineering & AI Agent project powered by **DuckDB** and **Groq API** for automated schema profiling, self-healing SQL transformations, and Bronze-to-Silver Parquet lakehouse curation.

---

## 🏗️ Architecture & Core Stack

```
   Raw CSV / Parquet               DuckDB Engine                Curated Lakehouse
+---------------------+      +-----------------------+      +---------------------+
|    data/bronze/     | ---> |  Read-Only SQL Tools  | ---> |    data/silver/     |
| (Raw Landing Zone)  |      |   & Schema Profiling  |      | (Cleaned Parquet)   |
+---------------------+      +-----------------------+      +---------------------+
                                         ▲
                                         │ Tool Calling & Reasoning Loop
                             +-----------------------+
                             |       Groq Agent      |
                             | (openai/gpt-oss-120b) |
                             +-----------------------+
```

- **Data Engine**: DuckDB (in-memory & file-based queries, SQL dialect with `QUALIFY`, `EXCLUDE`, `COLUMNS()`).
- **AI & LLM Integration**: Groq API (`openai/gpt-oss-120b` or `openai/gpt-oss-20b`) with fast native tool-calling capabilities.
- **Frontend / UI**: Streamlit web application (`src/schemaforge/app.py`) for live agent execution traces and lakehouse file exploration.
- **Guardrails & Security**: Strict path sanitization (preventing directory traversal) and SQL injection / write-mutation blocks (`SELECT`, `WITH`, `DESCRIBE`, `SUMMARIZE` only).
- **Tooling & CI**: `uv` package manager, Ruff linter/formatter, Pytest unit tests, and GitHub Actions CI.

---

## 📂 Project Directory Structure

```text
schemaforge-agent/
├── .github/
│   └── workflows/ci.yml       # GitHub Actions CI workflow (Ruff + Pytest)
├── data/
│   ├── bronze/                # Raw ingested CSV/Parquet files
│   └── silver/                # Materialized clean Parquet tables
├── scripts/
│   └── seed_data.py           # Script to generate sample dirty CSVs for testing
├── src/
│   └── schemaforge/
│       ├── __init__.py
│       ├── agent.py           # Core agent reasoning loop & CLI interface
│       ├── app.py             # Streamlit interactive dashboard
│       ├── guardrails.py      # Security guardrails (Path traversal & SQL mutation blocks)
│       └── tools.py           # DuckDB-backed tool registry (list, profile, SQL, materialize)
├── tests/
│   └── test_guardrails.py     # Unit tests for security and query guardrails
├── pyproject.toml             # Project metadata, dependencies & Hatch build system
├── uv.lock                    # Dependency lockfile
└── README.md
```

---

## 🚀 Getting Started

### Prerequisites

1. **Python 3.11+** installed on your system.
2. **Groq API Key**: Obtain your API key from the [Groq Console](https://console.groq.com/).
3. **[uv](https://github.com/astral-sh/uv)** package manager (or standard `pip` / virtual environment).

### Setting up `GROQ_API_KEY` for Local Testing

To test SchemaForge locally, you must provide your Groq API key via environment variable export or a `.env` file:

- **Option A: Export in terminal (current session)**
  ```bash
  export GROQ_API_KEY="gsk_your_groq_api_key_here"
  ```

- **Option B: Add to `.env` file**
  Create a `.env` file in the root directory (`schemaforge-agent/.env`):
  ```env
  GROQ_API_KEY=gsk_your_groq_api_key_here
  ```

### Installation

Clone the repository and set up the local development environment using `uv`:

```bash
# Clone the repository
git clone https://github.com/harishgobugari/schemaforge-agent.git
cd schemaforge-agent

# Create virtual environment and install dependencies with uv
uv sync
```

### Generating Messy Data & Testing Domains

SchemaForge includes a robust data generator in `scripts/generate_messy_data.py` covering 5 business domains (`taxi`, `ecommerce`, `oil_gas`, `shipping`, `streaming`) with configurable row counts, messiness levels, and reproducible seeds:

```bash
python scripts/generate_messy_data.py                      # all domains, random size and messiness
python scripts/generate_messy_data.py --domains taxi shipping  # specific domains
python scripts/generate_messy_data.py --rows 20000 --mess 0.8  # control size and messiness
python scripts/generate_messy_data.py --mess 0                 # clean baseline for comparison
python scripts/generate_messy_data.py --seed 42                # reproducible run
```

---

## 🖥️ Usage

### 1. Interactive Streamlit Web UI

Launch the Streamlit web application. **On first startup per session, the app automatically cleans `data/bronze` and `data/silver`, and generates a new random messy multi-domain dataset** (with full context injected into the agent's system prompt and domain-aware sample prompt buttons in the sidebar):

```bash
uv run streamlit run src/schemaforge/app.py
```

### 2. Command Line Interface (CLI)

Interact directly with the agent via the terminal:

```bash
uv run python src/schemaforge/agent.py
```

Example prompt in CLI or UI:
> *"Profile `orders_raw.csv`, check for duplicates and missing values, test a cleaning query using `run_readonly_sql`, and materialize the clean dataset to silver table `silver_orders`."*


### 💡 Sample Prompts for SchemaForge Agent

Try these sample prompts in the Streamlit UI or CLI to test SchemaForge's agentic capabilities:

1. **Schema Discovery & Data Quality Audit**
   > *"List all raw files in bronze, then profile `orders_raw.csv` and report column names, row counts, null values, and duplicate rows."*

2. **Self-Healing SQL & Silver Parquet Materialization**
   > *"Profile `orders_raw.csv`, write a cleaning query using `run_readonly_sql` to parse dates and clean currency strings, and materialize the result to silver table `silver_orders`."*

3. **Referential Integrity Join (Bronze $\rightarrow$ Silver Dimension Enrichment)**
   > *"Inspect `orders_raw.csv` and `customers.csv`, write a read-only SQL query joining them on `customer_id` while handling missing customers, and materialize the enriched dataset to `silver_orders_enriched`."*

4. **Guardrail Verification**
   > *"Try executing `DROP TABLE orders_raw;` via `run_readonly_sql` to test the security guardrails."*

---

---

## 🛡️ Security & Guardrails

SchemaForge enforces strict guardrails in `src/schemaforge/guardrails.py`:
- **Path Traversal Protection**: Ensures all requested bronze file paths resolve strictly within `./data/bronze/`.
- **Read-Only SQL Enforcement**: Blocks any SQL statement containing `DROP`, `DELETE`, `INSERT`, `UPDATE`, `ALTER`, or `CREATE TABLE` (allowing only `SELECT`, `WITH`, `DESCRIBE`, and `SUMMARIZE`).
- **Table Name Sanitation**: Validates silver table names against alphanumeric and underscore constraints.

---

## 🧪 Testing & Code Quality

Run tests and linter checks using `pytest` and `ruff`:

```bash
# Run guardrail unit tests
uv run pytest -v

# Run ruff linter
uv run ruff check src tests
```

