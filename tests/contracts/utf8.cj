package probe_utf8

// doc: language.string.3-属性
// doc: language.string.13-转换.13-1-转为字节数组
// doc: language.string.13-转换.13-2-转为-rune-数组
// doc: language.string.14-下标访问与切片.14-1-按字节索引
// doc: language.string.4-静态方法.4-2-fromutf8-从-utf-8-字节数组构造
// doc: std.core.struct.string.torunearray
// doc: std.core.struct.string.fromutf8
// stdout: 8:3:228:true
main() {
    let s = "A仓😀"
    let bytes = s.toArray()
    let decoded = String.fromUtf8(bytes)
    println("${s.size}:${s.toRuneArray().size}:${s[1]}:${decoded == s}")
}
