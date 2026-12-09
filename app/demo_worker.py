"""Bounded startup intake and supervised continuous processing for the local demo."""
import asyncio
import json
import logging
import os

from sqlalchemy import text

log = logging.getLogger('uvicorn.error')


async def stream_claims(engine, stop):
    """Stream claims in continuously, a few per second by default (bounded by a claim cap)."""
    import time
    from sqlalchemy import func, select
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.models.claims import Claim
    from sim.extended import generate_extended
    from ingest.pipeline import ingest, screen_event
    interval = max(0.05, float(os.getenv('CLAIMFORGE_STREAM_INTERVAL', '0.24')))
    cap = int(os.getenv('CLAIMFORGE_STREAM_MAX_CLAIMS', '50000'))
    loop = asyncio.get_running_loop()
    seed = 0
    while not stop.is_set():
        # One full scenario cycle per seed (60 claims) so the mix stays realistic; each seed has new IDs.
        # A cycle can finish within a second, so never reuse the previous seed.
        seed = max(int(time.time()) % 2_000_000_000, seed + 1)
        import random
        # The first claim of every cycle is the fixed showcase claim; the stream skips it so amounts vary.
        events = [e for e in generate_extended(60, seed) if not e['claim_id'].endswith('-10423')]
        # Mix scenarios instead of emitting them in a block, and keep only some clean claims
        # (they create no cases), so agents see steady work.
        work = [e for e in events if any(k['expected_action'] != 'no_action' for k in e['answer_key'])]
        clean = [e for e in events if e not in work][::4]
        events = work + clean
        random.Random(seed).shuffle(events)
        for event in events:
            if stop.is_set():
                return
            started = loop.time()
            try:
                async with async_sessionmaker(engine)() as session:
                    total = await session.scalar(select(func.count()).select_from(Claim))
                if total < cap:
                    labels = event.pop('answer_key')
                    await ingest(engine, event, labels)
                    await screen_event(engine, event)
                    if total % 50 == 0:
                        log.info(json.dumps({'event': 'stream_claim', 'claim_id': event['claim_id'], 'total': total + 1}))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.error(json.dumps({'event': 'stream_failed', 'error': type(exc).__name__}))
            try:
                # Pace from the start of this claim, so saving time does not lower the rate.
                await asyncio.wait_for(stop.wait(), max(0.001, interval - (loop.time() - started)))
            except asyncio.TimeoutError:
                pass


async def run_demo_worker(engine, stop):
    children = []
    try:
        while not stop.is_set():
            try:
                async with engine.connect() as connection:
                    ready = await connection.scalar(text("SELECT to_regclass('ops.proposal_review') IS NOT NULL"))
                if ready:
                    break
            except Exception as exc:
                log.warning('Demo database unavailable: %s', type(exc).__name__)
            await asyncio.sleep(5)
        if stop.is_set():
            return
        if os.getenv('CLAIMFORGE_DEMO_AUTOSTART', 'false').lower() == 'true':
            from sim.extended import generate_extended
            from ingest.pipeline import ingest, screen_event
            count = min(500, max(1, int(os.getenv('CLAIMFORGE_DEMO_COUNT', '20'))))
            seed = int(os.getenv('CLAIMFORGE_DEMO_SEED', '42'))
            # The fixed test claim (-10423) is for the test suite; the app shows generated claims only.
            for event in generate_extended(count + 1, seed):
                if event['claim_id'].endswith('-10423'):
                    continue
                try:
                    labels = event.pop('answer_key')
                    created = await ingest(engine, event, labels)
                    await screen_event(engine, event)
                    log.info(json.dumps({'event':'claim_ingested' if created else 'claim_replayed', 'claim_id':event['claim_id']}))
                except Exception as exc:
                    log.error(json.dumps({'event':'demo_intake_failed','claim_id':event['claim_id'],'error':type(exc).__name__}))
        if os.getenv('CLAIMFORGE_ROUTER_AUTOSTART', 'false').lower() == 'true':
            from app.learning import learn
            from router.main import dispatch
            from ingest.worker import run

            async def supervise(name, operation):
                while not stop.is_set():
                    try:
                        await operation()
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        log.error(json.dumps({'event':name + '_failed','error':type(exc).__name__}))
                        await asyncio.sleep(10)
                    await asyncio.sleep(2)

            children = [asyncio.create_task(supervise('intake', lambda: run(once=True))),
                        asyncio.create_task(supervise('dispatch', lambda: dispatch(engine, limit=20))),
                        asyncio.create_task(supervise('learning', lambda: learn(engine)))]
            if os.getenv('CLAIMFORGE_DEMO_STREAM', 'false').lower() == 'true':
                children.append(asyncio.create_task(stream_claims(engine, stop)))
            await stop.wait()
    finally:
        for task in children:
            task.cancel()
        await asyncio.gather(*children, return_exceptions=True)
