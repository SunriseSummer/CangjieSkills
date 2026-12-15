package language_probes

func check(name: String, condition: Bool) {
    if (!condition) {
        throw Exception("Failed rule: " + name)
    }
    println(name)
}
