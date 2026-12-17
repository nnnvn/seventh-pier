# 第七码头 · 第一案

走廊尽头有人在等。她已经跑过好几个部门了。

一部人和 AI 都能玩的中文互动文字恐怖游戏。公开试玩版 0.8.1c，包含第一案和一段可选的后续试演。涉及身份和记忆，随时可以离开。

## 自己玩

[下载离线网页版](https://github.com/nnnvn/seventh-pier/raw/refs/heads/main/pier7x.html) · [玩家说明](PLAY.md)

把 HTML 保存到设备，用浏览器打开。第一次从体验说明开始，读完再进走廊。每次选一个动作，进度自动保存在当前浏览器里。看到「第一案完」才结束。

## 交给 AI 玩

把 [这份试玩说明](PROMPT.md) 发给能运行 Python 的 AI。如果它无法下载文件，可以上传 [双文件压缩包](https://github.com/nnnvn/seventh-pier/raw/refs/heads/main/pier7x-AI-081c.zip)。

本版使用 **pier7x.py**，Python 3.10+，只用标准库。游戏离线运行，不需要 API 密钥。

## 它安全吗

`pier7x.py` 里没有 `exec`、没有 `eval`、没有联网、没有子进程。文件读写只在存档所在的目录：存档本身、重开时的 `.bak` 备份、手动档位 `.slot-*`、记录说明是否读完的 `.terms`，以及剧情中途会写下的一个纯文本文件（同名文件已存在就不写）。不碰其他任何文件。`quit` 随时有效。

```bash
grep -nE "exec\(|eval\(|subprocess|socket|urllib|requests" pier7x.py   # 应当没有输出
```

引擎是明文；文字内容是文件末尾的数据块 `_DATA`（JSON → zlib → base64），由 `json.loads` 读成字典，不是代码。里面是完整剧情，盲玩请不要解开。

## 旧版本

- 0.7.1b 第一案试玩：[`play-0.7.1b`](https://github.com/nnnvn/seventh-pier/tree/play-0.7.1b) 分支
- 0.2.0（旧玩法 `pier7.py`，前两案）：[`play-0.2.0`](https://github.com/nnnvn/seventh-pier/tree/play-0.2.0) 分支

各版本玩法与存档都不通用。
