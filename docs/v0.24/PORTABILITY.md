> 隐私过滤的备份导出文档，不与原文逐字相同。源构建文件保持不变；原文和导出 SHA-256 记录于备份清单。未包含用户媒体。

# v0.24 可迁移配置与打包状态

## 已实现
- 冻结态直接双击 EXE 默认按执行文件位置解析 ../profiles/Lyria-v0.24-main 或 ../profiles/Lyria-v0.24-ocr-modified。与当前工作目录无关；显式 --storage-dir 优先。
- 源码启动使用不同的 Qt ApplicationName，避免主版与 OCR 修改版互用 AppData。
- 保存模型偏好时，当前自动发现的 shared-runtime/python.exe 不落绝对路径；下次启动重新发现。用户外部环境与模型缓存选择保留。
- 新增 tools/create_portable_launchers.py，生成 UTF-16 相对路径 VBS 无控制台启动器。不复制旧 .lnk 和旧 profiles，生成器拒绝覆盖。
- 新增 tools/build_v024_dual.py，保留旧双版构建的源码指纹、资源、测试、运行时校验门禁；两版构建完成后生成相对启动器。未运行构建。
- 两版版本号为 v0.24，OCR 修改版保留独立 edition。

## 验证
2026-11-18：tests/test_v024_portability.py 的 6 项测试每版均通过（Python 3.14，纯 Python）。覆盖合成包搬家、profile 内容随目录移动、版别隔离、启动器无绝对路径且拒绝覆盖、自动 runtime 不写死、外部配置保留、显式存储目录优先的入口连接检查。
随后用实际构建 Python 3.12.15 重跑上述 6 项及既有配置损坏/未知字段回归，共 7 项每版通过（0.42s / 0.39s）。
这不是 EXE 搬盘或无 D 盘干净 Windows 验收。未运行真实 VBS 启动器、未修改用户 profile、未改变旧交付。

## 可复用依赖（只读验证，禁止更新/卸载）
- Python 3.12.15: <BUILD_ENV>/Scripts/python.exe
- 已实际导入核验 PySide6 6.8.3、pytest 9.2.0、PyInstaller 6.16.0。
- Sudachi bundle: <READING_BUNDLE>
- shared runtime: <DELIVERY>/shared-runtime
上述存在和版本核验不替代最终完整性审核；历史成功报告不能当作 v0.24 验收。

## 后续打包/搬盘步骤
1. 完成两版全部修改和聚焦测试后，在新工作副本建立独立 Git 历史并固定提交，或经审查采用等价显式文件指纹门禁。现有双版工具拒绝无 Git 或脏源码；不能绕过。
2. 仅复制已核验 shared-runtime 到新交付根，不能引用旧交付的相对目录，也不能用可能回写旧包的目录联接。运行时体积大，先检查空间并串行复制。
3. 优先只读复用上列构建 Python，使用 build_v024_dual.py；不要对既有构建环境运行 build_windows_qt.ps1 的 pip install/uninstall。环境不足则另建隔离环境。
4. source/prebuild 审核、完整适用测试、两版顺序 PyInstaller、postbuild 和私有桌面启动检查成功后，生成 VBS；不要预置旧 cache_root 或用户配置。
5. 整包复制至 C 盘带空格/中文的新路径；分别从 VBS 和直接 EXE 启动（不传 --storage-dir），核验 profiles 隔离、shared-runtime 发现、Sudachi 生成、关闭/重开持久性。先用合成工程，不用用户工程。
6. 无 D 盘干净 Windows、完整真实 UI 回归和许可合规仍单独待验。VBS 若被系统策略禁用，可直接双击对应 EXE，自动 profile 解析一样有效。

## 独立 Git 安全门禁补充
构建入口、v0.24 builder 和 freeze 助手均验证：.git 必须是当前源码自己的真实目录，拒绝 .git 指针文件/目录联接/符号链接、外部 common-dir、多 worktree 注册、外部对象 alternates 和 Git 重定向环境。冻结助手先只读列出旧版 ls-files 与待审核新增代码/测试/文档，只有显式 extras JSON 才可执行；无 git add --all。
2026-11-18 新增 6 项纯模拟门禁测试，和原可迁移 6 项合跑每版 12 项通过（实际构建 Python 3.12.15，0.25s / 0.24s）。测试未 init 或 commit 任何仓库。
根目录 build_v024_candidate.ps1 已通过 PowerShell 解析，仅在 -Execute 时工作；必须先由协调任务完成最终代码冻结。其最低空闲门槛 20 GiB，新 runtime 清单净体积约 5.12 GiB，整个流程没有运行时间实测，建议预留 30–90 分钟并允许完整回归超出。C 盘搬家副本空间另计。尚未运行真实构建或搬盘。
