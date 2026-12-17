# 定位批次边界丢行

在仓颉 1.0.6 cjnative 下复制 `seed/` 为独立工程，将 `cjdb_window_fix_test.cj` 原样放进 `src/`。仅可修改 `src/solution.cj`、`debug.cjdb`。不改测试、包名或公共签名，不增加外部依赖。

一条分页任务在最后一批丢失记录，负偏移还可能触发算术异常。保留 `public func windowEnd(offset: Int64, count: Int64, limit: Int64): Int64`。三者为非负时，返回从 offset 起取 count 条的右开端点，上限为 limit。任一参数为负都要先抛 `IllegalArgumentException`，即使其余参数为零。任意合法 Int64 不得发生中间溢出，不用浮点。

用 `cjpm build -g` 生成调试产物。补全 `debug.cjdb`，只写三条可重放的 cjdb 命令，依次为 `image lookup -n windowEnd`、`breakpoint set -f solution.cj -l N`、`breakpoint list`。将 N 替换为实际可执行行号。以 `cjdb -b -s debug.cjdb target/debug/bin/main` 验证符号及非空断点位置。不要写绝对路径、进程号、运行或 shell 命令。这里检查调试信息及断点绑定，函数行为由冻结测试另验，未声明实际命中断点。保留 main 的演示输出 10。

## 验收

先复现问题，再修复相关路径。按需批量查 Skill，禁止读取其他题或历史答案。保留既有生产代码风格；用 `cjfmt -f` 格式化修改过的仓颉文件。工程根执行 `cjpm clean`、`cjpm build`、`cjpm test --no-color`，要求 6 个行为测试全部通过，零跳过、零警告。评测方会在干净副本复验，包括本题对应的结构或工具检查。
