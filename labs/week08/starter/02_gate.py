"""Block 3. The gate, and what the state will not tell you. TODO 7.

Run it as TWO separate invocations. That is the whole exercise: if the pause
only survives inside one script, it is a session variable with extra steps.

    python 02_gate.py start
    python 02_gate.py resume approve      # or reject, or edit
    python 02_gate.py expire 0            # nobody answered: the timeout

The written answer is at the bottom, and the second half of it is the part
that is not on any slide.
"""

from __future__ import annotations

import sys
from pathlib import Path

from faults import FaultPlan
from graph import build, initial
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from project.trace import repo_root, write_json

DB = repo_root() / "artifacts" / "week08_runs.sqlite"
CASE = "RB-2026-0042"

# Homework: what an unanswered approval does. After this many seconds a
# paused submission is resumed with the verdict "timeout", which `submit`
# treats like a reject: nothing is submitted, and the case stays open for a
# person. `python 02_gate.py expire [seconds]` is the job a scheduler would
# run; passing 0 proves the path fires without waiting a day.
APPROVAL_TIMEOUT_S = 24 * 60 * 60


def show(graph, cfg) -> None:
    snap = graph.get_state(cfg)
    print(f"    next node:     {snap.next}")
    print(f"    side effects:  {snap.values.get('side_effects')}")
    print(f"    events:        {snap.values.get('events')}")


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "start"
    verdict = sys.argv[2] if len(sys.argv) > 2 else "approve"
    cfg = {"configurable": {"thread_id": CASE}}
    plan = FaultPlan.parse("")          # no faults, the gate is the subject

    DB.parent.mkdir(parents=True, exist_ok=True)
    if mode == "start":
        DB.unlink(missing_ok=True)

    with SqliteSaver.from_conn_string(str(DB)) as saver:
        graph = build(plan, saver)

        if mode == "start":
            out = graph.invoke(initial(CASE, "parking vignette"), cfg)
            payload = out["__interrupt__"][0].value
            print("  the run has PAUSED at the gate\n")
            print(f"    action:    {payload['action']}")
            print(f"    arguments: {payload['arguments']}")
            print(f"    evidence:  {payload['evidence']}")
            print(f"    degraded:  {payload['degraded']}")
            show(graph, cfg)
            print("\n  This process can now exit, or be killed. Then run:")
            print("    python 02_gate.py resume approve")
            return 0

        before = graph.get_state(cfg)
        if not before.next:
            raise SystemExit("Nothing is paused. Run `start` first.")

        if mode == "expire":
            limit = float(sys.argv[2]) if len(sys.argv) > 2 \
                else APPROVAL_TIMEOUT_S
            from datetime import datetime, timezone
            paused_at = datetime.fromisoformat(before.created_at)
            waited = (datetime.now(timezone.utc) - paused_at).total_seconds()
            print(f"  paused {waited:.1f} s ago, timeout {limit:g} s")
            if waited < limit:
                print("  not expired yet: still waiting for a person")
                return 0
            verdict = "timeout"
        print(f"  resuming a run this process did not create")
        print(f"    it was paused before: {before.next}\n")

        resume = {"verdict": verdict,
                  "by": "timeout" if verdict == "timeout" else "a.muller"}
        if verdict == "edit":
            # The approver's most common response is neither approve nor
            # reject: it is approve with one field changed. A gate with no
            # edit path throws away correct work and trains the approver to
            # approve rather than to correct.
            resume["arguments"] = {"fee": {"fee_eur": 55.0, "period": "year"}}

        out = graph.invoke(Command(resume=resume), cfg)
        print(f"    submitted: {out.get('submitted')}")
        print(f"    decision:  {out.get('decision')}")
        print(f"    fee now:   {out.get('fee')}")
        show(graph, cfg)

        record = {"case_id": CASE, "verdict": verdict,
                  "by": resume["by"], "submitted": out.get("submitted"),
                  "decision": out.get("decision"),
                  "arguments": out.get("fee"),
                  "evidence": out.get("passages"),
                  "events": out.get("events")}
        write_json("artifacts/week08_approval.json", record)
        print("\n  decision record written to artifacts/week08_approval.json")
    return 0


# --------------------------------------------------------------------------
# TODO 7, my answer (langgraph 1.x, SqliteSaver, run 2026-12-11)
# --------------------------------------------------------------------------
#
# Which step is gated, and why only that one. `submit`, because it is the
# only step whose effect leaves the system and cannot be taken back: a case
# is filed in the commune's name. `gather`, `price` and `draft` only read or
# compose text; if they are wrong the draft is wrong, and the draft is what
# the approver reads at the gate anyway. Gating them too would put three
# prompts in front of the approver for every case, and an approver who
# clicks "approve" twenty times a morning stops reading. One gate, on the
# one irreversible step, keeps the click meaningful.
#
# The resume, from a second process. `start` paused at ('submit',) and
# exited; a fresh `resume approve` found the checkpoint in
# artifacts/week08_runs.sqlite and finished: submitted True, events end in
# gate:approve:a.muller. `resume edit` submitted with fee 55.0 instead of
# 60.0 (the approver's correction kept the rest of the work); `resume
# reject` submitted nothing. `expire 0` resumed with "timeout": nothing
# submitted, decision "timeout", by "timeout".
#
# What the state will not tell you. The node re-runs from its first line on
# resume, so a write above interrupt() happens in BOTH processes. I put a
# file append above the interrupt in a scratch copy of this graph: after
# start and resume the file had 2 lines, and the state's side_effects listed
# the write once. The first execution never returned (interrupt raises to
# persist the pause), so its return value was thrown away and its write to
# the outside world was not. The run looks clean and the case file exists
# twice. interrupt_smoke_test.py shows the same with a print. The rule is
# therefore narrow and absolute: above an interrupt, read only. Writes go
# below it, after the verdict, where they run exactly once.


if __name__ == "__main__":
    raise SystemExit(main())
