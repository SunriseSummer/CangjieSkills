package probe_array_copy

// doc: std.core.struct.array.copyto
// doc: std.core.struct.array.clone
// doc: std.core.struct.array.slice
// stdout: 9:3:2:3:bounds:bounds:negative

func copyResult(src: Int64, dst: Int64, count: Int64): String {
    try {
        [1, 2].copyTo([0, 0], src, dst, count)
        return "ok"
    } catch (_: IndexOutOfBoundsException) {
        return "bounds"
    } catch (_: IllegalArgumentException) {
        return "negative"
    }
}

main() {
    let src = [1, 2, 3]
    let dest = [0, 0, 0, 0]
    src.copyTo(dest, 1, 2, 2)
    src.copyTo(dest, src.size, dest.size, 0)
    let empty = Array<Int64>()
    empty.copyTo(empty, 0, 0, 0)
    let copy = src.clone(1..3)
    src.slice(1, 2)[1] = 9
    let pastSource = copyResult(1, 0, 2)
    let pastDest = copyResult(0, 1, 2)
    let negative = copyResult(0, 0, -1)
    println("${src[2]}:${copy[1]}:${dest[2]}:${dest[3]}:${pastSource}:${pastDest}:${negative}")
}
