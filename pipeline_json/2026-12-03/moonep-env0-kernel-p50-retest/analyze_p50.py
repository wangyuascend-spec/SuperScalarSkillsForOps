"""Extract and independently recompute four-rank MoonEP kernel medians, in us.

    python3 analyze_p50.py --job job-a --job job-b --pins pins.json --out .
    python3 analyze_p50.py --from-csv rounds.csv.gz --pins pins.json --out /tmp/recomputed

Raw mode checks the qrun exit code and case PASS, source manifests, device launches,
ordering, input/output SHA256, numerical and reuse markers before writing results.
CSV mode repeats all numerical aggregation and cross-rank/cross-run digest checks.
Only complete datasets are written. Standard library only; Python 3.9 or newer.
"""
import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median

ROUNDS, WARMUP, DEVICES = 32, 3, (0, 1, 2, 3)
BATCHES, IMPLS = ("a", "b"), ("pr", "dsl")
CASES = [f"{s}-{r}" for s in (1024, 8192) for r in ("balanced", "skewed", "extreme")]
AUX = ("lt", "ge", "or", "any", "clamp", "fill")
PHASES = ("fused", "prep", "assign", *AUX)
SYMBOLS = {"fused":"moonep_latest_kernel", "prep":"PlanKernel___call___0", "assign":"PlanKernel___call___1",
           "lt":"aclnnLtScalar_", "ge":"aclnnGeScalar_", "or":"aclnnBitwiseOrTensor_", "any":"aclnnAny_",
           "clamp":"aclnnClamp_", "fill":"aclnnInplaceFillScalar_"}
HASH_FIELDS = ("top_sha", *(f"output_sha_{i}" for i in range(5)))
FIELDS = ("batch","case","impl","round","device","job","dsl_runtime","source_manifest_sha256","profile_sha256",*HASH_FIELDS,
          "first_task_start_us",*PHASES,"fused_blocks","prep_blocks","assign_blocks")
HEX = re.compile(r"[0-9a-f]{64}").fullmatch


def require(test, message):
    if not test:
        raise ValueError(message)


def digest_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def phases(impl):
    return ("fused",) if impl == "pr" else ("prep", "assign", *AUX)


def source_fingerprint(pins):
    manifest = {k:{Path(p).name:h for p,h in pins[k].items()} for k in ("pr_files","dsl_files")}
    manifest.update({k:pins[k] for k in ("pr","dsl")})
    return hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def public_job_name(name):
    name = re.sub(r"^[A-Za-z]\d{5,}-", "", name)
    require(re.fullmatch(r"[A-Za-z0-9_-]+", name) and len(name)<=100, "invalid public job identifier")
    return name


