# 保留重复查询参数及原始编码

在仓颉 1.0.6 cjnative 下复制 `seed/` 为独立工程，将 `query_multimap_test.cj` 原样放进 `src/`。仅可修改 `src/solution.cj`。不改测试、包名或公共签名，不增加外部依赖。

补全 `public func queryValues(raw: String, key: String): Array<String>` 及 `public func originalQuery(raw: String): String`。输入保证是 stdx 可解析的绝对 HTTPS URL，key 为非空、已解码名称。使用 `stdx.encoding.url`，前者按出现顺序返回 key 的所有解码值（包括重复、空值），区分大小写，无此键返回空数组，每次结果独立。后者仅去掉 ? 与片段，逐字保留原始编码、顺序和重复键。无查询返回空串。不得手工 split 或二次解码。不得联网。

评测方准备好与 SDK 匹配的 stdx 1.0.6.1，并在复制工程后使用 Skill 的 `scripts/setup_stdx.py --archive <zip> --offline --project <目录>` 配置。

## 验收

先复现问题，再修复相关路径。按需批量查 Skill，禁止读取其他题或历史答案。保留既有生产代码风格；用 `cjfmt -f` 格式化修改过的仓颉文件。工程根执行 `cjpm clean`、`cjpm build`、`cjpm test --no-color`，要求 7 个行为测试全部通过，零跳过、零警告。评测方会在干净副本复验，包括本题对应的结构或工具检查。
