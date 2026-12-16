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
- [x] Terms of use (Government Open Data License – India) and exact attribution text (below)

## Licence and attribution (2026-12-16)

The data.gov.in resources are published under the Government Open Data License – India
(GODL-India, notified in the Gazette of India; licence page
https://data.gov.in/government-open-data-license-india). Its attribution clause, as quoted on the
OpenStreetMap wiki page "Open Geospatial Data from Government of India" (data.gov.in itself
refuses connections from outside India, so the gazette PDF was not opened here): *"The user must
acknowledge the provider, source, and license of data by explicitly publishing the attribution
statement"*, including the DOI, URL or URI of the data concerned. The README's "Data sources &
attribution" section names the provider (Directorate of Marketing & Inspection), the source
(data.gov.in), the licence and the URL of both resources. Check the wording against the gazette
PDF from a machine in India before publishing the app.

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
Soybean, Mustard, Cotton, 2024-01-01 to 2026-12-12.

## Backfill results (measured 2026-12-16)

The backfill finished on 2026-12-14: 1,077 daily partitions on `raw-snapshots`
(`backfill_variety/`), no day missing.

| Commodity (as the source spells it) | Rows | Days | States | Market names |
|---|---|---|---|---|
| Onion | 735,949 | 1,077 | 30 | 2,893 |
| Wheat | 702,995 | 1,077 | 18 | 3,061 |
| Potato | 700,201 | 1,077 | 31 | 2,702 |
| Tomato | 693,447 | 1,077 | 30 | 2,880 |
| Soyabean | 260,028 | 1,077 | 14 | 1,656 |
| Mustard | 225,745 | 1,077 | 18 | 1,621 |
| Paddy(Dhan)(Common) | 203,496 | 676 | 22 | 1,213 |
| Paddy(Common) | 179,954 | 407 | 24 | 1,595 |
| Cotton | 100,582 | 1,077 | 13 | 977 |
| **Total** | **3,802,397** | 1,077 | | 7,215 (state, district, market) |

Rows per day: median 3,635, lowest 855 (2024-03-24), highest 8,405. The paddy spelling
switches from `Paddy(Dhan)(Common)` to `Paddy(Common)` partway through; the commodity map seed
treats both as one crop.

Through the whole pipeline (backfill plus the 2026-12-13 daily capture, 3,811,411 raw rows):

| Step | Rows |
|---|---|
| Quarantined: `min <= modal <= max` violated | 13,946 |
| Quarantined: price missing or <= 0 | 1,992 |
| Collapsed as duplicates of the same grain (latest capture wins) | 135,464 |
| Fact rows (`fct_mandi_price_daily`) | 3,660,009 |
| Flagged as price anomalies (5x the trailing 30-day median) | 9,901 |

Share of trades below MSP (all grades, so an indicator only; see assumptions.md):

| Crop | Season | Trades | Below MSP |
|---|---|---|---|
| Wheat | RMS 2023-24 / 2024-25 / 2025-26 / 2026-27 | 33,470 / 189,956 / 218,314 / 218,346 | 2.4% / 3.5% / 23.2% / 65.3% |
| Paddy (Common) | KMS 2023-24 / 2024-25 / 2025-26 / 2026-27 | 75,579 / 110,708 / 124,595 / 55,729 | 38.9% / 43.1% / 47.1% / 34.6% |
| Soybean | KMS 2023-24 / 2024-25 / 2025-26 / 2026-27 | 50,631 / 84,107 / 79,187 / 23,129 | 88.7% / 97.9% / 52.4% / 7.8% |
| Mustard | RMS 2023-24 / 2024-25 / 2025-26 / 2026-27 | 17,508 / 71,121 / 74,640 / 52,621 | 74.6% / 57.8% / 28.0% / 9.4% |
| Cotton | KMS 2023-24 / 2024-25 / 2025-26 / 2026-27 | 18,257 / 33,846 / 32,302 / 13,843 | 32.3% / 49.9% / 64.4% / 11.7% |

Seasons still running (2026-27) cover only the months up to 2026-12-13.

## Entity resolution on the full history (2026-12-16)

7,164 raw (state, district, market) names resolve to **3,785 canonical markets**:
2,996 spellings merged inside their district (mostly `X` vs `X APMC` vs `APMC X`), 383 linked
across districts, 2,171 pairs left for human review (1,213 spelling variants, 938 different yard
types, 20 different numbering; the queue lists spelling variants first).

The history showed a problem one day of data could not: **districts change.** 351 market names
appeared under two districts of the same state, because the district was renamed
(Belgaum -> Belagavi, Ahmednagar -> Ahilyanagar, Hoshangabad -> Narmadapuram), spelled two ways
(Sholapur / Solapur, Jalana / Jalna), or carved out of another (Raigarh -> Sarangarh Bilaigarh,
Medak -> Siddipet). Blocking on district gave each half its own canonical id, so a market's
price history was cut in two at the change. The matcher now links two districts when they share
at least 2 exactly matching market names, and merges only exact matches (same name, yard type
and numbering) between them. 327 canonical markets now carry history from two or more district
names, and the canonical market count fell from 4,095 to 3,785. Every linked district pair was
checked by hand; a few turned out to be source errors rather than renames (Ghazipur
markets labelled Hapur, Khammam markets labelled Mahbubnagar), and merging those is also right.
See ADR-004.

Most of the 2,171 review pairs are the same town with a different yard type (`Bhopal` vs
`Bhopal(F&V)`, `Hosur` vs `Hosur(Uzhavar Sandhai)`), which are capped at 90 on purpose and are
usually different yards.
