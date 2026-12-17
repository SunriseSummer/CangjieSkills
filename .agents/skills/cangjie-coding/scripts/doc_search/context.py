"""Query context independent of any particular knowledge tree or path."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re

from .query import ascii_identifier_present


# Intent groups combine a subject with a relation. A word such as “first”
# alone cannot tell us whether to retrieve a collection property or a method
# that replaces the first match. Keep the expansions in the query language
# and in the vocabulary of declarations, independent of node IDs.
_RELATIONS = (
    (r"调用运算符|call operator", r"实例|对象|instance|object", "函数调用运算符"),
    (r"堆栈|栈轨迹|stack trace", r"打印|print", "printstacktrace"),
    (r"\berror\b|错误类", r"堆栈|栈轨迹|stack trace", "error-api"),
    (r"泛型枚举|generic enum|enum.+type [A-Z]\b", r"构造|construct|declar", "声明"),
    (r"比较器|比较函数|comparator", r"\bbool\b|布尔", "lessthan"),
    (r"比较器|比较函数|comparator", r"\bordering\b", "ordering"),
    (r"整数|integer", r"按位|bitwise", "整数支持的运算"),
    (r"枚举|\benum\b", r"泛型|type [A-Z]\b|generic", "泛型枚举"),
    (r"子接口|(?:child|sub) ?interface", r"重写|覆盖|redecl|overrid", "子接口覆盖"),
    (r"函数|function", r"存到|存入|赋给|作为值|传递|first.class|store", "一等值"),
    (r"for\b|循环", r"\biterable\b", "for-in"),
    (r"cjlint|告警|warning", r"行号|行范围|line numbers?", "规则级"),
    (r"cjpm", r"安装|卸载|\buninstall\b|\binstall\b", "安装与卸载"),
    (r"\.chir\b|CHIR 文件", r"转换|转为|文本|可读|convert|readable", "转换文件"),
    (r"workspace", r"\bpackage\b", "关键规则"),
    (r"\brange\b", r"类型|约束|声明|type|constraint", "类型签名"),
    (r"模式|pattern", r"嵌套|nest", "模式嵌套"),
    (r"cjdb|断点|breakpoint", r"\.cj\b|[0-9]+\s*行|line", "源码断点"),
    (r"datamodel", r"取回|获取|读取|unwrap|extract", "getvalue"),
    (r"类成员|class member", r"访问|修饰符|visibility", "访问修饰符"),
    (r"函数体|函数内|函数里|inside (?:a )?function", r"声明|定义|declar|defin", "嵌套函数"),
    (r"隐式|自动|implicit|automatic", r"提升|转换|拓宽|widen|convert", "无隐式转换"),
    (r"运行时|run.?time", r"判断|检查|是否|test|check|whether", "is-运算符"),
    (r"接口扩展", r"直接扩展", "两个类别"),
    (
        r"\bconst\s*(?:变量|variable)",
        r"声明|初始化|赋值|初值|initial|declar",
        "const 变量",
    ),
    (r"字符串|\bstring\b", r"切片|范围下标|截取|slice", "string"),
    (r"字符串|\bstring\b", r"切片|范围下标|截取|slice", "切片"),
    (r"\?\?", r"优先级|括号|precedence|parenthes", "合并运算符"),
    (r"摘要|digest", r"长度|length|多少字节|how many bytes", "size"),
    (r"排除|忽略|exclude", r"目录|文件|路径|directory|file", "文件级"),
    (
        r"extend|扩展",
        r"增加.{0,12}字段|新增.{0,12}字段|存储|限制|stored field",
        "不能做",
    ),
    (r"扩展|extend", r"导入|import", "导入规则"),
    (r"重载|overload", r"选|优先|调用|解析|resolution", "重载解析"),
    (r"build\.cj|构建脚本|build script", r"依赖|dependenc", "构建脚本依赖"),
    (r"cjpm", r"平台|目标|target|跨系统", "交叉编译"),
    (r"别名|alias", r"约束|限制|局部|嵌套|规则|inside|recursive", "规则"),
    (r"宏|macro", r"嵌套|又写|展开顺序|nested", "嵌套宏"),
    (r"匹配值|match", r"没有|不给|省略|无匹配值|without", "无匹配值"),
    (r"键|key", r"一次|多个值|全部|所有值|all values", "getall"),
    (r"derive|派生", r"包含|指定|也处理|include", "deriveinclude"),
    (r"清除|清空|clear", r"引用|ref|容器|集合", "clear"),
    (r"完整函数|完整代码|示例|example", r"安全转|数值转|窄化|narrow", "narrowing"),
    (r"接口|interface", r"满足|已有|不用重写|扩展", "接口扩展"),
    (r"加|增加|新增|添加", r"点调用|自定义方法|成员方法", "直接扩展"),
    (r"集合|\b\w*set\b", "只(属于|在|有)|不在另|独有|排除|去掉共有|difference", "差集"),
    (r"集合|\b\w*set\b", "同时属于|共同元素|共有元素|公共元素|intersection", "交集"),
    (r"集合|\b\w*set\b", "合并|并起来|union", "并集"),
    (
        r"变量|元组|variables?|tuple",
        "交换|互换|同时赋值|并行赋值|swap|multiple assignment",
        "多元赋值",
    ),
    (r"区间|\brange\b", "为空|空区间|没有元素|无元素|empty", "空区间"),
    (
        r"并发|线程|任务|tasks?|threads?",
        "计数器|倒计时|归零|等待全部|countdown|latch",
        "synccounter",
    ),
    (
        r"访问控制|修饰符|\b(?:public|private|protected|internal)\b",
        "可见|私有|访问|签名|公开|visibility",
        "访问级别",
    ),
    (r"队列|入队|出队|queue", "非阻塞|不等|不要等|立即返回|non.blocking", "非阻塞"),
    (r"非阻塞|不等|不要等|立即返回|non.blocking", "入队|放入|enqueue", "tryadd"),
    (
        r"非阻塞|不等|不要等|立即返回|non.blocking",
        "出队|取走|取出|dequeue",
        "tryremove",
    ),
    (r"数组|\barray\b", r"\[.*\.\.|取一段|取出一段|截取|slice", "切片"),
    (r"读取|输入流|\bread\b|inputstream", "缓存|缓冲|分块|流式|buffer", "字节流"),
    (r"结构体|struct|本地库|动态库", r"\bC\b|C语言|C ABI|内存布局", "cffi"),
    (r"泛型|类型|type", r"别名|alias", "类型别名"),
    (r"替换|替代|replace", "匹配|正则|regex|子串|字符串", "replace"),
    (r"文件|file", "追加|附加|append", "appendto"),
    (r"文件|file", "覆盖写|覆写|overwrite", "writeto"),
    (r"客户端|服务端|client|server", "配置|设置|构建|configure", "builder"),
    (r"类|对象|class", "同一接口|统一接口|多态|polymorph", "多态"),
    (r"子包|父包|顶层|作用域|命名空间|scope", "重名|同名|名字冲突|name clash", "同名"),
    (r"异常|exception", r"catch|捕获", "catchpattern"),
    (r"时长|间隔|频率|duration", r"重复|定时|repeat", "repeatduring"),
    (r"次数|\d\s*次|times", r"重复|定时|timer", "repeattimes"),
    (r"参数|argument|parameter", r"变长|不定长|不定个数|variadic", "变长参数"),
    (r"返回|return", r"推断|推导|infer", "返回类型推断"),
    (r"仓颉|SDK|1\.\d+\.\d+", r"升级|迁移|切到|改动|migration", "升级"),
    (r"代码|文件|格式化", r"行号|\d+\s*行|部分行|行范围", "片段格式化"),
)

RELATIONS = tuple(
    (re.compile(subject, re.I | re.ASCII), re.compile(verb, re.I | re.ASCII), concept)
    for subject, verb, concept in _RELATIONS
)


# Overflow interfaces use a common policy + operation naming scheme.
_POLICIES = {
    "饱和|saturat": "saturating",
    "进位|carry": "carrying",
    "检查|checked": "checked",
    "抛出|throwing": "throwing",
    "回绕|wrapping": "wrapping",
}
_OPERATIONS = {
    "加法|相加|addition": "add",
    "减法|相减|subtract": "sub",
    "乘法|相乘|multipli": "mul",
    "除法|相除|division": "div",
    "取模|取余|余数|remainder": "mod",
    "乘方|幂运算|power": "pow",
    "自增|increment": "inc",
    "自减|decrement": "dec",
    "左移|left shift": "shl",
    "右移|right shift": "shr",
    "取负|negat": "neg",
}


def related_concepts(query):
    concepts = [
        concept
        for subject, verb, concept in RELATIONS
        if subject.search(query) and verb.search(query)
    ]

    for rule, policy in _POLICIES.items():
        if re.search(rule, query, re.I):
            concepts.extend(
                policy + suffix
                for op, suffix in _OPERATIONS.items()
                if re.search(op, query, re.I)
            )
    for sign, width in re.findall(
        r"\b(unsigned|signed) (8|16|32|64)[ -]?bit", query, re.I
    ):
        concepts.append(("uint" if sign.lower() == "unsigned" else "int") + width)
    return concepts


_ANNOTATED = re.compile(r"@?\b[A-Za-z_]\w*\b", re.ASCII)
_GENERIC = re.compile(r"\b[A-Z]\w*<\s*\w+(?:\s*,\s*\w+)*\s*>", re.ASCII)
_OPERATORS = re.compile(r"\|\||&&|\?\?|\?\.|\.\.=|\|>|~>|==|!=")
_PHRASE = re.compile(r"[\u3400-\u9fff]{4,}")
_CODE_WORDS = re.compile(
    r"\b(?:if|while|for)\s+let\b|\btry.with.resources\b", re.I | re.ASCII
)
_SKIP = {
    "None",
    "Some",
    "The",
    "What",
    "How",
    "When",
    "Can",
    "Does",
    "Why",
    "Where",
    "Show",
    "Which",
    "Cangjie",
}


@dataclass(frozen=True)
class Context:
    identifiers: tuple[str, ...]
    type_shapes: tuple[str, ...]
    literals: tuple[str, ...]
    prop: bool

    @classmethod
    @lru_cache(maxsize=256)
    def parse(cls, query: str) -> Context:
        # Preserve case before token normalization. An identifier embedded in
        # prose can be much more discriminating than its Han bigram neighbors.
        identifiers = tuple(
            dict.fromkeys(
                name
                for name in _ANNOTATED.findall(query)
                if len(name) > 2 and name not in _SKIP and name != name.lower()
            )
        )
        shapes = tuple(
            re.sub(r"\s+", "", application).casefold()
            for application in _GENERIC.findall(query)
            if re.search(r"[A-Za-z_]\w+", application.partition("<")[2], re.ASCII)
        )
        literals = (
            *_OPERATORS.findall(query),
            *(x.casefold() for x in _CODE_WORDS.findall(query)),
        )
        return cls(
            identifiers,
            shapes,
            literals,
            bool(re.search(r"属性|\bprop(?:erty)?\b", query, re.I | re.ASCII)),
        )

    def score(
        self, query: str, record: dict, fields: dict[str, str], matches: tuple
    ) -> int:
        bonus = 0
        label = fields["title"]
        kind = record["kind"]
        # Exact groups carry more information than many disconnected bigrams.
        if any(lit in label or lit in label.replace("-", " ") for lit in self.literals):
            bonus += 500
        if self.type_shapes and kind == "api-member":
            signatures = re.sub(r"\s+", "", fields["signature"])
            if any(":" + shape in signatures for shape in self.type_shapes):
                bonus += 940
        if kind == "example-leaf" and re.search(
            r"完整函数|完整代码|\bshow\b|\bexample\b", query, re.I
        ):
            bonus += 460
        if (
            kind == "api-member"
            and len(self.identifiers) >= 2
            and "(" in label
            and "std." in query
        ):
            # A pair of explicit type names disambiguates overloads more
            # reliably than words from general prose surrounding the call.
            if (
                sum(
                    ascii_identifier_present(label, s.casefold())
                    for s in self.identifiers
                )
                >= 2
            ):
                bonus += 690
        if kind == "api-member" and "解析" in query:
            # Distinguish parse<Type> from a same-named property or data type.
            for noun, suffix in (
                ("表达式", "expr"),
                ("类型", "type"),
                ("声明", "decl"),
            ):
                if noun in query and "parse" + suffix in label:
                    bonus += 250
        if self.prop and ".prop-" in record["id"]:
            bonus += 180
        if kind in {"guide-leaf", "example-leaf"}:
            if any(s in query for s in _PHRASE.findall(label)):
                bonus += 245
        if kind in {"guide-index", "example-category"} and len(matches) >= 2:
            bonus -= 175
        if len(matches) > 1:
            bonus += 35 * min(len(matches) - 1, 6)
        if self.identifiers:
            subject = self.identifiers[0]
            first = re.match(r"[A-Z]\w*", record["title"], re.ASCII)
            if (
                first
                and first[0] == subject
                and kind in {"api-member", "api-member-index"}
            ):
                bonus += 240
            if kind == "api-member" and any(
                record["title"].endswith("." + identifier)
                for identifier in self.identifiers[1:]
            ):
                bonus += 315
            if kind in {"guide-leaf", "example-leaf"} and len(matches) >= 4:
                bonus += 75
            if kind in {"guide-leaf", "example-leaf"} and any(
                ascii_identifier_present(fields.get("content", ""), word.casefold())
                for word in self.identifiers
            ):
                bonus += 115
        if label.endswith(("概述", "概述与共同规则")) and len(query) > 12:
            bonus -= 180
        return bonus