def extract_case(job, job_name, batch, case, impl, source_digest, runtime):
    native = "pro" if impl == "pr" else "dsl"
    tag = f"{case}-{'candidate' if impl == 'pr' else 'dsl'}"
    base = job / batch
    files = sorted((base / "csv" / tag).rglob("op_summary*.csv"))
    require(len(files) == len(DEVICES), f"{tag}: expected four op_summary files")
    results = base / "results" / tag
    require(len(list(results.glob("*.json"))) == len(DEVICES), f"{tag}: expected four result JSONs")
    log = (base / f"{tag}.log").read_text(errors="replace")
    # torchrun may interleave fragments across ranks. Each rank JSON is written
    # only after its final reuse assertion. Count markers independently of lines.
    require(log.count("REUSE_EXACT") == 4 and log.count("EXACT") == 8, f"{tag}: missing accuracy/reuse markers")
    samples = []
    for path in files:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            profile = list(csv.DictReader(handle))
        devs = {int(row["Device_id"]) for row in profile}
        require(len(devs) == 1 and devs.issubset(DEVICES), f"{tag}: mixed or unexpected devices")
        device = devs.pop()
        result = json.loads((results / f"{case}-{native}-{device}.json").read_text())[native]
        signature = (result["top_sha"], *result["hashes"])
        require(len(signature) == len(HASH_FIELDS) and all(HEX(x) for x in signature), f"{tag}/{device}: invalid input/output hashes")
        require(len(result["wall_us"]) == ROUNDS and result["event_us"] == [], f"{tag}/{device}: unexpected measurement sequence")
        common = dict(batch=batch, case=case, impl=impl, device=device, job=job_name,
                      dsl_runtime=runtime,source_manifest_sha256=source_digest,profile_sha256=digest_file(path), **dict(zip(HASH_FIELDS,signature)))
        groups = {}
        for key in phases(impl):
            task = [(Decimal(r["Task Start Time(us)"].strip()), Decimal(r["Task Duration(us)"].strip()), int(r["Block Num"]))
                    for r in profile if SYMBOLS[key] in r["Op Name"]]
            task.sort(key=lambda t:t[0])
            require(len(task) == WARMUP + ROUNDS + 1 and all(d.is_finite() and d > 0 for _,d,_ in task),
                    f"{tag}/{device}/{key}: expected 36 positive task durations, found {len(task)}")
            groups[key] = task
        first, last = ("fused","fused") if impl == "pr" else ("prep","assign")
        for i in range(WARMUP, WARMUP+ROUNDS):
            begin = groups[first][i][0]
            prev_stamp, prev_time, _ = groups[last][i-1]
            prev_end = prev_stamp + prev_time
            require(prev_end <= begin, f"{tag}/{device}/{i}: overlapping rounds")
            if impl == "dsl":
                require(begin+groups["prep"][i][1] <= groups["assign"][i][0], f"{tag}/{device}/{i}: prep and assign out of order")
                for key in AUX:
                    start,dur,_ = groups[key][i]
                    require(prev_end <= start and start+dur <= begin, f"{tag}/{device}/{i}: {key} outside of its own round")
            row = dict(common, round=i-WARMUP+1, first_task_start_us=str(begin))
            row.update({k: str(v[i][1]) for k,v in groups.items()})
            row.update({k+"_blocks":v[i][2] for k,v in groups.items() if k in ("fused","prep","assign")})
            samples.append(row)
    return samples


def verify_manifest(job, pins, summary):
    checked = {Path(s[:-4]).name for s in summary.splitlines() if s.endswith(": OK")}
    for impl in IMPLS:
        expected = {Path(p).name:h for p,h in pins[f"{impl}_files"].items()}
        manifest = {}
        for line in (job/f"{impl}-sha256").read_text().splitlines():
            sha, filename = line.split(maxsplit=1)
            name = Path(filename.lstrip("*")).name
            require(name not in manifest and HEX(sha), f"malformed {impl} manifest in {job.name}")
            manifest[name] = sha
        require(manifest == expected and set(expected)<=checked, f"{job.name}: {impl} source checksum verification failed")


def accepted_instances(job, summary):
    tags = {f"{c}-{s}":(c,i) for c in CASES for i,s in (("pr","candidate"),("dsl","dsl"))}
    dates = [re.findall(r"^"+marker+r" (.+)$",summary,re.M) for marker in ("START_JOB","END_JOB")]
    require(all(len(hits)==1 for hits in dates), f"{job.name}: missing job timestamps")
    start, stop = [datetime.strptime(hits[0], "%Y-%m-%d %H:%M:%S %z") for hits in dates]
    seen, begins = {}, {}
    for line in summary.splitlines():
        fields = line.split()
        if fields[:1] not in (["START"],["PASS"]):
            continue
        require(len(fields)==4 and fields[1] in BATCHES and fields[2] in tags, f"{job.name}: unrecognized case summary")
        ident = (fields[1],*tags[fields[2]])
        clock = datetime.strptime(fields[3],"%H:%M:%S").time()
        when = datetime.combine(start.date(),clock,start.tzinfo)
        if when < start:
            when += timedelta(days=1)
        require(start <= when <= stop, f"{job.name}: case outside the qrun job")
        us = int(when.timestamp())*1_000_000
        if fields[0]=="START":
            require(ident not in begins, f"{job.name}: repeated START {ident}")
            begins[ident] = us
        else:
            require(ident not in seen and ident in begins, f"{job.name}: unexpected PASS {ident}")
            seen[ident] = (begins[ident],us+1_000_000)
    require(begins.keys()==seen.keys(),f"{job.name}: missing case completion")
    return seen


