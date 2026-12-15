# 共享运行示例的校对与同步

同一个可运行程序可以服务两个入口。API 或语言指南解释契约，场景示例说明怎样组合使用。两处的标题、导语、注释性正文与导航各自维护。共享程序和输出断言由 [shared.json](shared.json) 固定关联，`primary` 为指南或 API 中的测试 ID，`example` 为场景测试 ID。新例优先复用现有知识链接。需要两个完整入口时，再登记测试 ID 对。

本版数据库有 139 项 `cjtest=run`、86 份不同源码、53 对共享示例。统计时应区分测试入口与不同程序。独立的 `.cj` 探针与多文件工程另行管理。

## 核对与修订

在项目根目录运行以下命令。默认只读，不执行仓颉代码。所有命令都可加 `--db` 指向已有的 SQLite 工作副本。

```sh
python scripts/validation/shared_examples.py
python scripts/validation/shared_examples.py --from-id api.int64.read-big-endian.run
```

1. 先在维护台编辑一个入口，确认修改后的程序、预期输出和能力要求。通常以 `primary` 为准。若修订发生在场景入口，也可以用其测试 ID 作为 `--from-id` 反向同步。
2. 检查预览中的源与目标 ID、两个条目修订号和正文差异。若两侧都有人改过，请先人工合并，避免丢失一侧的有效修订。两侧都需存在完整的程序和输出围栏。
3. 用实际预览返回的修订号保存。下例假定来源为修订 2，目标为修订 1。

```sh
python scripts/validation/shared_examples.py --from-id api.int64.read-big-endian.run \
  --source-revision 2 --target-revision 1 --apply --reason "同步缓冲区不足时的诊断示例"
python scripts/validation/shared_examples.py
```

保存仅替换目标的程序和预期输出围栏，保留测试 ID 与其余正文。写事务复核源与目标修订号，并同时更新历史与全文索引。内容相同时不生成新修订。需要撤销时，可在维护台载入目标历史版本。

4. 重新核对两侧代码和断言，按[示例审阅流程](README.md)更新指纹。脚本不会自动更新 `lock.json`。再运行两处测试和项目回归。涉及外部依赖时，在已审阅的环境中提供对应能力。

```sh
python scripts/validation/test_examples.py --execute --strict \
  --id api.int64.read-big-endian.run \
  --id examples.binary.big-endian.api.int64.read-big-endian.run --min-pass 2
```

## 检查范围

共享对逐项比对解析后的源码、超时和退出码、依赖能力、平台与环境约束、预期输出、流及匹配规则。只有本地身份字段 `id` 和 `for` 允许不同。重复检测按去除首尾空白后的源码分组。未登记的新副本、第三处副本、清单引用失效或配对漂移都会让全库检查返回非零。未检测到源码重复不能推出不同写法的示例语义互异。
