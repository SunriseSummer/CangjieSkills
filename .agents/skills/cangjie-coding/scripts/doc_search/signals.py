"""Query planning and evidence scoring. No per-document labels or remote calls."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .constants import QUERY_TERM_ALIASES
from .intent import concept_terms
from .query import folded_term_present, operator_term
from .semantics import concepts as semantic_terms
from .tokenizer import tokens, words

# Vocabulary describes tasks, not result IDs. Aliases participate in recall;
# a hit always displays the real declaration, never an invented alias.
INTENT_GROUPS = (
    ("数组列表 可变数组 动态数组", "arraylist"),
    ("哈希表 散列表 字典 哈希映射", "hashmap"),
    ("哈希集合 去重集合 无序集合", "hashset"),
    ("链表", "linkedlist"),
    ("双端队列", "arraydeque"),
    ("字节数组 二进制 字节流", "byte"),
    ("大整数 高精度整数", "bigint"),
    ("小数位 金额 定点数 精确小数", "decimal"),
    ("拼接 连接字符串 字符串缓冲", "stringbuilder"),
    ("分隔符", "join"),
    ("切分 分割", "split lazysplit"),
    ("惰性 按需 延迟计算", "lazy"),
    ("码点 汉字 字符类型", "rune 码点"),
    ("命名参数 参数名 参数标签", "命名参数"),
    ("异步任务 线程句柄 后台任务 并发任务", "future"),
    ("线程独立 线程局部 线程本地", "threadlocal"),
    ("互斥锁 加锁", "mutex"),
    ("原子操作 原子计数", "atomicint64"),
    ("遍历 迭代", "iterator iterable"),
    ("随机 种子", "random"),
    ("资源管理 关闭资源 自动关闭", "resources"),
    ("序列化 反序列化", "serializable"),
    ("字节序 大端", "bigendian"),
    ("小端", "littleendian"),
    ("正则", "regex"),
    ("环境变量", "getvariable"),
    ("打包 构建项目 包管理 依赖管理", "cjpm"),
    ("断点 调试器", "cjdb"),
    ("告警 静态检查", "cjlint"),
    ("覆盖率", "cjcov"),
    ("单元测试 测试文件", "unittest"),
    ("本地库 互操作 外部函数", "ffi"),
    ("工作目录 当前目录", "workingdirectory"),
    ("重命名 别名", "as"),
    ("子进程 外部命令 外部程序", "process"),
    ("构造器 构造函数 初始化器", "init"),
    ("创建项目 项目初始化 新建项目", "cjpm init"),
    ("接口声明 声明接口", "interface"),
    ("声明变量 申明变量 定义变量", "变量定义"),
    ("空指针 缺失值", "option none"),
    ("声明结构体", "struct"),
    ("异步", "spawn"),
    ("文件读取 读文件", "readfrom"),
    ("文件写入 写文件", "writeto"),
    ("匿名函数", "lambda"),
    ("线程安全字典 并发字典", "concurrenthashmap"),
    ("字符串转整数 数值解析", "parse"),
    ("读取文件", "readfrom"),
    ("写入文件", "writeto"),
    ("条件匹配 模式匹配", "match"),
    ("父类", "继承"),
    ("模式守卫 条件守卫", "where"),
    ("改变自身 修改自身 可变成员", "mut"),
    ("区间 步长", "range"),
    ("可选类型 空值 可空", "option"),
    ("非阻塞 立即返回", "tryget"),
    ("扩展名 后缀名", "extensionname"),
    ("大小写 大写", "upper"),
    ("转小写 小写", "lower"),
    ("反转 倒序 翻转", "reverse"),
    ("排序", "sort"),
    ("写入", "write"),
    ("读取", "read"),
    ("追加 插入", "add"),
    ("删除 移除", "remove"),
    ("条件删除 按条件删除 过滤删除", "removeif"),
    ("过滤", "filter"),
    ("初始化", "init"),
    ("重载", "重载"),
    ("类成员 类方法", "class"),
    ("十进制", "parse"),
    ("列表", "arraylist"),
    ("独立线程", "threadlocal"),
    ("任务", "future"),
    ("函数退出", "finally"),
    ("装饰器 元数据", "注解"),
    ("注释屏蔽 忽略警告", "cjlint"),
    ("获取长度 长度 大小", "size"),
    ("序号 下标 索引", "index"),
    ("格式化输出 补零 对齐", "formattable"),
)
EXPANSIONS = {key: value.split() for keys, value in INTENT_GROUPS for key in keys.split()}
STOP = set(
    """
the a an is how why i what which when in into under and or with without by to on of
using this have use does will can do would you please my own show work cangjie 仓颉 语言 怎么 如何
怎样 什么 一个 可以 不能 是否 哪些 能否 应该 为什么 自己 现在 知道 需要 有没有
情况 这里 这个 那个 时候 能够 还是 才能 如果 想要 我想 希望 所有 一下 已经
两个 哪个 对应 列出 其中 时候 给我 时候 一种 实际 什么 看到 同时 哪里 进行 方法
""".split()
)
GENERIC = set(
    """
