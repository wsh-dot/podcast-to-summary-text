# Podcast to Summary Text Skill

This repository publishes the `mimo-token-plan-asr-llm-pipeline` skill.

**[Read the interview in the four-view reader (Chinese)](https://wsh-dot.github.io/podcast-to-summary-text/#interview)** · [Home](https://wsh-dot.github.io/podcast-to-summary-text/) · [Standalone edition](https://wsh-dot.github.io/podcast-to-summary-text/yao-shunyu-interview.html) · [Replay the example](#interview-edition) · [中文说明](README.zh.md)

The same HTML contains **Home, Read, Interview and Explore**. See [the “one in a thousand” exchange](https://wsh-dot.github.io/podcast-to-summary-text/#turn-55), then follow the time range to the analysis and back. Press `/` to search the brief, dialogue and personal notes. Home lists bookmarked chapters from both editions. Notes are stored separately per chapter in the current browser and exported together as Markdown.

**Sync and backup** · Open the cloud button in the [reader](https://wsh-dot.github.io/podcast-to-summary-text/#interview). Download the [HTML](docs/index.html) for offline reading. Guests can export and restore JSON without signing in. Backups contain plain-text bookmarks, notes and unresolved versions for this report. Keep them private.

1. Register a separate reader account and confirm your email. The project's [default mail service](https://supabase.com/docs/guides/auth/auth-smtp) only sends to team addresses. For other addresses, the owner can create a user under Authentication → Users or configure SMTP.
2. Sign in on each device for this report. Select the merge checkbox to include existing guest data. Signed-in edits queue locally, sync after a short pause and retry on reconnection. The foreground reader checks every 30 seconds. Review note conflicts before selecting or combining versions.
3. Only bookmarks, notes, IDs and revisions are synced to Supabase. Signing out leaves the account cache on the device. Use a trusted browser. For a separate deployment, apply [the SQL schema](mimo-token-plan-asr-llm-pipeline/references/reader-sync.sql) to a fresh project and set both `SLICES_SUPABASE_URL` and `SLICES_SUPABASE_PUBLISHABLE_KEY` before rendering.

The installable skill folder is:

```text
mimo-token-plan-asr-llm-pipeline/
  SKILL.md
  scripts/
  references/
```

The root documentation files are for GitHub only. Do not copy them into the skill folder unless your AI IDE explicitly asks for them.

## What This Skill Does

This skill helps an AI coding agent turn podcasts, videos, URLs, or existing transcripts into a transcript, a timestamped deep-summary Markdown report, and a fully offline HTML visual brief.

By default, an audio or video run must deliver all three artifacts: `<base>_转写.txt`, `<base>_逐窗口深度解读.md`, and `<base>_图文速览.html`. The bundle is reduced to a transcript only when the user explicitly asks for transcription without summary.

It is designed for long-form audio and video content. The final report contains:

- timestamped timeline sections
- one report section for each ASR transcript window
- LLM proofreading before summary: punctuation, sentence boundaries, typos, English terms, person names, and company names
- concise explanations of what each segment discussed
- an evidence-first Evidence / Quote field that prioritizes same-window mechanisms, cases, data, causal chains, and boundary conditions instead of forcing quotes
- verbatim quotes only when complete, standalone, and high-information; valid speech without an independent argument is labeled as context, and no-evidence is reserved for windows without valid transcript
- evidence paraphrases retain an invisible verbatim same-window anchor in Markdown; GitHub renders only the concise evidence while validation rejects hallucinated or cross-window support
- a transcription note
- a final core ideas table for quick scanning
- a VisualBriefManifest v2 HTML interpretation with a one-line overview, core insights, developer takeaways, critical thinking, and further questions
- The offline reader opens with chapter cards. Switch to Read for evidence and private notes, or Explore to browse by topic. Press `/` to search. Bookmarks and notes use browser storage. Export notes as Markdown to keep a portable copy. Install the full skill folder including `scripts/reader.css` and `scripts/reader.js`.
- developer takeaways covering RAG/context engineering, model training/data, Agent construction/reliability, and an Agent-development learning path

The default report style is a strict timeline report:

```markdown
# Title

> Transcription note...

## 00:00-00:03 Opening topic

## 00:03-00:06 Next topic

## Core Ideas At A Glance

| Time | Section | Core Idea | Evidence / Quote |
```

## Live Demo

Follow the questions and answers in the [online interview edition](https://wsh-dot.github.io/podcast-to-summary-text/yao-shunyu-interview.html), or use the timeline and visual brief below to look up details and explore the main ideas from the same recording.

[Read the calibrated transcript](examples/yao-shunyu-interview/calibrated-transcript.txt) · [Read the window-by-window analysis](examples/yao-shunyu-interview/window-by-window-analysis.md) · [Open the live HTML visual brief](https://wsh-dot.github.io/podcast-to-summary-text/) · [View the self-contained HTML](docs/index.html) · [Watch the source video](https://www.bilibili.com/video/BV1YR5E6EE9o)

[![The four-view interview reader](docs/assets/yao-four-views.png)](https://wsh-dot.github.io/podcast-to-summary-text/#interview)

The run preserved all 77 windows across 3 hours 48 minutes. The timeline contains three verbatim quotes, 73 paraphrases linked to evidence in the same window, and one empty window. The 5–7 minute brief covers five themes, four core insights and eight CSS/SVG graphics. The interview view embeds edited dialogue and the corresponding transcript windows. The page works offline without external scripts, images or video frames.

## Interview edition

> Use mimo-token-plan-asr-llm-pipeline to create an in-depth interview edition. Keep the follow-up questions, disagreements, stories and qualifications on numerical claims. Group the conversation by topic and link each turn to its source.

For new media, this optional mode adds three files after the default outputs. With a calibrated transcript, you can run the editing stage independently and skip ASR.

| Output | Yao Shunyu example in Chinese |
|---|---|
| `<base>_深度访谈精编.md` | [Read on GitHub](examples/yao-shunyu-interview/interview-edition.md) across 8 chapters, 25 sections and 229 turns. |
| `<base>_深度访谈精编.html` | [Read online](https://wsh-dot.github.io/podcast-to-summary-text/yao-shunyu-interview.html) or [download the offline reader](examples/yao-shunyu-interview/interview-edition.html). Expand **核对原文** to see the source windows with 307 highlighted passages. |
| `<base>_访谈编校记录.json` | [Inspect speakers, source spans and review flags](examples/yao-shunyu-interview/interview-audit.json). |

The edition draws from all 76 windows with usable speech. The final window, `03:48-03:49`, has no transcript. Times are approximate hour-and-minute ranges. Adjacent chapters can overlap when the topic changes within a window. The editor inferred speakers from the text and condensed the dialogue. Check the recording before quoting anyone. The interview HTML embeds source text, including any reference transcript, so review it before sharing private material.

### Replay the example

Run this command from the repository root. It reads the [completed edits](examples/yao-shunyu-interview/interview-edits.txt) and regenerates the integrated visual brief and the three interview files in `output/` without calling ASR or LLM APIs.

To include the interview in `<base>_图文速览.html`, pass the validated timeline via `--interview-report` and the matching visual manifest via `--interview-visual-manifest`. Use the manual workflow’s `manifest.json` or the corresponding API checkpoint in `visual_manifest/`. Omit the manifest for the standalone outputs only. Briefs without an interview retain three views.

```bash
python mimo-token-plan-asr-llm-pipeline/scripts/mimo_podcast_tool.py --interview --transcript-input examples/yao-shunyu-interview/calibrated-transcript.txt --interview-report examples/yao-shunyu-interview/window-by-window-analysis.md --interview-edits examples/yao-shunyu-interview/interview-edits.txt --title "姚舜宇访谈：从理论物理到大模型研究" --host 小俊 --guest 姚舜宇 --interview-visual-manifest examples/yao-shunyu-interview/visual-brief-manifest.v2.json --visual-source-url https://www.bilibili.com/video/BV1YR5E6EE9o --output-dir output
```

### Edit another interview

1. Export a workspace with `--interview --transcript-input interview_calibrated.txt`. Supply known names with `--host` and `--guest`. Optional flags include `--interview-reference` for a transcript aligned to the same windows and `--interview-translate` for a Chinese edition with original-language anchors.
2. The current agent reads every batch and writes `edits.txt` following the [editing guide in Chinese](mimo-token-plan-asr-llm-pipeline/references/interview.md). Use `未定` for uncertain speaker identities.
3. Repeat the command with the same options and add `--interview-edits workspace/edits.txt`. The script checks coverage, order, source locations and some numerical conflicts. Review the JSON `review` field before sharing the edition.

## Supported Inputs

- Local audio: `.mp3`, `.wav`, `.m4a`, `.flac`, `.ogg`, `.aac`
- Local video: `.mp4`, `.mkv`, `.avi`, `.mov`, `.webm`, `.flv`
- Bilibili URLs, exclusively through BBDown with pinned version 1.6.3 downloaded and verified on first use
- Other URLs supported by `yt-dlp`, including Xiaoyuzhou podcast pages and YouTube links
- Existing transcripts with `[HH:MM-HH:MM]` windows

## Proofreading And Summary Modes

The skill separates ASR transcription, LLM proofreading, and LLM summary generation. Raw ASR often lacks punctuation and contains typos, broken English terms, and misrecognized names, so the default flow proofreads before summarizing.

Audio, video, and URL inputs require a resolvable ASR credential. The script checks explicit arguments, environment variables, then the user-local cache; it asks the user only when all three are absent. LLM credentials are optional.

The agent should ask one question at a time at task start:

1. Which ASR source should be used?
2. After the ASR answer is recorded, which proofreading/summary mode should be used?

Proofreading/summary modes:

- `ide-agent`: use the current IDE/Agent model to proofread ASR first, then summarize; the script merges and validates. This is the recommended default.
- `api-llm`: use an API LLM provider such as MiMo, Kimi, Zhipu, Alibaba, Tencent, MiniMax, or an OpenAI-compatible endpoint to proofread and summarize automatically.
- `manual`: export prompts and let the user paste model outputs manually for proofreading and summary.

API LLM mode now pipelines proofreading -> immediate summary per batch with bounded concurrency of 2. Use `--proofread-mode inline` when only the final report is needed; calibrated inputs skip duplicate proofreading automatically. Set `--llm-concurrency 1` for strict provider rate limits.

## Installation

### Quick Install In AI IDEs

If CodeBuddy, Qoder Work, Codex, or another AI coding IDE supports installing a skill from GitHub, paste this **skill subdirectory URL**:

```text
https://github.com/wsh-dot/podcast-to-summary-text/tree/main/mimo-token-plan-asr-llm-pipeline
```

You can also send this prompt to your AI IDE:

```text
Install the skill from this GitHub subdirectory:
https://github.com/wsh-dot/podcast-to-summary-text/tree/main/mimo-token-plan-asr-llm-pipeline

Install only the mimo-token-plan-asr-llm-pipeline/ directory. The installed skill root must directly contain SKILL.md, scripts/, and references/.
Do not copy the repository root README.md, README.en.md, or README.zh.md files into the installed skill folder.
```

Do not rely on the repository root URL `https://github.com/wsh-dot/podcast-to-summary-text` as an automatic install URL. The repository root is documentation only, while the actual skill is in a subdirectory. Strict installers that only look for `SKILL.md` at the repository root may fail.

If your AI IDE cannot install from a GitHub subdirectory, use the manual steps below.

Clone this repository:

```bash
git clone https://github.com/wsh-dot/podcast-to-summary-text.git
```

### Install For Codex Skills

Windows PowerShell:

```powershell
mkdir "$env:USERPROFILE\.codex\skills" -Force
Copy-Item -Recurse ".\podcast-to-summary-text\mimo-token-plan-asr-llm-pipeline" "$env:USERPROFILE\.codex\skills\mimo-token-plan-asr-llm-pipeline"
```

macOS / Linux:

```bash
mkdir -p ~/.codex/skills
cp -R ./podcast-to-summary-text/mimo-token-plan-asr-llm-pipeline ~/.codex/skills/
```

### Install For Qoder Work Skills

Windows PowerShell:

```powershell
mkdir "$env:USERPROFILE\.qoderworkcn\skills" -Force
Copy-Item -Recurse ".\podcast-to-summary-text\mimo-token-plan-asr-llm-pipeline" "$env:USERPROFILE\.qoderworkcn\skills\mimo-token-plan-asr-llm-pipeline"
```

For other AI IDEs, copy the `mimo-token-plan-asr-llm-pipeline/` folder into the IDE's skills directory.

## Dependencies

Python packages:

```bash
pip install openai yt-dlp
```

System dependency:

```bash
ffmpeg
```

Windows:

```powershell
winget install Gyan.FFmpeg
```

Tencent ASR support also requires:

```bash
pip install tencentcloud-sdk-python
```

## ASR Credentials

Choose one ASR source:

| ASR source | Credential |
|---|---|
| MiMo ASR | `--api-key`, `--asr-api-key`, or `MIMO_API_KEY` |
| Alibaba Qwen ASR | `--asr-provider aliyun-qwen --asr-api-key`, `DASHSCOPE_API_KEY`, or `ALIYUN_API_KEY` |
| Alibaba Fun-ASR-Flash | `--asr-provider aliyun-funasr-flash --asr-api-key`, `DASHSCOPE_API_KEY`, or `ALIYUN_API_KEY` |
| StepFun ASR | `--asr-provider stepfun --asr-api-key`, `STEPFUN_API_KEY`, or `STEP_API_KEY`; add `--stepfun-plan` for Step Plan credits |
| Tencent ASR | `--asr-provider tencent --tencent-secret-id --tencent-secret-key` |
| Existing transcript | No ASR API credential; use `--transcript-input` |

Do not commit API keys, cookies, browser profiles, or exported credentials.

### Persistent ASR credentials across conversations

After a credential supplied through an argument or environment variable completes a real ASR transcription successfully, the script saves it in the user-local configuration. New conversations can omit the credential:

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --api-key "tp-xxxx"
# Later conversations
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only
```

Default locations:

- Windows: `%APPDATA%\mimo-podcast-tool\asr-credentials.json`
- macOS: `~/Library/Application Support/mimo-podcast-tool/asr-credentials.json`
- Linux: `${XDG_CONFIG_HOME:-~/.config}/mimo-podcast-tool/asr-credentials.json`

A cached credential rejected with 401/403 or an explicit authentication error is removed only for that provider, after which the agent requests a replacement. Rate limits, network failures, and server errors retain the cache. To clear one manually:

```bash
python scripts/mimo_podcast_tool.py --forget-asr-credentials --asr-provider mimo
```

## Common Commands

Run commands from the skill directory:

```bash
cd podcast-to-summary-text/mimo-token-plan-asr-llm-pipeline
```

MiMo ASR, then IDE/Agent proofreading and summary:

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --api-key "tp-xxxx"
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_agent_sections
```

Alibaba Qwen ASR, then IDE/Agent proofreading and summary:

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --asr-provider aliyun-qwen --asr-api-key "sk-xxxx"
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_agent_sections
```

Alibaba Fun-ASR-Flash, then IDE/Agent proofreading and summary:

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --asr-provider aliyun-funasr-flash --asr-api-key "sk-xxxx"
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_agent_sections
```

The default model is `fun-asr-flash-2026-06-15`, called through DashScope's native non-streaming `multimodal-generation` API. Default 3-minute chunks stay below the model's 5-minute limit.

Fun-ASR-Flash skips uploads when FFmpeg measures a peak below −55 dB. The window and checkpoint remain intact. If the probe fails, transcription proceeds. Very quiet speech may also fall below this threshold. An all-silent run never saves an unverified key. HTTP errors include redacted service codes and messages when available.

If Python cannot launch FFmpeg from PATH, set `FFMPEG_EXE` to the absolute path of the ffmpeg executable. Audio processing looks for ffprobe in the same directory first.

StepFun StepAudio 2.5 ASR using Step Plan subscription credits:

```bash
python scripts/mimo_podcast_tool.py input.mp3 --transcribe-only --asr-provider stepfun --stepfun-plan --asr-api-key "..."
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_agent_sections
```

Without `--stepfun-plan`, the standard platform `/v1` path is used. The script never falls back between the two billing paths.

Existing transcript, then API LLM proofreading and summary:

```bash
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --llm-provider kimi --llm-api-key "sk-xxxx"
```

Manual prompt export:

```bash
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --export-ide-prompts
python scripts/mimo_podcast_tool.py --transcript-input input_转写.txt --manual-sections-dir input_ide_prompts/sections
```

## URL And Cookie Notes

Bilibili URLs always use BBDown and never fall back to `yt-dlp`. On first use the script downloads and verifies pinned version 1.6.3; use `--bbdown-path` or `BBDOWN_PATH` for an existing executable. Xiaoyuzhou, YouTube, and other ordinary URLs continue to use `yt-dlp`.

For Bilibili content requiring login state:

```bash
python scripts/mimo_podcast_tool.py "https://www.bilibili.com/video/BV..." --transcribe-only --api-key "tp-xxxx" --bilibili-cookie "SESSDATA=..."
```

Pass `--no-bbdown-auto-install` to disable automatic installation; a BBDown path is then required.

Cookies are sensitive credentials. Do not print them, store them in reports, or commit them.

## Professional terminology and global synthesis

Pass `--transcript-input episode_校对.txt --original-transcript episode_转写.txt --manual-sections-dir episode_agent_sections` to compare windows before merging. Review the scope and flagged windows in `episode_质量检查.json`. Separate automatic proofreading falls back per window on factual conflicts. A manual merge stops for review. Generation and reload both check the synthesis against cited windows. These rules cannot establish ASR accuracy or verify every inference.

Run `python scripts/mimo_podcast_tool.py --transcript-input episode_转写.txt --terms-only` inside the skill folder for a local terminology pass and a window-level change log. Use `--term-profile auto|ai|software|cost|custom|off`. Each explicit `alias -> canonical` rule goes on a separate line in the UTF-8 file passed to `--terminology-file`. Plain term lists remain hints. See [proofreading](mimo-token-plan-asr-llm-pipeline/references/proofreading.en.md).

Timeline reports include a 30-second overview, up to five insights, the argument, evidence, critical questions and suggested actions. Each item links to the supporting windows. IDE agents save `global_summary.json` alongside batch files. If unavailable, the output identifies the local digest. Use `--global-summary local` for the digest or `--global-summary off` for the previous layout.

## Resuming work and summarizing long recordings

Repeat the same command with the same title and output directory. Validated ASR results, terminology passes, proofread windows, timeline sections, summary groups, final synthesis, visual batches and manifests can be reused independently. Changes to content, model or relevant settings invalidate affected entries. The media must remain accessible. Downloading, chunking, frame extraction and rendering may run again. Corrupt entries are retained as `.bak`. The CLI prints reuse and write counts.

Treat `<base>_checkpoints/` as sensitive plaintext. Use `--no-resume` to disable automatic checkpoint reads and writes for one run. Existing files remain in place and new model calls can incur charges. IDE outputs remain separate. Export again to identify `pending`, `review` and `validated` batches in `manifest.json`.

Above 64,000 characters of serialized usable rows, auto mode summarizes adjacent groups and preserves original citations through each level. API mode calls the selected model per group and for final synthesis, with up to one repair each. In IDE mode, merge sections and complete the prompts in `summary_levels/`, merging again after each level. See [hierarchical synthesis](mimo-token-plan-asr-llm-pipeline/references/timeline-report-format.en.md#hierarchical-synthesis-and-recovery).

To enrich an existing timeline offline, run this example from the repository root. The original report remains intact. See [synthesis format](mimo-token-plan-asr-llm-pipeline/references/timeline-report-format.en.md).

```bash
python mimo-token-plan-asr-llm-pipeline/scripts/mimo_podcast_tool.py --transcript-input examples/yao-shunyu-interview/calibrated-transcript.txt --enrich-report examples/yao-shunyu-interview/window-by-window-analysis.md --global-summary-file examples/yao-shunyu-interview/global_summary.json --title interview --output-dir output
```

## Evidence checks and ASR recovery

Install the whole skill folder, including `scripts/evidence_checks.py`. The merger compares evidence and background with their exact anchors and checks core claims against the whole window. It flags common conflicts in measurements, percentages, direction, negation and some names. Review meaning and qualifications against the transcript, especially for complex paraphrases.

Invalid parameters fail immediately. HTTP 401 and 403 signal authentication failures. HTTP 413 splits only inside the original window, up to four levels, and stops if the payload cannot shrink. HTTP 429 honors Retry-After seconds or dates within an eight-attempt budget per part. Consecutive 5xx errors stop after three attempts. Persistent transport errors and risk blocks retain the one-minute fallback.

After each complete window the tool atomically updates `<base>_asr_checkpoint.json`. Version 2 checks the input identity, audio SHA-256, recognition settings, duration, segment length, contiguous prefix and checksum. Rotating a key does not invalidate a checkpoint. Legacy, damaged or mismatched files are preserved with a timestamp and `.bak` suffix. Restarting from the first window can incur new charges. Protect backups as transcript data. The checksum detects accidental corruption and does not authenticate the file.

## Verification

Run:

```bash
python scripts/mimo_podcast_tool.py --self-test
python -m compileall -q scripts
python scripts/mimo_podcast_tool.py --help
```

The self-test does not call any external API.

All 223 tests passed with `python -m unittest discover -s tests -v`.

Previous skill evaluation results

- [skill-judge: `117/120 (A)`](docs/skill-evaluation.md)
- SkillOpt held-out quality gate: `17/17`
