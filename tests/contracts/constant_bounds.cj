package probe_constant_bounds

// doc: language.collections.array.4-元素访问与修改.4-2-安全访问-get
// doc: std.core.struct.array.get
// error: array index is out of bounds
main() {
    let arr = [10, 20, 30]
    println(arr.get(10))
}
