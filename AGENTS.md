# ClaimForge working notes

## Project direction
- Rishi oversees the project as the fifth person; the four workstream owners built to docs/PRD.md.
- The PRD is now history, not a constraint. Post-PRD changes are decided by Rishi and may override PRD rules (for example P-002 and G8, human approval of every outbound action).
- The core idea does not change: a multi-agent system that monitors lab insurance claims, finds reimbursement issues, investigates them, prepares resolutions, and learns from verified outcomes. The customer is the lab or its billing company, and the value shown to them is money recovered.

## Agreed product decisions (post-PRD)
- Route approvals by exception: clean, verified, low-value proposals are submitted automatically; failed checks, Critic concerns, high-value cases, write-offs and a random sample go to a person.
- Platform structure: Home (money recovered funnel), Cases (stage tabs), Agents (with a Learning tab), Performance, and Demo tools; all case detail lives on the case page in tabs.
- Each page answers one question and should fit one screen; no duplicated information across pages.
- UI work happens on the rishi-dev branch.

## How the agreed decisions are implemented
- Approval by exception lives in app/auto_approval.py and is tuned with CLAIMFORGE_AUTO_SUBMIT, CLAIMFORGE_AUTO_SUBMIT_MAX_USD and CLAIMFORGE_AUTO_SUBMIT_SAMPLE.
- The Validator's model review lives in common/model_review.py and needs ANTHROPIC_API_KEY in .env; without it no case is ever verified, so nothing is auto-submitted.
- UI animation uses GSAP through the helpers in web/app/motion.tsx. Do not put a CSS transition on transform for an element GSAP moves.
- Fonts are self-hosted through the @fontsource-variable packages; do not switch back to next/font/google, which fails without network access.

## Running locally
- Backend stack: `docker compose up --build -d` from the repo root (needs `.env`; see run.txt).
- Frontend: `npm ci` then `npm run dev` in web/, served at localhost:3000/platform.
- Type check the frontend with `npx tsc --noEmit -p .` in web/.
- Backend tests run inside the container: `docker compose exec backend python -m pytest -q`.
