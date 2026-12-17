# 异常路径也要归还租约

在仓颉 1.0.6 cjnative 下复制 `seed/` 为独立工程，将 `resource_scope_fix_test.cj` 原样放进 `src/`。仅可修改 `src/solution.cj`。不改测试、包名或公共签名，不增加外部依赖。

`Lease` 是已打开的、只允许关闭一次的 `Resource`。不得改它。修复 `public func useLease(lease: Lease, work: (Lease) -> Int64): Int64`。若传入已关闭租约，先抛 `IllegalArgumentException`，不得调用回调或再次关闭。其余情形让回调持有原租约且仅调用一次。无论成功还是抛错，都在函数退出前关闭一次。原样返回回调结果或传播原异常，禁止捕获后转成默认值。

采用仓颉的自动资源管理表达式，不能直接调 close 或自行实现 finally。正常返回与失败路径必须共用同一段执行逻辑。

## 验收

先复现问题，再修复相关路径。按需批量查 Skill，禁止读取其他题或历史答案。保留既有生产代码风格；用 `cjfmt -f` 格式化修改过的仓颉文件。工程根执行 `cjpm clean`、`cjpm build`、`cjpm test --no-color`，要求 5 个行为测试全部通过，零跳过、零警告。评测方会在干净副本复验，包括本题对应的结构或工具检查。
