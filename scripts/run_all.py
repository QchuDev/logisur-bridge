"""Runs the whole bridge with one command.

Starts the Expreso Andino test API and the backend, loads the export, dispatches
it to Expreso, prints the log of the batch and stops both servers.

    uv run python scripts/run_all.py [--export PATH] [--fresh]

--fresh deletes data/logisur.db first, so the run starts from an empty database.
Server output goes to data/logs/.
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
    "IGNORED", "INVALID", "DUPLICATE", "STORED",
    "SENT", "ALREADY_EXISTED", "REJECTED", "FAILED",
]
DETAILED = {"INVALID", "DUPLICATE", "ALREADY_EXISTED", "REJECTED", "FAILED"}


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
    if "errors" in detail:
        return "; ".join(f"{e['field']}: {e['message']}" for e in detail["errors"])
    if "tracking_id" in detail:
        return f"tracking_id {detail['tracking_id']}"
    return detail.get("reason") or detail.get("error") or "already stored"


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
        print(f"  {type_:<16}{len(events)}")
        if type_ in DETAILED:
            for event in events:
                print(f"      {event['note_number']}  {describe(event)}")
        if type_ == "IGNORED":
            carriers = Counter(e["detail"]["carrier"].strip() for e in events)
            for carrier, count in carriers.most_common():
                print(f"      {carrier}: {count}")


def print_counts(title: str, body: dict) -> None:
    counts = "  ".join(f"{k}={v}" for k, v in body.items() if k != "batch_id")
    print(f"\n== {title} ==\n{counts}")


def print_states(states: list[dict]) -> None:
    print("\n== Shipment status according to Expreso ==")
    by_status = Counter(s["status"] or "UNKNOWN" for s in states)
    for status_, count in by_status.most_common():
        print(f"  {status_:<12}{count}")
    for state in states:
        if state["status"] == "EXCEPTION":
            print(f"      {state['note_number']}  {state['tracking_id']}  EXCEPTION"
                  f" (estimated {state['estimated_delivery']})")
        elif state["error"]:
            print(f"      {state['note_number']}  could not be checked: {state['error']}")


def run(backend: str, export: Path) -> int:
    notes = json.loads(export.read_text(encoding="utf-8"))
    with httpx.Client(base_url=backend, timeout=120) as http:
        load = http.post("/delivery-notes", json=notes)
        if load.status_code != 202:
            print(f"Load failed: {load.status_code} {load.text[:300]}")
            return 1
        batch_id = load.json()["batch_id"]
        print_counts(f"Load ({export.name})", load.json())

        dispatch = http.post("/delivery-notes/dispatch", params={"batch_id": batch_id})
        exit_code = 0
        if dispatch.status_code == 200:
            print_counts("Dispatch to Expreso", dispatch.json())
        else:
            print(f"\nDispatch failed: {dispatch.status_code} {dispatch.text[:300]}")
            exit_code = 1

        print_log(http.get(f"/batches/{batch_id}").json())

        states = http.get("/delivery-notes/status")
        if states.status_code == 200:
            print_states(states.json())
        else:
            print(f"\nStatus query failed: {states.status_code} {states.text[:300]}")
            exit_code = 1
        return exit_code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--export", type=Path, default=DEFAULT_EXPORT, help="export JSON to load")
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
    if args.fresh and DB_PATH.exists():
        DB_PATH.unlink()
        print(f"Deleted {DB_PATH.relative_to(ROOT)}")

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
