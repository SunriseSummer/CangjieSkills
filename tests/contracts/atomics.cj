package probe_atomics

// doc: language.concurrency.4-同步机制.4-1-原子操作
// doc: language.concurrency.2-创建线程.2-1-spawn-关键字
// doc: language.concurrency.6-访问线程.6-1-future-线程句柄
// doc: std.sync.class.atomicint64.fetchadd
// doc: std.sync.class.atomicint64.compareandswap
// doc: std.sync.class.atomicint64.load
// stdout: 3:5:false:true:12
import std.sync.AtomicInt64

main() {
    let counter = AtomicInt64(3)
    let ticket = spawn { counter.fetchAdd(2) }
    let old = ticket.get()
    let now = counter.load()
    let bad = counter.compareAndSwap(3, 10)
    let good = counter.compareAndSwap(5, 12)
    println("${old}:${now}:${bad}:${good}:${counter.load()}")
}
