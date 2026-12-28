"""Command line interface: ``python -m app.cli demo seed --profile quick --seed 42``."""

import argparse
import asyncio
import getpass
import json
import sys
import time
import uuid

from sqlalchemy import func, select

from app.adapters.base import FetchError
from app.adapters.jsonl import dump
from app.ai import embeddings
from app.ai.evaluation import as_json, evaluate
from app.ai.providers import ProviderError
from app.core.clock import system_now
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.domain.errors import AppError
from app.persistence.db import dispose_engine, transaction
from app.persistence.models import Incident, Job, Observation, OutboxMessage, Process, Workspace
from app.services import accounts, jobs, seeding, sources, verify
from app.services.knowledge import load_runbooks

PROFILES = ("quick", "full", "isolated", "live")


async def wait_until_idle(workspace_id: uuid.UUID, max_seconds: float = 600.0) -> None:
    """The separate worker process does the work; this only observes the queue."""
    deadline = time.monotonic() + max_seconds
    while time.monotonic() < deadline:
        async with transaction() as session:
            open_jobs = await jobs.pending_count(session, workspace_id)
            undelivered = await session.scalar(
                select(func.count())
                .select_from(OutboxMessage)
                .where(OutboxMessage.workspace_id == workspace_id, OutboxMessage.dispatched_at.is_(None))
            )
        if not open_jobs and not undelivered:
            return
        await asyncio.sleep(0.3)
    raise TimeoutError("jobs are still pending; is the worker running? See 'jobs status'")


async def _inline(workspace_id: uuid.UUID) -> None:
    from app.workers.worker import run_until_idle

    await run_until_idle()


async def demo_seed(options: argparse.Namespace) -> int:
    drain = _inline if options.inline_worker else wait_until_idle
    key = options.workspace or options.profile
    started = time.monotonic()
    result = await seeding.seed(options.profile, options.seed, key, drain)
    print(f"{result}: workspace={key} profile={options.profile} in {time.monotonic() - started:.1f}s")
    if options.profile == "quick" and options.workspace is None:
        await seeding.seed("isolated", options.seed, "isolated", drain)
        print("SEEDED: workspace=isolated (second tenant for access tests)")
    return 0


async def demo_verify(options: argparse.Namespace) -> int:
    key = options.workspace or options.profile
    async with transaction() as session:
        workspace = await session.scalar(select(Workspace).where(Workspace.key == key))
    if workspace is None:
        print(f"Workspace '{key}' does not exist. Run 'demo seed --profile {options.profile}' first.")
        return 2
    if workspace.user_modified_at is not None:
        print(
            f"Workspace '{key}' was changed by a user at {workspace.user_modified_at.isoformat()}, so the "
            "initial state can no longer be verified.\nUse a fresh one: "
            f"demo seed --profile {options.profile} --workspace {key}-2 && "
            f"demo verify --profile {options.profile} --workspace {key}-2"
        )
        return 3
    try:
        await wait_until_idle(workspace.id, options.timeout)
    except TimeoutError as error:
        print(f"TIMEOUT: {error}")
        return 4
    expected = verify.load_expected(options.profile)
    if workspace.profile != options.profile or (
        options.profile == "full" and workspace.seed != expected["seed"]
    ):
        print(
            f"Workspace '{key}' holds profile {workspace.profile} with seed {workspace.seed}. "
            f"fixtures/{options.profile}/expected.json describes seed {expected['seed']}."
        )
        return 5
    async with transaction() as session:
        actual = await verify.snapshot(session, workspace.id)
    differences = verify.compare(expected, actual)
    active = [r for r in actual["incidents"] if r[3] in ("OPEN", "ACKNOWLEDGED", "IN_PROGRESS")]
    print(json.dumps({**actual["totals"], "incidents": len(actual["incidents"]), "active": len(active)}))
    for line in differences[:50]:
        print("DIFF", line)
    if differences:
        print(f"FAILED: {len(differences)} differences to fixtures/{options.profile}/expected.json")
        return 1
    print(f"OK: workspace '{key}' matches fixtures/{options.profile}/expected.json")
    return 0


