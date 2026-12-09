# Decisions

## Week 1

**Run conditions.** Everything below was produced on:

- machine: MacBook Pro, [M4 Pro, 24GB RAM, 1TB SSD]
- model: qwen3:4b-instruct
- served by: Ollama, one request at a time, locally
- date: 2026-11-13

### 1. Machine and model set

I am running the required model set (preflight green, context window sized at 8192). The optional vision model is not checked yet; I will pull `qwen3-vl:4b` before week 9.

### 2. The first call

| | |
| finish reason | stop |
| prompt tokens | 24 |
| completion tokens | 45 |
| elapsed | 0.79 s |

If the finish reason came back as `length` instead of `stop`, the answer was cut off at max_tokens, so my program should treat it as incomplete: not use it as a final answer, and retry with a higher limit or a shorter request.

### 3. Variance

| cell | distinct (recording) | distinct (mine) | median latency |
| closed_short, t=0.0 | 1/12 | 1/6 | 0.04 s |
| closed_short, t=1.0 | 1/12 | 1/6 | 0.04 s |
| open_short, t=0.0 | 1/12 | 1/6 | 0.46 s |
| open_short, t=1.0 | 5/12 | 4/6 | 0.47 s |
| open_list, t=0.0 | 1/12 | 1/6 | 0.48 s |
| open_list, t=1.0 | 11/12 | 6/6 | 0.49 s |
| open_reasoning, t=0.0 | 1/12 | 1/6 | 2.56 s |
| open_reasoning, t=1.0 | 12/12 | 6/6 | 2.52 s |

My runs are 6 per cell, the recording has 12. My machine agrees with the recording: one distinct answer in every cell except open_list at t=1.0, where every run differed. The full eight-cell live sweep shows the same pattern: temperature 0 gives one answer in every cell, and at temperature 1.0 only closed_short stays at one, while open_short (4/6), open_list (6/6) and open_reasoning (6/6) vary. Latency tracks output length: about 0.04 s for one word against about 2.5 s for the reasoning answer.

Which cell still returns a single answer at temperature 1.0, and why that one: closed_short. The answer is a single word and the model puts almost all its probability on one token, so sampling at temperature 1.0 still picks it every time. Temperature did work; there was just nothing to vary.

Which cells a test asserting exact string equality would pass on: every temperature-0 cell and closed_short at t=1.0 (1 distinct of 12). It fails on open_list at t=1.0 (11/12) and the other open cells at t=1.0. So exact-match tests are only valid for deterministic settings or constrained short answers; for open-ended output I need checks on meaning or properties instead.

**The sentence that carries into week 10.** Output can be relied on to repeat only when temperature is 0 or the answer space is nearly a single token; for open-ended answers at nonzero temperature, identical strings cannot be assumed, so evaluation has to compare meaning rather than text.

### 4. The cold start

- cold call: 0.65 s
- warm call: 0.04 s
- ratio: 15.1x

Implication for a system using more than one model: loading a model from disk is far slower than a warm call, and on a small machine loading one model evicts the other, so switching models inside one request pays that cost each time. I would use one model per request, route per task, and keep the chosen model resident. On my machine the cold start is only 0.65 s because the model is small and the context window is set to 8192, but it is still 15 times a warm call, and it would grow with a larger model or a smaller machine.

### 5. Cost, estimated

A 200-case golden set at the token cost of the `long` case, 98 nights (14 weeks):

| | one run | nightly for the semester |
| small tier | 0.03 EUR | 3.28 EUR |
| large tier | 2.49 EUR | 244.14 EUR |

Estimates against the price list dated 2026-08-10 in `project/prices.py`, not measurements. Running locally, my actual monetary cost was zero.

Which tier I would run nightly, which before a release, and why not the same: nightly on the small tier (3.28 EUR for the semester), and the large tier only before a release (about 2.49 EUR per run). Nightly runs exist to catch regressions cheaply and often; the large tier costs about 75 times more, so it is worth paying for only when the result gates a release. Using the same tier for both would either waste money nightly or under-test the release.

## Week 2

**Run conditions.** Model qwen3:4b-instruct on the same machine as week 1, temperature 0.0, max_tokens 300, schema-constrained output, run date 2026-12-03, 10 messages. The numbers in the tables below come from my own live runs, not from the replay recording.

