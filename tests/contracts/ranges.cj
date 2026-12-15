package probe_ranges

// doc: language.basic_data_type.10-区间类型-range.10-1-区间字面量
// doc: language.basic_data_type.10-区间类型-range.10-2-空区间
// doc: language.basic_data_type.8-元组类型.8-4-多元赋值
// stdout: 6:4:9
main() {
    var a = 0
    var b = 0
    var c = 0
    for (i in 1..5:2) { a += i }
    for (i in 1..=3) { b += i }
    for (i in 1..1) { c += i }
    for (i in 5..=1:-2) { c += i }
    (a, b) = (b, a)
    println("${a}:${b}:${c}")
}
