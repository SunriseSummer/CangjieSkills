package probe_map_entry_views

// doc: std.collection.class.hashmap.entryview
// doc: std.collection.class.treemap.entryview
// doc: std.collection.interface.map.entryview
// doc: std.collection.interface.mapentryview.prop-key
// doc: std.collection.interface.mapentryview.prop-value
// doc: language.collections.hashmap.5-查询.5-5-entryview-获取条目引用视图
// stdout: none:throws

import std.collection.*

func checkView(store: Map<Int64, Int64>): String {
    var entry = store.entryView(42)
    if (entry.key != 42) { return "wrong key" }
    let absent = try {
        if (entry.value.isSome()) { "present" } else { "none" }
    } catch (_: NoneValueException) {
        "throws"
    }
    entry.value = Some(2)
    if (store.get(42) != Some(2)) { return "not inserted" }

    var existing = store.entryView(42)
    if (existing.value != Some(2)) { return "wrong value" }
    existing.value = None
    if (store.get(42).isSome()) { return "not removed" }
    try {
        println(existing.value)
        return "stale read"
    } catch (_: ConcurrentModificationException) {}
    try {
        existing.value = Some(3)
        return "stale write"
    } catch (_: ConcurrentModificationException) {}
    return absent
}

main() {
    let hashed = checkView(HashMap<Int64, Int64>())
    let ordered = checkView(TreeMap<Int64, Int64>())
    println("${hashed}:${ordered}")
}
