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

VERSION = "1.0-case1"   # 存档格式的版本：只有存档读不了时才改

DATA_NAMES = ("AGREEMENT", "CHECKPOINT", "RAIN", "TITLE", "NOTICE", "HELP", "CHARS", "FACTS", "SCENES", "START", "JOIN_TEXT", "SWITCH_TEXT", "CHORUS", "CHORUS_LABEL", "TERM_PAGES", "HINTS", "LAST_CARD", "IDLE", "AUX_FILE", "HINT_TRACE", "BAR_ALT", "JOURNAL_SLIP", "STYLE", "END_ASK", "END_CARD", "AFTERWORD", "LITE", "EDITION_PAGE", "EDITION_STEPS", "PAUSE_TEXT")
EDITIONS = ("full", "lite")
_SCENES = {}


def load_content(d):
    globals().update({k: v for k, v in d.items() if k in DATA_NAMES})
    _SCENES["full"] = SCENES
    lite = json.loads(json.dumps(SCENES))
    for key in LITE["hide"]:
        sid, i = key.rsplit("#", 1)
        lite[sid]["opts"][int(i)] = {"t": "", "when": {"any": []}}
    for sid, extra in LITE["text"].items():
        lite[sid]["text"] += extra
    for sid, more in LITE["add"].items():
        lite[sid]["opts"] = lite[sid]["opts"] + more
    _SCENES["lite"] = lite


def use_edition(ed):
    global SCENES
    SCENES = _SCENES[ed if ed in EDITIONS else "full"]





def save_path():
    return os.environ.get("PIER7X_SAVE", "pier7x_081c_save.json")





class Fail(str):
    """没做成的指令。"""


ALIAS = {"暂停": "pause", "续玩": "recap", "前情": "recap", "看": "look", "选": "choose", "c": "choose", "切换": "switch", "队伍": "team", "日志": "journal",
         "记得": "notes", "记录": "notes", "状态": "status", "退出": "quit", "帮助": "help", "输入": "input"}
READ_ONLY = {"help", "status", "look", "team", "notes", "journal", "bar", "reports", "recap"}


def _norm(s):
    """输入比对前去掉空格和标点：照着搪瓷牌打字，不该因为一个空格或句号对不上。"""
    return re.sub(r"[\s\u3000。，,、：:；;！!？?“”\"'「」『』《》〈〉()（）·．.\-—_]", "", s)


