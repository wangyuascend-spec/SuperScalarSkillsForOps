# MoonEP Plan：环境 1 四卡验证与 PyPTO / cannbot DSL 逐函数对照

2026-12-02。对象是 UB_MEM 版 PyPTO PR !1118。下文先给纯设备 kernel 的验证结果，再从一条真实路由走进源码。函数清单同时支持从 PyPTO 查 DSL 和从 DSL 查 PyPTO。

**四卡上的两项设计差别直接影响读数。** PyPTO 在一个融合 kernel 里做跨卡通信、Count、Greedy、Tables、Prefix 和 Assign。DSL 先发射准备 kernel，再发射 Assign kernel。PyPTO 的 AIV 0 顺序给三个远端发需求行，其他 AIV 可提前 Count；DSL 按目标 peer 将发送分给多个 block，block 0 负责收齐。整段 kernel 的时长可以实测；从整段数值推不出某个 helper 单独花了多少时间。

- **对标版本**：[PyPTO !1118](https://gitcode.com/cann/pypto-gym/pull/1118) 即 `b4e6690869b43c66d337726b689d51dae9c94dd6`。[DSL 规划源码](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py) 对应 master 提交 `a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02`。核对时环境 1 安装的运行包为 cannbot-dsl 0.8.4，其运行样例使用的 plan、comm、context 三个源文件与该提交逐字节一致。
- **对照范围**：PyPTO 算子目录 4 个 Python 文件共 33 个函数或方法（含嵌套绑定函数和属性）；DSL 的 moonep_plan.py 共 34 个函数或方法（含可选 AOT 入口）。末节另列本条链路相关的 14 个 DSL 通信、上下文函数。表中明确哪些函数在本次四卡默认配置使用，哪些属于 strict、单卡、后备或 AOT 路径。
- **输入与计时**：四卡每卡相同 S、K，每个进程用同一种子生成全组 topk，截取本 rank 的 topk 并用本地 bincount 得到 tpe。PyPTO 使用 32 AIV、默认可信输入路径；固定种子 42。仅使用设备 msprof 的 `Task Duration(us)`。每轮取四卡本次融合 kernel 时长的最大值，再跨 32 轮取 P50 或 P90。核内等待计入，宿主提交、JIT 和设备发射前的空档不进入该时间。

## 环境 1 的真机结果

**4–7 卡组第一批六个场景全部通过。** 验证分正序 A、反序 B，每种输入均独立启动四个进程。共获得 8/12 组有效数据、1,024 条设备 kernel 记录（8 组 × 32 轮 × 4 卡）。每次启动另有 3 次预热和最后 1 次复用检查，均从计时中剔除。

**精度**：每卡对五项输出做哈希复核，并用独立 CPU 参考核对累计边界、副本清单和路由项 VID，检查两个零占位和 PR 的 status。测完再复用同一个 plan 核对输出。所有有效样本的输入及五项输出均和同一设备环境、同一 DSL 源码的既有实测记录按 rank 匹配。本轮仅重新发射当前 PR，DSL 用于功能和源码对照。

各列单位为 µs。每轮先取四卡融合 kernel 用时最大值，再跨轮取分位数。A、B 使用相同的种子 42；每种规格均为每卡的 S、K 和全组总 E。

| S / K / E | 输入分布 | A：P50 | B：P50 | A：P90 | B：P90 |
|---|---|---:|---:|---:|---:|
| 1024 / 4 / 16 | balanced | 64.58 | — | 142.27 | — |
| 1024 / 4 / 16 | skewed | 52.31 | — | 145.65 | — |
| 1024 / 4 / 16 | extreme | 55.21 | — | 241.74 | — |
| 8192 / 16 / 112 | balanced | 110.17 | — | 169.66 | — |
| 8192 / 16 / 112 | skewed | 147.59 | 152.12 | 258.97 | 712.92 |
| 8192 / 16 / 112 | extreme | 93.12 | 106.88 | 186.40 | 265.58 |

### 队列任务与可用样本

- 初次任务 `task_20261202_101926_180500013443` 自动获配 0–3 卡。12 次独立启动中 10 次在 HCCL 初始化报 `HcclAllGather ret 2`，另两次小网络 skewed、balanced 通过。上表只用物理 4–7 卡，以保持卡组一致。
- 4–7 卡任务 `task_20261202_102424_18971401067`，退出码 7，其中 7 次独立启动通过。B 批大网络 skewed 在 HCCL 初始化报 ret 15，此次启动未产生有效 kernel 测量。
- 4–7 卡任务 `task_20261202_102933_209388425636`，退出码 7，其中 1 次独立启动通过。定向补跑的大网络 skewed 通过。随后大网络 balanced 在 HCCL 初始化再次报 ret 15，流程按约定停止；B 批三个小网络输入未启动。

— 表示这次补测没有该批的有效样本。

### 在环境 1 复核卡间等待

用各卡自己的设备时钟，测量前置 HCCL allReduce 完成到该卡 MoonEP 开始的间隔。同轮中取四卡间隔的最大值减最小值，再和当轮最慢卡的 kernel 时长做 32 轮 Spearman 等级相关。前置间隔仅用于定位。各卡的 allReduce 可在不同时刻结束，不能从 kernel 时长里扣掉这个跨度。

| 输入（S-路由） | 最快卡 P50 A/B（µs） | 同轮最慢减最快 P50 A/B（µs） | 前置间隔跨度 P50 A/B（µs） | 与最慢卡时长的相关系数 A/B |
|---|---:|---:|---:|---:|
| 1024-balanced | 31.6 / — | 32.7 / — | 29.7 / — | 0.99 / — |
| 1024-skewed | 18.0 / — | 34.5 / — | 33.6 / — | 0.98 / — |
| 1024-extreme | 18.0 / — | 37.5 / — | 37.0 / — | 0.98 / — |
| 8192-balanced | 87.4 / — | 23.1 / — | 22.8 / — | 0.98 / — |
| 8192-skewed | 116.9 / 116.5 | 30.8 / 35.7 | 29.1 / 40.4 | 0.97 / 0.99 |
| 8192-extreme | 62.0 / 61.9 | 31.0 / 44.7 | 31.9 / 46.3 | 0.97 / 0.98 |

所有有效组的相关系数范围是 **0.97 至 0.99**。例如大网络 balanced 第 A 批第 20 轮，物理卡 5 在本卡前置操作结束后间隔 254.21 µs 启动，kernel 用时 87.10 µs；卡 7 间隔 228.81 µs，kernel 用时 110.17 µs。卡 7 少隔约 25 µs 启动，其设备 kernel 多花约 23 µs。该样本取本批最慢卡时长最接近 P50 的一轮。

本次四卡证据支持环境 0 观察到的机制：各进程进入融合 kernel 的节奏不同，会改变先进入的卡在 kernel 内的等待。整段耗时和相关系数无法分别给出 Window barrier、等 epoch、卡内同步花掉的微秒数，没有据此给单个函数标注耗时。

[下载本次逐轮逐卡设备记录](env1_rounds.csv.gz) · [六场景汇总及每组对应的作业号](validation.json) · [此前同机 DSL 采集归档](https://github.com/wangyuascend-spec/SuperScalarSkillsForOps/tree/main/pipeline_json/2026-12-02/moonep-kernel-time)

## 用小网络 balanced 穿过各阶段

以下是上述输入生成器在 R=4、每卡 S=1024、K=4、E=16、seed=42 时 **rank 0** 的实际数据。用独立 CPU 参考重建，并对照此前同机保存的每个 rank 的输入及 VID 输出哈希。

1. **输入与交换。** 第 0 个 token 选择专家 `[6,3,0,7]`。rank 0 的 tpe 是 `[253,262,245,238,271,255,264,255,272,254,257,254,228,270,269,249]`，总和为 4096。本卡将这 16 个 int32（64 B）发给其余三个 rank，自己也保留一份。每张卡收齐相同的 `dem[4,16]`，其中第 0 行就是这份 tpe。
2. **本卡 Count。** PR 将每卡 4096 个路由项切成 16 块，每块最多 256 项。第 0 块的计数为 `[16,16,18,15,20,12,17,18,11,24,11,22,11,10,19,16]`。例如专家 6 在首块出现 17 次、全卡出现 264 次。Count 处理本卡 topk；这些首块计数不需要发送给其他卡。
3. **Greedy 和 Tables。** Greedy 按全组需求调配服务配额。在这个样例中有 3 个专家拆到多个目的 rank，PR 走 mode 1。四张卡的副本清单依次为 `[4,-1,-1,-1]`、`[13,-1,-1,-1]`、`[5,-1,-1,-1]`、`[-1,-1,-1,-1]`。rank 0 的累计边界 `cu=[993,2011,3016,4058,4096,4096,4096,4096]`：home 四槽合计 4058 项，副本槽接收专家 4 的 38 项，最后的 4096 等于本卡目标容量。
4. **Prefix 和 Assign。** Prefix 为拆分专家算出本卡以及前面各 chunk 在全组配额中的起点。Assign 逐项生成目的槽位。第 0 个 token 的虚拟专家编号为 `[10,3,0,11]`。例如专家 6 由 rank 1 的 home 槽 2 服务，因每卡有 8 个虚拟槽，VID 为 `1×8+2=10`。

### 对着代码看两卡时间为什么可能不同

PyPTO 四卡路径首先让所有 AIV 调用 `pld.barrier(win)`（multi 第 64 行）。AIV 0 在第 83–84 行向各远端依次执行下面两句；第 89–92 行逐个等待对方的轮号。

```python
pld.put(data, tile, [me, 0], peer)
pld.notify(ready, peer, epoch)
# 收齐远端时调用
pld.wait(received, epoch, cmp=pld.Cmp.GE)
```

DSL 的发送入口在第 211–218 行，`block_id < rank_size` 的多个块进入 `_exchange_put_peer`，其中每个块跳过自身 peer。block 0 还进入 `_exchange`：先放本地行，再用 `spin_u32_ge` 等三个远端槽。两端都实际等待远端输入。PyPTO 较早启动的一卡可以在整次融合 kernel 的计时范围内多等；仅有本次 kernel 的起止时间，无法把这段等待精确归给入口 barrier 或某个远端信号。

### 这六种输入在代码里分别走哪条路

balanced 在全部 E 个专家中随机选 K 个不重复专家；skewed 将专家池缩至 `max(K,E/4)`；extreme 让所有 token 始终选 `[0,…,K−1]`。**算子的 mode 由配额决定**。下表从输入和参考 VID 解码出每个真实专家在哪些 rank 有非零份额，并核对四卡 VID 哈希；本次 kernel 计时未额外插桩读取内部 mode。

| 每卡 S / K / 总 E | 路由 | 有正远端配额的专家数 | 分布在多卡的专家数 | mode | PR 本轮后半段 |
|---|---|---:|---:|---:|---|
| 1024 / 4 / 16 | balanced | 3 | 3 | 1 | Tables + Prefix，随后小 E SIMD 投影和单线程慢路由 |
| 1024 / 4 / 16 | skewed | 3 | 0 | 2 | Tables + 固定 VID 查表 |
| 1024 / 4 / 16 | extreme | 3 | 0 | 2 | Tables + 固定 VID 查表 |
| 8192 / 16 / 112 | balanced | 3 | 3 | 1 | Tables + 宽前缀，随后每核 64 线程的按块 VID 分配 |
| 8192 / 16 / 112 | skewed | 22 | 3 | 1 | 同一 E112 专用实现；输入改变了迁移、整专家落位和跨段的分布 |
| 8192 / 16 / 112 | extreme | 12 | 0 | 2 | Tables + 固定 VID 查表 |

对小规格，skewed 的候选池为 `max(K,E/4)=4`，每个 token 恰好选中全部四个候选，只有次序可能随 token 改变；extreme 则连次序也固定。两种输入产生相同类型的配额，因此都走 mode 2。大规格的 skewed 候选池有 28 个专家，每个 token 只选其中 16 个，这次实际有 3 个专家跨卡拆分，转入 mode 1。mode 0 在当前源码中存在，以上六组输入没有覆盖。

mode 0 只使用 home 槽。mode 2 存在远程服务，但每个专家仍只有一个有效目的地。两者都可直接映射 VID。mode 1 有跨 rank 拆分的专家，需要计数前缀来确定每一份路由占用哪一段。

## 入口、通信和核内调度的逐函数对照

本节用 `multi` 指 PyPTO 的 `moonep_plan_latest_pro.py`，用 `local` 指 `moonep_plan_local_latest_pro.py`，用 `DSL` 指实测快照的 `samples/mc2/moonep/moonep_plan.py`，用 `ctx` 指同目录的 `moonep_context.py`。表内数字均为源码行号。一个 rank 对应一个进程和一张卡，一个 AIV 是卡上的一个向量核，核内 SIMT 线程数另计。

| PyPTO 定义 | 对应 DSL 定义 | 输入、输出和实现差异 |
|---|---|---|
| [`multi:394–437 LatestDistributedPlan.__init__`](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_latest_pro.py#L394) | `ctx:485 create_moonep_context`、`ctx:233 MoonepContext.__init__`，`DSL:970 _plan_chunking`、`990 _pfx_block_count`、`1007 _plan_blocks`、`1155 _ws_tables`、`1176 _ws_layout`、`1295 moonep_plan` | PyPTO 在构造时固定通信组、R/E/S/K、worker 数、设备和流。先分配独立工作张量，再建每 rank 一行的 Window 和 R 个信号槽；R=1 走本地 kernel。DSL context 在构造时准备通信工作区和连接，调用 plan 时按规格分配/复用规划工作区。DSL 将中间表切成同一扁平区的视图，PyPTO 持有各自的 Tensor。 |
| [`multi:351–372 _plan_kernel`](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_latest_pro.py#L351) | `DSL:1230–1268 _get_plan_program`、`166–184 _PlanKernel.__init__` | PyPTO 为每个 plan 浅拷贝 JIT 对象，包装它的运行时形状绑定；框架缺少相应内部属性时直接返回原对象。DSL 的进程级缓存存已编译 program，键为 (S,K,E,R,驻留核数上限)，kernel 构造器固化 phase 和分块参数。两种缓存处于不同层次。 |
| [`multi:361–369 _plan_kernel.bind_if_changed`](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_latest_pro.py#L361)（闭包） | 最接近 `DSL:1242–1246 _get_plan_program` 的命中分支 | PyPTO 只记本实例上次的绑定。遍历形状签名列出的 tensor 参数，比较形状和 dtype；非 Tensor 取参数类型。变更时调用原始 bind，命中直接返回先前绑定。该键没有数据地址，epoch 等实际发射参数仍逐次传入。这段在 host 执行。 |
| [`multi:440–441 LatestDistributedPlan.epoch`](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_latest_pro.py#L440)（只读属性），递增在 `443–458` | `ctx:431–440 next_barrier_epoch`，调用点 `DSL:1361` | PyPTO 的轮号属于 plan 实例，锁内把初值 0 增为 1，以 int64 标量传给设备并有回绕保护。DSL 使用进程内共享的单调计数，每轮建一个 int32 设备 flag，供通信发送。双方要求各 rank 按相同的集体调用顺序推进。 |
| [`multi:443–461 LatestDistributedPlan.__call__`](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_latest_pro.py#L443) | `DSL:1295–1396 moonep_plan`、`1016–1121 _moonep_plan_host` | 输入都是本卡 `tpe[E]` 和 `topk[S,K]`。PyPTO 检查构造流、设备、形状、int32、连续性，拒绝并发复用，以既有 workspace 发射一次。DSL 展平 topk、检查范围、clamp 安全输入，生成本轮 flag，调用 program 并记录跨流事件。DSL 将一部分错误检查延迟至后继调用。两者的公开输出契约见下文。 |
| [`multi:26–348 moonep_latest_kernel`](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_latest_pro.py#L26) | `DSL:186–248 _PlanKernel.__call__` 及其 `_exchange_put_peer`、`_exchange`、`_count`、`_greedy_all`、`_tables_loop`、`_pfx`、`_assign`；分阶段发射由 `DSL:1016` 控制 | PyPTO 在同一融合 kernel 内完成本轮通信和规划。四卡 DSL 使用两个同类 kernel 实例，phase 0 完成准备，phase 1 完成 Assign。两个实现都把本地 Count 与部分交换/规划工作放到不同 AIV，使其可重叠。分工和同步点详见下一节。 |
| [`local:23–136 moonep_local_latest_kernel`](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_local_latest_pro.py#L23) | DSL 单 rank 的 context 使用 `ctx:288–290`、`317 marshal_single_rank_ctx`；plan host 按 `DSL:1029–1051` 的小 R 路径派发 | PyPTO 有独立的 R=1 设备入口。AIV 0 用 `_pad_tpe`、`_unpad_dem` 填本地 dem，无 Window；随后计算 Greedy、发布结果、映射 VID。合法单 rank 输入只有 home 目的地，trusted 模式走 mode 0。DSL plan 文件没有同名独立的 R=1 kernel。本节说明源码分支，环境 1 本次验证为四卡。 |
| [`multi:463–472 LatestDistributedPlan.close`](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_latest_pro.py#L463) | `ctx:310–314 MoonepContext.close` | PyPTO 锁住实例，同步设备后关闭 Window、标记已关闭。DSL 对已建的通信连接执行 disconnect 并置空，工作区依张量引用释放。这两项均在 plan kernel 计时之外。 |

### 返回值、合法输入与跨轮复用

令 `N=S×K`，`epn=E/R`。按返回顺序，前五项为 `dst_n`（N 个零）、`cu_seqlens[2×epn]`、`experts_to_copy[R,epn]`、`src_n`（N 个零）、`vtopk`。PyPTO 返回 `vtopk[N]` 和额外的第六项 `status[1]`，DSL 将同一顺序的 VID 数据视为 `vtopk[S,K]`，返回五字段的 `MoonepPlan`。校验第五项时要展平或还原形状；前五项数值可逐元素对齐，调用者仍需处理这个接口差异。两边的两个零占位均复用同一存储。PyPTO 的输出缓冲区随 plan 实例复用，跨轮保留结果需要先复制；DSL 每次调用单独分配包住 cu、复制清单和 vtopk 的 `gm_io`，中间 workspace 按形状复用。源码见 `multi:418–435, 458–459`、`DSL:1221–1227, 1271–1292, 1348–1372`。

PyPTO 默认 `validate_inputs=False`，要求每个 rank 的 tpe 与本卡 topk 匹配、每行 K 个专家合法且唯一；strict 模式额外用设备 VF 检查。DSL 的公开包装会判断 topk 是否越界并 clamp，延迟检查 `bad_topk` 和容量。它的这组操作与 PyPTO strict 中的逐 token 重复专家检查、直方图一致性检查不是一套接口。仅计两个 DSL 规划 kernel 的耗时也不包含由公开包装另行发射的辅助设备任务。源码见 `multi:375–392, 256–285`、`DSL:1315–1345, 1388–1396`。

### 一轮四卡作业怎样从入口走到最后一个 VID

| 顺序 | PyPTO 的核、数据和代码 | cannbot DSL 的核、数据和代码 |
|---|---|---|
| 1．复用工作区 | trusted 第一次调用由各核分区清零占位；每轮所有 AIV 进入 `pld.barrier(win)`，保护上一轮的 Window 数据。见 `multi:60–65`。 | 零占位按 N 缓存。四卡 phase 0 进入发送和收集逻辑，PlanKernel 入口没有对应的跨 rank Window barrier。建连时的 `dist.barrier()` 在 context 初始化，不能计作每次 plan 的入口同步。见 `DSL:211–229, 1221–1227` 和 `ctx:274–287`。 |
| 2．按源 rank 交换需求行 | AIV 0 将本卡 tpe 从 GM 载入 UB tile。E 已按 8 元素对齐且整个矩阵 ≤32 KiB 时，顺序向各远端 `put` 本行并 `notify(epoch)`，用一次 self-put 填本地行；仅等其他 rank 的信号。随后整矩阵 `get` 到 UB，再 `store` 到本地 dem。两种四卡规格（E=16、112）都满足该分支。通用分支会按需补齐、逐行收取并去 padding。见 `multi:65–123`。 | `_exchange_put_peer` 由不同 block 按目的 peer 跨步分摊，跳过本 rank，取输入 GM 地址，调用 `ub_write` 发 tpe、`ub_flag_write` 发 epoch。`_exchange` 在 block 0 通过 UB 拷贝本地行、等待其他 rank 的通知槽 ≥ 本轮 epoch，然后将 dem 整体读入 UB，再写入 GM 工作区。见 `DSL:211–218, 252–315`。 |
| 3．Count 与 Greedy | trusted 多核时 AIV 1…31 可提前处理本卡 topk，AIV 0 专做交换和 Greedy。逻辑块 256 个**路由项**，Count 由 64 个核内线程向每核共享 UB 直方图做原子加，再写 GM。E16 小网络在 AIV 0 用 scalar 决策并以 64 线程发布；E112 大网络走专用 `_stage_zero_e112[64]`，其余 UB 容量内的形状走 `_stage_zero_ub[1]`，超 96 KiB 走 GM 路径。见 `multi:124–258`。 | phase 0 中 `block_id < token_blocks` 的块做 Count，含 block 0；该核先准备交换，再 Count，再 Greedy。其他核可同时 Count。运行时的全局需求矩阵喂给 block 0 的 `_greedy_all`。见 `DSL:211–232, 319–336, 443`。 |
| 4．同步和分支 | 所有 AIV 在 `multi:264` 第一次卡内同步。mode 0（活跃专家仅 home）直接用 home VID；mode 2（有专家整移，每专家仍只有一个服务 rank）用稳定表和 fixed VID；两条路径各一次显式卡内 `sync_all`。mode 1（至少一个专家拆分）生成表和前缀后在 `multi:301` 第二次同步，再按路由项顺序分配。strict 在 `multi:277` 使用另一处第二次同步。各核内部的 `syncthreads`、流水事件与入口 Window barrier 另计。 | 四卡 phase 0 在 Greedy 和 Count 后执行 `global_sync_all()`，然后生成 Tables/Pfx，再执行一次 `global_sync_all()`；phase 1 是同一 program 在同一流发射的后续 Assign kernel。DSL 无 PyPTO 同款设备全局 mode 0/1/2 决策，固定和拆分专家由前缀/Assign 路径处理。见 `DSL:231–248, 1016–1051, 1113–1121`。 |
| 5．写最终 VID | mode 1 的 E16/N4096 路径先 SIMD 投影固定 VID，再压缩和处理需查段的路由项；E112/N131072 调用 `_assign_chunk_vid[64]`；其他规格走 `_assign_partition`。融合 kernel 最后做流水完成和 DDR 屏障。见 `multi:287–348`。 | `_assign` 把逻辑块按 token block 编号跨步分配，`_assign_chunk` 消费固定 VID 和多段表；发生段变化时调用 `_relocate` 得到对应 VID。见 `DSL:812, 829, 934`。 |

PyPTO 构造时分配的逻辑块数是 `ceil(N/256)`，小网络 16 块，大网络 512 块。32 个 AIV 是全 kernel 的发射数；Count 中能分到工作量的核数还受块数和 512 B 写区归属约束。DSL 则用 `_plan_chunking` 同时选择每块路由项数和 token block 数，并以 `_pfx_block_count` 单独选择专家前缀的核数。环境 1 同版本记录的驻留上限为 56；小网络 chunk=128、32 个 chunk、32 个 token block、16 个 Pfx block，因此准备/Assign 各发射 32 核；大网络 chunk=1024、128 个 chunk、32 个 token block、56 个 Pfx block，因此准备发射 56 核、Assign 发射 32 核。PyPTO 两种规格均使用 32 核。核内线程数与这两组 block 数分别描述不同层级。

## 计算部分逐函数对照

以下用 **Stages** 指 `moonep_plan_stages_pro.py`，**SIMD** 指 `moonep_plan_assign_simd.py`，**主核** 指 `moonep_plan_latest_pro.py`，**DSL** 指 `samples/mc2/moonep/moonep_plan.py`。行号指各自固定版本的函数定义或调用点。PyPTO 的 `helper[64](...)` 在当前 AIV 上运行一个 64 线程的 SIMT 向量函数；全卡启动多少个 AIV 由外层 launch 决定。本节覆盖 Stages 的全部 23 个定义和 SIMD 的全部 2 个定义。

### 从哪份数据算起

一张卡有 `N=S×K` 个路由项。对本卡的第 `c` 个连续路由块，`counts[c,e]` 表示其中出现了多少次专家 `e`。沿所有块求和才是本卡的 `tpe[e]`。Exchange 收集出所有来源的 `dem[src,e]`。**Count 读本卡的 topk；Greedy 读全体来源的 dem**。例如同一专家在本卡前两块分别出现 2、3 次，第二块内第一次遇到它时，本卡前面已出现 2 次。再加上排在本卡之前的来源卡对它的需求量，才得到本条路由在该专家全局配额中的序号。Prefix 算出这些起点，Assign 用序号找目的卡和槽位。

### Count、输入检查和通信行格式

| PyPTO 函数 | DSL 对应实现 | 输入、输出和执行差别 |
|---|---|---|
| [`_count_partition_trusted` · Stages L514](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L514) | DSL L319 `_count`；L338 `_count_vec`、L424 `_count_scalar` 二选一 | **本轮可信路径**。每个块含至多 256 个本卡路由。64 个线程清本 AIV 的共享 UB 直方图，每个线程跨步读 topk，合法编号执行 `atomic_add(hist[0,e],1)`，再把整行写入 GM 的 `counts[c,:]`。块内线程同步保障清零、计数、读回和下一块复用的顺序；同一个计数行只由一个 AIV 产出。DSL 将 topk 搬进 UB，小规格用单线程累加；大规格先给 int32 高字节设哨兵，再按字节解交织、分组 SIMD 直方图、扩位写出。 |
| [`_count_partition` · Stages L27](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L27) | DSL L319–441 的计数职责；无对应的逐项清两份输出步骤 | **严格检查路径**。先清本 AIV 所有 GM 计数行，合法编号直接原子加到 GM `counts[c,e]`，并清 `out[i]` 和 `zero[i]`。可信路径使用上一行的 UB 版本。 |
| [`_validate_tokens` · Stages L437](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L437) | DSL 入口 L1342–1344 的范围检查、标记和 clamp 部分对应 | 严格模式下 64 线程处理本卡 token，每个 token 检查 K 个专家的上下界和重复项，写 `validation[token]`（2 越界、3 重复）。DSL 在 Python 入口发起张量算子检测越界并产生安全编号，未找到相同的重复项设备检查。本轮 PR 默认关闭该 helper。 |
| [`_check_counts` · Stages L459](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L459) | DSL 规划源码中无对应的本地直方图一致性复算 | 严格模式全部 AIV 发起 helper，实际工作在 AIV 0 的 64 线程内完成。归并 `validation`，然后逐专家核对 `sum_c counts[c,e] == dem[me,e]`，写 `errors/hist_error`；主核 L279–285 据此允许 Assign 或设置错误码 5。 |
| [`_pad_tpe` · Stages L499](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L499) | DSL L285 `_exchange_put_peer` 使用 `E×4` 实际字节，没有此单独 helper | 如原始 E 与传输行宽不同，1 线程将本卡有效值复制进对齐行并补零。E=16、112 已按 8 个 int32 对齐，本轮多卡发送直接加载本卡 tpe。 |
| [`_unpad_dem` · Stages L507](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L507) | DSL L252 `_exchange` 的有效区域拷贝，尤其 L281–282 | 从对齐的临时矩阵逐行、逐专家拷回逻辑 `dem[R,E]`。多卡默认快路径在主核 L79–100 一次读取整个对齐矩阵；本轮两规格都满足该条件。单卡等其他路径仍可单独调用此 helper。 |
| [`_zero_partition` · Stages L889](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L889) | DSL L1221 `_zero_placeholder` | 128 线程/核按路由位置分摊，清 `dst_n/src_n` 共用的占位存储。可信模式在首次 epoch 初始化，以后复用。DSL 按行数缓存 `torch.zeros` 张量。稳定态的 32 轮排除了首次初始化。 |

四卡、32 AIV 时，可信 Count 的入口在主核 L124–132。AIV 0 承担通信、Greedy；AIV 1–31 获分配 Count 工作，实际有活取决于块数。小规格 N=4096，PR 为 16 块，物理计数行宽为 128 个 int32（逻辑 E=16），每个块占一个 512 B 行，AIV 1–16 各做一块。大规格 N=131072，PR 为 512 块，行宽 112 个 int32，每 8 行组成一个归属同一 AIV 的组，共有 64 组分给 31 个 AIV。DSL 的块宽由 `_plan_chunking`（L970）决定；环境 1 的同规格分块记录为小规格 32 块×128 路由、大规格 128 块×1024 路由。因此两边统计的是同一条路由序列，**内部 counts 行的边界不同**，逐元素验收应对齐最终输出。

### Greedy、配额和 mode 发布

`rem[e,r]` 是目的卡 r 给专家 e 承担的路由数；`order[e,r]` 记服务顺序，0 未登记，1 为原属卡 home，≥2 是依创建次序登记的副本。两者含义不同，已登记的原属卡也可能剩余配额为 0。`loads[r]` 是本轮方案在目的卡 r 上的总负载，UB 版本为 `ub_loads[0,r]`。每个专家的原属卡是 `e // epn`，其中 `epn=E/R`。

| PyPTO 函数 | DSL 对应实现 | 输入、输出和执行差别 |
|---|---|---|
| [`_serial_init` · Stages L8](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L8) | DSL L443 `_greedy_all` 内 L461–480 | 以专家为单位汇总所有来源的需求，清 `rem/order`，把总量和首个段登记到 home。PyPTO 用于 GM 后备路径；DSL 在 UB 由 32 线程分摊初始化。 |
| [`_single_home_greedy` · Stages L359](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L359) | DSL L443 `_greedy_all`、L550 `_warp_extreme_idx`、L578 `_warp_min_source_idx`、L603 `_greedy_round_warp` | GM 后备路径在单线程内计算各卡负载和平均容量，至多 R 轮选最重/最轻卡，从源卡自有专家中依次选剩余需求最大的搬到目的；相等时升序先遇优先。写回 `rem/order/loads`。DSL 用 warp 规约选下标，并显式维护 `rhome` 和目的与来源兼容条件；PyPTO 以“选轻卡，每轮填至容量”的串行规则组织。 |
| [`_stage_zero` · Stages L416](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L416) | DSL L443 `_greedy_all` 的初始化和迁移；额外错误路径无完全对应 | GM 后备的严格入口。检查 dem 每行非负、行和等于 N，通过后调用 `_serial_init` 与 `_single_home_greedy`。 |
| [`_rebalance_home_ub` · Stages L549](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L549) | DSL L550、578、603 的三个 warp helper | 在 UB 上完成真正的配额迁移循环。每轮取最重源/最轻目的，按 `min(该专家在源的余量, 目的尚缺的量)` 迁移；首次复制时分配段序，更新两卡负载。DSL 将候选选择交给 warp，为每个专家指定更新它的 lane；PR 的这个 helper 串行决策。 |
| [`_single_home_greedy_ub` · Stages L596](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L596) | DSL L481–529，归入 `_greedy_all` | 对 UB `rem` 按目的卡求和得到 `ub_loads`，算 `cap=总量//R` 后委派给 `_rebalance_home_ub`。这是通用 UB 路线用的包装；E112 专用入口自行计算负载后直接调 L549。 |
| [`_stage_zero_e112` · Stages L612](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L612) | DSL L443 `_greedy_all` | **R=4、E=112、N=131072 的可信路线**：AIV 0 的 64 线程分摊初始化和负载计算，由线程 0 执行 `_rebalance_home_ub`，随后以各线程的专家判定归并 mode。产生 UB `rem/order/loads` 和设备端 mode 字。 |
| [`_stage_zero_ub` · Stages L674](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L674) | DSL L443 `_greedy_all` | 通用 UB 路线，用 1 个 SIMT 线程初始化、调用 L596、在可信模式分类 mode，在严格模式检查 dem。四卡小规格实际走主核 L144–247 的内联 scalar 决策；与这个 1 线程 helper 是不同代码入口。 |
| [`_publish_greedy` · Stages L727](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L727) | DSL L530–547（含 L658 `_fill_cu_seqlens` 的调用） | 64 线程 VF，AIV 0 分摊 UB→GM 的 `rem/order/loads` 发布。mode 0 顺带写全 −1 的副本清单和本卡 `cu`；mode 2 按实际目的卡及副本槽预编码 `fixed[e]`。DSL 在 Greedy 内算 `cu`、标记专家 VID，并用 `mem_copy` 发布 `rem/order/rhome/vid/cu`。 |
| [`_stage_zero_legacy_mode` · Stages L774](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L774) | DSL L443 `_greedy_all` 中的规划、发布职责 | 当主核 L134–138 计算出的 UB Greedy 工作集超过 98,304 B 时，使用 GM 上的后备方案。严格模式调用 L416，可信模式调用 L8、L359，并为 mode 0/2 生成相应结果。DSL 在主机 L1333–1339 有独立的 UB 预算检查。 |

mode 是读完需求矩阵后由真实配额决定的。**mode 0** 表示所有有正配额的专家均留在 home；**mode 2** 表示发生了远端放置，但每个有需求的专家只在一张卡有正配额；**mode 1** 表示至少一个专家由多张卡分担。DSL 也区分每个专家是否注册过副本、每个 chunk 的专家配额是否跨段，但没有与上述三值 mode 一一对应的整核分派。`balanced/skewed/extreme` 是输入生成方式，不等于 mode 编号。

### Tables、Prefix 和 Assign

`jrep[dst,e]`/DSL 的 `rep_slot` 用于找到目的卡上的压缩副本槽。`etc[dst,j]`（DSL 的 `experts_to_copy`）反向记这个槽对应哪位专家。`cu` 是**本目的卡**各槽分配量的累计和。`fixed[e]>=0` 允许直接使用固定虚拟 ID，负值标记需进一步定位。虚拟 ID 的编码为 `dst*(2*epn)+slot`，其中本地槽位于前半段，副本槽位于后半段。

| PyPTO 函数 | DSL 对应实现 | 输入、输出和执行差别 |
|---|---|---|
| [`_tables_partition` · Stages L69](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L69) | DSL L687 `_tables_loop`、L692 `_tables`、L706 `_fill_rep_copy` 与 L658 `_fill_cu_seqlens` | 严格模式的 Tables，4 线程 VF 按受同一 AIV 管理的 rank 行工作，填 `jrep/etc`、本卡 `cu` 并清 `status`。DSL 在 Tables 时只需扫描目的卡记录的远端 home 的 epn 个专家，`rep_slot` 行仅 epn 个槽；PR 扫所有 E 个专家，`jrep` 行为 E。 |
| [`_tables_partition_stable` · Stages L839](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L839) | DSL L687、692、706、658 | 可信模式 1/2 使用同一建表规则，保留已发布的 mode 字供各核读。两组规格 R=4，按 512 B 归属分组，四行落入同一组，AIV 0 的 4 线程各管一行。 |
| [`_prefix_partition` · Stages L112](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L112) | DSL L726 `_pfx`、L742 `_build_pfx_row` | 为动态专家生成源排序、chunk 前缀和配额段终点。Pro 单独存本卡之前的来源前缀 `dpre[e]` 与本卡块前缀 `pcnt[e,c]`，Assign 时相加；DSL L794 将两者的和直接写入 `pcnt`。在 R4/E112/512 块时，对真正拆分的专家由一个 warp 扫描整行：32 lane 各处理 16 个块后用 shuffle 合并；全部迁到单一目的的专家可直接编码进 fixed。 |
| [`_assign_home_partition` · Stages L829](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L829) | DSL L533–541 的冷专家映射加 L829 `_assign_chunk` 的直达分支 | mode 0。各 AIV 用 128 SIMT 线程按扁平路由位置步进，直接写 `(e//epn)*(2*epn)+e%epn`。不读取 counts/Prefix。DSL 共用通用 Assign 入口。 |
| [`_assign_fixed_partition` · Stages L880](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L880) | DSL L829 `_assign_chunk` 的单目的 VID 投影；登记过副本者另可能走其 L845–874 专家/块判定 | mode 2。先由发布阶段算出 `fixed[e]`，128 线程直接写 `out[i]=fixed[topk[i]]`；也不读取 counts/Prefix。 |
| [`_assign_projection` · SIMD L11](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_assign_simd.py#L11) | DSL L829 `_assign_chunk` 中 L875–903 的 SIMD gather、压缩位置 | mode 1、小 E16 特化。按 4 组 ×64 个 int32 从 UB 的全局专家 fixed 表 gather 出 VID，把负值对应的路由偏移有序压缩到 `slow` 并写 `count`。有效长度 mask 保护不足 256 项的尾块。DSL gather 的是**本 chunk 再判定之后**的 `ub_vid_chunk`，所以进入慢路径的条件细度不同。 |
| [`_assign_compacted_chunk` · SIMD L95](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_assign_simd.py#L95) | DSL L904–931 的慢路由遍历、L934 `_relocate` | mode 1、小 E16 特化的后半段。单 SIMT 线程按刚才保留下来的原顺序处理 slow 索引；按专家维护 UB 的 `pos/end/vid`，跨段时线性找首个 `pos<ord_end` 的段，再原位回填输出。DSL 通过在 UB 上二分 ord_end 找段，读取对应 rank 和压缩副本槽。 |
| [`_assign_chunk_vid` · Stages L217](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L217) | DSL L812 `_assign`、L829 `_assign_chunk`、L934 `_relocate` | mode 1、大 R4/E112/N131072 专用。每 AIV 按块步进，64 线程先根据 `counts,pcnt,dpre` 判定这个块内的专家是否能统一使用一个 VID。跨段专家在 UB 中列出，由两个 warp 对命中条目做前缀计数后按输入顺序定位，最后并行写回 256 项。DSL 对同类“全块单 VID”和“块内跨段”也分流，算法通过 SIMD gather 和单线程慢路径完成。 |
| [`_assign_partition` · Stages L312](https://gitcode.com/cann/pypto-gym/blob/b4e6690869b43c66d337726b689d51dae9c94dd6/ops/pypto_pro/experimental/moonep_plan/op_kernel/moonep_plan_stages_pro.py#L312) | DSL L812、829、934 | 通用 mode 1 后备和严格路径。每个 SIMT 线程独占一个 chunk 与一组 UB 状态，顺序扫路由。固定专家直接取 fixed；其他专家按 `dpre+pcnt` 起步，仅过段时重新找目的。线程数由主核 L266 按 E/N 选定；保留的 `state` 参数不再写 GM 镜像。 |

可信路径均会提前 Count，但 mode 0/2 产生的计数没有后续消费者。按主核 L264、301 两处显式 `sync_all(AIV_ONLY)` 统计，mode 0/2 仅经过第一次，mode 1 会经过两次。严格路径走 L264、277；四卡默认采样使用可信模式。DSL 四卡由 phase 0 负责准备、phase 1 负责 Assign，phase 0 的两次 `global_sync_all()` 位于 DSL L232、244；两个 launch 还通过执行顺序传递 GM 中的规划结果。这里数的是卡内全核同步，未计入跨卡 Window、核内 `syncthreads` 和流水线事件。


## 按 DSL 函数反查 PyPTO 实现

下面覆盖固定版本 `moonep_plan.py` 的全部 34 个函数和方法。每个函数名链接至同一提交的定义行。以 PyPTO 为起点的实现细节见前两节。

| DSL 函数与行号 | 在当前 PR 中承担相应工作的代码 / 差异 |
|---|---|
| [`ceil_div` · 135](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L135) | 构造器和分区内联向上取整，例如 nc=(N+255)//256。 |
| [`align_up` · 140](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L140) | DSL 对单块 GM 工作区的段起点对齐；PyPTO 构造器分别分配张量、检查 512 B 边界并将 E 对齐到 8 个元素。 |
| [`ceil_pow2` · 145](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L145) | DSL 调整 chunk 的 host 工具；PyPTO 的逻辑 chunk 固定 256，无对应函数。 |
| [`_PlanKernel.__init__` · 166](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L166) | moonep_latest_kernel 的静态形状和 workers 参数；DSL kernel 构造时另接收 phase、chunk、token_blocks、pfx_blocks。 |
| [`_PlanKernel.__call__` · 186](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L186) | moonep_latest_kernel，或单卡的 moonep_local_latest_kernel；DSL 由 phase 选择本次 launch 内容。 |
| [`_PlanKernel._exchange` · 252](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L252) | 多卡 kernel 的 AIV 0 等远端 epoch，随后物化 dem；本地核在 R=1 直接准备唯一需求行。 |
| [`_PlanKernel._exchange_put_peer` · 285](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L285) | 多卡 kernel 的 AIV 0 循环 put/notify。DSL 用不同 block 分摊目的 peer。 |
| [`_PlanKernel._count` · 319](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L319) | _count_partition_trusted，strict 路径为 _count_partition。DSL 由 chunk 长度选择 SIMD 或单线程 Count。 |
| [`_PlanKernel._count_vec` · 338](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L338) | _count_partition_trusted。DSL 用字节分组、掩码与 SIMD 直方图；PyPTO 由 64 个 SIMT 线程操作共享 UB 桶，同样产出每块每专家计数。 |
| [`_PlanKernel._count_scalar` · 424](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L424) | _count_partition_trusted。DSL 在 chunk 不适合向量直方图时用 1 线程计算，四卡小规格走这里。 |
| [`_PlanKernel._greedy_all` · 443](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L443) | 多卡 kernel 的 E16 内联决策、_stage_zero_e112、_stage_zero_ub 或 _stage_zero_legacy_mode；发布由 _publish_greedy 完成。 |
| [`_PlanKernel._warp_extreme_idx` · 550](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L550) | 选择负载最重的源 rank。DSL 对 ub_loads 做 warp 归约，小规格 PyPTO 用标量扫描 loads。 |
| [`_PlanKernel._warp_min_source_idx` · 578](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L578) | _rebalance_home_ub 等 Greedy 分支内选接收 rank。DSL 显式使用 rhome 筛兼容目标。 |
| [`_PlanKernel._greedy_round_warp` · 603](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L603) | _rebalance_home_ub、E16 内联循环或 _single_home_greedy。DSL 在这个函数的第 615–629 行做另一轮 warp 归约，选出源 rank 剩余量最大的专家，再迁移配额，直到接收方填满。 |
| [`_PlanKernel._fill_cu_seqlens` · 658](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L658) | _publish_greedy 的无迁移分支及 _tables_partition_stable / _tables_partition 对本 rank 累加。DSL 将生成 cu 的工作放在 Greedy 中。 |
| [`_PlanKernel._tables_loop` · 687](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L687) | _tables_partition_stable 或 _tables_partition 的 worker 分区，覆盖各目的 rank。 |
| [`_PlanKernel._tables` · 692](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L692) | 上述 Tables 和 mode 0 的 _publish_greedy；写专家复制清单与槽号。 |
| [`_PlanKernel._fill_rep_copy` · 706](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L706) | _tables_partition_stable / _tables_partition 内联压缩副本清单。DSL 用 rhome 先选来源，再按本地专家编号产生 rep_slot。 |
| [`_PlanKernel._pfx` · 726](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L726) | _prefix_partition 将专家分配给 AIV 与 SIMT 线程。 |
| [`_PlanKernel._build_pfx_row` · 742](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L742) | _prefix_partition 内部的专家级前缀与目的段构造，给 Assign 固定 VID 或分段查找依据。 |
| [`_PlanKernel._assign` · 812](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L812) | 融合 kernel 后半段按全局 mode、形状和 worker 分派到对应 Assign。DSL 的 Assign 是单独发射的 phase 1。 |
| [`_PlanKernel._assign_chunk` · 829](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L829) | _assign_projection + _assign_compacted_chunk（小规格），_assign_chunk_vid（E112 大规格），或 _assign_partition。mode 0/2 用简化的 home/fixed 公式。 |
| [`_PlanKernel._relocate` · 934](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L934) | _assign_compacted_chunk、_assign_chunk_vid 或 _assign_partition 中的段定位与 VID 重建。DSL 在 UB 的 ord_end 上二分，读 ord_rank/rep_slot 确定目的 rank 和槽。 |
| [`_plan_chunking` · 970](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L970) | 构造器定义 nc，_count_partition_trusted 与 Assign 的 worker 循环负责覆盖尾块。DSL 选能整除 N 的 2 的幂，再选能整除块数的 token_blocks。 |
| [`_pfx_block_count` · 990](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L990) | _prefix_partition 的专家分区。DSL 在驻留核上限内选择 E 的因数；PyPTO 复用统一的 workers 网格。 |
| [`_plan_blocks` · 1007](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L1007) | LatestDistributedPlan.__init__ 及融合 kernel 的分工。DSL 独立求 token、pfx 两种并行度。 |
| [`_moonep_plan_host` · 1016](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L1016) | LatestDistributedPlan.__call__ 和 moonep_latest_kernel。四卡 DSL 依次发射 phase 0、1；R≥16 时源码安排 3、4、2、1 四个 launch。 |
| [`_ws_tables` · 1155](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L1155) | LatestDistributedPlan.__init__ 的 shapes 列表。DSL 集中定义所有中间表、偏移、尺寸和对齐。 |
| [`_ws_layout` · 1176](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L1176) | 构造器分配 self.buffers。DSL 用表名查偏移与总长度，PyPTO 无需计算一个打包缓冲的总偏移。 |
| [`_bind_plan_views` · 1199](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L1199) | moonep_latest_kernel 接收各中间张量为显式参数；DSL 从 gm_ws 绑定成具名视图。 |
| [`_zero_placeholder` · 1221](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L1221) | _zero_partition 在 trusted 的首轮初始化，dst_n 和 src_n 共用一个零张量。 |
| [`_get_plan_program` · 1230](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L1230) | _plan_kernel、bind_if_changed 及框架 JIT。DSL 缓存整个 program；PyPTO 的实例缓存跳过重复绑定输入形状。 |
| [`moonep_plan` · 1295](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L1295) | LatestDistributedPlan.__call__，另由构造器持有通信及工作区状态。第五项形状、第六项状态和输出生命周期见上文。 |
| [`export_moonep_plan` · 1410](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_plan.py#L1410) | 可选 AOT 导出器，预编译 R8/S8192/K16/E224。本 PR 四个算子源码文件无同类入口，四卡验证未调用它。 |

### Exchange 实际用到的底层函数

| DSL 实现 | PyPTO 对应操作 |
|---|---|
| [`moonep_comm.py::make_xfer_rb` · 100](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_comm.py#L100) | 准备 UB staging 环；PyPTO 在 block 0 的快路径直接构造 tpe tile，同一行可发给三个 peer。 |
| [`moonep_comm.py::_gm_view` · 111](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_comm.py#L111) | 将绝对地址包装为 GM 视图；PyPTO 用 make_ptr/make_tensor 或 Window 的对称张量视图。 |
| [`moonep_comm.py::tensor_address` · 118](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_comm.py#L118) | 取 GM 地址交给传输 helper；PyPTO 直接给 load/put 传 tensor 或 UB tile。 |
| [`moonep_comm.py::xfer_open` · 292](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_comm.py#L292) | 按压缩后的 peer 索引取 UbMemConnection 的 peer handle；PyPTO 调用 pld.put/notify 时直接传目的 rank。 |
| [`moonep_comm.py::ub_write` · 149](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_comm.py#L149) | 小需求行走 GM→本卡 UB 暂存→映射的对端 GM；PyPTO 先 pl.load，再将同一 tile 传给 pld.put。两端都使用 UB_MEM 路径。 |
| [`moonep_comm.py::ub_flag_write` · 265](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_comm.py#L265) | 将 4 字节 epoch 经 UB 写入映射的远端通知槽；PyPTO 使用 pld.signal 与 pld.notify。 |
| [`moonep_comm.py::_ub_fence` · 244](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_comm.py#L244) | 供 flag 写前后使用；PyPTO 的 put/notify 所依赖的框架传输细节并没有在该 PR 里展开。 |
| [`moonep_comm.py::spin_u32_ge` · 129](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_comm.py#L129) | 旁路数据缓存轮询通知槽。PyPTO 的 pld.wait(received,epoch,cmp=GE) 在本卡等待每个远端来源。 |
| [`moonep_context.py::create_moonep_context` · 485](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_context.py#L485) | 创建通信上下文；PyPTO 在 LatestDistributedPlan.__init__ 中创建 Window。 |
| [`moonep_context.py::resident_blocks` · 98](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_context.py#L98) | 根据设备/流的有效核数决定上限。PyPTO 构造器独立查询平台并验证 workers。 |
| [`moonep_context.py::next_barrier_epoch` · 431](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_context.py#L431) | 生成本轮设备 flag；PyPTO 从实例计数器传 epoch 标量。 |
| [`moonep_context.py::sync_transport_stream` · 466](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_context.py#L466) | 跨流调用时等待已有 transport event；PyPTO 要求与构造流相同。 |
| [`moonep_context.py::record_transport_event` · 408](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_context.py#L408) | 保存当前调用流的完成事件；PyPTO 通过同一创建流顺序复用。 |
| [`moonep_context.py::check_pending_overflow` · 348](https://gitcode.com/cann/cannbot-dsl/blob/a0a22dc7f0a9ba00c1c01c18d5d7db5cc8e2ba02/samples/mc2/moonep/moonep_context.py#L348) | 检查上一次的 cu 尾值和越界标志；PyPTO 的 trusted/strict 以及返回 status 方式不同。 |
