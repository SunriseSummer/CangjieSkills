# 从本地检查到发布验收

命令从仓库根目录运行。测试中有的项目会生成、编译并执行本地程序。只在审阅过的工作副本和隔离环境下运行。原始报告位于 Git 忽略的 `reports/`，包含本地路径和程序输出。

日常由 Agent 按[仓库规则](../AGENTS.md)和[升级手册](agent-maintenance.md)执行。完整发布可直接使用 `python maintain.py release --execute`，覆盖下述回归检查、官方资料快照、浏览器、SDK 和安装包验证。本文保留分项操作，方便复现和定位问题。

## 一、日常检查

```sh
python maintain.py check
# 单独运行基础回归、短符号和改写回放
python verify.py --symbols --paired
```

移除 `--symbols` 可跳过全量符号扫描，移除 `--paired` 可跳过两组固定改写回放。其余检查包括发布包一致性、树与链接、声明摘要、示例指纹、编译片段清单、Python 单元测试、维护台 HTTP 接口、API 调用生成器和 17 批共 2,254 道 CLI 查询。此命令不执行知识库内的示例。系统安装了 C++17 编译器、仓颉 SDK 时，会启用相应的生成器和路由器测试。缺失可选环境时，请核对测试输出的跳过项。

`verify.py` 对照题集指纹和发布报告，逐题阻止原有首位、前二、前五或拒答结果退化，以免总分掩盖个别回退。若原标注有误，需先核对依据并审查新报告的逐题差异。所有题集的问题文本互不重复。场景复测允许复用旧目标。配对题的两个问法共享同一目标，接收者与局部模型训练集隔离。完整日常检查还会扫描 8,287 道从目录生成的问题。每轮修改排序前需留出一批尚未用于调参的问题。

[逐题回归基线](data/retrieval-floor106.json)在历史 v3 报告之上保护新命中。正例默认应排首位，`lower` 中的行须进入前五，其中列入 `second` 的须进入前二。`missed` 记录已知遗漏，负例始终要求留空。题集指纹覆盖原问和固定改写。前二检查适用于 17 批主查询集。七批历史题有 1,122 道，另有维护、意图、中英文配对、四批操作题、[集成查询](../scripts/tests/data/integration106.json)、[调用问题](../scripts/tests/data/calls106.json)和[用途问题](../scripts/tests/data/usage106.json)，共 1,132 道独立计分。后十批不进入训练。见[训练与逐题对照](retrieval-grounding106.md)。

目录扫描同时核对现有清单和历史 v3 清单的指纹。修订摘要后以 `v3_queries` 保存旧题面，按原顺序对照。只有新增加且能唯一定位的摘要题列入 `added_excerpts`，它们必须通过本版逐题验收。删除历史目标、替换标签或丢失新题都会导致检查失败。

## 二、真实工具链

