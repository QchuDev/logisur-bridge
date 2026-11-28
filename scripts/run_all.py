"""Runs the whole bridge with one command.

Starts the Expreso Andino test API and the backend, submits the export so its
shipments are created in Expreso, prints what happened to each note and the status of
the shipments, and stops both servers.

    uv run python scripts/run_all.py [--export PATH] [--fresh]

--fresh deletes data/logisur.db first, so the run starts from an empty database.
The Expreso test API forgets everything when it stops, so use it to get a clean
picture. Server output goes to data/logs/.
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
EXPRESO_SCRIPT = ROOT / "docs" / "consigna" / "caso-expreso-kit" / "expreso_api.py"
DEFAULT_EXPORT = ROOT / "data" / "inbox" / "remitos_2026-09-30.json"
DB_PATH = ROOT / "data" / "logisur.db"
LOG_DIR = ROOT / "data" / "logs"

OUTCOME_ORDER = [
    "ignored", "invalid", "duplicate", "sent", "already_existed", "rejected", "failed",
]
DETAILED = {"invalid", "duplicate", "already_existed", "rejected", "failed"}


def port_in_use(port: int) -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


def start(name: str, command: list[str], env: dict) -> tuple[subprocess.Popen, Path]:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{name}.log"
    process = subprocess.Popen(
        command, cwd=ROOT, env=env, stdout=log_path.open("w"), stderr=subprocess.STDOUT
    )
    return process, log_path


def wait_until_up(name: str, url: str, process: subprocess.Popen, log: Path) -> None:
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError(f"{name} stopped while starting. See {log}")
        try:
            httpx.get(url, timeout=1)  # any answer, even 401, means it is listening
            return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise RuntimeError(f"{name} did not start in time. See {log}")


def stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


def describe(note: dict) -> str:
    if note["errors"]:
        return "; ".join(f"{e['field']}: {e['message']}" for e in note["errors"])
    if note["outcome"] == "duplicate":
        return "repeated in the export"
    if note["outcome"] == "already_existed":
        return f"tracking_id {note['tracking_id']}"
    return note["reason"] or ""


def print_results(results: list[dict]) -> None:
    print("\n== What happened to each note ==")
    by_outcome = defaultdict(list)
    for note in results:
        by_outcome[note["outcome"]].append(note)
    for outcome in OUTCOME_ORDER:
        notes = by_outcome.get(outcome)
        if not notes:
            continue
        print(f"  {outcome:<20}{len(notes)}")
        if outcome in DETAILED:
            for note in notes:
                print(f"      {note['note_number'] or '(no number)'}  {describe(note)}")


def print_states(shipments: list[dict]) -> None:
    print("\n== Shipment status according to Expreso ==")
    if not shipments:
        print("  (no shipments)")
        return
    for status, count in Counter(s["status"] for s in shipments).most_common():
        print(f"  {status or 'not checked':<14}{count}")
    for shipment in shipments:
        if shipment["status"] == "EXCEPTION":
            print(
                f"      {shipment['note_number']}  {shipment['tracking_id']}  "
                f"(estimated {shipment['estimated_delivery']})"
            )


def print_counts(title: str, body: dict) -> None:
    counts = "  ".join(f"{k}={v}" for k, v in body.items() if k not in ("batch_id", "results"))
    print(f"\n== {title} ==\n{counts}")


def run(backend: str, export: Path) -> int:
    notes = json.loads(export.read_text(encoding="utf-8"))
    with httpx.Client(base_url=backend, timeout=120) as http:
        submit = http.post("/shipments", json=notes)
        if submit.status_code != 200:
            print(f"Submit failed: {submit.status_code} {submit.text[:300]}")
            return 1
        result = submit.json()
        print_counts(f"Submit ({export.name})", result)
        print_results(result["results"])
        print_states(http.get("/shipments").json())

        if result["failed"]:
            print(f"\n{result['failed']} note(s) failed: submit the export again to retry them.")
            return 1
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--export", type=Path, default=DEFAULT_EXPORT, help="export JSON to submit")
    parser.add_argument("--fresh", action="store_true", help="delete data/logisur.db first")
    parser.add_argument("--backend-port", type=int, default=8000)
    parser.add_argument("--expreso-port", type=int, default=9000)
    args = parser.parse_args()

    for name, port in (("backend", args.backend_port), ("Expreso API", args.expreso_port)):
        if port_in_use(port):
            print(f"Port {port} is already in use: stop the {name} that is running there.")
            return 1
    if not args.export.exists():
        print(f"Export not found: {args.export}")
        return 1
    if args.fresh:
        for suffix in ("", "-wal", "-shm"):
            path = Path(f"{DB_PATH}{suffix}")
            if path.exists():
                path.unlink()
                print(f"Deleted {path.relative_to(ROOT)}")

    env = {
        **os.environ,
        "EXPRESO_BASE_URL": f"http://127.0.0.1:{args.expreso_port}",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    processes = []
    try:
        expreso, expreso_log = start(
            "expreso", [sys.executable, str(EXPRESO_SCRIPT), str(args.expreso_port)], env
        )
        processes.append(expreso)
        backend, backend_log = start(
            "backend",
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(args.backend_port)],
            env,
        )
        processes.append(backend)

        wait_until_up("Expreso API", f"http://127.0.0.1:{args.expreso_port}/v1/provinces",
                      expreso, expreso_log)
        wait_until_up("backend", f"http://127.0.0.1:{args.backend_port}/openapi.json",
                      backend, backend_log)
        print(f"Expreso API on :{args.expreso_port}, backend on :{args.backend_port}")

        return run(f"http://127.0.0.1:{args.backend_port}", args.export)
    except RuntimeError as exc:
        print(exc)
        return 1
    finally:
        for process in processes:
            stop(process)


if __name__ == "__main__":
    sys.exit(main())
