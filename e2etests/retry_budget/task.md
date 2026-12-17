# 用单调时间分配重试预算

在仓颉 1.0.6 cjnative 下复制 `seed/` 为独立工程，将 `retry_budget_test.cj` 原样放进 `src/`。仅可修改 `src/solution.cj`。不改测试、包名或公共签名，不增加外部依赖。

`public class RetryBudget` 由 `init(start: MonoTime, budget: Duration)` 创建。预算小于零立即抛 `IllegalArgumentException`，零预算合法。`remaining(now: MonoTime): Duration` 以 start 为基准计算余量，采样早于 start 视为尚未开始，截止时及之后为零。`allows(now: MonoTime, cost: Duration): Bool` 只在成本严格为正且不超过余量时为真，恰好够用也允许。`allows` 为纯查询，不扣费。

传入的时刻是唯一时钟来源。不要自行读取当前时间、转为毫秒、调用 sleep 或重复计算状态。保存不可变的私有起点和预算。

## 验收

先复现问题，再修复相关路径。按需批量查 Skill，禁止读取其他题或历史答案。保留既有生产代码风格；用 `cjfmt -f` 格式化修改过的仓颉文件。工程根执行 `cjpm clean`、`cjpm build`、`cjpm test --no-color`，要求 6 个行为测试全部通过，零跳过、零警告。评测方会在干净副本复验，包括本题对应的结构或工具检查。
