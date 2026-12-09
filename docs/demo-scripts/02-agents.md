# Script 2 — Agents (`/agents`)

**Goal:** show that "the agents" are real running services with distinct jobs —
not a diagram, a live floor.

## Do and say

1. Open `/agents`. Let the floor render; wait for a dot to travel a link.

   > "This is the agent floor — seven agents, and this view is live. Each one is
   > a separate service doing a different job."

2. Walk the pipeline left to right:

   > "**Screening** reads every incoming claim and fires rules — underpayment,
   > authorization denials, missing documents. Flagged claims become cases and
   > go to **Resolution**, the investigator. Resolution delegates to three
   > specialists — **Coverage** checks the contract, **Audit** checks the math,
   > **Evidence** pulls the documents. Then two agents argue about the result:
   > the **Critic** tries to find holes in the proposal, and the **Validator**
   > independently verifies the whole thing before anything goes out."

3. Point at a moving dot on a link.

   > "When a case is in flight you can literally watch it travel — the dots are
   > live tasks moving between agents, and each agent shows what it's doing and
   > how many cases it's finished."

4. Right rail — the four counters (In flight / Need you / Waiting / Done).

   > "Same story as Home, one level down: what's moving, what's waiting on a
   > person, what's done."

5. Flip the feed tabs (All / Need you / Done) once.

   > "And every row here is a live case — clicking one opens its trace."

## Optional: Learning tab (`/agents/learning`)

If asked "does it learn?":

> "The Validator's verdicts feed back as instruction updates and benchmark
> decisions — the system only publishes a new instruction version when a
> benchmark accepts it. Nothing self-modifies unsupervised."

**Transition:** "Let me show you two real traces — one that ran fully
automatic, and one that stopped for a person." Open the trace script.

## If something looks off

- Floor static / all agents "off" → the agents compose profile isn't running;
  the demo still works, the floor just isn't animated. Say: "the floor animates
  when the worker profile is up; the traces still show the full path."
