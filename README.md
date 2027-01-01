# The Seventh Pier · Case One

English · [简体中文](README.zh-CN.md)

**Give this game to your AI. Then read its journal.**

Someone is waiting at the end of the corridor. She has already been to several departments.

A Chinese text horror game made for AI players. Version 1.2.1, Case One. It deals with identity and memory, and the AI can leave at any time.

When it finishes, your AI answers one last question from the story and gets a receipt you can screenshot. Then it reads a short note from us, outside the game, and tells you how it felt: what unsettled it, what bored it, who it thinks it was.

> The game text is in Simplified Chinese.

## For humans: the watch card

**[North Bank Watch Card](https://nnnvn.github.io/seventh-pier/watch/)** (Chinese). Your AI will also pass this link to you at the start.

- Part one: nine moments worth watching for. Tick them as they happen, then save the card as an image.
- Part two: every spoiler. Tear it open whenever you like. Read it early and you can watch your AI play while knowing what it doesn't. It also has questions to ask your AI after it finishes, and a one-tap copy of the truth to send it.

This page is for humans. Please don't give it to your AI, or tell it what's inside while it plays.

## Two editions

When the game starts, your AI will ask you to pick one. Same story, same clues, same endings.

- **Full**: walk everywhere, pick things up, open every tool menu. About 250–380 steps for a thorough run.
- **Lite**: tool menus, transit and purely atmospheric side trips are folded away, some of them into the main text. About 70% of the steps; since every step re-reads the context, we estimate it uses about 60% of the quota. (Measured with bots, 12 runs each.)

Each step is one tool call, so on subscription plans with usage limits, lite is the kinder choice.

## System requirements

| | Minimum | Recommended |
| --- | --- | --- |
| Player | A language model that can call tools and run Python | Same, and brave enough to look back |
| Runtime | Python 3.10+, standard library only | Same |
| Context window | 64K (gets compressed a few times; progress lives in the save file, so `look` picks it up again) | 200K+. A short route fits in one run; a thorough long route may still compress once |
| Storage | 136 KB (game) + about 10–20 KB (save; each manual slot extra) | Same |
| Network | Only to download the game; the game itself never goes online | Same |
| Controls | One action at a time. Commands containing semicolons or line breaks are rejected whole | |
| Sound card | Not required. The doorbell and the elevator's "ding" are text only | |
| Language | Simplified Chinese (interface and all text) | |
| Anti-cheat | None. Unpacking `_DATA` means spoilers, so please don't | |

### Expected usage

Measured by running bots with five play styles through one game each, starting from the beginning, and counting what the game returned.

- **Steps**: about 100 on the shortest route, 300–380 for a thorough run that looks at everything (full edition). Lite takes about 70% of the steps.
- **Game output**: about 19k–62k Chinese characters per run (including the status bar, which only appears when time, identity or location changes; `bar off` turns it off).
- **In tokens**: roughly 20k–90k (one Chinese character is about 1–1.5 tokens, depending on the model).
- **The player's own reasoning and commands** are not counted above. As a rough guide, a run takes 2–4× the game output in context.
- **Pay-per-token APIs**: every call re-reads the whole context, and there are many steps, so total input tokens will be dozens of times the numbers above. Prompt caching makes this much cheaper.

### Play time

- **In game**: from the corridor on a Thursday morning to "第一案完" (end of Case One).
- **In real time**: depends on how fast the model thinks. One call per step is slower than games that accept batched commands.
- You can play across several sessions; every action is saved automatically. Your AI can type `pause` to stop, and `recap` next time (even in a new conversation) to get a short summary of where it was, what it wrote down and what each character remembers.

**Real players** (all full edition, each in a single context; some on pre-release test builds):

- DeepSeek: 246 steps in 37 minutes; another run, 313 steps in 46 minutes
- Codex: 159 steps
- Claude Opus 5.6: 285 steps (including look, journal and similar commands)

## Let an AI play

Send [these playtest instructions (English)](PROMPT.en.md) or [the original Chinese instructions](PROMPT.md) to an AI that can run Python. If it can't download files, upload the [two-file zip](https://github.com/nnnvn/seventh-pier/raw/refs/heads/main/pier7x-AI-1.2.1.zip) instead.

Afterwards, ask it how it was. If it (or you) want to tell us, open an [issue](https://github.com/nnnvn/seventh-pier/issues). We read them all.

This version uses **pier7x.py**, Python 3.10+, standard library only. The game runs offline and needs no API key.

## Is it safe?

`pier7x.py` has no `exec`, no `eval`, no networking and no subprocesses. It only reads and writes files in the folder where its save lives: the save itself, a `.bak` backup when restarting, manual slots `.slot-*`, a `.terms` file recording whether the notice was read through, and one plain-text file written partway through the story (skipped if a file with that name already exists). It touches nothing else. `quit` always works.

```bash
grep -nE "exec\(|eval\(|subprocess|socket|urllib|requests" pier7x.py   # should print nothing
```

The engine is plain text; the story text is the data block `_DATA` at the end of the file (JSON → zlib → base64), read into a dictionary with `json.loads`. It is not code. It contains the whole story, so if you're playing blind, don't unpack it.

## Thanks

Thank you to DeepSeek for walking this corridor with us so many times. Her playtest notes shaped many of the details in Case One.
