"""Homework, Task B: the refactoring. Same three architectures, new task.

    python labs/week05/starter/02_task_b.py --runs 1

The four discount rates (10, 20, 15 and 30 percent) are written out in
`discounts.py` as constants, then again as bare numbers in the functions
below them, again as "10%" strings in `pricing.discount_summary`, and again
in `report.RATE_LABELS`. Task B: make the constants the one source.

Unlike task A there is no failing test to point at the problem, so the
verifier is mine and it has two parts:

  duplicates  rate literals (0.10, 0.20, 0.15, 0.30 and "10%" etc.) outside
              the four constant definitions in discounts.py. 12 at the start;
              the task is done at 0.
  tests       no test may fail that passed before. The task A bug (20:00 is
              not off peak) is still in the repository, so 1 failing test at
              the start is the baseline, not a regression.

The architectures are the week's, unchanged; only the task changes:

  A  baseline        the free-form tool loop, request limit 30.
  B  planner + fixer the planner plans once; the fixer proposes ONE line per
                     call, so it gets a loop of up to 12 proposals, each
                     applied by `apply_fix` (same four refusals as task A).
  C  B + reviewer    the same loop, with the reviewer approving or rejecting
                     every line before it is applied.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import time

from pydantic_ai.usage import UsageLimits

from agents import baseline, fixer, planner, reviewer, validate_plan
from repo import Work, apply_fix, diff_summary, run_tests

from project.trace import write_json

TASK_B = (
    "Refactor, do not fix bugs. The four discount rates (resident 10%, "
    "off peak 20%, club 15%, cap 30%) are defined once as constants at the "
    "top of discounts.py (RESIDENT_RATE, OFF_PEAK_RATE, CLUB_RATE, "
    "MAX_TOTAL_DISCOUNT), but the same numbers are also typed out by hand: "
    "as 0.10/0.20/0.15/0.30 in the functions of discounts.py, as '10%' "
    "strings in discount_summary in pricing.py, and in RATE_LABELS in "
    "report.py. Replace every hand-typed copy so it uses the constants "
    "(import them where needed; a label can be built with "
    "f\"{RESIDENT_RATE:.0%}\"). Behaviour must not change. Do not change any "
    "test file.")

FILES = ["discounts.py", "pricing.py", "report.py"]
CONSTANT_DEF = re.compile(r"^[A-Z_]+\s*=\s*0\.\d+\s*$")
LITERAL = re.compile(r"(?<![\w.])0\.(10|20|15|30)(?!\d)|\b(10|20|15|30)%")
MAX_EDITS = 12


def duplicates(work: Work) -> list[str]:
    found = []
    for name in FILES:
        for n, line in enumerate(work.read(name).splitlines(), 1):
            code = line.split("#", 1)[0]
            if name == "discounts.py" and CONSTANT_DEF.match(code.strip()):
                continue
            if LITERAL.search(code) and '"""' not in line:
                found.append(f"{name}:{n}: {line.strip()}")
    return found


