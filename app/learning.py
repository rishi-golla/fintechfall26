"""Learning worker: asks the Learning agent for a lesson about every proposal the checks held back."""
import hashlib
import json

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from common.lessons import code_lesson, scrub
from common.review_client import run_task

# The agent whose work a failed check is about; everything else is the Resolution agent's proposal.
OWNERS = {"V-01": "audit", "V-03": "evidence", "V-04": "coverage"}

_UNLEARNED = text("""SELECT v.task_id, v.case_id, c.claim_id, r AS review, v.payload->'sources' AS sources
    FROM ops.verification v
    JOIN ops."case" c ON c.id=v.case_id
    CROSS JOIN LATERAL jsonb_array_elements(v.payload->'reviews') r
    WHERE r->'verification'->>'verdict' <> 'verified'
      AND NOT COALESCE((r->'verification'->>'model_review_unanswered')::boolean, false)
      AND NOT EXISTS (SELECT 1 FROM ops.lesson_source s
                      WHERE s.task_id=v.task_id AND s.proposal_id=r->'proposal'->>'proposal_id')
    ORDER BY v.created_at LIMIT :limit""")


async def learn(engine, limit=3):
    sessions = async_sessionmaker(engine)
    async with sessions() as session:
        pending = (await session.execute(_UNLEARNED, {"limit": limit})).mappings().all()
    async with httpx.AsyncClient(timeout=10) as http:
        for row in pending:
            proposal, verification = row["review"]["proposal"], row["review"]["verification"]
            failed = [c for c in verification["checks"] if not c["ok"]]
            if not failed:
                continue
            main = next((c for c in failed if c["severity"] == "hard"), failed[0])
            check_id = main["check_id"].split(":")[0]
            agent = OWNERS.get(check_id, "resolution")
            payer = row["sources"]["payer_id"]
            cpt = next((x["cpt"] for x in row["sources"]["claim_lines"]
                        if x["claim_line_id"] in proposal["claim_line_ids"]), "")
            lesson_id = "LSN-" + hashlib.sha256(f"{agent}|{payer}|{cpt}|{check_id}".encode()).hexdigest()[:12]
            async with sessions() as session:
                known = await session.scalar(text("SELECT 1 FROM ops.lesson WHERE id=:id"), {"id": lesson_id})
            draft = None
            if not known:
                subject = {"agent": agent, "proposed_action": proposal["action"],
                           "failed_checks": [{"check_id": c["check_id"].split(":")[0], "name": c["name"]} for c in failed],
                           "reviewer_reason": scrub((verification.get("model_review") or {}).get("reason"))}
                try:
                    _, result = await run_task(
                        http, "learning", "propose_lesson", row["case_id"], row["claim_id"], subject,
                        f"lesson:{row['task_id']}:{proposal['proposal_id']}", sender="learning_worker")
                    draft = result["lesson"]
                except ValueError:
                    draft = code_lesson(subject["failed_checks"])
            async with sessions() as session, session.begin():
                if draft:
                    await session.execute(text("""INSERT INTO ops.lesson
                        (id,agent,payer_id,cpt,check_name,lesson,instruction,model)
                        VALUES (:id,:agent,:payer,:cpt,:check,:lesson,:instruction,:model)
                        ON CONFLICT (id) DO NOTHING"""),
                        {"id": lesson_id, "agent": agent, "payer": payer, "cpt": cpt, "check": main["name"],
                         "lesson": draft["lesson"], "instruction": draft["instruction"], "model": draft["model"]})
                    print(json.dumps({"event": "lesson_recorded", "lesson_id": lesson_id, "agent": agent,
                                      "case_id": row["case_id"], "model": draft["model"]}), flush=True)
                await session.execute(text("""INSERT INTO ops.lesson_source(task_id,proposal_id,lesson_id,case_id)
                    VALUES (:task,:proposal,:lesson,:case) ON CONFLICT DO NOTHING"""),
                    {"task": row["task_id"], "proposal": proposal["proposal_id"], "lesson": lesson_id,
                     "case": row["case_id"]})


async def learned_rules(session, agent):
    """General rules from this agent's lessons, oldest first; the list is append-only and capped."""
    rows = await session.execute(text("""SELECT instruction FROM ops.lesson WHERE agent=:agent AND instruction<>''
        GROUP BY instruction ORDER BY MIN(created_at) LIMIT 8"""), {"agent": agent})
    return list(rows.scalars())
