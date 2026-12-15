package language_probes

import std.collection.HashMap as Dictionary
import std.collection.{HashSet, HashMap}

main() {
    let source = "雪,雪,,雨"
    let copy: String = source.clone()
    check("clone-text", copy == source && copy.size == source.size)
    check("render-text", source.toString() == source)
    let hash: Int64 = source.hashCode()
    check("equal-hash", copy.hashCode() == hash)
    // These bytes encode 雪 (U+96EA). Do not use untrusted bytes with the unchecked constructor.
    let bytes: Array<UInt8> = [0xE9, 0x9B, 0xAA]
    let snow = unsafe { String.fromUtf8Unchecked(bytes) }
    check("unchecked-known-valid", snow == "雪" && snow.size == 3)
    check("ascii-blank", "".isEmpty() && "".isAsciiBlank() && " \t".isAsciiBlank() &&
        "a".isAscii() && !"a".isAsciiBlank() && !snow.isAscii() && !snow.isEmpty())
    let parts = source.lazySplit(",")
    check("empty-field", parts.next() == Some(snow) && parts.next() == Some(snow) &&
        parts.next() == Some("") && parts.next() == Some("雨") && parts.next().isNone())
    let filtered: Iterator<String> = source.lazySplit(",", removeEmpty: true)
    let distinct = HashSet<String>()
    for (value in filtered) { distinct.add(value) }
    check("remove-empty", distinct.size == 2 && distinct.contains(snow) && distinct.contains("雨"))
    let one = source.lazySplit(",", 1)
    check("whole-text", one.next() == Some(source) && one.next().isNone())
    let limited = source.lazySplit(",", 2)
    check("split-limit", limited.next() == Some(snow) && limited.next() == Some("雪,,雨") && limited.next().isNone())
    let counts = Dictionary<String, Int64>()
    counts[snow] = 2
    let original: HashMap<String, Int64> = counts
    check("map-alias", original.size == 1 && original[snow] == 2)
}
