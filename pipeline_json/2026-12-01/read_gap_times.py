"""Compute six on-board comparisons using the downloaded, compressed round data."""
import gzip
import json
from pathlib import Path
from statistics import median

with gzip.open(Path(__file__).with_name('four_rank_gap_rounds.json.gz'), 'rt') as file:
    data = json.load(file)

for size in (1024, 8192):
    for route in ('balanced', 'skewed', 'extreme'):
        case = f'{size}-{route}'
        times = []
        for tag in ('before-dsl', 'current-pro', 'after-dsl'):
            rows = data['calls'][f'{case}-{tag}']
            assert len(rows) == 4 and all(len(row['wall_us']) == 32 for row in rows)
            times.append(median(max(r) for r in zip(*(row['wall_us'] for row in rows))))
        before, pro, after = times
        print(f'{case:15}  wall us {before:7.2f} / {pro:7.2f} / {after:7.2f}'
              f'  Pro vs DSL {100*(pro/before-1):+6.2f}% / {100*(pro/after-1):+6.2f}%')
