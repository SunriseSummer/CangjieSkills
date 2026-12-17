package saturating_meter

@Test
func empty(): Unit {
    @Assert(samples(1, []).size, 0)
}

@Test
func ordinary(): Unit {
    @Assert(samples(5, [2, -3, 0]), [7, 4, 4])
}

@Test
func upperRecovery(): Unit {
    let hi = Int64.Max
    @Assert(samples(hi - 1, [9, -2]), [hi, hi - 2])
}

@Test
func lowerRecovery(): Unit {
    let lo = Int64.Min
    @Assert(samples(lo + 1, [-8, 3]), [lo, lo + 3])
}

@Test
func extremeSteps(): Unit {
    @Assert(samples(0, [Int64.Min, Int64.Max]), [Int64.Min, -1])
}

@Test
func noAliasing(): Unit {
    let data: Array<Int64> = [1, 2]
    let out = samples(0, data)
    out[0] = 9
    @Assert(data[0], 1)
}

@Test
func valueSemantics(): Unit {
    var a = Meter(10)
    let b = a
    a.apply(4)
    @Assert(a.value, 14)
    @Assert(b.value, 10)
}
