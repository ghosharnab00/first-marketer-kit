# Borrow my AI helpers

Four helpers for a small company's first marketing jobs, as a Claude Code plugin.

## Install in the Claude app

Works on any Claude plan. No terminal needed.

1. Download [first-marketer-kit.zip](https://arnabghosh.work/first-marketer-kit.zip). Keep it zipped. If your browser unzips it, download it in Chrome.
2. In Claude, open Settings, then Capabilities, and turn on **Code execution and file creation**.
3. Open [Plugins](https://claude.ai/customize/plugins).
4. Click **Add**, then **Upload plugin**.
5. Pick the zip file and click **Upload**.
6. Start a new chat, type `/` and pick a helper.

| Helper | You give it | You get |
|---|---|---|
| `/first-marketer-kit:homepage-check` | Your website address | What a new visitor misses, three fixes and three headlines |
| `/first-marketer-kit:case-study-draft` | One customer's call transcripts, from first call to after go-live | A draft with real quotes, every fact still to confirm, and a founder post |
| `/first-marketer-kit:clips-and-posts` | A webinar recording or transcript | Question-and-answer clips with subtitles, and a post for each |
| `/first-marketer-kit:founder-post-calendar` | Sales call notes | A month of posts built on what buyers really ask |

## What you need

Cutting video needs Claude Code on your own computer.

| Helper | You need | Connectors |
|---|---|---|
| Homepage check | Your website address | None |
| Case study draft | Call transcripts from across the buying journey | Optional: your CRM, call recorder, Slack or Gmail |
| Clips and posts | A recording or transcript. For video, the tools below | None |
| Founder post calendar | Call notes, ideally from 3 or more calls | Optional: your CRM, call recorder, Slack or Gmail |

Connectors are added at https://claude.ai/customize/connectors. Claude Code picks them up when you sign in with the same Claude account, and `/mcp` lists them.

To cut video on a Mac:

```
brew install ffmpeg whisper-cpp
```

Also download a speech model such as `ggml-small.en.bin` from https://huggingface.co/ggerganov/whisper.cpp, and have Python with Pillow and numpy.

The homepage check asks nothing first. The other three ask up to three questions about your product once and save the answers.

It never sends or posts anything, and it does not make up numbers or quotes.

## Your data

The plugin has no server and collects nothing. It works on the files and pages you give it, and writes drafts to your own folder. The homepage check fetches the address you give it. If you connect a CRM, call recorder, Slack or Gmail, two helpers can read calls from it, and they never write to it. The clip cutter runs on your own machine.