def extract(jobs, pins):
    rows, jobs_used, accepted = [], set(), set()
    for job in jobs:
        name = public_job_name((job/"task-id").read_text().strip())
        require(name and name not in jobs_used, "empty or duplicated qrun task")
        require((job/"exit-code").read_text().strip() == "0", f"{name}: qrun validation did not complete cleanly")
        jobs_used.add(name)
        summary = (job/"summary.log").read_text()
        verify_manifest(job,pins,summary)
        versions = re.findall(r"^cannbot-dsl ([0-9.]+)$",summary,re.M)
        require(len(versions)==1, f"{name}: missing DSL runtime version")
        ids = accepted_instances(job,summary)
        require(bool(ids) and not (ids.keys() & accepted), f"{name}: empty or duplicated case evidence")
        for b,c,i in sorted(ids):
            sample = extract_case(job,name,b,c,i,source_fingerprint(pins),versions[0])
            first,last = ids[b,c,i]
            require(all(first<=Decimal(r["first_task_start_us"])<last for r in sample),
                    f"{name}/{b}/{c}/{i}: profiler timestamp does not fall in the actual case execution")
            rows.extend(sample)
        accepted.update(ids)
    return rows


def instance_stats(rows, impl):
    slow, fast, spans, inclusive, selected = [], [], [], [], []
    by_phase = defaultdict(list)
    block_sizes = defaultdict(set)
    for i in range(1,ROUNDS+1):
        group = [rows[(i,d)] for d in DEVICES]
        dims = phases(impl)
        values = [{k:Decimal(str(r[k])) for k in dims} for r in group]
        require(all(t.is_finite() and t>0 for v in values for t in v.values()), "invalid duration")
        require(all(not r.get(k) for r in group for k in PHASES if k not in dims), "unexpected stage")
        for r in group:
            for k in ("fused",) if impl=="pr" else ("prep","assign"):
                block = int(r[k+"_blocks"])
                require(block>0, "invalid profiling block count")
                block_sizes[k].add(block)
        times = [v["fused"] if impl=="pr" else v["prep"]+v["assign"] for v in values]
        worst = max(range(4),key=times.__getitem__)  # lowest device ID breaks ties
        slow.append(times[worst])
        fast.append(min(times))
        spans.append(max(times)-min(times))
        selected.append(values[worst])
        inclusive.append(max(sum(v.values()) for v in values))
        if impl=="dsl":
            for k in ("prep","assign"):
                ds = [v[k] for v in values]
                by_phase[k].append(max(ds)-min(ds))
    require(all(len(x) == 1 for x in block_sizes.values()), "planning grid changed between rounds or devices")
    out = dict(p50=median(slow),min_rank_p50=median(fast),rank_spread_p50=median(spans),
               all_kernel_p50=median(inclusive),blocks={k:sorted(v) for k,v in block_sizes.items()})
    if impl=="dsl":
        for k in ("prep","assign"):
            out[k+"_p50"] = median(v[k] for v in selected)
            out[k+"_spread_p50"] = median(by_phase[k])
        out["aux_sum_p50"] = median(sum(v[k] for k in AUX) for v in selected)
    return {k:float(v) if isinstance(v,Decimal) else v for k,v in out.items()}


