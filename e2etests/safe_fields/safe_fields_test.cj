package safe_fields

@Test
func absentPort(): Unit {
    @Assert(parsePort(None).isNone())
    @Assert(auditLine(None, "token"), "port=unset secret=[redacted]")
}

@Test
func endsOfRange(): Unit {
    @Assert(parsePort(Some("00001")) ?? 0, 1)
    @Assert(parsePort(Some("65535")) ?? 0, 65535)
}

@Test
func noSyntaxExtensions(): Unit {
    for (v in ["", " 9", "+1", "-1", "9 ", "０１", "1_2", "0x10", "1\n2"]) {
        try {
            let _ = parsePort(Some(v))
            @Fail("input accepted")
        } catch (e: PortError) {
            @Assert(e.message, "invalid port")
        }
    }
}

@Test
func overflowIsRedacted(): Unit {
    for (v in ["0", "65536", "99999999999999999999999"]) {
        @Assert(auditLine(Some(v), "key"), "port=invalid secret=[redacted]")
    }
}

@Test
func normalization(): Unit {
    @Assert(auditLine(Some("00443"), ""), "port=443 secret=[redacted]")
}

@Test
func noLogInjection(): Unit {
    @Assert(auditLine(Some("17\r\nOK"), "a\nb"), "port=invalid secret=[redacted]")
}
