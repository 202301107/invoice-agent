"""Saves every step of an agent run in the database, and prints a run as a timeline.

It uses the login that can write. The agent's tools never see this connection.
"""

import json
from textwrap import indent, wrap

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Json


class RunLog:
    """The log of one run. Each step is committed at once, so a crash loses nothing."""

    def __init__(
        self, conn: psycopg.Connection, label: str, invoice_ref: str, settings: dict
    ) -> None:
        self.conn = conn
        self.position = 0
        self.run_id = conn.execute(
            "INSERT INTO agent_runs (label, invoice_ref, settings) VALUES (%s, %s, %s) "
            "RETURNING run_id",
            [label, invoice_ref, Json(settings)],
        ).fetchone()[0]
        conn.commit()

    def add(self, step: int, kind: str, seconds: float, **columns: object) -> None:
        """One model request or one tool call. Columns are those of agent_steps."""
        self.position += 1
        row = {
            "run_id": self.run_id,
            "position": self.position,
            "step": step,
            "kind": kind,
            "seconds": seconds,
        } | {k: Json(v) if k in ("input", "output") else v for k, v in columns.items()}
        self.conn.execute(
            sql.SQL("INSERT INTO agent_steps ({}) VALUES ({})").format(
                sql.SQL(", ").join(map(sql.Identifier, row)),
                sql.SQL(", ").join(map(sql.Placeholder, row)),
            ),
            row,
        )
        self.conn.commit()

    def finish(self, **result: object) -> None:
        """The recommendation. Columns are those of agent_runs."""
        self.conn.execute(
            """
            UPDATE agent_runs SET finished_at = now(), decision = %(decision)s,
                issue_codes = %(issue_codes)s, policy_ids = %(policy_ids)s,
                explanation = %(explanation)s, forced_reason = %(forced_reason)s
            WHERE run_id = %(run_id)s
            """,
            result | {"run_id": self.run_id},
        )
        self.conn.commit()


def read_run(conn: psycopg.Connection, run_id: int) -> dict | None:
    """A run and its steps, ready to be saved as JSON."""
    with conn.cursor(row_factory=dict_row) as cursor:
        run = cursor.execute("SELECT * FROM agent_runs WHERE run_id = %s", [run_id]).fetchone()
        if run is None:
            return None
        steps = cursor.execute(
            "SELECT * FROM agent_steps WHERE run_id = %s ORDER BY position", [run_id]
        ).fetchall()
    for step in steps:
        del step["run_id"]
    return json.loads(json.dumps(run | {"steps": steps}, default=str))


def compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def timeline(run: dict) -> str:
    """The whole run as text: what the model thought, called and was told, step by step."""

    def block(label: str, text: str) -> str:
        lines = [part for line in text.splitlines() for part in wrap(line, 92) or [""]]
        return f"   {label}\n" + indent("\n".join(lines), "      ")

    lines = [f"Run {run['run_id']} ({run['label']}): {run['invoice_ref']}", ""]
    for row in run["steps"]:
        if row["kind"] == "model":
            lines.append(
                f"{row['step']:>2}. MODEL  {row['input_tokens']} tokens in "
                f"({row['cached_tokens']} cached), {row['output_tokens']} out, "
                f"{row['seconds']:.1f}s"
            )
            reply = row["output"] or {}
            if "dollars" in reply:
                lines[-1] += f", ${reply['dollars']:.5f}"
            if reply.get("reasoning"):
                lines.append(block("thinks", reply["reasoning"]))
            if reply.get("text"):
                lines.append(block("says", reply["text"]))
        else:
            lines.append(f"    TOOL   {row['tool']} {compact(row['input'])}  {row['seconds']:.1f}s")
            if row["output"] is not None:
                lines.append(block("returns", compact(row["output"])))
        if row["error"]:
            lines.append(block("ERROR", row["error"]))
    lines.append("")
    if run["decision"] is None:
        lines.append("NOT FINISHED")
    else:
        lines.append(f"{run['decision']}  {', '.join(run['issue_codes']) or 'no issues'}")
        lines.append(f"   policies cited: {', '.join(run['policy_ids']) or 'none'}")
        if run["forced_reason"]:
            lines.append(block("FORCED BY OUR CODE", run["forced_reason"]))
        if run["explanation"]:
            lines.append(block("because", run["explanation"]))
    return "\n".join(lines)
