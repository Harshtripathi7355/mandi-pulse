# ADR-004: Entity resolution with blocking, fuzzy scores and a human review band

**Status:** accepted · 2026-12

## Context
The same mandi appears under several spellings ("Sirsa", "SIRSA APMC", "Sirasa"). A false
merge silently mixes two markets' prices (worse than a missed merge, which only splits history).

## Decision
* Normalise names (lowercase, strip punctuation and boilerplate such as APMC / F&V / market yard).
* **Block** on state + district: never compare across districts.
* Score = exact normalised match -> 100, else 0.6 x token_sort_ratio + 0.4 x partial_ratio.
* >= 92 auto-merge; 75-92 goes to `review_queue.csv`; human Y/N decisions in
  `review_decisions.csv` override the score in both directions.
* Union-find builds clusters; ids are kept stable across runs (a cluster inherits its members'
  previous id) so history does not churn.
* Quality is measured, not assumed: `evaluate.py` scores ~200 hand-labelled pairs and reports
  precision / recall / F1 and a threshold sweep.

## Consequences
+ Precision-first: the review band catches transliterations without risking false merges.
− Thresholds are a starting point; they must be re-tuned from the labelled-pair sweep.
− Blocking misses markets whose district changed between records (handled by SCD2 history
  of the canonical market, not by ER).
