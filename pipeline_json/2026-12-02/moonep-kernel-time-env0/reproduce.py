"""Extract per-invocation msprof task durations or recompute the report from compact data."""
import argparse
import csv
import gzip
import json
import math
from decimal import Decimal
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
N = 32
WARM = 3
TASKS = {
    "prep": "PlanKernel___call___0", "assign": "PlanKernel___call___1",
    "fused": "moonep_latest_kernel",
    "lt": "aclnnLtScalar_", "ge": "aclnnGeScalar_", "or": "aclnnBitwiseOrTensor_",
    "any": "aclnnAny_", "clamp": "aclnnClamp_", "fill": "aclnnInplaceFillScalar_",
}
AUX = ("lt", "ge", "or", "any", "clamp", "fill")
CASES = [f"{s}-{route}" for s in (1024,8192) for route in ("balanced","skewed","extreme")]
IMPLS = ("dsl","pr","candidate")

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def extract(board, cases=CASES, impls=IMPLS):
    raw = {}
    for case in cases:
        records = raw[case] = {}
        golden_hashes = None
        for impl in impls:
            tag = f"{case}-{impl}"
            files = sorted((board/"csv"/tag).rglob("op_summary*.csv"))
            require(len(files)==4, (tag,"device CSV count",len(files)))
            test_files = sorted((board/"results"/tag).glob("*.json"))
            require(len(test_files)==4, (tag, "rank results", len(test_files)))
            checks = []
            for rank,file in enumerate(test_files):
                require(file.stem.endswith(f"-{rank}"),file)
                data=json.loads(file.read_text())["dsl" if impl=="dsl" else "pro"]
                require(len(data["wall_us"])==N and len(data["hashes"])==5,tag)
                checks.append([data["top_sha"],data["hashes"]])
            if golden_hashes is None: golden_hashes=checks
            require(golden_hashes==checks,(case,"numerical mismatch",impl))
            device_rows={}
            for file in files:
                with file.open(encoding="utf-8-sig") as stream:
                    rows=list(csv.DictReader(stream))
                ids={r["Device_id"] for r in rows}
                require(len(ids)==1,(tag,ids))
                device=ids.pop()
                require(device not in device_rows,(tag,device))
                groups={}
                names=("prep","assign",*AUX) if impl=="dsl" else ("fused",)
                for key in names:
                    hits=sorted((r for r in rows if TASKS[key] in r["Op Name"]),key=lambda r:Decimal(r["Task Start Time(us)"].strip()))
                    require(len(hits)==N+WARM+1,(tag,device,key,len(hits)))
                    groups[key]=hits
                out=[]
                for i in range(WARM,WARM+N):
                    current={k:vals[i] for k,vals in groups.items()}
                    def stamp(k): return Decimal(current[k]["Task Start Time(us)"].strip())
                    def duration(k):return Decimal(current[k]["Task Duration(us)"].strip())
                    require(all(duration(k)>0 for k in names),(tag,i))
                    if impl=="dsl":
                        require(stamp("prep")+duration("prep")<=stamp("assign"),(tag,i,"prep precedes assign"))
                        prev=groups["assign"][i-1]
                        last_end=Decimal(prev["Task Start Time(us)"].strip())+Decimal(prev["Task Duration(us)"].strip())
                        require(all(last_end<=stamp(k) and stamp(k)+duration(k)<=stamp("prep") for k in AUX),(tag,i,"associate auxiliary"))
                    out.append({k:float(duration(k)) for k in names})
                blocks={k:sorted({int(r["Block Num"]) for r in groups[k][WARM:WARM+N]}) for k in names}
                device_rows[device]=dict(blocks=blocks, rounds=out, symbols={k:groups[k][WARM]["Op Name"] for k in names})
            records[impl]=dict(hash_checks=checks,device=device_rows)
    return raw

def aggregate(raw):
    summary={}
    for case,record in raw.items():
        agg=summary[case]={}
        for version,data in record.items():
            devices=list(data["device"].values())
            require(len(devices)==4 and all(len(d["rounds"])==N for d in devices),case)
            def core(r):
                return r["prep"]+r["assign"] if version=="dsl" else r["fused"]
            slow=[];minima=[];medians=[];inclusive=[]
            for rs in zip(*(d["rounds"] for d in devices)):
                slow.append(max(rs,key=core))
                minima.append(min(map(core,rs)))
                medians.append(median(map(core,rs)))
                inclusive.append(max(core(r)+sum(r.get(k,0) for k in AUX) for r in rs))
            main=sorted(map(core,slow))
            vals=dict(p50=median(main),p90=main[math.ceil(.9*N)-1],min_rank_p50=median(minima),median_rank_p50=median(medians),all_kernel_p50=median(inclusive),blocks=devices[0]["blocks"])
            if version=="dsl":
                vals.update(prep_p50=median(r["prep"] for r in slow),assign_p50=median(r["assign"] for r in slow),
                            aux_sum_p50=median(sum(r[k] for k in AUX) for r in slow))
            agg[version]=vals
    return summary

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board",type=Path,help="directory with csv/ and results/")
    parser.add_argument("--repeat",type=Path,help="independent repeated collection for the available cases")
    args=parser.parse_args()
    dest=ROOT/"rounds.json.gz"
    if args.board:
        raw=extract(args.board)
        with gzip.open(dest,"wt",encoding="utf-8") as stream: json.dump(raw,stream,separators=(",",":"))
    else:
        with gzip.open(dest,"rt",encoding="utf-8") as stream: raw=json.load(stream)
    result=aggregate(raw)
    output={"cases":result}
    supplement=ROOT/"repeat_rounds.json.gz"
    if args.repeat:
        repeat_cases = [case for case in CASES if (args.repeat/"results"/f"{case}-dsl").is_dir()]
        require(repeat_cases, "missing independent repeat samples")
        check=extract(args.repeat,repeat_cases,("dsl","candidate"))
        for case, group in check.items():
            for name, run in group.items():
                require(run["hash_checks"]==raw[case][name]["hash_checks"],"changed inputs or outputs")
        with gzip.open(supplement,"wt",encoding="utf-8") as stream: json.dump(check,stream,separators=(",",":"))
    if supplement.is_file():
        with gzip.open(supplement,"rt",encoding="utf-8") as stream: output["repeat"]=aggregate(json.load(stream))
    (ROOT/"summary.json").write_text(json.dumps(output,indent=2),encoding="utf-8")
    for case,versions in result.items():
        d,p,c=(versions[k]["p50"] for k in IMPLS)
        print(f"{case:17} DSL {d:9.3f} old {p:9.3f} PR {c:9.3f}   {(c/d-1)*100:+.1f}%")
