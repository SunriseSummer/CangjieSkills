package dispatch

import rates.unitRate

public func charge(n: Int64): Int64 {
    return if (n <= 0) { 0 } else { n * unitRate() }
}

main(): Unit {
    println(charge(3))
}
