# 仓颉知识库与编程 Skill · 1.0.6

让 Agent 在写仓颉代码前查到可用的声明，遇到参数、异常和边界问题时读到原文依据，再用目标工具链验证。适用于 **仓颉 1.0.6 cjnative 与 stdx 1.0.6.1**。

[安装与查询](#安装与查询) · [维护台](#维护台) · [检索评测](docs/retrieval-v3.md) · [SDK 验证报告](docs/verification-1.0.6.md) · [测试指南](docs/testing.md) · [勘误与升级](docs/maintenance.md) · [内部设计](docs/architecture.md)

![仓颉知识库维护台，查看用 HashMap 统计词频的代码与测试](docs/workbench.png)

## 安装与查询

检索和编辑在本地运行，使用 Python 3.11+ 和支持 FTS5、JSON 函数的 SQLite。随包提供离线排序模型，无需安装机器学习框架或启动服务。编译仓颉项目另需 [1.0.6 SDK](https://cangjie-lang.cn/download/1.0.6)。

```sh
git clone --single-branch --branch cangjie-1.0.6 https://github.com/SunriseSummer/CangjieSkills.git
cd CangjieSkills
python build.py --check
python scripts/search_docs.py --query "如何统计词频" --query "ArrayList.add" --max-results 2
python scripts/search_docs.py --node examples.collections.hashmap-counting --view leaves
```

把整个 [cangjie-coding](.agents/skills/cangjie-coding) 目录复制到目标项目的 `.agents/skills/` 或客户端支持的 Skills 目录。若已有同名版本，先备份本地修订。确认 Agent 加载的 [SKILL.md](.agents/skills/cangjie-coding/SKILL.md) 是 1.0.6 版。安装后使用该目录内的查询脚本，工作目录可任意选择。

| 开发问题 | 查询方式 |
| --- | --- |
| 掌握具体成员的参数 | `--query "ArrayList.add" --domain std --explain` |
| 只知道想完成的操作 | `--query "有序集合 从指定值逆序遍历" --max-results 5` |
| 需要可运行的代码 | `--query "如何统计词频" --domain examples`，从返回项选取 ID |
| 核实异常和边界 | `--node std.collection.class.arraylist.add --view leaves --json` |
| 要了解一个主题的结构 | `--node language.collections --view indexes --depth 1` |

一次调用可重复传入 `--query`。优先核实接收者和包名。遇到空结果时，拆开操作、条件与错误信息再查。标注“暂不可用”的条目保留供校对，禁止用它们生成调用。

## 维护台

```sh
python web/server.py
```

打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。可按来源与隔离状态筛选条目，查看双向引用，直接试查 Agent 会得到的候选。编辑时支持草稿恢复、差异预览、并发冲突检测和历史回退。只监听本机回环地址，适合可信本地环境。详见[操作说明](web/README.md)。

唯一活动知识库为 [knowledge.sqlite3](.agents/skills/cangjie-coding/references/knowledge.sqlite3)。维护台直接写入该数据库，保存后同一数据库上的下次查询即可看到修改。发布副本需要重新同步。正文支持 Markdown 排版，旧式 `.md` 路径仅用于导航和兼容查询。日常维护无需重建文档树。

升级前先[比较两版官方资料](docs/source-delta.md)，定位变更的声明及引用它们的条目。多人修订与新版本合入可用[三份数据库对照](docs/maintenance.md#多人勘误与版本迁移)，只将复核后的修改写入新副本。

## 交给 Agent 维护

日常使用只需安装 Skill。若要升级，在此仓库中直接告诉 Agent 目标版本，例如“把项目适配到仓颉 X.Y.Z”。[仓库维护规则](AGENTS.md)和[升级流程](docs/agent-maintenance.md)负责指引 Agent 核对官方资料、生成影响清单、迁移勘误、验证 SDK 与浏览器、打包和核验交付。维护台的“Agent 试查 → 检索报告”可查看待改进问题、跳转到目标条目或按当前知识库重查。

```sh
python maintain.py doctor
python maintain.py check
python maintain.py triage --reference
```

上述命令用于在仓库内检查维护环境、执行回归、查看已发布的检索缺口。发布验收另需目标工具链、官方资料快照和浏览器。

## 验证与已知边界

本版共 7,624 个节点，覆盖语言、53 个 API 包、工具链及 79 个应用示例。基于既有编辑成果，重新提取了官方声明和部分规则，保留原始来源、锚点与内容指纹。详见[来源与署名](NOTICE.md)。

- **契约与示例**　Linux 1.0.6 发布基线的 619 项主测试通过。415 个语法片段均有工具链检查，其中 114 个还验证执行结果。6,657 条成员声明中，6,653 条通过编译验证，4 条保留隔离标记并核对预期诊断。当前清单另含 5 个已在 Windows x64 上实测的[独立契约探针](tests/contracts/README.md)。
- **Windows 运行环境**　遇到 TLS 加载 OpenSSL 失败时，可查 [运行库诊断与复现](docs/windows-runtime.md)，或搜索 `SSL_CTX_new` 了解如何检查 DLL 候选及 cjpm 运行环境。
- **知识覆盖**　按知识 ID 去重，6,488 个叶节点中有 6,410 个关联实际 SDK 测试。尚有 74 个指南条目和 4 个隔离成员缺少正向实测。关联测试仅覆盖对应断言。
- **检索效果**　[1,122 道合成查询](docs/retrieval-v3.md)中，942 道正例有 877 道首位命中、920 道进入前五，180 道负例全部正确留空。总分包含训练题。单看未用于训练的 106 道预留正例，直接查询有 85 道进入前五，原问与改写交替取五条时为 95 道。另有 8,285 道根据库内声明、原句和标题生成的检查，单独计分。
- **适用范围**　实测平台为 Linux x86‑64。详见[检索评测](docs/retrieval-v3.md) · [SDK 验证报告](docs/verification-1.0.6.md)、[逐条缺口](docs/data/verification106.json)和[成员检查边界](tests/api_calls/coverage.md)。

```sh
python verify.py
python verify.py --symbols --paired
```

这两个命令均不执行知识库里的示例。准备好 SDK 后，按[测试指南](docs/testing.md)运行独立安装、编译和工程验证。

项目代码遵循 [MIT 许可证](LICENSE)。仓颉官方资料的归属与授权见 [NOTICE.md](NOTICE.md)。
