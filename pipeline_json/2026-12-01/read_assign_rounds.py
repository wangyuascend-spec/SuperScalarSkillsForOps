"""Recompute the MoonEP comparison with Python's standard library."""
import gzip
import json
from pathlib import Path
from statistics import median

root = Path(__file__).resolve().parent
with gzip.open(root / "moonep_assign_rounds.json.gz", "rt", encoding="utf-8") as file:
    runs = json.load(file)


def worst_per_round(rows, variant, metric):
    assert len(rows) == 4
    samples = [row[variant][metric] for row in rows]
    assert all(len(values) == 32 for values in samples)
    return [max(values) for values in zip(*samples)]


for batch in ("mixed-run", "confirm"):
    for name, rows in runs[batch].items():
        if "baseline" not in rows[0]:
            continue
        for metric in ("wall_us", "event_us"):
            baseline = worst_per_round(rows, "baseline", metric)
            candidate = worst_per_round(rows, "candidate", metric)
            changes = [100 * (b / a - 1) for a, b in zip(baseline, candidate)]
            print(f"{batch:10} {name:14} {metric:8} {median(baseline):8.3f} -> "
                  f"{median(candidate):8.3f} us  paired {median(changes):+6.2f}%")

for version in ("waves/results", "mixed-waves/results"):
    for name in ("cross", "clean"):
        for rank, owner in ((2, 22), (3, 25)):
            ticks = runs[f"{version}/{name}"][rank]["pro"]["ticks"]
            durations = [(t[owner][1] - t[owner][0]) % (1 << 30) / 1000 for t in ticks]
            print(f"{version:19} {name:5} rank {rank} AIV {owner}: {median(durations):.3f} us")
