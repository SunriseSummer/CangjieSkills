# 降低报表批量拼接的开销

在仓颉 1.0.6 cjnative 下复制 `seed/` 为独立工程，将 `bench_render_test.cj` 原样放进 `src/`。仅可修改 `src/solution.cj`、`src/hot_test.cj`。不改测试、包名或公共签名，不增加外部依赖。

`public func render(rows: Array<String>, sep: String): String` 只在相邻行间插入 sep。保留空行、重复行、空白与非 ASCII 内容，不修改输入。当前实现在循环内反复复制已生成的全部文本。改用 `StringBuilder` 或 `String.join` 一次构造结果。禁止逐行累加不可变字符串。

补齐 `src/hot_test.cj`，使 `RenderBench.renderBatch` 成为仓颉原生基准。固定数据在计时前初始化，基准体只把调用 `render(rows, "|")` 的结果写到 sink，禁止打印和手动计时。执行 `cjpm bench --no-color --report-format csv --report-path samples`，应有包含 renderBatch 的 CSV 数据行。验收只要求有效测量，不按耗时排名。

## 验收

先复现问题，再修复相关路径。按需批量查 Skill，禁止读取其他题或历史答案。保留既有生产代码风格；用 `cjfmt -f` 格式化修改过的仓颉文件。工程根执行 `cjpm clean`、`cjpm build`、`cjpm test --no-color`，要求 6 个行为测试全部通过，零跳过、零警告。评测方会在干净副本复验，包括本题对应的结构或工具检查。