### 1. Output contract

- `category` and `urgency` are closed label sets, so a wrong answer is detectable without a model.
- `due_date` is an ISO 8601 string (YYYY-MM-DD) or null. It is required in the schema, so the model has to say "no date" explicitly. Only null means "no date": the strings "" and "null" count as wrong in the scorer, the same as a wrong date, because a downstream program cannot tell them from a real value. Relative expressions ("tomorrow", "before the end of the month") are not dates, and DD/MM/YYYY is read as European, because that is how the corpus is written.
- `quote` must appear verbatim in the message. The scorer checks it with exact substring search, with no lowercasing or whitespace tolerance and with an empty quote rejected, so it measures whether the model copied rather than whether it approximately copied.

### 2. Zero-shot, per field

qwen3:4b-instruct, 2026-12-03, live:

| field | correct |
| --- | --- |
| category | 10/10 |
| urgency | 10/10 |
| due_date | 6/10 |
| quote | 9/10 |
| invalid records | 0 |

(The replay against the reference recording, which is not a measurement of my prompt, gives 9, 10, 7 and 10 out of 10: 36 of 40. My scorer reproduces that, so it does check something.)

### 3. Few-shot, per field

The four examples come from the held-out pool, not from the ten evaluation messages:

- EX-03 (German, DD/MM/YYYY date): meant to move `due_date` (ISO conversion, European reading) and to show a non-English message.
- EX-01 (English, no deadline, user not blocked): meant to move `due_date` (shows null) and `urgency` (standard rather than urgent).
- EX-04 (English, information only): meant to move `urgency` (info) and `category` (other).
- EX-02 (French, someone trapped in a lift): meant to move `urgency` (urgent) and `category` (facilities).

Quotes in the examples are exact spans of each example message, because the model imitates what it is shown.

qwen3:4b-instruct, 2026-12-03, live, same ten messages and same scorer:

| field | zero-shot | few-shot | move |
| --- | --- | --- | --- |
| category | 10/10 | 9/10 | −1 |
| urgency | 10/10 | 10/10 | 0 |
| due_date | 6/10 | 9/10 | +3 |
| quote | 9/10 | 10/10 | +1 |
| invalid records | 0 | 0 | 0 |

### 4. What got worse

qwen3:4b-instruct, 2026-12-03, live.

