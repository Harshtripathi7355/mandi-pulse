# Assumptions

Every number here is a modelling choice, not a measured fact. Each lives in one place so it
can be changed and the marts rebuilt.

| Assumption | Value | Where | Status |
|---|---|---|---|
| Road transport cost for a farmer moving produce | **Rs 0.25 per quintal per km** (= Rs 2.5 per tonne-km) | `dbt_project.yml` var `transport_cost_per_qtl_km` | **Unverified placeholder.** Chosen as a round order-of-magnitude figure for truck freight; short tractor/tempo trips are likely costlier per km, and loading/unloading and mandi fees are not included. Replace with a sourced figure (e.g. a state transport rate card or a published freight study) before quoting any "net gain" number. |
| "Nearby" radius | 50 km | var `nearby_radius_km` | Plan default; the dbt var can be set to 25/100. |
| Anomaly rule | 5x above / below trailing 30-day median, same commodity x state | var `anomaly_ratio` | Plan default. |
| MSP applies to all grades | No: MSP is defined for FAQ (Fair Average Quality) | `mart_below_msp` | Documented caveat: the mart is an indicator, not proof of MSP violation. |
| MSP crop mapping | Jowar -> hybrid MSP, Cotton -> medium-staple MSP (the lower of the two variants) | `seeds/commodity_map.csv` | Conservative: understates "below MSP" for maldandi jowar and long-staple cotton. |
| Marketing seasons | Kharif MSP valid Oct 1 – Sep 30; Rabi MSP valid Apr 1 – Mar 31 | `seeds/msp.csv` | Standard KMS / RMS windows. |
| Crop season of a month | Kharif Jun–Oct, Rabi Nov–Mar, Zaid Apr–May | `seeds/crop_seasons.csv` | Approximate national calendar. |

## MSP values
`seeds/msp.csv` holds KMS/RMS 2024-25 to 2026-27. Kharif 2026-27 values were cross-checked
against several press reports of the 13 May 2026 cabinet decision; their year-on-year increases
are consistent with the 2025-26 values in the file. The other years were transcribed manually and
are marked "spot-check against pib.gov.in" in the `source` column until verified.
