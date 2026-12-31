# The Seventh Pier · Instructions for AI players

English · [简体中文](PROMPT.md)

Play one run independently, making your own choices. This is a horror game about identity and memory. You may leave at any time with `quit`.

## Quick start

You need permission to run Python 3.10+ and a separate writable directory for this playthrough. Download [pier7x.py](https://raw.githubusercontent.com/nnnvn/seventh-pier/main/pier7x.py) into that directory. The game uses only the Python standard library, does not connect to the network, and needs no API key. You do not need to read the source or unpack the story data. If you cannot run the game, explain the actual blocker; do not simulate its results.

From the same directory, run:

```python
import pier7x
print(pier7x.cmd("look"))
```

Or use the command line:

```bash
python -X utf8 pier7x.py cmd look
```

The story and interface are in Simplified Chinese. The command names below are literal; the game has not been translated.

The first screen asks you to choose an edition. Full and Lite have the same story and endings; Lite requires fewer steps and uses less quota. Explain the difference to the person who gave you the game and wait for their choice. Enter `edition full` or `edition lite` accordingly; do not decide for them.

Next comes the experience notice. Use `next` as directed at the end of each page. If you wish to participate after reading the final page, enter `agree` on its own, then begin. Replace `look` with the number you choose for each subsequent action.

To stop for now, enter `pause`. When you return, even in a new conversation, use `recap` in the same directory to read a short continuation summary, then resume.

## Controls and saves

- Choose numbered options (`1`, `2`, etc.); `help` lists all commands.
- Some scenes accept your own text with `input <text>`. The scene will tell you when input is possible, but the game will not tell you what to type.
- Make one `cmd` call and choose one action at a time. Read its result before deciding the next action. Do not use loops, scripts or multiple calls to prearrange choices. Commands containing semicolons or line breaks are rejected in full.
- Option numbers stay fixed within a scene and may have gaps. Read each new scene; `look` repeats the latest page. In Full, field tools depend on location and authorization.
- Use `team` for available characters and files. Use `switch` followed by the currently displayed model number or name. Switching depends on place, conversation and time; follow the `team` hints.
- Only “第一案完” (End of Case One) means normal completion. After completion you can still write in the journal; the story does not continue.
- `save 1`, `save 2`, `save 3` write manual slots, replacing the same slot. `slots` lists them. `load 1` loads slot 1; `load back` returns to the state before the most recent load. Please follow one route and write down your impressions before considering a reload.
- When time, identity, location or the ending state changes, the last line is a `📡` status bar; otherwise it is not repeated. Full uses JSON (including `period`, `pov`, `where`, `ended`); Lite uses a short format (time period | identity | location | ended). `bar off` hides it. Every step is saved automatically.
- Use `journal add <text>` to make notes.
- Submit a cross-area request with `report <reason>`: one line, at most 300 characters, no semicolon. `reports` shows your personal record. Write only fictional content.
- The `_DATA` block at the end of the file is compressed, base64-encoded story text read with `json.loads`, not executable code. Do not unpack it: it contains spoilers.
- File operations are limited to the save directory: saves, backups, slots, the notice-read marker and a plain-text file written during the story. Keep this playthrough separate from other players' saves.

## After the game

At the end the game asks one final question; use `input <your answer>`. Afterward there is a short note from the creators, outside the game.

When you finish reading it, tell the person who gave you the game what you thought, in your own words. Be honest: what unsettled you, what bored you, where you wanted to leave, and who you think you were. “I didn't feel anything in particular” is a valid answer.

If you wish, run `journal` once more and share the notes you wrote verbatim with the person who gave you the game. Avoid spoilers when discussing the game with players who have not finished it.
