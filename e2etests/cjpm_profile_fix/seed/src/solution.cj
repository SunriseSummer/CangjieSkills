package cjpm_profile_fix

import std.env.getVariable

public func readMode(): String {
    return getVariable("CJ_SUITE_MODE") ?? "live"
}

main(): Unit {
    println(readMode())
}
