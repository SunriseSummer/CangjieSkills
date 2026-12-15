package probe_positional

// doc: language.function.2-函数调用.2-3-命名参数调用
// doc: std.collection.class.arraylist.add
// error: missing argument prefix
import std.collection.ArrayList

main() {
    let xs = ArrayList<Int64>()
    xs.add(42, 0)
}
