# Multi-LLM Response Evaluation and Adaptive Answer Synthesis System

> A production-quality academic/research prototype for studying multi-LLM response evaluation, quality-cost trade-off analysis, and evaluation-guided adaptive synthesis.

---

## Research Positioning

This platform combines multi-LLM response evaluation with retrieval-augmented synthesis. The final context includes evaluated model responses and query-relevant evidence from the local knowledge collections and a TTL-cached live web search (DuckDuckGo, with Bing and Wikipedia fallbacks where available). When a live synthesis model is unavailable, the offline response quotes retrieved evidence rather than substituting a canned topic answer.

The research contribution focuses on:
- User-aware, **configurable multi-criteria response scoring** (relevance, correctness, completeness, clarity, consistency, preference match, conciseness, technical depth)
- **Objective resource metric tracking** — input/output tokens, API cost, latency — sourced directly from the OpenRouter API
- **Response conflict detection** and consensus analysis across candidate models
- **Evaluation-guided adaptive synthesis** producing a single user-tailored final answer
- **Empirical baseline comparison** (RQ1-RQ6) against 4 formal baseline architectures

---

## Technology Stack

| Layer        | Technology                                         |
|--------------|----------------------------------------------------|
| Frontend     | React + TypeScript + Vite + Tailwind CSS + Recharts |
| Backend      | Python 3.14 + FastAPI + Pydantic v2 + SQLAlchemy v2 |
| Database     | SQLite (dev) / PostgreSQL (prod-ready via Alembic)  |
| LLM Gateway  | OpenRouter (unified gateway for all candidate models)|
| Migrations   | Alembic                                             |
| Testing      | Pytest + pytest-asyncio                             |

---

## Pipeline Architecture

```
USER QUERY + PREFERENCES
        ↓
   QUERY ANALYSIS (domain, difficulty, criteria weights)
        ↓
   HYBRID RETRIEVAL (local knowledge + live web search)
        ↓
   PARALLEL MULTI-LLM GENERATION (OpenRouter)
        ↓
   USAGE COLLECTION (tokens, cost, latency — API-provided)
        ↓
   RESPONSE NORMALIZATION
        ↓
   SEMANTIC MULTI-CRITERIA EVALUATION (LLM evaluator)
        ↓
   COMPOSITE SCORING (quality + resource penalties)
        ↓
   RANKING
        ↓
   CONFLICT & AGREEMENT ANALYSIS
        ↓
   STRUCTURED CONTEXT FORMATION
        ↓
   FINAL SYNTHESIS LLM (adaptive, user-tailored)
        ↓
   FINAL RESPONSE EVALUATION (+ improvement % vs best candidate)
        ↓
   DATABASE (all intermediate data preserved)
        ↓
   ANALYTICS + EXPERIMENT RESULTS
```

---

## Project Structure

```
LLM/
├── backend/
│   ├── app/
│   │   ├── api/           # FastAPI routes (REST endpoints)
│   │   ├── analytics/     # KPIs, Pareto frontier, statistical distributions
│   │   ├── database/      # SQLAlchemy sessions and base
│   │   ├── evaluation/    # Evaluation criteria definitions
│   │   ├── models/        # SQLAlchemy ORM entities
│   │   ├── schemas/       # Pydantic v2 models (request/response)
│   │   ├── services/      # Core pipeline services:
│   │   │   ├── openrouter_service.py  # OpenRouter API client + mock fallback
│   │   │   ├── query_analyzer.py      # LLM-based query classification
│   │   │   ├── evaluator.py           # Multi-criteria semantic scoring
│   │   │   ├── scoring.py             # Composite score + resource penalties
│   │   │   ├── ranking.py             # Candidate ranking engine
│   │   │   ├── conflict_analyzer.py   # Consensus and contradiction detection
│   │   │   ├── context_builder.py     # Structured synthesis context formation
│   │   │   ├── synthesizer.py         # Final synthesis LLM call
│   │   │   ├── final_evaluator.py     # Final response validation + comparison
│   │   │   └── pipeline.py            # Full pipeline orchestrator
│   │   ├── synthesis/     # (extensible synthesis package)
│   │   ├── utils/         # Structured logging
│   │   ├── config.py      # Environment settings (Pydantic Settings)
│   │   └── main.py        # FastAPI app entry point
│   ├── alembic/           # Database migrations
│   ├── tests/             # Pytest test suite (11 tests)
│   ├── requirements.txt
│   └── pytest.ini
├── frontend/
│   ├── src/
│   │   ├── components/    # Navbar, PreferenceControls, ModelSelector,
│   │   │                  # ComparisonTable, ConflictViewer, ParetoChart,
│   │   │                  # PipelineStepper, StructuredContextViewer
│   │   ├── pages/         # Dashboard, Query, FinalResult, ResponseComparison,
│   │   │                  # Analytics, Experiments, ModelConfig, EvalConfig, HumanEval
│   │   ├── services/      # Axios API client
│   │   ├── types/         # TypeScript interface definitions
│   │   └── App.tsx        # Root application component
│   ├── package.json
│   ├── vite.config.ts
│   └── tailwind.config.js
├── experiments/
│   ├── datasets/
│   │   ├── benchmark_queries.json    # 200 benchmark queries (5 domains)
│   │   └── generate_dataset.py
│   ├── baselines/
│   │   └── baselines.py              # 4 baseline + proposed system implementations
│   ├── runners/
│   │   ├── run_all_baselines.py      # Full baseline comparison runner
│   │   ├── run_evaluator_bias_exp.py # RQ5: evaluator bias experiment
│   │   ├── run_model_diversity_exp.py# RQ6: homo vs heterogeneous ensembles
│   │   └── run_cost_quality_exp.py   # RQ4: scaling quality-cost curve
│   ├── results/                      # Auto-generated experiment result JSONs
│   └── analysis/
│       └── statistical_analysis.py
├── docs/                             # Architecture, API, methodology documentation
├── .env.example
├── .env
├── docker-compose.yml
└── README.md
```

