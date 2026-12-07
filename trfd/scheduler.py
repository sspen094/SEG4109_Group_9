"""Nightly collection scheduler (WBS 1.5.7; TR1 and TR8).

A full cycle runs the Node ingestion package (packages/ingestion) to append
new public feedback to data/reviews.jsonl, then the Python pipeline to clean,
score, tag and store it. A failed cycle is retried with back-off (risk 6), and
every attempt is logged in the runs table shown on the Admin page.

    python -m trfd.scheduler          # run every day at TRFD_RUN_AT (default 02:00)
    python -m trfd.scheduler --once   # run one nightly cycle now (for Task Scheduler/cron)

The web app starts the same loop in a background thread when TRFD_SCHEDULER=1.
"""
import argparse  # Command-line options
import json  # Reads the JSON summary printed by the Node CLI
import os  # Environment variables
import shutil  # Finds the node program on the PATH
import subprocess  # Runs the Node ingestion CLI
import threading  # Runs the scheduler beside the web app
import time  # Sleeping between checks and retries
from datetime import datetime, timedelta  # Working out the next run time
from pathlib import Path  # Builds file paths

# The reviews file path, the pipeline cycle and the run log
from trfd import collectors, pipeline, store

ROOT = Path(__file__).resolve().parent.parent  # Repository root folder
CLI = ROOT / "packages" / "ingestion" / "src" / "cli.js"  # The Node ingestion command-line script
# Daily run time as HH:MM local time (default 02:00)
RUN_AT = os.environ.get("TRFD_RUN_AT", "02:00")
RETRY_DELAYS = (300, 900, 1800)  # seconds to wait before each retry


def ingest_config():  # The locations file the Node CLI searches with
    if os.environ.get("TRFD_INGEST_CONFIG"):  # A file was set explicitly
        return Path(os.environ["TRFD_INGEST_CONFIG"])  # Use it
    # The team's own locations file, if one exists
    local = ROOT / "packages" / "ingestion" / "locations.json"
    # Otherwise the example file that ships with the repo
    return local if local.exists() else local.with_name("locations.example.json")


def run_ingestion(timeout=600):  # Run the Node ingestion CLI, stopping it after 10 minutes
    """Run the Node ingestion CLI. Returns a short status; never raises, so a
    source outage still lets the pipeline run on the data already collected."""
    node, config = shutil.which("node"), ingest_config()  # Path to node, and the locations file
    if not node or not CLI.exists():  # Node.js is not installed, or the package is missing
        return "skipped (Node.js not available)"  # Skip ingestion; the pipeline still runs
    if not config.exists():  # No locations file to search with
        return f"skipped (no locations file at {config})"  # Skip ingestion and say why
    try:  # Starting the process can fail or time out
        result = subprocess.run(  # Run node with an argument list (no shell involved)
            # node cli.js <locations file> <reviews file>, from the repo root
            [node, str(CLI), str(config), str(collectors.REVIEWS_FILE)], cwd=ROOT,
            # Capture the output as text; replace bytes that are not UTF-8
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout)  # Stop it if it runs too long
    except (OSError, subprocess.TimeoutExpired) as exc:  # Could not start, or ran too long
        return f"failed ({exc})"  # Report the failure without raising
    try:  # The output may not be the expected JSON
        summary = json.loads(result.stdout)  # The CLI prints a JSON summary on success
        # Records fetched and newly stored
        detail = f"{summary['fetched']} fetched, {summary['stored']} new"
        if summary["errors"]:  # Some sources failed
            detail += f", {len(summary['errors'])} source error(s)"  # Add how many sources failed
    except (ValueError, KeyError, TypeError):  # Not JSON, or a field is missing
        # Fall back to the last line of the error output
        lines = (result.stderr or result.stdout).strip().splitlines()
        # At most 200 characters, or else the exit code
        detail = lines[-1][:200] if lines else f"exit code {result.returncode}"
    # "ok" when node exited with 0, then the details
    return f"{'ok' if result.returncode == 0 else 'with errors'} ({detail})"


def nightly_cycle(db_path=None, kind="nightly"):  # One full cycle: ingestion, then the pipeline
    started_at = store.now()  # Start time, so the run log covers the ingestion step too
    ingestion = run_ingestion()  # Run the Node collection first
    # Then process and store; the ingestion status goes in the note
    stored, raised = pipeline.run_cycle(db_path, kind=kind, note=f"ingestion {ingestion}",
                                        # Log the cycle from its real start time
                                        started_at=started_at)
    return ingestion, stored, raised  # Status, new item count and alerts


def next_run(now, run_at=RUN_AT):  # The next date and time at which to run
    hour, minute = (int(p) for p in run_at.split(":"))  # Split "02:00" into two numbers
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)  # Today at that time
    # Tomorrow at that time if it has already passed
    return target if target > now else target + timedelta(days=1)


# Run a cycle, retrying with back-off (risk 6)
def run_with_retries(db_path=None, sleep=time.sleep):
    # First try at once, then after 5, 15 and 30 minutes
    for attempt, delay in enumerate((0,) + RETRY_DELAYS, start=1):
        if delay:  # Not the first attempt
            sleep(delay)  # Wait before retrying
        try:  # The cycle may fail
            return nightly_cycle(db_path)  # Stop at the first success
        except Exception as exc:  # the failed run is already in the runs table
            # Log the failure to the console
            print(f"[scheduler] attempt {attempt} failed: {exc}", flush=True)
    return None  # Every attempt failed


def serve_forever(db_path=None):  # Scheduler loop: wait, run, repeat
    while True:  # Runs until the process stops
        target = next_run(datetime.now())  # When the next cycle is due
        # Announce the next run time
        print(f"[scheduler] next collection cycle at {target:%Y-%m-%d %H:%M}", flush=True)
        # Seconds left until the run time
        while (remaining := (target - datetime.now()).total_seconds()) > 0:
            time.sleep(min(remaining, 300))  # Sleep at most 5 minutes so clock changes are noticed
        run_with_retries(db_path)  # Run the cycle with retries


def start_background(db_path=None):  # Start the scheduler in a background thread
    # A thread that runs serve_forever
    thread = threading.Thread(target=serve_forever, args=(db_path,),
                              # Named for logs; a daemon thread stops when the web app exits
                              name="trfd-scheduler", daemon=True)
    thread.start()  # Start it
    return thread  # Returned to the caller (useful in tests)


def main(argv=None):  # Command-line entry point
    # Parser with a short description
    parser = argparse.ArgumentParser(description="TRFD nightly collection scheduler")
    # --once runs a single cycle and exits
    parser.add_argument("--once", action="store_true", help="run one nightly cycle now")
    if parser.parse_args(argv).once:  # --once was given
        ingestion, stored, raised = nightly_cycle()  # Run one cycle now
        # Print a one-line summary
        print(f"Ingestion {ingestion}. Stored {stored} new item(s); {len(raised)} alert(s).")
    else:  # No option given
        serve_forever()  # Run every night until stopped


if __name__ == "__main__":  # Run as a script: python -m trfd.scheduler
    main()  # Parse the options and start
