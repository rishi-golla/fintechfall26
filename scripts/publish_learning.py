"""Publish an instruction patch only after an explicit, recorded benchmark gate.

Input JSON: agent, patch (unified diff), baseline, candidate_metrics, run_id, reason.
Metrics must come from an actual evaluation; this command does not run that evaluation.
"""
import argparse
import asyncio
import json
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.db.session import build_engine
from verification_learning.persistence import publish_instructions


async def main(path):
    evidence = json.loads(Path(path).read_text())
    engine = build_engine(Settings())
    try:
        async with async_sessionmaker(engine)() as session, session.begin():
            result = await publish_instructions(session, **evidence)
            print(json.dumps({k: result[k] for k in ('accepted', 'version', 'run_id')}))
    finally:
        await engine.dispose()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence_json')
    asyncio.run(main(parser.parse_args().evidence_json))
