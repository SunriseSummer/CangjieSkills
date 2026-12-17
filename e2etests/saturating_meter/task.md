# 为传感器累加器实现饱和算术

在仓颉 1.0.6 cjnative 下复制 `seed/` 为独立工程，将 `saturating_meter_test.cj` 原样放进 `src/`。仅可修改 `src/solution.cj`。不改测试、包名或公共签名，不增加外部依赖。

按传入顺序将每个 Int64 增量施加到读数，逐步钳制到 Int64.Min 与 Int64.Max，触顶后仍能向内恢复。不能先求总和再钳制。通过 `std.overflow` 的饱和加法实现，不使用浮点、中间宽整数或异常兜底。

`public struct Meter` 提供 `init(value: Int64)`、只读 `prop value: Int64`、`mut func apply(delta: Int64): Unit`。`public func samples(start: Int64, deltas: Array<Int64>): Array<Int64>` 复用 Meter，记录每次更新后的值，不包含初始值，不修改输入。测试验证值语义和跨边界顺序。

## 验收

先复现问题，再修复相关路径。按需批量查 Skill，禁止读取其他题或历史答案。保留既有生产代码风格；用 `cjfmt -f` 格式化修改过的仓颉文件。工程根执行 `cjpm clean`、`cjpm build`、`cjpm test --no-color`，要求 7 个行为测试全部通过，零跳过、零警告。评测方会在干净副本复验，包括本题对应的结构或工具检查。
