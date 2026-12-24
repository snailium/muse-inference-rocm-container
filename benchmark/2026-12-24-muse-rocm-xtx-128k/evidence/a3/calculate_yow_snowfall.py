#!/usr/bin/env python3
"""Ottawa YOW (Climate ID 6106001) daily Total Snow (cm) sum.
Sources: Environment and Climate Change Canada bulk CSV
  https://climate.weather.gc.ca/climate_data/bulk_data_e.html?format=csv&climate_id=6106001&Year=2025&Month=11&Day=1&timeframe=2
  https://climate.weather.gc.ca/climate_data/bulk_data_e.html?format=csv&climate_id=6106001&Year=2026&Month=1&Day=1&timeframe=2
Method: sum "Total Snow (cm)" for 2025-11-01..2026-12-31; trace (flag T) is 0.0 in the CSV;
empty (unobserved) values are excluded, not treated as 0.
"""
import csv, datetime
from decimal import Decimal
from collections import defaultdict

def load(p):
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

rows = load("fetched/fetched/bulk_2025.csv") + load("fetched/fetched/bulk_2026.csv")
start, end = datetime.date(2025, 11, 1), datetime.date(2026, 12, 31)
per = [r for r in rows if start <= datetime.date.fromisoformat(r["Date/Time"]) <= end]
monthly = defaultdict(Decimal)
for r in per:
    v = r["Total Snow (cm)"].strip()
    if v:
        monthly[(r["Year"], r["Month"])] += Decimal(v)
for k in sorted(monthly):
    print(k, monthly[k])
print("TOTAL (valid days only):", sum(monthly.values(), Decimal("0")))
print("valid days:", sum(1 for r in per if r["Total Snow (cm)"].strip()))
print("empty days:", [r["Date/Time"] for r in per if not r["Total Snow (cm)"].strip()])
