# Script 3 — Two case traces (`/cases/<id>/history`)

**Goal:** prove the pipeline is inspectable end-to-end, and show the two ways a
case can finish — fully automatic, or stopped for a person. This contrast *is*
the demo's point about approval by exception.

Prepare beforehand: **Trace A** = a case in `awaiting_approval` (CASE-0042,
$5,458.12). **Trace B** = a paid/closed case that was auto-submitted. Click into
each from the Agents feed or the Cases queues; the trace is the **History** tab.

## Trace A — the human path

1. Open the History tab of the awaiting-approval case.

   > "Every case leaves this trace — the whole journey, agent by agent, with
   > what each one contributed underneath."

2. Trace the lit path left to right: intake → screening → resolution → the
   specialists → critic → validator.

   > "Screening fired the rules, Resolution investigated with Coverage, Audit
   > and Evidence, the Critic raised its concerns, and the Validator verified
   > the proposal independently. Each stop tells you what it found."

3. Point at the final stop — the human icon lit/now instead of "auto".

   > "But look where it ends: this one is **$5,458 — above the $1,000 automatic
   > limit — so it stops and waits for a person**. The agents did all the work;
   > they just can't send it. That's approval by exception."

4. Scroll to "What the agents found" and the audit chain.

   > "And every event on this case is hash-chained — if anyone edits the record,
   > the integrity badge breaks. The demo can't cheat its own audit trail."

## Trace B — the automatic path

1. Open the History tab of the paid/auto-submitted case.

   > "Same pipeline, different ending. This one was verified, low-risk, under
   > the limit — so after the Validator passed it, it went to the simulated
   > payer automatically, and came back paid."

2. Point at the lit "auto" endpoint and the outcome note ("+$X recovered").

   > "No person touched this one — and that's the point. Humans only see the
   > cases where judgment actually matters."

**Transition:** "Now the queues a billing team would actually work from." →
Cases.

## If something looks off

- Trace shows stops dimmed ("queued"/"todo") → the case hasn't finished
  investigating; pick one that's further along.
- Asked "why did this one stop?" → the note under the human stop and the
  Verification tab's routing banner both state the exact reason.
