package configtest

import std.io.ByteBuffer
import stdx.compress.zlib.*
import stdx.encoding.hex.toHexString
import stdx.encoding.json.{JsonArray, JsonInt, JsonString}

func checkEncoding() {
    let item = JsonString("a")
    println(item.toString())
    println(item.getValue())
    println(JsonArray().toString())
    println(JsonArray().add(item).add(JsonInt(2)).toString())
    println(toHexString([0x0au8, 0xffu8]))
    for (format in [DeflateFormat, GzipFormat]) {
        for (payload in [Array<Byte>(), "test".toArray()]) {
            let buffer = ByteBuffer()
            let encoder = CompressOutputStream(buffer, wrap: format)
            try {
                encoder.write(payload)
                encoder.flush()
                println(toHexString(buffer.bytes()))
            } finally {
                encoder.close()
            }
            println(toHexString(buffer.bytes()))
        }
    }
}
