# ClaimForge dashboard

Run from the Person 4 branch. Requires Python 3.12 and Node 24.

```sh
python -m pip install .
cd web
npm ci
npm run build
python tests/services.py
```

Open http://127.0.0.1:3000 for the product landing page and choose **Open workspace** to enter the claims platform at `/platform`. The launcher serves the production Next.js build
and an isolated Claims API on loopback, loads 50,000 synthetic claims,
and generates fresh analyst and manager credentials. Stop the process to
discard its temporary database and start a clean run.

For browser acceptance checks, install the Playwright Chromium build with
`npx playwright install chromium` and run `npm test`. Set `CHROMIUM_PATH` to a
local Chromium executable when using a system browser. Run the tests with the
manual demo stopped. They start an independent copy of the services.

## Design and data

A spruce sidebar and cream work surface keep the queue readable. A warm glow
and a serif display headline carry the reference into the overview. Amber
marks deadlines and pending decisions. Green marks completed work.
Money is formatted from integer cents. The six-column queue is keyboard
navigable and uses server-side filtering, sorting, and cursor pagination.

- Runs against the actual Claims API: queue, claim and document reads,
  stored proposal states, approvals, review log, totals, and case routing status.
- Demo data: all identities, tests, rates, and documents are synthetic.
  The proposal is seeded and the payer outcome is simulated.
- Live updates: a same-origin SSE connection invalidates TanStack Query results
  as cases, approvals, or routing counts change. Polling resumes if the stream
  disconnects. Review credentials stay on the server and demo role selection
  is enabled only by the loopback demo launcher.
- Scope: queue filters cover payer, urgency, CPT, CARC, screen reason, routing status, amount and deadline. The trace shows the stored
  resolution handoff. Validator and Critic artifacts, the detailed
  audit chain, learning and rollback, flags, and full agent telemetry need
  the corresponding backend APIs. The demo console runs preset synthetic cases.

See [the three-minute script](DEMO_SCRIPT.md).
