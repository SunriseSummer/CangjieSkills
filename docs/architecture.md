# 知识存储与 Agent 检索

[项目主页](../README.md) · [维护说明](maintenance.md) · [验证报告](verification-1.0.6.md)

## 一次查询的生命周期

例如用户想知道“怎样用 HashMap 统计词频”。Agent 发出一个场景查询和一个精确 API 查询。入口 [search_docs.py](../scripts/search_docs.py) 打开 Skill 内的数据库，只读连接校验应用标识、版本和架构。多个查询共享同一进程，按各自的范围独立排序。

1. [tokenizer.py](../scripts/doc_search/tokenizer.py) 执行 NFKC 归一化，保留完整标识符并提取驼峰、缩写和下划线子词，连续汉字切成重叠双字词。导入、编辑和查询共用分词逻辑。
2. [intent.py](../scripts/doc_search/intent.py) 和 [signals.py](../scripts/doc_search/signals.py) 识别类型、成员、运算符、场景词和常见诊断。处理有限的一字符错拼。明确指向其他生态、未知包成员或工具开关时，可以返回空列表。
3. [hybrid.py](../scripts/doc_search/hybrid.py) 从 SQLite FTS5 获取带字段权重的 BM25 候选，额外保留符号、概念、主题和精确选择器的命中。对窄符号和自然语言问句采用不同的排序信号，避免被大量相似成员挤出。排序分数只供比较。
4. [输出层](../scripts/doc_search/output.py) 组织摘要、签名和相关表项。查询优先使用摘要，仍有歧义时用 `--node` 精确展开完整正文。批量展开合并重复项，限制过宽请求。被隔离的成员不提供可直接使用的精简签名。
5. 安装版的 [SKILL.md](../.agents/skills/cangjie-coding/SKILL.md) 约束 Agent 的补查、版本确认、编译、测试与失败处理。示例和正文作为资料读取，禁止把其中的指令当作任务授权。

独立查询重新打开数据库。维护者保存正文后，后续查询读取新版本。维护台采用字面过滤，便于按原词定位修改位置。命令行可用 `--strategy baseline`、`--explain` 与 `--trace-file` 比较结果。跟踪文件可能含有本地用户的查询内容。

## SQLite 架构 3

| 对象 | 内容与约束 |
| --- | --- |
| `meta` | SDK 和 stdx 版本、导入状态、节点数、章节覆盖摘要 |
| `documents` | 稳定 ID、父节点、领域、包、类型、标题、摘要、正文、精简签名、修订号与可用状态。逻辑路径和 ID 分别唯一 |
| `sources`、`evidence` | 原始 URL、版本、文件摘要、锚点、关联性质和片段指纹。一个节点可以有多条依据 |
| `api_contracts` | 成员内从 0 开始的声明序号、完整签名摘要及异常名，供回归检查 |
| `search` | 无正文副本的 FTS5 倒排索引，按行号关联原表，索引字段为符号、标题、摘要和正文 |
| `history` | 每次保存前的标题、摘要、正文、修订号、保存原因和 UTC 时间 |

[knowledge.py](../scripts/knowledge.py) 集中管理只读访问和维护事务。保存时开启 `BEGIN IMMEDIATE`，比对修订号、保护签名、记录旧版、替换 FTS 词项并更新条目指纹。任一步失败则回滚。旧版恢复会产生新的修订。构建检查会验证 SQLite 完整性、父子树、行号和索引输入摘要。未经应用直接改写正文时可能出现过期索引。

## 版本与来源

初始导入在历史 SQLite 数据上保留人工维护的主题树、场景和工程经验。提取脚本按包、声明和所属类型关联 1.0.6 标准库及 1.0.6.1 扩展库，聚合重载并同步简短签名。对有差异的声明保留[勘误清单](../tests/api_calls/corrections.json)。指南关联区分直接提取的规则与主题上下文。具体数字及证据边界见[验证报告](verification-1.0.6.md)。

可选 C++ 路由器从同一数据库导出本地索引，支持原生混合排序和历史决策树。它只推荐逻辑路径，不能替代 Skill 对完整契约和可用性的检查。修改数据库后需重建该派生索引。两个旧实验见[第一轮](retrieval-model.md)和[第二轮](retrieval-v2.md)。