class Game:
    def __init__(self, st):
        self.st = st
        self.out = []
        if isinstance(st, dict):
            use_edition(st.get("ed", "full"))
        if (not isinstance(st, dict) or st.get("v") != VERSION or st.get("ed", "full") not in EDITIONS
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
    def fresh(ed="full"):
        first = START["pov"]
        st = {
            "v": VERSION, "pov": first, "team": [first], "turn": 0, "ended": False, "nobar": False,
            "scene": {first: START["scene"]},        # 每个角色停在哪个场景
            "knows": {first: []},                     # 角色合法知道的
            "read": [],                               # 玩家读过的
            "used": [],                               # 越界记录
            "origins": {}, "acquired": {}, "observations": [],
            "flags": {}, "picked": [], "journal": [],
        }
        if ed == "lite":
            st["ed"] = "lite"                         # 完整版不写这一项，旧存档照常读
        return Game(st)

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
        i = {_norm(k): v for k, v in ask["answers"].items()}.get(_norm(text))
        key = "%s#%d" % (self.st["scene"][self.st["pov"]], i) if i is not None else None
        if key is None or key not in dict(self.opts(hidden=True)):
            return ask["miss"]
        return self.c_choose(None, key=key)

    def recap(self):
        """续玩摘要：给换了对话、忘了前情的玩家。只列玩家自己写的和各身份读到的，不剧透没去过的地方。"""
        st = self.st
        L = ["【续玩摘要】",
             "版本　" + ("精简版" if st.get("ed") == "lite" else "完整版"),
             "现在　%s · %s · %s" % (self.label(st["pov"]), st.get("period", ""), self.cur().get("where", "")),
             "身份　" + "、".join(self.label(c) for c in st["team"])]
        if st["ended"]:
            L.append("第一案已经结束。")
        mine = [j for j in st["journal"] if j.get("who") and not j.get("x")]
        if mine:
            L += ["", "你写下的（最近 %d 条）：" % min(8, len(mine))]
            L += ["[%s] %s" % (self.label(j["who"]), j["text"]) for j in mine[-8:]]
        for c in st["team"]:
            kn = [f for f in st["knows"].get(c, []) if f in FACTS]
            if kn:
                L += ["", "%s记得的（共 %d 条，这里列最近 %d 条，notes 看全部）：" % (self.label(c), len(kn), min(5, len(kn)))]
                L += ["· " + self.note(f) for f in kn[-5:]]
        L += ["", "——", "", self.c_look([])]
        return "\n".join(L)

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
        if st.get("ed") == "lite":
            return "📡 %s|%s|%s|%d" % (st.get("period", ""), pov, self.cur().get("where", ""), st["ended"])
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
            if g.st.get("ed") == "lite":
                raise OSError
            return Game(json.loads(json.dumps(CHECKPOINT if n=="next" else RAIN)))
        with open(path(n), encoding="utf8") as f:
            return Game(json.load(f))
    lite = g.st.get("ed") == "lite"
    if parts == ["slots"]:
        lines = [] if lite else ["next  周一证物台","rain  雨天来客"]
        for n in ("1", "2", "3", "back"):
            try:
                slot = read(n)
                desc = slot.label(slot.st["pov"]) + " · " + slot.cur()["where"]
            except FileNotFoundError:
                desc = "空"
            except (ValueError, OSError, TypeError, KeyError):
                desc = "不可读"
            lines.append(n + "  " + desc)
        use_edition(g.st.get("ed", "full"))
        return "\n".join(lines)
    if len(parts)!=2 or parts[1] not in (("1","2","3","back") + (() if lite else ("next","rain")) if parts[0]=="load" else ("1","2","3")):
        return "请用 save 1、load 1、load back 或 slots。" if lite else "请用 save 1、load 1、load next、load rain、load back 或 slots。"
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
        use_edition(g.st.get("ed", "full"))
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
    _G = Game.fresh(_pending_ed)
    _G.st["intro_pending"] = True
    _G.goto(START["scene"])
    _G.save()
    return _G


def opening(g):
    return TITLE + "\n" + NOTICE + "\n\n" + g.render()


def new_game(force=False, ed=None):
    """开一局新游戏。已有存档时需要 force=True（旧档会备份成 .bak）。ed 不给就沿用原来的版本。"""
    global _G
    p = save_path()
    if ed not in EDITIONS:
        ed = "full"
        if os.path.exists(p):
            try:
                ed = _load().st.get("ed", "full")
            except (ValueError, OSError):
                pass
    if os.path.exists(p):
        if not force:
            return "已经有存档了。要重新开始：new_game(force=True)，或 cmd(\"new confirm\")。"
        dest = p + ".bak"
        i = 0
        while os.path.exists(dest):
            i += 1
            dest = p + ".bak." + str(i)
        shutil.copy(p, dest)
    _G = Game.fresh(ed)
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


def edition_page():
    return EDITION_PAGE.format(**EDITION_STEPS)


_pending_ed = "full"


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
    if t.get("ed") not in EDITIONS:                 # 先由人类选版本
        words = action.split()
        if words[:1] in (["edition"], ["版本"]) and len(words) == 2 and words[1] in EDITIONS:
            t["ed"] = words[1]
            keep()
            return "已选择：%s。\n\n" % ("完整版" if t["ed"] == "full" else "精简版") + agreement_page(t["page"], t["name"]), False, None
        return edition_page(), False, None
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
        global _pending_ed
        _pending_ed = t["ed"]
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
    words = text.strip().lower().split()
    if words[:2] == ["new", "confirm"] and len(words) <= 3:
        if len(words) == 3 and words[2] not in EDITIONS:
            return "new confirm 沿用当前版本；换版本请用 new confirm full 或 new confirm lite。"
        return new_game(force=True, ed=words[2] if len(words) == 3 else None)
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
    elif ALIAS.get(text.strip().split()[0], text.strip().split()[0].lower()) == "pause":
        g.st["paused"] = True
        g.say(PAUSE_TEXT.format(save=os.path.basename(save_path())))
        g.save()
    elif ALIAS.get(text.strip().split()[0], text.strip().split()[0].lower()) == "recap":
        g.st.pop("paused", None)
        g.say(g.recap())
        g.save()
    elif text.strip():
        if g.st.pop("intro_pending", False):
            g.say(TITLE, NOTICE, "")
        if g.st.pop("paused", False):            # 暂停后回来的第一条指令，先给续玩摘要
            g.say(g.recap(), "", "——", "")
        g.st["turn"] += 1
        n0 = g._n()
        res = g.run(text)
        if res and not isinstance(res, Fail):
            v = text.split()[0].lower()
            verb = "choose" if v.isdigit() else ALIAS.get(v, v)
            if not (verb == "input" and g.st["ended"] and g.has("end_ask")):   # 回执与幕后页原样输出
                res = g._fmt(res, verb)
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
    "eNrsvWlvXFeWLfhXCH1WomU7K51pFAooJLJR1aiq13iV6G6g0hBokbKZlkgVSdnlThgIkgoyGAODpDgP4jyKDM5TBAfg/ZRM3hsR"
    "n/Iv9Fp7n3PuuRFBSrJVPb2XEJwSGXHvGfe49tp/evD7f/z9P/3uwRcP/pJIl3d2bs/7yos9werxXxKZBw8f/Mt/+f0//pa//etl"
    "KuwZDhMT1eWpcH74r5fZ8HQwyKcrxbe3patgNFsp7Ac3/X9J9FZn8uHkaZDfuy2tNf37y7bupvJ6KbhM4Fd/vRzEM//hd//0v+KJ"
    "YXbgtrT618uZP7Q3NYXj+8HuZNP/1PTkm46Ortamvy1fTgT5s79ramoKhrO354lgrhhO7+lPg9liUJjBEIJkT6VwXjk7wg/5lGcd"
    "Hd82Nfhf0J8rz2XwlGpPrjy0H8xtlmde6RP5tfaO7tauBl/Tj1Zupm/Ptysbo5XBQ07yehJfvi1m+M3u1ubnjV5YnVq4vczxE13f"
    "t3U/+abpb4M3GQwyTE2UN/aDkcu/80eXGghzy/oCfuWPHS8725ufYTHs35pbWpr+NpwYwBL9HT/xovkl1iic6Q165pr+21lTZ+uT"
    "5hdN5dJueWgrHJmqrPfIq7ubu1928fdfNXc2dTx9yr/KhuD/21u/52c6W190dHZjuYf7y2MHGBUnfLYZZIvlsaPK3lllaTPoT4b5"
    "4dviKseqn8diYUlui+ZD4dJKuJTi49raX7zsdkPF58O5wcr16yC5Fi7mZc33w4kL7FxlYDs4O9Bf/aE93MuHO0tBflt/gI3C4/V8"
    "4NT8ob2r+bvWpk+wIM86mlvwl2B3KshPVG5mg+I6DuYnTZWBo6bPcLrw5K5nHRhfuLCGHcc/5Rvtrf/R3XRbGgpGNvHsyl5PeXAr"
    "yO/jUAYb7kOdzW3t/FB1djNY3Qrn14LCsn4CY6jslTDLYDDHgac3b2/my+PTHGfpyn7/q+Yn3zZVbsaC2Tf4As75//Jf/vFfHv/+"
    "d//H73nYD4+CvYvg8ByLUN6exMtvz9Nch+Gr23OezCCfrZZeVV7NyIT/0P7nufWm4OywsrFSHesJJ/a5ePm98HXu9mqOCz+4hTf8"
    "6//+j7//7T/Yd/w5MYY/TX9qb37e+mOT/osf+v3f/1f8+k8PXnR8h0+1tX+HH3Y9aW1vxb+edHR2trV0dD748eGD3/7D3//Xf+UH"
    "+RH8H5+Dj9xeLeIL3c1f4+/4S/OztuauB1/824MwNfLgywZPevjgeUdL6zP86B//t188+hX+3dnxjJ+o7PdhW4KRKfzoRWfH0zb+"
    "9N/+9KAbu8Nfr/dX55f/kkhUSyO4CZQwc9uVwvVtcSwo8Dvff9PaznE9fcax/NuDztanz1qfdLd1tD/48scfH7oHYSnDQWxaAieo"
    "ku7F+b293sBBrL4+LU9f4dHh0FqQX2nwxD92tLV3d8WfFg4mggPsaCI47w0OIMUSf73M859zm0FmtcFDnre2v4w/Qu9K5Xg9TJ1x"
    "WHPbOFfVxEyDL3d1tDTXzmaP48WtuJzhiSyslvt2g758gy9/09rcXTP49Di/eXVTHtvkmGdng4vjIJdu9ObWzu/anrTWfH++rzo9"
    "jG/elpL4S2XoLBy8qCxNQj7cng9BzIeFE+9Zna3NLXzW08fdnbgN8WeJNC1Sgl6N44m/++SXPODljRJES4PxPGnuan385BmUQQuf"
    "8yUO6H88945lsJ8PS0sNTyY+hw+3NXc8b273j+h/PH/8TQe+HJ3Q3/7zLz75NDqh1ent28tjiOrGJzQcPw7nilzHs8Pb0lR4nmx4"
    "Kp+0tr2o2YfKzXBlKSt7v6OP0ENUnX5VuRkpH5XKpQUsQ2U/hUdT6AzvNTpZze0vm5/VrOrYpp4qKMKg0BN9K3YAr/LBPI9ukJ2E"
    "DGr8IdWq4eRaeVMuz14e4hInpjowUDnebfwdVWZ8cKEn9nY3ZsiStm7dQu9YTc9UV3msyuPbleyr6vlSZTaDy0+BeLUnUqCnvDyE"
    "H3pPbG7/QTYjOmTYz5dduiIP/Z8/b5WfxddpZywYznGkucnwzXzDQ/uitUaSQOqXN29uLxbDvj1+9eYkGCgGeUiPs4YP+K4jukF1"
    "m9eGM4jDyI8+evgZz7Nd+Im5cIeCLxjeqU5uBsMp6AbcLaoKGGTFbLCy/+Bdj/zlw9/8puEzcVRFWT2QK9TlX6F//edfPPqlnP/6"
    "O1RJ9OCeP5Bv8D/ywYZ3CYbFMw7ki+7Ol63un491IP9mX9IUHi5BBkM5BsUx1Y8wC8vFG/w9nMPUh6AEaQTANivewCrk4UvuNj36"
    "9RefPsK5uD2H2stiSDXf/UN7eboEoVJOn4aJHn7v7LA6htPbU/dBvDschCKAccHDFqzO3Bb7aQ8sZWlL7k5Wbi6g7DDQykZP5WZA"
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
