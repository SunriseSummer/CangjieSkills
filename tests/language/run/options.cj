package language_probes

import std.reflect.ClassTypeInfo
import std.sync.AtomicInt64

class BadInput <: Exception {
    init() { super("invalid") }
}

class User {
    public var id = 7
}

struct Price {
    const Price(let cents: Int64) {}
}

const base = 20
const func discounted(p: Price): Int64 { p.cents - base }
const credit = discounted(Price(70))

var globalCount = 0
func nextCounter(): () -> Int64 {
    { =>
        globalCount++
        globalCount
    }
}

func absentOrValue(available: Bool): ?String {
    if (available) { Some("ok") } else { None }
}

func unwrap(x: Option<String>): String {
    if (let Some(value) <- x) { value } else { throw BadInput() }
}

main() {
    check("constant-evaluation", credit == 50)
    let next = nextCounter()
    check("global-state", next() == 1 && next() == 2)
    let missing = absentOrValue(false)
    let present = absentOrValue(true)
    check("destructure", unwrap(present) == "ok" && missing.isNone())
    check("fallback", (missing?.size ?? 0) == 0 && (present?.size ?? 0) == 2)
    let message = try {
        unwrap(missing)
    } catch (e: BadInput | IllegalArgumentException) {
        e.message
    }
    check("typed-handler", message == "invalid")
    let user = User()
    let info = ClassTypeInfo.of(user)
    let field = info.getInstanceVariable("id")
    field.setValue(user, 42)
    check("reflect-write", user.id == 42)
    let rune = Rune(0x4F60u32)
    let n = UInt32(rune)
    check("numeric-conversions", Int64(n) == 20320 && rune == r'你')
    let count = AtomicInt64(0)
    let jobs = Array<Future<Int64>>(4, {_ => spawn { => count.fetchAdd(1) }})
    for (job in jobs) { _ = job.get() }
    check("atomic-update", count.load() == 4)
    let worker = spawn { =>
        while (!Thread.currentThread.hasPendingCancellation) { sleep(Duration.Zero) }
        11
    }
    worker.cancel()
    check("cooperative-stop", worker.get() == 11)
}