类型 参数 方法 成员 函数 程序 语言 代码 使用 返回 获取 处理 定义 变量 文件 运行 项目
作用 场景 应用 修改 影响 实现 保存 一样 规则 选项 方式 配置 工具 数据 相关 数值
分别 适合 控制 时间 推荐 附近 解释 什么 共同 提供 设置 多少 语法 对应 文件 关于 year standard find
使用方法 发生 生时 看起 起来 发现 感觉 看到 结果
string sort find read write array get int int64 bool class function method file code
""".split()
)


def fts_expression(pieces: list[str]) -> str:
    # Operators, wildcards and punctuation from the caller cannot become FTS
    # syntax. Keep work bounded even when an agent pastes an entire compiler log.
    return " OR ".join('"' + x.replace('"', '""') + '"' for x in pieces[:80] if x)


@dataclass
class Plan:
    primary: list[str]
    hints: list[str]
    question: bool
    concepts: tuple[str, ...] = ()

    @classmethod
    def build(cls, query: str, terms: list[str], hybrid: bool) -> Plan:
        raw = list(dict.fromkeys(tokens(query, split_symbols=False)))
        if not hybrid:
            return cls(raw, [], False)
        pieces = words(query)
        question = any(
            not x.isascii()
            and (
                len(x) > 4
                or any(word in x for word in ("怎么", "如何", "怎样", "为何", "为什么", "能否", "是否"))
            )
            for x in pieces
        )
        concepts = concept_terms(query)
        question = question or (
            sum(len(x) for x in terms if not x.isascii()) >= 6
            or bool(
                re.match(
                    r"^(how|what|when|why|can|does|is|which|show|where|could|should)\b", query, re.I
                )
            )
            or len(terms) >= 4
            and query.rstrip().endswith("?")
            or (
                len(terms) >= 5
                and query.isascii()
                and bool(semantic_terms(query))
                and re.search(r"\b(?:a|the|with|to|all|how|me|using|my|of|in)\b", query, re.I)
                is not None
            )
            or bool(concepts)
            and (
                len(terms) >= 5
                or any(not x.isascii() for x in pieces)
                or query.isascii()
                and any(not x.isascii() for x in concepts)
            )
        )
        # Short keyword lists headed by a declaration are subject lookups.
        # Translating their trailing terms must not discard the subject index.
        if (
            2 <= len(terms) <= 4
            and query.isascii()
            and not query.rstrip().endswith("?")
            and terms[0] in {"enum", "class", "struct", "interface", "extend", "func", "macro"}
            and all(t.isalpha() for t in query.split())
        ):
            question = False
        if question:
            # Avoid cross-boundary bigrams such as 用线 in “如何使用线程”.
            clean = re.sub(r"怎么|如何|仓颉|使用|怎样|一个|是否|什么|为什么|可以", " ", query)
            primary = list(
                dict.fromkeys(
                    x for x in tokens(clean, split_symbols=False) if len(x) >= 2 and x not in STOP
                )
            )
        else:
            primary = list(
                dict.fromkeys(x for term in terms for x in tokens(term, split_symbols=False))
            )
        if operator := operator_term(query):
            primary = list(dict.fromkeys([*tokens(operator), *primary]))
        hints = []
        for term in primary:
            for alias in QUERY_TERM_ALIASES.get(term, ()):
                hints.extend(tokens(alias, split_symbols=False))
        for key, aliases in EXPANSIONS.items():
            if key in query:
                hints.extend(tokens(" ".join(aliases), split_symbols=False))
        if (
            "线程" in query
            and len(primary) <= 3
            and not any(x in query for x in ("安全", "锁", "局部"))
        ):
            hints.append("spawn")
        if "循环" in query and "for" not in primary:
            hints.append("for")
        if "项目" in query and any(word in query for word in ("新建", "创建", "初始化")):
            hints.extend(["cjpm", "init"])
        if ".." in query:
            hints.extend(["range", "区间", "字面"])
        if "集合" in query and any(x in query for x in ("无序", "顺序", "相同", "同样", "相等")):
            hints.extend(["hashset", "相等"])
        if "线程" in query and any(x in query for x in ("每个", "共享", "独立", "各自")):
            hints.append("threadlocal")
        if "删除" in query and "条件" in query:
            hints.append("removeif")
        if "分隔符" in query and "字符串" in query:
            hints.extend(["join", "split"])
        return cls(primary or raw, list(dict.fromkeys(hints)), question, tuple(concepts))

    def expression(self) -> str:
        return fts_expression(
            list(dict.fromkeys(self.primary + self.hints + list(tokens(" ".join(self.concepts)))))
        )

    def sufficient(self, matched: set[str], length: int) -> bool:
        """Reject long questions supported only by isolated generic words."""
        if length < 5:
            return bool(matched)
        concrete = {
            term
            for term in matched - STOP - GENERIC
            if not re.search("[的这我你他它为要了会]", term)
            and not term.startswith(("少", "个", "用", "给", "按"))
        }
        return len(concrete) >= 2 and len(matched) >= max(2, min(4, length // 6))


def field_evidence(terms: list[str], fields: dict[str, str]) -> list[str]:
    value = []
    for term in terms:
        for key in ("title", "id", "signature", "summary", "content"):
            if folded_term_present(fields.get(key, ""), term):
                value.append(f"{key}={term}")
                break
    return value
