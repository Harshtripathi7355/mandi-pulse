# Assumptions

Every number here is a modelling choice, not a measured fact. Each lives in one place so it
can be changed and the marts rebuilt.

| Assumption | Value | Where | Status |
|---|---|---|---|
| Road transport cost for a farmer moving produce | **Rs 0.7 per quintal per km** (= Rs 7 per tonne-km), one way, applied to straight-line distance | `dbt_project.yml` var `transport_cost_per_qtl_km` | **Sourced, approximate.** Matches the DPIIT/NCAER 2025 road freight cost for trips up to 50 km. For short farm trips the published figures range from about Rs 0.55 to Rs 3.6 per quintal per km (see [Transport cost](#transport-cost)). Loading/unloading, mandi fees and the return trip are not included. Treat "net gain" as indicative. |
| "Nearby" radius | 50 km | var `nearby_radius_km` | Plan default; the dbt var can be set to 25/100. |
| Anomaly rule | 5x above / below trailing 30-day median, same commodity x state | var `anomaly_ratio` | Plan default. |
| MSP applies to all grades | No: MSP is defined for FAQ (Fair Average Quality) | `mart_below_msp` | Documented caveat: the mart is an indicator, not proof of MSP violation. |
| MSP crop mapping | Jowar -> hybrid MSP, Cotton -> medium-staple MSP (the lower of the two variants) | `seeds/commodity_map.csv` | Conservative: understates "below MSP" for maldandi jowar and long-staple cotton. |
| Marketing seasons | Kharif MSP valid Oct 1 – Sep 30; Rabi MSP valid Apr 1 – Mar 31 | `seeds/msp.csv` | Standard KMS / RMS windows. |
| Crop season of a month | Kharif Jun–Oct, Rabi Nov–Mar, Zaid Apr–May | `seeds/crop_seasons.csv` | Approximate national calendar. |

## Transport cost

`mart_nearby_better_price` subtracts `distance_km * transport_cost_per_qtl_km` from the price
gap between two mandis. 1 tonne = 10 quintals, so Rs X per tonne-km = Rs X/10 per quintal-km.
Figures found (checked 2026-12-13):

| Source | What it measures | Rs per tonne-km | Rs per quintal-km |
|---|---|---|---|
| DPIIT / NCAER, *Assessment of Logistics Cost in India*, Sept 2025, section 4.6, Fig. 4.13 (p. 61) | Road freight cost by trip length, national survey | up to 50 km: **7.14**; 51–100 km: **6.77**; 101–200 km: 4.51; over 500 km: about 2.7–3.1; national average 3.78 | 0.71; 0.68; 0.45; 0.27–0.31; 0.38 |
| Same report, Fig. 4.14 (p. 63) | By vehicle type | light commercial vehicle 11.03; medium truck 3.61; heavy truck 2.32; multi-axle 2.14; heavy-duty trailer 1.51 | 1.10; 0.36; 0.23; 0.21; 0.15 |
| AERC Delhi (Bhatt, Vinit, Jain) for the Ministry of Agriculture & Farmers Welfare, *Sugarcane Transportation and Harvesting Cost*, Feb 2021, Table 5.16 (p. 54), 2018-19 season | Cost borne by farmers, farm to mill or purchase centre (mostly tractor-trolley, average trip 13.5 km) | — | mechanised **1.04**; all modes 1.14; by state 0.55 (Punjab) to 3.62 (eastern UP); manual carts 3.57 |

Sources:
- DPIIT/NCAER: https://master-dpiit.digifootprint.gov.in/static/uploads/2025/09/7d467e0f4aee2362e4bf90b84b7a5332.pdf
- AERC Delhi: https://www.aerc.du.ac.in/userfiles/downloads/Sugarcane_Trans_Harvest-.pdf
  (also listed on desagri.gov.in as `2020-21-Sugarcane-Transportation-and-Harvesting-Cost.pdf`)

Why 0.7. The old placeholder, 0.25 (Rs 2.5 per tonne-km), was below every distance band in the
DPIIT survey, including long-haul trucking. The mart looks at trips of 50 km or less (the default
radius), and DPIIT puts trips of that length at Rs 7.14 per tonne-km. Farmers' own short trips by
tractor-trolley cost more again: about Rs 1.04 per quintal-km in 2018-19 prices. So 0.7 is a
round figure at the low end of the short-haul evidence, and it is conservative: the real cost is
probably higher, which means the mart tends to overstate net gains.

Caveats:
- `distance_km` is straight-line (haversine), not road distance. Road distance is longer.
- The cost covers one way only: no return trip, no loading/unloading, no mandi fees or
  commission, and no time cost.
- Neither source is specific to grain moving to mandis. DPIIT covers firms' freight in general,
  and AERC covers sugarcane.
- Short trips carry a minimum hiring charge. AERC reports fixed charges for trips up to 5–10 km,
  so the cost per km is much higher on very short trips.

## MSP values

`seeds/msp.csv` holds KMS 2023-24 to 2026-27 and RMS 2023-24 to 2027-28: 98 rows covering 17
kharif keys x 4 years and 6 rabi keys x 5 years. On 2026-12-13 **the 69 values for 2024-25 to
2026-27 were verified** against tables published by the Press Information Bureau. On 2026-12-16
the 23 values for 2023-24 (which give the backfill, starting 2024-01-01, MSP coverage from its
first day) and the 6 values for RMS 2027-28 were added and verified the same way. No value needed
correcting. The
`source` column of each row names the PIB document the value was read from, plus the CCEA press
release that announced it.

| Season(s) | Value read from (PIB, Government of India) | CCEA press release |
|---|---|---|
| KMS 2023-24 | Note "Significant increase in Minimum Support Price", 29 Feb 2024, column "2023-24*": https://static.pib.gov.in/WriteReadData/specificdocs/documents/2024/feb/doc2024229315101.pdf; cross-checked against the press release table | PRID 1930443 (7 Jun 2023) |
| RMS 2023-24 | The CCEA press release table itself (the Feb 2024 note lists rabi 2024-25 only) | PRID 1868761 (18 Oct 2022) |
| KMS 2024-25, RMS 2024-25 | Research Unit explainer "A Consistent Increase in MSP", 21 Jun 2024, table "2024-25": https://static.pib.gov.in/WriteReadData/specificdocs/documents/2024/jun/doc2024621343301.pdf | KMS: PRID 2026698 (19 Jun 2024); RMS: PRID 1968731 (18 Oct 2023) |
| KMS 2025-26, RMS 2025-26, RMS 2026-27 | Backgrounder "MSP: From Safety Net to Self-Sufficiency", Oct 2025, tables "MSP 2026-27 / 2025-26" (rabi) and "MSP 2025-26 / 2024-25" (kharif): https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/oct/doc20251010662401.pdf | KMS: PRID 2131983 (28 May 2025); RMS 2025-26: PRID 2065310 (16 Oct 2024); RMS 2026-27: PRID 2173566 (1 Oct 2025) |
| KMS 2026-27 (and RMS 2026-27 again) | Backgrounder "Empowering India's Annadatas", 5 Jun 2026, table "Minimum Support Prices for all Kharif Crops for Marketing Season 2026-27": https://static.pib.gov.in/WriteReadData/specificdocs/documents/2026/jun/doc202665884101.pdf | PRID 2260617 (13 May 2026) |
| RMS 2027-28 | The CCEA press release table itself; the same values appear in PRID 2316956, and its "RMS 2026-27" column matches the seed | PRID 2316941 (30 Sep 2026) |

The press releases are at `https://www.pib.gov.in/PressReleasePage.aspx?PRID=<id>`. pib.gov.in
returned HTTP 403 to the automated fetcher used here, so the release pages themselves were not
opened. They were identified by title through search. The values were read from the PIB PDFs
above, served from static.pib.gov.in.

Cross-checks:
- KMS 2024-25 and 2025-26 appear in two PIB documents (2024 and 2025), and the two agree.
- Year-on-year increases match those stated in the releases. For example, RMS 2026-27 over
  2025-26 is wheat +160, barley +170, gram +225, masur +300, mustard +250 and safflower +600.
  KMS 2026-27 over 2025-26 is sunflower +622, cotton +557, nigerseed +515 and sesamum +500.

Naming used in the seed: "RMS 2026-27" is the rabi crop sown in late 2025, with its MSP announced
1 Oct 2025, and procured from Apr 2026. "KMS 2026-27" is the kharif crop sown in mid-2026, with
its MSP announced 13 May 2026, and marketed from Oct 2026. Variants: paddy common vs grade A,
jowar hybrid vs maldandi, and cotton medium vs long staple are separate keys. Each one matches
the corresponding row of the PIB tables.

Not yet in the seed: KMS 2027-28 (usually announced in May or June). Kharif arrivals after
2027-09-30 and rabi arrivals after 2028-03-31 get no MSP match until new rows are added.
