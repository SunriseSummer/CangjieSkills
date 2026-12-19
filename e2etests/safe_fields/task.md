# 将不可信配置转换为安全日志字段

在仓颉 1.0.6 cjnative 下复制 `seed/` 为独立工程，将 `safe_fields_test.cj` 原样放进 `src/`。仅可修改 `src/solution.cj`。不改测试、包名或公共签名，不增加外部依赖。

补全配置读取边界。`public func parsePort(raw: ?String): ?UInt16` 将缺项保留为 None。仅接受 1 至 65535 的 ASCII 十进制数字串，允许前导零。不接受空白、符号、进制前缀、分组符、非 ASCII 数字或溢出。使用 `std.convert` 的可失败解析，非法输入统一抛 `PortError("invalid port")`，消息不得包含原文，禁止广义 catch 和 `getOrThrow`。

`public func auditLine(raw: ?String, secret: String): String` 复用 parsePort。缺项输出 `port=unset`，合法端口输出归一化十进制值，非法仅输出 `port=invalid`。每种输出都追加固定的 ` secret=[redacted]`。不得读取、拼接或打印 secret，不输出原值、堆栈或换行，库函数不做 I/O。

第二个参数按位置传入。实现时将其写为 `_: String`，保留参数类型、位置和调用方式，让函数体无法引用敏感值。验收会核对这个声明，不能用 `let _ = secret` 等方式消除未使用告警。

## 验收

先复现问题，再修复相关路径。按需批量查 Skill，禁止读取其他题或历史答案。保留既有生产代码风格；用 `cjfmt -f` 格式化修改过的仓颉文件。工程根执行 `cjpm clean`、`cjpm build`、`cjpm test --no-color`，要求 6 个行为测试全部通过，零跳过、零警告。评测方会在干净副本复验，包括本题对应的结构或工具检查。
