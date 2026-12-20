# R3b benchmark thresholds: proposal, awaiting author approval

**Status: proposal, awaiting author approval. Nothing here is decided.** SPEC §9.6
requires repeats, budgets, scoring rules, minimum useful gains and acceptable quality
margins to be predeclared before any result is seen. This note suggests values and the
reasons for them. No run has been performed; no number below is a measurement. Time
estimates are planning assumptions.

The tooling (`fl bench`, [eval/bench/README.md](../../eval/bench/README.md)) reports
paired differences per assistant and task type with a question-level bootstrap. It does
not apply any threshold; the author applies the frozen values.

## 1. Interval and analysis settings

| Setting | Proposed value | Status |
|---|---|---|
| Interval | 95% percentile bootstrap over questions | proposal, awaiting author approval |
| Resamples | 10,000 | proposal, awaiting author approval |
| Seeds | `order_seed`, `blinding.seed`, `bootstrap_seed` chosen and frozen with the manifest | proposal, awaiting author approval |
| Unit of analysis | Question (repeats averaged first) | proposal, awaiting author approval |

Reasoning: questions, not runs, are the independent units; resampling runs would
overstate precision when repeats of one question agree. 10,000 resamples makes the
interval endpoints stable to about two decimals at the sizes below and costs nothing.

## 2. Primary and secondary measures

| Role | Measure | Status |
|---|---|---|
| Primary | Must-see recall (share of must-see changes recovered) | proposal, awaiting author approval |
| Reliability | Unsupported claims per answer; wrong-year answers per answer | proposal, awaiting author approval |
| Guardrail | Citation support rate (citations that resolve and support the claim) | proposal, awaiting author approval |
| Efficiency | End-to-end time including preparation; observable tokens | proposal, awaiting author approval |

Reasoning: SPEC §9.6 names recovery, reliability, time and context as the possible
benefits and citation accuracy and unsupported claims as the regressions that must not
happen. Cost is expected to be zero by constraint, so it is recorded but not used in a
decision. Token counts are often not visible in consumer clients; a criterion on a
metric that is unknown for a run cannot be met by that run, so tokens should be used
only where the client shows them.

## 3. Minimum useful gains (C versus A and C versus B, per assistant)

| Benefit | Proposed minimum useful gain | Status |
|---|---|---|
| Recovery | Mean must-see recall +0.10 or more, and the interval's lower bound above 0 | proposal, awaiting author approval |
| Reliability | Unsupported claims −0.5 or more per answer, or wrong-year answers −0.25 or more per answer, with the interval's upper bound below 0 | proposal, awaiting author approval |
| Time | End-to-end time −20% or more of the control's mean, interval upper bound below 0, at comparable quality (section 4) | proposal, awaiting author approval |
| Context | Observable tokens −30% or more of the control's mean, interval upper bound below 0, at comparable quality | proposal, awaiting author approval |

Reasoning: +0.10 recall is roughly one more important change found per ten, which a
reader would notice; smaller gains are unlikely to justify a full integration over
the simpler B tools. Requiring the interval to exclude zero guards against a gain that
is noise. Time and token gains need to be large because a person's timing varies a lot
between sessions, and a saving that only holds when quality drops does not count.

## 4. Acceptable quality margins (non-inferiority, per assistant)

| Guardrail | Proposed margin | Status |
|---|---|---|
| Citation support rate | C minus control: interval lower bound at or above −0.05 | proposal, awaiting author approval |
| Unsupported claims | C minus control: interval upper bound at or below +0.25 per answer | proposal, awaiting author approval |
| Must-see recall (for a time or context claim) | C minus control: interval lower bound at or above −0.05 | proposal, awaiting author approval |

Reasoning: SPEC §9.6 forbids "a regression in citation accuracy or unsupported
claims". A margin on the interval bound, rather than on the mean, makes the guardrail
fail when the data cannot rule out a meaningful regression.

## 5. Decision mapping (restates SPEC §9.6 with the values above)

Proposal, awaiting author approval:

- Expand the full integration for an assistant if C meets at least one minimum useful
  gain against **both** A and B and passes every margin against both.
- If B meets a gain against A and C adds no gain over B, keep the simpler tools.
- Mixed or too-wide results: narrow the supported use case or gather more evidence.
- Apply per assistant. If C is unavailable for one assistant, report that assistant's
  available contrasts and make no claim about C for it.
- Task-type results are descriptive only (too few questions per type for a decision).

## 6. Repeats, size and workload

| Setting | Proposed value | Status |
|---|---|---|
| Questions | 24 in the scored set, at least 3 per task type (six types from SPEC §9.6) | proposal, awaiting author approval |
| Repeats | 2 per question, condition and assistant | proposal, awaiting author approval |
| Protocol pilot | 3 extra questions, 1 repeat, outside the scored set, to test the procedure only | proposal, awaiting author approval |

Reasoning: assistant answers vary between fresh chats, so one repeat confounds the
condition with chance; two repeats give a within-question average at the lowest cost.
The workload is the binding limit for a solo author: 24 questions × 3 conditions × 2
repeats × 2 assistants = 288 runs. At an assumed 15 minutes per run including entry
(a planning assumption, not a measurement) that is about 72 hours of runs, plus
blinded scoring. If that is too much, the proposed fallback is 1 repeat (144 runs,
about 36 hours) with the limitation stated in the write-up, rather than fewer
questions: question count drives the interval width.

## 7. Budgets (same for every condition within an assistant)

| Budget | Proposed value | Status |
|---|---|---|
| Time per run | 15 minutes, including preparation | proposal, awaiting author approval |
| Tool calls (B and C, shared) | 12 | proposal, awaiting author approval |
| Output | 2,000 tokens or about 1,500 words | proposal, awaiting author approval |
| Context | Set per assistant to the smallest verified window across its conditions; record truncation of filings in A rather than trimming them | proposal, awaiting author approval |

Reasoning: 12 calls allows a search, a few passage lookups and, in C, one comparison
and one or two history lookups per question, without letting C win by making more calls
than B. The time limit should be long enough that A, which must read whole filings, is
not cut off routinely; runs that exceed it are recorded as protocol deviations and
excluded, so the limit should be set after the protocol pilot if pilot runs overrun.

## 8. Open questions for the author

1. Approve, change or reject each value marked above.
2. Who scores: the author alone, or a second reviewer on a subset for agreement?
3. Whether the protocol pilot's timings may adjust the time limit before freezing (it
   uses questions outside the scored set, so it does not see scored results).
