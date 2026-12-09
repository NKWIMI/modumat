# ModuMat

**AI-driven, explainable material recommendation for off-site (modular) construction.**

[![tests](https://github.com/NKWIMI/modumat/actions/workflows/tests.yml/badge.svg)](https://github.com/NKWIMI/modumat/actions/workflows/tests.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-0f766e.svg)](LICENSE) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-334155.svg)

**▶ Live demo: [modumat.onrender.com](https://modumat.onrender.com)**: access is by invitation. Ask the author for the access password; you sign in once and your browser remembers you for 30 days. You can also [run it locally](#run-it-locally) in two minutes, without a password.

ModuMat helps a modular-construction team choose the material system for each part of a module: wall panels, floor slabs, roof panels and the structural frame. Five specialist agents each judge the options from one point of view. A coordinator combines their views into one ranked recommendation, and a reasoning agent (an LLM, optional) explains the decision in plain language. Every number in that explanation is checked against the agents' data.

**Status:** research prototype, v0.2 (December 2026), based on the PhD research plan *AI-Driven Material Recommendation for Off-Site (Modular) Construction*. The data are indicative; see [Data and limitations](#data-and-limitations).

**Contents:** [What the app does](#what-the-app-does) · [How it decides](#how-it-decides) · [Technologies](#technologies) · [Project structure](#project-structure) · [Run it](#run-it-locally) · [Online demo](#online-demo) · [Tests](#tests) · [API](#api) · [Data and limitations](#data-and-limitations) · [Roadmap](#roadmap)

---

## What the app does

1. **Describe the project, or start from your documents.**
   - Enter the component, the region (South Korea, DR Congo, Europe or North America) and the module size.
   - Enter the transport or crane mass limit, the fire, thermal, acoustic and span requirements, the weeks until factory production starts, and optional budget and carbon caps.
   - Alternatively, drop in drawings, specification sheets or site photos. You can drag and drop them, browse for them or paste them. With an API key, the vision agent reads the requirements it can find and fills the form. Each filled field is highlighted with the text it was read from, values outside the allowed ranges are dropped, and you review everything before running.
2. **Set what matters.** Give each of the six criteria (cost, carbon, weight, speed, durability, circularity) a weight from 0 to 5.
3. **Get an explained recommendation.**
   - The recommended system, with its key figures (cost, embodied carbon, mass per module, lead time, fire resistance, U-value, stored biogenic carbon).
   - A ranking of the feasible systems, with the Pareto-optimal ones marked.
   - Each agent's favourite system, and how much the chosen system gives up on that agent's criterion.
   - A sensitivity test (does the winner change if any single priority is doubled or ignored?), the rejected options with their reasons, and the layer build-up.
4. **Export a professional report.** **Export report** produces an A4 report that you can print or save as a PDF. It contains:
   - a branded title band with a report number and date
   - numbered sections, from the executive summary to the method and its limitations
   - the reference images with the evidence read from them
   - a prepared, checked and approved sign-off block
   - page headers and "Page X of Y" footers

## How it decides

```mermaid
flowchart LR
    I[Drawings / spec sheets<br/>optional] -->|vision agent| P
    P[Project requirements<br/>and priorities] --> A1[Cost agent]
    P --> A2[Sustainability agent]
    P --> A3[Structural agent]
    P --> A4[Compliance &<br/>durability agent]
    P --> A5[Supply-chain agent]
    A1 & A2 & A3 & A4 & A5 -->|vetoes + measurements| C[Coordinator<br/>scoring · Pareto · negotiation · sensitivity]
    C --> R[Reasoning agent<br/>LLM or rules]
    R --> X[Explained recommendation<br/>+ number check + report]
```

| Agent | Measures | Vetoes when |
|---|---|---|
| Cost | Material cost per m² for the region, including an import uplift | Above the budget cap |
| Sustainability | Embodied carbon (A1–A3) and the share recoverable at end of life; stored biogenic carbon reported separately | Above the carbon cap |
| Structural | Mass added to one module | Above the component's share of the module mass limit, or span too short |
| Compliance & durability | Durability index (design life, moisture risk) | Below the required fire resistance or sound insulation, or above the U-value limit |
| Supply chain | Speed index (lead time, factory suitability) | Cannot arrive before factory production starts |
| Vision (optional) | Reads requirements from images, quoting where each was found | – (its values are validated and reviewed by the user) |
| Reasoning (optional) | Explains the decision in plain language | – (any number not found in the agents' data is flagged) |

The five evaluation agents are rule-based and transparent. The LLM is used only where language helps, explaining trade-offs to people and reading documents. It never changes the numbers.

**Method in brief**

- **Metrics from layers:** mass, embodied carbon (A1–A3), biogenic carbon, cost, U-value and recoverable share are calculated from layer thicknesses and material properties, so every figure can be traced.
- **Normalisation:** each criterion is scaled to 0–1 among the feasible options (1 = best).
- **Aggregation:** a weighted sum using the user's priorities (0–5 each).
- **Pareto front:** options not beaten on cost, carbon, weight and speed at the same time.
- **Concession** of an agent = |winner value − favourite value| / favourite value.
- **Sensitivity:** each priority is doubled, then set to zero, and any change of winner is reported.
- **U-value:** 1 / (Rsi + Rse + Σ d/λ), with a bridging factor for insulation placed between studs or joists.
- **Biogenic carbon** in timber is shown separately and never subtracted from the fossil total.

## Technologies

| Layer | Technology | Used for |
|---|---|---|
| Language | Python 3.10+ | Engine, agents and API |
| Web API | [FastAPI](https://fastapi.tiangolo.com/) + [Uvicorn](https://www.uvicorn.org/) | REST endpoints, interactive API docs (`/docs`), serving the page |
| Validation | [Pydantic v2](https://docs.pydantic.dev/) | Request schemas with allowed ranges; also checks every value the vision agent returns |
| LLM agents | [Claude](https://www.anthropic.com/claude) via the Anthropic Messages API (`httpx`), model set by `MODUMAT_LLM_MODEL` | Reasoning agent (explanations) and vision agent (images, with structured JSON output) |
| Front end | One HTML file with plain JavaScript and CSS; no framework and no build step | Form, image upload (resized in the browser), results, printable A4 report (CSS paged media) |
| Data | JSON files (`app/data/`) | Materials, systems as layers, regional factors; replaceable without code changes |
| Tests | [pytest](https://pytest.org/) + FastAPI TestClient + a live HTTP server | Unit, API and end-to-end tests |
| CI | GitHub Actions | All tests on every push and pull request; a separate live check of the deployed demo |
| Deployment | Docker, [Render](https://render.com/) blueprint (`render.yaml`) | Online demo, optionally password-protected |
| Security | Sign-in page with a 30-day HttpOnly session cookie, plus HTTP Basic for scripts (optional, `MODUMAT_PASSWORD`) | Keeps the demo private without asking for the password on every visit; sign-in pauses for 15 minutes after 5 wrong passwords from the same address; `/health` stays open for the host's health check |

## Project structure

```
app/
  main.py          FastAPI app, endpoints, optional password protection
  schemas.py       Request models (project, priorities, images)
  catalog.py       Loads materials, systems and regions; derives metrics from layers
  agents.py        The five evaluation agents (measurements and vetoes)
  coordinator.py   Scoring, Pareto front, negotiation, sensitivity
  reasoning.py     Reasoning agent (LLM or rules) and the number checker
  vision.py        Vision agent: reads requirements from images, validates them
  data/            materials.json, systems.json, regions.json
  static/index.html  The web interface and the printable report
tests/
  test_engine.py   Calculations, agents, coordinator, number checker
  test_api.py      API endpoints, including image reading (mocked LLM)
  test_live.py     End-to-end tests against a real running server
render.yaml        Render blueprint for the online demo
Dockerfile         Container image
```

## Run it locally

Requirements: Python 3.10 or newer.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000.

**Configuration:** copy `.env.example` to `.env`. Everything in it is optional, and `.env` is never committed.

| Variable | Effect |
|---|---|
| `ANTHROPIC_API_KEY` | Turns on the LLM reasoning agent and the vision agent. Without it, explanations are rule-based and images are attached to the results but not read. |
| `MODUMAT_LLM_MODEL` | Model for both LLM agents (default `claude-sonnet-5-5`) |
| `MODUMAT_PASSWORD` | Private mode: people sign in once on a ModuMat sign-in page and stay signed in for 30 days (cookie). Scripts can send HTTP Basic instead, with user `MODUMAT_USER` (default `modumat`) |

With Docker:

```bash
docker build -t modumat .
docker run -p 8000:8000 --env-file .env modumat
```

## Online demo

The demo runs on Render from this repository. With `MODUMAT_PASSWORD` set it is password-protected, so only people you give the password to can use it. To host your own copy, fork the repository and follow these steps.

1. In [Render](https://dashboard.render.com/), connect your GitHub account and grant it access to the repository.
2. Choose **New + → Blueprint**, pick `modumat`, and confirm. Render reads `render.yaml` and builds the Docker image.
3. Open the service's **Environment** tab:
   - `MODUMAT_PASSWORD` has been generated for you. Copy it, and share it only with the people you invite.
   - Optionally, set `ANTHROPIC_API_KEY` to turn on the LLM agents.
4. Open https://modumat.onrender.com and enter the access password on the sign-in page. Ticking "Keep me signed in" (the default) remembers the device for 30 days; **Sign out** is in the top bar. Changing the password signs everyone out.
5. Every push to `main` redeploys the demo automatically.

Notes:
- The free plan sleeps when idle, so the first visit after a pause can take about a minute.
- Do not post the URL together with the password in public places.

## Tests

```bash
pytest -q            # everything (60 tests)
pytest -q -m live    # only the live end-to-end tests
```

- **Unit and API tests** check:
  - layer calculations (mass, carbon, U-value) and each agent's vetoes
  - import effects, the effect of priorities and the negotiation records
  - the no-solution case and the number checker
  - image reading, with a mocked LLM: values out of range are dropped and evidence is kept
- **Live end-to-end tests** (`tests/test_live.py`) start the real server on a free port, in password-protected mode, and talk to it over HTTP. They check:
  - that `/health` stays open, everything else needs the password, and signing in once keeps you signed in
  - that the page loads with all its features and its JavaScript compiles
  - every component × region combination (16 recommendations)
  - the explained no-solution case and the image endpoint's validation

  They never call the real LLM.
- **Testing the deployed demo:** set `MODUMAT_LIVE_URL` (and `MODUMAT_LIVE_PASSWORD`) and run `pytest -q -m live`. The **live check** workflow does this every Monday and on demand (**Actions → live check → Run workflow**) once you add those two values as repository secrets (**Settings → Secrets and variables → Actions**).
- The **tests** workflow runs the whole suite on every push and pull request.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Status, version, whether the LLM agent and password protection are on (always open) |
| GET | `/api/options` | Components, regions and the default request |
| GET | `/api/catalog` | Materials and derived system metrics |
| POST | `/api/recommend` | Recommendation, agent reports, negotiation, sensitivity and explanation |
| POST | `/api/extract` | Read project requirements from base64 images (needs `ANTHROPIC_API_KEY`; returns 503 without it) |

Interactive docs: http://localhost:8000/docs. In private mode, scripts add `-u modumat:PASSWORD` to curl; browsers use the sign-in page.

```bash
curl -X POST http://localhost:8000/api/recommend -H "content-type: application/json" \
  -d '{"component_type":"wall_panel","region":"drc","required_fire_minutes":60,"weeks_until_factory_start":16}'
```

## Data and limitations

- `app/data/materials.json`: 15 materials, each with density, thermal conductivity, embodied-carbon factor, biogenic carbon, indicative cost and recoverable share. The carbon factors are approximate typical cradle-to-gate values in the style of the ICE database v3.0 (Hammond & Jones, University of Bath / Circular Ecology) and published EPDs.
- `app/data/systems.json`: 17 factory-built systems (5 wall panels, 4 floors, 4 roofs, 4 frames) described as layers. Each has typical fire, acoustic, span, lead-time, durability and regional availability values.
- `app/data/regions.json`: regional cost factors and the import rule.

These values are **indicative and for comparison only**. Fire and acoustic values are not certified ratings, and costs are rough material costs, not installed prices. Before any real decision, replace them with current EPDs (for Korea, for example, from the national EPD programme), supplier quotes and tested ratings. The vision agent can misread a document, which is why every value it fills is shown with its source and must be reviewed.

## Roadmap

**Done**

- [x] v0.1: five evaluation agents, coordinator (weighted scoring, Pareto front, negotiation, sensitivity), LLM or rule-based explanations with a number check, web interface, API, Docker, CI
- [x] v0.2: professional interface; image upload and a vision agent that reads requirements from drawings and spec sheets; a printable A4 report; a password-protected online demo with a sign-in page; live end-to-end tests

**Next (product)**

- [ ] Save and compare projects, and keep a history of reports
- [ ] Read PDF drawings and multi-page specifications directly, not only images
- [ ] User accounts with roles (prepared / checked / approved) instead of one shared password
- [ ] Interactive charts: Pareto plot and a radar chart of the criteria
- [ ] Korean and French interface and reports

**Research directions**

- [ ] Replace the indicative data with verified EPD and supplier data for Korea and the DR Congo
- [ ] Recommend a whole module at once (walls, floor, roof and frame under one mass and carbon budget)
- [ ] Import element quantities from BIM (IFC) models
- [ ] Learn priority weights from expert decisions, and compare the system with experts in a user study
- [ ] Let LLM agents argue for their criterion before the coordinator decides (structured debate), with the same number check
- [ ] Add whole-life carbon (transport A4, use stage, end of life C1–C4)

## Author

**Grevi Nkwimi Bilangoma** · M.S. in Applied Artificial Intelligence, Hanyang University ERICA · [ORCID 0009-0008-9836-5863](https://orcid.org/0009-0008-9836-5863) · [GitHub](https://github.com/NKWIMI)

## License

[MIT](LICENSE) © 2026 Grevi Nkwimi Bilangoma. If you use ModuMat in research, please cite this repository. The material data are indicative (see [Data and limitations](#data-and-limitations)).
