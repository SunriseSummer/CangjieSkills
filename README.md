# 仓颉知识库与编程 Skill · 1.0.6

让 Agent 在写仓颉代码前查到可用的声明，遇到参数、异常和边界问题时读到原文依据，再用目标工具链验证。适用于 **仓颉 1.0.6 cjnative 与 stdx 1.0.6.1**。

[安装与查询](#安装与查询) · [维护台](#维护台) · [验证报告](docs/verification-1.0.6.md) · [测试指南](docs/testing.md) · [数据维护](docs/maintenance.md) · [内部设计](docs/architecture.md)

![仓颉知识库维护台，查看用 HashMap 统计词频的代码与测试](docs/workbench.png)

## 安装与查询

检索和编辑在本地运行，使用 Python 3.11+ 和支持 FTS5、JSON 函数的 SQLite。无需安装模型或启动服务。编译仓颉项目另需 [1.0.6 SDK](https://cangjie-lang.cn/download/1.0.6)。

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

打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。支持分类浏览、正文搜索、收藏、来源核对、修订预览、冲突检测和恢复历史。只监听本机回环地址，适合可信本地环境。详见[操作说明](web/README.md)。

唯一活动知识库为 [knowledge.sqlite3](.agents/skills/cangjie-coding/references/knowledge.sqlite3)。维护台直接写入该数据库，保存后同一数据库上的下次查询即可看到修改。发布副本需要重新同步。正文支持 Markdown 排版，旧式 `.md` 路径仅用于导航和兼容查询。日常维护无需重建文档树。

## 验证与已知边界

本版共 7,624 个节点，覆盖语言、53 个 API 包、工具链及 79 个应用示例。基于既有编辑成果，重新提取了官方声明和部分规则，保留原始来源、锚点与内容指纹。详见[来源与署名](NOTICE.md)。

- **契约与示例**　616 项全部通过，其中 416 项检查语法，另对其中 304 项做编译或预期报错验证。6,657 个成员签名中，6,230 个经过调用点编译验证，427 个保留跳过原因。另有 334 个扩展叶节点通过编译检查。
- **查询质量**　独立合成题中，113 个有答案的问题有 87 个首项命中、104 个前五项命中。27 个应返回空结果的问题有 26 个正确拒答。另测 4,166 个可提取的 `Type.member` 查询，全部在前五项命中。
- **适用范围**　真实工具链测试环境为 Linux x86‑64。覆盖统计、漏检、误报和未验证项见[验证报告](docs/verification-1.0.6.md)。任何候选仍需结合目标平台和实际项目验证。

```sh
python verify.py
python verify.py --symbols
```

这两个命令均不运行知识库里的示例。准备好 SDK 后，按[测试指南](docs/testing.md)运行独立安装、编译和工程验证。

项目代码遵循 [MIT 许可证](LICENSE)。仓颉官方资料的归属与授权见 [NOTICE.md](NOTICE.md)。
