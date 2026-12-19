package configtest

import std.fs.File
import std.time.DateTime
import stdx.crypto.x509.{VerifyOption, X509Certificate}
import stdx.net.tls.{CertificateVerifyMode, TlsClientConfig}

func readCertificate(path: String): X509Certificate {
    X509Certificate.decodeFromPem(String.fromUtf8(File.readFrom(path)))[0]
}

func checkCertificates(paths: Array<String>) {
    let leaf = readCertificate(paths[0])
    let root = readCertificate(paths[1])
    var tls = TlsClientConfig()
    tls.verifyMode = CertificateVerifyMode.CustomCA([root])
    var opt = VerifyOption()
    opt.time = DateTime.ofUTC(year: 2030, month: 6, dayOfMonth: 15)
    opt.roots = [root]
    opt.dnsName = "sync.local.test"
    println(leaf.verify(opt))
    opt.dnsName = "127.0.0.1"
    println(leaf.verify(opt))

    // This fixture has one IP SAN. Verify its bytes and the chain independently.
    let expected: Array<Byte> = [127, 0, 0, 1]
    println(leaf.IPAddresses.size == 1 && leaf.IPAddresses[0] == expected)
    opt.dnsName = ""
    println(leaf.verify(opt))
    opt.roots = [readCertificate(paths[2])]
    println(leaf.verify(opt))
    opt.roots = [root]
    opt.time = DateTime.ofUTC(year: 2050, month: 1, dayOfMonth: 1)
    println(leaf.verify(opt))
}
