package checkmock

func real(x: Int64): Int64 { x + 1 }

main() {
    let call = @EnsurePreparedToMock { => real(4) }
    println(call())
}
