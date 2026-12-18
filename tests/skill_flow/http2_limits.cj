package configtest

import stdx.net.http.{ClientBuilder, ServerBuilder}
import stdx.log.NoopLogger

func checkClient(builder: ClientBuilder): UInt32 {
    let client = builder.build()
    try {
        return client.maxHeaderListSize
    } finally {
        client.close()
    }
}

func checkServer(builder: ServerBuilder): UInt32 {
    let server = builder.addr("127.0.0.1").port(0).build()
    try {
        return server.maxHeaderListSize
    } finally {
        server.close()
    }
}

func checkHeaderLimits() {
    println(checkClient(ClientBuilder()))
    println(checkClient(ClientBuilder().maxHeaderListSize(0)))
    println(checkServer(ServerBuilder()))
    println(checkServer(ServerBuilder().maxHeaderListSize(32768)))
}

func checkLocalLogging() {
    let client = ClientBuilder().logger(NoopLogger()).build()
    try {
        println(client.logger is NoopLogger)
    } finally {
        client.close()
    }
    let server = ServerBuilder().addr("127.0.0.1").port(0).logger(NoopLogger()).build()
    try {
        println(server.logger is NoopLogger)
    } finally {
        server.close()
    }
}
