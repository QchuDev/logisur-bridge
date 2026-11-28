"""Runs the whole bridge with one command.

Starts the Expreso Andino test API and the backend, submits the export so its
shipments are created in Expreso, prints the log of the batch and the status of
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

EVENT_ORDER = [
    "IGNORED", "INVALID", "DUPLICATE",
    "SENT", "ALREADY_EXISTED", "REJECTED", "FAILED",
    "STATUS_CHECKED", "STATUS_CHECK_FAILED",
]
DETAILED = {"INVALID", "DUPLICATE", "ALREADY_EXISTED", "REJECTED", "FAILED", "STATUS_CHECK_FAILED"}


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


def describe(event: dict) -> str:
    detail = event["detail"]
    if event["type"] == "INVALID":
        return "; ".join(f"{e['field']}: {e['message']}" for e in detail["errors"])
    if event["type"] == "DUPLICATE":
        return f"repeated, first at position {detail['first_position']}"
    if event["type"] == "ALREADY_EXISTED":
        return f"tracking_id {event['tracking_id']}"
    return detail.get("error") or ""


def print_log(report: dict) -> None:
    print(f"\n== Log of batch {report['batch_id']} ==")
    print(f"finished: {'yes' if report['finished'] else 'NO, still open'}")
    by_type = defaultdict(list)
    for event in report["events"]:
        by_type[event["type"]].append(event)
    for type_ in EVENT_ORDER:
        events = by_type.get(type_)
        if not events:
            continue
        print(f"  {type_:<20}{len(events)}")
        if type_ in DETAILED:
            for event in events:
                print(f"      {event['note_number'] or event['tracking_id']}  {describe(event)}")
        if type_ == "IGNORED":
            carriers = Counter(e["detail"]["carrier"].strip() for e in events)
            for carrier, count in carriers.most_common():
                print(f"      {carrier}: {count}")


def print_states(report: dict) -> None:
    checked = [e for e in report["events"] if e["type"] == "STATUS_CHECKED"]
    print("\n== Shipment status according to Expreso ==")
    if not checked:
        print("  (no shipment was checked)")
        return
    for status, count in Counter(e["shipment_status"] for e in checked).most_common():
        print(f"  {status:<14}{count}")
    for event in checked:
        if event["shipment_status"] == "EXCEPTION":
            eta = event["detail"]["response"]["estimated_delivery"]
            print(f"      {event['note_number']}  {event['tracking_id']}  (estimated {eta})")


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

        report = http.get(f"/batches/{result['batch_id']}").json()
        print_log(report)
        print_states(report)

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
