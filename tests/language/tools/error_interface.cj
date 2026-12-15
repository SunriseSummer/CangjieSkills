package error_interface

// Statically check the Error interface without forcing exhaustion or terminating the process.
public func describe(err: Error): String {
    err.message + err.toString()
}
