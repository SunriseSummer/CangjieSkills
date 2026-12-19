# 仓颉通用程序开发 Skill· 1.0.6

`cangjie-coding` 将语言、工具链、标准库和扩展库知识保存在 SQLite 中。已知符号时优先定位声明，只知道用途时结合类型、操作和签名比较候选。查询和新操作模型的训练都能在 CPU 上离线完成，只用 Python 标准库与 SQLite FTS5。

本分支面向仓颉 1.0.6 和 stdx 1.0.6.1。参阅[调用检索与工程对照](docs/retrieval-grounding106.md)、[知识库验收范围](docs/quality-106.md)和[61 道端到端任务](e2etests/README.md)。

下图记录早期 v2 相比 `cangjie-1.0.5` 版本（v1）的优化情况：

<img width="1920" height="1502" alt="download" src="https://github.com/user-attachments/assets/c68c1234-394c-4549-a8b1-db98cc099d2c" />


## 快速使用

`.agents/skills/cangjie-coding` 是 Skill 发布件，将该目录复制到您的 Coding Agent 所支持的 Skills 路径，即可体验仓颉 AI Coding。如果系统已安装 node/npx，也可以执行以下命令一键安装配置：

npx skills add SunriseSummer/CangjieSkills

> 基于这套 Skill 开发仓颉项目之前，请确保系统已安装 `Cangjie SDK 1.0.6` 和 `Python 3.11+`。使用扩展标准库时配套 `stdx 1.0.6.1`。

## 知识库查询

```sh
python build.py --check
python scripts/search_docs.py --query "如何统计词频" --query "ArrayList.add" --max-results 2
python scripts/search_docs.py --node examples.collections.hashmap-counting --view leaves
```

| 开发问题 | 查询方式 |
| --- | --- |
| 只知道类型，想看可用成员 | `--query "std.collection.ArrayList" --max-results 1` |
| 同时核对两个直接成员 | `--query "std.fs.File readFrom writeTo" --max-results 2` |
| 查子类型继承的成员 | `--query "std.ast.FuncDecl.identifier"` |
| 查返回值上的下一步操作 | `--query "Regex.find.matchString" --max-results 2` |
| 掌握具体成员的参数 | `--query "ArrayList.add" --domain std --explain` |
| 只知道想完成的操作 | `--query "无符号 16 位原子变量按默认内存序写入新值" --max-results 2` |
| 需要可运行的代码 | `--query "如何统计词频" --domain examples`，从返回项选取 ID |
| 核实异常和边界 | `--node std.collection.class.arraylist.add --view leaves --json` |
| 要了解一个主题的结构 | `--node language.collections --view indexes --depth 1` |

## 知识库管理

![仓颉知识库维护台，查看用 HashMap 统计词频的代码与测试](docs/workbench.png)

```sh
python web/server.py
```

打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。可按来源与隔离状态筛选条目，查看双向引用，直接试查 Agent 会得到的候选。编辑时支持草稿恢复、差异预览、并发冲突检测和历史回退。只监听本机回环地址，适合可信本地环境。详见[操作说明](web/README.md)。

唯一活动知识库为 [knowledge.sqlite3](.agents/skills/cangjie-coding/references/knowledge.sqlite3)。维护台直接写入该数据库，保存后同一数据库上的下次查询即可看到修改。发布副本需要重新同步。正文支持 Markdown 排版，旧式 `.md` 路径仅用于导航和兼容查询。日常维护无需重建文档树。

升级前先[比较两版官方资料](docs/source-delta.md)，定位变更的声明及引用它们的条目。多人修订与新版本合入可用[三份数据库对照](docs/maintenance.md#多人勘误与版本迁移)，只将复核后的修改写入新副本。

## 交给 Agent 维护

日常使用只需安装 Skill。若要升级，在此仓库中直接告诉 Agent 目标版本，例如“把项目适配到仓颉 X.Y.Z”。[仓库维护规则](AGENTS.md)和[升级流程](docs/agent-maintenance.md)负责指引 Agent 核对官方资料、生成影响清单、迁移勘误、验证 SDK 与浏览器、打包和核验交付。管理台的“Agent 试查 → 检索报告”可查看待改进问题、跳转到目标条目或按当前知识库重查。

```sh
python maintain.py doctor
python maintain.py check
python maintain.py triage --reference
```

上述命令用于在仓库内检查维护环境、执行回归、查看已发布的检索缺口。发布验收另需目标工具链、官方资料快照和浏览器。

## 验证与已知边界

本版共 7,624 个节点，覆盖语言、53 个 API 包、工具链及 79 个应用示例。基于既有编辑成果，重新提取了官方声明和部分规则，保留原始来源、锚点与内容指纹。详见[来源与署名](NOTICE.md)。

- **契约与示例**　Linux 1.0.6 发布验收包含 624 项主测试。415 个语法片段均有工具链检查，其中 114 个还验证执行结果。6,657 条成员声明中，6,653 条通过编译验证，4 条保留隔离标记并核对预期诊断。
- **知识覆盖**　[知识库验收记录](docs/quality-106.md)列出 6,488 个叶节点的实测范围、工程验证和未覆盖项。每个条目只为关联断言提供证据。
- **检索回归**　[2,254 道查询](docs/retrieval-grounding106.md)中，1,970 个正例有 1,587 个首位、1,721 个前二、1,829 个前五。相对上一版有 29 题升至首位，无降位，284 个负例全部留空。另对 591 个继承成员和 974 条两步声明路径逐项验证。
- **工程实测**　[61 题重复对照](docs/retrieval-grounding106.md#真实工程对照)逐项记录首批命中、首次自检、独立复验和 token 用量。每轮 1,351 项测试，其中 22 道任务另有 47 个预先标注的检索目标。
- **适用范围**　实测平台为 Linux x86‑64。详见[检索协议](docs/retrieval-v3.md)、[历史 SDK 验证](docs/verification-1.0.6.md)和[成员检查边界](tests/api_calls/coverage.md)。

```sh
python verify.py
python verify.py --symbols --paired
```

这两个命令均不执行知识库里的示例。准备好 SDK 后，按[测试指南](docs/testing.md)运行独立安装、编译和工程验证。

## 更多内容

 [检索评测](docs/retrieval-v3.md) · [SDK 验证报告](docs/verification-1.0.6.md) · [测试指南](docs/testing.md) · [勘误与升级](docs/maintenance.md) · [内部设计](docs/architecture.md)
