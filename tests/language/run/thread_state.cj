package language_probes

import std.sync.{Mutex, IllegalSynchronizationStateException}

main() {
    let local = ThreadLocal<Int64>()
    local.set(Some(10))
    let current = Thread.currentThread.id
    let child = spawn { =>
        let initiallyEmpty = local.get().isNone()
        local.set(Some(20))
        let own = local.get()
        local.set(None)
        (Thread.currentThread.id, initiallyEmpty, own, local.get().isNone())
    }
    let (id, empty, own, cleared) = child.get()
    check("thread-identity", id == child.thread.id && id != current)
    check("thread-local", empty && own == Some(20) && cleared && local.get() == Some(10))
    let lock = Mutex()
    lock.lock()
    lock.lock()
    lock.unlock()
    let held = spawn { =>
        let acquired = lock.tryLock()
        if (acquired) { lock.unlock() }
        acquired
    }
    check("mutex-still-held", !held.get())
    lock.unlock()
    let free = spawn { =>
        lock.lock()
        lock.unlock()
        true
    }
    check("mutex-released", free.get())
    var rejected = false
    try {
        lock.unlock()
    } catch (_: IllegalSynchronizationStateException) {
        rejected = true
    }
    check("mutex-extra-unlock", rejected)
}