---

## Quickstart (Local Development)

### Prerequisites
- Python 3.11+ (Python 3.14 tested)
- Node.js v20 LTS (portable install included at `tools/node/`)

### 1. Configure Environment

```powershell
# Copy and edit your API key
copy .env.example backend\.env

# (Optional) Add your OpenRouter key — without it, system uses high-fidelity simulation mode
notepad backend\.env
```
### 1.5 start model
Rank-Guided Synthesis Service (C:\LLM\rank_guided_synthesis):

powershell
cd C:\LLM\rank_guided_synthesis
.\venv\Scripts\uvicorn.exe deployment.synthesis_api:app --host 127.0.0.1 --port 8001

### 2. Start Backend

```powershell
cd backend
.\venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --reload
```

Backend runs at: http://localhost:8000  
API Docs: http://localhost:8000/docs  
Health check: http://localhost:8000/health

### 3. Start Frontend

```powershell
# In a second terminal
$env:PATH = "C:\LLM\tools\node;$env:PATH"
cd frontend
npm run dev
```

Frontend runs at: http://localhost:5173

### 4. Run Tests

```powershell
cd backend
.\venv\Scripts\pytest.exe -v
# 11 tests should pass in ~4 seconds
```

### 5. Run Baseline Experiments

```powershell
cd C:\LLM
.\backend\venv\Scripts\python.exe experiments\runners\run_all_baselines.py
.\backend\venv\Scripts\python.exe experiments\runners\run_evaluator_bias_exp.py
.\backend\venv\Scripts\python.exe experiments\runners\run_cost_quality_exp.py
.\backend\venv\Scripts\python.exe experiments\runners\run_model_diversity_exp.py
```

---

## Simulation / Demo Mode

When `OPENROUTER_API_KEY` is **not configured**, the system automatically enters **SIMULATION MODE** — clearly marked in the UI with an amber badge.

In simulation mode:
- All candidate responses are generated by a high-fidelity domain-aware mock engine
- Tokens, costs, and latencies are calculated from realistic distributions
- The UI banner displays: **"SIMULATION / DEMO MODE"**
- Mock data is **never** presented as real experimental results

**IMPORTANT**: For actual research results, a valid OpenRouter API key is required.

---

## API Reference

| Method | Endpoint                  | Description                                    |
|--------|---------------------------|------------------------------------------------|
| POST   | `/api/run`                | Execute complete pipeline (primary endpoint)   |
| POST   | `/api/query`              | Analyze query type and domain                  |
| POST   | `/api/generate`           | Generate parallel candidate responses          |
| POST   | `/api/evaluate`           | Evaluate candidate responses                   |
| GET    | `/api/models`             | List configured model pool                     |
| POST   | `/api/models`             | Add/update a model configuration               |
| GET    | `/api/analytics`          | Get KPIs, per-model stats, Pareto frontier     |
| GET    | `/api/experiments`        | List saved experiments                         |
| GET    | `/api/experiments/{id}`   | Get experiment baseline comparison data        |
| POST   | `/api/human-eval`         | Submit human evaluation rating                 |
| GET    | `/api/export?format=json` | Export research data (JSON or CSV)             |

Full interactive API documentation: **http://localhost:8000/docs**

---

## Research Questions

| RQ  | Question                                                                      |
|-----|-------------------------------------------------------------------------------|
| RQ1 | Does multi-LLM synthesis improve quality vs a single LLM?                    |
| RQ2 | Does evaluation-guided synthesis outperform simple synthesis?                |
| RQ3 | Does incorporating user preferences improve response satisfaction?           |
| RQ4 | What is the quality improvement vs additional API cost trade-off?            |
| RQ5 | How does evaluator model choice affect ranking bias?                         |
| RQ6 | Does model provider diversity improve synthesis quality vs homogeneous pool? |

---

## Database Schema

Key tables: `users`, `preferences`, `queries`, `model_runs`, `evaluations`, `conflicts`, `synthesis_runs`, `final_evaluations`, `experiments`, `experiment_results`, `human_evaluations`

Migrations managed by **Alembic** — supports SQLite (dev) and PostgreSQL (prod).

---

## Important Principles

1. All API keys are **backend-only** — never exposed to the frontend
2. Token counts and costs come **directly from API** — not estimated
3. The highest-ranked candidate is **not automatically the final answer** — synthesis reasons across all candidates
4. All intermediate pipeline data is **permanently stored** for research reproducibility
5. Mock data is always clearly labelled — real results require an API key

---

## License

MIT License — see [LICENSE](LICENSE)
"# Multi-LLM-Synthesis" 
