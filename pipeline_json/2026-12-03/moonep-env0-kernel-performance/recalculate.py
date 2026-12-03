"""Recalculate the main P50/P90 comparison from the published device records."""
import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent


def read_device_times(path):
    records = defaultdict(dict)
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = row["case"], row["batch"], row["impl"], int(row["round"])
            device = int(row["device"])
            if device in records[key]:
                raise ValueError(f"Duplicate device {device} in {key}")
            if row["impl"] == "dsl":
                main = float(row["prep"]) + float(row["assign"])
            elif row["impl"] == "pr":
                main = float(row["fused"])
            else:
                raise ValueError(f"Unknown implementation {row['impl']}")
            if abs(main - float(row["kernel_us"])) > 0.00001:
                raise ValueError(f"Duration mismatch for {key}/{device}")
            records[key][device] = main
    return records


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("rounds", type=Path, nargs="?", default=ROOT / "rounds.csv.gz")
    cli.add_argument("--summary", type=Path, default=ROOT / "metrics.json")
    args = cli.parse_args()
    published = json.loads(args.summary.read_text(encoding="utf-8"))
    records = read_device_times(args.rounds)
    print("case,batch,pr_p50_us,dsl_p50_us,gap_pct,pr_p90_us,dsl_p90_us")
    total = 0
    for case, batches in published["cases"].items():
        for batch, expected in batches.items():
            if not expected["paired"]:
                continue
            data = {}
            for impl in ("pr","dsl"):
                maxima = []
                for iteration in range(1,33):
                    devices = records[case,batch,impl,iteration]
                    if len(devices) != 4:
                        raise ValueError(f"Missing device for {case}/{batch}/{impl}/{iteration}")
                    maxima.append(max(devices.values()))
                p50 = median(maxima)
                p90 = sorted(maxima)[28]
                for field,value in (("p50",p50),("p90",p90)):
                    if abs(expected[impl][field]-value) > 0.00001:
                        raise ValueError(f"{case}/{batch}/{impl}: {field}")
                data[impl] = (p50,p90)
            pr, dsl = data["pr"],data["dsl"]
            gap = (pr[0]/dsl[0]-1)*100
            print(f"{case},{batch},{pr[0]:.3f},{dsl[0]:.3f},{gap:+.2f},{pr[1]:.3f},{dsl[1]:.3f}")
            total += 1
    if total != published["pairs"]:
        raise ValueError("Pair count differs from the summary")


if __name__ == "__main__":
    main()