async def demo_show(options: argparse.Namespace) -> int:
    async with transaction() as session:
        row = (
            await session.execute(
                select(Process, Workspace.id)
                .join(Workspace)
                .where(Process.process_key == options.process_id, Workspace.key == options.workspace)
            )
        ).first()
        if row is None:
            print("process not found")
            return 2
        process = row[0]
        error_text = await session.scalar(
            select(Observation.error_text)
            .where(Observation.process_id == process.id, Observation.error_text.is_not(None))
            .order_by(Observation.occurred_at.desc(), Observation.event_id.desc())
            .limit(1)
        )
        incidents = list(
            await session.scalars(
                select(Incident).where(Incident.process_id == process.id).order_by(Incident.episode_no)
            )
        )
    print(
        json.dumps(
            {
                "process_id": process.process_key,
                "process_type": process.process_type,
                "status": process.technical_status,
                "http_status": process.last_http_status,
                "error": error_text if process.last_error_code else None,
                "retry_count": process.source_retry_count,
                "business_status": process.business_status,
                "error_code": process.last_error_code,
                "monitor_sends": 0,
                "incidents": [
                    {
                        "incident": i.incident_key,
                        "status": i.status,
                        "rule": i.rule_code,
                        "category": i.category,
                        "priority": i.priority,
                        "owner_team": i.owner_team,
                        "occurrences": i.occurrence_count,
                        "evidence": i.evidence_ids,
                    }
                    for i in incidents
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


async def jobs_status(options: argparse.Namespace) -> int:
    async with transaction() as session:
        rows = await session.execute(
            select(Job.kind, Job.status, func.count(), func.min(Job.run_at), func.max(Job.last_error))
            .group_by(Job.kind, Job.status)
            .order_by(Job.kind, Job.status)
        )
        for kind, status, number, oldest, error in rows:
            print(f"{kind:20} {status:8} {number:7}  oldest={oldest:%Y-%m-%d %H:%M:%S}  last_error={error}")
    return 0


async def jobs_requeue(options: argparse.Namespace) -> int:
    async with transaction() as session:
        print(f"requeued {await jobs.requeue_dead(session)} jobs")
    return 0


async def source_create(options: argparse.Namespace) -> int:
    token = await sources.create_source(
        options.workspace, options.source_id, options.name, options.system_kind, options.adapter
    )
    print(f"created {options.adapter} source '{options.source_id}' in workspace '{options.workspace}'")
    if token:
        print(f"service token (shown only once): {token}")
    return 0


async def source_rotate(options: argparse.Namespace) -> int:
    token = await sources.rotate_token(options.workspace, options.source_id)
    print(f"new service token (shown only once): {token}")
    return 0


async def source_resume(options: argparse.Namespace) -> int:
    await sources.resume(options.workspace, options.source_id)
    print(f"source '{options.source_id}' will be read again")
    return 0


async def source_acknowledge(options: argparse.Namespace) -> int:
    number = await sources.acknowledge_rejected(options.workspace, options.source_id)
    print(f"acknowledged {number} unreadable entries of '{options.source_id}'")
    return 0


async def import_jsonl(options: argparse.Namespace) -> int:
    totals, errors = await sources.import_file(options.workspace, options.source, options.file)
    if errors:
        print(dump(errors), file=sys.stderr)
    print(json.dumps({**{k.value.lower(): v for k, v in totals.items()}, "invalid_lines": len(errors)}))
    return 1 if errors else 0


async def admin_create(options: argparse.Namespace) -> int:
    password = getpass.getpass("Password (at least 12 characters): ")
    await accounts.create_admin(options.workspace, options.name, options.username, password)
    print(f"created administrator '{options.username}' in workspace '{options.workspace}'")
    return 0


def _require_embeddings() -> None:
    if not embeddings.is_enabled():
        raise RuntimeError("set SEMANTIC_SEARCH_ENABLED=true and OLLAMA_URL first")


async def knowledge_embed(options: argparse.Namespace) -> int:
    _require_embeddings()
    async with transaction() as session:
        await load_runbooks(session)
        number = await embeddings.index_runbooks(session, everything=options.all)
    print(f"embedded {number} runbooks with {get_settings().embedding_model}")
    return 0


async def knowledge_evaluate(options: argparse.Namespace) -> int:
    if options.semantic:
        _require_embeddings()
    async with transaction() as session:
        await load_runbooks(session)
        result = await evaluate(session, as_of=system_now(), split=options.split, semantic=options.semantic)
    print(as_json(*result))
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="app.cli")
    areas = root.add_subparsers(required=True)
    demo = areas.add_parser("demo").add_subparsers(required=True)
    seed = demo.add_parser("seed")
    seed.add_argument("--profile", choices=PROFILES, default="quick")
    seed.add_argument("--seed", type=int, default=42)
    seed.add_argument("--workspace")
    seed.add_argument("--inline-worker", action="store_true", help="process jobs here instead of waiting")
    seed.set_defaults(run=demo_seed)
    check = demo.add_parser("verify")
    check.add_argument("--profile", choices=("quick", "full", "isolated"), default="quick")
    check.add_argument("--workspace")
    check.add_argument("--timeout", type=float, default=120)
    check.set_defaults(run=demo_verify)
    show = demo.add_parser("show")
    show.add_argument("process_id")
    show.add_argument("--workspace", default="quick")
    show.set_defaults(run=demo_show)
    queue = areas.add_parser("jobs").add_subparsers(required=True)
    queue.add_parser("status").set_defaults(run=jobs_status)
    queue.add_parser("requeue-dead").set_defaults(run=jobs_requeue)
    source = areas.add_parser("source").add_subparsers(required=True)
    create = source.add_parser("create", help="add a source to a workspace")
    create.add_argument("source_id")
    create.add_argument("--workspace", required=True)
    create.add_argument("--adapter", choices=("push", "jsonl", "cloud_integration"), required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--system-kind", default="OTHER")
    create.set_defaults(run=source_create)
    rotate = source.add_parser("rotate-token")
    rotate.add_argument("source_id")
    rotate.add_argument("--workspace", required=True)
    rotate.set_defaults(run=source_rotate)
    resume = source.add_parser("resume", help="read a paused source again after its cause was fixed")
    resume.add_argument("source_id")
    resume.add_argument("--workspace", required=True)
    resume.set_defaults(run=source_resume)
    checked = source.add_parser(
        "acknowledge-rejected", help="unreadable entries were checked and no longer limit deadlines"
    )
    checked.add_argument("source_id")
    checked.add_argument("--workspace", required=True)
    checked.set_defaults(run=source_acknowledge)
    load = areas.add_parser("import").add_subparsers(required=True).add_parser("jsonl")
    load.add_argument("file", help="file name inside the import folder")
    load.add_argument("--workspace", required=True)
    load.add_argument("--source", required=True)
    load.set_defaults(run=import_jsonl)
    admin = areas.add_parser("admin").add_subparsers(required=True).add_parser("create")
    admin.add_argument("username")
    admin.add_argument("--workspace", required=True, help="created if it does not exist")
    admin.add_argument("--name", default="Administration")
    admin.set_defaults(run=admin_create)
    knowledge = areas.add_parser("knowledge").add_subparsers(required=True)
    vectors = knowledge.add_parser("embed", help="index runbooks for the optional semantic search")
    vectors.add_argument("--all", action="store_true", help="replace existing vectors, after a model change")
    vectors.set_defaults(run=knowledge_embed)
    measure = knowledge.add_parser("evaluate", help="measure the runbook search on fixed questions")
    measure.add_argument("--split", choices=("calibration", "test"), default="test")
    measure.add_argument("--semantic", action="store_true")
    measure.set_defaults(run=knowledge_evaluate)
    return root


async def _run(options: argparse.Namespace) -> int:
    try:
        code: int = await options.run(options)
        return code
    finally:
        await dispose_engine()


def main() -> None:
    setup_logging("WARNING" if get_settings().log_level == "INFO" else get_settings().log_level)
    options = parser().parse_args()
    try:
        sys.exit(asyncio.run(_run(options)))
    except (RuntimeError, TimeoutError, FetchError, ProviderError, AppError) as error:
        sys.exit(f"ERROR: {error}")


if __name__ == "__main__":
    main()
