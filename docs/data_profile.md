# Data profile

> **Status: pending real data.** This file is filled from the first real snapshots
> (`notebooks/00_data_profiling.ipynb`). Nothing below is a measurement yet; numbers will only be
> written here once they come from the captured data.

## Phase 0 checklist
- [ ] API live; envelope fields (`total`, `count`, `records`, `field`, ...) – the capture manifest
      records `api_meta` and `fields` for every run
- [ ] Does the API serve only the latest date, or a window? (`rows_per_arrival_date` in each manifest)
- [ ] Rate limits / page size behaviour
- [ ] Records per day, distinct states / markets / commodities
- [ ] Null % and distinct values per column
- [ ] `arrival_date` format
- [ ] Market spelling variants
- [ ] How often `min <= modal <= max` is violated
- [ ] Price distribution per commodity (outliers)
- [ ] Historical resource ("Variety-wise Daily Market Prices Data of Commodity"): resource id,
      date filter support, coverage
- [ ] Terms of use (Government Open Data License – India) and attribution text

## Findings
_To be written from real data._
