# 仓颉 AI Coding 端到端测试集

本目录收录 61 个面向仓颉 1.0.6 和 stdx 1.0.6.1 的任务，用于持续观察 Skill 对开发正确性、知识查询效率、修正轮次、工具调用和 token 开销的影响。任务覆盖从零开发、增量开发和问题修复，知识面横跨语言特性、std/stdx API、宏、AST、反射、并发、网络、文件、二进制、密码学、C FFI 与工具链。

## 使用方法

1. 复制一个任务目录到隔离工作区；不要直接在本测试集内开发。
2. 仅向 Agent 提供该目录、待测 Skill 和任务书要求的本机工具；不要提供实验报告或参考实现。
3. 要求 Agent 完整阅读 `task.md`，不得修改随题测试、fixture、seed、`frozen/**`、哈希清单或验收脚本。
4. 对基础任务，把 `*_test.cj` 原样放入项目 `src/`；对带 `seed/` 的任务，以 seed 为初始工程；对带 `accept.py` 的任务，按任务书执行最终验收。
5. 至少记录最终通过情况、warning、模型请求/轮次、输入/输出 token、工具调用、知识查询进程及内部查询数、返回字符、失败构建、源码修正轮次和墙钟时间。同一条件重复执行时取均值或报告分布。

复制或提交前运行 `python validate.py`，校验任务数量、README 收录、冻结哈希、Python 语法/规模，以及参考工程、构建产物和平台专属脚本未混入测试集。加 `--sdk` 后还会用 cjfmt 1.0.6 逐个检查冻结测试的临时副本，核对诊断及输出文件。此项只检查语法，不能证明候选实现符合接口。

`oracle`、golden、历史 Agent 输出、trace 和构建产物均不属于测试输入，已从本目录排除。`.gitignore` 只忽略任务执行产生的本地构建与缓存，不忽略任务书、测试、seed、fixture 或验收资产。

## 固定输入的工程维护题

