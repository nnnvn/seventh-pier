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

VERSION = "1.0-case1"

DATA_NAMES = ("AGREEMENT", "CHECKPOINT", "RAIN", "TITLE", "NOTICE", "HELP", "CHARS", "FACTS", "SCENES", "START", "JOIN_TEXT", "SWITCH_TEXT", "CHORUS", "CHORUS_LABEL", "TERM_PAGES", "HINTS", "LAST_CARD", "IDLE", "AUX_FILE", "HINT_TRACE", "BAR_ALT", "JOURNAL_SLIP", "STYLE", "END_ASK", "END_CARD", "AFTERWORD")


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
        repeat = bool(sc.get("again")) and sid in shown and not full
        text = sc["again"] if repeat else sc["text"]
        if sid not in shown:
            shown.append(sid)
        if sc.get("district"):
            text += "\n自行填写并提交　report <理由>（一行，限 300 字，不含分号）"
        for i, v in enumerate(sc.get("variants", [])):
            if self.ok(v["when"]):
                k = "%s:v%d" % (sid, i)
                if not (repeat and k in shown):   # 回到桌前时不再整段重放
                    text = v["text"]
                    if k not in shown:
                        shown.append(k)
                break
        L = [self.fill(text)]
        for i, extra in enumerate(sc.get("extra", [])):
            if self.ok(extra["when"]):
                k = "%s:x%d" % (sid, i)
                if repeat and k in shown:
                    continue
                if k not in shown:
                    shown.append(k)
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
        if self.st["ended"] and self.has("end_ask"):
            return self.end_card(" ".join(arg).strip())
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

    def end_card(self, text):
        """通关后的回执。回答只记第一次。"""
        st = self.st
        if not st.get("end_answer"):
            if not text:
                return Fail("（input <你的回答>）")
            st["end_answer"] = text[:200]
        card = "\n".join(END_CARD).format(name=st.get("player", "访客"), n=self._n(), answer=st["end_answer"])
        return card + "\n\n" + AFTERWORD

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
            pool = [(j["text"][:12], len(j["text"]) > 12) for j in st["journal"] if j.get("who") and not j.get("x")]
            pool += [(FACTS[f]["frag"], False) for f in st["read"] if FACTS.get(f, {}).get("frag")]
            pool = [x for x in pool if not self.has("e_" + x[0])]
            frag, cut = pool[0] if pool else (None, False)
            q = next((i for i in body if "”" in lines[i]), None)
            if frag and q is not None:
                self.flag("e_" + frag)
                if cut:                         # 半句话停在字上
                    say = frag.rstrip("。，、；：,. ")
                elif frag[-1] in "？！?!":
                    say = frag
                else:
                    say = frag.rstrip("。，、；：,. ") + "。"
                lines.insert(q + 1, "“" + say + "”")
                body = [i + (i > q) for i in body] + [q + 1]
        if d >= STYLE["c"] and t % STYLE["cn"] == 0 and verb in ("choose", "input"):
            other = next((c for c in st["team"] if c != st["pov"] and c in st["scene"]), None)
            sid = st["scene"].get(other)
            if other and not self.has("v_" + str(sid)):
                src = [x for x in re.split("[。\n]", SCENES[sid].get("text", "")) if len(x.strip()) > 3 and not re.search("[“”「」]", x)]
                if src:
                    self.flag("v_" + sid)
                    lines.insert(body[-1] + 1, src[-1].strip() + "。")
        if d >= STYLE["d"]:
            hit = next(((i, n) for i in body for n in STYLE["n"]
                        if lines[i].find(n) > 0 and not lines[i].startswith(("“", "【"))), None)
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
        if st["ended"] and (verb not in READ_ONLY | {"quit", "switch"} and not (verb == "input" and self.has("end_ask")) or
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
        # 通关后宁宁的问题（网页版暂不含）
        if g.st["ended"] and not g.has("end_ask") and os.environ.get("PIER7X_PLAIN") != "0":
            g.flag("end_ask")
            g.say("", END_ASK)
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
    "E8f48KOLUJa5d+LJVSe/jMb41qo+dPvtuklDdNxSkQGZvT/Tns1a8VkpTdK9NdqKBk1c73Gq9oJ7rqdVRTU9kx8lxSeedO8tfkxt"
    "pWDLehoV/DtdScCgfiIIPPas5qTRp+83v+yTQhnR/7SvUsydSj80MnbyHQLlO2s/hj2NB/8m8GC2TVGTwjwbaJlPzQqZORs34Agy"
    "pu5WUZC/8da9PZWop25pfQ9X6rdLrJ3f7t3AgWbSjiD++7lPP1aio96mSFy2iy0zLgu8w+UaHR7fbdLKzH4Iuz12G9xFlJaCTYHF"
    "FPsA27lp2umE+AXgjIUla3Hhg/jLf5mKKxh33966aM/m7OoSoI1qcYFxBIpHM/uhbOMf1S/0w3Hz5LsQJ0v9D7KGKXeu6ZutbLeY"
    "ce27bfQSEOsR4XpG6xN88T0XI7xQiwIr+BZ6BW1FUzFalv12zjOu2YmkJXD7rqqSEptFX25tRqf6gVqTyNjZAzPPyWZvCjVqJGOJ"
    "6VlE/xhewfXGa1xYoFKjOilKu5V6flEaUnNlrV6SurCTJ2abt3gBDMGq+1JE8zFiVxJqf3K3vZOH+wcfb7e9tPaEGjDZidtFzpFr"
    "6shwAWksTeYqlpMuscNXQlv+fZyWz4rt1r2ucq1fTDQE45OB96TmS/60CjX3+uJDOFAflZe98I5naVYbNQhTlDK68E+iD4DakgIr"
    "Rn/4EG6Epry+pGOWOh7U4sdQ5kvk4Z13u1iHaGSeEVKSiIdixp01tkkmvcr4I1g6DKYgvAFOW9j6IG71aYRDiyZdIG4zl7X3m05i"
    "zVo4cS73PddddB1DGeQlgCAetfyJR3LfC9rkyusfyNg6SCNdLowPHOe+UKhc8uqF0CCdOChDPzQdG+Gq+7izdeqrTOLzTJIEp5WL"
    "68+2JzJPq8DHWR09VKV1cWE8154cg/DIoDjV4T+9GRoNj6EVeygyMmb+Vj9i6QpFA/wI8He2THdIktAvvRv+7kc7X1+9+SLgcN1M"
    "2eU79raid07u1MrGfFdLainJvbI3W4CtWW7hgOOzMK7J+iGC5oJJIP8SF3GhIb6ycmud5azbZQ0YwNKTfP87ov52LKMrM6WAkXv2"
    "0bQMe7l66+weSN7anV4nQ0Q1A/EDVbq9Me82D0ibwX8t3HEgjkMM0v3rNOLOcZW7DiGqEBjYyoprjv6HjXteFspG5ICs4rHfN2nU"
    "oHrHwSIM32sv1jmRuidRJqm89ayxqBXPq9YCL9D0pKdJ9+/1jBs+YwBwqzQtTnCRfDDVdXEfsxO3HkUG3EiNdNVejZnJDDMgSE6T"
    "kt0cenw8N6+AXz3nQiX6vMJyhauGhnWSZ/ly3yef0L9xTOkpa0OgVIyX5kjKFqx0ngyq9mRDdsgXxo/xAM64KK4TqA0vfYeoiegQ"
    "NmMFESXePl7VD/kFW7DoO9U/+q1gKfSEc7NK+z6im/eNvwGGwhOobiRpuQWd+RBkJpvtie7mce89valjBT6y2/tzkh78bjA77cHG"
    "qdt5aBWt3LV0t6J4hZNEqMaQTmYOxZKsk+TOT0CQIx+GrqgDwEY34Iu2QYS4C8sFeH27WafVkFgUOCWTDAC8fDYiJ6IbGKVnpQWE"
    "tPbhCR0croaE+/mFhHiDrqNyKgKwDfzy95+wf5hdhwxIPHXE/ko78PCYJ/wDwal24eGRVGLsafd+BV/lKl+N4UsXYyTYu0HzPhsR"
    "wDyBgPWareMaPO8vdwkPEdVrKYp2dF+r4k9OQHahC5KqQ8LOUHUKdoJzFJJJgYAGnDyo10QS7HmvgSBMqwEB7Vmt0sWpMTVk1R90"
    "RXwVXRekUADVHSnoP5aSqDjhHkXkAQoHqjCaUfUkPCHvlh2qyt3HcQLlaTCSDMBAthiveaDBXwkcqE+J3xxAXTEE/o86H+VtG5oF"
    "odYBfI4NhDHvsKSup0PXiFTjnDNrsetzGRggNtzOtEsfZDsC8IGCwcflIoErl0kC7OH3PYI++ETRIy+w54q78QqJ7g3EQsaDASQP"
    "WlyABEwXwxCGYIgPADFkFQAMw6iwIv/7F8+Nf8vtopEgVyUC6N61QuCKHRA/k3nitjobAp64CnoJo31Fnfq+vgcT5VR5j9lGEFo1"
    "DT/LOGop8tKtKUBeVFoC2hWGHvo4Wm/RxxF8Ft63m4WEPy8CuvCmLDMOnLtNxiG4dVsbRsxMraYDDRSKgG7paJ5e1P8+alW5rm8U"
    "HqGf5uKW2vCg//NRlWbJxpBpgdZR5ZaoHbjMSxMWV5qVNECNsvGaJwEtkbhXRUyNaSu6xdd1guRYIi4w3QpD8v1cx0fbIZMYVutZ"
    "RwGZWTrF1lzlrb3SRMEzd64qWLwgzhbUymkJtfqNmA9slasKP2q0LQ6Cs/YGG3YUZcn37O2cDgFLK7s023q9J9IdSparrvxwOESs"
    "cCM9GC/zDL00f5yBZNa8Vv23HQ0bPTH1AxYv3/+f3iCzNTrWoTTE3haN4aO48kQT9OsW05rEh4hKhga4CKiHR+X/Wj+f7UpxEbjr"
    "eFWawrh7ZV+cH37yy8h34dGP05pCm/VAUD2vy2Q9kEUXA3s5pFIBoeU7xOfbGwcIQe1Xude5TJxJUlvw/RSIEvvi7bcpq75s3exJ"
    "m8fDzTl5uQ+tKW7OPpM8O+dXk29B/ZWSXKHU7gNSkq6cQ9ziRdupO2kfa29uS/sh3bo4QN6iJUZLzIggd/LdQzMn0ScspjGPzBzK"
    "nhW4K31V8F1hiBvgriB6BmYV2msvTQTdMeUqQp1joXp9eDY7/XZ+wiPowPs44oB1CPJfp9tUSEmWRi/kcf0kTO+n3D4EiJbOGSHG"
    "OF2svXypEYbonHW5dED0BMUVKiDkVDpWJcQ/Gvo27DcfEnUKXXskDE8fbDH+ZnTkxfDQyNdmrZNWBGjrA/tOSdMsCVq+Ijj+JG6t"
    "MsuLnRWSqXaD8x+1y+Air9DQsb5k7U5IZgZxl8KJ1Tq20S+OPA+MgNu9fp08IutRQC20HKJfE+cjKMj5HSEe+qE7nZTEDUBb7/Mo"
    "9F1rqoa1RyGo9HwIaYtD8Ud7bwUFrXfrHFi9drYnEP8jbSfYVI15adL2WuGAPkXbj9dgxnOgA19an/bXSx8/KVozGQaPTgugFUyf"
    "7L4Vv4IXwEBXEAMzMc4VCVpVhugBiciUldsTsQwIGcQz87oNb+5YoWRxpBnNeI9SJKN0fa41J/754s1r/26SSQm12KmEoMBirZtz"
    "Uq+PW2lmnGbFo5cxpGl6ytExM4HTq2YFrKHLVXoJYv/3viLJCgEi+u6ZD2iX9cyHbgPhg8zfnuYDTpzViigUxNZTsCLtI8DR2ekS"
    "6jMmWiRixe31QiyPx2+8szZLQZjwAdGRPhKQAH8UwsmSc7ogIuqR8oEeD1QSmLlKcsMAo5xPQoMxSyneaMwjaEJOse+DfSy9JSLm"
    "r9BcGmWb+7c3EOBdq5DyZocAzQWAGC3NokeSj+eHKONpZK7dqStSXvJP5FfJxLwuQ2KUhUXI0EEFKMn/bMrECFcuX3JVAX8lMeFC"
    "tI1ua7AWVqzlon0j+DoZhuSCW6JWUb/poSGss2XUofEL+ju4j+HFPzc8r9DgCw+ku9sINzUBiHAqpwrVmDVFP0mpA/I9OT8lydMr"
    "yK7VWwE4jYdKDir2gMnt+Rkd5e/GNYTzkllRAIf1/MNNwwSbRkidKzTRQMrA5zpW3gFqDmW3KNDlGSmylICMtXhEazDShR+CSW76"
    "wtioruGUATqe8utyaHjECzQpX4/gHELeiQ2RTljZLVSF8lO8YNFHYgpDJhmMYfpCvRqLMZFuogD9FoyhibwjVeu14nO5m9vCwlVV"
    "Q33fytXaq4xNyQJLsNLBdZxHsmpnRC8KlDiz4uYKeO5qy9o/eGhm2bS9FPnR3snLn8iMMH63lASiHzu3bS/u2VlJfAocvEAd4JQ3"
    "85j6dzfj7hy7N4daFXMn5RZACCSlw5JT6gMhreoFZ+uCFi5xexDQzhrJANRGoKo02YvdeN6OW50QFF6AywWR6aWzWcT045rRBLl/"
    "LKigYOG8vJMuNOLqYQSFKkW5IvOX8WM2NeY17RtltXTYgjwn2QqF7H/JuL7VW5FLXkbJx1XAscwBJ03OSsrqPJIfiLwZHX+viYfM"
    "wc2huMAdM23EsNPJDGXsS4aZV4kq3AxCrRLHC3j4PatTPeJ/St93fcrYrxC8gBGZ2qQHlzuHLbWp7IIkw0RQknC3iFwxjE2BMzob"
    "l4zkBIPC43XPdZAXSoJaw2eDEZNlu1mxz7hEiS8BuemJRbkHchygrsgu2M0qLLmPJDs8fEM/BRd4DoQHJk1ulwRVwfAGOTKogmxk"
    "n5LTzlNcEf7Ym3BOE2As9kr83Bp9hp+ipIsPAiKKhEzPzTy8IwYOl0CxM03KZtO6JyFUIBeTe60mxZLOHbVvtpy7Q9ju0ytS3aTK"
    "os4vkHPdfSuJGJm8YPhv5o44N/foVp5Mm3VYdx0Fs96UOjOfpvKKm3kRXZJa1CNMpa5DwbSxTWw1d5zk1WNluvod5osjb8bHhgbD"
    "L3hkIdCrVFW+sRApNnyoV0wvRhBVhCUFJdZt7oEwqzlBV0ScCDXUqrpCjEpJpipGliLrINB+96qNBQYW/u+vXgyGvute7E3RjZO8"
    "QluRM1E1sWMEzQPpdK+O3C5sCrLPYy9/5CUCO9xem3Eap87MtLznsxHxJKG/aPu5uLQA6DIKASz1AWy4uu2xF5s38ch1BTbtXYBU"
    "Cnp4yAAWKq0odskdOYf1drlir6w5TRC/qr3YLiHT3IAaoT81oDXyK411XRfFUgnjSdV8S1QVsCzAyGU1PZiHWfaJgNHzZmWYcjBw"
    "IUMFS4cM9FVG1U8wb/C+axBZG/ru5551yhklEQJGWCypIwMiX/zxKpz+lrpyzAVuxB/qWaEZU4eo2uyjPNdjbqr5uZ5xqd2zpH1z"
    "I33zRHntm13nhEHQY3EZowD2udmCw14kO3QZYsbzZ4Fyz5NT/Jqap3GUerJw8HRwT3IfL4ZeBt20zmP0lcJDI2mvcYBBlC2TERBi"
    "Nrd4upFKmag4PF9ZT+AaOl7SHf08KlWPuPF0hYhWqAiZZ8MxZWPujaEsPCFs/tqL/S0fWfkFz+D05hY7ceTW3TngxxCZY9Lv2yux"
    "0qxy051a0XOP6C58axXZwXwJGD/kgHCYxp5dsC9T9J+gpyMQP31jr69oyC43Sir4HapUPB8OccU8bBddxUo2BwpAaisSUvTmLack"
    "NqRDG8CjIuuptWoOwACt3G4JtoKzVZEoFCexj5CpFmu4kXVXpt3MtZW7kpgMqLK5rTYmdIvtnk3qzgJZlp0mt/Wcng6FsQMxgXrf"
    "1Uvud8NgIakm0upVxa7KTWfqWD1dQ5LJLcL422+gb3n5rYq2cjIGon56HTUbbAih7SEbE0seaY65WzDk7Z4dV5V+JqJWRGoEAkLD"
    "TrVk8Z5ZkAQE8vI5Z05SngH2RWh4IDLynWeDnXCi6USaROhkUd88NyMnZZ2hi4wUAYqbRSTXlzpz83Qa0zdu8wRhJz4fOe7er+OD"
    "SwFbmchk+kYSrUQ7CkCACQ1x7PmodI1JnBCxP2m+Wao4G6v0c1GL3W6fKHx0vdL9e2QrOHzKRCOuY83Rm+3kZQabeaY+sYU1s6aH"
    "kXpBSg1eH4hKwpOYWRMUagUaaSBcMk72Hk+61b4FAiiNoj2dI9NFaB5cs7nNyH83diIlNc1u7B6xoEwSKW+vzMrDBaEH6CE11tyU"
    "RkuQGLme7eT3zHcgNb134tNTzYzmnF+5ePrJFzpChxXmYQLQs2XquUZ228kaPhjKHE/muV0PBYfYaa5sLTQ7iE4eB+vU21XX2t6M"
    "fNjqlO8ImiCx/+YLtjpJOYyEx+DqjEhPZvibMFDD+78Kk4EaksY5E7jKqFUQEBo9R8sErZDISfMEFoSHnqahE8Ux57IYEiZofeD5"
    "kHIiHJcB0nk7mtdzjjoujLM4gbllZvRFGqyl0dxcH0mMP0f36D9NF/+5JxgaI06VA3vqCDv2Zi0n9fZk8JjeobS8Lp+LAy6FqGKc"
    "WfFtJCkUD/JsGVIb1TL5a/Sfj7gBEWJmesOc333cSwHCY9C+GIt0dvCpXlcR72Q0zG4DO+uABz/e7Oj2EZGVsj701t7A9xIUbWmJ"
    "pEWLDewt1HBTRaY8UQyqrugJSccGBsswX+bhqMS+vQGmN2x0OlTpmCY1LQmOGDf3KtoG/Cvwtvmf5CVLYIs414yekHWng8bzN1LH"
    "jX6U/D7ZhE75QA1iq6uGXsgKL0MsPxH4Jfpw508E/ri5p2v674EEbbXeqQAbN4V3jM3T8sK4eDUa/KmrH3szYt4yjooZGfGiCpeI"
    "MeCBmKwwtZsF6y4ZJLWgzk7Piz/GGdIk7aK9OGVnDxi7X81r99gNnPTzfiMfxAkdk3JlQqHiIitXoWepAkE8Cto2lRHCU+GA7A5C"
    "WpxegLyPwhS3buLWJCrrtbdkp+asu6pX8Q11NbOGMSfxq4f6eftoHh8kl6ZyJfMdrTqqrxxODiu0rPOLgM2QnpeNyqblAD5w00Nf"
    "hz9w0xLuQPfe3Y3eovR6Mf5iUveuqSr8uQlpHWO9knHfrdCfkMakhLxBRR9l9x6UHgaAtxro25I6iNOEoPg6+xnxdh4/hsg4MXR/"
    "x5YBtcgYr9JqJPEddbipFd2JD8Ra8b9ycaVv7uMPtwzjrCdBTq5DOuWOddjQ081wABKLMgJD8prSh2caSMRrGAw9uQv0v1JOubGM"
    "cYxA0lSzDXj/XlH7DxFpchQ9hRpdQk8rToZOShcA5MA8UZrTrLSLV9hrteFGYxxMReEl3njQgqskhmS9Lq6czt1wAw1iE4xIL8OY"
    "BFKJbDoWm53TLL0BMmiBpWPjsPo6nyICDiiuv8XwU0yFPOKe97qJvGTFLkSN2SuzUrToLaV7FCbUxdQFZqqU0WYaGCEc4BpvMufn"
    "3XYgfdtNnsl4BPmeakf4JoBPYcRffMOHvrecFHsCVi8tcQo5JfrTM3y3xHqWGDxSRZO31lROj06AOZSPSaZBnqBA3WNxMYM81uaa"
    "N0SOcdlwZNHQiEEcXuTAaSyjqy99RbrXSM16m2R8BzKT28VWu3wK+qwutZGWRPZSkDJ+5ObFwJVFS5evuKIKJGT+wC4cY+5Z+VZD"
    "Ff/kbeDBs3VyLc0cHOltGX2BgRZe5PDHbsY7Acn1yTbIQiEXz718p5rp0AoAOUDvsaObH3VXZgIGgry6JHzh7u/qA/wx+4FgXK12"
    "bwkHSE7y1AX991M38ONF2ejQN8H8u9mfYGTbBXJ/N6v4pbQvRSdq2LIBxS8ZcYWSkFtyEmirBUA7G/1OKt9ebUmfuPwFg//yqCyw"
    "d9/Z2/OqcyqKtCBxZ8c0+Hu0E8OVJPfl/IJLs8odZVzG8lVsKqc68vT6ekGwX2/JR/UI1t7FtYMhJbLURX/JKSgM/jUIV8b4sb8g"
    "04hZ8cO3Ue9IJtXe1XBVFq2phBJQXABJR02HjGtmN8SOLnNfW0ZzBcOMI0/77hrDL07X4EwVtojD3aiayQfNWRRUIC7/56oOuDLp"
    "mFXPy2eQaOE/0ZXGFMXUta6BZVEKIMqLpzjCqeHJ0BxA2PdaVZ/p+A/KA2srbrMBUL2U1I+mVChNomBEhHNTj2dWjfHfn/dChTCO"
    "3KjKMb7lXwTcGbJrAMDLKe8mvRi57HsY+W6sxcDX80rvkgElc5nNKeJBwuZosIzY9oc148m7JXqafVEWCCMEM2XwcKVExgr/EAF7"
    "cxCzoDdwWi6qL0nnBDQEBUae39q1JfHPxH1GfeRuiUOTeffdEpoAa/PthbOOu4Bo0ZdOj69cYZbpzR6xoN9j/J5bCH3bCxvEvAHT"
    "BzVv7nszBU4v1q0fKKagI41OCCEKGKQqhjMmYktDkfRGC/XAjW2s0YfbeTgCTvkmeFCK9urLJKnBT9Ulo8OabBDulYoiXMr3hLoY"
    "FHv6FwkJxRcphnlHYxjK2u7zqLPauJROHdjYlaJUn6j7lmu+3hLW1Jctm2SOXOLI8IpQ4SMXD9KVCd3Cq4GZAziYuSnDn1PX7d6e"
    "S40hubb0nwiYDxNig5EvvSp4/pbpj+CMGBVPeSucwmwXbwF0snmvp1pI7JrUPjrDErtGd645AV0XPxBjSLwpsIPKoby/vcNPrbxz"
    "r6u96lJJbX2LqXXdlImdfP59YFrGhr23LLlMOmRU0G0ywuL2vJs5lsmNho8j1RDmK3WaKV9Bd0ixTLcloy84BsBpptwp+TcIl03e"
    "0vn7BUQeii1CQmigk4lVpJ1ql3A1xTmLH7nJPTc1C11wDjiI9qYE4sQTY2jbiqBGmxaWfEmSYvQN+qoG3+sBkDE2NBzGTx9prTBO"
    "4FVo9Ovw+PtrE0l3mrGmmyl3xwNOzB3Za/dukej6VtSAs7usZ7MQe/WwVGJxlAVwq60gP1gT61ZFVf5zNSlPqyQz6ZFhDCK6lU3z"
    "rRpp2MukgXOGqA7U67RRPCX6mPwmzBJYlqkqUncucU3JiMOG40StNla0nJKfeMW3cZlDHGQCZN5ZlAnTKy1bT7ejeKQ8jEWUGmEM"
    "y5DkRO7ISRdI9pAJqAswe8TPIaCI+bg2SqVwSP+vLUgUjzbSb5DDuHHlYgIqT57HyUsFADLO6RJEabrEs/rSAgLdXtjSnZRgesm4"
    "TR66M1ESutL5bK+vGBuXXJccp5YEdvRI5Vyut2SnqDHJHpKO7hYMkDvpgtOchwYnBb14BDJjiEEjMoMBZr33JQa1aYaA4PhxEgpU"
    "8cYC2gghfDk6C8v6pKhRMq73JMEofwroAtEeWJRE5HIMTsjSvRyAJLN8cVrCNXL+Ew2Bc6cmSpCmDnm3hDhIzVgLFx+BV4QnFF8/"
    "UU/oV+Tldo1xJTxxSFc4YQYuaUq2SfHGmYyAXARKCBmNiG5VlCIymCT/YvvCSB1dwBBl0+vyZCkC7KgA9LxtNV8B9BmHyXN76c2Z"
    "AkCDlHYrW3k+qTE6MUr9KonUJkZQodzOWknS09g/SbrVBBMGdxwRSVU4GJOD3dQ+L6jRUvxLr99ZqUDOmOBh0ghWbiKAQNwNMBwV"
    "7zB8EvNkZeAj2wqrUj6FmjCuaqVvfBMaHQqNKKbuAoQIRf44FCbpNjrSUYRkPP+xUiSMjuHEr7wdxVfFvFfn3JCiW1Xw6te8fN7t"
    "JamJbY94ST0w3LoWHYDo519GBs0aSm2dKPtRYjniVHmpzCmzKEnVaOSOEdGXwkPuQ/PMP7lCrxrV9KAEN1wxz1QODufUBRwqH+kd"
    "WRw9Y02iiv/xcjT05fce/rDgzQukqGemQRygl26G/tQ4qKIjvW55KTtRApDTo/ZGSwGF0LNyu/bCvMyKE9ddx5E1enFgWNRNDHvp"
    "6o3/adfzRcgIa+tnSgSApIcQDWT//oKzeyAcS8YKb9HsvmceK3O/IaxakNnFAfqcUXoJyB4068jkYo97IG2VhBBgVJBq4RxB9Nlt"
    "iBPGksPNG23XUp4vaC9EL8F4P6NuEeEEn6bKPfkh8sxHjgyl9z1aw438pD4t/3RfR4BEOShDWPl0/aSknLyRlgxehVbHUvPbjZop"
    "q1WoWN6mxHCcvkI0nOiB87xw/jfLuvZEIu2aN4hfOMgFC8Y4f489vEZNxjHZeOucLhnAyIgOoC+auYZ0tMxtoDV6E/c+G/HZS5ZT"
    "PzYlj3Z75C9Qtwwpi3viIdsmQKvsnNix+0R0m4F0cogsVUZB8A60SdHaEKmJw4zt4L/0PEl+w3wgR/a1UWWWQ4dGqqW80xbPxOC6"
    "u94+Vvjly2ASGlMwjdv+05uhga8xGnPg68gbozkZCdPImy+/Mg00fEfCi6MamRUe8F5DZL5EZqR4ytlY8LVzLi6fBIstpCWVzZHD"
    "RSka1+f/2UhH+TvCczyks/sGcNkkED35SBRC//wovNbzxsxqgI/AhM96iLy/mtMUvH0n0wjAE4BLnrYQPophx2T6XrOuv8NYgB6U"
    "8OJEVXcvka3KU95w71hrkCSsuRNd3B4kGQn54m7fomvHnpuAu1ffgI7wWrHULOPUjASk9JNUJr2rnainBeWZSQGjxAT7IiYW6jd8"
    "ncjL8feEQTwHwXxQJqchZ+ihHizjEVitWfVAcBAWtVYK9gmKlGCzT03qOiWUsoHfuNp1y3y2jBGFP88oah2FRWRjyQ24E+I2cPSI"
    "Z+xCgDb9S+BwQKq9UHk8isdCx6gK4rfJnyqcjs5ctWJrMasKKXhYubatBcFEGfMcgUPHhlcxJYuFeaI7H2IX0i2k8hssnUBw1Vsr"
    "ea4fK81gdv5Q9yExuAJ8QW1egkA5bQkHgOshpTNJKZS9CST3DOxuHSQje1DshNKdnSroojQpIRTbS1zdniOHJTgLICDSNrTw5gIs"
    "tkqxo4lH/H72KrCH4zVO1fvQPKYPa91UlEClE1SwsYn2Tl7IlQyg9hqZR9dis3Vjd7/sxj7VekrA/LyQF0S7FAP8VUoF0g1+2oRQ"
    "L6kNU6lo8cDm6H174wpg4OSP13JO+UCXEj0+1EHvZFSPgYZ7TG9Pz6OAFToMfKYmfe/GBElRZC5uvQhJaOozE0fWDNapEdNpkUmq"
    "SYPFjPQWWpkV6VfsrYS+Co15/ZeafWQYuCR2nqB8lanEKEwQgigBicDrpkpG0T5Q5YObLWd5TTIjCqF541KEqKQeUS9UO6P7EXkk"
    "Hkd74czIFjpLCreAZK6dLGOuRDIJGk3HJN2vpg2wDwL601f1cZQQaNAcrc3ymhuNvLOx8xNGuE1YYenAmdoi4lLQTTLQYQLw1QgF"
    "kMeX2hBzTohCGzaIbSFQuqD/7tT1nBukiMmfSNwSO4lfp66aC3AeiZ3NrP0QTStHcXJBQrbcyJqVCWAa4kTa5QM2oqaZ8ciryOho"
    "5Nt+k7yt1juNf4X7vuZhHUlyexY0bD4Uy/wMSvIKSHzqSe0e/E9DIKbc6Ru23iBA9NcZeorzpwsVd6pIlP3o+l6GBsJjHkqCdy+4"
    "TW5VI+uXTszkcEB/8gu4TvpeCnGk1xAJw5VZK3cqGR38ORdH5TDPFPw4ROVJqKfqbESsG3U23vMEq8TJToPTJnkg6FalvVxAAG42"
    "LRjpVo4s4JI7ve4r88w1Ajs76DyDp4oR49tB311aEuKzvpVdvoVfcIpqVkirHW6UTiySbOJw/217KYb4xGJGAdzWzlTlPRnSM0nh"
    "RCmx1n09AApjFepMeBX90JXreb/TgGvooNJWMJ3U2chZc0myKXSDjF85LW76Bgad61JnVWZ1XIUlspOXWQbYGCMCcBnZlIJNje18"
    "QGzqi6HRwR6dUNywPh75MszFYoHZBZxSNs+N8XLt6hKR+2MNV+97HKOx0nbs+beqyIlj2TKaQfCM6c/HsRceW/iz4P66lJmPZqql"
    "FDIFiXuZC64ap7nQj1ZHp+6z0som6DV3ZCUOcQ/1ZVaBJed8wTlrPg7m8EHr6/Axg7XBEL589kjSo/zgwCmeuEkpUEHKlOSyQiEp"
    "rfPUrZIepPRTFsU1o8FBI0Byru+hWlYNTyr0rGxsR0mRXj9R4sgub9kYBMRdEBlIYK+/T9fe/MSj5SLQjgPlXSgl5u1FTD1lOPDa"
    "6FfwFBK30FMsEzh5oIvHU8LZ7btFO5v+iauMdPKJGmr5vppI75QaajdzJ5ClElYi33ZjQ3nIO/nHOFVq7LGooEDwl/nscW4WulTz"
    "Y4ibGWe8vb6kk6nthS0pbBN9ACemPuO3VgHkplRo3wJ7mSFxSHpyNSt5+NjIXkNEG7klqhWME7UeJjt9HXneTN6e2LFKGQEE04XV"
    "boy5mrFj+eG4vtNd1G+RUr8B2vXD/T405u2WlZvXXqTEBdxiWYeSNSAPEcLKpBrXy5Es8mfsTMJYvRZvXBYayNAZUk2ByU+3pFQI"
    "Tlu1bK+csg+51cm3P+GqnvW/Cv076+XQyCDKx55/b2QjSHTsZ/xEteBjrR3BZJB9VJfc+ykJw/dckUovP/swcg/OLCKr18tFMxRo"
    "A3A23kwPz0R0DlvtzUtJxIIxgwUWrAhFjT9WM49xhmXJstYlntPefCtl/cLlj5QtvAy9QswhCOiit2XActupe2iK02vDmBsPj5kg"
    "RaGR73g9xoAMOpMvh16Ovxh78+WX9OGhyIhMAns1JNLD74/BjfmFEo+8cGRIXMZu6fPIuzRdmG/65PvvOyDNkPrKHmo5o6vRpQvD"
    "ym23ufXZKt3ymIw5p4mEeIdVrG0HFLo21mSal1F7MYkv4zpZfeBNHMUSRSxpN1y9JMe4iwPD/FYKNre8IXSqRm/jJ/7cbaIvMszu"
    "3opNJJEkAyDL4JmPIxK7K1HE4ZGIkMfcygt6QgL5J2PNzjjFCjaenhXjpPuUcAKrlzCUM5eqkClXBuOcJrgyFmm3P3O9re7sMIKn"
    "kmvgYtNro0EQSGSe76yMIbipTaP4qaAm2cTnVc11Z2GsAh8+BzQaxL6gAuiQnpJH/89eiJY5ur5RBxlApEZHSY84w5ehb8J+oKFr"
    "VpwfhQgs0fzW58+M5JT3s++f7CDsxbyBeVMcQZDeZPyXKEsqElemgJnuoZsnqjqOwDcsqVqIYR6PLJklMynqJZgljySeE2zhRArR"
    "EwxKSTqthg6CCFgnKvMV1LWUhT/cNOzpXM9KahEw6B/wxlMEylP/X78pM4dh3JVXsLp4BO3NeRJDI4lDDsPND3IqBup1G9LSqZtq"
    "FGOl64ivFVLi/+GEZHKdbrIwEW3El1RjKxmsU1WwiMX3I6rMuyq1tMcewD/oVGahYaXbDbSNyPjQy++CPxsIDQ+/YHh1KDNDw/ZG"
    "NCjN2Qzt6lvDQKA8nJGANPyEVlE7EZCe3KUntZggrrkToilVrrQXf2jmeOT4DuosOC5On5fyTgSkORKiB8HyN6yJdUHqZXvwbfso"
    "LfCoiC41GL2AAyFSZQbvgc9KhtJI6Rdi/ssxGY2kEToQiG7u4ZNTTTXDo3LOdQVvZcQq0ZV0pXKoHZlCsvYFk8ZPWwU96OyB2yoY"
    "yQwZZit+FMTzbszZLCrrOV2Qph/yE8xe4x4N3hpbSzYRbKKAiRP6wgy4Go9doS21l9Z87WGof6gcMgLYUxBJIB9WVS1SW0YbZjmB"
    "pMHqgZ6T6wfg/B5Xo1+Z3nu9BaVJl7cXV73L1c33LVy+J5curwVSA2lJjjDCNpdtBbqs6GZ0rxv2wEdsxY516x+6KJYOuLNL/RD+"
    "yGSVY7uz3XB3kt9XJI7R16igQvGxUf7tZYb4d9K+hTXTpuvndnydM70rwPOrXFn1Uyt5KNVw8lC1NeNXIvjhYNJ/Ykgvbdl5NZoY"
    "sO8Ts+asbj5Z+RI/bMtgGPV0fhPc/7M7FAheJM1TE6pNY0QE3T9MIG8kn719686fGdOG6ftOYUt/n/vlEsjrXCR1Mqtn6a+K/JP6"
    "KijwYLd+jiQaWDZ4jJpFpL/MDDtoNIo3Y8G3mGLXoGsJCeBPkag7ed1DLpSBWuYTxYLSKIgy0fkd/bof2QkkJPyhglPm4jJ4X9SZ"
    "2hNvCCH26woE582edP2oEG8FaGfgPJFOE8nuofGFOsucWVUS6aFewJWlk2e1jkAsUQMqCQDST8+G9xw74LhUxkMKupOOYSt1D1NB"
    "lTcE8Cn4YSJblJl5H9PJFkkTkH+iNaOK+K5LjFYBIpAIk0F+5CikEyB1ciC8FRiupqpe4+Jwr7nmMfQLKfRKLIoy6ZIxfsZOWSSe"
    "9vNNt817wbOStQnBqEHbuSqJwIf6kggO5JMSi34XQVfCDjbKJ8+ef/79T3+4wiNRxiHHJTq1DoaPeWOelbbkYAvYjctNGLXlyFCo"
    "iiMDtSjazgRgK6N/C2iO/F4ak0WxirxV5fkqfcwadd73RJhKgMBc1blcc+q6bg8UFYOnd5HTe+5PjBz/gGl1m/ciX/UMQcN58ls7"
    "uepfm71yFEJcagF30Xb+4Edc7X/Km71cSTDqJcXfQgw4t7t1+b4BwaKwjXJlBNqk/4TUJWeHSfdKWEYlMLqrk0RAt5rtfCWYFObU"
    "YE23vymcWQlwLmY8sJ+gPEfdznIyMDPcZwNRhIJx6XXJwHrjDIxGT5FzQeoGJ6AG7gZYwqnkVSmzEDTZANxoijGHYlbmPkAYKPP4"
    "8fjQQOjr8FjQfB4ND4e+E+P5x3eOcjiqp7pAf8t+M5DwBb7a/Ro6neihd1EhL5Vzk+oOBqwih0+m+QFao3zwPrDGzlyCWBQoAmLo"
    "iPYiN0K+Qym/CFRJaEBbpue5kSr/RGC0M8ZvPl0wDbj8VQm6H/XoXoH57mdDRRl70S9Bc8INcqXGoNBOZYLvplpSVavhPYLoOl2n"
    "6NHWn97omMCjQYSByOhoeAB1deNDA9wx5LOZghChF8fVVAQYLe92THXz6GF/rEWocoj4vGBcSDzgqRX4d/KxliAAUXxbUclsB3n4"
    "Q54/HB5/8To05gPcChaDDElQVLOapf/EnQuEpPMAz9Ei7ce8NfLFH3lTf01HuX7+h8oGMwSM+O/tlYyKloGk78s8d11AkKusqofC"
    "ari7AauTZ0KgeQVBjqQW6TrZrgdwyERnVI6Vb634Ak+f4PEKp4+mwfTtdSD2aPuG/O3yAelTPaVW6dmgaeJfNXkgnFhBSeHduoCD"
    "iqskPWpcZKiAgB4VPt7ldpzUBmnRupjFJvI0H5ZvoKk2ZPLEyLGrLZGtJ38xokiPC+xHcxTBw0Hcj6HryFOA28iQoypgeF5UNYK5"
    "OTQmcVGXhMGezE1/yJulE4Hb22tO5UyoQfIE7XXA5ZORSxTQ/Z7gOXp+Bt8Xah+VsaO9x/0EOrfFXmJIe7oyb+Db4wLds12D3Ozl"
    "aAzgiRd/eoq1B8luIGYZ+Co08uUjaBuaN6Sql+NGRvkqY5pxPnRblSxxKyB9EWDq5AfcZBCISiZNVS4pmk6UDa/y+KdvKzT4amh8"
    "vHNjylMTAKa5edmV4A45d4e608mLRag74YpercDF6iPvWgTe6VKHfyB9ZMq+YIhW3yMi7k1udnc6K3AFT1BLfzodXpes/tHHQLsf"
    "Hg7TAQwGA/qegy32ruCU8+iEOqNs7PhTb7jWuJaDTMpXfGToiVlrj4NDMz4Uv4p1irIh1iBFcJ8XgSshHYSnpppC/jKbJpawt2dl"
    "TIHue9NVe95BWntxkxbdTAJ5b9Z76uzX1q1KQqJquivsrwNywvk+VmDW35FZRoTxUjkO9uKedXuOJUQX1Fih8zKU29srcERpReUa"
    "swd2vCUN43AxYhdclYYid2TXamdW4hDzFsT6JV5jBFY1DpZxX25T7fwlRrd7MLbO0TT+o8/GEr4RHbsAkryUlPKeMfrjNB9ohTGh"
    "hTUytCBVyeMeGll0lHAWoR2Fk6OhpT8b8SGkAdy7VbbmVwOw0T8SsHAgNBZ+MTAcGetALcxcWzerWE4t5+S2BQSLGyfOncVrZ3tF"
    "g/dKRgKUTTdzhIpaqfky0VrlEIDW2mo601eA4F6rBecQdFcoj3aBNz+2Vt2E6AUQAIMkAw2LbzVMqox9gXhhiAaZfeJxm8AmKyVT"
    "rFv1nBj+EuhFv+xBy70ke0O83JIdn5O6kJ6LHxyNvP6gpQtBt3e30KyzdK8LbbxknsZBl6IYqc+3G5eIpDN+M3srs1Ztxaum60zz"
    "kBwtFfofhbnuXJfBuD66tYK2lqi5Wy2zNQZAHY11oCOnzGcKK3A9r3sqBIDcbI8xRngrbOuH+lIntnXH6FKZ54qPf/LbTz/5pE9P"
    "QWRKxIiBjrGq8jwSf8BBi9fMjsg+GeEr0BNOvcVGWwKTs6/QDk5/OlsAA6M/dWWg2eCrphdyRbmgZKjhCSk6NZ73U9SDt5C9957q"
    "tgp8lFk13PdGhjkckCxlmfHWaWBIpPyzc3Ini+qOTgi8U40J1oFPNROXlhDbt25u5Kuc8cB5KPAQnjIsR6pCtc0FD1VOlfAwUox+"
    "KlQGt4/pgZKlM3cCb4UikDtfraIZP3YqIXGDMuSqEUmeT+pxTiLmZQoku9VqcnEH5BR32JRpI+pueSJ3FxK2N3Oyl/wzWtMEFl6S"
    "wOaAscib0YFAnOH3z3/JlGmEwJ3muaA1yxRmIbI26ZncHkniTlHW/fRn3vjQ7tfY2zech0zbVTaxeaSImgTKvyIWcJbOeveDTyw5"
    "Fw1JJOPqt2/Q48M2F6bwpEpC4r2KoQD99wIBbKNtMKFxl6xbDPugywEtblwibcBspipsJ29lFFhPnOAvwiMDX/l+/NjryLg5HaaP"
    "Z7H36SH1aB64W21H54A3UyzTcX7gg78dGgyP6PkCmCyvc0/Wzb7K6pJ1m5gV4AuVXqiiUFSNfzd2aSfupRjHHJwX6AurXuvZsoDZ"
    "qN724Qaxj+wWTLmbrBDHh84m9+ixY/C1IkdvX5AA/lhmqd8onTlktRB9ZMuARSneSq925/zy0jTGUnsT6tzmCX3Frdxg0KzQXHbL"
    "yiwz29NOMArZs0npVd4kxKgatAlcy3Uw/2cjsk2r8vahuWjOecfwOgBqkbFQqMu0zM9G2mvTGMC4PdveWcVEOB6PKyNuhaT8on63"
    "cqhXjgL82bp6k3QttCr20q12RT8b+eTXn/4ND3BeqVkNciqiaiHym1/QD4Rr7e2c/8u+P88s9Mk28Cnsmt7Q5gns5r7swpGVW/Vb"
    "QC53rNwK7QUz14nF6ktssGG2MKp3T+77n/0IkaMlQedwYW9mNNMZ5rfmAP0cGB7aPU2YET8wTVgmAeuBwvABc3MQ3N5A4R8/DJi4"
    "0RykrTeN87j7gOHl34517nMgMjIeGhgPErjcdh+P5O6TvKrMVcYL75ZRKn+3InXleva7FTtoT2FUA/mV5nR1GRTPI5Z37ZXZh0am"
    "50xv4h2ISLF15leJe30xysKX+x7rpgjWGeTRofDLR6ZVdoj7Zz4R4K+jkTfj4RejQzz/ypsj/b0x/KsTb5G822zDsz4AgPXIkT8l"
    "J4e+Ua30H2M6XtDO9C03rncbDAeDjp42YTXHKWMI+2UjkS0gT5AYLJBxfSwBMPub56rK+PT2bAbE4MmLztwt8aVCIE7ftmMZPVBa"
    "L8BOHJJY1OhJ+iL5oPzAbhx4nmyT9Jvjcz7WWEF53RO4WNZZlEgaDMcDfjwvZ/bUVG+yRzd7TUYw2wtHdK4+YCIfKC1HtKw7e9H3"
    "nEzmX7LExM/+xpvrrFGuBFjPuo8LsJ587Nf0C4+pgBrSYZSt3KK7XoZSCxgqQ+lo/CtlnvK4dilfLXGLycaGLqZB+Q3DFss7aZHP"
    "vaXJtA5pH7KLZfOFUuTAFffwI+hW6eumZU86rVBTrcAepjW6v/hm9URCE2RFuKWzIZFv+T+RGHz7yyAItDpUNx93izitkiSJBat+"
    "dls6SKzYMddgAR3MS/XUtEVtllCw6aNM6aLgg3NShlwRfpJ3jhgQignH/FyypuKoAhUXGVNpchqAWlVyrFZFK8m7RI76RaHS8l3f"
    "41yICo7oWkr6GCwasbkYqwDF6Ub9hTcwA/NJ2V5hCpghOwauCmsl3cdh2EV9YtHIuvo++c2nP/+E/mmeykMjRoyjtSW6nWcx1dcq"
    "CPA0JpSAGjluxtUh6pOSV9N4mjIGlJvmUQgneks0uAdWhYEDSEyiclvgGNKIWMxwbtmDSpLA49OpFtSbDIbHQ0PDAfgpKSQlpb70"
    "Dvl5BrfTNQSdsy0MdcT6p0Mv/TXpg2C8I7hGE20qHOLnB5JDCn+GzFKvOg8Q3JwvfgyXQpccg/DKtyh/E8Tf2TpTkV+crNFHeUit"
    "qkXMAeRAxhpzYcvsY00mIF4GXVP9x0QkgsNjlO+ZlUBq14+CQQyHXr02x8ufFyWdJTMuVT00OWwTVXQREeVu5tSoYykza1WkoIrR"
    "DXO9h7twagNYKuQspFoSGkb8obXKoGsfumoNHSsNF3XVHEXH5VMyfgXeJelQ3+OAYT1YTKnHDejCOesYbVjOUoOkKjLo27PAir1P"
    "cV/2Fmft38mFqInEpE+qOZmTQB+WklqRDvQQNvZQ3IhZMBfLqADanu2ELiQrAPj5cWARv7skMcSAIpP2yim85cxyf/egPJUDk5g1"
    "s5Q3NG+LnmJHUUJnb2AuC49r3eSc7yy2qov/glpCScQnQuFiUvbUBAE7lM2azjpAzvRE4Z9GoxIv1qnMDln80ARf4QK9FCNiptxi"
    "TkeBokcpH0U/X0pfpmcjk1glpSZnIXYZkkqz9c4whREV9L6q9l73oH2TXCpNF1B5q5vw4f+TNvCm9b634xlH9mJsPNQ1d+envLRL"
    "CJBeUbE51pLwqAAs4VXasb5gPMpztzpBTwZEHxfKCVBBT6bygl0F1mo8BkE0oHu/IhYNci/62FUiD6+XXDgMouwC/RZFxew6iREm"
    "ws7OX7XzMgCPMd+IarsaMZBmYmuSxA8xnD/k3VsMcwkiDbQZuxi3s/tW/Ervqofn4zsdPbbsFwXTcbPlyuGfZWsqZ9KpU0cnp5eu"
    "K2h0Zkn8Sy+3wB8Eq3vUjiA/olv+XlizCpAJGoM9/Y2TYRsBJJ+5hFNP6iYYkTBQJpjODNGgWuWKB7IAtXJulBE4YvHTBb/m4W4b"
    "rQuq0+rWur3QM70Dc5jZ9QCO4OacvbLWIZO8VqoAwf9VEubnP0LEmDXRSQAECbIO7Q6bJVf1dFdSbLipRJSITedTYSGxZagVjqHy"
    "9ybtt/SFe1UaxUah/qY1kcM4JOPLqoQR9jO9F/0zJ0tupdbDCwQF9AqOmPYxkTtg70gAEuMBLzFJZKHjI8at0zF3ThkaC70MG+pb"
    "gkEID5NIiNcgQjiGrmoqc3tEZDAPG03rjuybimp9OJukO6Gj7imfA6JYJmCc3stsUTt/KL0kXkgwYV/F7QldyasjZ5IbkcsUK3jS"
    "TZUlHEe/sEqz1l3dWV4z+YHO17ncJ81GTG6fBto8Wf4Br8q7lLTHX+SiYXOM8WpfHLSXok9JPfmEmsJAJJVYJBXsszppsa2yBuNS"
    "0pBfoOB4Cgl7OW7aF0sH7cUYEYNMlvaJkzG6SQBKx6oVX/DQXxY7tiX1NhIucneO24cXRNXSKA5dXlnnlvKysFD3vnpFf3xQPL+n"
    "TJ4r4+yl+FqVKrBQM6N11sS6r5e2c3+lKSGUG4gyKH3jjZIVh+j5J0YYZuNeOhjsZQbIZSePY65FK3cNiLrqEskulD6V1qU2Cgfu"
    "ldgy+it5bS1JXfISOdEFSsVNb5bFjlLA06i+qumSW4X05fWAd81B5iYR2PbZmp/jYFfQY9aByMjL0cjI+JNz7flcnhppb34g0BTC"
    "8kOCR2auCne1cQ+bizdDh4YNlyqdDXoiXb1RUlA8PfrySGqxH4kb1Nt57BJxe78yIKKDiM7vDdcoBuOIDf0En6mjAEGVfTOwg5RS"
    "28mSTtlhlu4Kyh5IlSnYycohHQDu97b14+GTA04jIFIw9H0gPOJdQQBdZkrmuZr7go+EcmZ/R4hZVG+xHfZ9NewjiU5UybG9CzOe"
    "xBV/RfYoMpf1cwd07Xsgat6zaHhjOHFMZ3JKdbIOSV3wQpFfkCTRw01WkkiSVYzGnI0b52TPD8Ug4yi4v8krOzqBBMr1uSRwNZAx"
    "3yP4iKQd10lqSuApboD3k/IVXFbt0hwellog90V54NVre6Ek+SANPst2S3uxLmgbtFJcfNBSkplnmA/uAVyL4JXkm1sEJQm8MDrw"
    "MJdz3S4c0bcESO2hHkf3XDHd0/imZfoHgXFTrBCltA/I4ox5C+hxwyNnZv+GeOvld4GaaIZP/PDHdOMOK2jTp0GE4VITTeifm6vx"
    "Ef4nyBPLedjTqBkVW1Vw9qWqJQgTLCVcLpk0Hmi6OTHXuymgpGZSJKiFG78aGuSIvNlL10syevLmKeHY9RkvhNCDCQLCszIFyZfJ"
    "gf48TvtQCRka4zESA8ND9KG/3MUZT4EjqbljMRHk3IimhkZevxnv+1v5999JXdS34S94NmLgs3SMePLI2Lfh0TE8XQij/9Pnz/oV"
    "rQEy41n/qyG+YY3BbOUyVn2JyZR+q670KQn96464bYb4ywhL6VG8+A2zgES0OFzVFP7S8C1spvldm/V6x917TIgh3HPz7cMT0kbi"
    "O+nqSjaKxSWUYlHNBdwoiUJBQd4MOv1kWLjVd+qG/OTrD9ElyeiQ4reRNyBxizSrFZtALI/NSBSSE8WerrKMkyz5D9HloFWtcoHB"
    "4PujX/dINjQ6iu6Xp6habugpmg58oqfGf7iZEqUv+yfrGkU95Opnr8Wg/jBKJnpRC36CXn5u2GNeIF5Tnp3Mi44TRqdH+3jOHtCP"
    "aozioKnqk8zF5YfwRvjnojSCCQMYn0XgEGsbjsFMZmQULHSIN13X7OHQpUJsiUmhMoa6czk+4LcA5jBlzZ1ozB9OxpMIs5dug/AK"
    "RqyfGaUe7CeUUerSyuLxu6JfrcpFZmu0Yi9J4ev2pSvVDY0WtgkncahRpHs0gpqOLDfWPj2q69uvzHEJ3D2AwUw6rK/nHIh1weL5"
    "gyHcTR0meTuGE3jfmkae/xrx9kFzYUQ9iATPBlF0vR7yKcRP6ZjitY6PeJFYoBWT5X1+0zElTQtIbtW04seimgzk3T28RnJ3ccaf"
    "VsZPSeLy2kIPjUtGTClKSVQ19wRJFcUuGq6+uYdivLm4mnSol8Cg9YGX95AMwotPSYbAJzryJyh0HxtTeY8P4HyusQykxcUFQ068"
    "GLcyRjiX5dzMAhF5ezKKdGku2d6Z7vbY6XsoV2ks0l+MusaZBdqkCn8xs9EjEN/z6hpU+IHRlyQ6glgiP1SMOunNJskmhqGyi2aP"
    "nKUzYLaxEUjST4tnZ5+EAdKdZNG1o9t2fO7hrmRVQN8qJ1VJWLEDVeFj1jS6lXvalr0ca68XaJfW3aR1Q1KtTk+Bm1xPsaqIWvcx"
    "e6tMNAZRDPxya3OWrtmsYBQsFSKU9nrOrR9DODau1Bt1rSLHMPnI9p3GKT3STtzjAzK1RsPx4ox43dIZhNLmVEu2rYZonDy0Drm+"
    "ScUzHYZBpKNAPNZIOgdGMcfiYJ3bC6tQgy3eij/WVtkznKorYlEVICVzDOdeIndBD9W08xNoR+J4nOx6bt4ugmEUWulpCfXtSw1u"
    "sjq1V5CrtfPbwVDke6pJPG+M1xAsuFg3Sxl0MYJXhvBEfaQvp77v0n7Ofq2n2LFq61g6Car7e22SPPYCXW/kP1/VMnEJkxW7QBEl"
    "B4F0jZFUDhFRk55Hrrk21V6NPVXkGYj7eMeU22uvTbPt4k6l7bWqxHb5rDBVDoH78zyMP44cqoqVzVkdinrihaxxDLxGkT1MIWrK"
    "X5cSCjyqszX5dXj01dA4qpfGvwp2KHu/CYe4Tdknx+sDK10XaEbPF4wqcDCuIgSzkqjI5Z05RvvILkigjkyqjo35DyUZIRlsGRfI"
    "rMhdOeuMkOKLDMTIGjzqqqBuzegWUvCf3O8k9gf+kot3AkFzhb2ga0pPoULsViPMUz16FIwrkGSuQVSMZsNvQs2e7rXXmV02sOJ2"
    "svzQqhiTz/8YGeInjr0yUNPM4vxO25iVHmR3JS/gHh3VJ56Wi7x8+WLwzfh3nRUr7/s+238cYiZTqVimcxalJmX03XEr1ckTejke"
    "nGPcOQdDkiOM9oj+BKO+if+tqnO9BgOJJP6YuVooNe09OEMQhPTcOzX+a+eYDBPfoqheSuILSAeVC8PD4qTaKs/RmZJIEoLC9S2F"
    "YiMJU+4244hGUiYe6CoW9OoYUzsMw0uBXpXWBeSA54+/fyKDNnYfr9J4EnYYDsSTc2tMFBjsnQ6Ph/PqBkkFOcJOo5onwk1tMqbj"
    "ySbQJ1dm5W65uGHXri35yBB0PMW33phThSjUs/VGg7+bTOkRAulHK5vSQzA1rr0404ArBw5eTSrWJOGCShQueTKRvpzCFpj7ttZ7"
    "p95aBOjdWIiCcWd4eHf6xr28VGTKdKHy01w5Byx5nm+M/qt1f+CDIlC2x6zrR9oBvBG0qp4CPhIPoUzPm2MZw+NvRk28wbkTlNSx"
    "f+hsVazZC0YavLVuyNtsalhkZ6Kmu4+tzTndFqSq7E/nUFeenjfqzR6d20LvVL+Kyq8ETF8NxCZDdzMqF9CBNwpCrJ3RPfXazaOT"
    "nobDL8dfMOUNezE41QCYh7CQ1j+ZQSXC8ckBGj1IeNTHj5BRKzxo3uyOBKd4GFuk3wzvyR/PQMqH7KlMktQGfcTZWEF/u8A8T94q"
    "JJWPNrS1WxgrAE8W4y++DYe/5q35B9y7R5OhpfQU38AwWvs8sHxGn2RA1/MLmXsjHqHYryrPz9lyK1dpL07pyiG20+WOQGnQVTjg"
    "VFYyE/QmURcSb9cjzGQgoEIhbs7R05EDwCjMqNdjx8MuVCubsLo8W/9Q9SWgcEQPOJO9Jc/Av9GohBAUNiO/RcahYGOCl83QOBKR"
    "eR+aCqbCmjJDRuLyVNL2btYfVnG/r2JB50XyOXwo+9wRZrvxLCg7fRSknV7wKnC1u94Hkpqbkqkysi+QV/xIAwAb86RhQ+EimxWk"
    "wBiIsKdcQp6zkJLZzfZKjcgRm1k8lWE7Hie/eT0Y4sLEzuyxtbigLsN36z3Hh6uYVf+n8ayvwwbI8/DQyJf+gF39MJFj4JPSUXv1"
    "wp1rKrwJ3UnHNIZxpCIcPKoNxBe8ST/BN3cu+2OM48CTe3KhDNkwsrn5g/bShFhtnPSvq4Gr0qlcA+2qyaMMpCSAUcaoTsnFckKT"
    "JzZJaQa7ijru9GSqT8LrXQgXUibClUncUPrEC56GsRh4Mx5MII6Fx8fplsc6jR2ehKdM8KM8GQI8JK3Qjp0Rt3psH7XfbiK7STYx"
    "9zISZSmFWMtZG2jNJ8vjUaD94a6hG48sRrf0IlCVbejZJiK+lAJBFPAckTQGEH3MvtCwqx9yBh76ANlRKEvnAXq66sI5TXDVhapn"
    "e9qsiXjo8x/yUh95gmuj9CDvR0zDiAKW7/VAAY+352fEnNBI5YyDuS6RcGVhCQ7j4xNMXn8VGY+MvX8PKrjNUwzQUbsYt0/UMB4N"
    "di6mDKZFc0cCw5elAdqA0TIeCkcKcMLgb1JAU7nHlqXBwxRI2HuPmAFSiHFhEvEsHUnSS25e0NK5pgBmpJTH6mEYyq2oHKKgeekA"
    "JTQLJ9rYkMB5TxmuIodeWyxKa5hxDdB3oubKvdOsqF41wYhjABA0ajHsBA9c4AlBubn2DInIjIHW6APzTF3IPN52NBHEqpT3u80T"
    "DaXhTQKW0hroLUYgULBDrQ2AAhh5EoXpxpBzYgogaWGkfntgT+s76ELZ0uOD9T8DJdajAg/C2iE8MtgDHq73RfeUpX6rmMbmVYYJ"
    "JlTh/jtfPzga+vY/5/VWraO+e7N3XWhwxPRf9Va9Gw68j3z54pvI0EDY3Ja5Lu9eJVPMMDnHOmsuzTGgP0b6DuBveseK5j+z0Mwb"
    "waLnXRPhOqW6xE0xWkPUradoZfAVpps0G+Ja0wkxGNmCIPabyfMhRg/1bG+96R4TCPUxmaLBOKYOzOG5E1kWHQcUvgcuFIR2jl+6"
    "UR6b59WtC49NXaDcb4rdQHRGpmS4gQyxQyfQ25S9VdCOktpMODT68bfCDTInMqibO/G37MKWWULr70lNqOTeEKy/WFZJyboyvIVa"
    "Br6KvAhyQrC5ZSDy+rufTqnjkeHBF3hXfye8sMYCCh4lSEZgzwqb+mR/DJgO9tTbR8vkyfQJoL3paV/WDOLRHcOelDfhzXgSBAyh"
    "Ajt+ZN+2nMaFN1XCi6v5c590c46KGs6skWUrBPY+q5GFVcdkKj33IzEr4DpC1rQu5b+SicaBEiuWMKDSYWvJCISlhmlXyopZAsD7"
    "L63IUAUMKLu8xGa5Ut40oIEiw4pdTS0RuzkW1xxtSsGeuj0otTow30SKduLnwuPMFdrRBbE1xKxQ0cveE+8R6+kan6whUYMT9OQp"
    "PuZ20DtRQxjFLxF4EPZONORL0CyQCRGcI/ZAylLtjQOWfKp50XONvnxj1mwIAj2SY2wWAMhg1nQHx8a5Z5mO66vQyOBYoHJ9uUUk"
    "zcQdXbCaZ504UcAb45EM7h5Gb9t5brFKz7rJSessbm/AtLYyE5g3ky07d5sP95sYs3a3LVM2ZFp2e/GKLH8ZbI9mAdX1+NmIRo8C"
    "UdxekphHCHEui0rQTNI+Lfc4JkVjUzB9JJjhSS2gwc+TS491stOun+Huow36oZGRA1LmVWy5PaVwWbuR0q2zZQAAcyZUMt/2ds5z"
    "R29o81G/UIcsuVSJdjN1SiqPTdMogv7ZWc67VtzigT0VI6/Afjv32Qga6cmo4tpb/H63ZtfnrMr6QzODf86l6ScPZH5X54kUm4to"
    "O2k0rGSRfulWWm4trt/70IgBNGHp3p7ecrboWJPybFkuzpesVFVCuFrFcGuycJIH1lLFvdyHrhJIBHabpFqxt8X2KjzyRtPaw22N"
    "/D37cBV19WdNu3bpTeFkb0wiP+4lWY3XOjIUx3AeoB0ki/ZSlQiCDei6tXZgzc0p//BuWxDX26U5t1j2ms6lQorHFK3hhZPT+I+t"
    "WTtx7GxP+KzUw9KMDIZ6KCfejjkw6h6GiFT5SKsyCbVG0i/pGx0dGoxw0IPjdy+Gh0a+7ngVPvTii9DA10El5Z00sY3GSrNXsVOG"
    "U7iySqjfAW9wn7dvASCVNT7W/3H6owcib0YD9VL23jLxHE9Ub72VrXrpz62L/5u9N+tt7Eq3BP+K4dfOC9iZWZV1E41+adRDA139"
    "0o1+6boIyA45rcpwyKWIsCsfCqBCIYkUJ83zRM0jSc0cRPG/3NQ5JJ/yL/S3vrX3PvtQpCIir33rNtCAYIQl8gx7+PY3rG+tzvJt"
    "UG6I+evMKSPnzbhsXKCXdo9a6iegd6q2oCRKe+HujVws3J5RjHoq3L/HFr+6Ci+2VdBtx5Ed/efXLJTI4aDZxtXHSl02RjBxBfDF"
    "pqYdmxuthZXwNtlZvgxmM2FiP1zQPufyTqu+EYzfQopCl7Brn0NnvJ5d1nig3ixxYmktuHsAr52Eiso4jZiLiTUNoUj3B1Nyc41P"
    "pnda14duLT2TLcFQvhgZ/O4d64kjg//VcSb9dz9rFOaODTG0R6XlnA7yDeDkkMdS7IX6uUuYY6IFc+P9zsD4I3Qpy330aZ5KfaM0"
    "mWlrbaaL8oZUWWD5jJABPdTjMCs2Rg8SW3IU+Focx1yxDlvmYtPxu2BvEv1kp2mS8LVvPoTb9/FPOfLWXhfiDPL14MU8Ywrig+a2"
    "/loTS5fdwolRpFSzBROY7KYpPxxVJKjejvbf+9WgWkd/sFcpl2exvJoUhSJokDkMpFb2Dl1kPrUgq/ex0WzNH1FgXQ4qv0YKHe3c"
    "3+5HkRM+P4bdA+vCWnA5Kh+U3+sHO6vzwe5oWMhwl6EYv7PU/jDjUlJIyFW30BWMxDnqjgSPt47SQS0fXkM50moq9Y3VR36CpxXp"
    "taVlixtqj/yuNZFDr38SH2NkcPB5GCkn4VlkdPQB347SSuHQ2J4BZGb9yNkjoIAadfkJV8bEMDxx9v9uowmdecip9U4Tn0CfpdtX"
    "Qk6rVO3UP7Q/iHU7BX+V+Jz6Ja1sTMEzKo7x+DJBrrjjuzft9EG4vyEvhyebuqDn0jpkzjuC4ylk2rhl2rAm1jJOPmp67BWzqSX0"
    "vfbDhBy8YKtqHHQKtxT3cITUrilJq9Z55FH1H8F6GVkhI0RO/k7loTRlpeyUOCmts5ke7hkUzqbPTNd6V05LAgsZmvYdquKtwzqT"
    "SZ259XbjSJNJ8LjamdtgclvxKBu8LZFXXuD55u27l1FDAqQFFOfpKhfK+1TZCs9Vp1NBjGw593/DrfpYP0M/vPz+2ohLu9EyXVyZ"
    "k9bJhnfzbwZefTv8+i9Pdfp6p9l/OXHRX6Lu8RmeAA9xQ/1GJjJZbeg7OZZLkiSbxhNuQCHDzwTTN7qClsV+Yg6xHqcgIH5zh76u"
    "Nas7DpxGMdXZWHF4wOp2OFYKE4dYendb8iholfOQGlyYDkAQ/buSkn93KaMw0UGvY+4WOcnELJAnypvOZCnrOJTPglE8LAFQCwTj"
    "1hNGzsj+2EGxPTjHVBEJzg9U5xbjYpbRzJpLAvMkcNvlOe9iJFbncYrL8obUQ+cpHqZTrfoVvQln/Xoez2E6i5/4dbzjWQ4YGZC0"
    "yQsbX2rtWv0+OEZ4T+taUTMIy04sT/2KIbWXNuZ2opQvKJTnj7jC/W4L5BpOwvUkMtO6MMOlQxy+EoPvjoOXKoWWMTghpyWj4CUL"
    "GcTo5SA7qU1OVgdN1chUkOAESyVRl+2C/5WDOll5fGgGxfXnjjYd6whXXXSOAOiVkncosu6mPU7x5KlLXzDrLec3br1+L+6xh9Ro"
    "WQuLmP3uQP7uusTmTtCceXcgA0JHVP5tsPj6S2YfVLWeDwFDv5uW3YRjYv424v6AomuhPZp+RukLLX7bM+3sqdGHPG7C0by84rnl"
    "IB9DP0Gs95ewLabm3FspQevVkXFB4YJy1xIUjl+E61kJDVtX9VZ9i0xDgAgVZZqnw4XrYH8J81rfNQrSrHbDFblstmRT34BKs62n"
    "JcWtAE2wUxDJaGMR2yJ+TElbGwmwxh05MAUGGam0E1cmYeuAymiIf5Avso0T2Ln3Z0qafUWKWYt12Hhw0jpkI4emZwnwt7sDOQdN"
    "U8XGUmt7kZOEzmztKjTPh2GyDPytzDp+tFRm0EIqHCCmDL0k4mCWZV1kJJbsbIrp3TJd1t3tGHAFsyhVFQtIUXap5+GG6/hbMOM0"
    "wfG77CgrYL5ngQiiUQwrhVataSo37FN8kHc+VQ/igJziGEUFByIfo3GHvbbTXeK3W8c1dufpTsCNoTqyZaXJ26UNU4kHgjBjhMiZ"
    "V8PRc9YjAoipqMABo8pCe2xRPAR3M+/1tUzJ12dDNTIT+ROxoqY3WSfOPhJ3CfEO6HC634bQaGoS53lDpdnH8q1mHY6MnPMASd4x"
    "5dKqVYKLGbsyYG0c4aqWnkgxb2umBsamlVPqGeOpxHKX5o0OkYkuSN3BzCq4di9T4sQx8fZs530vHeEoBW8qvY7BM7Nu4GYLZcOs"
    "+JCALp6iyWzApD1Rcjpbw6bsB8vQ1MOhmPEGEfEElvA1j3lY1eMmgKnTY7KW2e4vcT0OicoxdS65a9zwaWTmGLB43foiEmJLt8BQ"
    "N/KcNs/yvRweHolr7GiEtAaZUeNdG5TQiaNa67FdjKwXwfRqtwjJsY8hRkH7BBKd5ZvObs7BQUmYTjUwcZdJCFXa4B088gwtfDw/"
    "Z7YO/9/9kAkdBBIjHTdxR7G+O8fGPBKhTePrCiCZdb6pTOiTCOrvOw10eHsLMC4dyaW8IopVzkKpQC40dx+eG4JhxEgPS2zrBcYf"
    "OfoMyycokigmMyiuYmHccS+ZF8snfei4N9wwoQSg6tqEwZRZ3kzL1jTaDzvrsl16289wageLYL8qz48zev5CbivPZROg50jdgoqD"
    "MDh9HUAaHpZaa9fB7FWw1IivQcCQPN4aTIM+iocCyJCWP2V0OPX16HNqr+p8WEgaDxDCqWsYNNQhb2xEqEsUJUeqYrjyI4GV/KUu"
    "VDP6tKbzFxEFz8GiM6txYNb/1+KfV0PfxWIfpnk1nJ+/CXdKTGh4lAONs3btlKGiPCLtEK54VhAz3jpNR+J3YM1fWGGtgV6cdZrb"
    "zQYECewN8HwsQVT2xIaBX3N7EamHvUWPTEBFnA5IIOGOe1ISh++PkGazvSDxZk17m6T6yiDLt10+Jn9OgoMwk+rMFhUwb/gp0FUz"
    "dYOB31npVZkCsgmEFu3bLd7DFkLyRW0hbAa5HYSKGXJcjAXjp05WJaw2H+83g/Ii7+D+lwkLOfV0M8EJ3r9CcDl1xtIbKtWM0Zj0"
    "n5oS167dTLpuXXOSf1iFhY/Je2imOUkE8kd8Aq/SDcc6V3dohid6uCpNJeOP2blHtsHvQVBRVL/N1vQ9u7wexw2zsqic8rNb7bsr"
    "C8a/ZxXNcKOoInK/h0YTgRxtFkDZo0rRsyTxS6TEIHwy/HPvLcQ6oqc60ZwBgZJs6LUj+rStDwd4v+lc67DuwMrBrOqMpDIkpcGJ"
    "ZEuC1pFWvqFOHYm/zmgRZA+6dfg1c6iN5rmU+bFgOiNbMZieET+bzS9auwTrzsK1I+kGUK+4DENduEVDkRxAOxvYFPclAFcqYCOH"
    "E1Jr9ihWOpEb3eLLsq8MQ6i3Ge3Hw+VtdkvIy7rvceQw7bZGhMLE8TJ8NXE9oNiV6Cyd8L89q6CQMVPgY96vJXFTyJa2C4MV357p"
    "Vv7JJcNlgzVPJdiAd7o2IQE4siEyRefTFLkfiYrCuX22s8vnZCViUU+dmazlxZVvcNo3t2DDSi8CGak0l+25DV4UpnDzFDMuF9Hw"
    "h3M1jZqiHKRqP62UqLbeR3WbVNb8xqoR9InxB956pNTsu3Wp20/aNs/kavTafrJG38p1v7YOS5BQUrhzeH/K9wcv9/Zi637DnmgW"
    "2jb43avBb42S4S+xVbvdr2ijIkta3JHrdPth4d1Fq95krEAYsy3/p8VkYdvcT1BXUNYIfIf6RGsnx/Jla2nBqahIjJc8CW4y7CnA"
    "JrIiT2FpjZuC3pEJ4i25DTltrNNidJkq5zZUf8BBIVtfFpjm0w4ckoXgG91/mXaxibfTr8VLxySXko+3G9c++N/bsfij+PkqP4VF"
    "rCJSOCE+SHC96M4p81by+iqPFN7nXZHzyS7NHelF1+RgiYolhg9vhLcEyYh4KtoaTVPUSUy31vKPtaJTjezTQPPn17JSXN9M17XA"
    "31S8VAbcZZc59DSEg8kZMdJuTkgRDo913dmOHweo6fzUdOhf3MaaPyIixHiiC5dsc7IdQiankgaATiNikO+ov4/643bFnILpK5OA"
    "qamPD6rCEz+VI+vPnu5m6SxWOUhMysjqpYyYdclk3J0/pgkbSrk7PCGO5JtRAzfqaUA4wPY9yQnbFx3wmQYkmryoTsv3gi9kJ8+f"
    "uV/GNOjU+eQp1iDY4Gxv0et/WJ1H9qa5Ely8R8Ft+z2hwJpCaRgvTfzUtZ32zmmYT4ULu7QInAm+Et5HwUVUlOaEEXAmUxgWJqLU"
    "xV4wMU40i6qJlGyhP+ttU4RFB3WuWsxlU+v7+nBOqQZAtstZVGR3j0LVbAnL8+FVoecexS3cKODxLY7HLmB9HTRhWc1ruiDkACBj"
    "AeFCPMGs6cIpcFzT4rWxSnBRNrbRPrExTfvIGbQc/0YEbrkU3ozTGWDMht9nQMQWFjJt5Ql0NDQqhzVJdbYQjDF6sIofu7eFD2ws"
    "+R03rXvUOoLJFMnT+6777wcH3n6q2Xn+dfGK5v0A2TzfRV5aXuKh+tgswRvSJ+Vy78wrzfvGtPgFSPModsz0jsh73Ix36h/iNgz+"
    "hEK7xKdE0AcyzDSPd43IK8fg016r2NZcJcXfzFKTF/GXEueTEDesjCuPmxGaZjrAsfNkTkgIpF4+WRpnxGElZhzB9NQZpocoorE8"
    "WWggP4nOmZQ4aTxzDKXK8wkdHf0YsMOOuJfcN+sfsmwJeTTHczvcG6n0y2kt/AQYfh+ZSQg+ejGAlnLpEbVrNeMQzJdINqrYmANU"
    "RFTvDufWUgE/62U5KNwwsj0DMVfyNphQEto8MvJB9hDmYvM9LLqs/up4eL0U7Gs3e22KyDFZbjJA9F6Qsc7N+kKUTl+RDg8buMzh"
    "rh4anX40hLHRiw/qVDmQMZk91g7B94baUbapPATIcGdMY72FivqBAdkidXCYjEEdSLe9kf6bzfC2fFnzJ31fmAN9ZtV5id7OdHVK"
    "uLV8FeTLferyenW7Uv4MLcPBqA9QGRbXeD/ki+Th9ZaRwsvLkeHhH6KEVa5uhk9bEpmy8eB20eqFruvXlOqMpMziNXx7LWLE4oX+"
    "pxskdkF3jftSe7xMe+KvPIUYYMEZo+CS0K6Ztn17Tcuu5f9kOFPRzQE8TVC9bC2fMDQDDme7woQ3P8NVLIvkbD7cmDANeLrOxDsk"
    "lrqVWgmyZe1uQKVZe9eWg9kznqqyGeS7rtUJxsIqK5tydiVr1vTEymNjnVVyjzIMHUcPCab8COQOkqd9zfqPg6+/HXrlN1xyuXRj"
    "G7wlgbe0PZGmR+TtyF8+4tp8N/zqZZdGZz3H1RQubCII0x0nW945EUF+u2vz9gS/UXvV85l2c3TqjAv4YQVTP3OlcWKOCx7hxV0p"
    "mK5iVnX/G7Rlz6Y2DlEXrA7GNP5CXFJaeakSUewmwR5Rbof1NpZ2M7qECZqrAMl6OASTrGYeqTAPJKUsFPR7G1leU45UZV4jG76z"
    "5CpwYf1aPqaZM9QlrRrqlMVeyMKkxqzcrLIvP0FxU34sXiMtQwjspyze97Py73C9RjfQHDm00nNZlQQGhwPbzFhZ4OHJlD1Pfa+9"
    "jv4AnvZeu/zKD8GdphHm7joX94ZVwjbfxY0mRwJGWG0lZ5Ange4Od5MEgefyTMCYbN+g9tOcNJTVPZupnUI6XISHZuv8oT8XHOrc"
    "b94NvLJccHAUrNY25cVdGtc27AHNt32nftkqaUE6lUJ7DahsdQd3WuPFdqPkfAv5E4ChOzk/vajUAo7Oxf6auxf30JZbOJB7x+GN"
    "ZlrOCl2kd4jmdRBdDpILQWJU+g/q6srCEDN3e0yCPQykzKwcr6UKyhieUjFdXVkpBysmusP34EEwFOaSoUvgKxl7pg3eWDC3FCwc"
    "4Ge9HDVOrpfjbK22Cj7aF86hhuGjh49HgME+SibQuENAxqI7x46FIeeeInsGBYZlXWF0Z/cMV54+sm+Q5cwA1mjSEgkk26UF41fo"
    "lJjWZb2v/arcs1OoRZQqsr7HF2i2OrN1GdL2zqJpJu358iqV7KJxRXo4X8wolKrXFr3+NOZJHRlsv8828N1m2JgUMez08XIyNuDw"
    "oQK2O4cjHWybKIBVsVLYNJrWzejTgGU8EntfPSwQUqw8tAu7PITJci+eoelM0qqLau/kZTLF8QsulM9idZ6VWydwTiCatv5w2Bns"
    "ISW6fg+YoLhXCeRlGOIy3pG40oCk3xfClVmJHTGDuynx/OQcsiZXnhN8Frp3NheYrDamcKMQpkYJazIR3c6pMR6ni8QLhJkCV0tn"
    "qUrFN19UQscEz1Ca56yraDRSH7wtu+KU/PQE8XICVqnVrHcKN+5i3R027Q+VYCuNIRDbvjLrH802c3VfD8qLxMggFyY/ctV6vlU7"
    "Y8oc/owm7RyBBtlEeBVYchnmwm04O8OEANCplemWUTE1XXqla5TDZPdrlZAzS3kMdXovXbcTuKmKl8qLn5EJBe7fE8VT8MgC7JGs"
    "gd1ykD/FvGv92OadYWWrlx6iu3OyxMi1T7QWmRjn7vipdH1LDJrY7cqJBO2IcXU2HScnDjJxH1jS4Iecxw9Wg6k5ifLlZRyVEl+D"
    "BWEyr7lAFN0RlXPTj344y5FqV8CwyNNJMcl8Vfpa7JrEc5ZVtHfh2m0NKswHe4fGHGsutbfpMe8eCR8jTuZ6lcXFhClXvLWqduHZ"
    "OmjK8QM7Mzp2pUsCcB2JPLH45m/Ci23XOag2ed3hEZXLdxszGjWb+O0D7GQP04uto6a29B8BA4XDSSWxqD5U3JUd6x+c1qLz6eWV"
    "XIGxd7+YKTv3Mrv/pFoSiGV6WrWu0CeqQCP97AWsYWaPtMEMPkFGLKc0HZ1iVXsEkQWSvWvNDqEVG9PwArXuwWATIOwKOkKiSox4"
    "UvLLqviLZZO1MbRGaWLBYQdLyomtXTREeZLwOvLhZXKWr2GJlA0TgXwTJV+XSvGTePpeWHFilPa2QPjpJcMIKUJ8ACIxGA5E4Ezw"
    "MHnUs4OSpF3YOlnIbzhnQpsemuJTxqpY4OMv3GA5KZloa3eh05im6wgGhEwKEijboxLNGZJkOWZsOYw9Fx4nONTMcrNa+rpAqs70"
    "isANlqM9qOWfCDHa7tI9EjwYiGgObDHiIojHqIILKC6ub5HU/6nz0/tc/k3/2Nt1xlH4yHMNs2AldLGy65eNuM3MdoNO9qTL4DDV"
    "Xt6RHwPXnbhCL6MsXIIWZI0epkNVjnHbSra8WKj6fjCdw8jOzn88JdYrLOv9ai5Yi9SJNbVj95iqce2ZtaQekAds0Ut+uhsZJFbB"
    "xb90FBYmOisnWP8P492dCOxUJzuAzwEQdSUooJHSeGAUTzFjy83f/gACKj4uHP0J0JkxlqPEj7sdF6lVOMMdeM84Tpsoks7aUc+y"
    "xyclWow0Xm9L93GvMcbHwnX4m+65jMhqjIequ9d4xHM1IjFZmeOh1jOWN1f32V31OkATK6CSO1Pz5Wkiu7RQcB1ulFxFWt/p2V77"
    "3s9uIEzJa2JQOBdwWsbQ2RL5pee7JhutQS+mWNl90GxfzhsH5An2yZ8CR1oAt/1TSa04rJ2FdZz24oSOH+pRUm6PVeS51MNSTh5N"
    "X6rA3IV+ctvkOsbLhmhhLE+nVZwFBIgH9XZZA2FLjYTtntaysfi+GYUm083VUVAshftfgqC6CrIPVZNe1eDXT6nyhIiOB+8A7ts2"
    "LkYMTi2Z52awouS/9lRgAlcjCXHL+GRh8qQ9I29U9CHOCgneNoKiU8smstkn9ZebP/4do3vcJI6V4b8r6cjvxSnxxkQ/udDsbFz3"
    "9be+GR5+62E2pqF1BAOkb+d1WolXkEs7EjZmFrq7uGyGwjGAGHHeFA9+CbcNMlsbasS4a6pp36M48aEZcErmR9tJxLzBfdVHZH3U"
    "g+4TpOdQ2te5olY1Ejy6DD6WE+5ucHAFctC4KAsgqhuz88EcPGXmsixAK6FcammmgMP9ew3zFEbrJccInsAWGi12lq/C3VXnC3WW"
    "UIoC7lfbhMSctLMpCQWdy2Jwk8Pv3r4Zejn44r/98KWrZxFy+HnWte+BaP1IzjqVwfJJVOfhKW+zyUFJfTR952hRFqd02ifZyecg"
    "tMaNRW3KszI+E70WkDe2mW7TePHwseEjTIiQeTC+ZXiZipolGJ7hoNQTLpy/RYaiINHigisUtXaUYn6qEVykXB2IvySlbXh0YoQD"
    "9R9M6YX3E0S1shRsnEItKdrb13PGUztdRr1QnFl9e1aNUHpcfmjtga7A+OGjZcQkSq4aQVzuN9S6N9hpzjYesq0pE+kJCkJzEv+V"
    "uhKbOihMiCBeluhvcV3rBbF7mqNiv8GqKC+Ptytkwstmf3uHtnxFmpJqTK+lRnCSkJQRHrMGyjI9GhWyUqPyow7haGutd3ON6cAo"
    "XzB7JdfBO9eNJB2f0TbpU94OAJ5YXyug/UaT4oiEOX1N39uhqFiFXlE7yMzu8DHdVWy0uTaLvCQfSZ8fS31jGqneRrbVgJSkOP5A"
    "o8wXtdGKWXJQOK8tihkzuQlZzzq/tia9h17r3apLivPobhXOWleL0aLGUzoSIChNTxuf4nmvCy/aw6N94Q+APJdYCkO5o0uIr+4B"
    "jV4Ovvlzv1JwfydNb96r+vHCPlaU8+OYM5CPVqQ4T/I0tkra0zPrd00ziQoU5oRgfmQizqdbEgj9skAYA8TqB4VxuIY4KNxmBQ3j"
    "MU+S6WSY3vEAqzIQuixQg8qX8b9r1/JWIOqcugg3THqMQTQ9cmdH5PPc67CpFkWn+/EMMfXKkUooKbRUTbpj9zeJy7maK6IEaw+s"
    "o7DjturAp67ajWuJMUveUuEu2L/ifhQ3sJWCS8Y7gdAp1lDnkHaIeqYzwcwy2/aCy1WD13OP69wNYDU/rAbJImg51ssG8x1zPZy8"
    "CgJJ2SxggBt1oRJaZUbXsSAs9TCbJ5Etk5NXQ2R8sXKAnS420ko1G1h9w/4fayfgz7ll04Fhqt2/l6XWOt32koBkrEeEVk56fk8X"
    "OQVTVfS2fHrEx/oiRInYU5FNPt7P+Cx58fL8zJRczg1A8DAKh3w6E37IY4FJGD1dCoqb6GfaTYQ36cg1eBWj5/1p0Mtx5PYpTNw6"
    "n3VDrBRC4fqWngOrZPZ4bMy1C0etsXPlLholdxGg2Rs7nbGjYEpc/nUtt2EPdVY1G5s/lckga18wfcAn9fHv+gsjhigGnnkAVZNV"
    "vSKHi+eqgaqiSSh4vGIO46JkKRNmySiUDFFwI2+CYpPwMoIz2kDgSJ/kyj7xi+GHpyeiWHQQa+SWCSslnhg7dWfFarM5Jqc//Icv"
    "/nli9ov/8PsvZLL/dp9XkP6CfQPDRsek6n4VoCaJhzYSTl3Bpzp+bG6EmdFwpSjzQ7gbbu5NV9f0Ou3vM11n2afrIT6csEyFIxKL"
    "Whrm/L+90f2ckftM6V4x2IOvkZnuZ97DtWs0zSpNiWfh7UccyRY3DNWOHvUwiLtZHpuXiyNTanyNpBKatzZXqeQixoW+z26idb1D"
    "4iOZGZViOgkKp8HESt/8sscT5hrOPADQ3Yb29qbQQKID7o0wBudsXjM+o6jT7S2q4O6Rodkda0DMbBKW/OlZ0/NhsObkbCRqb0si"
    "HQuVdNA//lb14TPsb3FrUxsG5HT1m1/MEaYpRv7p+Wx7uzmPD/QgmZFTHaQ1gz97RDPPYuE+Qe/dwGJ6tzNqDd7qQaPYY6j64uEX"
    "u0aKFYRZ+VOPNcE1eCMirxTJ0gksRXNF4q5/Tszrz4YhurqUY0tGzNL5uwK5C9qx/aCa9rQ5jA/KtE17aQ9KV6lbbLyVWSLWHmtI"
    "cjDWJTsLctlQcumTUvGJXAzotFfYajzxON9La+yUzdRiXt2Tm05i4PxtsVAb5ILJFLAqJHP8sNq+fWivK5+I1tN8w9q+20JhZzwV"
    "Ls6g7ijXyZzwbbucbhOFvxyAhY06Md68c3Ie40kMjVbpDOhL/leLc87Gtceb7eo57iiGakNTsEubnDNL0KSGcQ5CjrtlXxBBQdRJ"
    "VxsNShXyASDhpSE6RwUVZt0hXuiz0oX7CG8miVroxd0n++HLp2+re1W/DIZ28EBdsG2vdbVlvK3cdKSakZqEfEL+lsUimOr1I7hd"
    "TW01X6prabpuOvpSDMZRgFcybzFw4YYK/GgCRTa56U1kzK75ttYpBg/tD6cl5eCoRkGxVkglQowpmEjAp9Ty9LgA3djckAMZVRa9"
    "y0dCLB0WL8YCC36UPEudOO0XUHTpw+C/6kJ2pd3NX72eS2oXKYlH1fnij7V5HJflC5uFdwlCiSTFWLbODoyQ/fgh1tPcve9xE2ZE"
    "fRBkseZig+Gjs4gllB9aKJSSLJa5U9nySh3a499zyXgcAJ+cq5NxNwfL2nK4pJjL8SzEBNdr7fEHpJr0JI/V38zi1YoxJfQQfCid"
    "r2EVEndn+04MqMmPShixdMhMKwKrzVPUBz6sGjaF7QlAiKerXhFYwxSYXDnHJVJ5vL8ONtPhwrXqRyWgqTaOpr9wXkZoWQMXJm9R"
    "dNPsjimgNuaCKnBqnRNZ+7cAihNevHjeasx0JmZ5P8MupDhP/HUGkCmTLZDFUBkLF1W7O1MjRpPdr8r5AG3vzB68tsNZcan85m1o"
    "3EGcNThFVNQaO4h6059O3cjgt4NDP76N9fTpeMlSRHd4cyMYr6uKeMb6EDLG0NqcZvzUSiXxmzVoi3QK9SB/AFE6q89r2slznZUP"
    "QNQrXws1LUGZBWbSrG7J98H4VWdJdRFzR+3sNN1d/lLDon2oAcpYrV3j6x90Wev8SCQig8w90phDnFFbkujSECMDJaDBcnUD2Tol"
    "HQzSD44eX5l9M6pot+jKychNFG/lYGiXR1u5Yxk+tiKk9ZxT9C2Hib0o4e17ebJOfUZ+jPrq86bEjrlPrj7wGhjBTxDe8NIpilei"
    "rTQOmhg1sY+bG+FGwTJHn4SL6/JjSEMzZ/0TLNFDWUfE21Aw39pJQswl7JwWw+EFKZxWpj/YwWkdzFwZ7KTXrjj0+qch1o/JT9GP"
    "8wcq2j5Nnmm4Fn8zpc5+ccwjB5HfYTpVGs8SzyjXkSZuzg8ceXxEZNJFbkPxtxiTuWN0iUh1YGPPU1bojn1HydNg8T3pMU1HB9i8"
    "Ut1MQY8NFKzRR6roSHYeyYneKTTlaKeqmxxL3oXH8o7RI9rue0y9gx1yd5m1AjlJnRx05D79eVBluPy2HEurHmMuAaGPcSmqVwgJ"
    "jZLeqYzfE34fK6TlWHVY4KnpRihfs8UTuEU9fUFt47Fye5xEHoePux9M3WjWm1S288nvKCjBwUUiJ3/qU9I80S2yKd+flX3yF6B+"
    "MEP5qSsVLci1BYDxNwqdi3tzNBPlUhyz8ikKj1EQc2/xazBLqVBJbAZQRbM6Anahu9w0lqZVpwqLN8yFyeKS8yjyG8UGnO3gOcZ3"
    "fEqrZwYSA/Bk4YApCGJhxypuBD6pTiIF7PF5CkIoHjXoiBuvzgaeQxzCIFm360GfFjy25mllF1uRiK6rPf+QLwdfDcQfUOIBLCqA"
    "snzRcq3WHcWA109FDJ4sVKqIoT85nTWVC+VndctaJ4DgG2zz4pJbsU9oeXo8vcZZL14P/PBLLNhv3vVZq529abHcMZMKIyknY20+"
    "uBzFfFavqeaKpZE/Nyxcqs4VJupoPlpbQ5JAYW8mZXqQNEoumhVGbuh0xWrKvOf/GniJCi5QPJDyIE6zJAKcoYfuHIh3HjMowznt"
    "gY2CJVQwT75+xHhPEWDpiEn/6W4yTGE3ZaYGnPB9jKIDQby8IuStpx2HDYeBXhrNL+7GWt56SoZfvAzl5y63xvZ8lR8wgC3V/QFj"
    "jU9+2dm/8MBc7STWlvzXvHjZ0bkARqopBTPU02NOT8i9qV1S3w38EEvnUsGoS47kICnxJMV9caUuSiqMwmXBiEfInl6C5pYscixl"
    "K3dAQXXHySjOuBVU9BK4+ELxGGQLa038W6VTSbrIWVek3Knqa5mP4Zb6sSfSjKa4zL00DirMJ5xC3e8+QmPwL95JTqXkk6AxZowb"
    "C/7Qcjy0XNm91A1aX47Q6XO2tKtclyrQjl35caJbD7qK6c+4ZE902UgFxLot9FblhH5/ZtNGVkGddwzyu1166V/+2xahQGHSZOee"
    "QRJ0JfdcQ7pK09eTShBqcrTdX1XZdqXV3Ge2NPaKjw+HSBBt7auQIuK9qA5uCC60jQ/y69UrxD/ibe8eRRwXGokyx12pgL37IWEE"
    "ZzMnCi88UcuzZ7QQCAlgbtUW4l39uW+CsyTB16KJYPAa6xI32udc2g43xjor04qMwCtStTxIL8tb4fidPm1B58eoDDDWdHgCaP8Y"
    "RpqIxoZdi6Olvhnf+dv2zZ1Ll3+0wPzLFGgtrfjT1dItif0Zq+WpmvYU13U8sX+TbtWXkba4nwByJLvVzowFaxbGjuzT+LlGpAlX"
    "4AiKDZ4VyMNHSXiiwEDtVl5ETXUjQfp0yoOjImaAZSoRWs4juthb1dLLapAtkwubePW+y6U81lke97UGeqyVznqii+E/TFWDSWp2"
    "3+EkttoDVob+Ge6RLq0Bvdfqe/92XfcKyqvh+olLrIMRSzU+8nfod9YpIrejAUOuVWTPOFLjT1qQHg/9r7gsfZb6nlTan7MWn/Jv"
    "9yKnQP5znLWVVrnZY2p9PY2/3a9SMeOJVgY5jh3qBv7Y+llQmNHElHY1lZsKtagbuqLCjZJszweVRrC/pFD5iVZ+G78pPzhtrR7F"
    "quSEUnSUgp0xcRXsA5evwytg3dsbOEgpsYAKoriJ2g7kqReaqjt0jaNKfKPOWAeuu5ybD0vs7ulHgdxriZAB/VdcHW8AKnm6Oh4r"
    "YET9fGMV/97MkRidL776D3/8+qsnxZheFqCHiGDXnu3epHeXYS4pyyoSN8qfyFlEO6ZpN3jpeRXyzBbQuqOYYP8EdiIFEkEDgnJ/"
    "DCSzeOG1Q3Ys4TjUuZN5BLfK3rHMs0l4JcEx/IyVk0MxvGxCuqSRD5N3wCU7nhZ/Q/BEDLcrnZMMDfdjfVz+9MV//Pr3fc+47clg"
    "sobm68KSRCnW0q89ABp3UzRyDcUb+XHEcOFlFQDD1D4QDLZgLfF6u7DfaUy73lDDKQ0tj/bdlSYewVxvSjufunjfWOaoX8+0vf5u"
    "ZPj1219p/WLh/vsnJm7+AWzn5w8S20cSW8hHbuxQNiAsrSkL54OE/nC4j05QStk5pehqUK6pOnk2zKPT2xis5Cx6QCVyrVWcttLT"
    "QTZHUHk0OF8OcltRd2PXUWYOxpllpx1Hxl71nLKgXi1k1POb9PXnPsMocdh/zan9aXBk6Lu//IoT+4cnoUSvwe1hkQa+fevMkWd/"
    "3ptvlqrtC4ifycb9ArN5fSQXs15tuzTaSh1Dv+++yjISPkKy5uKYQ6R88kxwlH7NeRgYGZGo6debh98+ORkITuFosnZlFjlGlGPp"
    "Cmw4nGUw87tg319gdxvLi51EPlxW5kojlogEmmF+G1ctzilQ8bMYh8rCA/gpwhw6rOW/z8c5jFZwbDUnehhzO898egppoouJGtKW"
    "KuLTZpjj/2vO8Msh8UGHvn0bz+BZ11p9vbsjOXQB9vJTeTiK1x5cBdIU0heug9phsJWj7KJEEK1DeGesGWAWGsfkbJRzs9XQfNol"
    "TJ7jodZkRQXCzOF8k0oL9py2R7ymQ4hQCvJl65lr81Hif/u//+Grf48JuOskUmH6uLVW5DnXi2Moq/TUZ2cIjTRcJY3g4MgPQ29f"
    "vBl+9/b7niXl2Ac8lqvKerC91z58H8okVn2iGvuFwYFnryd/9krUzTowWee7DPhJjvrum19zJcTey2fj1PkH5+XUEcfaqMt2jZ5d"
    "ST2H1vHGYC3gWFw/ZZ7T4LHFq1vI0PzBTbtPyJ9MHld3D+jgjgDJtJl8O+/iCbbmLwB9K92B8Xg5F57vIQ2iM28CCfGUJsKjgmKZ"
    "E/we3wrWprgpPho6YHSFQ/ty4kZ5A9cfK7Vg76I9Ok90tYrPye7s2bCVSfm3CfMQk9b3/uHHV6o08uUvdV9HjxRbp37R118teLYn"
    "6GaTK2vkwstUHNeMyoKcairfwgcz/mglG+SXGXu3zlPyJ2U9dBXH+IRHua7zFJZcsSCxO/CIztatvocroqOki3PeyLRZk+KyNs48"
    "/dLLXLbbRxd5zz3trfOef7cl8vUy4gks9QSbf7CMteedbNKwkepNRgSJ8leJThYylmD9X7rIQYcDACOeEnfRlFt4rjQDsgFPS2bt"
    "bRToovzdq/rvuFHXMlbj+D92ET+dzX/L6/jNwNsX3w68etXXLYN79TtvPSrHeyQmoaTtEi5G1ANK/27QTtZTDVNo4yLqpP3e6JnI"
    "NNLbkRdv7dXQFa6k9g7hKCewau/AvxqVfyy36k3TVST/VqE+VijEyruFjhoRqnTqB4CWS6GuDnm6d4hUHy+ISsKJV9BC92gjh6JC"
    "vDmUCgOslBIpoUg58teQgAuBlzIB6eWATlXumTJQQNeomDzWc0YLVsmizOMlZ6geBkzdzJGscSyD3Cy/FRVI/pqY50jJe4dr19F6"
    "Ygp870OrUTQfuLts5+5UanXBZ56wM6qr1oYP2tZMhW/XUWMVAN9zJHvX+KmgbjpyiIN9SFD3rn1T7snaYOp0gMOyJFfcM9XtbMGf"
    "gtH1eNcNVWqAJYPWfIb4q3BhvLO63sX1ZQ5GjR/81Azhg3LX3mBYIv9ef+PYzZ5YCMrEfMxCPDUGXt/aLWq33jO55IbsvlfD33zz"
    "l2c1RO0efU5GtOszcfPAdcKpFRPDWqjd/bz/c0Up3TPGFvzuaw/mbfqGp+iJI4IaPwJLem2HVRUsL92gMjJ2g8Znhtd+rBVpOWAh"
    "VpecFSE1uGEB3ppuHWZRVi4uwQI7RQzLZ6AcXLP8L3qtlk5Mxh27l91fRkmQVaEL+dKqXUk4EoN087G6HGxMm0flhiBzqVvrpF0y"
    "vXB7i7aLvSxhmmzZYFNF2ktVlpqwYPXrsrKxhLXtBDG6DgoI2dJQ8zW/1I0I5KrHBuiUVjQRFJWWx0wDSS7Tvr52z0fPN+pTzSfd"
    "TvLJs3TM2alNqnSyMTwdPUS7WuzFfZrLT2/15KTf2ud3Wit1iWz7cwq+HBx4+eJbRyn4v/7v//Db3371B0yOHUeVSz/jQmGjGqdz"
    "6jZMjBLJ2plPhKXRv93LW6aMxGIq+7f7lAyQNqJg0CCE3R3sxeA2YnAq6b4my00WWIAi5psnM+KvD2dLkQ6YzqHpzlKBEaPAmWaD"
    "irG3GrR34fqD+xr4f0fXw/VazGBA08cDFasohgL05UyGq5Tbb91vPD5sQHr3fttSdKOAkJjtatgLHpLh+E5EPDyeJJ+QAf8rKRUa"
    "ZQ5G5bvMNAGG7FZrfYYbEQeh4vrcQHjyFl3DYkmAEmCYs+kMJ1ES6nmg0YB3VsuOhzKIQ4Mp76ZDQoGBfey8s5sLU5MkkpHpkv/G"
    "RrOPYVXz9zHL6n/oc0xrl/rSs5b197/3Alz2nSmLTzSidqSN7DLJU7RuBVPojaoRX9Xg3+oDYa3PZvg9ojbj7XNgetq/p2JT+27G"
    "NQOYiU7nXFdua/S8NXrKTikP0oTU/v49alTJsoQ/nY0Vr5EH8P9i5KMZi+yJFTmjbAgMFspAi2oHpWmeusOZK16MmlztF11bIxQV"
    "Blb/jbskvS+l6Y08UYsyydL4R+KVpeKx6dyqHJjNnKtzfDpL1/2Ew19LBPJ2YGjkjQdMst8x67i6FWzkHUrINIIq+MXo8c1oB9LU"
    "/mOz6IOJlEMZO1Shyu6R+BHjut2UDT0L24hk7lVUirRBXBmxpho5mqxMF0A8trMu7naMRB1+HH+eME5zyvZUf86+wFWf2RZOOczu"
    "jD94+WA9f6k9xJO3Vb+WseKJwU0eZMYBGc/kCPOW/5VrGQ4JVWqB6C4Ehwr+yYv4wzLd2MOXx5jBcJHfJeq0+E//1z989Y+/+xpW"
    "0X8EytWlJpEIuCvREepzbqF7rHodTMjRcvwJ55YnvNbtDoDVl3UZ7Zox9WI5rNfTPuTFrcZeu8L3kVDqYXfgerrrS92n+A/K2x/P"
    "ifY5ucS2Dtqji8cR7mBvzg4QrEToQyaJKCPVCZ2K9rgN/2zhQ97dftD97ulvLKuhuwr64zxOA6Nn7Vmj7uOndURcm7GJ4q8SDY/4"
    "vlJxRDpKBG3sGFopNvy7A+qiK4viGdQudMEYpTTZGewMLLuCWHzTfZRWiN6hxQeYY4LnZm6f8RrpIrvmTV/IhO7zfuiuvAWejQpq"
    "82FiH6886nLpkJs730cvX13ZiTy7aVac7TtxzSN9ADS+iXTlr/9/IXQtBDcf9Jpce3uwOMW1wPvrQsi4dWGtgTkbxpMuS8FFYXQQ"
    "naJz7RA0Hcu3Brmpi8g1o35syThmDRKo/7LLx9Nr6hsNj3w8GB75fIeNBupTPbZ/5+XF3Eu2mzPGD6t1SW25cTKqn7bXyn0VDShP"
    "vh03rNMlVP/Hj0BR4aV9+jQ1jvygRIPsDJj3v4DDhVfRKyqng3yktVYMtyfbpQnt1mO3ILvaFmwb0Tqap9jiYuhHuHLEPZqvdnWs"
    "MiUTzpfC/PWnZV/8jArloKdzSiW1b6xcPERCOpE2MJ0Ck59bkpkC1rr1Z/2lY6zPZywK841nVoW7kV0Y/9jtyovr7baxO5BhdDQr"
    "AL9OnVzT2Vuf6do4uh7sf9MG1C/GZEE5LQCrGaNms/iO2FMLZc982S3JAMrLrTkhUuW4K1vwsJzaWcWHlg1qM1Nr3S8G+Tu1qTn3"
    "eRMYf6i48hrRvq2dHOWnCPuNetw5NUxw5MsIPZcO2QUZTu0FSglI0nfEAPeK/kye0iy4Hhh56lLepFzUbQOTQ9xte7JpSgB8dr2s"
    "vyReD70e7BFQM3yJ+EsqWQlrnvke98HU0Wc6w3qVT15c//jHr77yiRY2xD5b0II9yYF2TiWQdlM4reqCZhDvj64/NvKaWEmZOWDw"
    "lJ1qHdciLvYPqwaJqBLvdF9HddYu3pv/yrlnicu8VBlzRes15t9do0ynUEWJSVO3mG/Nkf4NrCOb4WJD5Ufft4tFY3DKo0H2zq7d"
    "nRXGg8HiZJA/53nYMx9rFL/WyxpMrZo+6Idgb5IpPgXZzHZW9pxh0Uyzax9gR5ptG6DhIk8IzOb0hGseiDoqecQy5KK5NnHY3ZYf"
    "PZNYHL0SZJHW8od9v7lZ+6+HZGcSx25nMw1CB+Vnk1lhmlRRpPvhhlE0oTQTrLF8wJMGdueGfUI1KmKySbMQze37M+uSmPBd8ynO"
    "iTDvUbr26HN0RbBzLB4E6Pp9tuuX55DfluskH+SqU+ZZ/LPH0PkqwMzEvapQ6RyE7i2uQB9uMxP6Smg1sRIWkrKYHOTs1fCbwc+L"
    "U11C/ddALf3uiaVSppuuzWTBgZ5ZcCSdJn0uF1Zdz8dmQcw0pEr7YyyJmfWvxovEUKVG5Y/WQX3AztqtGBs6gKS0CpNXqOPclJ9R"
    "m+4J6LQVx4+CUD5etvhVO2qe1j3iKaLmeusoDXLV4qqszvbUewue5a/2LtrX+9QkBTy2AgW+VmPG5mLdL7TJ/9rUENePzAHSE2Fe"
    "bYaz563FfLiwa6NoG5vQQJozSLldmSkxuBcxc42cL/9pUr4Ki0chFD2x12FlHMi1yniwNGc58pPmmLds3c9gSp2j9wnOXa/aOWVi"
    "yDUSrK2RNPOz1hVrWf+yhRUFDr/OsuqZ3epdRXHpLA/x9e61ByN9NfDDjy6QVmx1lTknprc0+RWlo3DFzbRx5DLjgKpb+anwco45"
    "xyC7QKEtVl2ZL8YSmF3oOxnPPW6vh/UOD/zuxQ+Ulf5l3yIurOFONKKlUYRRyhxbAluBd66JWeRPz1iCcNcyPsh6OWBCkRRR9hr/"
    "iptCW6/+jn1h0rh/5654NfD6ZZcAppwF8vLecvY1MKni4bhEXco0qF6rwLnpwwHJ8FQVHDHpQyjBzW201oCogI/yUA1npozKZWYc"
    "uZK7B9tX1rq4YuU1Il6jqjIzNKMeBtQ8HFVX9JExyo1mkNtBxvfh0ABOc7Ot3SPHCIajN5PqzBY1QzEGp1pbHSn8YwjSx26DinaZ"
    "Wxluol3/6nRjuhBQvJChDLPA2C+fAJT4xNDdJZP6xXtTa06uUozVVMnRilIW78A5wKrBsQf4jFUj8wRqUpHHAK3IQ+/W3w3/ZXAk"
    "/lHUcZRmeRf+k2pPjfBvMiao1RP4spoPsletCRn0c1/BvLALHC1SPXhhvipNouuw6+by8e9ey/Dunb1pPqXZJA6MCyNbyODYAgOr"
    "o/RgucOfXhOTaja85+2gKGBraqqHiwqJW1TEjXia5XuLTmc5WNuxJQJZp0Z9jydtdgql6NwsDZSbp3ZpAbM1r/wytS37bZePfKzs"
    "IBO5ORasP4SFW9fdbZKimhGNv8Q/+cIyZmnDeKk+POIWq+kOG273kGEFnz/ym6F/CRwZl1HMS04YC+HWWwRpbG0vqmgZ0IdhFUoB"
    "7Pmk0481mkfCwf8NaWpt3qKzsW1K6CfoKsXuSK4ajQvVj2BOEcR+cxudtSPQrcH7uQvOj7F90k3kNnbHH+83VROiyY5Aw7qPYiYe"
    "jb2opl9V649P+qqry8bGrG36C/6Zve1QMzrSY5w4t04cAKq1eWZy3BbM5mUipjjj1HJ03DnGTHsCs4bKuHFmuPvt582Slj8Ytb/1"
    "JDnuDDrN9nG7Ri7a7PtNCK9q7gpvsYRcAn5ZXgzr1zxNEakqZzt7HK1eSf+uSbBo37cPkyz9hqkHV9Vns7hNsOgL+0bfGWcMkx10"
    "zrz5ZX5JG/wO+XuryhEpWqht9e/uKOrMTNUWnt11FpXCZYWNbRdRmHmPl7/fhI6V5tdN3fKwxAHHZ8rXv9z2+6/vBkbeDsazlCrx"
    "lOaLEoYcu260Ie26jOk/gH3hHjo/SoKcdFl7k9jRscMRS7l715/yhfZOmDNLISBomXTs3GI6q81ghvkPFSe6lq2Mxo7tPbAnbOwg"
    "ySsm7HRZdjbs8skSkinzDwZDY5nfSUfZHkN6INgHdS5Z2PxZ6LFfqUTvjyfucZ5iDynLr35n9c8DQ3FmOX16gjnxXFMNniDROaV8"
    "Y2l2aobXS9hK9dtOAo4bQcse5x7XoRgaakvZDCeuop4lLPfktlyIdFdBYdPloHqfn2JF7hPB+yP0DW2te9y8+8qrvY1WJTKfaxbQ"
    "ilJs39O1UaY7LcSkjoO5UfoyTPtHTU/VGEnj1joccBTALoPJRF+/ND0R5lKcMONM+/ZWNQKsl2EEM5KtI0Pnq3910lkUrm8fjsqi"
    "8WRIW6crhCr58gCyaCkBR8pR5DkvrvpqLcBRfoloJSLcXVYewplwtMQDmQann2U3Sq/Gv1W/MSND33CwJVeCcyjCL32D4m9Yx7bv"
    "qgWGGbRy4KzpL2E4hr/77sXLd2/jRL/acg0yFrbp9zUc7vhyprDrFdQHV45Ml2mQjQ5jsbfevpuh1+RaoymKxP/iVN7stYPl4eQT"
    "5Bvl/Ts7IE7W/OY29e64fX968ePI0GuDle+fnXTTHk9QOuEKrhp6GIYN1Yr/yRLsJiP0dL56XLfnDmgXjyHpPV0FBfhJpXWyywSO"
    "PvePgyNDwy+7JiU290qDrOOQGIUB2010TjKk2TZzbIloesvLFm+jCf3bfVKrSQl1/OFzvh5+O/jmr4nR/zIsoePAK/nX28GBH754"
    "rGdlMZFPRj6l4BU5C5a3Hu+zX/xPXq4MQw8iIlqDiEHn00S7yF4mO6iS6Czf0OybQ4fAI0OvpTolyMer1BW7Olprs+01OYk3CVuE"
    "aAc1ecfOH6s5+VEyrYzTKjW7l13r6iaH15OqfTvhMuW5fSPCYP8RYfRNhmH8AQeCsifDDFWbcAKyE1w4hlpVNoEKobt6PqVAg5kd"
    "X0xA65d43vMU+HFTk1pIuxQ3MagtsYgFWVs5ZZjzBhtvAfjMCApASP19qT1epji8bCmx2CiF6VCArnWyFsEoVZjLDDFZoR7rZ1hZ"
    "o3OIrNe3gvRe0Dw12LX9aqxCwOZXH4bo4BDqoStRlTYLQAxxLY+K5FgD4XasFGGoGSdr/KqT2zFuc61oVG30YqgV2k4KEvwHcyfm"
    "K7Ia9MPym9h40JFtnabJJGUkPWX0fLycfX73qDgL9FFjqI9MorcKESZ9Fvo7joDcnsX3m0jKKiCF3JOt/HZnd5P3bH9YNK6Nzjx6"
    "T04x/7LVJCCSV9BJWhN/y+aqTDqAVKkUMsPUnC+557UHpNxEpg5cDVNTsJjn02E6Z6SWpxaR9p1apN4bO3VU/PMMcaSCidxW0u2n"
    "3dHUCHo6pf6te5+07374ZmTw1asB37PiFg2nVassc6tiXUrbfjsKkY7khE+rNfzdQBTFyO7ncmZPUTCeAvBd0xSOKZJbaqnksnek"
    "POwqdxGF6efFqZNN7lTnDvtdJ4hVdTNL5IJNKY5WOd/a2ZLx9R745dCb7wff/I9+5H+KpV5/GnozpNC96IhRBjRlXFwDobOPEPQM"
    "KF5zYwkkIJWsLCmQ+OiWDNOTIIPokVVQhjrGXRK7WYHH33gj0/to0oH13Y0pHHDTZxIduPSY7nY1q3tblDg2ZYvpMyoqRFVq8FQp"
    "2RTmRylcEK0eNkiWAVnk/IlJe8sJr4Eg8KIeG6pBb0mkk7537iZVJHkS4a9719RNJ0sqtmzihFcgh94Ouy/cg7fOZsBGzyNuFh4F"
    "mFh3byNo7VMDI9eTR6D+hl1k6u1ELZHfyci++HFgKALw7uFVNmbbUxedy1O5ghYQrwGP2LuOqSfzDAVbtGzE/K2y1NeoO20Iu/au"
    "rZjFCY7LDzF6y/IFCBNR6i6honm/Stq/cCaaDn8LuavKI3HwkCusr/BZPvKC3w8OvPTh1srqqIcdSvl4mlGwRNmD1ZB12jtyo2Lq"
    "UmmCHx4rYGluf6gw5YshOj/Ag01P83XDq4L8eKDr29b1YZjLs1gb6zgYv0LQo3OpnUAltWs1T65MXuoVCVVjNZFv3g68+rNrSCsr"
    "+aSqQLnScJTzrYyH+6uej8LuQ+NRZCeBGLKhE+cGUWxuC4yUbKQqZggeaEHtAJyoIBL3fQjd2k2n7EmtM7PJppY5peFdJP3ZQ6/s"
    "GQPABuBe25+nQIyn0rwcmRrr6J0Cmdf5NDZcLs9QPO7/cL5VwFmuh2lQSm1SC2PpbkwHm6dxokpHDeroVp1zUroO3x+BWnQFYx7M"
    "wNi0y6MSEUDhCaL2mnbck925HqSy+DyVjpVbTP70z4nlx6pccsXht3vsbrGq0KGwrTqd8f3WahE+ZyPvyeB4OTbqUrhFiUvsVw2t"
    "XDkPL6m6FebKESxlZlOTnFMmCu2ZmVNMCJUXTOFAT5MnG9IPYVtry0pMpGkZkLdjT3GMqPrsytuftjr0pO8Tt+zEssrKn7YC29SY"
    "VQrwTOtqsfXhIOq14FLIzJh9LFG4RWBG/ruKKm60ivNhajnM5sPktJH6LefbyWpMsjxD1QP28IYLK2EuSc5Zy9o/xtIdNyHXlNd1"
    "Y3jhxVB67En+OsvUyO2OO5XmsYlTWQg45Uut5EWPRR7MrBmXUFkW3R3utuAul+6DShKKn/IQF5Ph1L5e2b8noX3tAvuaR/levK1Y"
    "CmNQFB1lkEb1D+QPNt2DK6ukSMZeuJth9Og0CWS1Y4+Cc7vce9nD4Osgq4avepYPK52To8i2y8WCxCyQs26Yx+8eG3McWtxEhyZU"
    "FuNYVEaNJbNVVLsY92EIlFru1XAMq5ZW2zh+6ObTdp1k5WAjfhn04fIwpIJfOKD8Hb0yUpij+qwTIFdzbEMcVDoJOBfTDflWzxZE"
    "e9IND7168c3wwNsuhzm4ezCi9faoNEMFeVJFyYEa4vxA22SBwfPjSzn2VTgAT+wYjA9GjQ6GcqT7Z4ZEInKNoHDqLT1OCugta/P6"
    "+tHVl9D2AnUv4lNrGYfwZuOh+16M/frpq/84MvxfBr+NvbjMHSsVWvsBbLV1WAKLf5x6d0ghRt3ZnmgoPUn7z7F03kH97bu3inxz"
    "alNrR4rGvCR0D8x9SHzVDGhPG+Dkv/zHp5vAoTg7g5cu0dymBzWWgZkeDW/GuSNbl7PheZ1QXIn+2iunTlnSBPitD7fICtq8g3H+"
    "bq9N2vH9cXsiAhB636C1k3WBFkPxUuuLXG3gntfzWEWEjEfg6M9jWxJHlIKMSLoQeS/LmnWYb9UnZO/Ij1mhehjLfuGS7LmtCBR8"
    "fuvJwevJYb7XtERtAc763IkiqGMWce6E+jYwh0vHlL6ULdJO6DLJn+LBqO6Abowzl+rtdaqnm6SyMgs4ffTEE+xyb98MDL1y8H35"
    "CnSym5OuWGfkh3OzjGHC+oyD4rk0EyYxAc4YCHc06gCwnB84ZG540WidrVlvzVvXPw+PvPzykx04PnZv4n7N0Hj5POXKMKkPTSux"
    "iIvOXRkWG/Wb6v8dlFyZFg3rBUB772aitRtMXXWOH1jLjefiaKwNxkR8/NQaiF5rlfZOmtaSnfnIjV/Aw4o6jn051s5kFgh4Pe3Q"
    "Mlvd8qfXpzVPnsIC71dlm8hCiZ/JzCNCwW0GjBuTMwrQmIwkn7s8Pz6mBCEIcTUT4C2Q74f+9L3rntOtWikC2/Rh1UWnOObglrsQ"
    "2YisRbpZS8VIcHXuBDU5LQp4dWS508Crb9790HXY4PlzW9DSqe3JC/MqvsF9PfCjfbr9KuqFVu23s7ENsbSNbU1l5NEkoyBt7LLU"
    "nDgXyFyr7qbp7h5PkoA/zBRUza7gZTA+bVHqUPWOKgq7QaXRmT2OuY5OkZAeE9xVkNiveBGAt7BcE5Xp47p7QPf0pXifM6bmmX7w"
    "GkXpiLHdln45tmSu3i4tyE8/d0jFvjnNtVPa+V5DrZ8A+aqqAOLxG2ccRpDlr6Gsx40lVzQJ8wUx8EnvFABT+6Fxkum4liKmA51B"
    "rP6HpaBSlMfvit7bt6NmrWv+lHlvt9ueGDnv0U0AvZRHwK2a0s52halz5mJRFdI3IcWD9iw15MMwfUyyl+cjZYVPXx9c4L2VcXQe"
    "qRMZ1xxZTzC3RovgBcisbU8ng8aFi8HQ8cP1oiJnVMgOJivki5Q91EmsdhbWTa/jwjqOQl07rAi3VhrhvaLhGmfI4JfuwGpQyMTz"
    "NHYbwZdMZyVaYY5Qjcwyq8/yZF2nmirpPJ3uXtZI6w48eKIit1e73utVu2ZhAMEYmAayYjbpQLDtwntHQ1ubSzObzv4Hq4HlTnwC"
    "uJ7Kv3kH1jcD3/6Zx9A/+TaLT99chnnWF+29Dk0iQU9nFRHebR/OgnGgeh5UL0nfLLGgBN+ttYoRvV9pWKV3HxAiJjibR5uCfs4v"
    "LgUPRfxMzwCXlr37LP8PT/pJIbCptK4uRUqOlqslrEzjRwmdxYXoLF07hdNoOTFMCtMQenJFoc7xWVB+aD+cmp0tR+m5OUeNJ5fK"
    "cbs7k8G2DY34eTiC6UmXQDB7AcIr+kwxt8xWZ+BRKuc0upPkrCjntSHugwwp02soC11st9YWw40HAhEhi6TJ1yC5JocZoAz1O6+o"
    "FKUilGGf0LvI4OtphlNn4aC3KWZNjzgJKNtu3pqh0EcSj5uNe04kYR1I+vNd4P7VlJhDLbkaTjU0rQMGeio8uo40AAbLFyyhkWnF"
    "cyLySjyQ3xVbZ/p/NSNn2MPXzxBGppqyfVws5Qpduv+BNzxqBvltW+4x2XP5B56hgFyQo2vpg434fvDVd15f55Fmg1HFUoCOumxr"
    "D/ZM0s1mgu5KUT2TquMmVL44ZN7lzDRy3GpVw7uMW7csteMFjPEHHs3A+3pKiLgH/dOrgTdvXnwrxuG1j5dDKqW4KqGnykbPILzX"
    "ufHFeEYgY/U0YuSre0qHb4d+GBxxlN077KwEguEWSqjyX5ZI1ZOYYWXAVOk0zjST6nq5sRDoNVIel49naVtkJmfng9W5mOBv6Q6o"
    "tuKtacY9WQqTdyzw8hyVrfUJL+YPlfd6Pw+9fjn884sfh76N8ENW1SVGbRXRYk2qkCFFpNfvWxtrUVVYAcVpGREKIRPYKOYnKttY"
    "IRlIKrHgch6XN65eupIg94s6/Vnklqxf0ONtzdt8M/i9vI/Xpakts6Qx8SSN5o+osUz1LncWh5ltw6ahL2CUlp8AMlsLK9TdQrpv"
    "7zhcuQZ5UmwSRnBERPkZLbGaL0gEcnnF48SvUaSbcBVUqxP709o2LOYJm7yWVbB3qLs+40ycQaDHgEV8ybXl9ngTCW95SV39pvVf"
    "QlPZzZlJpBmZGy18Vg2PQ94vRSFz5h1RajOD6Qv8SDhKgzc97eyy9bLNWbTWVFlmZL415M6CSVLniKpFnhdLNXDqE09k5RzpY801"
    "vWEk2s79AOblyF/8MInPQWNEAQeadqpk+RWc4eE/f07BAx//pMGibw6rYIl+oorMU7QC96ILOOo5pC9QwbLhCzaMnMhrm0gj7F3T"
    "wjh0VvthAnpx6Wl4CHd3ctzgaB0tBeMpgPnri+0PFe3LnpOfMCeh3aR3L/Y/I0Gqh5K3mhms27F0pWuxf3JNQ3uEN4Qlg3cqD5af"
    "icfZwdwB++i03/Cub9nEuGeWEatrap1JGH4rI//izdDLwc+YNVzhk6pUiBIkfl1+cI25puNdnJmNJbKWujJee2edgI8nq/QaQg7B"
    "RLlVvCB6pIch0cKPAcaiIr+eoLvU2h3tAL353qt3AhHjSXY9ARpIkI0J9tJXdrRey/4eevmnwaiuqbrKTgsOroWWfHo/pA3o8Jzh"
    "fInRgjk91EEnKpv0nmF+Nlh7sPRS//k1PyEzTy/JyfOY9qvFMrpv9FQJizcu/rhUsfXFMouBpiQn23fpyPQG1BcB3inuqEOVMUrh"
    "WsKTY9zkUjZQMgT69qxgLPDcCZx3to2ruCd8CS3tYZINK0FEwiMmBLumWEbVpbaGOrTeyCU0TQZETZx8jB4rHB6xYc1l58sZuVIt"
    "r5jWtakpQ0k1scK7PzYLKJuPHXIC8Y9qWskQM+bByqOA8jRvOCAqWJsBciO/H+TvYBaaNy7KcorHsuoHvnv7Efwk3SEP5GhyxBq5"
    "meqZnFMPWmyW/9Ym2NpMcv/W/QaxEM7LsHCIdfGD2/vN8Pykn+Cz56n4otJP3Aq/RR5qdKpXw1zPY+UBOg9efMGQTZ6D0Kd+9zZ+"
    "hf/aulbBuvC+yod2r+RQVPDW2FqtatcUyHNK8Z+XwtA99kxc+FjJEUBD0U8vC7t2pOJEETsQG/b4NRzJ+jXVocoofAFcHcSkWnuu"
    "Y4w/zx20dpaCyhg3iJy9XrIBh6gJs0Z7W2zmrk0nj2IxTD2rO1x/OzDyUSCvhweJQ3kJV+P5iCVns7VkzFTulAeo7uhaJQiFD0MV"
    "OuWb7EZ/9FwUEeQm/gDkmHK1L13te8QVIVubvu/MG6VjYoZUusRKLPe6kQPQdWGWc3UCDtE+peetuoQW/3kPqQDDryjTmk+yhoDC"
    "704yvBl1VFhapmHxWpcCeiVtSxCpRLBJJSZWquz+EOiej3m/ifWcnSBSy2h5al8MT8mwfszWGLYdoAdLqyZEp0aHWFpVVtI96FYM"
    "V0VC1uiODzTpJ4hK9DqeJJZNIVXkdIM1InU/izxsrC64Q/3elJnodKVi475mCuK4EiEJGKcFnwIbqoBgR4RhCwVnGpxMoI/s4n1n"
    "vsiAhxhOObX6UDqaqnU2TOw71W42+CEOyXgKruxjpNAnJrNxAU0pszDQ16pJiWOVtl6TFUqmNaTrbqA5gdNGa62eJKt50xTRdohK"
    "lWcw6mGYlhW+Y8Otxpz9l3rVsMggvipq3XVLT122Z6VJ1djLN7odtV2ygJMo3VPKCJNr3VbGzTofjnQUD9I8JbUb0wCMtvFVmaL5"
    "Yqx7cjIL3yI5YWnjMPo4uw2GZS7rNW/i7edvHbLN8pruewxM+tK98xUvh4dHXrz1NWXxgFGPCRbu0J++78P4DxnniWzU0BEjG+MK"
    "8tG4bI1lI0lnZ88HPsQhaNr29Kyx/fadfiDa69GL+P0Oro3pfvuxNg8JMyC5p6i+Kgals3VlpkJZclhiNVgZ9sXWz8Dt5bGMcjcj"
    "bTHyaXLhxB+ID2XCHcVjhyuzMH0eIhTrqDKOE+kSzaFoa1pPYrUnp/Gx+1K4DohutPLRzKvK1+HCJRNqQOvvyApBtVverHOqzDUl"
    "W9nSPlI5jOg9AvwuHlHJq8cjsNd11lWSBw+64q1ZRnysXqBCITNpK4l2LzZyhHK6rAbSfUgt5sXfhDbgSkkp9yEfQn0J5dw6NQ6A"
    "9iUH2xNI6GQLPnyW5TmycBn23PwVGgIPmauES5MZl6Pir4nR8HoJRbaaeNKjaMBEUWzJAGxVdhyidxZdieN5rOHggwQRMC6JqmzF"
    "W42hrgnyUH+3KFfuzKHxwbh54jEf1yLQeXdoqBNlnIv9alSndJMIlamdstsSEUXRWMbBvtSa2FQdEdYRHyJNePsWi4dnlelIyB4G"
    "xT2/WaG3JXg78OOL73FGRU1zOKzdNAGWMn3mD4pfsB35duCll/Ya/vn1i7cjQz9GKSdQeFcOzPKKqXxTIN1kqXGTw3imgYLb4rCe"
    "rvji3jjTdMQNLBQI2rRhWNBnBjhUle7bY6iZEIiIsiCb2V04qY1WJu+rFUbsfN2Y9MLExwyql350KT4eGp39ANOAuS+24RrIAszK"
    "uTxHKHXnYQVZBUtta/NF19qKW77ALPmvrAkNH5IXAfG32PYSjKPzUK6sxYdj+WEt0mH33N3FiWqtzSI0m9hisYK4ZBS8pseIkfM6"
    "Uww2MdHZ0WBeU3uuL9uHeX7iYeCQ/eLJhUv7MeFnh9jUOXSovnD73jFauB2H57Y7zhFc9D8bopRB7IRwC9wP1myGwxCaawYnyN5R"
    "BBMWj2QnvZxgF59+9C6o2qgX67LOpFDvFG5QbIySDtkgu9BKn7m23nDlwZiUXg9gIt+P3l2rNUSLkoWts3L8WFujd0imPgONSxn6"
    "AZkUOS3C1Jw7V4BGZKao55MMyxno3RK3USOP0dw8xRV1K7kqj6vGwKOpNr189pNLvxt5HWdv84WJGMrAaqcfzLmgXpyThe132R8H"
    "3ryJXxabTIHdAH6IkyVLWdMVPno3anhRsCpzDCYXwgb1Uj0CFPr3lV3w//z2N//4j08SBTgcKPY8e2azzMlw48G6fkzR8AQNx654"
    "9WB0MjgA+hMntmWvJfrTZZMAb5RtXqp6NPh9FG6MwwNL2aALZJCkOqKud0EsxGUBeW5N/8r19fzEkQ/JB00t+C6SNZOf5CS5ogOb"
    "J5EmqV4yhkTFQKyLJuE8WAiiYTIHaibYGQtNVdyCvr6y3t5v0oQRH2jwldq7YHDJEgUsQMkRGYaxfNwKy9QeAIeMQ6mx4J9YSusE"
    "xF35An+cScTtKEonGka5w9KeJb29A3NeqTgTz6hPOVpj/Svm5Z0RpVllvwFmXZayJi+ZLfWBCG8H/vJJ5tw28g70SUTTyH35dHn7"
    "aVJ5AoeBw+m4WJavBfnTvybkWFgS7/ivibSHWZLHNhjg6TO1GrFsoVOnEse5QJ0uVAl1j8pUw+OYy8I7ULo5oB5B9ZkwIijiDcpB"
    "qE4NHHNtOwYqMVFXOtwkO1sUI6L+u/xpPSWhm1xWddQMcafh8pBLyTUt7y0ZXMCcq7kvpk0p9QIDM3ZltmD99rGWVp1lDc5lTRUz"
    "fFR6cy7u8Fg/mzcyOdgC9n1kGHADNVYcochhNP9n2mW1fBhvmrVXe+b55Mu9Lth9Bf8d+BVnJDuJpX5PZc2qF9ZoegHJSi3Ixb9u"
    "gQXOZMLiL1uicvEUCzfAttkCJWzbfNUMUD4ZJGcBgPAaqpW83GTc1YbFVpat/oMaEezScKaTnX1Sv8DXDPKL4LzUKEWdMXYbJy0B"
    "7Z5JTz0F4/JrcSf6x5Hhb7yNjq02+PKFeEmfvj2NsYjxIBnTYJUgfUCsOgXrCp44Qnv2yQxeil2WKhvk0kpoWJJfNqahsK7tEa3R"
    "spFjX3mQeCvcvA2y265lERuxkJGPmfTuwyE6oGqnzOZAT0LccSWtCbcLIHyu51jgE28bhQ+XB2yt36PxhCSQd1d4II3gzKStb4jx"
    "hOFbKjpgMQkE280Zky3T04Deo2mturH5M5LGOEohHDvjZ4DknK6gy7k2TzvFus5Elk/GypX8uP4ERwricDwGLxbjflkq8rLk8nC5"
    "JsjHakHXMbikeKJE6rLZUcjJZkdhh5LOHuCZxAvYXDe5OEpD6pU1gI+aJ5hMBYCluixrNrxNhqpJiFOveUqfoh+pCyIbG1GbbOm5"
    "BWRowtbBNOCHtBOjwd6J/IS5I9uarSWY8dNgbt+0ppzttJs5FHYr1156THNjeCj9KIIwNhlafJ4H02+NHYTn9RjY/WlA+8NfXkcd"
    "3p3ZuvbAIe0d1KZIMyk+G8obN2VvE34z+OrVm++Hf+w5FoDZutWu1o2BJegiFTAr2yeumMnE72BPyWT84cWbwcHXXi9IeNkUDxZq"
    "dhvTmPl+NsLUX2kIVFB4VdH5WCJMX/iiKjgQ98/beWz11th5WJ7HfpPAsz5lmFdTMxEs/PMyfXBetOPLrRJmRNQViYYb2c/qpXP0"
    "Y0Pd11zZbet5FVyEOnHKnHjELuJO4dZn/W7VJ6LWOpAE5cucL2N/4Dtey1MhWlf12s4CxkZXr4LnJGKpr5ilq0Qp4ei0BPLt3fFW"
    "asXYnsQCNEJm5g2MZa0JJGfqNhbmiyfPWqMsU5Zde50H+qGuRRgBkDRfiohRXlzpd7o/GaHPBl+/fTXoJV204Q6kl2IY5nx8ngGd"
    "6ksFhc2oK4HBjJp9pKFtCbszmtV8gpKb2IZek3u31wFOhkn4XP1T11G0Ej5nFWDc93dJ4ddKTbbKh+1kxiW/DbpJCYfRWJyaRKZ/"
    "Z88TdvUrAYYDce1BbgFjp6vFFLvVj0P5/n2V6VMSUbXmL8PcNFGZcsaBE8Vxw8A81VfaZbR6Ovh+DxFT4lKdAVNkM5efjKddk8Ao"
    "KqINJ2P6yK8HLKrs2IPBYyGYy8gGB4PqflNJF7T6bhKbKb6DC5+8D2rNaLFTKbTX0lwgpnUPjm2KDkx/Gwvy9XgjPbPqwdx9VOfX"
    "PgMTgmkGOv6+SrfCc1sJdCZNDKhJPXrHMHWybObuXT+f4ZCenQ+WZvGiXMmzZ/EeVOvDAddYYv8BRNj7l0OGXg9/6Vl7GI2lox5N"
    "859h0rlnGeM9a8+5Q7ADi7eAryu5hPEpLZGGK0qGUzdADlj1WxDv4Cb7ftjpJv0TTbpPAjD8s25KD8VnLKDCIWObZPbQEOwto3WT"
    "9jEqevb3RjXJeucfmbZisr1I5YXgJmMYb3Oz4dKhOM2t4oULuhDmpqqAeJ8ok9I9pl3hHltyLtA5Mb0RpSr7bi3Iz+cNTNb1HggW"
    "5IkYuhhYxP6VsqldIKV+vYROAmCmToP9JXdaKnjm2ClsMtRTSHga7BvqJ8rLuJ031ggqRe0tsjVDTYZ3NraDuwPukT4As7Wm5mjN"
    "1/y+LOWvjkhy54udFfZgmHq63F/FMlctDcAlG/LgvMxlbTXZDJVyEAYTs06tzpRfZNWNXbUnptrvl7VnMs+BUCx6I6Lhd6eWz0TF"
    "R5+64KPzi31eAHEq8fla0mVllC+Azb5e7hL34MXoDbTfF1pjy+RRbs3jQA93U+2pi2DGiWm7Jrp2eUd+1F+f6iYE8TAa9GWwciB1"
    "cWWYJ6iOHgn7RJHXp200Y20ia2G6xnQc+m0XMddi9zxXSEYKtQMKDmHaoUAyvYkfGab7qjvvTESnCoSMctpzIABqrTSC8yUM0/RJ"
    "a+5O9oM9HOPCf9An1pvbEP085WuXmABZc4O+fe7FnueRgYFjq1bBllVvLmKGdX8IxRPZ++D6SJCedXzZzTog7/KGpTXMzsJKcL7c"
    "Hp0n7EnWMciVG1UnpGKOQKcjJDNYbIpZaF9oi992nikqCkiTRlPRThZ0hIDyoaoeR0JbmkzfES2u9o2e+D1IYAmEKFWQqXdWVCl+"
    "vgoKPdUJZcULQdLS8cd6i74dfvf6LbrGo96iyAdZ0B87eXb44hvEU208ylII23ZCE6yvuumOOJJofkq/WmhWWSOEB7KyYlNUxm3L"
    "ciJUYrjep+ng64EfBl/F+Eubp2F9xjGLuGmjUgzIEHDF5SjAMV0cubo41myFkr3dPkwZUuTmsg+ucqoTrOYYO1KfcZJ5ZjgwQbrC"
    "sZcZQRswfxa2XOlZgPmXM1jrjCwKwI2Qnay1OnguMsXVLcCRPuRjSbr2dCM8e9CK8V64uUqmJ0JY9ATawQtlXQaCDZv5pHK0ThnX"
    "537b/BlctonwvYTdpc5qHsonShquop/J8FwM2FznJKM0oauQUBFzzsxhUaL/aUIzw9ESei6nk09Uf5gXsPlxLBhH6eKQP11T20NY"
    "IbZE/bU7/N13hGaadXvcxLFpA2jHMd7Xlsb8MIDCPx4TM0EHx/9gRcx+mNkDUYP6ULYPCva4d8Pmx92i761UhONcmBttrRbpmCj5"
    "2QkQcGzeWJk1R9HYqd+ujoftR4XZ3bHOxggJ7ik/qeCi0ah3RZM7CIaUeDdC/OCgU3yTwQlYKkOzy9nVkIkY2oD0imryTLJSd3l+"
    "3zhg8yWUFM7mw40J9k22p0phNq9IjAPnrfeWZWemVW4OO0i2FBSjTWBkp/Hb7we//XN0OL4cfD00+PIFcD2+YLolrZkiPwhJF1jc"
    "xBm3BikZXdMfufrA28En1zYNs2tN01mYge5FRGDX92JvBoZeyjn+0+CTVK2hM1MlW41iWufzTsfGt/L4ypcWW6RX/ySGUtedwAw/"
    "M+MyM0DRyhG3O25A7flstDicVTWFEP0OEgAK6uuDX9GrtstjsU5cLgeHECaCjy62KTrrMeW60T3IP45YnTQHgvVpfI0ltSWkyL10"
    "haHxpPj9wcxUu5RiFC2GG+AHmnzL3NGf1mXwtXW8Yu8I9skqwS6y/TubvptNcc74BBMUYUZASf2jvoSz+Y8BFaJFGCviu4eLV6ep"
    "gsYmAZ69EiG6bUvEv5h90t+xTA2KNZck7VUG91bupzyCoYO082XLwo+NHM4w7b53rKZGumdpP8hNGAnd+grn3HKzJBw3S8+H8y3A"
    "pzwddr5e32OyNeGzHOaa7QzKDWBx4h4SNkFuxyFblUeD7HJTzDUiJsohxpP/dve2cQ+Eq4sSeeDHKMT9JloxH6c9dqyHeCotozKX"
    "JbaeyT8KJTDktUc3a8YzUxhwLabT9qIXWvw6Fc/USktDAudwap+N4+0p6Ny1CzBpSHNmk5o+PQ7L852dD/KxHtufXj2fi6Ikcmj4"
    "p/Wf2G3zBB/z04tvRgYHYNaUSXpgRI3a0OufyI79enhYA58eKCE+Gq4JIKjyQr/5eUiO3i+Mqs/M8t/uU1/6HYaG1VK1c953Zrci"
    "NXodMgfBebzfVm5JBcjB2Sk7OkOT1/4ZFW7DF20f8++RNeCvVK9uGzXwnc3Hej2YItmL0RWg0dzAewfjyolSbCAtklsmU7yj/YBL"
    "SN12o9EO1qk6KlVrxaCxAOHKezmkH8LdROta4w39R6dQhdBlbouxnKkM6FeQEp4+lZEOFyd7Swb5ymFOf0pG36YalraDTLUzrlz+"
    "+enWXk1u9VgfBxpZnsi7p5oF/fJ2HrfNi6XPuSeVN/Q+y2iMPVY2AN11IY5p9VZdAhdx9dYZfJgLxveRFNXIlTGWeoj6zBxUGXmM"
    "hw5kmKrKAtRRybDgCUnH99XWWkV+Y6uROnTAyauxc/G5S2WZjFB5TE48VSi6cwBKJrpMaxJpUDaW4FStKKm7Pq+8Og8TuT0bnQHC"
    "UmWTHu8a7TlgbWIeatwR/3nwzduR4Z9hRb8fevkS34lTLSYRnKhIkkdfr8Dvbo9GDl7v0/FSEH/nkLmamcQeaBcLAE6oG8TaK770"
    "Rs3Bt6+GsJZ0MejErw69/vHd2y/+Z39R/C8wBYPfmGqk/SxGSkftnxMHuODrNz8bCRKTKvnj17/5siuV0f8vX/T/k8t/yB9lYH8Y"
    "evOma/2jJb5wCsXPPksWlKfTbIymWeHgPmNXKEpCO+EFBGooZMWyUYP+R0SqJmNPzHBYOQ5qB4q2xO4OF3ZR9xOzWqn09vDka37n"
    "qm7wXIY7v1WDIB6WueZjIY6h9bXWaNkX6FD+5S6BDlBLE5isYGQ83PjCszBkSMT9OPAqRv/k5DTkcohKMidxcipoLQy8e+OBJ+Q3"
    "b969jjQ9kDEnsmC9HG7gfA2WNomM82pAdweIYapb1Htx+dNYo71CDOUqPe494k8Q8A4TG621RUd9H5QXfVRFD53m8xQi8o0tuYID"
    "Qfj7y9KpkLabLDCO9kHmxLge7pH+nmML0gryjvbwikkpRIPLk73HAW077lLPer5meuSSMFtf/ebrrkYyNMacPCEQe/4qv/3N77qu"
    "Eoc6GnFSdCSd+DhFM7qfg1JEQwjXpMMnYgVF9IYEvJNfk0qr4vAZeq/mMnI1wC1qXy5BDtaN7xE6y6efBKDfDb96+aVHmfHqlRiU"
    "N28HPY4HTemA4AEkoYlRYkQQxmtc4hCdivVitMSC9WLZp8Qc+Sk2f95sjfiUyO4ZHYtI6TpeOF5x5UAfNQuSRCVaihIXv8Rz//d/"
    "6soY6FwEp3L6GkBhmLxuJ67YcttzaC2hd3LGdIrNjxo8C9oxjVx1d68C/BcJIN47RnPD8sg53m8AMupm2g89bXsId33UrrdwSWBi"
    "vODjPSJwe5aCmdIujBj4JB7MlyrapWv2kRiAnoRuTQhvEZgFoBDG5Ibd/z7JxWflNfpvey0X+xBobesx1Feqkvm0iu12Ve8A1oHk"
    "4pclwN61GSGfvbaJZp+NnSCV9fHCsKXb98wjwRuzAdzTe33/4tuvu4H1du5ALq/seu44Zv3I0WNgfPUhPFa+YHoMsBy59RJiVm/x"
    "uln+NLMEZLb2/SDUW24tLThQMdBT1SuvDKDA6aAxy1RPHyKLWgXNMwqjABRhbbM9VgEPs9dF47NbyBT4HDfo1aydIoUy/8CnMGtN"
    "YjANU51grgMkGw0RxW2CH6xw46XqFZWP4awnH2s5t/n8OhPEgJZLLouNxKAmsrE9ohZWiZpLcJyg9MY+LqLmG4aEEgCG6oEDoomh"
    "0X+qow8SavoLNjll0a3OhY/chCbuwvoYwTJEImLktQbkDR5lMJ442Qii9hsksWNG7fmNBaxbfAf4uD1TxbRpF7SAVLYcaac2hez7"
    "sDrVcDkw0HHFR/dO0AAt8WRDOCiGjF4kFRC/HGZTeRYM26+YcpvA6EO1EJ1wTza644pjfyDKBTYEEZ/PIX777enfdlsk5UlwlzDU"
    "wnppo//m1T7tpjJHvaKFER3Na3E9svVmT5ut0pv40SY9IpATdYajTnDWpJy0WdRe/KQf0KGb/jUktbiG+/a2J+/gacYSXv23hn0h"
    "D4DB0oaRgjS8cqrEKDYqvw0/rLDpGtQIBTcwNieOc71E2QjnLaQe+IykoXeyNc4KR1IpTBliGg7rzH317vJEZGzbB3mzMN2MqTOa"
    "7aF+I/AeVoeL+VL3aJrCNHXIFXDZx9mI4LyAU8WoPDxWUqCOORj1i83m3ZStntX5iFuGRP6pB5Ainj9wUSt9bCHMAATqLtszf94t"
    "4CML2iO9TOdwCNlpUa479uzX43Tmb4bfvf3+c5sI/UWjKVRrSn3+Szf28w9dQk7EJRrRKfuIyLNaiSyTjBN7srTHpzdm03SZAjfh"
    "K0PgFXpv5PUNNLOsfuClfQEh06rlbtLFicTIJNZ/RKwAKs3oU3W9r7ZSR3odp3BA3UoC4B0GTP6E40RB1K2t8z7xvx0SkEPE8rtv"
    "Bj3if+3XrbHJjPfoJBQMsl99UnL7+fu/fNmzYGzrwhGhoCnomTpSLe2raGKr7KxgQvcbPgZvcOCnwa7KoCku3q8+NvJeAf/Z53r3"
    "uteTdVd5THNh8pSmzPUQ2+t93kIwDTd6HSf61/Vp3w6NYYPqYLTHmwoFTRr+HNncqcn24od29i7I3/aa2vmSv+Ct3KlZSP2muX23"
    "JXcFtDV5+nTMP71bDNf8vKEBUZhJGN2ZsITl6tQtMGe6a2RF2LZ4+tEbSjw8NUVJDPlfOPVTU94QLpwES7PR2RLkMyBdSp5gSPVg"
    "pWAC9ZL1nGm0xxZNA4l1l6KOdPMcMnta5A8nZ8PrtPwYTcf8FRScVnF4B3cHSNIwrmouR67v6BwuslEgFCRONnMDsl9DFZEW175L"
    "VBanZnPZ51CT53Mc3K2tIgE2+Nb5Cdn2DD2nXShGilLZ/f4VHQWun94LYv9e2xU8oigNJWJ6rrLEuuVdCV9iVYfOv8M24v3tpmlX"
    "z13yzy/4/Ku8eSQFG8P2jRmB+nZpFILHsV1gaz4IxXKzYb1AF5kuTOSbjjWQ0spOwXzcjLfnNrROY4E+1GINZpbJGU+9JXNdDVEI"
    "vHWex9KhhGu4ggTMi5MSNwAZdDLTut9onSoLabaMTo78nbOt3g6rKQizucHKhfnobAYtcnUtCGl7bef9TbilxFZ6M+pUazg+BUBV"
    "bV4+j1RxdtQUL1fft+7nJCpzLu9BZ+WDqUmlz6BPyULN6geVAqrB0Wks9PLPwN+IFBSfCFAqXWwjRtS3Nv/F13/449df6fguauuj"
    "gf5ixGpT4AS+rxIDDFjpDmxTe/wB6T0LdEVrmow2O0FkzBeuoUei3ilxqn0FquXDpTzq5fZ9cZebUeXJupNh9F8uqN5iTcw/eCno"
    "H7Ts48y31p8eK+sSIKM/TjMhwd6FLDNUunL7Mjfm1f/j179XiP0DKF3Wa4+NuS/+z//0D1/9/uvf6oirphVWIWydJlDdBXpp03sk"
    "WLqoSYUlX3Gge8+B/HHgR9RrulSGZbR7EkXQkCKNp0vLmFn9DZeDPJW4OcovYxZPtBa4CX94iq+1ezDYy4bblaBy3mMPtgtHFvUA"
    "WnCOktKMHKEduZILpj+AVXZtU8wQFuL5g9ZAL2TJdxKq4FWqBjViU3ssXMxW7QDalfU9+qrcJXr6KCWhzM40gH14xOJmlBrpJEbb"
    "k1d+nVaxrdc4Ps4fWo1LMvbh+0X0L2pCJuP1D4bJk/BcDECC8s5ffPWPf/zqK5vgSNy38ue0HiyRyrArsH7Sz2FNrBCMIjumbwo7"
    "mJiV0+2L/+Mfvv7DF/JU8jKIp2oHcKaA0TfrNNYM49/+C1mlX4jJco3jLpclG3k9xdUrF+vdEdiN8OqupVMJCx0194lY7pt0quGS"
    "JW83t8kh1KpeBxNnhtSJm2dRF2d35fA9k00gIBVDkSy7qeWk9jMIyMZ0TatdfxrLdE+x5+GiKvJ2ZHDwrX0FWTSThmZRLEn7YTHI"
    "1NrnBzK0TFYgLFJrHMthrad5/U7hhk6Iyf6d21ZVskcGh3OcTrRinc0TcK0zxGuG6Yl2czS4f98uFrHOxLc7T6Fcnh1VPfFjmhnd"
    "AvbLiTA/LcsNXE6pqjx7lM7TW7YM6RP/qCQfia5x7x+1jgx+Ozj049s/Dfwobn68+mbXOMrv9zVxBlrzF0+M1ggLTs4q2VVq2Jqs"
    "h+cuFlkfMyme+ZERChbEiVuVcaLNS5F6LYoXSQjnkg6y7NDNV6u1K8c4ZW1HAjosSlUkEmz/rfYEXZAdXx6pPXZLsINmQXXysS7E"
    "Ltn5C6ZnsAUma629WpheDrMLYo78ssxNUEkG78e5yaM+X6LetFOENyH0jK2HPC5B93m/Yp7UhmhB9RL0RIdZDfd8kuiKZtjcq0G9"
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
