package cjdb_window_fix

public func windowEnd(offset: Int64, count: Int64, limit: Int64): Int64 {
    return min(offset + count, limit - 1)
}

main(): Unit {
    println(windowEnd(8, 2, 10))
}
