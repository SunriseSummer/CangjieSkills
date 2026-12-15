package language_probes

const 倍数 = 2
func scaled(x: Int64): Int64 { 倍数 * x }

main() {
    let `while` = scaled(4)
    let _原值 = `while`
    check("escaped-keyword", _原值 == 8)
    let inner = if (_原值 > 0) {
        let _原值 = 3
        scaled(_原值)
    } else {
        0
    }
    check("shadowing", inner == 6 && _原值 == 8)
    var count = 0
    let done: Unit = while (count < 3) { count++ }
    do { count-- } while (count > 3)
    check("loop-entry", count == 2 && done == ())
    var total = 0
    for ((n, value) in [(0, 10), (1, 20), (2, 30), (3, 40), (4, 50)] where n > 0) {
        if (n == 2) { continue }
        if (n == 4) { break }
        total += value
    }
    check("filtered-pairs", total == 60)
    let result: Int64 = match (total) {
        case 60 => 1
        case _ => 2
    }
    check("first-match", result == 1)
    var left = 1
    var right = 2
    (left, right) = (right, left)
    check("parallel-assignment", left == 2 && right == 1)
    let quantity = scaled(0b0000_1100)
    let signed: Int64 = quantity
    let maximum: UInt8 = 255u8
    check("integer-radix", 0b0001_1000 == signed && signed == 0o30 && signed == 0x18 && maximum == UInt8.Max)
    let newline: UInt8 = b'\n'
    check("ascii-escapes", newline == 10 && b'\u{78}' == b'x')
    let negative = -7
    check("integer-division", negative / 3 == -2 && negative % 3 == -1)
    check("precedence", 2 + 3 * 4 == 14 && (2 + 3) * 4 == 20)
    var bits: UInt8 = 0x0Fu8
    bits <<= 2
    bits ^= 0x03u8
    check("binary", bits == 63 && (bits & 1) != 0 && !bits == 0xC0u8)
    var mask = true
    mask &&= signed >= 24
    mask ||= signed < 0
    var sideEffects = 0
    func tick(): Bool {
        sideEffects++
        true
    }
    let branch = mask || tick()
    check("short-circuit", branch && sideEffects == 0 && !(signed > 24))
    let half: Float16 = 1.5f16
    let single: Float32 = 2.0f32
    var wide: Float64 = 0x1p2
    wide += Float64(half) * Float64(single)
    check("floating-point", wide == 7.0f64 && wide == 7e0)
    let character: Rune = r'你'
    check("code-point", character == r'\u{4f60}' && r"\n" == r'\u{a}')
    let raw = #"\n"#
    let multiline = """
仓
颉"""
    check("string-literals", raw == "\\n" && multiline == "仓\n颉")
    let byte: Byte = "A"
    let rune: Rune = "仓"
    check("literal-coercion", byte == b'A' && rune == r'仓')
    let text = "${rune}颉${left + right}"
    check("interpolation", text == "仓颉" + "3" && "a" < "b")
    check("utf8-width", text.size == 7 && text.toRuneArray().size == 3)
    check("basic-stringification", true.toString() == "true" && quantity.toString() == "24")
    var pair: (name: String, price: Int64) = ("tea", 4)
    let before = pair
    pair = ("tea", 6)
    check("tuple-equality", before == ("tea", 4) && pair[1] == 6 && before != pair)
}
