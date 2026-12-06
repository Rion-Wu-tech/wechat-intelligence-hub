# WeChat Intelligence Hub

微信个人情报库：把本地微信聊天变成可检索、可核查、可行动的个人情报——涵盖联系人历史、群聊主题、待回复、承诺追踪、商机信号、复联线索，以及任意指定时间范围的 Markdown + 交互式 HTML 报告。

这不是 Prompt 大礼包，而是一个独立的微信旗舰项目，包含 clean-room 只读数据核心、确定性本地分析引擎、可执行入口、完整测试与全虚构样例。

- **兼容所有主流本地 Agent**：只要具备本机文件与终端执行能力即可使用，包括 **Claude Code、Codex、Cursor、Antigravity、WorkBuddy、Qoder、OpenClaw** 等（仅网页聊天、无法访问本机文件与终端的云端对话无法直读本机微信）。底层遵循标准 Skill 结构与独立本地 CLI，多个 Agent 可共用同一套本机引擎与只读配置。
- **当前版本与核心边界**：`v0.9.2-preview.2`。Reader 核心严格只读，**不获取密钥、不重签名、不注入、不 Hook、不代发消息**；完整数据库读取需要本人授权的本地数据库与访问材料，可选接入助手有独立的审核、确认与平台边界。

## 效果预览

完整日报默认同时产出 **Markdown 版**（方便复制、归档和交给 AI 加工）与 **旗舰交互式 HTML 版**（支持全局搜索、话题/重点群聊/全部群聊切换、明暗主题、三套排版风格与分区下载）。

以下截图全部使用全虚构示例数据生成，人名、群名、品牌与金额均不对应真实对象：

![综合行动报告](docs/images/report-overview.png)

| 群聊日报 · 话题 | 群聊日报 · 全部群聊筛选 |
|---|---|
| ![话题日报](docs/images/report-group-topics.png) | ![群聊筛选](docs/images/report-group-selector.png) |
| **重点联系人** | **手机端** |
| ![重点联系人](docs/images/report-contacts.png) | <img src="docs/images/report-mobile.png" alt="手机端综合行动报告" width="280"> |

示例素材在 [samples/demo-report](projects/wechat-intelligence-hub/samples/demo-report)，无需微信数据即可本地试跑：

```bash
bash projects/wechat-intelligence-hub/scripts/run_demo.sh
```

## 当前平台与能力状态

