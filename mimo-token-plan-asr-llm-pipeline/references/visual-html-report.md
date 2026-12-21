# 离线 HTML 图文速览合同

## 目录

1. 事实与产物顺序
2. 三条结构化路线
3. Manifest 与证据规则
4. 视频代表帧
5. Reader 与离线约束
6. 失败矩阵
7. Manual 文件布局
8. 视觉与无障碍 QA

## 1. 事实与产物顺序

Markdown 是权威事实产物。visual 阶段只能在校对 transcript 和 timeline report 均通过窗口校验且 Markdown 已写入后开始。

```text
calibrated transcript + validated Markdown
  -> bounded VisualBatch JSON
  -> validated batch records
  -> VisualBriefManifest JSON
  -> manifest/evidence/full-coverage validation
  -> optional real frames
  -> fixed offline renderer
  -> atomic HTML + sibling assets publication
```

visual 失败不得回滚或覆盖 transcript/Markdown。

## 2. 三条结构化路线

- **api-llm**：脚本按 `timeline-batch-size` 调用已选 LLM provider。每个无效 batch 最多单独修复一次；有效 batch 不重跑。全局 synthesis 必须按顺序读取完整校对 transcript；已验证 batch 和 Markdown overview 只作为证据约束，不能替代全文阅读。
- **ide-agent**：手工章节合并并发布 Markdown 后，CLI 自动导出 visual prompts。Agent 按 prompt 生成同一 JSON batch 与 manifest；输出必须保存为指定文件，禁止额外解释，再继续 prepare/render。
- **manual**：用户把外部模型 JSON 放入指定目录；脚本不调用 LLM，只验证并渲染。

三条路线共享 `visual_brief.py` 和 `visual_reader.py`。不得创建路线专属 schema 或 HTML 模板。

## 3. Manifest 与证据规则

新生成内容使用 v2；v1 只用于兼容既有清单。v2 顶层必需字段：

```json
{
  "version": 2,
  "one_line_overview": {"text": "不超过 50 字的核心结论", "source_windows": ["00:00-00:30"]},
  "overview": {"text": "...", "source_windows": ["00:00-00:30"]},
  "core_insights": [
    {"text": "...", "source_windows": ["00:00-00:30"]}
  ],
  "developer_takeaways": [
    {"title": "RAG 上下文工程", "text": "是什么、为什么重要、怎么用", "source_windows": ["00:00-00:30"]}
  ],
  "critical_thinking": [
    {"title": "需要验证的假设", "text": "具体证据局限", "source_windows": ["00:00-00:30"]}
  ],
  "further_questions": [
    {"title": "下一步实验", "text": "可行动的问题", "source_windows": ["00:00-00:30"]}
  ],
  "chapters": []
}
```

v2 必须覆盖五层解读：一句话总览、核心要点、开发启发、批判性思考、延伸问题。`developer_takeaways` 为 4–5 条，至少覆盖 RAG/上下文工程、模型训练与数据、Agent 构建与可靠性、Agent 开发学习路径；`critical_thinking` 与 `further_questions` 各 2–4 条。三个解释型列表的每项严格只含 `title`、`text`、`source_windows`。

`overview`、core insight、章节 `title`/`summary`、visual `title` 和 process/concept item 都使用严格的 `SourcedText`：只含非空 `text` 与非空 `source_windows`。每章必需 `id`、`title`、`summary`、`source_windows`、`evidence`、`visuals`；视频可选 `frame_priority`（0–100）。comparison/relationship 的每个 item 也必须带 `source_windows`；metrics/quote 使用精确 `source_window`。

不可破坏的验证：

- 所有章节窗口合并后必须与 transcript 窗口完全相等：不缺失、不重复、不重叠、不乱序。
- 单章只能包含 transcript 中相邻窗口。
- evidence window 必须属于该章。
- quote 必须逐字存在于指定窗口。
- metrics 的 `source_sentence` 必须逐字存在于指定窗口。
- 只允许 `process`、`comparison`、`relationship`、`metrics`、`concept`、`quote`。
- 没有证据支持视觉时 `visuals: []`；固定 renderer 使用 editorial insight，不制造图表。
- 每条可见 claim、diagram item、edge 和 label 的来源必须落在其章节窗口内；overview/core insight 可引用全文真实窗口。
- 短内容最多 6 个核心 insight、5 个视觉；长内容最多 10 个 insight、8 个视觉。这些是上限，不是配额。
- 超过 60 分钟且校对稿中 CJK 字符不少于 ASCII 拉丁字母时，启用 compact editorial profile：v2 精确 4 个核心 insight、5 个相邻窗口章节、2600–3800 个可见汉字，每章最多 2 个视觉、全文最多 8 个。v1 兼容清单仍使用原 1800–2500 范围。`process` 按 item 数映射为流程/时间线，`comparison` 映射为对比图，环形 `relationship` 映射为飞轮，其他关系映射为网络图，`metrics` 映射为指标条，`concept` 映射为分层图。

禁止接受模型生成的 HTML/CSS/JavaScript/SVG：模型字段严格白名单，任何对应字段、绝对路径或 `..` 都应在发布前失败；只有固定 renderer 可以生成页面代码。

## 4. 视频代表帧

compact editorial profile 不调用 frame provider、不接受 `frame_priority`/非空 `frame_assets`、不创建 sibling assets 目录。发布新单文件 HTML 时原子移除旧帧资产；失败时同时恢复旧 HTML 与 assets。

