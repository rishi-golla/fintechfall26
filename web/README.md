# Shared ClaimForge workspace

Start the shared backend and migrate it from the repository root:

```sh
docker compose up --build -d
docker compose exec backend alembic upgrade head
docker compose --profile agents up --build -d agents
docker compose exec backend python -m sim.main --extended --count 120 --seed 42
docker compose exec backend python -m ingest.worker --once
docker compose exec backend python scripts/investigate.py --case-id CASE-0042
```

Then start the frontend (Node 24):

```sh
cd web
npm ci
npm run dev
```

Open http://localhost:3000/platform. The server proxy uses
`CLAIMFORGE_API_URL` (default http://127.0.0.1:8000).
The queue, evidence, reviews, audit status and learning publications read the
shared PostgreSQL database. Dollar-to-cent conversion is restricted to the
workspace projection; the canonical API remains decimal dollars.

The old `tests/services.py` launcher remains a standalone legacy fixture. Do not
use it to run the shared workspace. Human approvals and simulated payer actions
from that fixture have not been ported; the shared UI does not offer them.
Updates use polling. Run `python -m router.main` in the backend container for
continuous dispatch and verification. Instruction changes are explicit operator
publications through `scripts/publish_learning.py`, with recorded benchmark evidence.

## Generate from the website

Open **Demo console**, choose 1–500 claims and a seed, then click **Generate claims**.
The request uses the shared PostgreSQL ingestion and screening functions and stores
supporting documents plus routing entries. The UI refreshes after completion.
Seed 42 includes CASE-0042; repeat a seed to replay safely or use another seed for
new records. Generation does not wait for agent investigation. Run the routing
worker for investigations and verification to appear in the review inbox.
This immediate browser path calls the same intake/screening logic directly;
it does not require a separate Redis consumer to populate the queue.
