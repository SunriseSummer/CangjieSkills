# JSON 配置归一化器

创建仓颉 1.0.6 可执行项目 `json_config`。程序读取第一个命令行参数指定的 UTF-8 JSON 文件，使用 `stdx.encoding.json` 解析如下字段：`name: String`、`workers: Int64`、`enabled: Bool`，并输出一行 `name=<值>;workers=<值>;enabled=<值>`。字段缺失、类型错误或 JSON 非法时输出清晰错误并返回非零状态。

要求：

- 先建立 `cjpm.toml`，然后通过当前 Skill 的 `setup_stdx.py` 配置依赖；不得手写或猜测 stdx 二进制路径。
- 把配置解析封装到独立源文件，`main.cj` 只负责 I/O 与退出状态。
- 将已给定且不可修改的 `json_config_test.cj` 逐字节复制到项目 `src/`，可在其基础上补充正常、字段缺失、类型错误和非法 JSON 测试。
- 执行 `cjpm test`，并用临时输入文件实际执行 `cjpm run --run-args '<file>'`。

## 接口和错误优先级

包名 `json_config`。公开 `class ConfigError <: Exception`（构造参数 `message: String`）与 `func normalizeConfig(source: String): String`。仅接受顶层对象，忽略未知键，输出顺序固定。先解析整份文档，语法错或非对象报 `invalid JSON document`。再依次验证 name、workers、enabled，每项先判断存在、再判断种类，遇首错抛 ConfigError。缺少键用 `missing field '<key>'`，类型不符用 `field '<key>' must be <type>`，三种类型文本分别为 `a string`、`an integer`、`a boolean`。null 算类型不符，不做隐式转换。保留空名、零值及负整数，不额外限制取值。

命令行只接受一个文件参数。成功输出结果一行，失败不输出部分配置。用编译后的程序检查退出码。固定评测只运行给定测试。
