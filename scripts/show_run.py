"""Print an agent run as a timeline.

python scripts/show_run.py        list the latest runs
python scripts/show_run.py 12     every step of run 12
"""

import argparse

from invoice_agent.db import connect
from invoice_agent.run_log import read_run, timeline


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_id", type=int, nargs="?")
    args = parser.parse_args()
    with connect() as conn:
        if args.run_id is not None:
            run = read_run(conn, args.run_id)
            print(timeline(run) if run else f"There is no run {args.run_id}.")
            return
        rows = conn.execute(
            "SELECT run_id, label, invoice_ref, started_at, decision, forced_reason "
            "FROM agent_runs ORDER BY run_id DESC LIMIT 20"
        )
        for run_id, label, ref, started, decision, forced in rows:
            end = f"{decision or 'not finished'}{' (forced)' if forced else ''}"
            print(f"{run_id:>4}  {label:<12} {ref:<8} {started:%Y-%m-%d %H:%M}  {end}")


if __name__ == "__main__":
    main()