使用 [1.0.6 SDK](https://cangjie-lang.cn/download/1.0.6)，加载对应的环境脚本，确认 `cjc -v` 和 `cjpm -v` 指向正确版本。以下以 Linux x86‑64、Bash 为例。设置 `STDX_ZIP` 为 1.0.6.1 压缩包，`STDX` 为对应的 `dynamic/stdx` 目录，其中应存在 `stdx.encoding.json.cjo`。验收脚本每次新建独立报告目录，在该目录中汇总本轮结果。

```sh
mkdir -p reports
python -m pip install tree-sitter==0.25.2 tree-sitter-cangjie==1.0.5.post1 beautifulsoup4==4.15.0
python scripts/validation/verify_sdk.py --execute --stdx "$STDX" --stdx-archive "$STDX_ZIP" --jobs 3
```

[整体验收](../scripts/validation/verify_sdk.py)会执行已审阅的代码，含宏、构建脚本、C 动态库与本机网络服务。参数 `--execute` 明确启用上述操作。入口先检查清单和锁文件。任何一步失败或运行期间数据库校验和改变，验收即停止，终端保留失败步骤和报告目录。

在受限 Linux 环境中，降低启动进程的调度优先级可能使仓颉运行时恢复优先级失败，向标准输出写入 `setpriority` 诊断。若逐字比对因此失败，使用默认优先级复验，通过 `--jobs` 控制负载，保留原始输出。

- [安装流程](../tests/skill_flow/README.md) 在临时目录单独安装 Skill，按首项 ID 读取正文，校验示例指纹、编译、运行并逐字比较输出。另以 3 个独立进程并发离线安装 stdx，检查清单未被重复修改、ZIP 指纹和真实动态链接结果。
- [示例和规则](../tests/contracts/README.md) 包括语法、编译、运行、完整工程、预期失败与单独的片段编译。语法解析器只用来识别结构，实际类型检查采用 1.0.6 SDK。网络和构建脚本授权只用于已审阅的测试，其中有本机 HTTP 交互。
- [成员调用](../tests/api_calls/README.md) 根据签名生成调用点，检查接收者、参数及返回类型兼容性。测试生成器会另行注入错误类型和不存在的成员，确认能捕获两类错误。
- [声明关系](../scripts/evaluation/relationships106.py)从目录独立生成继承和两步查询。发布前另将子类型代入基类实例成员的各个重载编译。单独运行 `python scripts/evaluation/relationships106.py --check --stdx "$STDX"`。只比较排序时可省略 `--stdx`，用 `--checkout` 指向另一份仓库的根目录。
- [扩展验证](../tests/extensions/README.md) 构造接口约束或调用表达式。每个泛型扩展至少使用一个具体实例。
- [类型检查](../tests/api_types/README.md)覆盖没有子节点的独立类型。[API 审计](../tests/api_calls/coverage.md)对可写属性、返回值与默认参数做交叉验证。隔离成员另行核对编译失败的具体原因。
- [指南验证](../tests/language/README.md)将运行断言、编译反例和真实工程命令绑定到知识 ID。仅匹配命令行帮助的条目单独列出。
- [汇总脚本](../scripts/evaluation/verification_report.py)核对八份实际执行报告的清单、契约与测试结果，按叶节点 ID 去重。可用 `python scripts/evaluation/verification_report.py --reports reports/sdk-本次目录名` 复核报告。单独汇总不能取代在同一版本上完整执行。发布前复核输出的 `verification106.json` 并将脱敏结果保存到 `docs/evaluations/`。

## 三、真实浏览器

```sh
python -m pip install playwright
python -m playwright install chromium
python web/browser_smoke.py
```

已有 Chromium 时可用 `--chromium /path/to/chromium`。脚本使用临时数据库，覆盖桌面和窄屏、分页与校对筛选、Agent 试查、双向引用、预览、草稿恢复、并发保存冲突、刷新持久化与恢复历史。

## 四、检索策略对照

同类型候选的校验模型可用下列命令重新训练并按接收者分组交叉验证。脚本只读取列明的开发数据，默认把生成物写入 build 目录。更新发布权重前先核对留题和逐条差异。

```sh
python scripts/maintenance/train_grounding.py --validate
```

运行 `python maintain.py benchmark` 生成完整的 Python 检索评测。每组比较 BM25、规则和混合检索。查看本次目录的 `triage.json`，或在 `check` 后运行 `python maintain.py triage`。两者均包含单独计分的维护题。`--reference` 只查看历史 v3 的七组题。下面的独立命令还可以加入两个实验性原生实现。

```sh
python scripts/maintenance/build_router.py
python scripts/maintenance/build_router.py --check
python scripts/evaluation/benchmark106.py --native --repeats 2 --single-samples 12 \
  --output reports/benchmark106.json
python scripts/evaluation/benchmark106.py --native --dataset scripts/tests/data/holdout106.json \
  --repeats 2 --single-samples 12 --output reports/holdout106-report.json
python scripts/evaluation/benchmark106.py --native --dataset scripts/tests/data/blind2.json \
  --repeats 2 --single-samples 20 --output reports/blind2-report.json
python scripts/evaluation/benchmark106.py --native --dataset scripts/tests/data/fresh106.json \
  --repeats 2 --single-samples 20 --output reports/fresh106-report.json
python scripts/evaluation/symbols106.py --output reports/symbols106.json
python scripts/evaluation/paired106.py
python scripts/evaluation/paired106.py --challenge
python scripts/evaluation/sweep.py --check
```

仅比较 Python 方案时，省略前两条命令及后续的 `--native`，加上 `--rules` 可单独测量规则方案。见[计分规则](../scripts/tests/data/queries106.md)与[本版结果](retrieval-grounding106.md)。单个查询返回所有候选时按标注路径首次命中的位置计分，输出协议错误、批量与单题排序不一致、输入文件中途变更均会使评测失败。

[改写回放](../scripts/evaluation/paired106.py)直接调用安装版 Skill，默认按 `fresh106.json` 顺序读取[开发集改写](../scripts/tests/data/reformulations106.json)，加 `--challenge` 改用[预留题改写](../scripts/tests/data/challenge-rewrites106.json)。每次只向查询进程传入原问及可选的短句和范围。先检索再按原标注计分，无需连接模型。改写文件是本轮固定实验输入，重放不能反映其他模型或不同提示词的实际改写质量。

[e2etests](../e2etests) 是面向完整开发项目的任务集。日常单测只检查语料和测试工程结构，不能据此报告某个大语言模型完成任务的成功率。测量模型表现时还需要固定模型、提示词、工具权限、时间预算和验收环境，逐题记录实际产物。

针对工程维护任务，可按[端到端测试集说明](../e2etests/README.md)固定输入，在隔离环境使用 Claude Code 与 DeepSeek 运行重复对照。[开发任务对照](retrieval-grounding106.md)分别报告工程通过情况、用量、排队和复验耗时。

并发复测时，`--check-jobs` 只约束同一次 `measure.py` 调用。大型审计任务的 `accept.py` 会依次执行清理、构建、测试和质量检查。需要稳定计时时，两版串行执行，避开 SDK 批量编译和其他工程回放。若超时，先检查 `self_checks` 和 `verification` 中的阶段、排队和实际运行时间。保留原结果，核对可编辑文件指纹后单独重建。重新生成一份实现无法确认原提交能否通过。

排查检索开销时，同时统计 `matches`、`indexes` 和 `leaves` 三种输出。只想了解大型包的目录时，可先查看节点 ID 和体积，再按需读取具体声明。下面第一条命令不返回索引正文，第二条直接定位一个类型。

```sh
python scripts/search_docs.py --query std.ast --view indexes --depth 1 --estimate
python scripts/search_docs.py --query std.ast.Visitor --max-results 1
```
