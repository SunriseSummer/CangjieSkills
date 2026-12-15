package probe_immutable_struct

// doc: language.struct.3-mut-函数.3-8-mut-函数使用限制
// doc: language.struct.3-mut-函数.3-2-解决方案
// error: cannot use mutable function on immutable value
struct Number {
    var value = 0
    mut func increment() { value += 1 }
}

main() {
    let n = Number()
    n.increment()
}
