# ClaimForge demo — run of show

Full walkthrough order: **Home → Agents → two case traces → Cases → Performance.**
Each tab has its own script file. The one-line pitch that ties them together:

> "ClaimForge watches a lab's insurance claims, finds where payers underpaid or
> wrongly denied, has a team of agents investigate and propose the appeal, checks
> that work twice — once by the agents, once independently — and only asks a
> person when it has to. This is what it already recovered."

## Setup (10 min before presenting)

1. `docker compose up --build -d` — backend stack up.
2. `docker compose --profile agents up --build -d agents` — agent workers running,
   so the floor animates and cases move during the demo.
3. `npm run dev` in `web/` — open `localhost:3000/platform`.
4. Make sure data exists: `docker compose exec backend python -m sim.main
   --extended --count 120 --seed 42` generates claims and screens them. Seed 42
   includes the hero case **CASE-0042** ($5,458.12 — an authorization denial
   above the automatic limit, so it stops for a person).
5. Identify your **two trace cases** ahead of time and write the IDs down:
   - **Trace A (human path):** a case in `awaiting_approval` — CASE-0042 if present.
   - **Trace B (automatic path):** a `paid` or `closed` case that was submitted
     automatically. Find one under Cases → Closed or the Agents feed "Done" tab.
6. Have `/cases/<id>/history` open in a second tab for trace A so you don't
   wait on loading.

## Timing (~7 minutes total)

| Segment | File | Time |
|---|---|---|
| Opening + Home | `01-home.md` | ~1.5 min |
| Agents floor | `02-agents.md` | ~1.5 min |
| Two case traces | `03-traces.md` | ~1.5 min |
| Cases + one case detail | `04-cases.md` | ~1.5 min |
| Performance + close | `05-performance.md` | ~1 min |
