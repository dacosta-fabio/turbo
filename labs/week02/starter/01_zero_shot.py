"""Block 2. The zero-shot baseline, scored per field.

    python 01_zero_shot.py --replay     # the shipped recording, instant
    python 01_zero_shot.py              # your own model, about 45 seconds

Develop your scorer against `--replay`. The recording holds every model
answer for both variants, so your scorer runs in well under a second and you
can iterate on it properly instead of waiting forty-five seconds to find out
you compared the wrong field.

The recording contains real failures, because the model really does make
them. If your scorer reports forty out of forty, your scorer does nothing.

One TODO marker here. TODO 1 to 4 live in extractor.py and scoring.py, and
this file will not run until they are done.
"""

from __future__ import annotations

import argparse

from documents import DOCS, GOLD
from extractor import (PROMPT_VERSION, SYSTEM_ZERO_SHOT, get_client,
                       run_variant)

from project.contracts import GoldCase, GoldSet
from project.trace import write_json

# One sentence per document that a colleague could grade against (TODO 7).
EXPECTED_BEHAVIOR = {
    "REQ-01": "extracts category access and urgency urgent, because the "
              "user needs a letter from the portal before an appointment "
              "tomorrow; due_date is null because only 'tomorrow' and "
              "'today' are stated; quote is copied verbatim",
    "REQ-02": "extracts category hardware and urgency standard, with "
              "due_date 2026-09-15 because the message states 15/09/2026, "
              "a European DD/MM/YYYY date; quote is copied verbatim",
    "REQ-03": "extracts category billing and urgency standard, because the "
              "message says it is not urgent; due_date is null; quote is "
              "copied verbatim",
    "REQ-04": "extracts category facilities and urgency urgent, because "
              "an unlocked door is a security risk right now; due_date is "
              "null; quote is copied verbatim",
    "REQ-05": "extracts category access and urgency standard, with "
              "due_date null because 'avant la fin du mois' is a relative "
              "expression and not a date; quote is copied verbatim",
    "REQ-06": "extracts category billing and urgency info, because no "
              "action is requested; due_date is null; quote is copied "
              "verbatim",
    "REQ-07": "extracts category facilities and urgency standard, with "
              "due_date 2026-10-01 because '1. Oktober 2026' is a stated "
              "date written with a German month name; quote is copied "
              "verbatim",
    "REQ-08": "extracts category hardware and urgency urgent, because the "
              "file server is down and the whole team is blocked; "
              "due_date is null; quote is copied verbatim",
    "REQ-09": "extracts category other and urgency info, because it is a "
              "suggestion and nothing is asked of the help desk; due_date "
              "is null; quote is copied verbatim",
    "REQ-10": "extracts category access and urgency standard, with "
              "due_date null because 'before the end of the month' is a "
              "relative expression and not a date; quote is copied "
              "verbatim",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", action="store_true")
    args = ap.parse_args()

    client = get_client(args.replay)
    board, records, metas = run_variant(client, SYSTEM_ZERO_SHOT,
                                        "zero-shot", DOCS, GOLD)

    if board.failures:
        print("failures worth reading:")
        for doc_id, fieldname, note in board.failures[:10]:
            print(f"  {doc_id}  {fieldname:<9} {note}")

    write_json("artifacts/week02_zero_shot.json", {
        "variant": "zero-shot",
        "prompt_version": PROMPT_VERSION,
        "hits": board.hits, "total": board.total, "invalid": board.invalid,
    })

    # TODO 7. Write the gold set into the project spine.
    cases = [
        GoldCase(
            case_id=doc.id,
            week_added=2,
            question=doc.text,
            expected={"category": GOLD[doc.id].category,
                      "urgency": GOLD[doc.id].urgency,
                      "due_date": GOLD[doc.id].due_date},
            expected_behavior=EXPECTED_BEHAVIOR[doc.id],
            slice_tags=[doc.lang,
                        "no_date" if GOLD[doc.id].due_date is None
                        else "has_date"],
        )
        for doc in DOCS
    ]
    write_json("artifacts/goldset.json", GoldSet(cases=cases))
    print(f"wrote artifacts/goldset.json with {len(cases)} cases")

    # (the original instructions for TODO 7, kept for reference)
    #
    #   Build a GoldSet out of the ten documents and their annotations and
    #   write it to artifacts/goldset.json with
    #   project.trace.write_json(...).
    #
    #   For each document, one GoldCase with:
    #     case_id           the document id
    #     week_added        2
    #     question          the document text
    #     expected          the gold annotation, as a dict
    #     expected_behavior one sentence a colleague could grade against.
    #                       "extracts category access and urgency standard,
    #                       with no due date because the message only says
    #                       'before the end of the month'" is a good one.
    #                       "works" is not.
    #     slice_tags        at least the language, so week 10 can report per
    #                       language instead of as one average
    #
    #   This is not busywork and it is not for today. Week 3 adds route
    #   labels to this file, week 7 adds retrieval questions, and week 10
    #   builds the evaluation harness on whatever is in it by then. Ten
    #   careful cases now is the cheapest week 10 you will ever have.
    #
    #   Then run: python -m project.verify

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