def summarize(rows, pins):
    require(len(rows)==3072, f"expected 3072 rows, found {len(rows)}")
    data = defaultdict(dict)
    rank_keys, profile_runs, job_assignments, chronological = {}, {}, defaultdict(set), defaultdict(set)
    by_case_hash = {}
    source_digest = source_fingerprint(pins)
    for row in rows:
        b,c,impl = (row[k] for k in ("batch","case","impl"))
        i,d = int(row["round"]),int(row["device"])
        require(b in BATCHES and c in CASES and impl in IMPLS and 1<=i<=ROUNDS and d in DEVICES, "unexpected row key")
        ident = b,c,impl
        require((i,d) not in data[ident], f"{ident}: repeated round/device")
        data[ident][i,d] = row
        require(public_job_name(row["job"]) == row["job"], f"{ident}: expected public job identifier")
        require(row["source_manifest_sha256"]==source_digest, f"{ident}: pinned sources differ")
        job_assignments[ident].add(row["job"])
        raw = row["profile_sha256"]
        require(HEX(raw) and profile_runs.setdefault(raw, (*ident,d)) == (*ident,d),
                f"{ident}: reused profiler capture for different devices, batches or implementations")
        require(rank_keys.setdefault((*ident,d),raw)==raw, f"{ident}/{d}: inconsistent raw profile ID")
        start = Decimal(row["first_task_start_us"])
        require(start.is_finite() and start>0 and start not in chronological[c,impl,d], f"{ident}/{d}: duplicate device start")
        chronological[c,impl,d].add(start)
        hs = tuple(row[k] for k in HASH_FIELDS)
        require(all(HEX(x) for x in hs) and by_case_hash.setdefault((c,d),hs)==hs,
                f"{ident}/{d}: input or five-output digest mismatch within or across implementations/batches")
    require(len(data)==24 and len(profile_runs)==96 and all(len(g)==128 for g in data.values()), "incomplete capture matrix")
    require(all(len(v)==1 for v in job_assignments.values()), "one process group contains mixed jobs")
    runtimes = {r["dsl_runtime"] for r in rows}
    require(len(runtimes)==1 and re.fullmatch(r"\d+(\.\d+)+",next(iter(runtimes))),"inconsistent DSL runtime")
    matrix = {}
    for c in CASES:
        matrix[c] = {}
        for b in BATCHES:
            pr,dsl = [instance_stats(data[b,c,impl],impl) for impl in IMPLS]
            matrix[c][b] = {"paired":True,"pr":pr,"dsl":dsl,
                "gap_pct":100*(pr["p50"]/dsl["p50"]-1),
                "inclusive_gap_pct":100*(pr["p50"]/dsl["all_kernel_p50"]-1)}
    source_jobs = {j:sorted(f"{b}/{c}/{i}" for (b,c,i),s in job_assignments.items() if j in s)
                   for j in sorted(set.union(*job_assignments.values()))}
    return {"complete":True,"pairs":12,"instances":len(data),"rows":len(rows),"hash_match":True,
            "rounds":ROUNDS,"warmup":WARMUP,"reuse":1,"world_size":4,"seed":42,
            "versions":{"pr":pins["pr"],"dsl":pins["dsl"],"dsl_runtime":next(iter(runtimes))},"source_jobs":source_jobs,"cases":matrix}


def main():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--job",action="append",type=Path,help="raw archive for one completed qrun; repeat for each")
    mode.add_argument("--from-csv",type=Path,help="recompute from downloaded round records")
    parser.add_argument("--pins",type=Path,default=root/"pins.json")
    parser.add_argument("--out",type=Path,default=root)
    args = parser.parse_args()
    pins = json.loads(args.pins.read_text())
    if args.from_csv:
        with gzip.open(args.from_csv,"rt",encoding="utf-8",newline="") as f:
            reader = csv.DictReader(f)
            require(tuple(reader.fieldnames)==FIELDS,"round file has unexpected columns")
            rows = list(reader)
    else:
        rows = extract(args.job,pins)
    summary = summarize(rows,pins)
    args.out.mkdir(parents=True,exist_ok=True)
    if not args.from_csv:
        rows.sort(key=lambda r:(r["batch"],r["case"],r["impl"],int(r["round"]),int(r["device"])))
        buf = io.StringIO(newline="")
        writer = csv.DictWriter(buf,fieldnames=FIELDS,lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        (args.out/"rounds.csv.gz").write_bytes(gzip.compress(buf.getvalue().encode(),mtime=0))
    (args.out/"p50_metrics.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False)+"\n")
    print(f"Validated {summary['pairs']} paired comparisons, {summary['instances']} captures, {summary['rows']} measured rank-rounds.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as e:
        sys.exit(f"Validation failed: {e}")
