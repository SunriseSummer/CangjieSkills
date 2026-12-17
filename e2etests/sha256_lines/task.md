# 文本行 SHA-256 清单

创建仓颉 1.0.6 可执行项目 `sha256_lines`。程序读取第一个命令行参数指定的 UTF-8 文本文件，逐行使用 `stdx.crypto.digest.SHA256` 计算摘要，输出小写十六进制的 `<摘要>  <原文本>`；空文件输出为空。

要求：

- 先建立 `cjpm.toml`，然后通过当前 Skill 的 `setup_stdx.py` 配置依赖；不得手写或猜测 stdx 二进制路径。
- 摘要计算、十六进制编码、文件/命令行适配分层实现。
- 将已给定且不可修改的 `sha256_lines_test.cj` 逐字节复制到项目 `src/`；它覆盖空行、ASCII、中文、多行顺序及公开 SHA-256 向量，可按需另行补充测试。
- 执行 `cjpm test`，并对临时文本文件实际执行 `cjpm run --run-args '<file>'`。

包 `sha256_lines` 公开 `sha256Hex(text: String): String` 和 `digestTextLines(text: String): Array<String>`。按原始 UTF-8 字节求摘要，十六进制补齐至 64 位。以 LF 或 CRLF 分行，孤立 CR 属于正文。保留行内空白、重复行与中间空行。末尾分隔符只结束当前行，不追加虚构空行。CLI 仅接受一个可读 UTF-8 文件，参数或读取错误返回非零；成功时每条记录一行。固定评测只运行给定测试。
