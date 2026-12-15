"""Reviewed one-time editorial changes for the 1.0.6 import, keyed by stable IDs."""

import re

# Guide leads must state the rule even when an Agent does not expand a code sample.
LEADS = {
    "language.basic_data_type.8-元组类型.8-4-多元赋值": "元组多元赋值先计算右侧，再依次赋值。用 `(a, b) = (b, a)` 交换变量，用 `_` 忽略对应位置。",
    "language.basic_data_type.10-区间类型-range.10-2-空区间": "步长为正时，半开区间在 `start >= end` 时为空，闭区间在 `start > end` 时为空。负步长反向判断。",
    "language.basic_data_type.11-基本运算符.11-4-关系运算符": "用 `==` 与 `!=` 判断相等性，用 `<`、`<=`、`>` 和 `>=` 比较顺序。",
    "language.cffi.overview.6-完整示例.6-1-结构体-inout": "将仓颉结构体以 `inout` 传给 C，让 C 函数通过指针修改原有字段。",
    "language.cffi.overview.6-完整示例.6-2-堆内存分配": "在堆上为可供 C 访问的结构体分配空间，通过指针调用 C 函数，使用后释放内存。",
    "language.cffi.overview.6-完整示例.6-3-c-回调仓颉函数": "用 `CFunc` 声明函数指针参数，C 端遍历数组并逐元素回调仓颉函数。",
    "language.class.2-对象创建与使用.2-1-创建对象": "以类型名调用构造函数创建实例，如 `let obj = ClassName(args)`。",
    "language.collections.array.3-属性": "数组用 `size` 取长度。`first`、`last` 返回可选值，空数组两者均为 `None`。",
    "language.collections.array.4-元素访问与修改.4-3-交换元素-swap": "用 `swap(index1, index2)` 原地交换数组中两个位置的元素。",
    "language.collections.array.5-切片与分割.5-2-范围赋值": "范围赋值以等长数组替换选中区间的元素。`arr[1..3]` 覆盖下标 1 和 2。",
    "language.collections.array.5-切片与分割.5-3-slice-获取切片": "`slice(start, len)` 按起点和长度取得共享存储的切片。允许零起点和零长度。",
    "language.collections.array.5-切片与分割.5-4-splitat-在指定位置分割": "`splitAt(mid)` 将数组分成共享原存储的两段，第二段从下标 `mid` 开始。",
    "language.collections.array.6-拼接与重复.6-1-concat-拼接": "`concat(other)` 按原数组、参数数组的先后顺序拼成新数组。",
    "language.collections.array.6-拼接与重复.6-2-repeat-重复": "`repeat(n)` 把数组内容连续拼接 n 次，要求次数为正。",
    "language.collections.array.8-填充与反转.8-1-fill-用指定值填充全部元素": "`fill(value)` 原地覆盖所有数组元素。填入对象引用时，各槽位指向同一对象。",
    "language.collections.array.8-填充与反转.8-2-reverse-原地反转": "`reverse()` 原地颠倒数组元素的顺序，返回 `Unit`。",
    "language.collections.array.9-映射与扁平化.9-1-map-元素映射": "`map` 对数组每个元素应用转换函数，按原顺序构造结果数组，元素类型可以改变。",
    "language.collections.array.9-映射与扁平化.9-2-flatten-扁平化二维数组": "`Array<Array<T>>.flatten()` 按顺序拼接各内层数组，得到一维 `Array<T>`。",
    "language.collections.array.10-搜索与查找-需要-t.10-2-indexof-查找元素-子数组位置": "`indexOf` 查找元素或连续子数组第一次出现的下标，找不到时返回 `None`。",
    "language.collections.array.10-搜索与查找-需要-t.10-3-lastindexof-查找最后出现位置": "`lastIndexOf` 返回元素或连续子数组最后一次出现的下标，找不到时返回 `None`。",
    "language.collections.array.10-搜索与查找-需要-t.10-4-removeprefix-removesuffix": "`removePrefix` 和 `removeSuffix` 仅在整个前缀或后缀匹配时移除对应部分。",
    "language.collections.array.10-搜索与查找-需要-t.10-5-trimstart-trimend": "`trimStart` 或 `trimEnd` 从指定一端连续裁去给定集合内的元素，遇到首个不匹配项即停。",
    "language.collections.array.11-相等比较-需要-t": "两个数组相等要求长度相同且各位置的元素分别相等。元素类型要支持 `Equatable<T>`。",
    "language.collections.arraylist.2-构造.构造函数签名": "`ArrayList` 可从集合构造，也可先指定初始容量。预分配容量不会增加元素个数。",
    "language.collections.arraylist.3-属性": "`ArrayList.size` 是元素数，`capacity` 是容量。空列表的 `first` 与 `last` 均为 `None`。",
    "language.collections.arraylist.4-元素访问.4-2-安全访问-get": "`ArrayList.get(index)` 在下标有效时返回 `Some(value)`，越界时返回 `None`。",
    "language.collections.arraylist.4-元素访问.4-3-范围下标-切片": "`ArrayList` 的范围下标返回新的列表。替换结果列表中的元素不会改写原列表对应位置。",
    "language.collections.arraylist.5-添加元素.5-1-尾部追加": "向列表末尾追加单个元素用 `add(element)`，批量追加用命名参数 `add(all: elements)`。",
    "language.collections.arraylist.7-容量管理.7-1-构造时预分配": "`ArrayList<Int64>(1000)` 为列表预留容量，初始 `size` 仍为零。",
    "language.collections.arraylist.12-判空与包含.12-1-contains-需要-t": "`ArrayList.contains` 按相等性判断元素是否已存在，需要 `T <: Equatable<T>`。",
    "language.collections.arraylist.13-相等比较-需要-t": "两个列表相等要求长度相同，且元素按顺序逐一相等。",
    "language.collections.hashmap.2-构造.构造函数签名": "`HashMap` 可从键值对数组构造。同一个键出现多次时，后面的值覆盖前面的值。",
    "language.collections.hashmap.3-属性": "`HashMap.size` 统计当前键值对数，`capacity` 表示内部容量。",
    "language.collections.hashmap.4-添加与更新.4-1-add-添加单个键值对": "`HashMap.add(key, value)` 插入新键返回 `None`，更新已有键返回 `Some(旧值)`。",
    "language.collections.hashmap.5-查询.5-2-安全访问-get": "`HashMap.get(key)` 返回可选值，键不存在时得到 `None`，适合配合模式匹配处理缺失键。",
    "language.collections.hashmap.5-查询.5-3-contains-键是否存在": "`contains(key)` 检查单个键，`contains(all: keys)` 判断给定的键是否全部存在。",
    "language.collections.hashmap.5-查询.5-4-keys-values-toarray": "用 `keys()`、`values()` 获取键和值的集合。需要键值对数组时用 `toArray()`。",
    "language.collections.hashmap.11-相等比较-需要-v": "哈希映射按键及其关联值比较，相等性与插入顺序无关。",
    "language.collections.hashset.2-构造.构造函数签名": "从数组创建 `HashSet` 时自动去重。容量参数只预留空间，不会添加元素。",
    "language.collections.hashset.3-属性": "`HashSet.size` 统计去重后的元素数，`capacity` 是当前内部容量。",
    "language.collections.hashset.5-查询.5-1-contains-元素是否存在": "用 `contains(element)` 判断集合成员关系，用 `contains(all: elements)` 检查全部元素。",
    "language.collections.hashset.7-集合运算.7-1-交集": "交集 `a & b` 产生一个新集合，只保留两个集合共有的元素。",
    "language.collections.hashset.7-集合运算.7-2-并集": "并集 `a | b` 把两个集合中的元素合并到新集合，重复元素只保留一次。",
    "language.collections.hashset.7-集合运算.7-3-差集": "差集 `a - b` 返回属于左侧集合但不属于右侧集合的元素。交换操作数通常会改变结果。",
    "language.collections.hashset.7-集合运算.7-4-子集判断": "`a.subsetOf(b)` 判断 a 的所有元素是否都在 b 中，允许两个集合相等。",
    "language.collections.hashset.7-集合运算.7-5-保留交集元素-retain": "`retain(all: other)` 原地删除不在另一集合中的元素，保留交集。",
    "language.collections.hashset.12-相等比较": "两个集合相等要求所含元素完全相同，插入顺序和迭代顺序都不影响结果。",
    "language.concurrency.5-终止线程.5-2-synccounter": "使用 `std.sync.SyncCounter` 等待一组任务完成。每个任务完成后调用 `dec()`，等待方调用 `waitUntilZero()`。",
    "language.for.2-range-区间类型.2-3-空区间": "当两端相等且步长非零时，半开区间不执行循环体，闭区间执行一次。递减遍历还应检查步长方向。",
    "language.function.4-lambda-表达式.4-2-返回类型推断": "Lambda 的返回类型优先由上下文推断。缺少上下文时取最后一个表达式的类型，空函数体推断为 `Unit`。",
    "language.generic.7-泛型约束.7-4-类约束": "使用 `where T <: Animal` 声明类上界，类型实参可以是 Animal 本身或其子类。",
    "language.macro.overview.6-典型示例代码.6-5-非属性宏-自动生成-tostring": "让声明宏 `@AutoToString` 读取类的字段，并在编译时为类生成 `toString` 方法。",
    "language.macro.build.3-使用-cjpm-构建-推荐.3-1-项目结构": "将宏定义放入独立模块，主项目通过路径依赖引入宏包。",
    "language.package.2-包声明.2-2-目录结构与包声明示例": "子目录的包声明应包含上级包名。例如根包为 `default` 时，`src/network/http` 对应 `default.network.http`。",
    "language.package.5-顶层访问修饰符.5-3-访问级别约束": "公开函数签名不能暴露访问级别更低的类型，但函数体内可以使用当前作用域可见的私有类型。",
    "language.string.2-构造": '空串可以写成 `""`、`String()` 或 `String.empty`。还可从 Rune 数组创建字符串。',
    "language.string.3-属性": '`String.size` 表示 UTF-8 字节数。例如 `"你好"` 的长度是 6，包含两个 Rune。',
    "language.string.4-静态方法.4-1-join-拼接字符串数组": "用 `String.join(strArray, delimiter: 分隔符)` 拼接字符串数组。省略分隔符时直接连接。",
    "language.string.4-静态方法.4-3-fromutf8unchecked-不校验构造-unsafe": "`String.fromUtf8Unchecked` 必须在 unsafe 上下文调用。只在已保证输入符合 UTF-8 时使用，否则选 `fromUtf8`。",
    "language.string.5-搜索与检查.5-1-contains-包含子串": "`String.contains(str)` 区分大小写，判断目标字符串是否包含指定子串。",
    "language.string.5-搜索与检查.5-2-startswith-endswith-前缀-后缀检查": "用 `startsWith(prefix)` 检查字符串前缀，用 `endsWith(suffix)` 检查后缀。",
    "language.string.5-搜索与检查.5-3-indexof-查找首次出现位置": "`indexOf` 查找字节或子串首次出现的位置，结果是可选的 UTF-8 字节下标。",
    "language.string.5-搜索与检查.5-4-lastindexof-查找最后出现位置": "`lastIndexOf` 查找字节或子串最后一次出现的位置，结果是可选的 UTF-8 字节下标。",
    "language.string.8-裁剪-trim.8-2-自定义裁剪": "`trimStart`、`trimEnd` 分别从首尾移除连续匹配的字符，可用 Rune 数组或字符串指定字符集合。",
    "language.string.12-拼接与重复.12-1-运算符-字符串拼接": "用 `+` 按顺序连接两个字符串，生成新的字符串。",
    "language.string.12-拼接与重复.12-2-运算符-重复": '用 `*` 重复字符串，如 `"ab" * 3` 得到 `"ababab"`。',
    "language.string.12-拼接与重复.12-3-字符串插值-expr": "在字符串字面量中用 `${expr}` 插入表达式的结果。",
    "language.string.12-拼接与重复.12-4-string-join-拼接数组": '`String.join(parts, delimiter: "-")` 在相邻两项之间放一个连字符，末尾不追加。',
    "language.string.13-转换.13-1-转为字节数组": "`toArray()` 复制 UTF-8 字节。`rawData()` 需要 unsafe 上下文，禁止修改返回的底层数组。",
    "language.struct.2-创建结构体实例.2-2-修改实例成员须满足两个条件": "要直接修改结构体实例的字段，持有实例的变量和目标字段都必须声明为 `var`。",
    "tools.chir-dis.1-命令": "`chir-dis` 将指定文件中的 CHIR 转成可阅读的文本，便于检查中间表示。",
    "tools.cjdb.3-断点.3-1-源码断点": "在 cjdb 中用 `b test.cj:4` 按源文件和行号设置断点。",
    "tools.cjdb.3-断点.3-2-函数断点": "在 cjdb 中用 `b test` 按函数名设置断点。",
    "tools.cjdb.3-断点.3-3-条件断点": "在断点命令中使用 `--condition` 指定条件，表达式成立时暂停执行。",
    "tools.cjdb.3-断点.3-4-继续执行": "在 cjdb 中输入 `c` 继续执行，直到再次遇到断点或程序结束。",
    "tools.cjdb.5-变量查看与修改.5-2-修改变量": "用 `set a=30` 修改当前上下文的基础数值变量。",
    "tools.cjdb.8-仓颉线程": "`cjthread list` 列出仓颉线程，便于检查并发程序的暂停位置。",
    "tools.cjpm.2-项目结构与-cjpm-toml.2-1-目录结构": "`cjpm.toml` 保存模块配置，源码放在 `src/`，构建产物由 cjpm 写入 `target/`。",
    "tools.cjtrace-recover.1-命令选项": "`cjtrace-recover` 使用映射文件还原混淆后的调用栈，分别用 `-f` 和 `-m` 指定栈文件和映射文件。",
}