以下 9 题共 50 个行为测试。每题的 `case.json` 记录可改文件、行为测试数、相关知识 ID、检索示例与 [cangjie-rules](https://github.com/SunriseSummer/cangjie-rules/tree/40bacab1dafc7c5710a9b14c5c5c86898feed63c) 规则编号。参考查询和知识 ID 只供评测者核查，不能给 Agent 提示答案。

| 任务 | 重点 | 单测以外的验收 |
|---|---|---|
| `cjdb_window_fix` | 窗口边界、越界和调试行号 | 编译调试产物，解析符号并实际绑定一处源码断点，独立运行样例 |
| `bench_render` | 消除循环内重复复制，保留空行、分隔符和输入 | 运行原生基准，检查独立 CSV 数据行和计量单位 |
| `cjpm_profile_fix` | 测试环境覆盖、宿主环境隔离 | 检查 XML、种子和两种生产运行环境 |
| `cjpm_workspace_fix` | 本地路径依赖、测试依赖、工作区成员 | 检查依赖图并按产物名运行 |
| `resource_scope_fix` | 资源所有权与异常传播 | 检查自动关闭机制，禁止手工二次释放 |
| `safe_fields` | 可失败解析、输入白名单、领域异常、日志脱敏 | 检查解析机制、敏感位置参数未绑定、输出边界和异常类型 |
| `retry_budget` | 注入单调时间，在纳秒边界裁剪预算 | 排除真实等待和读取当前时刻 |
| `query_multimap` | stdx URL 编码、重复键和查询结果独立性 | 离线配置 stdx，检查使用多值接口 |
| `saturating_meter` | 结构体复制、可变方法、每步有符号饱和 | 检查整型饱和运算，排除浮点中转 |

### 测试通过的判据

只认 cjpm 最后一个完整汇总。通过数和总数都要与冻结数量一致，失败、错误、跳过均为零。三道审计工程还会逐一比对 XML 用例名和冻结测试声明，拒绝重复、漏项和计数矛盾。任务可单独复制，独立验收脚本保留相同的汇总检查，由同一组反例验证。

### 单题验收

从仓库根运行。准备目录必须不存在。Agent 按任务书改新目录，在独立临时树复验时只取白名单文件。以下示例的第一次检查应复现故障。结构检查用于发现典型违规写法，仍需人工审查实现。调试检查只证明断点位置有效，计时不设跨机器阈值。

~~~sh
python3 e2etests/accept_case.py cjpm_profile_fix --prepare /tmp/cj-profile
python3 e2etests/accept_case.py cjpm_profile_fix --check /tmp/cj-profile
~~~

### 既有项目的独立复验

`accept_cli.py` 在新建的 1.0.6 工程中复验 13 道题，共 139 个测试。可运行 `python3 e2etests/accept_cli.py json_config --check <已完成的工程目录>`。以题目原始文件名复制冻结测试，核对通过数和完整样例输出。只对三道 stdx 题配置离线扩展库。

| 任务 | 复验重点 |
|---|---|
| `json_config`、`sha256_lines`、`zlib_roundtrip` | 错误退出、输入文件、中间空行、二进制往返 |
| `metric_book_fix`、`countdown_latch`、`tool_probe`、`cli_log_report` | 并发状态、环境与子进程、日志报告 |
| `annotated_registry`、`decimal_invoice`、`unicode_lexer` | 反射与弱引用、精确舍入、按 Rune 分类 |
| `binary_frame_fix`、`bounded_mailbox_fix`、`source_catalog_increment` | 大小端转换、关闭与排空、多文件增量修改 |

结构检查只识别源码里的指定机制。实现质量、复杂度及未覆盖的并发交错仍需单独审阅。

直接运行 stdx 程序时，需要让动态加载器找到当前平台的共享库。复验脚本只在子进程中加入本次离线配置得到的 `dynamic/stdx` 目录。若缺少共享库，先排查运行环境，不能改用手写实现替代指定库。不得在生产代码中另行定义断言函数、隐藏诊断或改动测试发现范围。

### 重复对照

使用隔离 Linux x86_64 环境和可信输入，激活 1.0.6 cjnative，安装 Claude Code、Python 3.11+、OpenSSL、cc 和 clang，用环境变量 `STDX_ZIP` 指定本地 1.0.6.1 压缩包。实测需要 `DEEPSEEK_API_KEY`，仅在进程环境注入。执行会将题目和检索结果发送至 DeepSeek 官方服务，并运行模型生成的代码。禁用其他账户凭据和敏感文件，临时目录本身不提供安全隔离。

~~~sh
python3 e2etests/validate.py
python3 e2etests/measure.py --suite all --skill ../baseline/.agents/skills/cangjie-coding --repeat 2 --jobs 2 --check-jobs 1 --out reports/before
python3 e2etests/measure.py --suite all --repeat 2 --jobs 2 --check-jobs 1 --out reports/after
python3 e2etests/compare.py --before reports/before --after reports/after
~~~

选择相同的 `--suite`，仅替换 `--skill`。可用 `--cases` 指定题名。每题使用独立的工作目录和 HOME，不恢复历史会话。完整对照需要多次编译和真实模型调用，按主机可用资源调整并发，两组保持相同配置。

| 选项 | 范围 | 每题最多轮数 |
| --- | --- | --- |
| `maintenance`（默认） | 9 道维护题 | 28 |
| `cli` | 13 道 CLI 题 | 40 |
| `bounded` | 以上 22 道，原协议 4 的 all 范围 | 同上 |
| `all` | 全部 61 道 | 另 39 道按可编辑文件数量分为 60 轮和 120 轮（超过 3 个文件） |

协议 6 将 Agent 并发数（`--jobs`）和验证并发数（`--check-jobs`，默认为 1，上限为 Agent 并发数）分开。单次运行中的自检和独立复验共用文件锁，预检也受验证并发数限制。多次运行之间不共享锁。对照组串行运行，保持两项设置相同。

等待者先取得排队锁，找到空位后立刻释放排队锁，防止新请求反复占用刚释放的空位。拿到空位再计检查时间。Claude Code 的 Bash 工具默认等待 480 秒，覆盖排队、格式化和多条命令。指定更短的工具等待时间仍可能提前中断。单条外部命令仍限时 120 秒，超时或收到终止信号时清理进程组，不自动重试。排队计入 Agent 总用时，独立复验在 Agent 退出后执行。小任务的会话上限为 480 秒，另外 39 个工程为 1,800 秒。测量时避免同时执行 SDK 验收或其他构建。先检查等待和执行耗时，再逐步提高并发。

已有工程先在副本复现初始故障，提供归一化故障类别。新工程准备空白源文件、依赖和测试，题目考查的清单、实现或质量脚本留给 Agent 编写。每次检查只格式化可改源码，再从冻结输入重建工程、叠加白名单内的修改。测试、夹具和非授权配置逐字节核对。

- 普通工程检查构建、测试总数、零跳过、零告警与运行结果。题目提供固定演示输出时核对原文。开放演示只检查指定格式或能否运行。程序语义仍由随题测试约束。
- 通过原有 `accept.py` 复验 3 个源码审计项目、归档账本、本地同步和表达式虚拟机。同步和账本在独立 HOME 预置同一份 stdx 缓存。Kalman 项目编译本地 C 库，笔记服务临时签发回环地址证书。
- 协议 8 用每次自检独立生成的随机回执关联 Bash 返回和验收记录。末次回执须唯一、对应通过记录、在最后一次编辑后发起且收到 PASS，格式化后送检的可编辑文件摘要也须与提交一致。回执和源码摘要不写入报告。这只用于测量，不能隔离不可信代码。
- `checks` 和 `failed_checks` 统计有对应回执的 Bash 调用和原样发起的 `python3 check.py` 请求及其失败，交集只计一次。协议 7 及以前仅识别原样请求。比较器另报验收器实际记录的 `recorded_checks` 和 `recorded_failures`，两套计数不一致的试次数见 `check_disagreements`。验收器记录本身无法证明自检与最后一次编辑的顺序。包含查询的成功输出计入 `characters`。仅按节点展开的次数和字符数分别计入 `node_calls`、`node_characters`。两类字符之和为 `lookup_characters`，混合调用只计一次。
- `self_checks` 和 `verification` 分别记录实际启动的自检和独立复验。每条只保存结果类别、阶段、排队和检查耗时（毫秒）。工具请求被拒绝可能没有自检记录。阶段标识指出失败的外层命令，不能据此推断其内部具体子步骤。
- 通过要求进程成功、模型匹配、有效检索、最后一次修改后收到成功标记并有对应的自检通过记录，且测评方独立复验通过。`accepted` 仅指后者。原 22 题的目标 ID 命中仅表明检索返回过该条。其余题未标注目标，不用于计算引用率。
- 协议 7 仅在这 22 题上统计首查。分母 `labeled_trials` 包括检索失败的试次。`first_referenced` 统计第一次带查询的检索记录中至少返回一个目标的试次，空结果、记录报错、后续改写和单独展开节点都不能补记。混合调用按实际返回页面计。全程命中试次看 `referenced`，首查命中、全程命中和应查的目标条数分别看 `first_reference_count`、`reference_count` 和 `target_count`，各条数在题内去重后累加。命中不能证明 Agent 已读懂或采用。
- `first_clean` 要求最终通过、只发起一次自检、没有失败且恰有一条自检记录。它和首查命中是两个独立指标。
- 对比程序检查任务、脚本、初始失败类别、模型、工具链、归档和重复次数。保留所有失败与超时。有试次未报告用量时，不计算该组的 token 合计与分位数。总用量含输入、缓存读写和输出。另报扣除缓存读取的 `without_cache_read`，两项均不能直接折算费用。
- 建议按 A、B、B、A 顺序各跑两批，使用不同输出目录。对比时依次传 `--before A1 A2 --after B1 B2`，加 `--out reports/comparison.json` 保存逐次结果。不同协议的数据分开报告。

### 题库取舍

保留并修订 52 道原有任务，合并了 4 组重复能力。计分汇总由 `event_rollup` 和 `cli_log_report` 承担，并行词频由 `sharded_word_index` 和 `metric_book_fix` 承担，排名查询由 `cli_query` 和 `route_cli` 承担，字符索引由 `unicode_lexer` 与分片索引承担。旧题的协议常量、历史输出摘要与安装的 SDK 版本分开处理。

`corpus.json` 固定所有任务的原始路径和字节。变动任务书、测试、种子或验收脚本后先复核，再运行 `python3 e2etests/validate.py --refresh-lock` 并审查差异。不同指纹的成绩不得直接合并。

## 新建项目

### 基础语言、建模与文本处理

| 目录 | 简介 |
|---|---|
| `json_parser` | 从零实现 JSON 类型树、递归下降解析和序列化。 |
| `mustache` | 实现变量、区块、反向区块、转义与上下文查找的模板引擎。 |
| `shape_analytics` | 使用接口、类、结构体、枚举、泛型和集合完成图形分析。 |
| `source_metrics` | 基于 `std.ast`、Visitor 和类型模式统计仓颉源码指标。 |
| `reflect_mapper` | 使用注解、反射、泛型解码器和校验规则完成对象映射。 |
| `workspace_rule_pipeline` | 构建多模块 workspace、public import 门面和泛型规则流水线。 |
| `unicode_label_registry` | 使用 Rune 分类、Unicode 大小写、集合和稳定去重管理标签。 |
| `unicode_lexer` | 使用 Rune、模式匹配和自动派生实现 Unicode 词法器。 |
| `typed_policy_chain` | 覆盖抽象类、接口、泛型约束、自定义迭代器和下标运算符。 |
| `rule_registry` | 实现可组合规则、泛型注册表、稳定排序和异常契约。 |
| `annotated_registry` | 结合注解、反射、弱引用、Option 与确定性清理构建注册表。 |
| `command_router` | 实现路由优先级、闭包 Handler、中间件链和异常恢复。 |
| `event_rollup` | 使用枚举、模式匹配、HashMap 和自定义排序汇总事件。 |
| `layered_config` | 合并分层类型化配置，覆盖元组解构、集合遍历和优先级。 |

### 集合、并发与资源生命周期

| 目录 | 简介 |
|---|---|
| `concurrent_cache_scheduler` | 组合有界队列、并发映射、原子量、弱引用和 Resource。 |
| `countdown_latch` | 基于 Mutex、Condition、Duration 和 Future 实现倒计时门闩。 |
| `deque_scheduler` | 使用 ArrayDeque、优先级与公平策略构建调度器。 |
| `parallel_ledger` | 并发聚合账户变更，覆盖共享状态、原子计数和稳定快照。 |
| `sharded_word_index` | 使用 spawn/Future、Mutex 和原子提交实现分片索引。 |

### 数值、二进制与数据格式

| 目录 | 简介 |
|---|---|
| `exact_share_allocator` | 使用 Decimal、BigInt、舍入和稳定最大余数法分配份额。 |
| `decimal_invoice` | 精确解析、计算和舍入 Decimal 账单。 |
| `endian_journal` | 读写混合端序遥测记录并处理损坏输入。 |
| `binary_frame_archive` | 组合端序、溢出检查、摘要、压缩和文件 I/O 实现归档格式。 |
| `streaming_json_migrator` | 使用 stdx JsonReader/Writer 流式迁移 JSON 文档。 |
| `json_catalog` | 使用 stdx serialization 与 `DataModelSeq` 完成 JSON 往返。 |
| `json_config` | 用 stdx JSON 解析并归一化配置，覆盖缺失、类型和语法错误。 |
| `sha256_lines` | 逐行计算 SHA-256 并输出小写十六进制清单。 |
| `zlib_roundtrip` | 使用 zlib 内存流压缩、解压并验证二进制往返。 |

### CLI、文件系统与工具链

| 目录 | 简介 |
|---|---|
| `cli_log_report` | 组合 argopt、环境变量、文件、Regex、时间和子进程生成日志报告。 |
| `quality_gate_expression_vm` | 实现表达式 VM，并用 cjfmt、cjlint、cjcov 和 cjpm 建立质量门禁。 |
| `cli_query` | 使用 `std.argopt`、Option 和 Unicode 大小写实现类型化查询计划。 |
| `directory_snapshot` | 递归遍历 Path/Directory/FileInfo，排序并生成目录快照。 |
| `tool_probe` | 探测环境变量、外部进程、源码目录和工具可用性。 |
| `route_cli` | 组合 argopt 与 Regex 实现多规则文本路由。 |

### 网络、安全与综合工程

| 目录 | 简介 |
|---|---|
| `tcp_line_store` | 基于 TCP 回环、超时、同步原语和 Resource 实现行协议存储。 |
| `cidr_udp_router` | 覆盖 IPv4/IPv6 CIDR、最长前缀匹配和 UDP 回环。 |
| `secure_crypto_envelope` | 组合 SecureRandom、RSA-OAEP、签名、PEM、摘要与 Hex。 |
| `x509_chain_inspector` | 解析 X.509/CSR、SAN、PEM/DER 并按固定时间验证证书链。 |
| `notebook` | 使用 stdx HTTP、TLS 和 JSON 实现笔记服务端与客户端。 |
| `web_framework` | 实现 IoC、路由、中间件和上下文模型的 Web 框架。 |
| `kalman_filter` | 用 C 实现滤波核心，并通过 C FFI 完成目标跟踪仿真。 |
| `linq_dsl` | 开发独立宏包，用仓颉宏、Token 和 quote 实现 LINQ 风格 DSL。 |
| `event_ledger_archive` | 综合覆盖建模、集合、Decimal、并发、流式 JSON、压缩、摘要和端序。 |
| `secure_local_sync` | 综合覆盖本机 HTTPS、TLS/X.509、JSON、压缩、摘要、并发和资源关闭。 |
| `macro_native_source_auditor` | 多模块综合任务：声明宏、AST、反射、C FFI、工具链和确定性报告。 |

## 增量开发

| 目录 | 简介 |
|---|---|
| `source_catalog_increment` | 在给定多文件目录模型上增加扩展名过滤、递归扫描和 Regex 查询。 |
| `auditor_incremental` | 基于随题 seed，为宏/AST/FFI 审计 workspace 增加不可变策略、跨包扫描和兼容 API。 |

## 问题修复

| 目录 | 简介 |
|---|---|
| `binary_frame_fix` | 修复端序、数组复制、长度校验和损坏帧处理。 |
| `metric_book_fix` | 修复 ConcurrentHashMap、AtomicInt64、排序和统计一致性。 |
| `frame_decoder_fix` | 修复多文件增量帧解码器的分片、缓存和错误恢复。 |
| `bounded_mailbox_fix` | 修复有界邮箱的关闭、排空、超时和阻塞线程唤醒。 |
| `auditor_repair` | 基于随题故障 seed，在大型宏/AST/反射/C FFI workspace 中定位并修复分散逻辑回归。 |

## 收录与维护约定

- 只收录已由真实 Agent 开发、并由 `cjc/cjpm` 或任务专用验收验证过的题目。
- 一个任务只保留一份规范输入；同题不同 Skill、模型或复测运行不重复归档。
- 测试文件必须可见但不可修改；复杂任务应使用 seed、冻结哈希和独立验收脚本保护输入。
- 新任务优先覆盖新的语言/API 组合或开发形态，不为单一知识条目设计过拟合题目。
- 任务发现知识缺陷后，可以修复 Skill，但不要把参考实现或修复结论回填进题面。
- 修改任务后运行 `python validate.py`，并把修正与相应测试一起提交；本目录现在就是版本库中的权威 E2E 任务源。
