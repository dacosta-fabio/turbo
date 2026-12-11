"""Homework: one photographed document through the same sweep.

    python labs/week09/starter/04_own_photo.py

The document is `images/OWN-001.jpg`: a phone photo of a restaurant
receipt (Cajun Corner, Oklahoma City), taken at an angle, low resolution,
with a shadow across the paper. It is not my own photograph: I took it from
an image search, so it is not in the repository; `--rescore` works
without it, from the readings saved in artifacts/week09_own_photo.json. It is internally consistent: the eight items sum to the
subtotal 80.92, and 80.92 + tax 7.06 = 87.98, the printed total.

The receipt has no net/VAT/total in the invoice sense, so the mapping is:
net_amount = Subtotal, vat_amount = Tax, total_amount = Total. The truth
is what is printed. Two questions: does the model read the page, and does
the arithmetic check stay silent on a receipt that does add up?

The supplier-specific checks (EUR, INV-...-LU, 17% VAT) will fire on any
US receipt, so the outcome is scored on the amounts and on the arithmetic
check alone.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))

from checks import GROUPS, run_checks          # noqa: E402
from perturb import SWEEP                       # noqa: E402
from vision import read_group                   # noqa: E402

from project.trace import write_json            # noqa: E402

IMAGE = HERE.parent / "images" / "OWN-001.jpg"
PRINTED = {"net_amount": 80.92, "vat_amount": 7.06, "total_amount": 87.98}


def dollars(fields: dict) -> dict:
    """The lab's parser expects euro amounts ("1,498.54 EUR") and returns
    None for "$80.92", which would score every reading as a refusal. Strip
    the dollar sign before the checks see the amounts."""
    out = dict(fields)
    for k in ("net_amount", "vat_amount", "total_amount"):
        if isinstance(out.get(k), str):
            out[k] = re.sub(r"[$\s]", "", out[k]) or None
    return out


def score(variant: str, fields: dict, failures: list, seconds: float) -> dict:
    report = run_checks(dollars(fields))
    got = {"net_amount": report.parsed["net"],
           "vat_amount": report.parsed["vat"],
           "total_amount": report.parsed["total"]}
    if any(v is None for v in got.values()):
        amounts = "refused"
    elif all(abs(got[k] - PRINTED[k]) < 0.01 for k in PRINTED):
        amounts = "as printed"
    else:
        amounts = "MISREAD"
    arith = next((f for f in report.fired
                  if f.startswith(("arithmetic", "missing"))), None)
    # The outcome, on amounts and the arithmetic check only (the other
    # checks are this supplier's formats and fire on any US receipt).
    outcome = {("as printed", False): "correct",
               ("as printed", True): "false_alarm",
               ("MISREAD", True): "caught",
               ("MISREAD", False): "WRONG",
               ("refused", True): "refused",
               ("refused", False): "refused"}[(amounts, bool(arith))]
    fmt = lambda v: "-" if v is None else f"{v:.2f}"          # noqa: E731
    print(f"{variant:<20}{fmt(got['net_amount']):>9}"
          f"{fmt(got['vat_amount']):>9}{fmt(got['total_amount']):>9}  "
          f"{amounts:<11}{'fired' if arith else 'silent':<11}{outcome}")
    return {"variant": variant, "fields": fields, "amounts": amounts,
            "arithmetic_fired": bool(arith), "outcome": outcome,
            "fired": report.fired, "read_failures": failures,
            "seconds": seconds}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rescore", action="store_true",
                    help="score the saved readings again, no model calls")
    args = ap.parse_args()
    out = HERE.parents[2] / "artifacts" / "week09_own_photo.json"
    print(f"{'variant':<20}{'net':>9}{'vat':>9}{'total':>9}  "
          f"{'amounts':<11}{'arithmetic':<11}outcome")
    print("-" * 82)
    rows = []
    if args.rescore:
        for r in json.loads(out.read_text())["rows"]:
            rows.append(score(r["variant"], r["fields"], r["read_failures"],
                              r["seconds"]))
    else:
        for variant in SWEEP:
            fields, seconds, failures = {}, 0.0, []
            for group, group_fields in GROUPS.items():
                res = read_group(IMAGE, group, group_fields, variant=variant)
                seconds += res.elapsed_s
                if res.ok:
                    fields.update(res.fields)
                else:
                    failures.append(f"{group}: {res.failure}")
                    fields.update({f: None for f in group_fields})
            rows.append(score(variant, fields, failures, round(seconds, 1)))
    write_json("artifacts/week09_own_photo.json",
               {"document": "OWN-001.jpg", "printed": PRINTED, "rows": rows})
    print("\nwritten: artifacts/week09_own_photo.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
