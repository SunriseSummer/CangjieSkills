# 验证 API 声明

[调用生成器](../../scripts/validation/check_api_calls.py)按包读取 SQLite 成员正文里的签名，构造有明确类型的仓颉调用点，再用 `cjc 1.0.6` 编译静态库。检查只需要本机 SDK 和可选的 stdx 二进制目录，不运行从数据库生成的函数。

## 复测

在仓库根目录加载 SDK 环境。第一条命令检验生成器，第二条只检查集合包，第三条检查标准库。最后一条覆盖标准库及扩展库。将 `STDX` 指向 stdx 1.0.6.1 的 `dynamic/stdx` 目录，目录内应有 `stdx.encoding.json.cjo`。

```sh
python tests/api_calls/test_check_api_calls.py
python scripts/validation/check_api_calls.py --package std.collection
python scripts/validation/check_api_calls.py --min-checked 5362
python scripts/validation/check_api_calls.py --stdx "$STDX" --min-checked 6653 --report reports/api_calls.json
```

Linux x86‑64 的本版基线为 6,657 项，其中 6,621 项使用生成的编译探针，32 个宏使用人工编写的[宏展开用例](macros.cj)，另有 4 项因当前工具链无法解析而隔离。缺少扩展库时会单列跳过原因。没有子节点的类型由[类型检查](../api_types/README.md)单独覆盖。

## 编译探针的含义

| 声明形态 | 检查方法 |
| --- | --- |
| 普通调用、属性、下标与运算符 | 由函数参数提供接收者和实参，返回类型限制调用结果。属性检查读取，下标赋值检查写入 |
| 静态接口要求 | 在带有接口约束的类型参数上调用静态成员，保留接收者与返回类型之间的关系 |
| 受保护成员 | 在目标类型的扩展中访问。85 个 Visitor 重载单独声明子类重写，防止错误落入宽泛的父类重载 |
| 抽象类构造器 | 在抽象子类的构造器中调用 `super` |
| 枚举与类型别名 | 构造有载荷的变体，或将别名参数赋给声明中的目标类型 |
| Mock 与宏 | 启用 `--test`。宏名须在受审阅的固定用例中逐一出现，整份用例必须通过展开和编译 |
| `unsafe` 声明 | 仅在 `unsafe` 函数内验证调用形式，不链接、不执行 |

默认值不会写进调用代码。常见泛型用 `Int64` 实例化，遇到接口或父类约束时使用满足约束的具体类型。工具链能接受调用和赋值，仍有可能发生隐式转换或选择到其他重载。检查无法推断全部泛型组合、运行时副作用、异常分支或默认值行为。

报告记录知识 ID、从 1 开始的声明序号、原签名、探针片段、所在上下文和诊断。若某个调用失败，生成器按诊断行号剔除失败项后重编其余探针，整个命令仍以失败退出。回归测试会故意引入不存在的方法、错误的属性类型和多余的泛型参数，确保能捕获这些问题。[声明勘误](corrections.json)中的 `ordinal` 从 0 开始。测试直接检查库内声明，执行时不应用勘误。

## 可选的宏运行测试

在受信任的隔离环境中，也可以实际运行仓库内固定的宏用例。它覆盖派生接口、共享测试模板、参数化断言、Mock 调用验证与动态套件。预期 7 项通过，1 项由 `@Skip` 主动跳过。该用例若意外执行，就会触发显式失败。性能测试仅验证宏展开，默认不执行。

```sh
mkdir -p build
cjc --test tests/api_calls/macros.cj -o build/macro-probes
./build/macro-probes
```

## 隔离条目的复核

运行 `python tests/api_calls/check_quarantine.py --stdx "$STDX"` 可独立复核 Linux x86‑64 上的隔离决定。脚本要求 4 个调用分别命中预期的源码行、诊断类别与符号。若 SDK 新增了相关接口、隔离清单发生变化，或由于缺少依赖而编译失败，脚本会报错。两条属性的所属类型本身缺失，只能验证类型不可解析。这些预期失败单独统计，不计入成功编译数。

关于各类声明的计数、默认参数省略测试与属性写入验证，参见[编译覆盖审计](coverage.md)。
