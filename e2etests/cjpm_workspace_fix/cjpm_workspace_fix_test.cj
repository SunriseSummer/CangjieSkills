package dispatch

import samples.vectors

@Test
func zeroCharge(): Unit {
    @Assert(charge(0), 0)
}

@Test
func negativeCharge(): Unit {
    @Assert(charge(-2), 0)
}

@Test
func commonCharge(): Unit {
    @Assert(charge(3), 21)
}

@Test
func vectorContract(): Unit {
    for ((n, expected) in vectors()) {
        @Assert(charge(n), expected)
    }
}
