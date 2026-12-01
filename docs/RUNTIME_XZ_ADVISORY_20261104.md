# 候选Windows liblzma安全公告核对 · 2026-11-04

**发布门槛仍未关闭。** 对当前候选liblzma-5.dll的静态机器码核对，发现alone解码路径缺少两项官方修复并保留旧分配失败/复用行为。此结论不是仅由版本字符串推断。存在Tesseract模型加载到受影响API的可见路径，但**尚未证明Lyria能够满足完整漏洞触发条件**，也不能据未证明可利用就宣称DLL安全。

## 确切对象

- 文件191,836字节，SHA-256：`dc9edb9bd83b0371fe68d96cb3e70cd17b7a5aba958326a18f8210cb812432e9`。
- 静态版本5.8.3；字节与原运行包及已核对归档哈希的Tesseract5.5.3.20260724官方安装器载荷相同。官方来源不等于已经修补。
- 检查只针对该Windows候选文件；当前Linux测试继续使用独立Linux运行环境。未执行Windows、加载DLL、运行漏洞样例或替换任何资源。

## 官方依据和机器码结论

[GHSA-5qpq-xqfv-j9pg](https://github.com/tukaani-project/xz/security/advisories/GHSA-5qpq-xqfv-j9pg)于2026-09-09公布，覆盖≤5.8.3，5.8.4修复。问题需要同一解码器重初始化、实际内存分配失败和特定字典状态复用；.xz/raw解码和编码器不属于此公告。

- [fe4d763](https://github.com/tukaani-project/xz/commit/fe4d763d566a38ad61d4c5022520c25578a3a464)在字典重分配前清零保存的大小。实际DLL从RVA0x15464走重分配失败分支，没有该清零；成功分配才在0x154a4写入新大小。
- [e5e63d5](https://github.com/tukaani-project/xz/commit/e5e63d50eac1b4357a5a7a0abd3c5f99a5c47881)在底层过滤器初始化失败后清理状态。实际alone路径在RVA0xafb3错误时直接返回，没有新增清理。
- 根据PE导出的lzma_alone_decoder及函数指针逐级定位，不是仅扫描字符串；原始字节、RVA、文件偏移和反汇编均保留在[证据目录](validation/20261104/runtime-xz-advisory/review.json)。

## 实际调用边界

Lyria的TesseractOCR经pytesseract0.3.13把RGB数组写成临时PNG，每次启动新的OCR子进程；没有把输入视频直接当压缩档案传给liblzma。

然而实际libtesseract的模型加载包含TessdataManager::Init→LoadArchiveFile→libarchive全部过滤器/格式，libarchive又导入lzma_alone_decoder。已核对实际导出函数/调用位置，并使用[官方5.5.3](https://github.com/tesseract-ocr/tesseract/blob/5.5.3/src/ccutil/tessdatamanager.cpp)与[发行方对应标签](https://github.com/UB-Mannheim/tesseract/blob/v5.5.3.20260724/src/ccutil/tessdatamanager.cpp)一致的源码解释。

libarchive的ZIPX/XAR可见调用前先执行lzma_end，.lzma过滤器创建新状态；未找到保留失败coder并满足完整重初始化序列的Lyria路径。libtiff普通导入使用stream decoder，不提供本公告受影响API的调用证据。静态未发现不是对全部间接调用的安全证明。

## 下一步

正式运行时放行前，选定来源、兼容性和许可材料可核实的修复构建（XZ≥5.8.4或可证明的backport），重新审核最终实际字节、导入及补丁，再在获准Windows环境执行OCR与打包回归。不要混入任意新版DLL，也不要只凭依赖图删除组件。

本轮88项静态证据自检通过，含原字节不变、官方源/补丁哈希和关键机器码定位；“证据校验通过”不等于“安全问题解决”。详细[机器结果](validation/20261104/runtime-xz-advisory/validation.json)与[工程结论](validation/20261104/runtime-xz-advisory/review.json)已保留。此次只核对一条公告，不是完整漏洞审计。
