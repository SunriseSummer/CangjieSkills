package json_config

func capturedError(source: String): String {
    try {
        normalizeConfig(source)
        "no error"
    } catch (error: ConfigError) {
        error.message
    }
}

@Test
func normalConfigurationTest(): Unit {
    @Expect(
        normalizeConfig("{\"name\":\"worker-pool\",\"workers\":8,\"enabled\":true}"),
        "name=worker-pool;workers=8;enabled=true"
    )
}

@Test
func missingFieldTest(): Unit {
    @Expect(
        capturedError("{\"name\":\"worker-pool\",\"enabled\":true}"),
        "missing field 'workers'"
    )
}

@Test
func wrongFieldTypeTest(): Unit {
    @Expect(
        capturedError("{\"name\":\"worker-pool\",\"workers\":\"eight\",\"enabled\":true}"),
        "field 'workers' must be an integer"
    )
}

@Test
func malformedJsonTest(): Unit {
    @Expect(capturedError("{not-json}"), "invalid JSON document")
}

@Test
func ignoresUnknownAndPreservesZero(): Unit {
    @Expect(normalizeConfig("{\"enabled\":false,\"other\":9,\"workers\":0,\"name\":\"\"}"),
        "name=;workers=0;enabled=false")
}

@Test
func checksInFieldOrderAndDistinguishesNull(): Unit {
    @Expect(capturedError("[]"), "invalid JSON document")
    @Expect(capturedError("{}"), "missing field 'name'")
    @Expect(capturedError("{\"name\":null}"), "field 'name' must be a string")
    @Expect(capturedError("{\"name\":\"仓颉\",\"workers\":2}"), "missing field 'enabled'")
    @Expect(capturedError("{\"name\":\"x\",\"workers\":1,\"enabled\":0}"), "field 'enabled' must be a boolean")
    @Expect(capturedError("{\"name\":\"x\",\"workers\":2.5}"), "field 'workers' must be an integer")
}
