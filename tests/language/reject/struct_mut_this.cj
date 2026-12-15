struct Count {
    var total = 0
    mut func next(): Count {
        total++
        this
    }
}
