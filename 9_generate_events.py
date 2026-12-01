"""Step 9 - Event source: simulate live field submissions (ASER 2026 pilot).

Writes JSON-lines files into lake/landing/events/, one file per "upload":
  - mostly valid child records for real districts (taken from gold/dim_district)
  - a share of defective records (bad age, unknown district, malformed JSON, ...)
  - a share of re-sent duplicates (as tablets do on flaky connections)
The streaming job (spark/10_stream_events.py) validates, quarantines and summarizes them.

Each file is written under a temporary name and renamed when complete, so the stream
never reads a half-written file.

Run:  python 9_generate_events.py                       # 5 files x 500 events, 2 s apart
      python 9_generate_events.py --files 20 --every 10  # slower, for a live demo
"""
import argparse
import os
import time
from datetime import datetime
from pathlib import Path

from pipeline.events import FALLBACK_DISTRICTS, make_batch
from pipeline.logs import get_logger

log = get_logger("generate_events")


def district_names(lake: Path) -> list[str]:
    p = lake / "gold" / "dim_district"
    try:
        import pandas as pd
        d = pd.read_parquet(p)
        names = d.loc[d["district_key"] != "UNRESOLVED", "district_name"].dropna().tolist()
        if names:
            return names
    except Exception as e:  # gold not built yet -> still runnable
        log.warning("could not read %s (%s); using a fallback district list", p, e)
    return FALLBACK_DISTRICTS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lake", default=os.getenv("LAKE_DIR", "lake"))
    ap.add_argument("--files", type=int, default=5)
    ap.add_argument("--events", type=int, default=500, help="events per file")
    ap.add_argument("--every", type=float, default=2.0, help="seconds between files")
    ap.add_argument("--bad-share", type=float, default=0.04)
    ap.add_argument("--dup-share", type=float, default=0.02)
    ap.add_argument("--seed", type=int, default=None, help="fix for reproducible files")
    args = ap.parse_args()

    lake = Path(args.lake)
    landing = lake / "landing" / "events"
    landing.mkdir(parents=True, exist_ok=True)
    districts = district_names(lake)
    log.info("writing %d files x %d events to %s (%d districts)", args.files, args.events, landing, len(districts))

    seed0 = args.seed if args.seed is not None else int(time.time())
    for i in range(args.files):
        lines = make_batch(args.events, args.bad_share, args.dup_share, districts, seed=seed0 + i)
        name = f"events_{datetime.now():%Y%m%d_%H%M%S}_{seed0 + i}.json"
        tmp = landing / f".{name}.tmp"           # dot-files are ignored by Spark's file source
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tmp.rename(landing / name)
        log.info("  %s  %d lines", name, len(lines))
        if i < args.files - 1:
            time.sleep(args.every)
    log.info("done - %d events written", args.files * args.events)


if __name__ == "__main__":
    main()
