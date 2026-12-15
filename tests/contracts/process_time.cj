package probe_process_time

// doc: std.process.class.process.prop-systemtime
// doc: std.process.class.process.prop-usertime
// doc: std.process.class.process.prop-starttime
// doc: std.env.func.getprocessid
// stdout: true:true:true
import std.env.getProcessId
import std.process.findProcess
import std.time.DateTime

func valid(elapsed: Duration) {
    elapsed >= Duration.Zero || elapsed == Duration.Zero - Duration.millisecond
}

main() {
    let pid = getProcessId()
    let proc = findProcess(pid)
    let started: DateTime = proc.startTime
    let user: Duration = proc.userTime
    let system: Duration = proc.systemTime
    println("${valid(user)}:${valid(system)}:${started >= DateTime.UnixEpoch}")
}