# Keep guide declarations aligned with parameter names and unsafe qualifiers in std.core.
SPELLINGS = {
    "swap(i: Int64, j: Int64)": "swap(index1: Int64, index2: Int64)",
    "splitAt(index: Int64)": "splitAt(mid: Int64)",
    "repeat(times: Int64): Array<T>": "repeat(n: Int64): Array<T>",
    "ndexOf(subArray: Array<T>)": "ndexOf(elements: Array<T>)",
    "join(strArr: Array<String>": "join(strArray: Array<String>",
    "compare(other: String): Ordering": "compare(str: String): Ordering",
    "equalsIgnoreAsciiCase(other: String)": "equalsIgnoreAsciiCase(that: String)",
    "static func fromUtf8Unchecked(": "unsafe static func fromUtf8Unchecked(",
    "func rawData(): Array<Byte>": "unsafe func rawData(): Array<Byte>",
    "class Zoo<T> where T <: Equatable<T> {}": "open class Animal {}\nclass Zoo<T> where T <: Animal {}",
}
for operation in ("trimStart", "trimEnd"):
    for name in ("elements: Array<T>", "chars: Array<Rune>", "str: String"):
        SPELLINGS[f"{operation}({name})"] = f"{operation}(set: {name.split(': ')[1]})"


def correct(doc, text):
    text = text.replace('cjc-version = "1.1.3"', 'cjc-version = "1.0.6"')
    if doc.startswith("language."):
        for old, new in SPELLINGS.items():
            text = text.replace(old, new)
        for scope in ("cffi", "macro"):
            if doc.startswith("language." + scope + "."):
                text = text.replace(
                    "`./build/README.md`", f"`--node language.{scope}.build --view indexes`"
                )
    if doc.startswith("language.reflect_and_annotation."):
        text = text.replace(
            "仅在 `--test`/`--mock=on` 编译时允许",
            "编译时须启用 `--test` 且不能指定 `--mock=off`。仅传 `--mock=on` 无效。",
        )
    if doc.startswith("language.concurrency.4-同步机制.4-2-"):
        text = text.replace(
            "抛出 `IllegalSynchronizationStateException`",
            "抛出 `std.sync` 包中的 `IllegalSynchronizationStateException`",
        )
    if doc.startswith("language.collections.hashmap.5-查询"):
        text = text.replace(
            "返回指定键的引用视图，键不存在时返回空视图",
            "键不存在时，读 `HashMap` 视图的 `value` 得到 `None`。删除已有键后须重新获取视图。",
        )
    if doc.startswith("std.collection.interface.mapentryview"):
        text = (
            text.replace(
                "返回视图中的 key，如果视图的 key 不在原始映射中，则返回一个该 key 的空视图。",
                "返回创建视图时指定的键。即使映射中没有这个键，仍可读取该键。",
            )
            .replace(
                "读取或修改视图对应原始映射的 value。",
                "通过视图读取或更新映射的值。删除已有键后须重新获取视图。",
            )
            .replace(
                "设置为 `None` 时，则会删除当前 Entry，删除完之后仍然能继续使用该视图。",
                "对已有键写入 `None` 即删除条目。Linux x86-64 1.0.6 实测与原文有差异，"
                "`HashMap` 和 `TreeMap` 删除后再读写原视图的 `value` 均抛出 `ConcurrentModificationException`。"
                "新建视图时若键不存在，读取 `value` 在前者返回 `None`，在后者抛出 `NoneValueException`。",
            )
        )
    for collection, behavior in (
        ("hashmap", "键不存在时读取视图的 `value` 得到 `None`。"),
        ("treemap", "键不存在时读取视图的 `value` 会抛出 `NoneValueException`。"),
    ):
        owner = "std.collection.class." + collection
        if doc in (owner, owner + ".entryview"):
            text = text.replace(
                "如果不包含特定键，返回一个空的引用视图。", behavior + "删除已有键后须重新获取视图。"
            )
            text = text.replace(
                "功能："
                + behavior
                + "删除已有键后须重新获取视图。如果包含特定键，则返回该键对应的元素的引用视图。",
                "Linux x86-64 1.0.6 实测，向缺失键的视图写入 `Some(v)` 可插入该值。"
                "对已有键写入 `None` 后，再读写原视图的 `value` 会抛出 `ConcurrentModificationException`。",
            )
    if doc.startswith("std.net.class.ipprefix"):
        text = text.replace(
            "将 IP 协议的 Socket 字符串转换为 IPPrefix 对象，如果不是合法字符串，则返回 `None`。",
            "解析 IP 前缀时，格式不匹配通常返回 `None`，但 IPv4 前缀长度越界（如 /99）会抛出 `IllegalArgumentException`。",
        ).replace("IP 协议的 Socket 字符串", "IP 前缀字符串")
    if doc in ("std.core.struct.array", "std.core.struct.array.slice"):
        text = text.replace("获取数组切片。", "取得共享原数组存储的切片，允许起点或长度为零。")
    if doc == "std.core.struct.array.slice":
        text = text.replace("取值需大于 0，且 start + len", "取值需大于等于 0，且 start + len")
        text = text.replace(
            "切片的长度，取值需大于 0。", "切片的长度，允许为 0。此时也允许从数组末尾起切。"
        )
    for name in ("Assert", "Expect"):
        text = text.replace(f"@{name}customAssertion", f"@{name}[customAssertion](arguments)")
    text = text.replace(
        "2. 不能从其他类继承。", "2. 不可继承一般类。可继承标有 `@TestTemplate` 的抽象测试模板类。"
    )
    text = text.replace(
        "但必须可无参构造且不能继承其他类。",
        "须能无参构造。需要复用基类时可继承 `@TestTemplate` 抽象测试模板。",
    )
    text = text.replace(
        "`cjfmt` 1.0.5 没有 check/dry-run 模式。", "1.0.6 的 `cjfmt -h` 未列出 check 或 dry-run 选项。"
    )
    text = text.replace("1.0.5.1 接受非标准整数前缀", "1.0.6.1 接受非标准整数前缀")
    text = text.replace("1.0.5 边界：", "历史边界记录（1.0.5，迁移时需复核）：")
    if doc == "tools.cjc.diagnostics":
        text = re.sub(
            r"(?m)^- `--scan-dependency` .*",
            "- `cjc --scan-dependency module.cjo` 以 JSON 输出依赖信息。"
            "Linux x86-64 的 1.0.6 工具链不接受把单个 .cj 源文件直接当作 .cjo 输入。",
            text,
        )
    return text


def apply(db):
    """Update both the guides and their summary tables. Preserve code and the source digests."""
    rows = {r["id"]: dict(r) for r in db.execute("SELECT * FROM documents ORDER BY rowid")}
    for doc, lead in LEADS.items():
        row = rows[doc]
        old = row["summary"]
        if "syntax-1373011811-2" in row["body"]:
            start = row["body"].index(old)
            end = row["body"].index("## 已验证的 AutoToString")
            row["body"] = row["body"][:start] + row["body"][end:]
        elif not old.startswith("- "):
            row["body"] = row["body"].replace("\n" + old + "\n", "\n" + lead + "\n")
        row["summary"] = lead
        parent = rows[row["parent_id"]]
        parent["body"] = parent["body"].replace(old.replace("|", r"\|"), lead.replace("|", r"\|"))
        if parent["summary"] == old:
            parent["summary"] = lead
    rows["references"]["title"] = "仓颉 1.0.6 知识库"
    for doc, row in rows.items():
        body = correct(doc, row["body"])
        summary = correct(doc, row["summary"])
        db.execute(
            "UPDATE documents SET title=?,summary=?,body=? WHERE id=?",
            (row["title"], summary, body, doc),
        )
