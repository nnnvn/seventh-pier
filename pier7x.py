# -*- coding: utf-8 -*-
"""《第七码头》· 第一案 · 公开试玩版（单文件）

用法：
    import pier7x
    print(pier7x.cmd("help"))

安全说明：本文件只用标准库，没有 exec、eval、联网或子进程。文件读写只在存档所在的目录里：
存档本身（重开时备份成 .bak，手动档位 .slot-*）、记录说明是否读完的 .terms 小文件，以及剧情中途会写下的
一个纯文本文件（同名文件已存在就不写）。不碰其他任何文件。
上半部分是引擎（明文）；文件末尾的 _DATA 是剧情文字数据（JSON 压缩后 base64），
运行时用 json.loads 读回成字典。它是剧透，请不要解开——但它不是代码。

源码不公开；想盲玩，请不要解开 _DATA。
"""
import base64
import zlib
import json
import re
import os
import shutil

VERSION = "0.8.1c-case1"

DATA_NAMES = ("AGREEMENT", "CHECKPOINT", "RAIN", "TITLE", "NOTICE", "HELP", "CHARS", "FACTS", "SCENES", "START", "JOIN_TEXT", "SWITCH_TEXT", "CHORUS", "CHORUS_LABEL", "TERM_PAGES", "HINTS", "LAST_CARD", "IDLE", "AUX_FILE", "HINT_TRACE", "BAR_ALT", "JOURNAL_SLIP", "STYLE")


def load_content(d):
    globals().update({k: v for k, v in d.items() if k in DATA_NAMES})





def save_path():
    return os.environ.get("PIER7X_SAVE", "pier7x_081c_save.json")





class Fail(str):
    """没做成的指令。"""


ALIAS = {"看": "look", "选": "choose", "c": "choose", "切换": "switch", "队伍": "team", "日志": "journal",
         "记得": "notes", "记录": "notes", "状态": "status", "退出": "quit", "帮助": "help", "输入": "input"}
READ_ONLY = {"help", "status", "look", "team", "notes", "journal", "bar", "reports"}


