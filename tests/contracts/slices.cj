package probe_slices

// doc: language.collections.array.5-切片与分割.5-1-范围下标切片
// doc: language.collections.array.5-切片与分割.5-3-slice-获取切片
// doc: language.collections.array.4-元素访问与修改.4-2-安全访问-get
// doc: std.core.struct.array.slice
// doc: std.core.struct.array.get
// stdout: 2:3:9:7:-1:-1
func safe(a: Array<Int64>, idx: Int64) { a.get(idx) ?? -1 }

main() {
    let a = [3, 4, 5, 6]
    let part = a[1..3]
    let closed = a[1..=3]
    part[0] = 9
    a.slice(2, 1)[0] = 7
    let before = safe(a, -1)
    let after = safe(a, a.size)
    println("${part.size}:${closed.size}:${a[1]}:${a[2]}:${before}:${after}")
}
