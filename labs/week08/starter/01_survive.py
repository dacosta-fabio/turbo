"""Blocks 1 and 2. Break it, then survive it. TODO 6.

    python 01_survive.py --baseline     # no policy at all, watch it die
    python 01_survive.py                # the full fault matrix, hardened

No model is called anywhere in this file. The tools are offline and the
faults are deterministic, so the whole block runs in about a second and the
same seed gives the same failures every time.

The written answer is at the bottom.
"""

from __future__ import annotations

import argparse

from faults import FAULTS, ContractDrift, FaultPlan
from retry import StepPolicy, call_with_policy

import tools
from graph import validate_fee

from project.trace import TraceRecorder, local_conditions, write_json

NO_POLICY = StepPolicy(attempts=1, base_delay=0.0, jitter=False,
                       on_exhausted="escalate")
HARDENED = StepPolicy(attempts=3, base_delay=0.02, jitter=True,
                      max_elapsed=3.0, on_exhausted="degrade")


def run_one(kind: str, hardened: bool) -> dict:
    """One fault, against search and against fees, with or without policy."""
    policy = HARDENED if hardened else NO_POLICY
    plan = FaultPlan.parse(f"search:{kind}@1.0,fees:{kind}@1.0", seed=42)

    rec = TraceRecorder(
        week=8, case_id=f"{kind}-{'hardened' if hardened else 'baseline'}",
        conditions=local_conditions("none (offline tools)", temperature=0.0,
                                    fault=kind, policy=policy.attempts),
        user_input=f"fault={kind}")

    with rec.step("tool", "search") as span:
        search = call_with_policy(
            tools.search, plan, "parking vignette", policy=policy,
            fallback=tools.keyword_fallback if hardened else None)
        span.ok = search.ok
        span.detail(tries=search.tries, outcome=search.outcome)

    with rec.step("tool", "fees") as span:
        fee = call_with_policy(
            tools.fees, plan, "parking vignette", policy=policy,
            validate=validate_fee if hardened else None)
        span.ok = fee.ok
        span.detail(tries=fee.tries, outcome=fee.outcome)

    # Classify the OUTCOME, not merely whether something came back.
    #
    # "Did it answer" is the obvious metric and it is a trap: it counts a
    # confidently wrong answer as a success, and so it rewards the pipeline
    # with no validation. Ask instead which of four things happened.
    TRUE_FEE = 60.0
    got_fee = fee.value.get("fee_eur") if isinstance(fee.value, dict) else None
    has_passage = bool(search.value)

    if has_passage and got_fee == TRUE_FEE:
        verdict = "correct"          # right answer, from good data
    elif has_passage and got_fee is not None:
        verdict = "WRONG"            # answered, and the number is not right
    elif not has_passage and not got_fee:
        verdict = "failed"           # nothing at all, and it said so
    else:
        verdict = "degraded"         # partial, and it names what is missing

    rec.finish(output=None,
               outcome={"correct": "ok", "WRONG": "error",
                        "degraded": "degraded", "failed": "error"}[verdict],
               fault=kind, hardened=hardened, verdict=verdict)

    return {"fault": kind, "hardened": hardened,
            "search_tries": search.tries, "search_outcome": search.outcome,
            "fees_tries": fee.tries, "fees_outcome": fee.outcome,
            "verdict": verdict}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", action="store_true",
                    help="no retries, no fallback, no validation")
    args = ap.parse_args()
    hardened = not args.baseline

    print(f"{'fault':<14}{'search':>20}{'fees':>20}{'verdict':>12}")
    print("-" * 70)
    rows = []
    for kind in FAULTS:
        row = run_one(kind, hardened)
        rows.append(row)
        print(f"{kind:<14}"
              f"{row['search_outcome'] + ' x' + str(row['search_tries']):>20}"
              f"{row['fees_outcome'] + ' x' + str(row['fees_tries']):>20}"
              f"{row['verdict']:>12}")

    tally = {v: sum(1 for r in rows if r["verdict"] == v)
             for v in ("correct", "WRONG", "degraded", "failed")}
    label = "hardened" if hardened else "BASELINE, no policy"
    print(f"\n  {label}: correct {tally['correct']}, "
          f"WRONG {tally['WRONG']}, degraded {tally['degraded']}, "
          f"failed {tally['failed']}  (out of {len(rows)})")
    print("  The number that matters is WRONG: an answer that is confidently")
    print("  incorrect is worse than one that admits it is incomplete.")
    write_json(f"artifacts/week08_faults_"
               f"{'hardened' if hardened else 'baseline'}.json",
               {"rows": rows})
    return 0


# --------------------------------------------------------------------------
# TODO 6, my answer (offline tools, seed 42, every fault at rate 1.0,
# run 2026-12-11)
# --------------------------------------------------------------------------
#
#   baseline (no policy):  correct 1, WRONG 0, degraded 2, failed 5
#   hardened:              correct 2, WRONG 0, degraded 5, failed 1
#
# What died with no policy: timeout, rate_limit, server_error and flaky all
# escalated after one call on both tools, and empty returned nothing. Five
# outright failures. Two baseline rows look better than they are: under
# `malformed` the search "passage" was the string "<html>502 Bad
# Gateway</html>", which the baseline counts as having a passage, and under
# `drift` the renamed field made the fee simply vanish, so the run reads as
# degraded only because the scorer looks for fee_eur.
#
# What hardening bought: not more correct answers (one more, the flaky
# fault, recovered on its second try). It turned four failures into degraded
# answers that say what is missing: search fell back to the cached copy
# after three tries, and fees, which has no fallback, degraded after three.
# Drift was tried once, never retried, because ContractDrift is not
# retryable: the call succeeded. The one failure left is `empty`: both tools
# answered successfully with nothing, and my gather treats that as "not
# covered", not as an error, so nothing was retried or invented.
#
# Why WRONG is 0 even in the baseline: in this harness every fault either
# raises or removes the fee; none returns a plausible wrong number. The
# column that would catch a validator-less pipeline is the one a fault like
# "fee_eur: 6.0" would fill, and this matrix has no such fault. So 0 here
# says the matrix cannot produce a confident wrong fee, not that the
# validation was tested against one.


if __name__ == "__main__":
    raise SystemExit(main())
