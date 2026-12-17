package bench_render

@Test
func noRows(): Unit {
    @Assert(render([], ","), "")
}

@Test
func singleEmpty(): Unit {
    @Assert(render([""], "::"), "")
}

@Test
func betweenOnly(): Unit {
    @Assert(render(["", "x", ""], "::"), "::x::")
}

@Test
func rawText(): Unit {
    @Assert(render([" 你 ", "🪴", "你"], ""), " 你 🪴你")
}

@Test
func noMutation(): Unit {
    let a = ["a", "a", "b"]
    @Assert(render(a, "#"), "a#a#b")
    @Assert(a[1], "a")
}

@Test
func longBatch(): Unit {
    let a = Array<String>(4096, repeat: "ab")
    @Assert(render(a, "/").size, 12287)
}
