func shared(): () -> Int64 {
    var total = 0
    func next() {
        total++
        total
    }
    next
}
