package probe_boundary_errors

// doc: std.core.struct.array.repeat
// doc: language.collections.array.6-拼接与重复.6-2-repeat-重复
// doc: std.net.class.ipprefix.tryparse
// doc: std.net.class.ipprefix
// stdout: repeat:range:false:true

import std.net.IPPrefix

func classify(s: String): String {
    try {
        IPPrefix.tryParse(s).isSome().toString()
    } catch (_: IllegalArgumentException) {
        "range"
    }
}

main() {
    var result = "unexpected"
    try {
        [1, 2].repeat(0)
    } catch (_: IllegalArgumentException) {
        result = "repeat"
    }
    let big = classify("192.0.2.0/99")
    let invalid = classify("not-a-network")
    let valid = classify("192.0.2.0/24")
    println("${result}:${big}:${invalid}:${valid}")
}
