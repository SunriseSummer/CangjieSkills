# Agent 如何接手、升级和交付

[仓库规则](../AGENTS.md) · [检索评测](retrieval-operations106.md) · [知识勘误](maintenance.md) · [版本差异](source-delta.md) · [测试说明](testing.md)

使用者只需给出目标版本。例如“将知识库和 Skill 适配到仓颉 X.Y.Z”。执行任务的 Agent 负责准备环境、判断上游变化、补充知识和测试、检查回退、生成交付件。使用者可随时打开管理台查阅结果。下文的命令由维护 Agent 执行。

## 从最小任务开始

| 工作 | 入口 | 核查结果 |
| --- | --- | --- |
| 确认基线 | `python maintain.py doctor` | 实际版本、来源、题量、SDK、已知缺口和安装版一致性 |
| 找出未解决的问题 | `python maintain.py triage` | 最近一次检查的漏答、误答和排名偏差，含独立题集、题号与目标路径。加 `--reference` 查看历史 v3 |
| 再现当前分支 | `python maintain.py check` | 结构、例子清单、单测、Web API、七份历史题集与三份独立题集、符号、改写和全库扫描 |
| 调整检索 | `python maintain.py benchmark` | 新建候选评测目录，比较逐题损益，保留三种策略与耗时 |
| 规划升级 | `python maintain.py plan X.Y.Z` | 当前提交与数据库指纹、版本引用位置、目标分支及可选的差异清单 |
| 交付 | `python maintain.py release --execute` | 包含日常检查、官方资料核对、浏览器和 SDK 验收，成功后生成独立安装包 |

完整流程从 Git 工作副本运行。安装后的 Skill 只有运行时、数据库和署名文件。它不需要测试语料、Git、浏览器或训练环境。维护工具不启动常驻代理，也不会在后台擅自拉取新版或推送代码。

## 1. 锁定版本与工作区

