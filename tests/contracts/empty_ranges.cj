package probe_empty_ranges

// doc: language.basic_data_type.10-区间类型-range.10-2-空区间
// doc: language.for.2-range-区间类型.2-3-空区间
// stdout: 0:1:0:1:0:0

func count(r: Range<Int64>) {
    var n = 0
    for (_ in r) { n += 1 }
    n
}

main() {
    let a = count(2..2:1)
    let b = count(2..=2:1)
    let c = count(2..2:-1)
    let d = count(2..=2:-1)
    let e = count(3..=2:1)
    let f = count(2..=3:-1)
    println("${a}:${b}:${c}:${d}:${e}:${f}")
}