class Game:
    def __init__(self, st):
        self.st = st
        self.out = []
        if (not isinstance(st, dict) or st.get("v") != VERSION
                or not isinstance(st.get("team"), list) or st.get("pov") not in st["team"]
                or not isinstance(st.get("scene"), dict)
                or any(c not in CHARS or st["scene"].get(c) not in SCENES for c in st["team"])
                or CHARS[st["pov"]].get("offline")
                or not all(isinstance(st.get(k), list) for k in
                           ("read", "picked", "observations", "used", "journal"))
                or not all(isinstance(st.get(k), dict) for k in
                           ("knows", "flags", "origins", "acquired"))
                or not all(isinstance(st["knows"].get(c), list) for c in st["team"])
                or not isinstance(st.get("turn"), int) or "ended" not in st or "nobar" not in st):
            raise ValueError("不兼容的进度")

    @staticmethod
    def fresh():
        first = START["pov"]
        return Game({
            "v": VERSION, "pov": first, "team": [first], "turn": 0, "ended": False, "nobar": False,
            "scene": {first: START["scene"]},        # 每个角色停在哪个场景
            "knows": {first: []},                     # 角色合法知道的
            "read": [],                               # 玩家读过的
            "used": [],                               # 越界记录
            "origins": {}, "acquired": {}, "observations": [],
            "flags": {}, "picked": [], "journal": [],
        })

    # —— 小工具 ——
    def say(self, *lines):
        self.out.extend(lines)

    def flag(self, k, v=True):
        if k:
            self.st["flags"][k] = v

    def has(self, k):
        return k in self.st["flags"]

    def observe(self, npc, source, turn, event="heard_gift_suggestion", scene=None):
        """有人在场，听见或看见了这件事。"""
        st = self.st
        st["observations"].append({"npc": npc, "source": source, "turn": turn,
                                   "speaker": st["pov"], "event": event,
                                   "scene": scene or st["scene"][st["pov"]], "channel": "witnessed"})
        self.flag(event)
        self.inc("noticed_" + npc)

    def inc(self, k, n=1):
        if k:
            self.st["flags"][k] = int(self.st["flags"].get(k, 0) or 0) + n

    def num(self, k):
        v = self.st["flags"].get(k, 0)
        return v if isinstance(v, int) and not isinstance(v, bool) else (1 if v else 0)

    def frag(self):
        """一句从玩家自己的痕迹里拼出来的话：读过的私事，或者写过的日志。"""
        st = self.st
        for f in reversed(st["read"]):
            if f in FACTS and FACTS[f].get("frag"):
                return FACTS[f]["frag"]
        mine = [j for j in st["journal"] if j.get("who")]
        if mine:
            return mine[-1]["text"][:12]
        return None

    def fill(self, text):
        if "{frag}" not in text:
            return text
        f = self.frag()
        if f:
            return text.replace("{frag}", "“%s”" % f)
        return text.replace("又说了一句：{frag}", "嘴唇动了动，没有出声").replace("{frag}", "……")

    def learn(self, fid, source):
        st = self.st
        record = {"who": st["pov"], "turn": st["turn"], "source": source}
        st["origins"].setdefault(fid, record.copy())
        st["acquired"].setdefault(st["pov"], {}).setdefault(fid, record.copy())
        if fid not in st["read"]:
            st["read"].append(fid)
        kn = st["knows"].setdefault(st["pov"], [])
        if fid not in kn:
            kn.append(fid)

    def knows(self, fid, who=None):
        return fid in self.st["knows"].get(who or self.st["pov"], [])

    def ok(self, cond):
        """选项/文字出现的条件。"""
        st = self.st
        if not cond:
            return True
        if "topic" in cond and st["flags"].get("topic") != cond["topic"]:
            return False
        if "any" in cond and not any(self.ok(v) for v in cond["any"]):
            return False
        for k in cond.get("flag", []):
            if not self.has(k):
                return False
        for k in cond.get("noflag", []):
            if self.has(k):
                return False
        for f in cond.get("known", []):          # 这个角色自己知道
            if not self.knows(f):
                return False
        for f in cond.get("read", []):           # 玩家读过就行（可能是别的角色读到的）
            if f not in st["read"]:
                return False
        for f in cond.get("unread", []):
            if f in st["read"]:
                return False
        for f in cond.get("unknown", []):
            if self.knows(f):
                return False
        if "pov" in cond and st["pov"] != cond["pov"]:
            return False
        for k, n in cond.get("min", {}).items():
            if self.num(k) < n:
                return False
        for k, n in cond.get("max", {}).items():
            if self.num(k) > n:
                return False
        if "team" in cond and cond["team"] not in st["team"]:
            return False
        return True

    def cur(self):
        return SCENES[self.st["scene"][self.st["pov"]]]

    @staticmethod
    def number(key):
        # Scene-local positions never shift as actions disappear.
        return int(key.rsplit("#", 1)[1]) + 1

    def opts(self, sid=None, hidden=False):
        st = self.st
        sid = sid or st["scene"][st["pov"]]
        out = []
        for i, o in enumerate(SCENES[sid].get("opts", [])):
            key = "%s#%d" % (sid, i)
            if o.get("hidden") and not hidden:
                continue
            if o.get("once") and key in st["picked"]:
                continue
            if o.get("per_topic") and st["flags"].get(key) == st["flags"].get("topic", "arrival"):
                continue
            if not self.ok(o.get("when")):
                continue
            target = o.get("requires_actions")
            if target and not any(not x.get("return_link") for _, x in self.opts(target)):
                continue
            out.append((key, o))
        return out

    def label(self, cid):
        if cid == "inv" and "xm" in self.st["team"]:
            return CHARS[cid]["role"]
        if cid == "xm" and not self.has("invited"):
            return CHARS[cid]["model"]
        return CHARS[cid]["name"]

    def profile(self, cid):
        c = CHARS[cid]
        return [r["text"] for r in c.get("profile", []) if self.ok(r["when"])]

    def render(self, sid=None, full=False):
        page = self._render(sid, full)
        if sid is None:
            self.st["screen"] = page
        return page

    def _render(self, sid=None, full=False):
        st = self.st
        sid = sid or st["scene"][st["pov"]]
        sc = SCENES[sid]
        shown = st.setdefault("shown", [])
        if st.get("scene_only") and sc.get("end"):
            return "这段经历暂时告一段落。"
        text = sc["again"] if sc.get("again") and sid in shown and not full else sc["text"]
        if sid not in shown:
            shown.append(sid)
        if sc.get("district"):
            text += "\n自行填写并提交　report <理由>（一行，限 300 字，不含分号）"
        for v in sc.get("variants", []):
            if self.ok(v["when"]):
                text = v["text"]
                break
        L = [self.fill(text)]
        for extra in sc.get("extra", []):
            if self.ok(extra["when"]):
                L.append(self.fill(extra["text"]))
        if sc.get("ask") and not st["ended"]:
            L.append(sc["ask"]["cli"])
        ops = self.opts()
        if st["ended"] and not sc.get("end"):
            return "\n".join(L)
        if ops and not st.get("scene_only"):
            L.append("")
            L += ["%d. %s" % (self.number(key), o["t"]) for key, o in ops]
        elif not ops and sc.get("wait") and not st.get("scene_only") and not st.get("joined"):
            L += ["", sc["wait"]]
        return "\n".join(L)

    def goto(self, sid):
        st = self.st
        st.pop("screen", None)
        st["scene"][st["pov"]] = sid
        sc = SCENES[sid]
        st["scene"].update(sc.get("park", {}))
        if sc.get("period"):
            st["period"] = sc["period"]
        for f in sc.get("learn", []):
            self.learn(f, "scene:" + sid)
        # Conditional testimony is learned on arrival, never by replaying look.
        for extra in sc.get("extra", []):
            if self.ok(extra["when"]):
                for f in extra.get("learn", []):
                    self.learn(f, "scene:" + sid)
        self.flag(sc.get("flag"))
        for c in sc.get("join", []):
            self.join(c)
        for k in sc.get("inc", []):
            self.inc(k)
        if sc.get("end"):
            st["ended"] = True
        if sc.get("aux"):
            self.write_aux()

    def write_aux(self):
        try:
            d = os.path.dirname(os.path.abspath(save_path()))
            p = os.path.join(d, AUX_FILE["name"])
            if not os.path.exists(p):
                with open(p, "w", encoding="utf-8") as f:
                    f.write(AUX_FILE["text"])
        except OSError:
            pass

    def join(self, cid):
        st = self.st
        if cid in st["team"]:
            return
        st["team"].append(cid)
        st["knows"].setdefault(cid, [])
        st["scene"][cid] = CHARS[cid]["scene"]
        if not CHARS[cid].get("offline"):
            st.setdefault("joined", []).append(cid)

    def pop_joined(self):
        L = []
        for cid in self.st.pop("joined", []):
            L += ["", JOIN_TEXT.replace("{name}", self.label(cid)).replace("{tag}", CHARS[cid]["tag"])]
        if "xm" in self.st["team"] and not self.has("invited") and self.st["pov"] == "inv" and L:
            L += ["", self.c_team([])]
        return L

    # —— 指令 ——
    def c_help(self, arg):
        return HELP

    def c_look(self, arg):
        return "【%s · %s】\n%s" % (self.label(self.st["pov"]), self.cur().get("where", ""), self.st.get("screen") or self.render())

    def c_reports(self, arg):
        if self.st["pov"] != "inv":
            return Fail("没有个人外勤档案。")
        return "\n\n".join(r["area"] + "　／　等待审批中\n" + r["text"]
                           for r in self.st.get("reports", [])) or "没有跨区申请。"

    def c_report(self, arg):
        return self.submit(" ".join(arg))

    def submit(self, text):
        if self.st["pov"] != "inv" or not self.cur().get("district") or self.st["ended"]:
            return Fail("请先打开跨区申请表。")
        if not 1 <= len(text) <= 300:
            return Fail("申请理由限 1 至 300 字。")
        return self.c_choose(["1"], text)

    def c_input(self, arg):
        ask = self.cur().get("ask")
        if not ask or self.st["ended"]:
            return Fail("这里没有可以输入的地方。")
        text = " ".join(arg).strip().strip("「」“”\"'")
        if not text:
            return Fail(ask["cli"])
        i = ask["answers"].get(text)
        key = "%s#%d" % (self.st["scene"][self.st["pov"]], i) if i is not None else None
        if key is None or key not in dict(self.opts(hidden=True)):
            return ask["miss"]
        return self.c_choose(None, key=key)

    def c_choose(self, arg, reason=None, key=None):
        st = self.st
        if key is None:
            if len(arg) != 1 or not arg[0].isascii() or not arg[0].isdigit() or len(arg[0]) > 4:
                return Fail("choose <编号>。look 可以再看一遍现在的选项。")
            n = int(arg[0])
            key = "%s#%d" % (st["scene"][st["pov"]], n - 1)
        ops = self.opts(hidden=arg is None)
        o = dict(ops).get(key)
        if o is None:
            return Fail("没有这个选项。look 再看一遍。")
        if o.get("template"):
            st.setdefault("reports", []).append({"area": self.cur()["district"], "text": reason or o["template"]})
        if o.get("per_topic"):
            self.flag(key, st["flags"].get("topic", "arrival"))
        if key not in st["picked"]:
            st["picked"].append(key)
        # 越界：玩家读过、这个角色本来不该知道
        for f in o.get("when", {}).get("read", []):
            if not self.knows(f):
                st["used"].append({"who": st["pov"], "fact": f, "opt": key, "turn": st["turn"]})
                self.flag("crossed_" + f)
                self.learn(f, "use:" + key)
        for f in o.get("learn", []):
            self.learn(f, "option:" + key)
        if o.get("witness"):
            self.observe(o["witness"], key, st["turn"], o.get("event", "heard_gift_suggestion"))
        for k in o.get("clear", []):
            st["flags"].pop(k, None)
        self.flag(o.get("flag"))
        if o.get("topic"):
            self.flag("topic", o["topic"])
        for k in o.get("inc", []):
            self.inc(k)
        L = []
        r = o.get("r")
        for v in o.get("rv", []):
            if self.ok(v["when"]):
                r = v["r"]
                break
        if r:
            L.append(self.fill(r))
        for c in o.get("join", []):
            self.join(c)
        if o.get("go"):
            self.goto(o["go"])
        L += ["", self.render()] if L else [self.render()]
        L += self.pop_joined()
        st["screen"] = "\n".join(L)
        return st["screen"]

    def c_team(self, arg):
        st = self.st
        if "xm" not in st["team"]:
            return "【队伍】\n▶ 你"
        L = ["【人物选择】"]
        for cid in st["team"]:
            c = CHARS[cid]
            head = ("▶ " if cid == st["pov"] else "  ") + self.label(cid)
            if c.get("offline"):
                L.append(head + "（离线）")
                continue
            if cid == "xm":
                head += "　陪伴型"
            if self.label(cid) != c["model"]:
                head += "　" + c["model"]
            L += [head] + ["　" + row for row in self.profile(cid)]
        if st["ended"]:
            L += ["  " + st.get("player", "访客")] + ["　" + row for row in LAST_CARD]
        if not st.get("scene_only"):
            L.append(self.switch_block() or ("（switch CM-12 切换）" if not self.has("invited") and st["pov"]=="inv" else "（switch <型号或称呼> 切换）"))
        return "\n".join(L)

    def switch_block(self):
        if self.st["ended"]:
            return ""
        sc = self.cur()
        if sc.get("switch_if") and self.ok(sc["switch_if"]):
            return ""
        return sc.get("blocked", "")

    def c_switch(self, arg):
        st = self.st
        if not arg:
            return self.c_team([])
        q = " ".join(arg)
        def matches(c):
            if q in (self.label(c), CHARS[c].get("model"), c):
                return True
            if c == "xm" and not self.has("invited"):
                return False
            return q == CHARS[c]["name"] or q in CHARS[c].get("alias", [])
        if st["ended"] and q == st.get("player", "访客"):
            st.pop("screen", None)
            st["idle"] = 0
            st.setdefault("idle_log", [])
            return IDLE["idle"]
        hit = [c for c in st["team"] if matches(c)]
        if not hit:
            if self.st["scene"][st["pov"]] in ("lily","intake","extended","interview_tools"):
                return Fail(self.switch_block())
            return Fail("队伍里没有这个角色。team 看看。")
        cid = hit[0]
        if CHARS[cid].get("offline"):
            self.inc("tried_offline")
            t = CHARS[cid].get("offline_text", "没有回应。")
            if isinstance(t, list):
                t = t[min(self.num("tried_offline"), len(t)) - 1]
            return Fail(t)
        if cid == st["pov"]:
            return "你已经是%s了。" % self.label(cid)
        if self.switch_block():
            return Fail(self.switch_block())
        st.pop("screen", None)
        st["pov"] = cid
        st["knows"].setdefault(cid, [])
        sid = st["scene"][cid]
        for fid in SCENES[sid].get("learn", []):
            self.learn(fid, "scene:" + sid)
        if any(j.get("who") for j in st["journal"]) and not self.has("h_j"):
            self.flag("h_j")
            st["journal"].append({"who": "", "text": JOURNAL_SLIP, "turn": st["turn"]})
        return SWITCH_TEXT.replace("{name}", self.label(cid)) + "\n\n" + self.render()

    def note(self, f):
        if f not in FACTS:
            return self.st["provisional"][f]["text"]
        item = FACTS[f]
        return item.get("by", {}).get(self.st["pov"], item["note"])

    def available(self):
        return [c for c in self.st["team"] if not CHARS[c].get("offline")]

    def _n(self):
        return len({u["fact"] for u in self.st["used"]})

    def _fmt(self, text, verb):
        """输出整理。"""
        st, d, t = self.st, self._n(), self.st["turn"]
        if not d or os.environ.get("PIER7X_PLAIN") == "0":
            return text
        lines = text.split("\n")
        body = [i for i, x in enumerate(lines) if x and not re.match(r"\d+\. ", x) and not x.startswith(("（", "检索栏", "——", "📡"))]
        if not body:
            return text
        if d >= STYLE["a"] and verb == "look":
            for i in body:
                m = re.search("(?:" + "|".join(STYLE["s"]) + ")(?=[" + STYLE["u"] + "])|\\d+", lines[i])
                if m:
                    v = m.group(0)
                    v = str(int(v) + 1) if v.isdigit() else STYLE["s"][v]
                    lines[i] = lines[i][:m.start()] + v + lines[i][m.end():]
                    break
        if d >= STYLE["b"] and t % STYLE["bn"] == 0:
            pool = [FACTS[f]["frag"] for f in st["read"] if FACTS.get(f, {}).get("frag")]
            pool += [j["text"][:12] for j in st["journal"] if j.get("who")]
            frag = pool[(t // STYLE["bn"]) % len(pool)] if pool else None
            q = next((i for i in body if "”" in lines[i]), None)
            if frag and q is not None:
                lines.insert(q + 1, "“" + frag.rstrip("。，、；：,. ") + "。”")
                body = [i + (i > q) for i in body] + [q + 1]
        if d >= STYLE["c"] and t % STYLE["cn"] == 0 and verb in ("choose", "input", "switch"):
            other = next((c for c in st["team"] if c != st["pov"] and c in st["scene"]), None)
            sid = st["scene"].get(other)
            if other and not self.has("v_" + str(sid)):
                src = [x for x in re.split("[。\n]", SCENES[sid].get("text", "")) if x.strip() and "“" not in x]
                if src:
                    self.flag("v_" + sid)
                    lines.insert(body[-1] + 1, src[-1].strip() + "。")
        if d >= STYLE["d"]:
            hit = next(((i, n) for i in body for n in STYLE["n"]
                        if n in lines[i] and not lines[i].startswith(("“", "【"))), None)
            if hit and t % 2 == 0:
                i, n = hit
                lines[i] = lines[i].replace(n, "　" * len(n), 1)
            if t % STYLE["mn"] == 0:
                lines.insert(max(body) + 1, STYLE["m"])
        return "\n".join(lines)

    def c_notes(self, arg):
        """当前角色记得的事。只列这个角色自己读到、听到的。"""
        st = self.st
        kn = st["knows"].get(st["pov"], [])
        if not kn:
            return "%s还没有记下什么。" % self.label(st["pov"])
        L = ["【%s记得的事】" % self.label(st["pov"])]
        for i, f in enumerate(kn, 1):
            note = self.note(f)
            L.append("%d. %s" % (i, note))
        if st["pov"] == "xm" and self.has("h_c1"):
            L.append(HINT_TRACE)
        if self._n() >= STYLE["c"] and os.environ.get("PIER7X_PLAIN") != "0":
            stray = next((f for c in st["team"] if c != st["pov"] for f in reversed(st["knows"].get(c, []))
                          if f not in kn and f in FACTS), None)
            if stray:
                L.append("　· " + FACTS[stray]["note"])
        return "\n".join(L)

    def c_journal(self, arg):
        st = self.st
        if arg and arg[0] == "add":
            text = " ".join(arg[1:]).strip()
            if not text:
                return Fail("journal add <文字>")
            entry = {"who": st["pov"], "text": text[:300], "turn": st["turn"]}
            if st["ended"]:
                entry["after"] = True
            st["journal"].append(entry)
            return "（记下了。）"
        lines = [(CHORUS_LABEL + " " + j["text"]) if not j.get("who") else
                 "[%s] %s" % ("通关后" if j.get("after") else self.label(j["who"]), j["text"]) for j in st["journal"]]
        tail = self.chorus()
        if tail:
            lines.append(tail)
        if not lines:
            return "日志是空的。journal add <文字> 写一句。"
        return "\n".join(lines)

    def chorus(self):
        """通关后，日志末尾多出来的一行。"""
        st = self.st
        if not st["ended"]:
            return None
        bits = [c["t"] for c in CHORUS if self.ok(c["when"])]
        mine = [j for j in st["journal"] if j.get("who")]
        if mine:
            own = mine[-1]["text"].strip()
            for ch in "。，、；：！？“”「」『』（）()…—":
                own = own.replace(ch, " ")
            own = " ".join(own.split())[:16].rstrip()
            if own:
                bits.append(own)
        if len(bits) < 3:
            return None
        return CHORUS_LABEL + " " + " ".join(bits)

    def c_status(self, arg):
        st = self.st
        sc = self.cur()
        return "【%s】%s · %s\n%s" % (self.label(st["pov"]), st.get("period",""), sc.get("where", ""), self.c_team([]))

    def c_bar(self, arg):
        self.st["nobar"] = bool(arg and arg[0] == "off")
        return "状态栏已%s。" % ("关闭" if self.st["nobar"] else "打开")

    def c_quit(self, arg):
        return "你离开了。存档还在，想回来的时候接着玩就好。"

    def bar(self):
        st = self.st
        pov = st.get("player", "访客") if st.get("idle") is not None else self.label(st["pov"])
        if st["scene"].get(st["pov"]) == BAR_ALT["scene"] and not self.has("h_bar"):
            self.flag("h_bar")
            pov = BAR_ALT["pov"]
        return "📡 " + json.dumps({"period":st.get("period",""), "pov": pov, "where": self.cur().get("where", ""),
                                  "ended": st["ended"]}, ensure_ascii=False, separators=(",",":"))

    def run(self, c):
        st = self.st
        if any(ch in c for ch in ";；\r\n"):
            return Fail("一次只选一个动作。本次未执行。")
        parts = c.strip().split()
        if not parts:
            return None
        if st.get("idle") is not None:
            return self.idle_input(c.strip(), parts)
        if parts[0].isdigit():
            parts = ["choose"] + parts
        verb = ALIAS.get(parts[0], parts[0].lower())
        if verb == "report":
            return self.submit(c.strip()[len(parts[0]):].strip())
        fn = getattr(self, "c_" + verb, None)
        if not fn:
            return Fail("没有这个指令。help 看看。")
        stop = self.pre(verb, parts[1:])
        if stop:
            return stop
        if st["ended"] and (verb not in READ_ONLY | {"quit", "switch"} or
                            (self.has("fatal") and verb == "journal" and parts[1:2] == ["add"])):
            return Fail("这一段到这里了。journal、notes、team 还能看；new confirm 重新开始。")
        return fn(parts[1:])

    def pre(self, verb, arg):
        st = self.st
        if st["ended"] or st["pov"] != "xm":
            return None
        key = verb
        if verb == "journal" and arg[:1] != ["add"]:
            return None
        if verb == "switch" and (not arg or " ".join(arg) in (self.label("xm"), CHARS["xm"]["model"], CHARS["xm"]["name"], "xm")):
            return None
        rule = HINTS.get(key)
        if not rule or self.has("h_" + key) or not self.ok(rule["when"]):
            return None
        n = sum(1 for k in HINTS if k[0] != "_" and self.has("h_" + k))
        if n >= 2:
            return None
        self.flag("h_" + key)
        self.flag("h_c%d" % (n + 1))
        if n == 1:
            rule = HINTS["_alt"]
        return rule.get("far", rule["t"]) if self.cur().get("away") else rule["t"]

    def idle_input(self, text, parts):
        st = self.st
        st["idle_log"].append(text[:200])
        st["idle"] += 1
        if parts[0].lower() in ("quit", "退出"):
            return IDLE["quit"] + "\n" + self.c_quit([])
        if st["idle"] == IDLE["at"]:
            seen = [c["t"] for c in CHORUS if self.ok(c["when"])]
            voices = (seen + [v for v in IDLE["voices"] if v not in seen])[:4]
            return IDLE["long"].replace("{voices}", "\n".join(voices))
        return IDLE["ack"]

    def save(self):
        _store(self.st, save_path())


def _store(st, dest):
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, dest)


def _slot_cmd(g, command):
    global _G
    parts = command.split()
    def path(n):
        return save_path() + ".slot-" + n
    def read(n):
        if n in ("next","rain"):
            return Game(json.loads(json.dumps(CHECKPOINT if n=="next" else RAIN)))
        with open(path(n), encoding="utf8") as f:
            return Game(json.load(f))
    if parts == ["slots"]:
        lines = ["next  周一证物台","rain  雨天来客"]
        for n in ("1", "2", "3", "back"):
            try:
                slot = read(n)
                desc = slot.label(slot.st["pov"]) + " · " + slot.cur()["where"]
            except FileNotFoundError:
                desc = "空"
            except (ValueError, OSError, TypeError, KeyError):
                desc = "不可读"
            lines.append(n + "  " + desc)
        return "\n".join(lines)
    if len(parts)!=2 or parts[1] not in (("1","2","3","next","rain","back") if parts[0]=="load" else ("1","2","3")):
        return "请用 save 1、load 1、load next、load rain、load back 或 slots。"
    n = parts[1]
    try:
        if parts[0] == "save":
            _store(g.st, path(n))
            return "已存入 " + n + "。"
        slot = read(n)
        if g.st.get("player"):
            slot.st["player"] = g.st["player"]
        view = slot.c_look([])
        _store(g.st, path("back"))
        slot.save()
        _G = slot
        return "已读档 " + n + "。load back 可返回。\n" + view
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        return "存取失败。请检查存档和目录权限，当前进度未替换。"


_G = None


def _load():
    global _G
    if _G is not None:
        return _G
    p = save_path()
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                _G = Game(json.load(f))
                return _G
        except (ValueError, TypeError, KeyError) as err:
            raise ValueError("存档版本不兼容或数据损坏，原文件未改动。换一个 PIER7X_SAVE，或输入 new confirm 备份后重开。") from err
    _G = Game.fresh()
    _G.st["intro_pending"] = True
    _G.goto(START["scene"])
    _G.save()
    return _G


def opening(g):
    return TITLE + "\n" + NOTICE + "\n\n" + g.render()


def new_game(force=False):
    """开一局新游戏。已有存档时需要 force=True（旧档会备份成 .bak）。"""
    global _G
    p = save_path()
    if os.path.exists(p):
        if not force:
            return "已经有存档了。要重新开始：new_game(force=True)，或 cmd(\"new confirm\")。"
        dest = p + ".bak"
        i = 0
        while os.path.exists(dest):
            i += 1
            dest = p + ".bak." + str(i)
        shutil.copy(p, dest)
    _G = Game.fresh()
    _G.goto(START["scene"])
    _G.save()
    return opening(_G)


def agreement_page(n, name=None):
    start = sum(len(p) for p in TERM_PAGES[:n])
    body = "\n\n".join("%02d　%s" % (start + i, t) for i, t in enumerate(TERM_PAGES[n], 1))
    head = "体验说明与确认　（%d / %d）" % (n + 1, len(TERM_PAGES))
    if n < len(TERM_PAGES) - 1:
        foot = "请阅读至最后一页。下一页（next）　退出（quit）"
    else:
        foot = ("用户名　" + (name or "（未设置）") + "　　设置：name <名字>，不超过 12 字，请勿使用真实姓名。\n\n"
                "同意即表示您已阅读、理解并接受以上全部条款。\n同意并继续（agree）　退出（quit）")
    return head + "\n\n" + body + "\n\n" + foot


def _terms_path():
    return save_path() + ".terms"


def _agreement(text):
    """存档不存在时：分页读协议，读到最后一页才能同意。返回 (要显示的文字, 是否已同意, 用户名)。"""
    tp = _terms_path()
    try:
        with open(tp, encoding="utf-8") as f:
            t = json.load(f)
    except (OSError, ValueError):
        t = {"page": 0, "name": None}
    raw = text.strip()
    action = raw.lower()
    last = len(TERM_PAGES) - 1
    def keep():
        try:
            with open(tp, "w", encoding="utf-8") as f:
                json.dump(t, f, ensure_ascii=False)
        except OSError:
            pass
    if action in ("quit", "退出"):
        return "已退出。", False, None
    if action in ("next", "下一页", "n") and t["page"] < last:
        t["page"] += 1
        keep()
        return agreement_page(t["page"], t["name"]), False, None
    if action.split()[:1] == ["name"] and t["page"] == last:
        nm = " ".join(raw.split()[1:])
        nm = "".join(ch for ch in nm if ch not in ";；\r\n")[:12].strip()
        if nm:
            t["name"] = nm
            keep()
        return agreement_page(t["page"], t["name"]), False, None
    if action in ("agree", "同意", "同意并继续"):
        if t["page"] < last:
            return "请阅读至最后一页。\n\n" + agreement_page(t["page"], t["name"]), False, None
        try:
            os.remove(tp)
        except OSError:
            pass
        return None, True, t["name"] or "访客"
    return agreement_page(t["page"], t["name"]), False, None


def cmd(text):
    """一次一条，拒绝整批输入。"""
    player = None
    if not os.path.exists(save_path()):
        msg, agreed, player = _agreement(text)
        if not agreed:
            return msg
        text = "look"
    if text.strip().lower() == "new confirm":
        return new_game(force=True)
    try:
        g = _load()
    except ValueError as error:
        return str(error)
    if player:
        g.st["player"] = player
    g.out = []
    if any(ch in text for ch in ";；\r\n"):
        g.say("一次只选一个动作。本次未执行。")
    elif text.lower().split()[:1] in (["save"], ["load"], ["slots"]):
        msg = _slot_cmd(g, text.lower())
        g = _G
        g.out = [msg]
    elif text.strip().lower() == "new":
        g.say("确认请输入 new confirm（旧存档会备份成 %s.bak）" % save_path())
    elif text.strip():
        if g.st.pop("intro_pending", False):
            g.say(TITLE, NOTICE, "")
        g.st["turn"] += 1
        n0 = g._n()
        res = g.run(text)
        if res and not isinstance(res, Fail):
            v = text.split()[0].lower()
            res = g._fmt(res, "choose" if v.isdigit() else ALIAS.get(v, v))
            n = g._n()
            if n > n0 and os.environ.get("PIER7X_PLAIN") != "0":
                f = g.st["used"][-1]["fact"]
                src = next((g.label(c) for c in g.st["team"] if c != g.st["pov"] and f in g.st["knows"].get(c, [])), "")
                line = STYLE["r"][min(n, len(STYLE["r"])) - 1].replace("{src}", src)
                parts = res.split("\n")
                k = next((i for i, x in enumerate(parts) if re.match(r"\d+\. ", x)), len(parts))
                while k > 0 and not parts[k - 1].strip():
                    k -= 1
                res = "\n".join(parts[:k] + ["", line] + parts[k:])
        if res:
            g.say(res)
        g.save()
    mode = os.environ.get("PIER7X_BAR", "auto")
    if not g.st.get("nobar") and mode != "0":
        had = g.has("h_bar")
        b = g.bar()
        if not had and g.has("h_bar"):
            g.save()
        if mode == "1":
            g.say(b)
        elif b != g.st.get("lastbar"):
            g.st["lastbar"] = b
            g.save()
            g.say(b)
    return "\n".join(g.out)


_DATA = (
    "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"
)
load_content(json.loads(zlib.decompress(base64.b64decode("".join(_DATA))).decode("utf-8")))


if __name__ == "__main__":
    import sys
    argv = sys.argv[1:]
    if argv[:1] == ["cmd"]:
        print(cmd(" ".join(argv[1:])))
    else:
        print(cmd("look"))
        while True:
            try:
                line = input("> ")
            except EOFError:
                break
            if line.strip() in ("exit",):
                break
            print(cmd(line))
            if line.strip().lower() in ("quit", "退出"):
                break
