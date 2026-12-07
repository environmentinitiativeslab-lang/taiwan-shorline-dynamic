"""Screen persistent Cigu SAR waterline shifts at similar modeled tide levels."""
import csv
import json
from collections import Counter
from pathlib import Path

DOCS = Path(__file__).resolve().parent / "docs"
TIDE_LIMIT_M = 0.20
SHIFT_LIMIT_M = 40.0
MIN_SEPARATION_YEARS = 3
LEVEL = {"erosion": "Erosion candidate", "accretion": "Accretion candidate", "uncertain": "Uncertain"}


def classify(available, shift_limit=SHIFT_LIMIT_M):
    retreat = [int(y) for y, v in available.items() if v <= -shift_limit]
    advance = [int(y) for y, v in available.items() if v >= shift_limit]
    long_enough = lambda years: len(years) >= 2 and max(years)-min(years) >= MIN_SEPARATION_YEARS
    if len(available) < 2:
        return "uncertain", "Too few comparable observations."
    if retreat and advance:
        return "uncertain", "Comparable observations show large shifts in both directions."
    if long_enough(retreat):
        return "erosion", "Repeated landward shifts at similar modeled tides."
    if long_enough(advance):
        return "accretion", "Repeated seaward shifts at similar modeled tides."
    return "uncertain", "No repeated same-direction shift large and persistent enough."


def main():
    js = (DOCS / "transect-history-data.js").read_text().split("=", 1)[1].strip().rstrip(";")
    history = json.loads(js)
    with (DOCS / "tide_context.csv").open(newline="") as f:
        tides = {r["year"]: float(r["tide_vs_2015_m"]) for r in csv.DictReader(f) if r["tide_vs_2015_m"]}
    baseline = str(history["baseline"])
    assert tides[baseline] == 0
    eligible = [y for y, z in tides.items() if y != baseline and abs(z) <= TIDE_LIMIT_M]
    counts = Counter()
    results = {}
    fields = ["transect", "longitude", "latitude", "class", "reason", "comparable_observations",
              "large_shift_years", "class_at_30m", "class_at_50m"]
    with (DOCS / "waterline_screen.csv").open("w", newline="") as f:
        table = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        table.writeheader()
        for id, p in history["transects"].items():
            assert p["years"][baseline]["value"] == 0
            obs = {y: p["years"][y]["value"] for y in eligible if p["years"][y]["value"] is not None}
            cls, reason = classify(obs)
            c30, _ = classify(obs, 30)
            c50, _ = classify(obs, 50)
            supporting = [int(y) for y, d in obs.items() if abs(d) >= SHIFT_LIMIT_M]
            counts[cls] += 1
            results[id] = dict(key=cls, label=LEVEL[cls], reason=reason, matched=obs,
                               largeYears=supporting, thresholdSensitive=(c30 != cls or c50 != cls))
            table.writerow(dict(transect="T"+id.zfill(3), longitude=p["lon"], latitude=p["lat"],
                                **{"class": LEVEL[cls]}, reason=reason,
                                comparable_observations="; ".join(f"{y}: {d:+g} m" for y,d in obs.items()),
                                large_shift_years="; ".join(map(str, supporting)),
                                class_at_30m=LEVEL[c30], class_at_50m=LEVEL[c50]))
    result = dict(baseline=int(baseline), tideLimitM=TIDE_LIMIT_M, shiftLimitM=SHIFT_LIMIT_M,
                  minYears=MIN_SEPARATION_YEARS, comparableYears=list(map(int,eligible)),
                  counts={key: counts[key] for key in LEVEL}, transects=results)
    (DOCS / "waterline-screen-data.js").write_text(
        "window.CIGU_SCREEN="+json.dumps(result, allow_nan=False, separators=(",", ":"))+";\n")
    print(result["counts"], "Comparable years:", eligible)
    print({k:(v["key"],v["matched"]) for k,v in results.items() if v["key"]!="uncertain"})


if __name__ == "__main__":
    main()
