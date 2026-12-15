package probe_array_views

// doc: language.collections.array.5-切片与分割.5-3-slice-获取切片
// doc: language.collections.array.5-切片与分割.5-4-splitat-在指定位置分割
// doc: language.collections.arraylist.4-元素访问.4-3-范围下标-切片
// doc: std.core.struct.array.slice
// doc: std.core.struct.array.splitat
// doc: std.collection.class.arraylist.operator-indexer
// stdout: 7:0:0:8:1

import std.collection.ArrayList

main() {
    let a = [2, 3, 5]
    a.slice(0, 2)[0] = 7
    let (_, right) = a.splitAt(1)
    right[0] = 8
    let items = ArrayList<Int64>([1, 2, 3])
    let copy = items[0..2]
    copy[0] = 77
    println("${a[0]}:${a.slice(3, 0).size}:${a.slice(0, 0).size}:${a[1]}:${items[0]}")
}
