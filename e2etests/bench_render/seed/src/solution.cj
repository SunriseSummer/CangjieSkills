package bench_render

public func render(rows: Array<String>, sep: String): String {
    var text = ""
    for (i in 0..rows.size) {
        if (i != 0) {
            text += sep
        }
        text += rows[i]
    }
    return text
}
