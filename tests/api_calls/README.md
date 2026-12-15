# API 调用编译验证

该测试从 SQLite 的 `api-member` 正文逐个读取 `role=signature` 声明块，按包生成仓颉函数。每个函数的形参提供接收者和实参，其返回类型约束调用结果。使用 `cjc --output-type=staticlib` 编译，既不生成入口函数，也不执行调用。出现编译诊断时，按行号记录对应知识 ID 和签名序号，移除失败用例后重新编译其余函数。任何失败均使整个命令返回非零。

在仓库根目录加载 1.0.6 SDK 环境后，可先验证生成器。最后一项回归会刻意加入不存在的方法及错误的属性返回类型，检查编译器能否识别这两处问题。

```sh
python tests/api_calls/test_check_api_calls.py
python scripts/validation/check_api_calls.py --package std.collection
python scripts/validation/check_api_calls.py --min-checked 4984
```

如需验证扩展库，将 `STDX` 指向 stdx 1.0.6.1 包中实际包含 `.cjo` 的目录，可用安装器 JSON 输出中的 `binary_root`。在 Linux x64 参考环境使用下列回归门槛。

```sh
python scripts/validation/check_api_calls.py --stdx "$STDX" --min-checked 6230 --report reports/api_calls.json
```

报告列出每个声明的知识 ID、从 1 开始的序号、原签名、生成的函数片段、跳过原因和编译错误。缺少扩展库时，报告会单独列出跳过的 stdx 声明。全量命令的最低通过数能捕捉签名减少或解析器退化，升级时仍要审查逐项变化。

## 证据范围

- 常用泛型用 `Int64` 实例化。遇到流、资源或引用类型约束时改用 `ByteBuffer`、`File`、`ArrayList<Int64>` 等。具名参数显式传入，属性验证读取，索引赋值按下标语法生成。
- 编译成功说明该调用形式及赋值兼容的返回类型在选定实例下成立。重载可能经类型转换或替代重载匹配。测试不证明类型完全相等、任意泛型实例成立、默认值行为、动态链接成功、运行时副作用或异常契约。
- 受保护成员、宏、部分静态接口要求、特殊 mock 编译逻辑、无法安全解析的复杂签名和隔离项均记录跳过原因。旧版数据库尚无 `availability` 列时，按已确认的四个隔离 ID 处理。
- `corrections.json` 保存经 1.0.6 编译复核的签名勘误。每项包含 `doc_id`、从 0 开始的 `ordinal`、原始声明 `old`、修正后的 `new` 和依据 `reason`。编译脚本直接检查当前数据库中的签名，测试过程中不应用勘误。
