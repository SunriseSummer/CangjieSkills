package sample

func twice(value: Int64): Int64 {
    var n = value
    n++
    return n * 2
}

main() {
    println(twice(11))
}
