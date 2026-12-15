package probe_arraylist

// doc: std.collection.class.arraylist.add
// doc: std.collection.class.arraylist.remove
// doc: std.collection.class.arraylist.reverse
// doc: std.collection.class.arraylist.get
// stdout: 2:3:1:0
import std.collection.ArrayList

main() {
    let xs = ArrayList<Int64>()
    xs.add(3)
    xs.add(1, at: 0)
    xs.add(all: [2], at: 1)
    xs.reverse()
    let removed = xs.remove(at: 1)
    let missing = xs.get(2) ?? 0
    println("${removed}:${xs[0]}:${xs[1]}:${missing}")
}
