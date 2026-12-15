# 从本地检查到发布验收

命令从仓库根目录运行。测试中有的项目会生成、编译并执行本地程序。只在审阅过的工作副本和隔离环境下运行。原始报告位于 Git 忽略的 `reports/`，包含本地路径和程序输出。

## 一、日常检查

```sh
python verify.py --symbols --paired
```

移除 `--symbols` 可跳过全量符号扫描，移除 `--paired` 可跳过独立改写回放。其余检查包括发布包一致性、树与链接、声明摘要、示例指纹、编译片段清单、Python 单元测试、维护台 HTTP 接口、API 调用生成器和四批共 660 道 CLI 查询。此命令不执行知识库内的示例。系统安装了 C++17 编译器、仓颉 SDK 时，会启用相应的生成器和路由器测试。缺失可选环境时，请核对测试输出的跳过项。

`verify.py` 按首项命中、前五命中、负例正确拒答三个计数检查回归。还会对照题集指纹和发布报告，逐题阻止原有首项、前五或拒答结果退化，以免总分掩盖个别回退。若原标注有误，需先核对依据并审查新报告的逐题差异。各题集之间不允许重复问题或目标路径。四批题随版本发布，后续据此修改排序时，应再编写一批独立问题评估泛化。

## 二、真实工具链

使用 [1.0.6 SDK](https://cangjie-lang.cn/download/1.0.6)，加载对应的环境脚本，确认 `cjc -v` 和 `cjpm -v` 指向正确版本。以下以 Linux x86‑64、Bash 为例。设置 `STDX_ZIP` 为 1.0.6.1 压缩包，`STDX` 为对应的 `dynamic/stdx` 目录，其中应存在 `stdx.encoding.json.cjo`。验收脚本每次新建独立报告目录，在该目录中汇总本轮结果。

```sh
mkdir -p reports
python -m pip install tree-sitter==0.25.2 tree-sitter-cangjie==1.0.5.post1 beautifulsoup4==4.15.0
python scripts/validation/verify_sdk.py --execute --stdx "$STDX" --stdx-archive "$STDX_ZIP" --jobs 3
```

[整体验收](../scripts/validation/verify_sdk.py)会执行人工审阅的代码，含宏、构建脚本、C 动态库与本机网络服务。参数 `--execute` 明确启用上述操作。入口先检查清单和锁文件。任何一步失败或运行期间数据库校验和改变，验收即停止，终端保留失败步骤和报告目录。

- [安装流程](../tests/skill_flow/README.md) 在临时目录单独安装 Skill，按首项 ID 读取正文，校验示例指纹、编译、运行并逐字比较输出。
- [示例和规则](../tests/contracts/README.md) 包括语法、编译、运行、完整工程、预期失败与单独的片段编译。语法解析器只用来识别结构，实际类型检查采用 1.0.6 SDK。网络和构建脚本授权只用于已审阅的测试，其中有本机 HTTP 交互。
- [成员调用](../tests/api_calls/README.md) 根据签名生成调用点，检查接收者、参数及返回类型兼容性。测试生成器会另行注入错误类型和不存在的成员，确认能捕获两类错误。
- [扩展验证](../tests/extensions/README.md) 构造接口约束或调用表达式。每个泛型扩展至少使用一个具体实例。
- [类型检查](../tests/api_types/README.md)覆盖没有子节点的独立类型。[API 审计](../tests/api_calls/coverage.md)对可写属性、返回值与默认参数做交叉验证。隔离成员另行核对编译失败的具体原因。
- [指南验证](../tests/language/README.md)将运行断言、编译反例和真实工程命令绑定到知识 ID。仅匹配命令行帮助的条目单独列出。
- [汇总脚本](../scripts/evaluation/verification_report.py)核对七份实际执行报告的清单、契约与测试结果，按叶节点 ID 去重。可用 `python scripts/evaluation/verification_report.py --reports reports/sdk-本次目录名` 复核报告。单独汇总不能取代在同一版本上完整执行。发布前人工复核输出的 `verification106.json` 并将精简结果同步到 `docs/data/`。

## 三、真实浏览器

```sh
python -m pip install playwright
python -m playwright install chromium
python web/browser_smoke.py
```

已有 Chromium 时可用 `--chromium /path/to/chromium`。脚本使用临时数据库，覆盖桌面和窄屏、分页与校对筛选、Agent 试查、双向引用、预览、草稿恢复、并发保存冲突、刷新持久化与恢复历史。

## 四、四种检索策略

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
```

仅比较 Python 方案时，省略前两条命令及后续的 `--native`。见[计分规则](../scripts/tests/data/queries106.md)与[本版结果](verification-1.0.6.md)。单个查询返回所有候选时按标注路径首次命中的位置计分，输出协议错误、批量与单题排序不一致、输入文件中途变更均会使评测失败。

[改写回放](../scripts/evaluation/paired106.py)直接调用安装版 Skill，按 `fresh106.json` 顺序读取[独立改写](../scripts/tests/data/reformulations106.json)。每次只向查询进程传入原问及可选的短句和范围。先检索再按原标注计分，无需连接模型。改写文件是本轮固定实验输入，重放不能反映其他模型或不同提示词的实际改写质量。

[e2etests](../e2etests) 是面向完整开发项目的任务集。日常单测只检查语料和测试工程结构，不能据此报告某个大语言模型完成任务的成功率。测量模型表现时还需要固定模型、提示词、工具权限、时间预算和验收环境，逐题记录实际产物。
