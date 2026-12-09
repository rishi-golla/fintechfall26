# Script 4 — Cases (`/claims` + one case detail)

**Goal:** this is the operator's view — queues grouped by *who acts next*, and
one case opened end-to-end through its tabs.

## The queues

1. Open `/claims` (lands on **Needs approval**).

   > "Cases are grouped by who has to act next — needs approval, in progress,
   > waiting on records, closed. The badge in the sidebar is the same count as
   > the Home table; nothing hides."

2. Skim the table; mention sort/filters briefly, don't demo them all.

   > "Sorted by dollars at risk by default — the expensive problems float to
   > the top. Filters are there for payer, priority, deadline, amount."

3. Click the top case (ideally your `awaiting_approval` hero, CASE-0042).

## One case, five tabs

1. **Summary** — claim lines with expected vs paid, why it was flagged.

   > "Here's the claim: every line with what the contract says the payer owed,
   > what they actually paid, and the shortfall. The flag tells you which rules
   > fired. $5,458 at risk, deadline in sight."

2. **Evidence** — click a document (authorization letter, then remittance).

   > "The agents work from stored documents — here's the authorization letter
   > approving the test, and the remittance where the payer denied it anyway.
   > Everything cited is in the file; there's no 'trust me.'"

3. **Verification** — the routing banner first, then checks.

   > "Before anything can leave, an independent check re-verifies the whole
   > proposal — this banner is the routing decision: *sent to a person, because
   > $5,420 is above the $1,000 automatic limit.* The checks, the model review,
   > and the Critic's concerns are all here."

4. **Approval** — the decision point. Show the note field and buttons.

   > "And this is the only screen that actually asks for a human. Approve, edit
   > the note, or reject — over five thousand dollars it asks for a *second*
   > approval from a manager before the submit button unlocks."

   If the audience is up for it, click **Approve** (then **Manager approve** if
   it appears, then **Submit to simulated payer**) — the banner returns the
   payer outcome live.

5. **History** — quick callback, don't re-walk it.

   > "And the trace we saw earlier is just a tab on the same case — the journey
   > is always one click away."

**Transition:** "So how well does it actually work? That's Performance." →
Performance.

## If something looks off

- Approval buttons disabled → the proposal version moved on (someone already
  acted); open another awaiting-approval case.
- Long table → don't scroll it; the queues are the story, not the rows.
