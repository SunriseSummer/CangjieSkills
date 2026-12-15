package language_probes

import std.collection.*

main(args: Array<String>) {
    let values = Array<Int64>(4, {i => i * 2})
    let alias = values
    alias[1] = 5
    check("shared-storage", values[1] == 5 && values.size == 4)
    let empty = Array<Int64>()
    let filled = Array<Int64>(3, repeat: 8)
    check("array-construction", empty.size == 0 && filled[2] == 8 && values[3] == 6)
    check("array-lookup", values.contains(5) && !values.contains(2))
    let list = ArrayList<Int64>(1)
    let initial = list.capacity
    for (i in 0..=initial) { list.add(i) }
    check("growing-storage", list.capacity > initial && list.size == initial + 1 && list[initial] == initial)
    let table = HashMap<String, Int64>([("a", 1), ("a", 3)])
    check("duplicate-key", table.size == 1 && table["a"] == 3)
    var missing = false
    try {
        _ = table["b"]
    } catch (_: NoneValueException) {
        missing = true
    }
    check("missing-key", missing && table.get("b").isNone())
    let first = HashSet<Int64>([1, 2, 2])
    let second = HashSet<Int64>([2, 3])
    let remainder = first - second
    check("set-difference", first.size == 2 && remainder.size == 1 && remainder.contains(1))
    var sum = 0
    for (n in first) { sum += n }
    check("order-independent", sum == 3)
    let span: Range<Int64> = 1..=5:2
    check("closed-range", span.start == 1 && span.end == 5 && span.step == 2)
    let iterator = span.iterator()
    let expected: Array<Int64> = [1, 3, 5]
    var position = 0
    while (let Some(n) <- iterator.next()) {
        if (n != expected[position]) { throw Exception("invalid next() value") }
        position++
    }
    check("iterator-end", position == 3 && iterator.next().isNone())
    var iterations = 0
    for (_ in (args.size + 3)..3) { iterations++ }
    for (_ in (args.size + 3)..=3) { iterations++ }
    check("identical-endpoints", iterations == 1)
}
