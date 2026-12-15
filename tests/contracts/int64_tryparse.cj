package probe_int64_tryparse

// doc: std.convert.interface.parsable.tryparse.tryparse-b40e54cdae
// doc: std.convert.interface.radixconvertible.tryparse
// stdout: Some(26)|None|None|Some(42)|Some(31)|Some(31)|None

import std.convert.*

main() {
    let literal = Int64.tryParse("0x1a")
    let decimal = Int64.tryParse("0x1a", radix: 10)
    let plus = Int64.tryParse("+42")
    let plusDecimal = Int64.tryParse("+42", radix: 10)
    let grouped = Int64.tryParse("3_1")
    let groupedDecimal = Int64.tryParse("3_1", radix: 10)
    let overflow = Int64.tryParse("9223372036854775808")
    println("${literal}|${decimal}|${plus}|${plusDecimal}|${grouped}|${groupedDecimal}|${overflow}")
}
