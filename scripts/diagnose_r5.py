"""Replay R5 retrieval from the public inputs and report aggregate selection counts.

Each linked passage counts once per question, even if several seeds reach it.
Ambiguous stops count each blocked direction of each seed. No judgments are made.
"""

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from filinglens.r5 import lexical
from filinglens.r5.methods import BUDGET_WORDS, SEED_COUNT, LinkIndex, run_baseline, run_history
from filinglens.r5.run import Prepared, RunError, prepare


@dataclass
class Counts:
    questions: int = 0
    identical_selections: int = 0
    both_empty: int = 0
    questions_with_links_outside_seeds: int = 0
    linked_passages_outside_seeds: int = 0
    outside_seeds_skipped_for_budget: int = 0
    ambiguous_stops: int = 0
    questions_with_ambiguous_stops: int = 0


def diagnose(inputs: Prepared) -> dict[str, Counts]:
    groups = {"single_year_controls": Counts(), "multi_year": Counts()}
    passages = inputs.snapshot.passages
    index = lexical.Bm25Index(passages)
    links = LinkIndex(passages)
    for q in inputs.ready:
        counts = groups["single_year_controls" if len(q.years) == 1 else "multi_year"]
        ranking = lexical.rank(index, q.text, lexical.candidates(passages, q.cik, q.years))
        baseline = run_baseline(ranking)
        history = run_history(ranking, links, q.cik, q.years)
        selected = {p.key for p in history.passages}
        baseline_keys = {p.key for p in baseline.passages}
        counts.questions += 1
        counts.identical_selections += selected == baseline_keys
        counts.both_empty += not selected and not baseline_keys

        # Chain members are offered before the shared ranking fills the remaining budget.
        # A non-seed member can only be selected or rejected for length.
        chains = history.extras["chains"]
        seeds = {r.passage.key for r in ranking[:SEED_COUNT]}
        outside = {
            (q.cik, member["fiscal_year"], member["seq"])
            for chain in chains
            for member in chain["members"]
        } - seeds
        counts.questions_with_links_outside_seeds += bool(outside)
        counts.linked_passages_outside_seeds += len(outside)
        counts.outside_seeds_skipped_for_budget += len(outside - selected)
        stops = sum(
            chain[direction].startswith("ambiguous_group(")
            for chain in chains
            for direction in ("backward_stop", "forward_stop")
        )
        counts.ambiguous_stops += stops
        counts.questions_with_ambiguous_stops += bool(stops)
    return groups


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=Path("docs/briefs/R5-questions.md"))
    parser.add_argument("--snapshot", type=Path, required=True)
    args = parser.parse_args()
    try:
        inputs = prepare(args.questions, args.snapshot)
    except (RunError, ValueError) as exc:
        parser.error(str(exc))
    report = {
        "questions_sha256": inputs.questions_sha256,
        "snapshot_sha256": inputs.snapshot.sha256,
        "budget_words": BUDGET_WORDS,
        "seed_count": SEED_COUNT,
        "held_questions": len(inputs.held),
        **{name: asdict(counts) for name, counts in diagnose(inputs).items()},
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
