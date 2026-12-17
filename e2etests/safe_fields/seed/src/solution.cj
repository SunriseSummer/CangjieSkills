package safe_fields

public class PortError <: Exception {
    public init(message: String) { super(message) }
}

public func parsePort(raw: ?String): ?UInt16 {
    return None
}

public func auditLine(raw: ?String, secret: String): String {
    return secret
}
