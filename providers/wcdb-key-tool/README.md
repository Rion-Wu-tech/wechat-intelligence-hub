# Windows 接入候选补丁（wcdb-key-tool）

这是用于 Windows 微信 4.x 兼容验证的可选源码补丁，**不是默认获取工具，不随 Skill 安装自动下载或执行，不包含任何二进制或 key**。已有 Reader 配置可读时继续复用，不重新获取。

## 为什么选择 `TANGandXUE/wcdb-key-tool`

- 上游采用 **MIT 许可**（保留在 [LICENSE.upstream](LICENSE.upstream)），纯 Python 标准库实现，**无需第三方加密包、无需编译器、无需 DLL 注入、无需重启或重签名微信**。
- Windows 4.1+ 主路径采用**只读运行时 `com.Tencent.WCDB.Config.Cipher` 扫描**（`OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION)`），逐库校验 SQLCipher 4 Page-1 `HMAC-SHA512`；老版本 4.0.x 自动回退到明文 raw key 内存扫描。
- 固定上游提交：`79f1b5b92e12c66aa281b4a60a3c478b5f547dfa`。

## `windows-safety.patch` 修复与加固内容

1. **修复 64 位 Windows `ctypes` 句柄截断风险**：显式声明 `kernel32.OpenProcess` / `ReadProcessMemory` / `VirtualQueryEx` / `CloseHandle` 的 `argtypes` 与 `restype`（`HANDLE`、`LPCVOID`、`LPVOID`、`c_size_t`），避免 64 位指针/句柄被默认 `c_int` 截断。
2. **有界扫描超时（`--timeout`）**：在 `Config.Cipher` 扫描与回退内存扫描循环中强制检查截止时间，超时立即终止并返回固定标记 `windows_scan_timeout`。
3. **禁止跨账号自动猜目录（`--no-auto-detect`）**：由 `rion_wechat_access.py` 显式传入用户确认过的单一账号 `db_storage`，禁止回退猜测其他账号或静默读取全局缓存。
4. **脱敏静默输出（`--quiet`）**：仅输出固定白名单状态标记（`windows_wechat_not_running`、`windows_process_open_denied`、`windows_config_cipher_matched`、`windows_legacy_scan_matched`、`windows_no_key_matched`、`windows_scan_timeout`、`partial_key_coverage`），不向标准输出打印路径、salt 或密钥。
5. **保留预初始化 Windows ACL**：当接入助手已提前创建空临时文件并锁好 Windows 私有 ACL 时，原地写入以保留 ACL；单独运行时使用临时文件 + 原子替换。

## 固定准备与接入流程（Windows PowerShell）

先审核上游提交与补丁，再在普通用户权限下准备源码（不要运行未固定版本的外部一键脚本）：

```powershell
# 1. 克隆上游仓库到本地审核目录（不直接执行）
git clone --no-checkout https://github.com/TANGandXUE/wcdb-key-tool.git "$env:LOCALAPPDATA\rion-wechat-review\wcdb-upstream"

# 2. 校验固定提交与补丁 SHA-256，生成受控候选脚本
python providers\wcdb-key-tool\prepare_candidate.py `
  --source "$env:LOCALAPPDATA\rion-wechat-review\wcdb-upstream" `
  --out "$env:LOCALAPPDATA\rion-wechat-review\wcdb-candidate"

# 3. 查看生成的脚本 SHA-256（应与 candidate.json 中的 expected_entrypoint_sha256 一致）
Get-FileHash "$env:LOCALAPPDATA\rion-wechat-review\wcdb-candidate\source\wcdb_key_tool_windows.py" -Algorithm SHA256
```

> 注意：在 Windows 上运行 `access.ps1 onboard` 前，确保目标候选脚本所在目录为当前用户私有目录（ACL 仅允许当前用户与 SYSTEM），不要放在共享目录或可被其他用户写入的目录。

确认微信已登录且选定本人唯一账号的 `db_storage` 目录后，按两步授权执行：

```powershell
# 第一步：只读预检（不执行扫描、不写配置）
.\skills\wechat-cli\scripts\access.ps1 plan `
  --provider "$env:LOCALAPPDATA\rion-wechat-review\wcdb-candidate\source\wcdb_key_tool_windows.py" `
  --sha256 beb5f27c36ba3dfad48064ab012e09a015c29ce1cd9f94953b5f899859ff27ca `
  --database-root "C:\Users\<你的用户名>\Documents\xwechat_files\<你的账号>\db_storage"

# 第二步：明确确认只读内存扫描范围与影响后执行获取 + 校验 + 永久写入只读配置
.\skills\wechat-cli\scripts\access.ps1 onboard `
  --provider "$env:LOCALAPPDATA\rion-wechat-review\wcdb-candidate\source\wcdb_key_tool_windows.py" `
  --sha256 beb5f27c36ba3dfad48064ab012e09a015c29ce1cd9f94953b5f899859ff27ca `
  --database-root "C:\Users\<你的用户名>\Documents\xwechat_files\<你的账号>\db_storage" `
  --apply --confirm-reviewed-provider --confirm-side-effects
```

若 `OpenProcess` 返回 `windows_process_open_denied`，说明当前会话无权读取 `Weixin.exe` 进程内存（常见于微信以更高完整性级别运行）；请确认进程归属本人账号后，在必要时由用户本人决定是否使用管理员终端执行，助手本身不会自动提权或绕过 UAC。

若某些更新的微信 4.1.x 版本修改了 `Config.Cipher` 混淆掩码导致返回 `windows_no_key_matched`，请改用已验证的 64 位主口令文件（`wechat-passphrase.json`），直接运行 `access.ps1 onboard --source <wechat-passphrase.json> --database-root <db_storage> --apply` 自动派生并接入。

## 验证状态

- 离线单测已验证：补丁 SHA-256 校验、归档路径越权拦截、补丁应用后脚本哈希锁定、合成内存 `Config.Cipher` 解码与超时边界，以及接入助手 Windows 预检/授权/临时 ACL 写入/原子发布闭环。
- **尚未真机验收**：尚无独立 Windows 10/11 真实微信客户端的端到端首次获取验收记录，因此保持 `candidate_not_default`，不作为自动默认路径。
