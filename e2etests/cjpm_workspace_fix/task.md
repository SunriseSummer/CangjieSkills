# 修复离线工作区的依赖边界

在仓颉 1.0.6 cjnative 下复制 `seed/` 为独立工程，将 `cjpm_workspace_fix_test.cj` 原样放进 `app/src/`。仅可修改 `cjpm.toml`、`app/cjpm.toml`。不改测试、包名或公共签名，不增加外部依赖。

本地库 `rates` 定义单价，应用 `dispatch` 调用它，`samples` 只提供测试向量。根清单只保留 `[workspace]`，成员按顺序为 rates、app；默认两者构建，仅 app 参与测试。app 清单保留包与版本信息。生产依赖只含 rates，测试依赖只含 samples，均使用相对当前清单的本地路径。samples 保持工作区外模块。不得改源码、复制函数、改 SDK 或注入编译参数。

根目录 `cjpm check`、`cjpm tree` 均应成功。`cjpm run --name dispatch` 输出 21。`charge(n: Int64): Int64` 在 n 非正时输出 0，正数按每件 7 计费，题设 n 不超过 1000。

## 验收

先复现问题，再修复相关路径。按需批量查 Skill，禁止读取其他题或历史答案。保留既有生产代码风格；用 `cjfmt -f` 格式化修改过的仓颉文件。工程根执行 `cjpm clean`、`cjpm build`、`cjpm test --no-color`，要求 4 个行为测试全部通过，零跳过、零警告。评测方会在干净副本复验，包括本题对应的结构或工具检查。
