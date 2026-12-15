# 仓颉 1.0.6 契约验证

测试直接读取 Skill 的 SQLite 数据库。`documents.path` 用作逻辑定位符，示例来自同一次只读查询返回的 `body`。运行命令时使用仓库根目录。各脚本的 `--db` 参数可以切换到一份待验收的数据库。

## 先核对清单

以下命令只需 Python 3.11+ 和启用 FTS5 的 SQLite。默认不编译、不执行数据库中的程序。

```sh
python scripts/validation/validate_structure.py --json reports/structure.json
python scripts/validation/test_examples.py --list --strict --json reports/inventory.json
python scripts/validation/check_fragments.py
python scripts/validation/shared_examples.py
python -m unittest discover -s scripts/tests -p 'test_example*.py'
```

- 结构报告检查数据库完整性、索引、父子关系、内部链接、签名、摘要、过时内容和示例元数据。可从 `leaves_without_tests` 与 `leaves_with_only_syntax` 定位尚待补测的叶节点。
- `lock.json` 对每个测试 ID 记录 SHA-256，覆盖所关联条目的 ID、标题、摘要、正文及测试代码、预期结果和工程附件。新增、移除、移动或修改测试及关联知识时，严格清单检查会失败。检查失败时不会启动编译器或运行示例。
- `fragments.json` 为全部语法片段明确指定额外的编译上下文和预期诊断。它引用原测试 ID，不存放第二份知识正文。
- `LISTED` 只表示能找到测试。`SKIP` 表示缺少授权的能力、平台、环境或该测试明确跳过。`PASS` 只对报告中的验证层级负责。某页关联一个测试，也可能还有其他参数、重载或边界条件未经验证。

## 在受信任的隔离环境中执行

先安装 1.0.6 SDK，让 `cjc -v` 与 `cjpm -v` 均能输出 1.0.6。安装语法检查依赖时可使用独立 Python 虚拟环境。当前语法解析器为 1.0.5.post1，只做结构检查。类型、诊断、编译与运行使用真实 1.0.6 工具链。

```sh
python -m pip install tree-sitter==0.25.2 tree-sitter-cangjie==1.0.5.post1
python scripts/validation/test_examples.py --execute --mode syntax --strict --json reports/syntax.json
python scripts/validation/test_examples.py --execute --id probe.slices --id probe.constant_bounds --min-pass 2
python scripts/validation/check_fragments.py --execute --run-assertions --jobs 3 --json reports/compiled-fragments.json
```

以下命令执行全套示例和独立规则探针。将 `STDX_ZIP` 设为与当前平台匹配的 stdx 1.0.6.1 压缩包路径。Linux 需要 Bash 和 Clang 或 GCC。原生 C 示例使用固定编译参数。网络示例包括回环 HTTP 服务。提供本地压缩包时，安装器使用离线模式。省略 `--stdx-archive` 且显式允许网络时，安装器可按配置下载依赖。

```sh
python scripts/validation/test_examples.py --execute --strict --jobs 3 \
  --allow stdx --stdx-archive "$STDX_ZIP" --allow network \
  --allow native-c --allow build-script --max-compiler-warnings 0 \
  --min-pass 619 --json reports/examples.json
```

代码会以当前用户权限运行。请先审阅数据库差异和测试文件，在无敏感凭据的隔离构建环境中执行。`--allow` 按声明和部分可识别的依赖筛选测试，不能限制任意程序的系统调用。每项测试使用单独的临时目录和超时。失败后可加 `--keep-failed` 检查临时工程。日志可能包含本机路径或示例输出，分享前请审阅。

### 计数口径

以下数字对应 Linux 发布基线。当前清单为 624 项，新增的 5 个独立探针已在 Windows x64 cjnative 1.0.6 验证。可用下列命令单独复验数组复制边界、浮点格式、整数解析、返回类型重载冲突和 Rune 转换。

```sh
python scripts/validation/test_examples.py --execute --strict \
  --id probe.array_copy --id probe.float_format --id probe.int64_tryparse \
  --id probe.return_overload --id probe.rune_conversion --min-pass 5 --max-compiler-warnings 0
```

