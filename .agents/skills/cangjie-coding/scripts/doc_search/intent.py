"""Language-specific query interpretation. Rules emit concepts, never page IDs."""

from __future__ import annotations

import re
from functools import lru_cache

from .backend import current_backend
from .content import searchable_page_content
from .context import related_concepts
from .tokenizer import words

FOREIGN = re.compile(
    r"(?<![A-Za-z_0-9])(?:python|rust|kotlin|typescript|javascript|java|swift(?:ui)?|scala|ruby|php|"
    r"pandas|matplotlib|npm|react|node\.js|pytorch|numpy|vue|spring|postgresql|kubernetes|c\+\+|c#|^go)(?![A-Za-z0-9_])",
    re.I,
)
PACKAGE_REF = re.compile(r"(?<![a-zA-Z0-9_])stdx?(?:\.@?[a-zA-Z_][a-zA-Z_0-9]*){2,}")
# Match plain generic application syntax, not numeric ranges or an arbitrary
# comparison. The names of the example types need not occur in the database.
APPLICATION = re.compile(r"\b([A-Z]\w*)<([A-Z]\w*)>", re.ASCII)
NUMBER = re.compile(r"\b(?:u?int(?:8|16|32|64|native)|float(?:16|32|64))\b", re.I | re.ASCII)


def unsupported_request(query: str) -> bool:
    if re.search(
        r"输入法|仓颉造字|五笔|五线谱|调号|(?<!大)小调(?!整)|重码|键盘|\bmoon\b", query, re.I
    ) and not re.search(r"代码|程序|仓颉语言|cangjie|\b(?:stdx?|class|package)\b", query, re.I):
        return True
    if (
        FOREIGN.search(query)
        and not PACKAGE_REF.search(query)
        and not re.search(r"仓颉|cangjie|ffi|互操作|迁移|equivalent|对应", query, re.I)
    ):
        return True
    if re.search(r"\bcj(?:pm|c|cov|lint|db|fmt|prof)\b", query, re.ASCII):
        for flag in re.findall(r"(?<![\w-])--[A-Za-z][a-zA-Z0-9_-]*", query):
            if re.search(r"\bcjpm\s+run\b", query, re.ASCII) and re.search(
                r"转发|透传|传给|pass through", query, re.I
            ):
                continue
            row = (
                current_backend()
                .connection()
                .execute(
                    "SELECT 1 FROM documents WHERE domain='tools' AND instr(body,?) LIMIT 1",
                    (flag,),
                )
                .fetchone()
            )
            if row is None:
                return True
    return False


def supports_packages(query, records):
    """Do not use an unrelated member as evidence of a qualified API."""
    for tool in re.findall(r"\bcj(?:pm|c|cov|lint|db|fmt|prof)\b", query, re.ASCII):
        if not any(
            tool in rec["id"].split(".")
            or tool in rec["summary"]
            or tool in searchable_page_content(rec["path"])
            for rec in records
        ):
            return False
    for name in PACKAGE_REF.findall(query):
        parts = name.replace("@", "").casefold().split(".")
        valid = False
        for rec in records:
            if not rec.get("package"):
                continue
            package = rec["package"].casefold().split(".")
            if package != parts[: len(package)]:
                continue
            declarations = {word.casefold() for word in words(rec["title"] + " " + rec["id"])}
            if all(part in declarations for part in parts[len(package) :]):
                valid = True
                break
        if not valid:
            return False
    if re.search("签名|参数表|是否可用|是否存在|有这个|method signature|does .* exist", query, re.I):
        for owner, action in re.findall(r"([A-Z][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)", query):
            name = owner.casefold(), action.casefold()
            if not any(
                all(
                    term in {w.casefold() for w in words(rec["title"] + " " + rec["id"])}
                    for term in name
                )
                for rec in records
            ):
                return False
    return True


