package probe_float_format

// doc: std.convert.interface.formattable.format.format-5c3701a4c0
// stdout: 12.35|   12.35|invalid

import std.convert.*

main() {
    let value: Float64 = 12.3456
    let plain = value.format(".2")
    let padded = value.format("8.2")
    var result = "unexpected"
    try {
        value.format(".2f")
    } catch (_: IllegalArgumentException) {
        result = "invalid"
    }
    println("${plain}|${padded}|${result}")
}
