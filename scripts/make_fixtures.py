"""Generate the SYNTHETIC sample dataset used by CI (tests/fixtures/).

This data is invented for testing only: it exercises pagination-free loading, dbt models,
data-quality rules, entity resolution and the nearby-price mart. It is never used for any
metric or insight reported in the README.

Deliberate quirks baked in:
  * spelling variants of the same mandi (Sirsa / SIRSA APMC / Sirasa, Lasalgaon / Lasalgaon(Niphad))
  * the same natural key re-captured on a later ingest date with a corrected price (dedupe)
  * arrival_date older than ingest_date (late arrivals)
  * hard-rule violations: min > max, zero price, missing modal price, unparseable date
  * a 10x typo (modal 24250 instead of 2425) for the soft anomaly rule
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

from ingestion.raw_zone import write_partition

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures"

# (state, district, market variants..., lat, lon) — coordinates are approximate town centres.
MARKETS = [
    ("Haryana", "Sirsa", ["Sirsa", "SIRSA APMC", "Sirasa"], 29.534, 75.029),
    ("Haryana", "Sirsa", ["Ellenabad"], 29.453, 74.660),
    ("Haryana", "Sirsa", ["Kalanwali"], 29.836, 74.971),
    ("Haryana", "Fatehabad", ["Fatehabad", "Fatehabad (F&V)"], 29.515, 75.455),
    ("Haryana", "Hisar", ["Hisar"], 29.149, 75.721),
    ("Maharashtra", "Nashik", ["Lasalgaon", "Lasalgaon(Niphad)"], 20.150, 74.233),
    ("Maharashtra", "Nashik", ["Pimpalgaon"], 20.169, 73.988),
    ("Maharashtra", "Nashik", ["Nashik"], 19.997, 73.790),
    ("Madhya Pradesh", "Indore", ["Indore"], 22.719, 75.857),
    ("Madhya Pradesh", "Dewas", ["Dewas"], 22.966, 76.051),
    ("Madhya Pradesh", "Ujjain", ["Ujjain"], 23.179, 75.785),
]

COMMODITIES = {
    # commodity: (variety, grade, base modal Rs/qtl, states where traded)
    "Wheat": ("Other", "FAQ", 2500, {"Haryana", "Madhya Pradesh"}),
    "Onion": ("Red", "FAQ", 1800, {"Maharashtra", "Madhya Pradesh"}),
    "Soyabean": ("Yellow", "FAQ", 4600, {"Madhya Pradesh", "Maharashtra"}),
    "Paddy(Dhan)(Common)": ("Common", "FAQ", 2350, {"Haryana"}),
    "Mustard": ("Other", "FAQ", 6000, {"Haryana", "Madhya Pradesh"}),
}

INGEST_DATES = [date(2026, 12, 1) + timedelta(days=i) for i in range(6)]


def record(state, district, market, commodity, variety, grade, arrival, lo, hi, modal):
    def fmt(x):
        return "" if x is None else str(x)

    return {
        "state": state,
        "district": district,
        "market": market,
        "commodity": commodity,
        "variety": variety,
        "grade": grade,
        "arrival_date": arrival if isinstance(arrival, str) else arrival.strftime("%d/%m/%Y"),
        "min_price": fmt(lo),
        "max_price": fmt(hi),
        "modal_price": fmt(modal),
    }


def build() -> dict[date, list[dict]]:
    rng = random.Random(42)
    out: dict[date, list[dict]] = {}
    for d_idx, ingest in enumerate(INGEST_DATES):
        rows = []
        # each snapshot holds the last 2 arrival dates (late arrivals overlap between ingests)
        for arrival in (ingest - timedelta(days=1), ingest):
            for state, district, variants, _lat, _lon in MARKETS:
                for commodity, (variety, grade, base, states) in COMMODITIES.items():
                    if state not in states:
                        continue
                    market = variants[(d_idx + arrival.day) % len(variants)]
                    modal = round(base * rng.uniform(0.85, 1.15) / 5) * 5
                    lo = modal - rng.choice([50, 100, 150])
                    hi = modal + rng.choice([50, 100, 200])
                    rows.append(
                        record(
                            state,
                            district,
                            market,
                            commodity,
                            variety,
                            grade,
                            arrival,
                            lo,
                            hi,
                            modal,
                        )
                    )
        out[ingest] = rows

    last = INGEST_DATES[-1]
    bad = out[last]
    bad.append(record("Haryana", "Hisar", "Hisar", "Wheat", "Other", "FAQ", last, 2600, 2400, 2500))
    bad.append(record("Haryana", "Hisar", "Hisar", "Mustard", "Other", "FAQ", last, 0, 0, 0))
    bad.append(
        record("Madhya Pradesh", "Dewas", "Dewas", "Onion", "Red", "FAQ", last, 1500, 1900, None)
    )
    bad.append(
        record(
            "Madhya Pradesh",
            "Ujjain",
            "Ujjain",
            "Wheat",
            "Other",
            "FAQ",
            "31/31/2026",
            2400,
            2600,
            2500,
        )
    )
    # 10x typo: valid per hard rules (min<=modal<=max) but wildly off the trailing median
    bad.append(
        record(
            "Madhya Pradesh", "Indore", "Indore", "Wheat", "Other", "FAQ", last, 24000, 24500, 24250
        )
    )
    # an exact duplicate inside the same snapshot
    bad.append(dict(bad[0]))
    return out


def main() -> None:
    raw = OUT / "raw"
    for ingest, rows in build().items():
        write_partition(
            raw,
            "agmarknet",
            ingest,
            rows,
            {
                "source": "agmarknet",
                "ingest_date": ingest.isoformat(),
                "status": "success",
                "pages": 1,
                "total_reported": len(rows),
                "synthetic": True,
            },
        )
    with open(OUT / "market_geocodes.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["state", "district", "market", "lat", "lon", "geocode_confidence"])
        for state, district, variants, lat, lon in MARKETS:
            for variant in variants:  # mapped to the canonical id via the ER aliases on load
                w.writerow([state, district, variant, lat, lon, "fixture"])
    print(f"fixtures written to {OUT}")


if __name__ == "__main__":
    main()
