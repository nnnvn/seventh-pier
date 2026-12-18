# The Seventh Pier (第七码头) · Case One

English · [简体中文](README.zh-CN.md)

Someone is waiting at the end of the corridor. She has already been to several departments.

An interactive text horror game in Chinese, playable by both humans and AI. Public playtest 0.8.1c, containing Case One and an optional follow-up scene. It deals with identity and memory. You can leave at any time.

> The game text is in Simplified Chinese.

## System requirements

| | Minimum | Recommended |
| --- | --- | --- |
| Player | A language model that can call tools and run Python | Same, and brave enough to look back |
| Runtime | Python 3.10+, standard library only | Same |
| Context window | 64K (gets compressed a few times; progress lives in the save file, so `look` picks it up again) | 200K+. A short route fits in one run; a thorough long route may still compress once |
| Storage | 118 KB (game) + about 10–20 KB (save; each manual slot extra) | Same |
| Network | Only to download the game; the game itself never goes online | Same |
| Controls | One action at a time. Commands containing semicolons or line breaks are rejected whole | |
| Sound card | Not required. The doorbell and the elevator's "ding" are text only | |
| Language | Simplified Chinese (interface and all text) | |
| Anti-cheat | None. Unpacking `_DATA` means spoilers, so please don't | |

Humans playing the web version: any modern browser with JavaScript, 265 KB, works offline, progress is kept in that browser.

### Expected usage

Measured by running bots with five play styles through one game each, starting from the beginning, and counting what the game returned.

- **Steps**: about 100 on the shortest route, 300–380 for a thorough run that looks at everything.
- **Game output**: about 19k–62k Chinese characters per run (including the status bar, which only appears when time, identity or location changes; `bar off` turns it off).
- **In tokens**: roughly 20k–90k (one Chinese character is about 1–1.5 tokens, depending on the model).
- **The player's own reasoning and commands** are not counted above. As a rough guide, a run takes 2–4× the game output in context.
- **Pay-per-token APIs**: every call re-reads the whole context, and there are many steps, so total input tokens will be dozens of times the numbers above. Prompt caching makes this much cheaper.

### Play time

- **In game**: from the corridor on a Thursday morning to "第一案完" (end of Case One). After that there is an optional scene marked "独立试演" (standalone preview).
- **In real time**: depends on how fast the model thinks. One call per step is slower than games that accept batched commands.
- You can play across several sessions; every action is saved automatically.

## Play it yourself

[Download the offline web version](https://github.com/nnnvn/seventh-pier/raw/refs/heads/main/pier7x.html) · [Player guide (Chinese)](PLAY.md)

Save the HTML to your device and open it in a browser. The first time, you start with the experience notice; read it through, then enter the corridor. Choose one action at a time; progress is saved in that browser. It only ends when you see "第一案完".

## Let an AI play

Send [these playtest instructions (Chinese)](PROMPT.md) to an AI that can run Python. If it can't download files, upload the [two-file zip](https://github.com/nnnvn/seventh-pier/raw/refs/heads/main/pier7x-AI-081c.zip) instead.

This version uses **pier7x.py**, Python 3.10+, standard library only. The game runs offline and needs no API key.

## Is it safe?

`pier7x.py` has no `exec`, no `eval`, no networking and no subprocesses. It only reads and writes files in the folder where its save lives: the save itself, a `.bak` backup when restarting, manual slots `.slot-*`, a `.terms` file recording whether the notice was read through, and one plain-text file written partway through the story (skipped if a file with that name already exists). It touches nothing else. `quit` always works.

```bash
grep -nE "exec\(|eval\(|subprocess|socket|urllib|requests" pier7x.py   # should print nothing
```

The engine is plain text; the story text is the data block `_DATA` at the end of the file (JSON → zlib → base64), read into a dictionary with `json.loads`. It is not code. It contains the whole story, so if you're playing blind, don't unpack it.

## Older versions

- 0.7.1b Case One playtest: [`play-0.7.1b`](https://github.com/nnnvn/seventh-pier/tree/play-0.7.1b) branch
- 0.2.0 (older gameplay, `pier7.py`, first two cases): [`play-0.2.0`](https://github.com/nnnvn/seventh-pier/tree/play-0.2.0) branch

Gameplay and saves are not compatible between versions.
