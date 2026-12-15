package probe_hashmap

// doc: language.collections.hashmap.4-添加与更新.4-1-add-添加单个键值对
// doc: language.collections.hashmap.5-查询.5-1-下标访问
// doc: language.collections.hashmap.5-查询.5-2-安全访问-get
// doc: std.collection.class.hashmap.add
// doc: std.collection.class.hashmap.get
// stdout: -1:8:12:-1:missing
import std.collection.HashMap

main() {
    let map = HashMap<String, Int64>()
    let first = map.add("k", 8) ?? -1
    let old = map.add("k", 12) ?? -1
    let current = map["k"]
    let absent = map.get("none") ?? -1
    let result = try {
        map["none"].toString()
    } catch (_: NoneValueException) {
        "missing"
    }
    println("${first}:${old}:${current}:${absent}:${result}")
}
