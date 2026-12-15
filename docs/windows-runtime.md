# Windows 上的 stdx TLS 运行库加载诊断

在 Windows x64、仓颉 1.0.6（cjnative）和动态链接的 stdx 1.0.6.1 上，两个独立的 HTTPS 回环程序均能编译，但运行时出现以下异常。

~~~text
TlsException: Can not load openssl library or function SSL_CTX_new.
~~~

## 检查和复现

1. 在工程根目录运行以下 PowerShell 命令，列出候选 DLL 的路径及文件版本。检查同名库是否来自不同安装目录，目标目录内两项是否同属一套兼容的 x64 运行库。

   ~~~powershell
   foreach ($name in 'libssl-3-x64.dll', 'libcrypto-3-x64.dll') {
       where.exe $name | ForEach-Object {
           Get-Item -LiteralPath $_ | Select-Object FullName, @{Name='Version'; Expression={$_.VersionInfo.FileVersion}}
       }
   }
   ~~~

2. 在默认环境下启动新进程执行 HTTPS 回环请求，记录标准输出、标准错误和请求结果。实测出现异常时，cjpm run 仍可能返回 0 并显示 finished。
3. 在临时 shell 内将已核实的 OpenSSL bin 目录前置，再启动新进程重试。可用 PowerShell 的 `$env:PATH = "$bin;$env:PATH"`，其中 `$bin` 为已确认的目录。关闭临时 shell 后，再在原环境下复测。若两个目录已在 PATH 中，可仅交换这两项，保持路径总长度不变。

## 实测结果

原环境中，libssl 的首个候选版本为 3.6.1，libcrypto 的首个候选版本为 3.5.9。只交换两个目录的顺序，使同一安装中的 3.6.1 库优先，两份程序均完成 HTTPS 回环请求。恢复原顺序后，两份程序再次出现相同异常。整个换序过程中未改变源码、证书和 PATH 长度。

在原环境中，分别为 `cjpm test` 和 `cjpm run` 配置以下项目级环境变量，也能使两个程序正常运行。请在 `cjpm.toml` 中将占位文本替换为本机已核实的目录，并合并已有配置项。双引号内的路径分隔符 `\` 要写成 `\\`。

~~~toml
[profile.test.env]
PATH = { value = "<OpenSSL bin 目录>", splice-type = "prepend" }

[profile.run.env]
PATH = { value = "<OpenSSL bin 目录>", splice-type = "prepend" }
~~~

## 适用边界

where.exe 只显示搜索候选，无法证明进程实际加载的 DLL。上述结果针对本次版本组合。若换序无效，应继续检查库是否存在、架构与版本兼容性、程序目录内的同名库及其依赖。cjpm 的 profile 只作用于相应命令，直接启动可执行文件时需另行检查进程环境。
