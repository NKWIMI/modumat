# ModuMat

**AI-driven, explainable material recommendation for off-site (modular) construction.**

ModuMat helps a modular-construction team choose the material system for each part of a module (wall panels, floor slabs, roof panels, structural frame). Five specialist AI agents each judge the options from one point of view, a coordinator combines their views into one ranked recommendation, and a reasoning agent (an LLM, optional) explains the decision in plain language. Every number in the explanation is checked against the agents' data.

> Status: research prototype (v0.1, December 2026). It is based on my PhD research plan *AI-Driven Material Recommendation for Off-Site (Modular) Construction*. The data are indicative; see [Data and limitations](#data-and-limitations).

---

## What it does

You describe the project: component, region (South Korea, DR Congo, Europe, North America), module size, the transport/crane mass limit, the fire, thermal, acoustic and span requirements, the weeks until factory production starts, optional budget and carbon caps, and how much each criterion matters to you.

ModuMat then:

1. **Derives the metrics of every candidate system from its layers.** Mass, embodied carbon (A1–A3), biogenic carbon, material cost, U-value and recoverable share are calculated from layer thicknesses and material properties, so every figure can be traced.
2. **Lets five agents evaluate each option and veto what they cannot accept.**
3. **Ranks the remaining options** with weighted multi-criteria scoring and marks the Pareto-optimal ones (not beaten on cost, carbon, weight and speed at the same time).
4. **Shows the negotiation**: each agent's favourite, and how much the winner concedes on that agent's criterion.
5. **Tests robustness**: does the winner change if any single priority is doubled or ignored?
6. **Explains the decision**: with the LLM reasoning agent when an API key is set, otherwise with a rule-based explanation. A checker lists any number in the text that is not in the data.

**Start from images (optional).** Drop drawings, specification sheets or site photos into the form (or paste them). With an API key, a vision agent reads the requirements it can find (module size, mass limit, fire rating, U-value, span, sound insulation) and fills the form; each filled field is highlighted with the text it was read from, and values outside the allowed ranges are dropped. You review the form before running ModuMat. With or without a key, the images are attached to the results and to the exported report (**Export report** prints or saves a PDF).

## The agents

```mermaid
flowchart LR
    P[Project requirements<br/>and priorities] --> A1[Cost agent]
    P --> A2[Sustainability agent]
    P --> A3[Structural agent]
    P --> A4[Compliance &<br/>durability agent]
    P --> A5[Supply-chain agent]
    A1 & A2 & A3 & A4 & A5 -->|vetoes + measurements| C[Coordinator<br/>scoring · Pareto · negotiation · sensitivity]
    C --> R[Reasoning agent<br/>LLM or rules]
    R --> X[Explained recommendation<br/>+ number check]
```

| Agent | Measures | Vetoes when |
|---|---|---|
| Cost | Material cost per m² for the region, including an import uplift | Above the budget cap |
| Sustainability | Embodied carbon (A1–A3) and recoverable share at end of life; reports stored biogenic carbon separately | Above the carbon cap |
| Structural | Mass added to one module | Above the component's share of the module mass limit, or span too short |
| Compliance & durability | Durability index (design life, moisture risk) | Below the required fire resistance, sound insulation, or above the U-value limit |
| Supply chain | Speed index (lead time, factory suitability) | Cannot arrive before factory production starts |

The agents are independent and transparent (rule-based measurements). The LLM is used only where language helps: explaining the trade-offs to people. It never changes the numbers.

## Method in brief

- **Normalisation**: each criterion is scaled to 0–1 among the feasible options (1 = best).
- **Aggregation**: weighted sum with the user's priorities (0–5 each).
- **Concession** of an agent = |winner value − agent's favourite value| / favourite value.
- **Sensitivity**: each priority is doubled, then set to zero; any change of winner is reported.
- **U-value**: 1 / (Rsi + Rse + Σ d/λ), with a bridging factor for insulation between studs or joists.
- **Biogenic carbon** in timber is shown separately and never subtracted from the fossil total.

## Run it

Requirements: Python 3.10 or newer.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000.

**Optional LLM reasoning agent**: copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`. Without a key, ModuMat works fully with rule-based explanations.

With Docker:

```bash
docker build -t modumat .
docker run -p 8000:8000 --env-file .env modumat
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Status and whether the LLM agent is enabled |
| GET | `/api/options` | Components, regions and default request |
| GET | `/api/catalog` | Materials and derived system metrics |
| POST | `/api/recommend` | Recommendation, agent reports, negotiation, sensitivity and explanation |
| POST | `/api/extract` | Read project requirements from base64 images (needs `ANTHROPIC_API_KEY`; 503 without it) |

Interactive API docs: http://localhost:8000/docs

Example:

```bash
curl -X POST http://localhost:8000/api/recommend -H "content-type: application/json" \
  -d '{"component_type":"wall_panel","region":"drc","required_fire_minutes":60,"weeks_until_factory_start":16}'
```

## Tests

```bash
pytest -q
```

29 automated tests cover the layer calculations (mass, carbon, U-value), each agent's vetoes, import effects, the effect of priorities, the negotiation records, the no-solution case, the number checker, the image-reading validation and the API. They run on every push with GitHub Actions.

## Data and limitations

- `app/data/materials.json`: density, thermal conductivity, embodied-carbon factor, biogenic carbon, indicative cost and recoverable share for 15 materials. The carbon factors are approximate typical cradle-to-gate values in the style of the ICE database v3.0 (Hammond & Jones, University of Bath / Circular Ecology) and published EPDs.
- `app/data/systems.json`: 17 factory-built systems (5 wall panels, 4 floors, 4 roofs, 4 frames) described as layers, with typical fire, acoustic, span, lead-time, durability and regional availability values.
- `app/data/regions.json`: regional cost factors and the import rule.

These values are **indicative and for comparison only**. Fire and acoustic values are not certified ratings, and costs are rough material costs, not installed prices. Before any real decision, replace them with current EPDs (for Korea, for example, Environmental Product Declarations from the national EPD programme), supplier quotes and tested ratings. All data live in JSON files so they can be replaced without changing the code.

## Roadmap (research directions)

- [ ] Replace the indicative data with verified EPD and supplier data for Korea and the DR Congo
- [ ] Recommend a whole module at once (walls + floor + roof + frame under one mass and carbon budget)
- [ ] Import element quantities from BIM (IFC) models
- [ ] Learn priority weights from expert decisions and compare the system with experts in a user study
- [ ] Let LLM agents argue for their criterion before the coordinator decides (structured debate), with the same number check
- [ ] Add whole-life carbon (transport A4, use stage, end of life C1–C4)

## Author

**Grevi Nkwimi Bilangoma** · M.S. in Applied Artificial Intelligence, Hanyang University ERICA · [ORCID 0009-0008-9836-5863](https://orcid.org/0009-0008-9836-5863) · [GitHub](https://github.com/NKWIMI)