def edit_one(a: str, b: str) -> bool:
    """Exactly one substitution, insertion, deletion or adjacent transposition."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(b) < len(a):
        a, b = b, a
    idx = next((i for i, char in enumerate(a) if char != b[i]), len(a))
    if len(a) < len(b):
        return a[idx:] == b[idx + 1 :]
    return idx < len(a) and (
        a[idx + 1 :] == b[idx + 1 :]
        or a[idx : idx + 2][::-1] == b[idx : idx + 2]
        and a[idx + 2 :] == b[idx + 2 :]
    )


@lru_cache(maxsize=1)
def vocabulary(backend):
    vocabulary = set()
    for row in backend.connection().execute(
        "SELECT title,kind,id FROM documents WHERE kind IN "
        "('api-type','api-member','api-member-index','guide-topic')"
    ):
        title, kind, doc_id = row
        if kind == "guide-topic":
            vocabulary.add(doc_id.split(".")[-1].casefold())
        else:
            match = re.match(r"@?([A-Za-z_][A-Za-z0-9_]*)", title.rsplit(".", 1)[-1])
            if match:
                vocabulary.add(match[1].casefold())
    return vocabulary


def corrections(query: str) -> list[str]:
    """Approximate only likely names, and only when one correction is unique."""
    if PACKAGE_REF.search(query):
        return []
    result = []
    for word in words(query):
        if not word.isascii() or len(word) > 100:
            continue
        if not (len(word) >= 5 and any(c.isupper() for c in word) or word.startswith("cj")):
            continue
        if word.istitle() and len(query.split()) > 4 and query.isascii():
            # English proper nouns are weak typo evidence without code syntax.
            continue
        vocabulary_set = vocabulary(current_backend())
        term = word.casefold()
        if term in vocabulary_set:
            continue
        matches = [s for s in vocabulary_set if edit_one(term, s)]
        if len(matches) == 1:
            result.append(matches[0])
    return result


# Common semantic operations expressed as the vocabulary used in declarations
# and titles. Multiple independent signals can reinforce the same candidate.
CLUES = {
    "星期几|周几|day of (?:the )?week|weekday": "dayofweek",
    "逻辑与|逻辑或|短路求值|short.circuit|logical (?:and|or)": "逻辑运算符",
    "仿函数|像函数|callable object|functor": "函数调用运算符",
    "裁剪|去除首尾|trim (?:both|leading)": "trimstart",
    "裁剪|去除首尾|trim (?:both|trailing)": "trimend",
    "inside (?:a )?function|local scope": "函数内",
    "function pointer|函数指针": "cfunc",
    "default (?:parameter|argument)|named default": "默认参数",
    "macro package|宏包": "宏包",
    "do.while": "do-while",
    "左移|右移|bitwise|(?:bit|left|right) shift": "位运算符",
    "compound assignment|复合赋值": "复合赋值",
    "可反驳|refutability": "可反驳性",
    "位置参数|非选项|positional arguments": "nonoptions",
    "读完|读到末尾|read to (?:the )?end": "readtoend",
    "optional type|nullable type|optional value|可选值类型": "option",
    "generic type|type parameter|generic argument": "泛型",
    "named arguments?|named parameters?": "命名参数",
    "reference semantics|reference type": "引用类型",
    "value semantics|value type": "值类型",
    "pattern matching|match guard": "模式匹配",
    "string interpolation|字符串插值": "插值",
    "anonymous function": "lambda",
    "捕获.*变量|capture.*variable": "捕获",
    "overrid(e|ing).*method": "重写",
    "unit tests?": "unittest",
    "hash table|key.value pairs?": "hashmap",
    "ascending order|descending order|stable sort": "sort",
    "有序集合|排序集合|sorted set|ordered set": "treeset",
    "有序映射|有序字典|sorted map": "treemap",
    "逆序遍历|反向遍历|从大到小|descending iterator": "backward",
    "正序遍历|从小到大|升序遍历": "forward",
    "倒数|倒着|步长|每次减|负步|count down": "步长",
    "扩容|预留容量|预分配|reserve capacity": "reserve",
    "第一个|首个|第一个元素|首元素": "first",
    "最后一个(?!参数)|末尾元素|末元素": "last",
    "最后一个参数|括号外|尾随|trailing lambda": "尾随",
    "(?:下标|索引).*(?:元素|元组)|(?:元素|元组).*(?:下标|索引)|带索引|with index": "enumerate",
    "(?:安全|缺失|不存在|查不到).*(?:键|取值)|缺键|键不存在": "get",
    "交集|保留.*也有": "retain",
    "逆序|翻转|倒转": "reverse",
    "值拷贝|值复制|引用拷贝|浅拷贝|共享底层|值语义|引用语义|shallow copy": "引用类型",
    "原始标识符|关键字.*(?:名字|名用|转义)|保留字.*标识符": "原始标识符",
    "多行.*字符串|原始字符串|raw string": "字面量",
    "重定义|\\bredef\\b": "重定义",
    "重写|\\boverride\\b": "重写",
    "下标.*赋值": "索引运算符",
    "模式守卫|case.*条件": "模式守卫",
    "泛型.*(?:约束|where)|where.*泛型": "接口约束",
    "协变|逆变|不变性|variance": "型变",
    "递归结构体": "递归结构体",
    "表达式类型|expressions?": "表达式",
    "抛出异常|throws|exception handling": "异常",
    "循环体|for.in loop|iterable|custom iterator": "iterable",
    "自定义容器|own container|custom container": "iterator",
    "排除|exclude": "exclude",
    "关闭代理|禁用代理|不使用代理|不用代理|no proxy": "noproxy",
    "原始查询|未解码.*查询": "rawquery",
    "请求头.*替换|替换.*请求头": "setheaders",
    "主机名|host name": "hostname",
    "测试依赖|测试专用|只给测试|仅测试|test.dependencies": "测试依赖",
    "指定目录.*报告|xml.*报告|报告.*xml": "xml",
    "交叉编译|cross compil": "交叉编译",
    "分支覆盖|branch coverage": "分支覆盖",
    "条件断点|conditional breakpoint": "条件断点",
    "宏.*插入|插值": "插值",
    "外部包|孤儿规则": "孤儿",
}


def concept_terms(query):
    clues = [hint for regex, hint in CLUES.items() if re.search(regex, query, re.I)]
    clues.extend(related_concepts(query))
    plain = query.casefold()
    if len(NUMBER.findall(query)) >= 2 and re.search("转|convert|cast|\\bto", plain):
        clues.extend(["数值转换", "数值类型转换"])
    if re.search("复制|赋值|共享|共用|copy|影响", plain) and "array" in plain:
        clues.append("引用类型")
    if "varray" in plain and re.search("大小|长度|存储|引用|值类型|元素", plain):
        clues.append("值类型")
    generic_types = APPLICATION.findall(query)
    if generic_types and "static" in plain:
        clues.extend(["泛型", "静态成员"])
    if generic_types and re.search("赋值|子类|父类|subtype|assign", plain):
        clues.extend(["泛型", "型变", "子类型关系"])
    if re.search(r"\barray\s*<\s*rune\s*>", plain, re.ASCII) and "string" in plain:
        clues.append("torunearray")
    if re.search(r"\barray\s*<\s*(?:byte|uint8)\s*>", plain, re.ASCII) and "string" in plain:
        clues.extend(["toarray", "fromutf8"])
    if "json" in plain and re.search("类型|比较|相等|kind", plain):
        clues.append("kind")
    if "unicode" in plain or re.search(r"不限|非\s*ascii", plain):
        if re.search("小写|lower", plain):
            clues.append("tolower")
        elif re.search("大写|upper", plain):
            clues.append("toupper")
    if re.search("初始化|构造|构建|创建", query):
        for noun, symbol in (("字符串", "string"), ("数组", "array"), ("字典", "hashmap")):
            if noun in query:
                clues.extend([symbol, "init"])
                break
    if re.search(r"\btype\s+\w+\s*=", query, re.ASCII) and re.search("转换|构造|cast|convert", plain):
        clues.extend(["类型别名", "限制"])
    if "++" in query:
        clues.append("自增")
    return list(dict.fromkeys(clues))