此版本清单中，415 个测试使用语法检查，158 个运行单文件程序，28 个检查编译结果，18 个验证完整工程。工程测试包括 `tools-cjpm-build-script-main`，它保留了禁止直接运行的 `skip` 标记，仅在显式允许 `build-script` 时将原文写为临时工程的 `build.cj`，验证 `cjpm build` 后的日志依次包含且仅包含 `PRE-BUILD` 与 `POST-BUILD`。

全部 415 个语法测试另有[工具链验证](fixtures/README.md)，包括 10 个预期报错。使用 `--run-assertions` 时还会运行带有 153 条值断言的 114 个片段。片段编译时出现的未用变量等警告单独保存在 `compiled-fragments.json`。同一个测试不会因多次检查而多计，签名摘录的调用检查不会计为函数运行。

158 个运行测试包含 19 个独立探针和 139 个库内示例入口。后者共有 86 份不同源码。[共享示例工具](shared.md)核对 53 对双入口程序的代码、预期输出与能力要求。边界用例见 [数组视图](array_views.cj)、[空区间](empty_ranges.cj)、[异常行为](boundary_errors.cj)和[映射条目视图](map_entry_views.cj)。

## 添加规则与示例

### 独立的正反例

在本目录添加一个独立的 `.cj` 文件，每行 `// doc: ` 后写一个真实条目 ID。指定一条单行 `// stdout: ` 来精确比较运行结果，或指定一条 `// error: ` 要求编译退出码为 1，且标准错误包含所给的稳定诊断。测试 ID 为 `probe.<文件名去掉扩展名>`。示例见 [slices.cj](slices.cj) 和 [constant_bounds.cj](constant_bounds.cj)。两者分别检查动态数组下标越界返回 `None`，以及常量越界在编译期被拒绝的情形。

### 条目内的示例

直接在管理页面修改正文。使用独占整行的反引号或波浪线围栏，最多缩进三个空格。属性值有空格时用双引号引起。测试 ID 全库唯一。期望和多文件附件必须与主块位于同一个条目。

````text
```cangjie cjtest=run id=demo.bytes form=unit timeout=20s
package demo_bytes
main() { println("仓".size) }
```

```text cjtest=expect for=demo.bytes stream=stdout match=exact
3
```
````

| 标记 | 验证范围 |
| --- | --- |
| `cjtest=syntax` | 片段的语法结构。形态为 `form=unit`、`expr`、`stmt` 或 `member`。 |
| `cjtest=compile` | 运行 `cjpm build`。反例需要 `exit=1` 和同页的 `cjtest=expect stream=stderr` 明确诊断。 |
| `cjtest=run` | 运行 `cjpm run`。可用 `cjtest=expect` 验证标准输出或错误。 |
| `cjtest=project` | 根块包含 `file=cjpm.toml` 及 `command=check`、`build`、`run` 或 `test`。使用 `command=run launcher=direct` 可以直接检查产物的退出码和参数。 |
| `cjtest=file` | 使用 `project=<主块 ID>` 与 `file=src/main.cj` 等安全相对路径提供附件。 |
| `cjtest=expect` | 用 `for=<测试 ID>` 关联单个断言，支持 `stream=stdout` 或 `stderr`，匹配方式为 `exact`、`contains` 或 `regex`。 |
| `cjtest=skip` | 必须说明 `reason`，用于暂时缺少公开复现条件的示例。 |
| `role=signature` | 仅用于真实的声明摘录。 |

### 更新审阅记录

先审阅知识、探针与期望值的差异，确认正反例的语义仍然成立。再执行以下命令记录新的测试指纹，重新运行清单、实际示例与片段编译。提交时一并带上数据库、测试文件与指纹变更。

```sh
python scripts/validation/test_examples.py --refresh-lock --strict
git diff -- tests/contracts/lock.json
```

重建指纹不能证明内容正确。应结合编译、运行、诊断断言与官方来源复核结果。新增语法片段具备独立编译条件时，还应在 [fragments.json](fragments.json) 添加对应 ID。空对象使用原 `form` 包装。需要额外入口时指定 `entry`，顶层声明可显式改用 `as_unit`，静态库使用 `static`，反例使用 `error`。可选的 `context` 与 `import` 白名单见 [check_fragments.py](../../scripts/validation/check_fragments.py)。
