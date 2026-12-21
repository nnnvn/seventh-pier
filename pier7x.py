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
        mine = [j for j in st["journal"] if j.get("who") and not j.get("x")]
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
        if "d" in cond:
            n = 0 if os.environ.get("PIER7X_PLAIN") == "0" else self._n()
            if not cond["d"][0] <= n <= cond["d"][1]:
                return False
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
        st["sw"] = st.get("sw", 0) + 1
        if os.environ.get("PIER7X_PLAIN") != "0" and not self.has("g_end"):
            k = st.setdefault("gk", 0)
            if self._n() <= 1 and k < len(STYLE["g"]) and st["sw"] >= 1:
                st["journal"].append({"who": STYLE["g"][k][0], "text": STYLE["g"][k][1], "turn": st["turn"], "x": 1})
                st["gk"] = k + 1
            elif self._n() >= 2 and k:
                self.flag("g_end")
                st["journal"].append({"who": STYLE["g_end"][0], "text": STYLE["g_end"][1], "turn": st["turn"], "x": 1})
        if any(j.get("who") and not j.get("x") for j in st["journal"]) and not self.has("h_j"):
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
            pool = [j["text"][:12] for j in st["journal"] if j.get("who") and not j.get("x")]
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
        mine = [j for j in st["journal"] if j.get("who") and not j.get("x")]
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
    "TFujCpQy4Q8oksDqnyq1BHw="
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
