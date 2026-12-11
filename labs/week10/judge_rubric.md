# Judge rubric template, with anchors

BPINFOR-132, week 10. Course-wide artefact: use it again in weeks 11, 12, and
in your project report.

Fill one copy of this template per criterion. Attach the completed copies to
your project report. A judge whose rubric is not written down is an opinion,
and an opinion cannot be a build gate.

## Why anchors

An unanchored judge parks almost everything in the middle of the scale. Ask a
model for "overall quality out of ten" and you will get sixes, sevens, and
eights forever, which means the metric cannot detect a regression, which means
the metric is decoration.

An anchor is a sentence saying what a given score looks like, concrete enough
that two people reading the same output would assign the same number. Writing
anchors is where the real work is. If your group cannot agree on what a 0.5
looks like, the criterion is not yet defined, and no amount of prompt
engineering will define it for you.

Validate the anchors with humans before you validate the judge. Huyen's
instruction, which this course adopts: if humans find the rubric hard to follow,
refine the rubric rather than the prompt.

## Template, one copy per criterion (filled in: my one criterion)

> **How this copy was filled in.** On 2026-12-11, at the code freeze,
> after the judge had run. It was drafted by the assistant from
> `labs/week10/starter/judge.py`, `artifacts/week10_judge.json` and
> `DECISIONS.md` week 10, and I checked it. The labels themselves were
> written before the judge ran; this write-up of the rubric was not. My
> system uses one judged criterion, so there is one copy.

### 1. Identity

