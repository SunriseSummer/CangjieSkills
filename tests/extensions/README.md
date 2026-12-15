# 扩展声明的编译验证

在项目根目录加载仓颉 1.0.6 SDK，把 STDX 指向 stdx 1.0.6.1 中含有 stdx.log.cjo 的目录。可用 --db 测试指定数据库副本。可选的 --report 输出每项知识 ID、原始签名、生成的仓颉代码及整包编译状态，要求目标文件尚不存在。

~~~sh
python3 tests/extensions/check_extensions.py --stdx "$STDX" --report reports/extensions.json
~~~

脚本以只读方式查询没有子项的 api-extension 记录。330 项通过带有 where 约束的函数和显式类型实参验证接口关系。其中 39 项泛型扩展各检查一个实例，ToTokens 使用 Token，PrettyPrintable 使用同名接口，其余使用 Int64。实例化成功不能证明所有类型参数、所有 where 条件以及所有成员的运行时行为。

另外 4 项直接校验两种数值类型与 Duration 的乘法、MethodActionSelector<Unit> 的 returns 调用和 TokenKind.EXTEND 枚举值。后者是沿用旧索引分类的枚举值。

每个包生成一份临时源码，调用 cjc 编译为静态库。当前基线为 17 个包、334 项。编译失败时保守地把整个包记为未通过，并令命令返回非零。签名拼写直接取自 SQLite，遇到不支持的声明形态直接报错。测试不执行知识库示例或生成的函数。
