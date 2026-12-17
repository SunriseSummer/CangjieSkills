# 分离测试环境与正式运行环境

在仓颉 1.0.6 cjnative 下复制 `seed/` 为独立工程，将 `cjpm_profile_fix_test.cj` 原样放进 `src/`。仅可修改 `cjpm.toml`。不改测试、包名或公共签名，不增加外部依赖。

只修清单。生产入口 `readMode(): String` 从 CJ_SUITE_MODE 读模式，缺省 live，不能改源码。当前清单在外部已有变量时测试失效。要求 `cjpm test` 子进程通过显式 replace 总是看到 offline，`cjpm run` 仍透传宿主原值。测试报告用 XML，写入 `reports`，固定随机种子 17。依赖保持为空，禁止过滤测试、环境注入脚本和编译期写死。用 `CJ_SUITE_MODE=host cjpm test --no-color` 与 `CJ_SUITE_MODE=host cjpm run` 对照，后者仅有一行业务输出 host。

## 验收

先复现问题，再修复相关路径。按需批量查 Skill，禁止读取其他题或历史答案。保留既有生产代码风格；用 `cjfmt -f` 格式化修改过的仓颉文件。工程根执行 `cjpm clean`、`cjpm build`、`cjpm test --no-color`，要求 3 个行为测试全部通过，零跳过、零警告。评测方会在干净副本复验，包括本题对应的结构或工具检查。
