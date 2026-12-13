# Data profile

All numbers below are measured from real captures; the date of each measurement is given.
Sections still marked _pending_ have not been measured yet.

## Phase 0 checklist
- [x] API live; envelope fields recorded in every capture manifest (`api_meta`, `fields`)
- [x] Does the API serve only the latest date, or a window? **Only the current day** (below)
- [x] Page size behaviour: 1,000 records per page, `total` is reliable
- [x] Records per day, distinct states / markets / commodities (one day so far)
- [x] Null % per column
- [x] `arrival_date` format: `dd/mm/yyyy`
- [x] Market spelling variants (one day: none that are the same market; see ER below)
- [x] How often `min <= modal <= max` is violated: 0 of 9,014 rows on 2026-12-13
- [x] Price distribution per commodity (one day)
- [x] Historical resource: id, filter support, coverage
- [ ] Rate limits: none hit so far (see "Access" for hung requests)
- [ ] Terms of use (Government Open Data License – India) and exact attribution text

## Access (2026-12-13)

- **data.gov.in refuses connections from outside India.** GitHub-hosted runners (AWS
  us-west-2) and a cloud sandbox got `connection refused`; a laptop in India gets normal
  responses. Captures therefore run from India: [capture_from_india.md](capture_from_india.md).
- Historical resource: almost every backfilled day had one request that got no answer at all
  and only failed at the read timeout; the retry then answered within seconds. The backfill
  uses a 15 s timeout with retries for this reason.

## Current Daily Price resource (`9ef84268-d588-465a-a308-a864a43d0070`)

First capture, 2026-12-13 21:33 IST (`api_meta.updated_date` 2026-12-13T16:00:58Z = 21:30 IST,
version 2.2.0):

| Measure | Value |
|---|---|
| Rows | 9,014 (10 pages of 1,000; `total` = 9,014) |
| Arrival dates in the response | 1 (13/12/2026 only) |
| States / districts / market names / commodities / varieties / grades | 21 / 283 / 674 / 173 / 283 / 12 |
| Null or blank values, any of the 10 columns | 0 |
| Duplicate (state, district, market, commodity, variety, grade, date) | 0 |
| `min <= modal <= max` violated | 0 |
| Price of 0 | 0 |
| `min = modal = max` | 2,386 (26%) |
| `max > 5 x min` | 35 |
| Prices with decimals (e.g. `2716.56`) | 49 (UP 27, Punjab 15, MP 6, Telangana 1) |
| Rows passing every hard rule (fact rows) / quarantined | 9,014 / 0 |

Coverage is very uneven: **Tamil Nadu supplies 6,865 of the 9,014 rows (76%)**, mostly from
its Uzhavar Sandhai farmers' markets; next are Madhya Pradesh 356, Maharashtra 340,
Telangana 203, Keralam 192, Uttar Pradesh 171. Most rows are grade `Local` (7,626).

Because the API only serves the current day and its data is updated through the evening,
the evening capture (22:13 IST) matters most; the 12:47 run is a safety net.

Modal price, Rs/quintal, 2026-12-13 (5th percentile / median / 95th percentile / max):

| Commodity | Rows | p5 | Median | p95 | Max |
|---|---|---|---|---|---|
| Cotton | 41 | 8,751 | 9,050 | 10,300 | 10,500 |
| Mustard | 9 | 6,960 | 8,600 | 9,184 | 9,200 |
| Onion | 247 | 2,248 | 5,000 | 6,500 | 14,600 |
| Paddy(Common) | 151 | 1,878 | 2,441 | 4,530 | 4,800 |
| Potato | 238 | 668 | 3,000 | 5,900 | 6,750 |
| Soyabean | 31 | 6,923 | 7,300 | 11,125 | 11,250 |
| Tomato | 278 | 1,000 | 2,500 | 3,257 | 4,900 |
| Wheat | 102 | 2,400 | 2,645 | 2,901 | 4,200 |

Spelling quirks that differ from other sources: state `Keralam` (OSM: Kerala), `NCT of Delhi`
(OSM: Delhi), `Chattisgarh`; districts with bracketed alternates (`Kozhikode(Calicut)`).
Paddy is `Paddy(Common)` in current data but `Paddy(Dhan)(Common)` in history up to 2024.

## Entity resolution on real names (2026-12-13)

674 raw market names, blocked by (state, district). The first run on real data showed two
problems the synthetic fixtures had not: it auto-merged numbered markets ("Mannargudi I" and
"Mannargudi II") and plain APMCs with their F&V or grain yards, and the shared
"(Uzhavar Sandhai)" suffix put 186 unrelated Tamil Nadu town pairs into the review queue.
After the fix (numbering must match; yard type is a qualifier that caps the score at the
review band): **0 automatic merges, 674 canonical markets, 14 pairs for human review.**
Within a single day the official names are already consistent; spelling variation is
expected across days and in the historical data, and will be measured there.

## Historical resource (`35985678-0d79-46b4-9ed6-6f13308a1d24`)

"Variety-wise Daily Market Prices Data of Commodity", checked 2026-12-13: 83,684,132 rows,
earliest sample record 2006; fields `Arrival_Date, Commodity, Commodity_Code, District,
Grade, Market, Max_Price, Min_Price, Modal_Price, State, Variety`; filters on `Commodity` and
`Arrival_Date` (`dd/mm/yyyy`) work. It is current to within days (Onion: 750 rows for
2026-12-10, 711 for 2026-12-11), so it can also fill days the daily capture missed.

Backfill scope (plan, Phase 1): Wheat, Paddy (both spellings), Onion, Tomato, Potato,
Soybean, Mustard, Cotton, 2024-01-01 to 2026-12-12. Results: _pending (backfill running)_.
