package cjpm_profile_fix

import std.env.getVariable

@Test
func hostOverridden(): Unit {
    @Assert(readMode(), "offline")
}

@Test
func visibleInProcess(): Unit {
    @Assert(getVariable("CJ_SUITE_MODE") ?? "", "offline")
}

@Test
func stableBetweenReads(): Unit {
    let a = readMode()
    @Assert(a, readMode())
    @Assert(a != "host")
}
