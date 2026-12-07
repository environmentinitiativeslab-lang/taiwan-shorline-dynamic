"""Cigu acquisition tides and nearby Jiangjun gauge spot-checks; no shoreline correction."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
from netCDF4 import Dataset
from pyTMD.predict import time_series
from timescale.time import Timescale

UTC = timezone.utc
EOT20_SHA = "e25f6ecea480f0381245125ec33348c66e4f7c75749e28322ea9b90f57e59b3d"
EOT20_MIRROR = "https://www.chadagreene.com/tide_data/EOT20_ocean.nc.zip"
CIGU = (120.0, 23.138)
GAUGE = (120.08302, 23.21163)
GAUGE_PROXY = (120.0, GAUGE[1])
IOC = "https://www.ioc-sealevelmonitoring.org/service.php"


def point(model, lon, lat):
    """Ocean-only linear interpolation between latitude rows at a wet longitude."""
    x = np.asarray(model["lon"][:])
    y = np.asarray(model["lat"][:])
    i = np.flatnonzero(np.isclose(x, lon)).item()
    j = np.sort(np.argsort(abs(y - lat))[:2])
    assert min(y[j]) <= lat <= max(y[j]) and np.all(model["mask"][j, i] == 1)
    w = (lat - y[j[0]]) / (y[j[1]] - y[j[0]])
    # TMD3 stores a positive imaginary sine term; pyTMD expects the conjugate.
    cc = model["hRe"][:, j, i] - 1j * model["hIm"][:, j, i]
    names = model["constituents"].constituent_order.lower().split()
    keep = [k for k, name in enumerate(names) if name not in ("sa", "ssa")]
    return ([names[k] for k in keep], ((1-w)*cc[:, 0]+w*cc[:, 1])[keep])


def tide(dates, harmonic):
    dates = np.array([np.datetime64(t.astimezone(UTC).replace(tzinfo=None), "us") for t in dates])
    ts = Timescale().from_datetime(dates)
    names, hc = harmonic
    result = np.asarray(time_series(ts.tide, np.ma.array(hc)[None, :], names,
                                    deltat=ts.tt_ut1, corrections="FES"))
    if not np.isfinite(result).all():
        raise ValueError("Invalid tide model result")
    return result


def fetch_station(year, stamp, cache, fetch=False):
    wider = cache / f"jiangjun_window_{year}.json"
    narrow = cache / f"jiangjun_{year}.json"
    if fetch and not wider.exists():
        fmt = lambda t: t.strftime("%Y-%m-%dT%H:%M")
        query = urlencode(dict(query="data", code="tjia", format="json",
                               timestart=fmt(stamp-timedelta(days=3)),
                               timestop=fmt(stamp+timedelta(days=3))))
        req = Request(f"{IOC}?{query}", headers={"User-Agent": "Cigu Shoreline Research"})
        with urlopen(req, timeout=45) as response:
            payload = json.load(response)
        if not isinstance(payload, list):
            raise ValueError("Unexpected IOC response")
        wider.write_text(json.dumps(payload))
    source = wider if wider.exists() else narrow
    if not source.exists():
        return [], "not_requested"
    records = json.loads(source.read_text())
    latest = {}
    for r in records:
        if r.get("sensor") == "rad" and r.get("slevel") is not None:
            value = float(r["slevel"])
            if np.isfinite(value) and -5 < value < 5:
                latest[datetime.fromisoformat(r["stime"]).replace(tzinfo=UTC)] = value
    return sorted(latest.items()), "no_records" if not latest else "available"


def gauge_metrics(stamp, obs, harmonic):
    times, heights = zip(*obs)
    x = np.array([(t-stamp).total_seconds() for t in times])
    values = np.array(heights, dtype=float)
    model = tide(times, harmonic)
    training = np.abs(x) > 7200  # no acquisition-near points in the datum alignment
    if training.sum() < 24:
        return {}
    shift = float(np.median((values-model)[training]))
    centered = values-shift
    r = centered-model
    stats = dict(window_n=int(len(x)), window_rmse_m=round(float(np.sqrt(np.mean(r*r))), 3),
                 window_r=round(float(np.corrcoef(centered,model)[0,1]),3))
    a = np.flatnonzero(x<=0)
    b = np.flatnonzero(x>=0)
    if len(a) and len(b) and x[b[0]]-x[a[-1]]<=3600:
        interp = float(np.interp(0, x, centered))
        model_now = float(tide([stamp], harmonic)[0])
        stats.update(gauge_status="matched", gauge_centered_m=round(interp, 3),
                     gauge_proxy_eot20_m=round(model_now, 3),
                     gauge_minus_model_m=round(interp-model_now, 3))
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, default=Path("docs/annual_scene_inventory.csv"))
    parser.add_argument("--gauge-cache", type=Path, required=True)
    parser.add_argument("--fetch-gauge", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("docs"))
    args = parser.parse_args()
    args.gauge_cache.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    with args.model.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest()!=EOT20_SHA:
            raise ValueError("Unexpected EOT20 mirror file fingerprint")
    with args.inventory.open(newline="") as f:
        rows = list(csv.DictReader(f))
    dates = {int(r["year"]):datetime.fromisoformat(r["date_utc"].replace("Z","+00:00"))
             for r in rows if r["date_utc"]}
    base = min(dates)
    with Dataset(args.model) as model:
        cigu = point(model,*CIGU)
        proxy = point(model,*GAUGE_PROXY)
    modeled = dict(zip(dates,tide(dates.values(),cigu),strict=True))
    out = []
    for r in rows:
        y = int(r["year"])
        row = dict(year=y, acquisition_utc=r["date_utc"] or None, eot20_m=None,
                   tide_vs_2015_m=None, gauge_status="no_satellite_scene")
        if y in dates:
            row.update(eot20_m=round(float(modeled[y]),3), tide_vs_2015_m=round(float(modeled[y]-modeled[base]),3))
            obs,status = fetch_station(y,dates[y],args.gauge_cache,args.fetch_gauge)
            row["gauge_status"] = "not_matched" if obs else status
            if obs:
                row.update(gauge_metrics(dates[y],obs,proxy))
        out.append(row)
    data = dict(model="EOT20", cigu_lonlat=CIGU, gauge_lonlat=GAUGE,
                gauge_proxy_lonlat=GAUGE_PROXY, gauge="Jiangjun (IOC tjia)", rows=out)
    (args.out/"tide-context-data.js").write_text("window.CIGU_TIDES="+json.dumps(data,allow_nan=False,separators=(",",":"))+";\n")
    keys = ("year","acquisition_utc","eot20_m","tide_vs_2015_m","gauge_status",
            "gauge_centered_m","gauge_proxy_eot20_m","gauge_minus_model_m","window_n","window_rmse_m","window_r")
    with (args.out/"tide_context.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=keys)
        writer.writeheader()
        writer.writerows(out)


if __name__ == "__main__":
    main()
