"""Recompute four-rank end-to-end comparisons from the accompanying JSON."""
import argparse
import gzip
import json
from html import escape
from pathlib import Path
from statistics import median

ap=argparse.ArgumentParser()
ap.add_argument('--board',type=Path)
args=ap.parse_args()
root=Path(__file__).resolve().parent
rawfile=root/'env1_launch_rounds.json.gz'
if args.board:
    data={}
    for path in sorted((args.board/'results').glob('*/*.json')):
        case=path.parent.name
        rank=int(path.stem.rsplit('-',1)[1])
        data.setdefault(case,{})[str(rank)]=json.loads(path.read_text())
    identity_lines=(args.board/'identity').read_text().splitlines()
    identity='\n'.join(line.split()[0]+'  '+('dsl-reference/moonep_plan.py' if line.split()[1].startswith('/') else line.split()[1]) for line in identity_lines)
    validation=(args.board/'confirm.log').read_text() if (args.board/'confirm.log').exists() else ''
    for path in sorted((args.board/'confirm-results').glob('*/*.json')):
        tag='confirm-'+path.parent.name
        rank=str(int(path.stem.rsplit('-',1)[1]))
        data.setdefault(tag,{})[rank]=json.loads(path.read_text())
    with gzip.open(rawfile,'wt') as f: json.dump(dict(rounds=data,identity=identity,validation=validation),f,separators=(',',':'))
else:
    with gzip.open(rawfile,'rt') as f: payload=json.load(f)
    data=payload['rounds'];validation=payload['validation']
def ph(v):return median(v)
def pct(x,y):return (x/y-1)*100
def ordered(x):return [x[str(i)] for i in range(4)]
head=['每卡 S / K / 总 E','路由','DSL 前 µs','当前 PR µs','候选 µs','DSL 后 µs','候选较 PR','较 DSL 前 / 后','候选快于 PR 的轮数']
rows=[]; host=[]; details={}
for s,k,e in [(1024,4,16),(8192,16,112)]:
    for route in ['balanced','skewed','extreme']:
        key=f'{s}-{route}'
        groups=[(f'{key}-before-dsl','dsl'),(f'{key}-paired-pro','pr'),(f'{key}-paired-pro','candidate'),(f'{key}-after-dsl','dsl')]
        if not all(g in data and len(data[g])==4 for g,_ in groups): continue
        runs=[[r[v] for r in ordered(data[g])] for g,v in groups]
        for rank in range(4):
            for field in ['top_sha','hashes','alternate_hashes']:
                assert all(r[rank][field]==runs[0][rank][field] for r in runs)
            assert len(runs[0][rank]['hashes'])==len(runs[0][rank]['alternate_hashes'])==5
        timings=[];subs=[];waits=[]
        for run in runs:
            assert all(len(v['wall_us'])==32 for v in run)
            wall=[];sub=[];wait=[]
            for i in range(32):
                v=max(run,key=lambda rank:rank['wall_us'][i])
                wall.append(v['wall_us'][i]);sub.append(v['submit_us'][i]);wait.append(v['return_wait_us'][i])
            timings.append(wall);subs.append(ph(sub));waits.append(ph(wait))
        b,p,c,a=map(ph,timings)
        tail=[sorted(row)[28] for row in timings]  # nearest-rank P90 for 32 rounds
        wins=sum(y<x for x,y in zip(timings[1],timings[2]))
        rows.append([f'{s} / {k} / {e}',route,*[f'{v:.1f}' for v in (b,p,c,a)],f'{pct(c,p):+.1f}%',f'{pct(c,b):+.1f}% / {pct(c,a):+.1f}%',f'{wins} / 32'])
        host.append([f'{s} / {k} / {e}',route,*[' / '.join(f'{n:.1f}' for n in v) for v in (subs,waits)]])
        details[key]=dict(dsl_before=b,pr=p,candidate=c,dsl_after=a,wins=wins,p90_us=tail,submit=subs,wait=waits,paired_delta_us=ph([y-x for x,y in zip(timings[1],timings[2])]))
assert len(rows)==6, len(rows)
def table(headers,rows):
    def row(t,elems):return '<tr>'+''.join(f'<{t}>{escape(val)}</{t}>' for val in elems)+'</tr>'
    return '<div><table><thead>'+row('th',headers)+'</thead><tbody>'+''.join(row('td',r) for r in rows)+'</tbody></table></div>'