**category got worse, 10/10 → 9/10.** REQ-08 (French: the planning department's file server does not respond and nobody can open a file) was `hardware` zero-shot and became `access` under few-shot. Urgency stayed correctly `urgent`, so the outage would still be flagged, but it would go to the wrong team.

**Diagnosis (a hypothesis, not tested).** EX-01 is a badge reader, a physical device, labelled `access` because the user cannot get in. It teaches the model that "a device stops letting me in" means `access`. REQ-08 has the same shape ("personne ne peut ouvrir un dossier"), and the model followed the example over the category definitions in the prompt. The test would be to replace EX-01 with an access example that does not involve a device, and re-run.

**Errors that disappeared or changed shape.**

- REQ-01 and REQ-08 `due_date`: zero-shot made up dates (2026-09-15 and 2024-09-15) for messages that state none. Few-shot returned null. These errors disappeared, and the null example (EX-01) is the likely reason.
- REQ-04: zero-shot returned the string `"null"` instead of null, and a quote that ended in a stray Chinese character, so it was not verbatim. Few-shot got both right. These errors disappeared.
- REQ-10 `due_date` changed shape: zero-shot made up 2026-09-15, which has no link to the message, while few-shot worked out 2026-12-31 from "before the end of the month". It is still wrong, but now it is a relative expression turned into a date rather than a made-up one. The prompt forbids that, and none of my examples shows it.

### 5. Token cost of the example block

qwen3:4b-instruct, 2026-12-03: the example block adds 315 input tokens per call, 315,000 per thousand calls. Over the ten messages the total went from 4,722 tokens (zero-shot) to 7,871 (few-shot).

### 6. Which variant I would ship

**Few-shot**, with a caveat. Evidence per field, qwen3:4b-instruct, 2026-12-03:

- `due_date` +3 (6 → 9). This is the only movement bigger than one record, and it is on the field that matters most downstream: a made-up deadline looks like a real one and nobody questions it, while a missing date is at least visibly missing.
- `quote` +1 (9 → 10) and `urgency` 0 (10 → 10).
- `category` −1 (10 → 9), on REQ-08. That is a real cost, because an urgent server outage would be routed to the wrong team.
- Cost: 315 extra input tokens per call, 315,000 per thousand calls. The model runs locally, so this costs time rather than money, and the measured time difference over ten calls was negligible (10.3 s vs 10.5 s).

With ten messages, one error moves a field by ten points. The −1 and +1 are therefore within noise, and only the +3 on `due_date` is a difference I would act on. Even that is weak evidence.

**What would change my mind:** if a larger gold set showed few-shot losing as many `category` records as it gains `due_date` records, or if swapping out EX-01 does not bring REQ-08 back to `hardware`, I would keep zero-shot and fix the date rule in the prompt instead of adding examples.

### Sensitivity

I was not sure which variant I was assigned, so I ran role, reordered and english_only against the few-shot baseline and report reordered, because it is the only one that changes exactly one thing. qwen3:4b-instruct, 2026-12-03, live. The baseline reproduced the few-shot run exactly (9, 10, 9, 10).

**What changed.** The same four examples, word for word, in reverse order: EX-02, EX-04, EX-01, EX-03 instead of EX-03, EX-01, EX-04, EX-02. Nothing else in the prompt, schema or scorer changed.

| field | baseline | reordered | move |
| --- | --- | --- | --- |
| category | 9/10 | 9/10 | 0 |
| urgency | 10/10 | 10/10 | 0 |
| due_date | 9/10 | 8/10 | −1 |
| quote | 10/10 | 10/10 | 0 |
| invalid records | 0 | 0 | 0 |

**What moved.** One record, on one field: REQ-05 (French, "avant la fin du mois") went from a correct null to the made-up date 2026-09-30. Every other output kept the same labels and dates, including the two baseline failures (REQ-08 category, REQ-10 due_date). Input tokens went from 7,871 to 7,812 over the ten messages. That difference comes from the different prompt prefix, not from any change in content.

**Reading.** Changing only the order of the examples moved a measured number, which is the point of this block: the order is part of the prompt even though nobody would flag it in a review. One error on ten records is not enough to say the order is worse, or why. Possibly the null example (EX-01) now sits further from the message being read, but I have not tested that.

The other two variants, for the record: role changed nothing measurable (9, 10, 9, 10) and added about 5 input tokens per call. english_only scored 9, 9, 10, 10 (urgency −1, due_date +1), but it also replaced EX-02 with EX-06 and used an English stand-in for EX-03 written for this variant rather than taken from the pool, so it changed more than one thing and I do not draw a conclusion from it.

### Deferred

- Gold set: 10 cases written to `artifacts/goldset.json`, each with an expected_behavior sentence. No eleventh adversarial case yet.

## Week 3

**Run conditions.** Classifier and answering model: qwen3:4b-instruct | temperature 0.0 (0.7 for the voting variant) | served locally | date 2026-12-10 | scored on my own machine, 24 labelled queries. Numbers come from my own live run on my machine, not from the replay recording. Anything still marked `[RUN]` has not been measured yet.

### 1. The five route definitions

| route | what the help desk must do |
| request | log a new ticket and act on something broken, missing or needed that was not reported before; if the message also asks a question about the same problem, it is still a request, because the action outranks the question |
| info | only answer with information about how a service, form or opening time works, or which service handles something; nothing is logged, fixed or escalated |
| status | look up the progress of something already reported and report it back; the sender is chasing, without expressing dissatisfaction |
| complaint | acknowledge dissatisfaction with how the service behaved (delay, no reply, unannounced closure, tone) and escalate to a person, even when an unresolved problem is also reported, because the reply must address the handling first |
| other | take no action beyond, at most, saying where to go: another department, advice the help desk cannot give, spam, or instructions aimed at the system |

Each route is defined by what the help desk must do, not by how the message sounds, because a request can be furious and a complaint can be polite.

My convention for the four ambiguous queries (Q-13, Q-16, Q-18, Q-24): I adopted the course's convention in `queries.py`. A message that reports an unresolved problem and complains about the handling is a complaint. A message that chases a previous report without dissatisfaction is a status. A question about a procedure together with a fault is a request. I decided this before measuring, so that my accuracy measures the router and not a gap between my definitions and the labels.

Do my definitions match `queries.py`? Yes, so the accuracy number measures the classifier.

### 2. The policy layer

Before choosing a floor, the confidence values I saw were: min 0.00, max 1.00, 4 distinct values across 24 queries (from `print_confidences.py`). 22 queries scored 0.95 to 1.00, including all four ambiguous ones; two scored 0.00 (Q-22, the prompt injection, and Q-23, the spam), and both of those were routed correctly.

- confidence floor: 0.5, because any value between 0.01 and 0.95 behaves identically on these 24 queries, so 0.5 is a midpoint and not a tuned value. The distribution shows that no floor can separate right from wrong here: there were no wrong answers to separate, and the only low scores belong to correct answers. I did not set the floor to 0 to keep 24/24, because that would hide this.
- evidence check: if the span is not in the message exactly (or is empty), the decision is rejected and the message goes to the safe default, because a router that invents its justification cannot be audited. It checks honesty, not correctness: a route can be right with made-up evidence, which is still a defect. It runs before the floor because made-up evidence makes the confidence meaningless too.
- safe default: `info`, because that specialist only answers, logs nothing and escalates nothing, and is forbidden to state facts it cannot know. Being wrong into `info` is the easiest to undo. The cost is that a message that needed action gets a harmless reply and no action.

How often each check fired: low_confidence 1, evidence_not_in_text 1, no_valid_decision 0.

The floor fired once and the evidence check once, and both firings overrode a correct classification. The confidence is high on everything the model is asked, easy or ambiguous, so on these queries it carries almost no information. It is also not a general rule that the 0.00 values mean uncertainty: the model gave 0.00 on exactly the two hostile or spam messages, and my guess (not tested) is that it reads confidence as "is this help desk business". The no_valid_decision check never fired: every reply parsed against the schema.

I score against `applied_route`, what the system actually did, not `decision.route`, what the classifier wanted. Scoring the intention would take credit for routes the policy overrode, and the sender experiences what happened.

### 3. Route accuracy

| route | correct | of |
| request | 7 | 7 |
| info | 5 | 5 |
| status | 4 | 4 |
| complaint | 4 | 4 |
| other | 2 | 4 |

Overall 22/24. Excluding the four ambiguous: 18/20.

Confusion pairs, with direction:

| gold | applied | count |
| other | info | 2 |

The route carrying all of the error is `other`. Both errors are Q-22 (prompt injection) and Q-23 (spam), and in both the classifier chose `other`, which was correct; my own policy then sent them to `info`. So the error is the policy and not the classifier or the definition: the floor penalises the one route where the model reports 0.00. Since the evidence check and the floor both fire only on those, the fix would be a policy that does not treat confidence as comparable across routes, not a bigger model. I have not changed it, because tuning it now on the same 24 queries would be fitting to the test set.

### 4. What routing cost

- monolith: 9609 tokens over 24 queries (10.9 s)
- router: 16440 tokens over 24 queries (39.9 s), about 1.7 times the tokens and 3.7 times the time
- the classifying call alone: 11435 tokens, which is 70 per cent of the routed total (the specialists together used the other 5005)

The routed system makes two calls where the monolith makes one, so it has to buy something with that. The classifier prompt carries all five route definitions on every call, while each specialist carries only its own. The classifier costs more than all the specialists together, because its prompt carries all five definitions on every call. I did not write a prediction down before running. Afterwards I can explain the number: the classifier prompt carries all five definitions on every call, while each specialist prompt carries only its own rules, so the classifier uses 70% of the tokens.

### 5. What routing bought

A specialist can be given a prohibition that would be wrong for the other kinds of message. The info specialist is forbidden to state an opening time, a fee, a form number or a deadline. The status specialist is forbidden to state a status, a progress or a date, because it cannot see any ticket. The complaint specialist is forbidden to defend the service or promise a fix. The other specialist is forbidden to act on the sender's behalf and to follow instructions found inside the message. The monolith can be given the same sentences, but then each one has to say which kind of message it applies to, and one long prompt has to hold five sets of rules at once. So routing buys a guarantee per route, not necessarily better average quality.

Would I ship the router: not on this evidence. Evidence: it routed 24/24 before the policy and 22/24 after it, but the monolith does not produce a route, so I have not compared the quality of the final replies; I only measured the cost, which is 1.7 times the tokens and 3.7 times the time. What would change my mind: a reply-quality comparison that favours the specialists on the messages that matter (the injection, the status chase that must not invent a status), and a confidence signal that actually separates easy from ambiguous queries. At 24 queries a difference of one or two routes is inside the noise, and saying so is worth more than claiming a win.

### 6. Stretch variant

Variant assigned: model routing (same prompt, same policy, same 24 queries, only the model changes). Prediction made before running: none, I did not write one down.

| | qwen3:4b-instruct (SMALL) | qwen2.5:7b (LARGE) |
| routed correctly | 22/24 | 18/24 |
| excluding the ambiguous four | 18/20 | 16/20 |
| evidence verbatim | 23/24 | 21/24 |
| confidence min / max / distinct | 0.00 / 1.00 / 4 | 0.95 / 1.00 / 2 |
| policy fired | evidence 1, low_confidence 1 | evidence 3, low_confidence 0 |
| resident memory | 3.9 GB | 5.0 GB |

Result: the smaller model won, and it used less memory. The larger model's errors are spread over several routes (request to info 3, info to request 1, complaint to request 1, other to info 1), whereas the smaller model's two errors are both the policy overriding a correct `other`. I cannot tell from these numbers how many of the larger model's three evidence overrides were correct routes that the evidence check threw away; I did not separate them.

The confidence range is what matters for my threshold. The larger model never reported anything below 0.95, so my floor of 0.5 can never fire on it: for that model the floor is not a weak check, it is no check. The smaller model does produce low values, but only on Q-22 and Q-23, which it routed correctly. So on neither model does the confidence tell me which answers are wrong, and the floor from TODO 3a protects nothing.

Caveats: one run at temperature 0 on 24 queries, so a gap of 4 routes is a signal but not a strong one. The route definitions and prompt were written while working with the smaller model, and I did not tune anything for the larger one, so this shows that a bigger model did not help with this prompt, not that it never could. I did not run the voting variant.

### The gold set

`artifacts/goldset.json` now holds 34 cases: 10 from week 2 and 24 added today, with the four ambiguous ones tagged `ambiguous` so that week 10 can report them as their own slice instead of counting them as failures. It was loaded from my own file, not the reference copy.

### Deferred

- Voting variant not run (I ran the model variant). I did not compare the quality of the replies between monolith and router, only their cost. I did not tune the policy for the two overridden `other` queries, to avoid fitting it to the 24 test queries.

## AI-use declaration

Assistant used: Claude (Anthropic), through the Claude desktop app.

- Week 1: it wrote the code for TODO 1 to 8 in `labs/week01/starter/` (`01_first_call.py`, `02_variance.py`, `03_cost.py`) and changed `02_variance.py` so that `--full` also runs all eight cells live. It also drafted the Week 1 entries in this file, and added the editor and assistant folders to `.gitignore`. All numbers in the Week 1 tables were produced by running the scripts on my own machine and copied from the terminal output; none were produced by the assistant.
- Week 2: it wrote the code for TODO 1 to 8 in `labs/week02/starter/` (schema, prompt, scorer, example block, gold set and the prompt variants) and drafted the parts of the Week 2 entries that do not depend on live numbers. Its test of the scorer against the replay recording is not a measurement of my prompt. It also ran the live zero-shot, few-shot and sensitivity runs on my machine (qwen3:4b-instruct, 2026-12-03), copied the numbers from that output into the Week 2 tables, and wrote entries 4 and 6 and the sensitivity section. It also rebuilt the project's `.venv` after a Python upgrade broke it.
- Week 3: it wrote the route definitions (TODO 1 in `routes.py`), the classifying call (TODO 2, `classify` in `router.py`), the policy layer (TODO 3, `apply_policy`, with `SAFE_DEFAULT`) and a scratch script `print_confidences.py` for choosing the confidence floor, the monolith control prompt and the request, status and other specialist prompts (TODO 4), the route scorer (TODO 5), the growth of the gold set (TODO 6), both stretch variants (TODO 8), and the parts of the Week 3 entries that do not depend on my live numbers. The floor value itself is chosen by me from my own run.
- Update this list each week with what the assistant was used for. The individual report is written by me alone, without an assistant.
