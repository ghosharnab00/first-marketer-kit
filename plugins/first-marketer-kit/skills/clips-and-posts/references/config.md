# Config reference

The config is one JSON file. Paths are absolute. `example-config.json` beside this file is a starting point.

| Field | Meaning |
|---|---|
| `source` | The recording (any format ffmpeg reads). |
| `transcript` | Path to a `.vtt` or `.srt`, or `null` to transcribe with whisper. A Zoom `.vtt` gives cleaner text than whisper. |
| `workdir` | Scratch folder (audio, pause maps, transcript, per-clip images). Safe to delete; it is rebuilt. |
| `out_dir` | Where the finished `.mp4` and `.srt` files go. Use a new folder per experiment so you never overwrite approved clips. |
| `whisper_model` | Optional path to a `ggml-*.bin`. Otherwise it is found under the home folder. |
| `font` | Optional `{ "path": ..., "regular": 0, "bold": 1, "medium": 10 }`. Defaults to Helvetica Neue on macOS, then Arial Bold. |
| `canvas` | `[1920, 1080]`. Only 16:9 is designed and tested. |
| `brand` | `name` (written on the card when there is no logo), optional `lockup` (white-ink PNG logo), `navy`, `accent`, `soft` colours, `label` (small text above the question). |
| `speakers` | Object keyed by a short id. Each has `name`, `title` and `crop` as `[x, y, w, h]` in source pixels, or `null` for the whole frame. |
| `word_fixes` | Lowercase word to replacement, applied to every caption word (for example `"sass": "SaaS"`). |
| `text_rules` | List of `[pattern, replacement]` for phrase fixes. See below. |
| `caption_lead` | Seconds subtitles appear before the word is spoken. Default 0.12. |
| `clips` | The clip list. |

## A clip

```json
{"id": "C1", "slug": "start-with-the-buyer", "speaker": "host",
 "question": "Where should a first marketer start?",
 "parts": [{"first": "start with the buyer", "last": "before you write anything", "near": 120.0}]}
```

- `first` and `last`: the first and last words of the clip, as they appear in the transcript (case and punctuation do not matter). Use `--grep` to see how a phrase was transcribed.
- `near`: approximate start in seconds. Needed when `first` occurs more than once.
- A clip can have several `parts` (for example to skip a detour in the middle). They are joined with a hard cut.
- Per-part adjustments: `pre` and `post` add seconds of room before or after; `a_abs` forces an absolute start time. Use these only after a rendered clip shows a clipped or extra word.

## text_rules

`pattern` is a run of words in lowercase with no punctuation. It matches the transcript words in a row, and the replacement is written exactly as it should appear (capitals and punctuation included). The original trailing punctuation is kept unless the replacement ends in its own. Examples:

```json
["go to market ing", "go-to-market"]
```

Repeated words ("we we find"), fillers ("um", "uh") and "you know" are removed automatically before the rules run. Sentence capitals are restored after. After the first render, read each clip's subtitle text (`out_dir/C*.srt`) and add rules for whatever is wrong. Expect 3 to 6 fixes per clip on a whisper transcript and 1 to 3 on a Zoom transcript.
