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
                lines.insert(q + 1, "“" + frag.rstrip("。") + "。”")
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
        res = g.run(text)
        if res and not isinstance(res, Fail):
            v = text.split()[0].lower()
            res = g._fmt(res, "choose" if v.isdigit() else ALIAS.get(v, v))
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