numwin=sum(v['candidate']<min(v['dsl_before'],v['dsl_after']) for v in details.values())
numpr=sum(v['candidate']<v['pr'] for v in details.values())
title='环境 1 · MoonEP 四卡端到端对照'
style='body{font:16px/1.7 system-ui;color:#152f35;background:#fafbf8;max-width:1200px;margin:3em auto;padding:0 1em}h1,h2{color:#07554e}div{overflow:auto}table{border-collapse:collapse;background:white;font-variant-numeric:tabular-nums;white-space:nowrap}td,th{padding:.5em .75em;text-align:right;border-bottom:1px solid #bcc}th{background:#e0eeeb}a{color:#05665c}'
html=f'<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{title}</title><style>{style}</style><h1>{title}</h1><p>2026-12-01，环境 1，卡 4–7（同一 UB 互联组），PyPTO 使用 32 AIV，seed 42。PR !1118 为 9ae4dda，原版 DSL 源文件 SHA256 以 905f06db78dc 开头，运行包为 cannbot-dsl 0.8.4。每卡 S 为 token 数，每个 token 选 K 个专家，E 为四卡专家总数。balanced、skewed、extreme 来自同一输入生成器，分别对应均衡、倾斜和极端集中的路由需求。三种实现均以相同输入核对五项输出，并在更换输入地址、滚动 token 顺序后再对独立 golden 验数。</p><p>候选在 {numpr}/6 个场景低于当前 PR 的端到端中位数，在 {numwin}/6 个场景同时低于原版 DSL 的前后两次中位数。</p>'
html+=table(head,rows)
html+='<details><summary>查看 32 轮端到端 P90（µs）</summary>'+table(['场景','DSL 前','当前 PR','候选','DSL 后'],[[k,*[f'{x:.1f}' for x in v['p90_us']]] for k,v in details.items()])+'<p>每轮先取最慢卡，32 个数排序，P90 取第 29 个。首轮大网络 extreme 的候选 P90 为 496.4 µs，高于 DSL 后测 454.8 µs；中位数领先只适用于该统计量。</p></details>'
html+='<h2>比较方法</h2><p>每场景在同一设备组依次执行 DSL 前测、PyPTO 配对、DSL 后测。PyPTO 组在同一 Window、流和工作区上按轮交替 PR/候选、候选/PR。各实现预热 3 轮，测 32 轮；每次从 Python 调用前计至设备同步返回，先取四卡最慢，再取 32 轮中位数。百分比为候选耗时除以对照耗时减一。两次 DSL 独立起进程，没有逐轮配对。</p>'
if any(k.startswith('confirm-') for k in data):
    repeat=[]
    for case,v in details.items():
        combos=[('first-pro','pro'),('original-dsl','dsl'),('last-pro','pro')]
        measure={}
        for tag,impl in combos:
            runs=ordered(data[f'confirm-{case}-{tag}'])
            for i,r in enumerate(runs):
                x=r[impl]
                assert x['hashes']==data[case+'-before-dsl'][str(i)]['dsl']['hashes']
                assert x['top_sha']==data[case+'-before-dsl'][str(i)]['dsl']['top_sha']
                assert len(x['wall_us'])==len(x['event_us'])==32
            measure[tag]={k:median(max(z) for z in zip(*(r[impl][k] for r in runs))) for k in ('wall_us','event_us','marked_wall_us','submit_us')}
            measure[tag]['wall_p90_us']=sorted(max(z) for z in zip(*(r[impl]['wall_us'] for r in runs)))[28]
        v['confirm']=measure
        p0,ref,p1=[measure[tag]['wall_us'] for tag,_ in combos]
        repeat.append([case,*[f'{x:.1f}' for x in (p0,ref,p1)],f'{pct(p0,ref):+.1f}% / {pct(p1,ref):+.1f}%',' / '.join(f"{measure[tag]['event_us']:.1f}" for tag,_ in combos)])
    confirm_wins=sum(max(v['confirm'][k]['wall_us'] for k in ('first-pro','last-pro'))<v['confirm']['original-dsl']['wall_us'] for v in details.values())
    html+=f'<h2>反转顺序，独立进程复核</h2><p>每种实现重新创建进程、通信窗口和工作区，顺序为候选→DSL→候选。每组另测 32 轮。六组中有 {confirm_wins} 组的两次候选墙钟中位数都低于同批 DSL。stream event 列来自单独插 event 的调用，包含流空闲与提交排队，并非纯 kernel 时长。</p>'+table(['场景','候选前 µs','DSL µs','候选后 µs','前 / 后较 DSL','stream event µs（同顺序）'],repeat)
    html+='<details><summary>查看独立进程复核 P90（µs）</summary>'+table(['场景','候选前','DSL','候选后'],[[case,*[f"{v['confirm'][key]['wall_p90_us']:.1f}" for key in ('first-pro','original-dsl','last-pro')]] for case,v in details.items()])+'</details>'
    html+='<p>PR 原生 strict 回归：'+('通过' if 'PASS native-strict' in validation else '未通过')+'；trusted 回归：'+('通过' if 'PASS native-trusted' in validation else '未通过')+'。每组四卡、E=16、S=128、K=4、32 AIV，九轮路由变化，同时覆盖排队复用、流与 epoch 保护。strict 另验坏输入。</p>'
html+='<h2>性能变化发生在哪一层</h2><p>候选仅在当前 Plan 的 JIT 实例上复用已绑定的静态形状。每次调用比较所有张量的 shape/dtype，变化时回到完整绑定；JIT 仍校验实参、使用本次指针与 epoch、登记异常元数据并执行原设备 kernel。这是依赖当前框架内部绑定接口的隔离实验。提交时间包含运行时等待。</p>'+table(['输入','路由','提交 µs（DSL 前 / PR / 候选 / DSL 后）','返回至同步 µs（同顺序）'],host)+'<p>两个分量是分别取中位数。例如大网络 balanced 的主机提交时间由 291 µs 降到 209 µs，返回至同步完成由 109 µs 变为 108 µs。节省的时间集中在热启动的主机调用路径。</p>'
html+='<p><a href="env1_launch_rounds.json.gz">逐轮及源码哈希</a> · <a href="env1_launch_summary.json">汇总 JSON</a> · <a href="summarize.py">复算脚本</a> · <a href="plan_shape_binding.patch">候选与 PR 的完整代码差异</a> · <a href="four_rank_gap.html">环境 0 设备打点与原始基线</a></p></html>'
(root/'env1_launch.html').write_text(html)
(root/'env1_launch_summary.json').write_text(json.dumps(details,indent=2))
for row in rows: print(' | '.join(row))