先核对用户目标、Git 分支、远端进度和本地编辑。若基线有未合并修订，用[备份与对照流程](maintenance.md#备份及检查差异)保留它们。即使是同一仓库的两个工作树，SQLite 数据库也要分别核对。

```sh
git status --short --branch
git fetch origin
python maintain.py doctor
python maintain.py plan "$TARGET"
```

`TARGET` 为用户给出的版本号。确认本地与远端均无该分支后，可从干净基线运行下列命令。目标目录必须是仓库外的新路径。已有分支应检查历史、签出或继续现有工作树。

```sh
python maintain.py plan "$TARGET" --worktree "../CangjieSkills-$TARGET"
```

计划中 `unverified_stdx_hint` 只来自旧的兼容策略。遇到未知版本或预发布标签，应重新核实[官方发布](https://cangjie-lang.cn/)和 [stdx 仓库](https://gitcode.com/Cangjie/cangjie_stdx)，实际运行目标编译器、包管理器和最小 stdx 工程，再写入策略。已知版本的后缀规则不能直接外推。

## 2. 比较官方资料并分派检查

在仍能读取旧版库的工作树生成计划。为旧版和目标版分别准备独立目录。旧资料优先复用缓存。缺少文件时加 `--download`，仅按当前锁清单补取，已存在但内容改变的文件会中止校验。

```sh
python maintain.py cache "$OLD" --download
python maintain.py plan "$TARGET" --old "$OLD" --new "$NEW" --stdx-version "$TARGET_STDX"
```

目标资料按[约定布局](source-delta.md)放入 `NEW`。从新版目录和发布清单发现新增页面，不能仅将旧地址替换版本号。核对 SDK、源码标签、来源 URL、SHA-256、授权和平台。检查下载到的内容是否为正确页面，警惕错误页和跨版本跳转。保留未修改的原始文件。

计划写入 `reports/upgrade-<版本>.json`。优先检查以下字段。

| 字段 | Agent 的动作 |
| --- | --- |
| `pins` | 按文件和行号定位版本引用。区分活动配置、解析器、历史报告和测试夹具，补查版本缩写及改名的文件 |
| `comparison.declarations` | 核对签名、弃用、恢复、正文和位置变化。同名重载按原始声明及来源锚点复核 |
| `comparison.direct_review_ids`、`affected` | 先核实直接关联的条目，再检查同页其他条目、父节点、示例、规则测试、勘误序号和关联查询 |
| `unmapped_sections`、`unmapped_files` | 按从 1 开始的章节差异序号或文件名逐项处理，包括尚无旧 ID 的新内容 |
| `source_lock_draft` | 根据目标目录生成的 URL 与哈希草稿，只有给出目标 stdx 版本时才生成。逐项核实路径及来源后再采用 |

文件增加和删除过多时先检查缓存完整性与提取器是否适用。新旧输入完全相同只说明文件没有变化，不能据此推断编译器行为不变。没有匹配的现成测试时先写能暴露差异的新测试。题集行号从 1 开始，`corrected_overloads_zero_based` 从 0 开始。

本轮用旧版快照的副本做了演练。在副本的一个成员声明中加入测试标记，再添加一份新指南。差异工具把签名变化定位到 `std.collection.class.arraylist.reverse`，关联到一项独立规则测试，并保留新增且未映射的文件。这个演练没有把虚构版本的内容写入活动库。

## 3. 生成候选库并迁移勘误

1. 从 [edition.py](../scripts/edition.py) 切换目标 SDK、stdx 和声明检查门槛。沿用旧版适配器复现基线。为新版增改解析器或单独建立适配器，保留旧版的输入清单与证据。检查版本策略、构建配置、Web 和 Skill，按新版本设置验收报告来源。
2. 在独立数据库中建立新版。已有语义保持稳定 ID，新声明分配新 ID。按实际声明识别重载、扩展适用条件和弃用项。同步标题、契约、参数、异常、源码定位和跳转。旧条目被删除时同时处置引用与问题标注，验证旧接口不会被误报为可用。
3. 运行[三方对照](maintenance.md#多人勘误与版本迁移)。依据变化、签名变化、隔离项或字段冲突由 Agent 阅读原文并实测后解决。对有明确复现的勘误补测试，已由上游修复的错误撤销旧补丁。不得无条件沿用修订或以新库覆盖用户编辑。
4. 在候选库上校验来源、结构、索引和旧问题的兼容性。待数据库处于一致状态，再切换新工作树中的活动库。同步运行时并重新验证。确认历史记录未包含认证信息、个人搜索或本地绝对路径。

```sh
python scripts/maintenance/revisions.py "$BASE_DB" "$EDITED_DB" --target "$NEW_DB" --diff
python scripts/validation/validate_structure.py --db "$NEW_DB"
python build.py
python maintain.py check
python maintain.py triage
```

检索回退的首要诊断是复现原问题和限定域，再看预期条目是否仍存在、候选是否被提前过滤、排序是否靠后。比较 `--strategy rules` 和 `--strategy hybrid` 的解释。编写按现象归纳的回归测试，避免添加与一道题整句匹配的规则。评测基准只能在核验候选报告、解释行级差异后更新。`retrieval-floor106.json` 对主查询集逐题保留首位、前二、前五与正确留空。新增独立验证题须同时纳入 `upgrade.EXTRAS` 和基准，不能加入训练清单。换库时先核实新增、退役、改名和隔离项，再重新标注并保留迁移说明。

## 4. 在同一版本上验收

以 Linux x86-64 为例。按[测试说明](testing.md)在隔离环境准备解析器、Playwright 与可用 Chromium，加载官方 SDK。变量可指向已有的本地缓存。实际执行前检查工程依赖、宏、示例、C 代码和本地网络测试的行为。

```sh
source "$SDK_HOME/envsetup.sh"
export CJ_SOURCES="$NEW"
export CHROMIUM STDX STDX_ZIP
python maintain.py doctor
python maintain.py release --execute --jobs 4
```

`STDX` 指向动态库的 `dynamic/stdx` 目录，`STDX_ZIP` 指向同一构建的完整压缩包，`CHROMIUM` 指向可执行文件。也可使用 `--sources`、`--chromium`、`--stdx` 和 `--archive`。验收先比较压缩包和目录中的模块、动态库及位码，防止示例和 API 测试使用不同版本。对照已发布的 SDK 报告检查新增缺口、警告和隔离项。

- 运行状态写入 `reports/harness/check.json` 或 `reports/harness/release.json`。其中包含阶段、命令、失败线索和已完成阶段的证据指纹。原始日志保留在同级独立目录。每个工作树同一时间只跑一套验收。
- 修复环境问题后可加 `--resume`。项目输入、目标资产、依赖版本或输出文件指纹不一致时，不复用对应结果。修改过系统库、编译选项或其他未记录的环境因素时，省略此选项重跑。对外发布前使用全新验收。
- 只有 `state` 为 `passed` 时，才使用该报告中的 `artifact.file` 与 SHA-256。打包时仅收录 Skill 所需文件，固定归档时间及权限，在临时目录解压并用隔离的 Python 进程实际查询。目录里遗留的旧压缩包不能代表本轮成功。

## 5. 提交和回读

对照 Git 差异核查运行时副本、数据库修订、查询证据和文档链接。不要提交本机报告目录。取得推送授权后只推送目标分支，核对远端提交，在干净工作副本运行 `python build.py --check`、`python maintain.py check` 和独立安装流程。向使用者报告版本、来源与实测边界，保留尚未验证的内容及其原因。
