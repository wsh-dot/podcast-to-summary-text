# 播客视频转时间线摘要 Skill

该仓库发布的是 `mimo-token-plan-asr-llm-pipeline` skill。

**[四视图阅读器 · 直接读姚舜宇访谈](https://wsh-dot.github.io/podcast-to-summary-text/#interview)** · [图文速览首页](https://wsh-dot.github.io/podcast-to-summary-text/) · [独立精编版](https://wsh-dot.github.io/podcast-to-summary-text/yao-shunyu-interview.html) · [复现精编示例](#深度访谈精编) · [English](README.en.md)

同一份 HTML 里可以切换**首页、章节精读、深度访谈精编、知识探索**。试读[“千分之一”的提问与澄清](https://wsh-dot.github.io/podcast-to-summary-text/#turn-55)，点击时间段查看解读，再点「看本段访谈」返回。按 `/` 搜索观点、解读、问答和笔记。在首页点「收藏」可查看两套目录里的收藏。笔记按章保存在当前浏览器，可一起导出为 Markdown。

**[跨设备同步与离线备份](https://wsh-dot.github.io/podcast-to-summary-text/#interview)** · 点击右上角云朵图标。未登录也能离线阅读和导出、恢复 JSON。首次登录勾选「合并并上传当前本机收藏和笔记」，即可带入旧数据。在另一台设备打开同一篇，登录同一阅读账号。修改先保存到本机，联网后自动同步，前台约每 30 秒拉取更新。遇到冲突可以保留其中一版或合并。

阅读账号使用独立密码。[Supabase 默认邮件](https://supabase.com/docs/guides/auth/auth-smtp)只发给项目团队成员，其他邮箱可由管理员开通或配置 SMTP。云端保存收藏、笔记和必要的编号与版本。JSON 含明文笔记，请妥善保管。退出后该账号的离线副本仍在设备上。[使用与自建说明](mimo-token-plan-asr-llm-pipeline/references/reader-sync.md)

可安装的 skill 目录是：

```text
mimo-token-plan-asr-llm-pipeline/
  SKILL.md
  scripts/
  references/
```

根目录说明文件只用于 GitHub 展示。除非你的 AI IDE 明确要求，否则不要把这些说明文件复制进 skill 目录。

## 这个 Skill 有什么用

这个 skill 用来帮助 AI 编程 Agent 把播客、视频、网页链接或已有转写稿，整理成转写文本、带时间点的深度摘要 Markdown 报告和完全离线的 HTML 图文速览。

默认处理音频或视频时会同时交付三个产物：`<base>_转写.txt`、`<base>_逐窗口深度解读.md` 和 `<base>_图文速览.html`。只有用户明确要求“只转写/不要总结”时才缩减为单一转写文件。

它适合长音频和长视频内容。最终报告会包含：

- 带时间点的章节
- 每个 ASR 转写窗口对应一个报告章节
- ASR 原始文本会先经 LLM 校对，再进入总结阶段
- 每个时间段讲了什么的概括
- “关键论据 / 金句”优先提炼同窗的具体机制、案例、数据、因果链或边界条件，不强凑引用
- 只有完整独立、高信息密度的同窗逐字原话才作为金句；有效语音无独立论证时标背景，只有无有效转写时才标无可用证据
- 转述型论据在 Markdown 中保留不可见的同窗逐字依据；GitHub 只展示精炼论据，校验器仍可拒绝幻觉和跨窗口支撑
- 转写说明
- 方便快速浏览的“核心观点速览”表格
- HTML 使用 VisualBriefManifest v2，包含一句话总览、核心要点、开发启发、批判性思考和延伸问题
- 离线 HTML 首页按章节展示卡片。进入「章节精读」查看来源、记录笔记，或用「知识探索」按主题阅读。按 `/` 搜索。收藏和笔记保存在浏览器中，笔记可导出为 Markdown。安装时保留整个 Skill 目录，包括 `scripts/reader.css` 和 `scripts/reader.js`。
- 开发启发至少覆盖 RAG/上下文工程、模型训练与数据、Agent 构建与可靠性、Agent 开发学习路径

默认报告是严格的时间线报告：

```markdown
# 标题

> 转写说明...

## 00:00-00:03 开场主题

## 00:03-00:06 下一个主题

## 核心观点速览

| 时间 | 章节 | 核心观点 | 关键论据 / 金句 |
```

## 实际效果

姚舜宇的近四小时 Bilibili 访谈提供多种阅读方式。想跟着主持人的追问读下去，可以[在线阅读访谈精编版](https://wsh-dot.github.io/podcast-to-summary-text/yao-shunyu-interview.html)。需要查具体时间或快速了解全局，可以看下面的时间线和图文速览。

[查看校对转写稿](examples/yao-shunyu-interview/calibrated-transcript.txt) · [查看逐窗口深度解读](examples/yao-shunyu-interview/window-by-window-analysis.md) · [在线打开 HTML 图文解读](https://wsh-dot.github.io/podcast-to-summary-text/) · [查看仓库中的单文件 HTML](docs/index.html) · [查看原始视频](https://www.bilibili.com/video/BV1YR5E6EE9o)

[![姚舜宇访谈四视图阅读器](docs/assets/yao-four-views.png)](https://wsh-dot.github.io/podcast-to-summary-text/#interview)

处理结果：

- 原视频时长 3 小时 48 分钟，校对转写稿完整保留 77 个时间窗口
- 逐窗口深度解读覆盖全部 77 个窗口，是可核查的 Markdown 事实主产物
- 速览表包含 3 条高辨识度逐字原话、73 条带同窗隐藏依据的精炼论据和 1 个真实空窗口；无逗号残句或错窗证据
- 完整读取校对稿和逐窗口深度解读后，再压缩为约 5–7 分钟可读的 HTML 全局解读
- 页面包含 5 个主题、4 条核心洞见和 8 张 renderer-owned CSS/SVG 信息图
- HTML 完全自包含，不依赖外部脚本或图片资源
- 四视图版内嵌精编对话和对应窗口的校对原文，不截取原视频画面。分享前请检查来源文本

## 深度访谈精编

> 用 mimo-token-plan-asr-llm-pipeline 对这期访谈做深度访谈精编。保留问答、分歧、故事和数字的限定条件，按话题分章，方便回查原文。

新媒体任务先完成默认三份产物，再增加以下三份文件。已有可信校对稿时可以单独精编，无需重新转写。

| 产物 | 姚舜宇访谈示例 |
|---|---|
| `<base>_深度访谈精编.md` | [直接在 GitHub 阅读](examples/yao-shunyu-interview/interview-edition.md)，共 8 章、25 节、229 段 |
| `<base>_深度访谈精编.html` | [在线阅读](https://wsh-dot.github.io/podcast-to-summary-text/yao-shunyu-interview.html)或[下载离线阅读器](examples/yao-shunyu-interview/interview-edition.html)，点击「核对原文」查看校对稿和 307 处高亮定位 |
| `<base>_访谈编校记录.json` | [检查每段的来源、发言人和复核项](examples/yao-shunyu-interview/interview-audit.json) |

精编稿选取了全部 76 个有效时间窗中的内容。末窗 `03:48-03:49` 无可用转写。时间按小时和分钟标注，同一时间窗内换话题时，相邻章节的时间范围可能重叠。示例依据文字推断发言人，删减了重复和部分发言，正式引用前请核对录音。精编 HTML 内嵌来源文本，分享私人访谈前请检查其中的原文和对照稿。

### 复现仓库示例

在仓库根目录运行以下命令。它使用已有[编辑稿](examples/yao-shunyu-interview/interview-edits.txt)和图文清单，在 `output/` 生成四视图图文速览和三份精编文件，全程不调用 ASR 或 LLM API。

合并时用 `--interview-report` 指定已验证的逐窗报告，用 `--interview-visual-manifest` 指定本期手工流程的 `manifest.json` 或对应的 `visual_manifest/` API 断点。省略清单只生成三份独立精编文件。没有精编稿的图文速览保留原来的三个视图。

```bash
python mimo-token-plan-asr-llm-pipeline/scripts/mimo_podcast_tool.py --interview --transcript-input examples/yao-shunyu-interview/calibrated-transcript.txt --interview-report examples/yao-shunyu-interview/window-by-window-analysis.md --interview-edits examples/yao-shunyu-interview/interview-edits.txt --title "姚舜宇访谈：从理论物理到大模型研究" --host 小俊 --guest 姚舜宇 --interview-visual-manifest examples/yao-shunyu-interview/visual-brief-manifest.v2.json --visual-source-url https://www.bilibili.com/video/BV1YR5E6EE9o --output-dir output
```

### 编辑自己的访谈

1. 用 `--interview --transcript-input 访谈_校对.txt` 导出编辑任务。已知人物可加 `--host` 和 `--guest`。如有已对齐的独立字幕，可用 `--interview-reference` 提供同窗对照。中文译编加 `--interview-translate`，定位仍使用原语言。
2. 当前 Agent 阅读所有批次，按[精编规范](mimo-token-plan-asr-llm-pipeline/references/interview.md)写入 `edits.txt`，不确定身份的发言标为“未定”。
3. 保持参数不变，加 `--interview-edits 编辑目录/edits.txt` 重新运行。脚本检查有效窗口覆盖、发言顺序、原文定位及部分数字冲突。交付前检查编校记录的 `review` 字段。

## 支持的输入

- 本地音频：`.mp3`、`.wav`、`.m4a`、`.flac`、`.ogg`、`.aac`
- 本地视频：`.mp4`、`.mkv`、`.avi`、`.mov`、`.webm`、`.flv`
- Bilibili/B站 URL：固定使用 BBDown，首次运行自动下载并校验 1.6.3
- `yt-dlp` 支持的其它 URL，例如小宇宙播客页面和 YouTube 链接
- 已有的带 `[HH:MM-HH:MM]` 时间窗口的 transcript

## 校对和总结方式

这个 skill 把 ASR 转写、LLM 校对和 LLM 总结拆开处理。ASR 原始文本通常没有标点、错别字多、英文术语和人名公司名容易识别错，所以默认先让 LLM 校对，再让 LLM 总结。

如果从音频、视频或 URL 开始，必须能解析出有效 ASR 凭证。脚本按“显式参数、环境变量、本机缓存”的顺序查找；三者都没有时才需要用户提供。LLM API 凭证不是必须的。

Agent 在任务开始时应该一个问题一个问题地询问：

1. ASR 转写来源用哪个？
2. 等 ASR 来源回答并记录后，再问校对和总结方式用哪个？

校对和总结方式有三种：

- `ide-agent`：用当前 IDE/Agent 模型先校对 ASR，再总结；最后用脚本合并和校验。默认推荐这个。
- `api-llm`：用 MiMo、Kimi、智谱、阿里、腾讯、MiniMax 或 OpenAI-compatible API 自动校对和总结。
- `manual`：只导出 prompts，用户自己复制到其它模型里完成校对和总结。

API LLM 默认按批次执行“校对后立即摘要”，最多 2 路并发。只需要最终报告时可用 `--proofread-mode inline` 合并两阶段；已有 `_校对.txt` 会自动跳过重复校对。遇到 provider 限流时使用 `--llm-concurrency 1`。

## 安装方式

### AI IDE 快速安装

如果 CodeBuddy、Qoder Work、Codex 或其它 AI 编程软件支持从 GitHub 安装 skill，优先粘贴这个 **skill 子目录链接**：

```text
https://github.com/wsh-dot/podcast-to-summary-text/tree/main/mimo-token-plan-asr-llm-pipeline
```

也可以直接把下面这段话发给你的 AI IDE：

```text
请从这个 GitHub 子目录安装 skill：
https://github.com/wsh-dot/podcast-to-summary-text/tree/main/mimo-token-plan-asr-llm-pipeline

只安装 mimo-token-plan-asr-llm-pipeline/ 这个目录。安装后的 skill 根目录必须直接包含 SKILL.md、scripts/、references/。
不要把仓库根目录的 README.md、README.en.md、README.zh.md 当作 skill 文件复制进去。
```

不建议只粘贴仓库根地址 `https://github.com/wsh-dot/podcast-to-summary-text` 作为自动安装地址。这个仓库根目录是说明文档入口，真正的 skill 在子目录里；如果安装器只检查根目录有没有 `SKILL.md`，直接粘根地址可能安装失败。

如果 AI IDE 不支持从 GitHub 子目录自动安装，请使用下面的手动安装方式。

先 clone 仓库：

```bash
git clone https://github.com/wsh-dot/podcast-to-summary-text.git
```

### 安装到 Codex Skills

Windows PowerShell：

```powershell
mkdir "$env:USERPROFILE\.codex\skills" -Force
Copy-Item -Recurse ".\podcast-to-summary-text\mimo-token-plan-asr-llm-pipeline" "$env:USERPROFILE\.codex\skills\mimo-token-plan-asr-llm-pipeline"
```

macOS / Linux：

```bash
mkdir -p ~/.codex/skills
cp -R ./podcast-to-summary-text/mimo-token-plan-asr-llm-pipeline ~/.codex/skills/
```

### 安装到 Qoder Work Skills

Windows PowerShell：

```powershell
mkdir "$env:USERPROFILE\.qoderworkcn\skills" -Force
Copy-Item -Recurse ".\podcast-to-summary-text\mimo-token-plan-asr-llm-pipeline" "$env:USERPROFILE\.qoderworkcn\skills\mimo-token-plan-asr-llm-pipeline"
```

如果你的 AI IDE 使用其它 skill 目录，把 `mimo-token-plan-asr-llm-pipeline/` 整个目录复制进去即可。

## 依赖

Python 包：

```bash
pip install openai yt-dlp
```

系统依赖：

```bash
ffmpeg
```

Windows：

```powershell
winget install Gyan.FFmpeg
```

如果使用腾讯 ASR，还需要：

```bash
pip install tencentcloud-sdk-python
```

## ASR 凭证

选择一个 ASR 来源：

| ASR 来源 | 凭证 |
|---|---|
| MiMo ASR | `--api-key`、`--asr-api-key` 或 `MIMO_API_KEY` |
| 阿里 Qwen ASR | `--asr-provider aliyun-qwen --asr-api-key`、`DASHSCOPE_API_KEY` 或 `ALIYUN_API_KEY` |
| 阿里 Fun-ASR-Flash | `--asr-provider aliyun-funasr-flash --asr-api-key`、`DASHSCOPE_API_KEY` 或 `ALIYUN_API_KEY` |
| 阶跃星辰 ASR | `--asr-provider stepfun --asr-api-key`、`STEPFUN_API_KEY` 或 `STEP_API_KEY`；Step Plan 订阅加 `--stepfun-plan` |
| 腾讯 ASR | `--asr-provider tencent --tencent-secret-id --tencent-secret-key` |
| 已有 transcript | 不需要 ASR API，使用 `--transcript-input` |

不要提交 API key、cookies、浏览器 profile 或导出的凭证文件。

### ASR 凭据跨对话保存

第一次通过参数或环境变量提供 ASR 凭据后，脚本只在真实 ASR 转写成功时将它保存到本机用户配置。以后即使新建对话，也可以省略凭据参数：

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --api-key "tp-xxxx"
# 后续新对话
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only
```

默认保存位置：

- Windows：`%APPDATA%\mimo-podcast-tool\asr-credentials.json`
- macOS：`~/Library/Application Support/mimo-podcast-tool/asr-credentials.json`
- Linux：`${XDG_CONFIG_HOME:-~/.config}/mimo-podcast-tool/asr-credentials.json`

缓存凭据收到 401/403 或明确认证失败时，只删除对应 provider 的缓存，并要求提供最新凭据。429 限流、网络错误或服务端错误不会清除缓存。主动清除：

```bash
python scripts/mimo_podcast_tool.py --forget-asr-credentials --asr-provider mimo
```

## 常用命令

进入 skill 目录：

```bash
cd podcast-to-summary-text/mimo-token-plan-asr-llm-pipeline
```

MiMo ASR，然后用当前 IDE/Agent 模型校对和总结：

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --api-key "tp-xxxx"
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_agent_sections
```

阿里 Qwen ASR，然后用当前 IDE/Agent 模型校对和总结：

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --asr-provider aliyun-qwen --asr-api-key "sk-xxxx"
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_agent_sections
```

阿里 Fun-ASR-Flash，然后用当前 IDE/Agent 模型校对和总结：

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --asr-provider aliyun-funasr-flash --asr-api-key "sk-xxxx"
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_agent_sections
```

默认模型是 `fun-asr-flash-2026-06-15`，调用 DashScope 原生非流式 `multimodal-generation` 接口；默认 3 分钟分片低于模型 5 分钟限制。

Fun-ASR-Flash 在上传前用 FFmpeg 检测峰值。低于 −55 dB 的片段会跳过请求，保留窗口和断点，检测失败时照常转写。极轻的人声也可能低于该阈值。全程静音不会保存未经验证的密钥。HTTP 报错会附带经过脱敏的服务端错误码和说明。

如果 Python 无法通过 PATH 启动 FFmpeg，可将 `FFMPEG_EXE` 设置为 ffmpeg 可执行文件的绝对路径。音频处理会优先使用同目录下的 ffprobe。

阶跃星辰 StepAudio 2.5 ASR，使用 Step Plan 订阅额度：

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --asr-provider stepfun --stepfun-plan --asr-api-key "..."
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_agent_sections
```

不加 `--stepfun-plan` 时使用普通开放平台 `/v1` 路径；脚本不会在两条计费路径之间自动回退。

已有 transcript，然后用 API LLM 自动校对和总结：

```bash
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --llm-provider kimi --llm-api-key "sk-xxxx"
```

手动导出 prompts：

```bash
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --export-ide-prompts
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_ide_prompts/sections
```

## URL 和 Cookie 说明

B站链接固定使用 BBDown，失败时不会回退 `yt-dlp`。首次运行会从官方 Release 下载并校验固定版本 1.6.3；也可以通过 `--bbdown-path` 或 `BBDOWN_PATH` 使用已有可执行文件。小宇宙、YouTube 和其它普通 URL 仍由 `yt-dlp` 处理。

B站需要登录态时传入网页 cookie：

```bash
python scripts/mimo_podcast_tool.py "https://www.bilibili.com/video/BV..." --transcribe-only --api-key "tp-xxxx" --bilibili-cookie "SESSDATA=..."
```

使用 `--no-bbdown-auto-install` 可关闭自动安装；关闭后必须配置 BBDown 路径。

Cookies 是敏感凭证。不要打印、写进报告或提交到仓库。

## 专业术语和全局深度总结

使用 `--transcript-input 访谈_校对.txt --original-transcript 访谈_转写.txt --manual-sections-dir 访谈_agent_sections` 可在合并前逐窗核对校对稿。查看 `访谈_质量检查.json` 的检查范围和待复核窗口。独立自动校对遇到事实冲突会保留该窗预校稿，手工合并遇到冲突会停止。全局总结生成和重读时都会核对来源、指标与数字。规则检查无法判断所有语义，也无法消除原始识别错误。

在已安装的技能目录运行以下命令，预校 AI、软件开发和工程造价术语。无需 API，也不会覆盖原稿。

```bash
python scripts/mimo_podcast_tool.py --transcript-input 访谈_转写.txt --terms-only --terminology "哈尼斯 -> Harness"
```

检查 `访谈_术语预校.txt` 和逐窗记录 `访谈_术语修正.json`。词典可选 `--term-profile auto|ai|software|cost|custom|off`。默认按语境启用造价词典。完整校对仍需核实同音词、人名、金额和上下文。详见[术语输入](mimo-token-plan-asr-llm-pipeline/references/proofreading.md)。

时间线报告默认增加 30 秒摘要、最多五个核心观点、论证脉络、数据与案例、质疑和行动建议。每条可跳转到原章节。IDE 模式在章节目录放置 `global_summary.json`。缺少综合结果时明确标注本地摘编。用 `--global-summary local` 仅摘编，用 `--global-summary off` 关闭。

## 断点续跑与超长总结

中断后保持标题和输出目录不变，重跑原命令。自动断点保存在 `<base>_checkpoints/`。已完成的 ASR、术语预校、逐窗口校对和章节、分组与最终综合、图文批次和清单可分别复用。输入内容、模型或相关设置变化时会重算受影响部分。源媒体仍需可读取，可能重新下载、分片、提取画面和渲染。损坏的断点保留为 `.bak`。输出末尾显示各阶段复用与保存数量。

断点含明文转写和处理结果，请按原始资料保护。`--no-resume` 仅本次停用自动断点读写，已有文件仍保留，重新调用模型可能计费。IDE 手工输出独立保留，重复导出后按 `manifest.json` 中的 `pending` 和 `review` 补齐，跳过 `validated`。

已验证逐窗表的有效行序列化后超过 64,000 字符时，自动模式按时间分组，保留原始窗口引用。API 每组和最终综合单独计费，每次最多修复一次。IDE 模式先合并章节，再逐层完成 `summary_levels/` 中的提示词并重新合并。详见[分层总结与续跑](mimo-token-plan-asr-llm-pipeline/references/timeline-report-format.md#超长内容与续跑)。

在仓库根目录运行下面的离线示例，为已有的 77 窗访谈另存增强版。原报告和时间线速览表保持不变。

```bash
python mimo-token-plan-asr-llm-pipeline/scripts/mimo_podcast_tool.py --transcript-input examples/yao-shunyu-interview/calibrated-transcript.txt --enrich-report examples/yao-shunyu-interview/window-by-window-analysis.md --global-summary-file examples/yao-shunyu-interview/global_summary.json --title 姚舜宇访谈 --output-dir output
```

## 证据核对与转写恢复

安装时复制整个技能目录，主脚本依赖 `scripts/evidence_checks.py`。论据与背景对照同窗逐字依据，核心观点对照整窗。规则检查常见数值、单位、百分比、起止顺序、增减方向、否定关系和部分人物、机构、模型名。规则无法覆盖所有语义，出现疑问时请回看原文并保留限定词和原单位。

普通参数错误立即返回，401/403 按认证错误处理。413 在原窗内最多拆分四层，无法缩小则停止。429 优先遵循 Retry-After 秒数或日期，单个片段最多尝试 8 次。连续 5xx 最多尝试 3 次。持续传输失败或内容拦截才进入原有的一分钟拆分流程。

每完成一个窗口，程序原子更新 `<base>_asr_checkpoint.json`。v2 检查输入标识、音频 SHA-256、识别服务、模型、语言等设置，以及媒体时长、分片长度、窗口连续性和内容校验值。更换密钥不会使断点失效。旧版、损坏或不匹配的文件会保留为带时间戳的 `.bak`，再从首窗重新转写，可能重新计费。备份含转写文本，请妥善保管。校验值用于发现意外损坏，不能用于验证文件来源。

## 验证安装

运行：

```bash
python scripts/mimo_podcast_tool.py --self-test
python -m compileall -q scripts
python scripts/mimo_podcast_tool.py --help
```

`--self-test` 不会调用任何外部 API。

本次运行 `python -m unittest discover -s tests -v`，223 个测试全部通过。

上次技能评估结果如下。

- [skill-judge：`117/120（A）`](docs/skill-evaluation.md)
- SkillOpt held-out quality gate：`17/17`
