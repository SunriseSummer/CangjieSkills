package linkcheck

foreign {
    func scale(value: Int64, factor: UInt8): Int64
}

main() {
    let result = unsafe { scale(-7, 6) }
    println(result)
}