- 不超过 1 小时：最多约 8 个高价值章节帧。
- 超过 1 小时：约 8–12 个，不把 12 当硬配额。
- 按 `frame_priority` 排序；每章最多一张。
- 选择该章真实 source window 的中点，再有限尝试 35%、65%、20% 位置。
- 时间戳不得越出窗口；不得制造 transcript 不具备的秒级事实描述。
- FFmpeg 输出 WebP，最大显示宽度 1280，稳定命名 `001_00-18_00-27.webp`。
- 用 ffprobe 验证可解码尺寸；用低分辨率灰度样本拒绝空、黑或过暗帧。
- 单帧/全部帧失败都回退 infographic/text，不取消 HTML。

Bilibili 视觉源仍只用 BBDown 1.6.3 `--video-only --video-ascending`；不得回退 yt-dlp。其他 URL 可用 yt-dlp 请求不高于 720p 的临时视频源。

## 5. Reader 与离线约束

普通与 compact 共用阅读器。安装时完整保留 scripts 目录，生成器会把 reader.css 和 reader.js 内嵌到成品。

- 首页用五色几何章节卡展示真实标题、章节起止时间和入口，可收藏和切换列表。保留一句话总览、核心观点及 v2 的开发启发、需要验证的假设和值得继续探索。
- 章节精读在宽屏显示目录、正文和旁注。小屏使用折叠目录、时间段解读和笔记标签。摘要卡保留来源，3–5 张 compact 卡片正文按序拼接必须逐字等于原摘要，标题提供额外判断。保留六类信息图和纯文字回退。
- 知识探索按章节组织主题，每组最多五个。节点只表示章节归属，不推断因果。选中节点可看摘要、相关片段并进入精读。
- 读取已验证 Markdown 的时间段解读。只在逐字依据属于同一校对窗口时展示摘录。多窗口来源展示完整列表。时间为时:分，原片链接按窗口起点换算秒数，主动打开外部媒体需要联网。
- 内嵌 reader_sync.js，未登录时禁止后台请求。按报告和账号保存收藏和笔记，支持 Markdown 导出和离线 JSON 备份恢复。读者主动登录后仅连接指定 Supabase，处理离线重试和冲突，详见 reader-sync.md。
- 普通模式保留经过验证的同级帧资产、图片尺寸、懒加载、alt 和说明。compact 仍为单文件，不带帧或序列化清单。默认三视图不内嵌完整转写。
- 有精编稿时按 interview.md 加入第四个视图。精编话题独立分章，不占用速览字数。每轮内嵌同窗校对原文和高亮，可与时间段解读互跳。共用搜索、首页收藏、按章笔记与 Markdown 导出，保留旧报告键。
- 所有内容转义，页面增强只使用固定代码。无脚本时可按锚点阅读全部章节和时间段，打印展开各章，不包含私人笔记。触控控件至少 44px，支持键盘、可见焦点、减少动态效果和系统字体。

## 6. 失败矩阵

| 失败 | 行为 |
|---|---|
| batch JSON 非法/证据不匹配 | 只修该 batch 一次；仍失败则停止 HTML。 |
| synthesis manifest 非法 | 用原 synthesis 输入和校验错误修复一次；仍失败则停止 HTML。 |
| IDE prompt 导出失败 | 一条 visual warning；保留已发布 Markdown。 |
| synthesis manifest 非法 | 不发布 HTML/assets；保留 Markdown。 |
| Bilibili 视觉下载失败 | 一条简洁 warning；无帧 HTML；不使用 yt-dlp。 |
| 其他远程视觉下载失败 | 一条简洁 warning；无帧 HTML。 |
| 单帧空/暗/损坏 | 在同窗口有限 fallback；仍失败则跳过该帧。 |
| renderer/static validation 失败 | 清理 staging；保留上一个完整 reader 和核心产物。 |
| publication 中途失败 | 删除新部分并恢复旧 HTML/assets。 |

错误不得包含密钥、cookie 或 transcript 原文。

## 7. Manual 文件布局

```text
<base>_visual_prompts/
  workflow.json
  batch_prompts/
    001.md
  batch_results/
    001.json
  synthesis_prompt.md
  manifest.json
```

`prepare` 阶段要求 batch 文件名集合与期望完全一致；缺失、额外、重复或 malformed 文件都不得进入 synthesis。`render` 阶段只读取 `manifest.json`，通过共享验证后发布同一 HTML 合同。

## 8. 视觉与无障碍 QA

- [ ] 375、390、768、1024、1440px 均无横向滚动，长标题可换行且不遮挡装饰文字。
- [ ] 每章 compact 摘要有 3–5 张带标题的卡片，按序拼接正文逐字等于原摘要。验证来源跳转、笔记与主题选择。
- [ ] v2 包含一句话总览、核心要点、至少四类开发启发、批判性思考和延伸问题；一句话不超过 50 字，启发说明“是什么、为什么、怎么用”。
- [ ] 六类图表、无图表文字回退、视频帧、导航、搜索和来源链接使用同一语义 token。
- [ ] Tab 可到达 skip link、所有链接、搜索与 disclosure；焦点轮廓至少 3px 且不被裁切。
- [ ] 触控目标至少 44px；`prefers-reduced-motion` 会移除滚动与 hover transition。
- [ ] 打印时移除背景纹理、sticky 导航和脚本，章节不被不必要地拆页。
- [ ] HTML 保持单文件/同级资产合同，不包含外部字体、CDN、远程图片或 tracking。
