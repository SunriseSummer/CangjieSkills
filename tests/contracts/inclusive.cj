package probe_inclusive

// doc: std.collection.class.treeset.forward
// doc: std.collection.class.treeset.backward
// stdout: 3:5:3:1:5:3
import std.collection.TreeSet

main() {
    let xs = TreeSet<Int64>([1, 3, 5])
    let a = xs.forward(3).next() ?? -1
    let b = xs.forward(3, inclusive: false).next() ?? -1
    let c = xs.backward(3).next() ?? -1
    let d = xs.backward(3, inclusive: false).next() ?? -1
    let e = xs.forward(4, inclusive: false).next() ?? -1
    let f = xs.backward(4, inclusive: false).next() ?? -1
    println("${a}:${b}:${c}:${d}:${e}:${f}")
}
