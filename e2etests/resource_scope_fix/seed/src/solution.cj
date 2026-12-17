package resource_scope_fix

public func useLease(lease: Lease, work: (Lease) -> Int64): Int64 {
    let result = work(lease)
    lease.close()
    return result
}