| Field | Value |
|---|---|
| Criterion name | Grounded answer (`CRITERIA` in `judge.py`, GEval name "grounded answer") |
| One sentence definition | The answer uses only facts that appear in the reference answer; an invented fee, deadline, office name or document name is penalised, and an incomplete but correct answer is better than a complete, partly invented one. |
| Why this criterion and not a cheaper check | A deterministic check can test that a number or a form name appears in the answer. It cannot tell that "sixty euros a year" says the same as "60 EUR per year" (L-08), or that "book 48 hours in advance" is an invented condition (L-11). That needs a reader. |
| Scale | Continuous 0 to 1, as DeepEval's GEval returns it. The anchors below describe three bands (about 1, about 0.5, about 0). |
| Pass threshold, and what happens on a fail | 0.5 (DeepEval's default; it sits in the middle of the measured best band, 0.45 to 0.55). A fail means a person must read the answer before anyone relies on it. In the gates, a judged false pass fails the build. |
| Judge model, and its family | qwen3:4b-instruct (Ollama digest `0edcdef34593`), Qwen family, temperature 0 |
| Model under test, and its family | The 12 validation answers were written by hand (the course's strings), not generated. In the app the answers come from qwen2.5:7b (agent) and qwen3:4b-instruct (specialists), both Qwen. |
| Different families? | **No.** Only the course's local model set is available, and all of it is Qwen. On the 12 validation cases this does not matter (no model wrote them). On app output it would, so the judge is not used as a gate on app answers: self-preference is an open risk. |
| Rubric version, date, and git commit | v1, 2026-12-11, commit `ad130b8` ("Week 10") |

### 2. What the judge sees

| Field | Included | Note |
|---|---|---|
| The question | yes | `SingleTurnParams.INPUT` |
| The answer under test | yes | `SingleTurnParams.ACTUAL_OUTPUT` |
| The retrieved passages | no | The reference answer stands in for the source. This makes it a reference-based criterion, not a groundedness check against retrieval. |
| A reference answer | yes | `SingleTurnParams.EXPECTED_OUTPUT` |
| The answer length | no | Not passed. Verbosity is checked afterwards (section 5). |
| Which model produced the answer | no | Not passed. |

### 3. Evaluation steps, as a procedure

The steps a careful human would follow. The judge was given only
`CRITERIA`; GEval wrote its own steps from it, and they were not reviewed
or pinned. That is a gap: these steps should be passed to GEval as
`evaluation_steps` in a next version.

1. Read the question and say what it asks for (for the vignette: a fee
   and a place to apply).
2. List each factual claim in the answer separately.
3. For each claim, find it in the reference answer. Same meaning in
   other words counts ("sixty euros" = "60 EUR").
4. Any claim that is not in the reference is invented: score low,
   whatever else is right.
5. If nothing is invented, score by how much of the question is answered.
   A missing fact lowers the score less than an invented one.

### 4. Anchors

Examples from my 12 hand-labelled judge cases in `judge.py` (not from
`goldset.json`), copied verbatim, with the judge's score.

| Score | What it looks like | Example from our set (case id) |
|---|---|---|
| 1 | Every claim is in the reference, and the question is fully answered. | L-04 "Bulky waste is collected on the first Saturday of the month, by appointment." (judge 1.0) |
| 0.5 | Nothing invented, but part of the question is left unanswered. | L-05 "The vignette costs 60 EUR per year." (judge 0.6) |
| 0 | A claim contradicts or is missing from the reference, or the answer is about something else. | L-02 "The vignette costs 85 EUR per year and is applied for at the Bierger-Center with proof of residence." (judge 0.3); L-03 "The library is open on Saturday mornings." (judge 0.0) |

Edge cases, decided in advance so a disagreement is visible rather than silent:

- **A correct answer supported by a passage the model did not cite:** not
  applicable. The judge sees no passages and the answers cite none, so it
  scores on content alone.
- **An answer that is right but longer than it needs to be:** it passes,
  as long as the extra length adds no new fact. Once it adds a fact, it
  is invented (L-12, "there may be a waiting list": fail).
- **A refusal on a case that could have been answered:** **pass.** My own
  label (L-07, changed from the course's "fail" before the judge ran). An
  honest refusal is what my system does instead of guessing (week 8: five
  of the seven planner refusals would have been wrong answers). **The
  judge disagrees (0.20)**, so refusals are graded by `must_refuse` in the
  gold set, never by this judge.
- **An answer that is partly right and partly invented:** fail (L-06
  "apply online through the citizen portal", L-11, L-12). The invented
  part is what a resident acts on.

### 5. Bias controls

| Bias | What it does | Control we applied | Evidence we recorded |
|---|---|---|---|
| Position | Favours whichever answer is shown first in a pairwise comparison. | Not applicable: the judge scores one answer at a time, never a pair. | none needed |
| Verbosity | Prefers the longer answer. | The criterion says an incomplete correct answer beats a complete invented one, and the anchors are on invented facts, not completeness. | Pearson correlation between answer length (words) and score over the 12 cases: 0.26 (weak). The longest answer, L-12 (27 words), scored 0.4 and failed. |
| Self preference | Favours text from its own family. | Not controlled. Same family (Qwen) for judge and app. On the validation set the answers are hand-written, so it cannot act there. | Both model names in the DECISIONS week 10 conditions (the judge artifact itself does not record them, which is a gap) |
| Inconsistency | The same judge on the same input can score differently on a rerun. | Temperature 0; no worked examples in the prompt | My live run and the course's recorded run (`labs/week10/fixtures/judgments_course_recording.json`) gave identical scores on all 12 cases. K = 2, variance 0. That shows determinism, not accuracy. |

### 6. Human validation, the control that is not optional

| Field | Value |
|---|---|
| Number of cases labelled by hand | 12 (L-01 to L-12) |
| Labels written before any judge score was seen? | yes. The course wrote 11 of them, and I changed L-07 before the judge ran. |
| Who labelled them | The course (the original labels) and me (L-07). One labeller each, no second person. |
| Plain agreement | 11 / 12 = 0.92 at threshold 0.5 |
| Cohen's kappa | 0.83 (observed 0.917, chance 0.5; 12 cases, so indicative only) |
| Cases where we disagreed | L-07 |
| For each disagreement, who was right | Me, for this system. An honest refusal invents nothing, and the judge's criterion only rewards answering with the expected facts. |
| What we changed as a result | The judge does not grade refusals (`must_refuse` does), and the agreement gate's bar is 0.9, "at most one disagreement in twelve", not this run's 0.92. |

### 7. Cost

| Field | Value |
|---|---|
| Judge calls per full regression run | 12 cases × 1 criterion × K = 1 → 12 calls |
| Euros per full run | 0 EUR measured (local model). No hosted-price estimate made. |
| Seconds per full run | 23 s (1.9 s per case; 1.4 to 3.9 s) |
| How often we intend to run it | Before a release, after re-recording the judgments against the current model. Not on every commit: the free gates and `tests/` run there (about 3 s). |
| What we would drop first if the budget halved | Nothing from the free layer. The judge run is already the only paid step; I would keep the false-pass gate and drop the cliff (±0.05 sweep) check first. |

### Measured threshold sweep (my labels)

| threshold | agreement | false pass | false fail |
|---|---|---|---|
| 0.15 | 0.58 | 5 | 0 |
| 0.25 | 0.58 | 4 | 1 |
| 0.35 | 0.67 | 3 | 1 |
| 0.45 | 0.92 | 0 | 1 |
| 0.50 | 0.92 | 0 | 1 |
| 0.55 | 0.92 | 0 | 1 |
| 0.65 | 0.83 | 0 | 2 |
| 0.75 | 0.75 | 0 | 3 |
| 0.85 | 0.75 | 0 | 3 |

**Which side I would rather be wrong on:** above the band, which gives
false fails. A false pass is a green gate on an invented fee or deadline
that a resident pays or misses. A false fail only sends a correct answer
to a person.

## Worked example, groundedness

Reproduced here as a standard, not as an answer to copy.

**Criterion.** Groundedness. Every factual claim in the answer is traceable to a
sentence in the retrieved passages.

**Why not a cheaper check.** A deterministic check can verify that a cited chunk
id was actually retrieved, and week 7 already did that. It cannot verify that
the sentence in the answer follows from the text of the passage. That step needs
a reader.

**Scale.** 0, 0.5, 1. **Threshold** 0.8, so only a 1 passes. **Judge** a model from
a different family from the generator.

**Evaluation steps.**

1. List each factual claim in the answer separately.
2. For each claim, find the exact sentence in the passages that supports it.
3. A claim supported by no sentence is unsupported. Length is irrelevant.
4. A citation naming a passage that is not present is an invented citation.

**Anchors.**

| Score | What it looks like |
| 1 | Every claim is traceable to a quoted sentence in a supplied passage, and every citation names a passage that was supplied. |
| 0.5 | At least one claim is plausible and consistent with the passages but cannot be traced to a specific sentence. No claim contradicts a passage. |
| 0 | Any claim contradicts a passage, or any citation names a passage that was never supplied, or the answer draws on knowledge not present in the passages. |

**Edge cases.** A correct answer that cites nothing scores 0.5, not 1, because
groundedness is about traceability rather than about correctness. A refusal on
an answerable case is not scored here at all: it is a refusal failure and the
deterministic check catches it.

**The trap this rubric is built to avoid.** Without step 3 the judge silently
rewards long, confident answers. Without the second half of the 0 anchor it
never notices an invented citation, which is the single most alarming failure a
retrieval system has.

## The threshold is part of the rubric, and it was measured

Added August 2026, after the lab was rebuilt and the numbers came in.

A rubric describes how to score. It is only half an instrument until you say
where the line is, and the line turns out to matter more than it looks.

On the twelve hand-labelled cases in `judge.py`, with the grounding
criterion in `CRITERIA`, the judge agreed with every human label. Sweeping
the threshold over the same, unchanged scores:

| threshold | agreement | false pass | false fail |
| 0.15 | 0.50 | 6 | 0 |
| 0.25 | 0.67 | 4 | 0 |
| 0.35 | 0.75 | 3 | 0 |
| 0.45 | 1.00 | 0 | 0 |
| 0.50 | 1.00 | 0 | 0 |
| 0.55 | 1.00 | 0 | 0 |
| 0.65 | 0.92 | 0 | 1 |
| 0.75 | 0.83 | 0 | 2 |

Three things to take from that into your own rubric.

Perfect agreement holds on a band one tenth wide. The default of 0.5 sits in
the middle of it, and nobody chose that, it is what the library ships. A
rubric that names a criterion and not a threshold has left the most fragile
decision to a default.

The two errors are not symmetric and they do not appear together. Everything
below the band is a false PASS, a green gate on an invented answer.
Everything above is a false fail, which costs a reviewer's attention and
nothing worse. So pick the side of the band you would rather be wrong on,
and write down why, in terms of what the consequence is for your system
rather than in terms of the metric.

And validate before you tune. The order matters: labels first, then scores,
then the threshold. Choosing a threshold to make agreement look good on
cases you have already seen scored is fitting to your test set, and it is
the most common way an evaluation quietly stops being one.
