package query_multimap

@Test
func absent(): Unit {
    @Assert(queryValues("https://example.org/", "tag").size, 0)
    @Assert(originalQuery("https://example.org/#fragment"), "")
}

@Test
func orderedDuplicates(): Unit {
    @Assert(queryValues("https://example.org/?k=b&other=x&k=a&k=a", "k"), ["b", "a", "a"])
}

@Test
func exactKey(): Unit {
    @Assert(queryValues("https://example.org/?K=red&k=&k=z", "k"), ["", "z"])
}

@Test
func utf8AndReserved(): Unit {
    @Assert(queryValues("https://example.org/?x=%E4%B8%AD&x=a%26b%3Dc", "x"), ["中", "a&b=c"])
}

@Test
func singleDecode(): Unit {
    @Assert(queryValues("https://example.org/?k=%252F", "k"), ["%2F"])
}

@Test
func escapeSpelling(): Unit {
    @Assert(originalQuery("https://example.org/p?a=%2f&a=%2F#x"), "a=%2f&a=%2F")
}

@Test
func independentResults(): Unit {
    let raw = "https://example.org/?a=1&a=2"
    let values = queryValues(raw, "a")
    values[0] = "x"
    @Assert(queryValues(raw, "a"), ["1", "2"])
}