| 能力 | macOS | Windows | 纯网页对话 |
|---|---|---|---|
| **复用已有授权材料**（`all_keys.json`、schema-2、`salt_keys`、微信 4.1+ 64 位主口令 `wechat-passphrase.json`） | ✅ 支持（含本地 PBKDF2 派生与 HMAC 验签，原始主口令不落盘） | ✅ 支持（原生 CI Python 3.11/3.12 全绿，[执行记录](https://github.com/Rion-Wu-tech/wechat-intelligence-hub/actions/runs/47151322561)） | ❌ 无本机访问能力 |
| **首次取 Key 候选路线**（默认关闭，不捆绑可执行文件，需审核哈希与双确认） | 🧪 可选候选 [providers/wxkey/](providers/wxkey/README.md)（可能重启微信并重签名副本；新机尚未完成试点） | 🧪 可选候选 [providers/wcdb-key-tool/](providers/wcdb-key-tool/README.md)（只读内存扫描、不重启微信、不自动提权；CI 合成全绿，真机待试点） | ❌ |
| **实时只读查询、检索、Markdown/HTML 日报** | ✅ 已在维护者本机实读验证 | ✅ 原生一键安装 `scripts/install.ps1` + PowerShell 入口 `access.ps1` / `reader.ps1` / `hub.ps1`（CI 全绿） | ❌ |
| **通知预览降级模式**（仅入站预览，非完整历史） | ✅ 支持 | ❌ | ❌ |
| **媒体附件（图片/语音/视频）** | ⚠️ 仅定位本地路径，不自动解密 `.dat` 或转写内容 | ⚠️ 仅定位本地路径 | ❌ |
| **回复草稿填入输入框**（默认关闭，需逐条确认，不代发） | 🧪 实验性（见 [reply-draft 边界](skills/wechat-intelligence-hub/references/reply-staging.md)） | ❌ 暂未支持 | ❌ |

> 完整历史仅覆盖已同步到本机且当前可读的数据；候选取 key 路线在通过[真实首次接入验收](docs/first-access-pilot.md)前统一保持 `candidate_not_default`，不承诺所有微信版本开箱一键必通。

## 目录

- [一个产品，两个 Skill](#一个产品两个-skill)
- [安装](#安装)
  - [直接让 Codex 安装和配置](#直接让-codex-安装和配置)
  - [手动安装入口](#手动安装入口)
- [在 Codex 中怎么使用](#在-codex-中怎么使用)
  - [完整日报同时输出 Markdown 和 HTML](#完整日报同时输出-markdown-和-html)
- [隐私与安全](#隐私与安全)
- [付费社群](#付费社群ai-实践与商业化-club)
- [AI 指导、企业培训、定制与商务合作](#ai-指导企业培训定制与商务合作单独收费)
- [支持这个项目](#支持这个项目--support-the-project)
- [License](#license)

## 一个产品，两个 Skill

| Skill / Project | 作用 | 状态 |
|---|---|---|
| `wechat-cli` | Rion 自有的只读 Reader 入口；对齐 29 项只读工具，支持 `all_keys.json`、schema-2 `salt_keys`、微信 4.1+ 顶层 64 位主口令（`wechat-passphrase.json`）本地派生与 WCDB Zstandard 压缩消息 | 依赖层 / Preview |
| `wechat-intelligence-hub` | 把微信记录转成日报、待回复、承诺、商机和复联线索 | 用户入口 / Flagship |

代码按四层拆分便于测试与维护，用户只需一次安装：

- `projects/rion-wechat-reader/`：Rion 自有的 clean-room 只读 Reader 核心与可选接入助手（见 [Reader 说明](projects/rion-wechat-reader/README.md)）。
- `skills/wechat-cli/`：Reader 的统一 Agent Skill 入口（含 macOS/Linux `.sh` 与 Windows `.ps1` 脚本），默认仅调用自有 Reader；仅当显式设置 `RION_WECHAT_CLI_BIN` 时切换兼容后端。
- `skills/wechat-intelligence-hub/`：情报分析 Agent 入口与判断规则。
- `projects/wechat-intelligence-hub/`：确定性本地引擎、虚构样例与测试。

Rion 的通用 Skill 合集 `rionwu-skills` 只负责收录、发现和链接本项目，不复制微信读取器源码或 Git 历史。

## 安装

> **最新更新（2026-12-04）：** Reader 原生支持微信 4.1+ 顶层 64 位十六进制主口令（如 `~/.wcdb-key-tool/wechat-passphrase.json`）与 `_db_dir` 字段，自动按各库 salt 做 SQLCipher 4 `PBKDF2-HMAC-SHA512` 派生并验签（仅保存派生 `salt_keys`，不落盘原始主口令）；新增 MIT 许可的 Windows 只读获取候选 [providers/wcdb-key-tool/](providers/wcdb-key-tool/README.md) 与原生 PowerShell 入口 `access.ps1` / `reader.ps1`，Windows 原生 CI 已全绿通过（[查看运行记录](https://github.com/Rion-Wu-tech/wechat-intelligence-hub/actions/runs/47151322561)）。

<details>
<summary>查看历史更新记录（2026-09 ~ 2026-10）</summary>

- **2026-10-05 接入与草稿更新**：修复等价 key 写法误判冲突、混合映射丢失和部分路径匹配问题；新增默认关闭的“确认后填入当前微信输入框”实验模块（需手动发送）。详见[范围与验证记录](docs/access-and-drafts-2026-10-05.md)。
- **2026-10-03 可靠性更新**：长周期简报不再漏最新消息，合作前问发票不再误判为待结算，等待中的商机必须带跟进日期，回复草稿不再编造历史报价；HTML 报告新增三套可切换风格与亮暗模式。详见[更新说明](docs/reliability-upgrade-2026-10-03.md)。
- **2026-09-22 接入更新**：增加材料编码（UTF-8 BOM / UTF-16 / UTF-32）兼容、明确错误码、独立解密计数与 `diagnose` 离线诊断；可选 JEV 辅助分流不参与密钥验证。详见[更新与排障提示词](docs/access-upgrade-2026-09-22.md)。
- **2026-09-14 安全与接入升级**：收紧私有权限、独立 `.venv` 隔离 HTML 净化依赖 `nh3` 与接入前置检查。详见[升级说明](docs/upgrade-2026-09-14.md)与[兼容项说明](docs/access-upgrade-2026-09-14.md)。

</details>

### 方式一：直接让本地 Agent 安装与只读配置（推荐）

把下面这段直接发给你正在用的本地 Agent（Claude Code、Codex、Cursor、Antigravity、WorkBuddy、Qoder 等均可）：

```text
请从 https://github.com/Rion-Wu-tech/wechat-intelligence-hub 安装微信CLI和微信个人情报库，帮我检查并配置本机只读数据库读取环境。
先读取仓库说明，检查是否已安装、当前只读配置是否可用；若本机已有配置或已导出的访问材料（如 wechat-passphrase.json / all_keys.json）就直接验证复用，不覆盖我的个人 Profile 和数据。
缺少运行依赖由你安装；如果本机尚未生成数据库访问材料，请运行 access.sh guide --text（Windows 运行 access.ps1 guide --text）把本机自助步骤告诉我，由我在自己的终端完成后再交给你做只读校验。我不会把密码或密钥发进对话。
数据库只读校验通过（doctor 显示 ready）后，告诉我可读范围并协助初始化个人情报库。
```

> **若需在本机终端独立完成首次配置（职责分离，3 步完成）**
> 当 AI 助手不执行密钥准备操作时，直接在**你自己的电脑终端**完成配置即可永久接通，AI 全程仅负责只读检索：
> 1. **查看本机自助向导**：macOS/Linux 运行 `./skills/wechat-cli/scripts/access.sh guide --text`，Windows PowerShell 运行 `.\skills\wechat-cli\scripts\access.ps1 guide --text`。
> 2. **在本机终端完成一次材料准备与只读绑定**：按终端输出的对应文档（Windows 看 [providers/wcdb-key-tool/README.md](providers/wcdb-key-tool/README.md)，macOS 看 [providers/wxkey/README.md](providers/wxkey/README.md)）生成本机材料后，运行 `onboard --source <材料文件> --database-root <db_storage> --apply`（全程密钥与口令只留在你本机私有目录，不经过 AI）。
> 3. **回到 AI 助手直接用**：对 Codex / Claude 说：`我已在本机完成只读数据库配置接入，请先运行 doctor 确认可读，再帮我生成过去 24 小时的微信情报日报。`

升级与排障提示词见[配置与排障提示词](docs/USAGE.md#让codex处理配置与排障)。

### 方式二：手动安装

**1. 克隆仓库**

```bash
git clone https://github.com/Rion-Wu-tech/wechat-intelligence-hub.git
cd wechat-intelligence-hub
```

**2. 安装运行环境与 Skill**

- **macOS / Linux**：

```bash
# 默认安装到 Codex 目录
./scripts/install.sh --with-sqlcipher --with-html

# 如同时安装到多个本地 Agent（支持 codex / claude / cursor / workbuddy / qoder / all）
./scripts/install.sh --with-sqlcipher --with-html --agent codex,claude,cursor
```

不传参数时会同时安装 `wechat-cli`、`wechat-intelligence-hub` 及其本地引擎（`--with-html` 在 Hub 独立 `.venv` 内安装固定版本 HTML 净化库 `nh3`，不污染全局 Python；生成 HTML 另需本机 Pandoc，缺失时仅报错不降级，纯 Markdown 仍可用）。只需独立 CLI 时，可运行 `projects/rion-wechat-reader/install.sh --with-sqlcipher`。

- **Windows（PowerShell，Python 3.10+ x64）**：

```powershell
# 一键安装 Skill、本地引擎、隔离 SQLCipher/Zstandard 及 HTML 净化环境（默认写入 Codex 目录）
.\scripts\install.ps1 -WithSqlcipher -WithHtml

# 如同时安装到多个本地 Agent（支持 codex / claude / cursor / workbuddy / qoder / all）
.\scripts\install.ps1 -WithSqlcipher -WithHtml -Agent codex,claude,cursor

# 自检并查看当前接入状态
.\skills\wechat-cli\scripts\reader.ps1 self-test --require-sqlcipher
.\skills\wechat-cli\scripts\access.ps1 onboard
```

**3. 挂载到不同 AI Agent（共用同一套本地引擎）**

| Agent 客户端 | Skill 目录 / 接入方式 |
|---|---|
| **Codex** | `./scripts/install.sh` / `.\scripts\install.ps1` 默认自动写入 `${CODEX_HOME:-$HOME/.codex}/skills` |
| **Claude Code / Cursor / WorkBuddy / Qoder** | 安装时加 `--agent claude,cursor,workbuddy,qoder`（Windows 加 `-Agent ...`）一键装入对应客户端目录，共用同一套本地引擎 |
| **Antigravity / OpenClaw / 自定义目录** | 使用 `--skill-root <目录>`（Windows 用 `-SkillRoot <目录>`）指向客户端 Skills 目录，或在对话中直接指向本仓库 |

> 已有旧安装升级前，请保留个人 Profile、数据库与 `~/.config/rion-wechat-reader/` 配置；安装器不会覆盖已有目录。

### 接入本地微信与排障

安装后直接对你的 Agent 说：

> 调用 `wechat-cli`（Codex 可用 `$wechat-cli`）帮我接入这台电脑上我自己的微信。已有配置或 key 就复用；没有就帮我按对应平台核验并准备候选工具，说明影响并经我确认后再执行。

- **已有授权材料直接导入**：支持自动检测并提示复用本机三类已知工具产物（`wxkey` 的 `~/.config/wxcli/config.json`、`wechat-cli` 的 `~/.wechat-cli/all_keys.json`、`wcdb-key-tool` 的 `~/.wcdb-key-tool/wechat-passphrase.json`），也可以显式运行：
  - macOS / Linux：`access.sh onboard --source <材料文件> --database-root <db_storage> --apply`
  - Windows：`.\skills\wechat-cli\scripts\access.ps1 onboard --source <材料文件> --database-root <db_storage> --apply`
- **尚未取得材料**：按 [五步首次接入工作流](skills/wechat-cli/references/access-onboarding.md) 处理——macOS 参考 [providers/wxkey/README.md](providers/wxkey/README.md)，Windows 参考 [providers/wcdb-key-tool/README.md](providers/wcdb-key-tool/README.md) 与 [Windows 分阶段指引](skills/wechat-cli/references/windows-access.md)。
- **接入卡住或需提交 Issue 反馈**：先运行脱敏诊断命令，检查确认不含隐私后再分享：
  - macOS / Linux：`access.sh diagnose --support-summary`
  - Windows：`.\skills\wechat-cli\scripts\access.ps1 diagnose --support-summary`
  - 详细排障表见 [接入排障表](skills/wechat-cli/references/access-troubleshooting.md) 与 [常见卡点处理](docs/access-support.md)。请勿向维护者、社群或 Issue 发送密钥、密码、原始日志或聊天数据库。

### 个性化初始化（推荐）

接通数据库后做一次个性化初始化，把你的业务背景、本月重点与微信关系标签变成日报排序依据：

```text
调用微信个人情报库（wechat-intelligence-hub）帮我初始化。先查找我现有的个人说明和当前计划；如果没有，给我准备清单，再只读检查现有微信标签并建议如何分类。
```

或通过命令行手动初始化：

```bash
cd projects/wechat-intelligence-hub
python3 wechat_intelligence_hub.py profile-init \
  --owner-alias "你的微信昵称" \
  --personal-doc "/path/to/个人说明.md" \
  --plan-doc "/path/to/本月计划.md" \
  --priority-label "你的重点联系人标签"
```

微信标签可按自己的工作流建立 2–5 类（如客户、同行、渠道、供应商、品牌方等）；可用 `profile-init --inspect-wechat-labels` 只读查看现有标签。未初始化前系统也可运行通用报告，精确关键词搜索始终覆盖全部聊天，不受标签限制。

## 在各类本地 Agent 中怎么使用

完成初始化后，在 **Claude Code、Codex、Cursor、Antigravity、WorkBuddy、Qoder、OpenClaw** 等任意主流本地 Agent 中直接用自然语言调用即可（Codex 中也可加 `$wechat-intelligence-hub` 显式点名）：

```text
用微信个人情报库生成过去 24 小时的完整微信情报日报，分析群聊、重点联系人、待回复事项和商业机会。

用微信个人情报库总结我和「联系人名字」最近聊到哪里，还有什么承诺没有完成。

用微信个人情报库搜索过去 7 天所有微信聊天里关于「AI 培训」的讨论。

用微信个人情报库查找 8 月 1 日至今所有与「某个产品」有关的信息，合并同一件事的上下文并总结进展。

用微信个人情报库总结微信标签「品牌方」里最近一个月值得跟进的人和事情。

用微信个人情报库查看今天最需要我处理的 10 件事。

用微信个人情报库根据最新聊天上下文，帮我给「联系人名字」写一条符合我语气的回复草稿。
```

- **任意时间范围与双格式交付**：24/48 小时只是常用窗口，可自由指定一周、一个月或任意起止日期。多会话复合报告默认生成 `wechat_daily_full.md`、`wechat-report/` 与 `wechat_daily_report.html`；单个对象查询与回复草稿默认直接在 Agent 对话中回答（需要落盘双版本时说明“同时输出 Markdown 和 HTML”即可）。
- **外部标准归档导入与明文附件离线 OCR**：若暂不直连微信本地数据库，或需把本地明文合同/报价表（PDF/DOCX/XLSX/PPTX/TXT/CSV）及已保存的标准截图（PNG/JPG/WEBP/HEIC）纳入日报，可使用：
  - `hub.sh import-export <归档JSON/JSONL/CSV或目录> --media-root <明文媒体目录> --extract-media`（兼容 WeFlow / chatlog / Moect / ChatLab 导出格式，自动拦截路径穿越并跳过 `.dat`）。
  - `hub.sh media-ingest <明文文档或标准图片目录> --chat "合作方名"`（调用系统原生离线 OCR：macOS Vision / Windows WinRT，零联网，结果统一标注 `[图片OCR｜待核实]` / `[附件提取｜待核实]` 写入缓存，不自动改动已确认商单金额与阶段）。
- 更完整的命令参考、定期增量更新与输出说明见 [`docs/USAGE.md`](docs/USAGE.md)。

## 隐私与安全

- Reader、检索与报告保持只读，不发送消息。可选的 [reply-draft 实验模块](skills/wechat-intelligence-hub/references/reply-staging.md) 仅在用户逐条确认后向当前微信输入框填入纯文本，由用户手动发送；默认关闭、不切换会话、不承诺规避平台风控。
- 真实聊天、联系人、Profile、数据库和输出报告均保存在本地，不得提交到 Git；仓库内所有样例均为全虚构数据。
- 只读设计降低了对微信的操作面，但不能保证零封控风险或保证任意未来版本长期兼容；外部获取工具的风险另行评估。实时读取仅覆盖本机已同步且可读的数据，不包含电脑离线期间未同步的手机消息。
- 安装、数据库实读、媒体路径、媒体内容识别与增量日报属于不同验收阶段；详见 [接入状态与反馈模板](docs/access-support.md) 与 [定期增量更新](docs/USAGE.md#生成完整日报)。
- 任何涉及账号、支付、发布或外部写入的动作，均由使用者最终确认。独立实现、商标与第三方声明见 [`NOTICE.md`](NOTICE.md)。

<details>
<summary>维护者与开发自检（本地调试 / 发版验证）</summary>

开发调试仓库源码时可临时指定引擎目录：

```bash
export WECHAT_HUB_HOME="$PWD/projects/wechat-intelligence-hub"
```

用虚构素材重新渲染旗舰 HTML 报告：

```bash
cd projects/wechat-intelligence-hub
.venv/bin/python wechat_intelligence_hub.py render-bundle samples/demo-report --title "微信情报日报（示例）"
```

发版前运行全量自检：

```bash
./scripts/validate.sh
```

</details>

<a id="社群"></a>

## 付费社群｜Rion AI 实践与商业化 Club

**这是自愿加入的长期付费社群，不是免费的项目用户群。使用本仓库不需要付费入群。**

微信个人情报库只是其中一个项目。群里还会交流 AI 工具与行业应用、自媒体、工作流和商业化，不限于自媒体创作者。

- **知识库**：整理 AI、自媒体与商业化的方法、教程和资料，目前逐步完善。
- **Skill 与工具**：优先在群内同步项目进展和更新，分享安装与使用教程。
- **实践交流**：不定期分享真实项目复盘、工作流和行业应用经验。
- **资源与合作**：分享相关活动、行业资源，有合适的合作时与群友交流。

**微信号：`a668899universe`，添加时请备注「付费社群」。** 具体权益与参与边界见[社群介绍](docs/COMMUNITY.md)；当前价格以 Rion 最新公开招生说明及付款前确认的报价为准，了解后再决定是否加入。

只想使用工具？请先查看[安装说明](#安装)、[使用教程](docs/USAGE.md)与[配置和排障提示词](docs/USAGE.md#让codex处理配置与排障)。可复现的问题可通过 [Issue](https://github.com/Rion-Wu-tech/wechat-intelligence-hub/issues) 反馈，请勿提交聊天记录、数据库或密钥。社群费不是软件购买费，也不会解除技术接入限制或代付第三方服务费用。

<a id="services"></a>

## AI 指导、企业培训、定制与商务合作｜单独收费

除付费社群外，也接受以下服务需求咨询，先确认目标与可行性，再约定范围和报价：

- **一对一 AI 实践指导**：围绕个人的 AI 工具使用、Skill 配置、内容创作或工作流问题，按小时预约；开始前确认本次目标与准备事项。
- **企业／团队 AI 培训（B 端）**：面向企业、团队和具体岗位，结合实际业务需求安排 AI 工具使用与实操训练。可沟通的方向包括办公提效、内容与营销、知识库、智能体和自动化工作流；具体课程按需求评估设计，不代表所有专题均有现成课程。根据参与人数、培训内容、时长及线上／线下形式单独报价。
- **Skill、智能体与自动化工作流定制**：面向个人或企业的具体任务，评估可行性后按项目报价，提前约定交付物、验收标准、排期与维护范围。
- **品牌合作／产品推广**：接受 AI 工具、产品及相关品牌的内容合作咨询，结合实际体验与受众匹配度评估，单独确认内容形式、发布渠道、排期及报价；不承诺曝光量、涨粉或转化结果。

**微信号：`a668899universe`，添加时请按需求备注「AI 指导」「企业培训」「定制」或「商务合作」。** 请简述所在行业、希望解决的问题与预期时间；企业培训可补充参训岗位、人数及线上／线下偏好，品牌合作可补充产品链接、合作目标、预算范围和排期。咨询时请勿发送企业机密、客户敏感信息或账号凭据。

以上服务与社群分别收费，**不要求先加入社群，也不默认包含在社群费用内**；已有明确约定的成员权益不受影响。实施代做、课后陪跑、维护、软件商业授权、第三方服务及线下差旅等是否包含，均在报价前单独确认。不承诺收益或无限支持，公开项目仍可按各自许可证使用，无需购买这些服务。

## 支持这个项目 / Support the Project

如果微信个人情报库帮你少翻了聊天记录、找到了值得跟进的机会，欢迎给项目点个 Star。你的支持会让它持续更新，也让更多人用好自己的聊天信息。

If WeChat Intelligence Hub saves you time reviewing chats or helps you spot an opportunity worth following up, please consider giving the project a Star. Your support helps it keep improving.

[前往 GitHub，点个 Star / Star on GitHub](https://github.com/Rion-Wu-tech/wechat-intelligence-hub)

## License

本项目采用 **GNU Affero General Public License v3.0 only（AGPL-3.0-only）**。你可以学习、运行、修改和用于商业活动；分发修改版本，或通过网络向用户提供修改版本时，必须履行 AGPL 对应源码等义务。

需要闭源集成、专有发行、OEM、白标或不希望承担 AGPL 义务的企业，可申请[单独商业授权](COMMERCIAL-LICENSE.md)。加入 Rion 的付费社群不会自动改变软件许可证；社群提供的是安装适配、工作流配置、案例、持续更新和实践支持。

第三方依赖继续遵循各自许可证，仓库根许可证不会替换依赖项目的授权声明。已经依据 AGPL 获得的公开版本许可不可撤销，但未来版本可以采用不同的发布方式。