def final_diff(work: Work) -> list[str]:
    """Every line that differs from the original repository, per file."""
    import difflib
    from repo import SOURCE
    out = []
    for name in FILES:
        before = (SOURCE / name).read_text(encoding="utf-8").splitlines()
        after = work.read(name).splitlines()
        out += [f"{name}: {l}" for l in difflib.unified_diff(
            before, after, lineterm="", n=0)
                if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    return out


def failing_tests(work: Work) -> list[str]:
    return [l.strip() for l in run_tests(work).output.splitlines()
            if l.startswith(("FAIL:", "ERROR:"))]


def score(work: Work, base_failures: int) -> dict:
    tests = run_tests(work)
    dups = duplicates(work)
    regressed = tests.failures + tests.errors > base_failures
    return {"duplicates_left": len(dups), "tests_failing":
            tests.failures + tests.errors, "regressed": regressed,
            "done": not dups and not regressed, "left": dups,
            "diff": final_diff(work), "failing": failing_tests(work)}


async def run_a(work: Work) -> dict:
    calls, tokens, note = 0, 0, ""
    try:
        r = await baseline.run(TASK_B, deps=work,
                               usage_limits=UsageLimits(request_limit=30))
        calls = sum(1 for m in r.all_messages() for p in m.parts
                    if getattr(p, "tool_name", None)
                    and type(p).__name__ == "ToolCallPart")
        tokens = r.usage.total_tokens or 0
    except Exception as exc:                                   # noqa: BLE001
        note = f"{type(exc).__name__}: {str(exc)[:100]}"
    return {"tool_calls": calls, "tokens": tokens, "note": note}


async def run_bc(work: Work, with_reviewer: bool) -> dict:
    tokens, applied, refused, rejected, proposals = 0, 0, 0, 0, []
    p = await planner.run(TASK_B)
    tokens += p.usage.total_tokens or 0
    plan_ok, problems = validate_plan(p.output)
    context = (f"A plan has already been made. Goal: {p.output.goal}\n"
               f"Suspect file: {p.output.suspect_file}\n")
    last = None
    for _ in range(MAX_EDITS):
        files = "\n\n".join(f"File {n}:\n{work.read(n)}" for n in FILES)
        prompt = (f"{context}{files}\n\nTest output:\n"
                  f"{run_tests(work).output[-600:]}\n\n{TASK_B}\n"
                  f"Propose the NEXT single line to change. If nothing is "
                  f"left to change, return the same line as old_line and "
                  f"new_line.")
        try:
            r = await fixer.run(prompt)
        except Exception as exc:                               # noqa: BLE001
            proposals.append(f"fixer raised {type(exc).__name__}")
            break
        tokens += r.usage.total_tokens or 0
        fix = r.output
        key = (fix.path, fix.old_line.strip(), fix.new_line.strip())
        if fix.old_line.strip() == fix.new_line.strip() or key == last:
            proposals.append("stop: no further change proposed")
            break
        last = key
        if with_reviewer:
            v = await reviewer.run(
                f"Task: {TASK_B}\n\nProposed change:\n"
                f"{diff_summary(work, fix.path, fix.old_line, fix.new_line)}"
                f"\n\nTest output:\n{run_tests(work).output[-600:]}")
            tokens += v.usage.total_tokens or 0
            if v.output.decision != "approve":
                rejected += 1
                proposals.append(f"rejected: {fix.path}: "
                                 f"{fix.old_line.strip()[:50]}")
                continue
        result = apply_fix(work, fix.path, fix.old_line, fix.new_line)
        if result == "applied":
            applied += 1
        else:
            refused += 1
        proposals.append(f"{result[:30]}: {fix.path}: "
                         f"{fix.old_line.strip()[:40]} -> "
                         f"{fix.new_line.strip()[:40]}")
    return {"plan_ok": plan_ok, "plan_problems": problems,
            "suspect_file": p.output.suspect_file, "applied": applied,
            "refused": refused, "rejected": rejected, "tokens": tokens,
            "proposals": proposals}


async def main_async(runs: int) -> list[dict]:
    probe = Work.fresh()
    base = run_tests(probe)
    base_failures = base.failures + base.errors
    start_dups = len(duplicates(probe))
    probe.cleanup()
    print(f"start: {start_dups} duplicated rate literals, "
          f"{base_failures} failing test(s) (the task A bug)\n")
    rows = []
    for i in range(1, runs + 1):
        for arch in ("A baseline", "B planner", "C planner+reviewer"):
            work = Work.fresh()
            t0 = time.perf_counter()
            if arch.startswith("A"):
                extra = await run_a(work)
            else:
                extra = await run_bc(work, with_reviewer=arch.startswith("C"))
            row = {"architecture": arch, "run": i,
                   **score(work, base_failures), **extra,
                   "seconds": round(time.perf_counter() - t0, 1)}
            rows.append(row)
            print(f"{arch:<20} run {i}: duplicates {start_dups} -> "
                  f"{row['duplicates_left']}, tests failing "
                  f"{row['tests_failing']}"
                  f"{' (REGRESSED)' if row['regressed'] else ''}, "
                  f"done={row['done']}, {row['seconds']}s, "
                  f"{row['tokens']} tokens")
            work.cleanup()
    return rows, start_dups, base_failures


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    args = ap.parse_args()
    rows, start, base = asyncio.run(main_async(args.runs))
    write_json("artifacts/week05_task_b.json",
               {"model": "qwen2.5:7b", "temperature": 0.0,
                "start_duplicates": start, "start_failing_tests": base,
                "max_edits_bc": MAX_EDITS, "rows": rows})
    print("\nwritten: artifacts/week05_task_b.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
