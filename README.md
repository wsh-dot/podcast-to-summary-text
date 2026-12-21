# 播客与视频转写、时间线解读和深度访谈精编

[中文说明](README.zh.md) · [English README](README.en.md) · [安装技能](mimo-token-plan-asr-llm-pipeline/)

`mimo-token-plan-asr-llm-pipeline` 帮助 Codex、CodeBuddy、Qoder Work 等编程 Agent 处理音视频、网页链接或已有转写稿。默认交付转写文本、逐窗口深度解读和离线图文速览。

## 深度访谈精编

**[四视图阅读器 · 直接读姚舜宇访谈](https://wsh-dot.github.io/podcast-to-summary-text/#interview)** · [图文速览首页](https://wsh-dot.github.io/podcast-to-summary-text/) · [独立精编版](https://wsh-dot.github.io/podcast-to-summary-text/yao-shunyu-interview.html)

同一份 HTML 里可以切换**首页、章节精读、深度访谈精编、知识探索**。试读[“千分之一”的提问与澄清](https://wsh-dot.github.io/podcast-to-summary-text/#turn-55)，点击时间段查看解读，再点「看本段访谈」返回。按 `/` 搜索观点、解读、问答和笔记。在首页点「收藏」可查看两套目录里的收藏。笔记按章保存在当前浏览器，可一起导出为 Markdown。

**[跨设备同步与离线备份](https://wsh-dot.github.io/podcast-to-summary-text/#interview)** · 点击右上角云朵图标。未登录也能离线阅读和导出、恢复 JSON。首次登录勾选「合并并上传当前本机收藏和笔记」，即可带入旧数据。在另一台设备打开同一篇，登录同一阅读账号。修改先保存到本机，联网后自动同步，前台约每 30 秒拉取更新。遇到冲突可以保留其中一版或合并。

阅读账号使用独立密码。[Supabase 默认邮件](https://supabase.com/docs/guides/auth/auth-smtp)只发给项目团队成员，其他邮箱可由管理员开通或配置 SMTP。云端保存收藏、笔记和必要的编号与版本。JSON 含明文笔记，请妥善保管。退出后该账号的离线副本仍在设备上。[使用与自建说明](mimo-token-plan-asr-llm-pipeline/references/reader-sync.md)

精编稿把追问和澄清放进同一节，同时保留各自的原始时间段。全篇共 8 章、25 节、229 段。点击「核对原文」即可查看对应校对稿和高亮片段。

[四视图单文件 HTML](docs/index.html) · [Markdown 全文](examples/yao-shunyu-interview/interview-edition.md) · [独立精编 HTML](examples/yao-shunyu-interview/interview-edition.html) · [编校记录](examples/yao-shunyu-interview/interview-audit.json)

> 使用 mimo-token-plan-asr-llm-pipeline 处理这期播客，开启深度访谈精编，保留主持人的追问、嘉宾的例子和限定条件。

此模式按需启用。已有校对稿可以直接精编。示例中的发言人依据上下文推断，正式引用前请核对录音。[复现示例](README.zh.md#深度访谈精编) · [Replay the example](README.en.md#interview-edition)

[![姚舜宇访谈四视图阅读器预览](docs/assets/yao-four-views.png)](https://wsh-dot.github.io/podcast-to-summary-text/#interview)

## 当前发布

- ASR 凭据在第一次真实转写成功后保存到本机用户配置，后续新对话自动复用。
- 缓存凭据只有在 401/403 或明确认证失败时才会删除并重新索取；429、网络错误和服务端错误不会误删。
- 支持按 provider 独立保存 MiMo、阿里 Qwen、阿里 Fun-ASR-Flash、阶跃星辰和腾讯 ASR 凭据。
- 默认媒体解析同时生成转写 TXT、逐窗口 Markdown 时间线和完全离线 HTML 图文速览；只有明确“只转写”时才缩减产物。
- HTML 使用 VisualBriefManifest v2，包含一句话总览、核心要点、开发启发、批判性思考和延伸问题。
- 离线 HTML 首页按章节展示卡片。进入「章节精读」查看来源、记录笔记，或用「知识探索」按主题阅读。按 `/` 搜索。收藏和笔记保存在浏览器中，笔记可导出为 Markdown。安装时保留整个 Skill 目录，包括 `scripts/reader.css` 和 `scripts/reader.js`。
- 阿里 Fun-ASR-Flash 跳过峰值低于 −55 dB 的片段，保留时间窗口和断点。错误详情会遮蔽密钥。
- 时间线新增数字、单位、方向、否定和常见名称替换检查。ASR 按错误类型决定是否重试或拆分。
- 断点 v2 校验音频内容和识别设置。旧版或不匹配的断点保留为 `.bak`，从首窗重跑可能重新计费。
- 新增全局深度总结和 AI、软件开发、工程造价术语预校。每条总结可跳转到来源章节，原始转写保持不变。
- 校对时检查事实变化，保护歧义人名，并生成逐窗质量报告。全局总结在写入和读取时都要复验。参见[事实错误回归用例](tests/test_fact_guards.py)。
- 重跑同一命令可恢复通过校验的转写、术语、逐窗校对、章节、综合与图文任务。超过 64,000 字符的逐窗表支持分层总结，逐层追溯原始时间窗。详见[续跑说明](README.zh.md#断点续跑与超长总结)。
- 已通过 223 个单元测试和脚本自检。[上次技能评估记录](docs/skill-evaluation.md)包含 skill-judge `117/120（A）` 与 SkillOpt held-out gate `17/17`。

它适合长音频和长视频内容。最终报告会包含：

- 按时间窗口生成的章节，例如 `00:00-00:03 开场主题`
- 先经 LLM 校对的转写稿：补标点、断句、修正错别字、英文术语、人名和公司名
- 每个时间段讲了什么的概括
- “关键论据 / 金句”优先提炼同窗的具体机制、案例、数据、因果链或边界条件，不强凑引用
- 只有完整独立、高信息密度的同窗逐字原话才作为金句；有效语音无独立论证时标背景，只有无有效转写时才标无可用证据
- 转述型论据在 Markdown 中保留不可见的同窗逐字依据；GitHub 只渲染精炼论据，发布校验仍能拒绝幻觉与跨窗口支撑
- 转写说明
- 方便快速浏览的“核心观点速览”表格

## 实际效果

同一期访谈还可以按时间段查证细节，或用图文速览快速了解全局。

[校对转写稿](examples/yao-shunyu-interview/calibrated-transcript.txt) · [逐窗口深度解读](examples/yao-shunyu-interview/window-by-window-analysis.md) · [在线 HTML 图文解读](https://wsh-dot.github.io/podcast-to-summary-text/) · [仓库内 HTML](docs/index.html) · [原始 Bilibili 视频](https://www.bilibili.com/video/BV1YR5E6EE9o)

![姚舜宇访谈图文解读预览](docs/assets/yao-shunyu-interview-preview.webp)

该案例先将 3 小时 48 分钟内容整理为 77 个完整校对窗口。新版速览包含 3 条高辨识度逐字原话、73 条带同窗隐藏依据的精炼论据，以及 1 个真实空窗口；没有逗号残句或错窗证据。最后再压缩为约 5–7 分钟可读的 HTML 全局解读，包含 5 个主题、4 条核心洞见和 8 张 CSS/SVG 信息图，不使用原视频画面。

## 最推荐的安装方式

如果你的 AI 编程软件支持从 GitHub 安装 skill，请优先粘贴这个 **skill 子目录链接**：

```text
https://github.com/wsh-dot/podcast-to-summary-text/tree/main/mimo-token-plan-asr-llm-pipeline
```

也可以直接把下面这段话发给 AI IDE：

```text
请从这个 GitHub 子目录安装 skill：
https://github.com/wsh-dot/podcast-to-summary-text/tree/main/mimo-token-plan-asr-llm-pipeline

只安装 mimo-token-plan-asr-llm-pipeline/ 这个目录。安装后的 skill 根目录必须直接包含 SKILL.md、scripts/、references/。
不要把仓库根目录的 README.md、README.en.md、README.zh.md 当作 skill 文件复制进去。
```

不要只粘贴仓库根地址作为自动安装地址。这个仓库根目录是说明文档入口，真正的 skill 在子目录里；如果安装器只检查根目录有没有 `SKILL.md`，直接粘根地址可能安装失败。

## Skill 目录结构

真正需要安装的是这个目录：

```text
mimo-token-plan-asr-llm-pipeline/
  SKILL.md
  scripts/
  references/
```

根目录的 `README.md`、`README.zh.md`、`README.en.md` 只是 GitHub 说明文档。

## 手动安装

先 clone 仓库：

```bash
git clone https://github.com/wsh-dot/podcast-to-summary-text.git
```

安装到 Codex Skills，Windows PowerShell：

```powershell
mkdir "$env:USERPROFILE\.codex\skills" -Force
Copy-Item -Recurse ".\podcast-to-summary-text\mimo-token-plan-asr-llm-pipeline" "$env:USERPROFILE\.codex\skills\mimo-token-plan-asr-llm-pipeline"
```

安装到 Qoder Work Skills，Windows PowerShell：

```powershell
mkdir "$env:USERPROFILE\.qoderworkcn\skills" -Force
Copy-Item -Recurse ".\podcast-to-summary-text\mimo-token-plan-asr-llm-pipeline" "$env:USERPROFILE\.qoderworkcn\skills\mimo-token-plan-asr-llm-pipeline"
```

其它 AI IDE 也类似：把 `mimo-token-plan-asr-llm-pipeline/` 整个目录复制到该 IDE 的 skills 目录。

## 继续阅读

- [中文完整说明](README.zh.md)：包含依赖、ASR provider、总结方式、命令示例和验证方式。
- [English README](README.en.md)：英文完整说明，包含安装、provider、使用示例和验证方式。
