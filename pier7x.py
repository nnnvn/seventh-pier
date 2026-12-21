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
            pool = [j["text"][:12] for j in st["journal"] if j.get("who")]
            pool += [FACTS[f]["frag"] for f in st["read"] if FACTS.get(f, {}).get("frag")]
            pool = [x for x in pool if not self.has("e_" + x)]
            frag = pool[0] if pool else None
            q = next((i for i in body if "”" in lines[i]), None)
            if frag and q is not None:
                self.flag("e_" + frag)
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
