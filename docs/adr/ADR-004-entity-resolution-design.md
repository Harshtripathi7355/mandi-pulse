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
− Blocking misses markets whose district changed between records. The original plan was to
  leave this to the SCD2 history of the canonical market, but that cannot work: the district is
  part of the canonical id, so a renamed district produced a second id and the SCD2 row never
  changed. See the amendment below.

## Amendment (2026-12-16): renamed and split districts

**Context.** On the full 2024–2026 history, 351 market names appeared under two districts of
the same state (Belgaum / Belagavi, Ahmednagar / Ahilyanagar, Raigarh / Sarangarh Bilaigarh ...),
splitting each market's price series at the change.

**Decision.** After the within-district pass, an exact-match pass runs across districts of one
state (`district_merges` in `match_markets.py`):
* two districts are *linked* only if they share at least 2 market names that match exactly after
  normalisation, so one common town name in two unrelated districts never links them;
* between linked districts, only exact matches with the same yard type and numbering are merged
  (method `district_merge`); fuzzy matches across districts are never merged;
* a human `N` decision with `district` written as `<district a>|<district b>` vetoes a pair;
* `dim_market.district_name` is the most recently seen district, so the SCD2 snapshot now
  records the rename as a change of attribute on one market, as originally intended.

**Consequences.**
+ 327 markets keep one continuous history; canonical markets fell from 4,095 to 3,785.
+ Also absorbs source errors where a market is filed under the wrong district.
− Two genuinely different markets with the same name in two districts that also share another
  name would be merged; no such case was found when every linked district pair was checked.
