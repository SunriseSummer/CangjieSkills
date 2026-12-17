package zlib_roundtrip

import std.unittest.*
import std.unittest.testmacro.*

private func assertRoundTrip(source: Array<Byte>): Unit {
    @Assert(decompressBytes(compressBytes(source)) == source)
}

@Test
class ZlibRoundTripTests {
    @TestCase
    func emptyData(): Unit {
        assertRoundTrip(Array<Byte>())
    }

    @TestCase
    func shortText(): Unit {
        assertRoundTrip("Cangjie zlib round trip".toArray())
    }

    @TestCase
    func repeatedData(): Unit {
        let source = Array<Byte>(16384, repeat: b'A')
        let compressed = compressBytes(source)
        @Assert(compressed.size < source.size)
        @Assert(decompressBytes(compressed) == source)
    }

    @TestCase
    func everyByteValue(): Unit {
        let source = Array<Byte>(256, {index => UInt8(index)})
        assertRoundTrip(source)
    }
}

@Test
func independentBuffersAndInvalidHeader(): Unit {
    let input: Array<Byte> = [0, 255, 0, 10]
    let packed = compressBytes(input)
    let expected: Array<Byte> = [0, 255, 0, 10]
    @Assert(input, expected)
    let first = decompressBytes(packed)
    first[0] = 42
    @Assert(decompressBytes(packed), input)
    try {
        let _ = decompressBytes([0, 0, 0, 0])
    } catch (_: Exception) {
        return
    }
    @Fail("invalid stream accepted")
}
