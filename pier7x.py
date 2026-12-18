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
import os
import shutil

VERSION = "0.8.1c-case1"

DATA_NAMES = ("AGREEMENT", "CHECKPOINT", "RAIN", "TITLE", "NOTICE", "HELP", "CHARS", "FACTS", "SCENES", "START", "JOIN_TEXT", "SWITCH_TEXT", "CHORUS", "CHORUS_LABEL", "TERM_PAGES", "HINTS", "LAST_CARD", "IDLE", "AUX_FILE", "HINT_TRACE", "BAR_ALT", "JOURNAL_SLIP")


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
    "eNrsvWlvXFeWLfhXCH1Wom3n4EyjUEAhkY3KRlW9xqtEdwOVhkCLlM20RKpIyi53wkBwCDIYjGCQFOdBnEeRwXmK4AC8n5LJeyPi"
    "U/6FXmvvc849NwZKtlU9vZcQnBIZce8Z97j22n9+9Iff/+Gffvfos0d/TaRLe3v3l32l5Z5g/fSvieFHjx/9y3/5w+9/y9/+7ToV"
    "9oyGianK6ky4OPq360x4PhTk0uXC2/viTTCeKecPg7uBvyZ6K3O5cPo8yB3cFzea/v1VW3dTabMYXCfwq79dD+GZ//i7f/pf8cQw"
    "M3hfXP/b9dwf25uawsnDYH+66X9qevpVR0dXa9Pfla6ngtzF3zc1NQWjmfvLRLBQCGcP9KfBfCHIz2EIQbKnnL8sX5zgh3zK846O"
    "r5vq/C8YyJYWhvGUSk+2NHIYLGyX5vr1ifxae0d3a1edr+lHy3ez95e75a3x8tAxJ3k7jS/fF4b5ze7W5hf1XliZWbq/zvITXd+2"
    "dT/9qunvgjfDGGSYmiptHQZj13/vjy41GGZX9QX8yp86XnW2Nz/HYti/Nbe0NP1dODWIJfp7eWh3c/errqb/dtH0RXNnU8ezZ/yr"
    "LDX+v731W36ms/VlR2c3FnJ0oDRxhPdxKhfbQaZQmjgpH1yUV7aDgWSYG70vrHMU+nksAyZ7XzAfClfWwpUUH9fW/vJVtxsEPh8u"
    "DJVvXwfJjXA5J6t5GE5dYU/Kg7vBxZH+6o/t4UEu3FsJcrv6A2wBHq87j/Pwx/au5m9amz7GVJ93NLfgL8H+TJCbKt/NB4VNHLmP"
    "m8qDJ00/x7nBk7ued2B84dIG9hL/lG+0t/5Hd9N9cSQY28azywc9paGdIHeI4xZsuQ91Nre180OV+e1gfSdc3Ajyq/oJjKF8UMQs"
    "g6EsB57evr9bLE3OcpzFG/v9L5qfft1UvpsI5t/gCzjB/8t/+f2/PPnD7/6PP/AYH58EB1fB8SUWobQ7jZffX6a5DqM395c8c0Eu"
    "Uyn2l/vnZMJ/bP/LwmZTcHFc3lqrTPSEU4dcvNxB+Dp7f7PAhR/awRv+9X///R9++4/2HX9JTOBP05/bm1+0ft+k/+KH/vAP/xW/"
    "/vOjlx3f4FNt7d/gh11PW9tb8a+nHZ2dbS0dnY++f/zot//4D//1X/lBfgT/x+fgI/c3y/hCd/OX+Dv+0vy8rbnr0Wf/9ihMjT36"
    "vM6THj960dHS+hw/+v3/9rOPfoV/d3Y85yfKh33YlmBsBj962dnxrI0//bc/P+rG7vDXmwOVxdW/JhKV4hjOOGXHwm45f3tfmAjy"
    "/M63X7W2c1zPnnMs//aos/XZ89an3W0d7Y8+//77x+5BWMpwCJuWwAkqp3txfu9vt3AQK6/PS7M3eHQ4shHk1uo88U8dbe3dXfGn"
    "hUOJ4Ag7mggue4MjyKfE365z/OfCdjC8XuchL1rbX8UfoXelfLoZpi44rIVdnKtKYq7Ol7s6WpqrZ3PA8eJWXM/xRObXS337QV+u"
    "zpe/am3urhp8epLfvLkrTWxzzPPzwdVpkE3Xe3Nr5zdtT1urvr/YV5kdxTfvi0n8pTxyEQ5dlVemIR/uL0cgwMP8mfesztbmFj7r"
    "2ZPuTtyG+LNEThYoG28m8cTfffwLHvDSVhGipc54njZ3tT55+hxivoXP+RwH9D9eeMcyOMyFxZW6JxOfw4fbmjteNLf7R/Q/Xjz5"
    "qgNfjk7ob//5Zx9/Ep3Qyuzu/fUphHD9ExpOnoYLBa7jxfF9cSa8TNY9lU9b215W7UP5brS8kpG939NH6CGqzPaX78ZKJ8VScQnL"
    "UD5M4dEUOqMH9U5Wc/ur5udVqzqxracKKi7I90Tfih3Am1ywyKMbZKYhg+p/SPVlOL1R2pbLc5CDuMSJqQwOlk/3639H1RQfnO+J"
    "vd2NGbKkrVu30DtWs3OVdR6r0uRuOdNfuVwpzw/j8lMg3hyIFOgprY7gh94Tm9u/k82IDhn281WXrshj/+cvWuVn8XXamwhGsxxp"
    "djp8s1j30L5srZIkkPql7bv7q+Ww74BfvTsLBgtBDtLjou4DvumIblDN5rW181eP3XJPLYR7FHfB6F5lejsYTUEj4EZRQcDAKmSC"
    "tcNHcuy7/GP/r//8s49+IWe29tyXEz24m4/kG/yPfLDu+Ycx8Jzj+ay781Wr++cTHdq/2Zc0hccrkJtQaEFhQnUajLRS4Q5/Dxcw"
    "8BEoLipuWEqFO9hoPDDJ/aaPfv3ZJx9hL+8voaoyGFLVd//YXpotQhCU0udhooffuziuTODE9dR8EO8OhyC8YRDwgATrc/eFAerw"
    "lQwtu/3p8t0VFBQGWt7qKd8Nypf+msjAKiltZ0v7Q/jBXxNZ2ZNH//M//PYPouCePWnpbP62rf1LWVjYddzrkSH8wf6W1gtUtvO3"
    "pcIlL8H6DuZU6r0qJbeCy8sgNwbTQCY3RDPBrlD5YJGDx1uePfmqub2l45vWTu/ppeWJ0s75/eV+cNfHwy3zD9b7+ffiaZheL72d"
    "rfTdlPYngvUstOT9ZTZIHbonqiRyT8MIyvk7FaVYPh0612NpBFpKxUlpayzY39T3Qufit2K3D2G/9Ot4OOxTWH3cxOVcOHNQ2uHM"
    "3UtftHV1xdfoX3728adNwfpRuWdCp0/LSF7OUyuvCkf3YSjxIufXywcDQbYHGkd0+VBpeK/0djhIXsAbMA5Bch+/dS/8tqPz69od"
    "Gc80yXu562cXQc8cjjknChVUWIcWDSeuKollPCTI95UvlkqLiXDillPHJu7vBPuj5bNDnAwY6OHiSjg1VtnZ09OlL33e3NXtvVRn"
    "V+ldw+yaPv71Zx/zIJuRJFN4FL4owykfYFpzf0kslO9mMDmMDmcEJ768cVdZSJQ3e0oreawBPv6XxKK+qqvty/YGr8LdD7Ip96rS"
    "PsyeAd3OcP4U9l9l5ao0n8eccBdKxRTUcDA44CbR2drV2tz59Cv/6aP9lb5tSJbKdB7P0jXkmoiLwXM3sV1J4Fr3BDfjYuH06mGG"
    "qYKvYDF5rfXYFhP3Vyn3spbWlzCS6p9tLEll8U1wAZtjAcKsMn3Kk4wX5Pvui3ul/ArPoRz4cHo5nExW5hY4aTkNeHc4ydcEyb0g"
    "eYRbUD5YLa++reycGJtaXq+mhTfRmyOYQ3gxdusXnzRR6NxuiZxeU5fyb9fz/NXP4SOOQQGaf/6Gro6TUOWLA3w+6ME/B0qFzaZf"
    "fNRU2hrXj/4ShkoK9vopjPhwf6PS8xo6BGYVvsA7dDUMQRiOpGAr4UzSW1KZkLmqJLNu1F0vnjzrFBHuBu5ejiPgXpjRO4alXxiG"
    "x6DCU/+ipwzGZGnnrtRzCEPWrPNCVnzNAq4B/ssVVvE6BBk5Z2S5P5DOVv9Smw9Qjohhh02CN4hjwls7vRVMQt7yV5QvsHmPp3mn"
    "xZDkkZHDiQXAz+9vsuH4OgQ5fl4l4Hm84XvBkreSnk8T2Y6jDpmqhkk4gbOGoMChP9rmly+pz2sG3CTO5xCutko1zlt91sM+jAan"
    "D0cPNhrEEeMNcojC/hz0hLm3EorAfgX5K5z/+8JIcN0LCY8gQ5jNU8LfLpa3+vEELIe5xhhSp6jdh7+Mz33xHUdMi5UOFDdQlDOk"
    "BgaMt+OHOn4NE3CtU2MwBfABHEG8SwUaLy++jp8f9uBXVjyruOyqFs18lvgaejCwmZgqLhqkPR5kjXncr6P7wltYesHdNO/Np5/9"
    "/Fc44vNBsSDyrAdGefmg//76sLwCzyMZLl/iMmJMGCXuw0e/gdDA///84ybdfk8ydH1dZ0wymmxwmwqujoNBHo9w5hZqNpjFBUyX"
    "T08hs+kCXy/f394FqR38RLconBmhbMQNG8pye0WiQo01wXeorJz5svWLju7umI6Ul4fpm+BoqDKY4crc3kEBOHVJ/wEBqMSs0fEj"
    "Rd64iaPS0GBQmA53juCmmy/SO98tv17EjSvhY+N9pdfnXEZce0QJCpAFJ9gztV2q9h0SRyxjRFCovDauQrwkN+xejnfiPOAltY/n"
    "vF52tn3T3O3sNHP48Bg5R7O4LFThUAryMB4ikT14Kk5TdIm6O1tbu5887Xje4qvX8yS1y8Q5/GJcORUhRnatz+EF7vv/51cdr550"
    "fYXAjy92YevlJrgwB6fh0ijOXdCbhWFPR/vtDP+5P0p5YUVlZfIuXE+Wb68YBXR34YBnyizkbSJc2cAHVMnieIYLS7jC5YPNyLLq"
    "iElQdVBgGqruVCFCmYyVX9iuzJxonCWcHQ/Wd/HPyLSJSxTdI04EjsnGPk2hGscE/4Vvgn/CMXHPefm8teXLmEzHm8cz+jxo4DAz"
    "pvYq12PtsLJ0Qm13lsFthjXBaw2rVUJhvuGlboS3U+LacTEHZnFydGvUN8HGl+/eqEtyf7UEs0OdFKyne5xzk7wJDxyW8jD80hiv"
    "vh+P5jm6TAZZmpQ6A57LRE+4fIG9bLQopWQe66LmDyc3P0zbR9bIbM/VYTm34I/medvz72pWP+zbpMYQSUBpcblJCyi5j3seDM+U"
    "Dw4wJeqKCTWCeIv4io0r/lOMTp6VrR5zE72D2/xtzbFV401tWMgWPbnB3VvGtWUaumX+Qa6r//FuPddUcIujZq+xfP13XIuLJV+B"
    "6mrqwefcBpexb+o36A2IXidXAWaB3oYq4SLhuUcm9IpAZqaAU8AxQ6VAHo9shOkNHAG+In75cDLxWwQcdJoqNxDBiVTK8+aOP7W1"
    "PuloiQkKGfR9MR35O7CEL5bodw29DofnJQTQG+TeisTLwitzIlstKlnNYbctXzTHL41Zlb5LXdEG1kt8+nrFnQmFlzeZz1KFyQN9"
    "JYrTyzs3lobG5Tr5evSp8dTNaCqzqWBrW0+IPggmtyxaNkyMwBB2k9Z94fkZXKZZtn4dDtOcxVmi1BFTmgJ+q4fW9G3CN5Td5vIW"
    "9a5B0zhDGQZYJGCaYysV8wX29j7+BW6H87vvrxaxqwGmmb3g0ud2qQr2b0s3xww/9t1ACYVzvaXr19aHgWnAK7U/7UwDfasGbWpc"
    "sfIN4hLMxeCJ2GfnUuCHOFeV3kSJ4fiMHwVocjukI4IocyOCUR0wFtYLkQPx1YSIYKSykNOIyUBjla73wxip7GaaJHw4sgQNiAe7"
    "eIVE19Si5PsSSwyPqa1hxkvtIBtgnR0OHQYKxhC9vPlZ7eRhuYbD46XiYjRP5x/JA8t3C4icweZHKIcWsBuwuGrRsJ0hg58G64PB"
    "dQGphBCHKHdQOt0KExtB6jzcX3WjaX7qq12NouJpMCmbnCUMGyv/5v7mtYkr5NLe+ugd0LHDPhf5bk0puxU4e/i7Hg6eQ2SvbDbO"
    "uOZffVczCDxe9DctNcph9Vn3p9Uso/mWGoPTx3M4cxD2nZTzO/Ix8ZUlMuOst6cd7d3xeZo1XdmA5YlXeJEH3DedPgwnfwWMOS25"
    "P5M8gDbAHUZQVex071J1I+Dr7/Ddm1KR94daIL6ruOxBlr4FMkPGi7kcQroJR03Vm+o5xlCgIPfguO7jIZFj3vGqu/VJZ1tXbWAD"
    "erd8R/OklNuHsdMk16VUzIlDE3NL8bTohKsoktjTNMMG+N7Hv2yiEBodoSzpu6Hp07vGbKR8W2PMkfBtbY/FCVQ14AtQBM6V1uWG"
    "Qrsc9q6XBlJs+GudbxBNhutAhzA1UBlfch6xSgfVZNQ0U1cwhlXeqXJyLnMUimltrl0mGKjifdexwbnLMwdqPlQStFaodGHF4YeS"
    "HWA0j/Z7EX4fTSZrMUchHTzzYqnJBnQ0gGjjQi9e1g5m4xpLQkV+cVDqOeBz7mZ5DhZzoubW4Ye6J7R//Cmn1FLHdVXtojJ4cSMc"
    "usWbcUl1+IyVXC3pvHVEzkDWHGJkEhjXp6POsq1keLSo59K0W8569GhxK1LwBpm551ZINBxXt3zGEFo4NASNAj1B2ezZXtHVialK"
    "YyUWZ5mg3EZMDUGsafhNeLbIlQGNuutLIoHWIpHFjvY6CxMO3TFwKCZpmFYxxrstCgeRvvvLghXjKsCRzC0fZJGmhq9ojlwOEn5E"
    "lYDnmTa3IJvUIGoVrG8FI0m1f8PTHsQ+mn77Tz/75JOPPqWyE5mKK8ec9EKKN+29gxjIQ0Kzh8N3sGuBUIAlzZeImFX7LT7AFzFJ"
    "P3EWrh6oC4qQ2f1dnuP65z/87KPf/Pxj2ianS+XTNX0nndZMwR1KowZGisz2DezRyH3vIVMXJi+CTJIDR0QOO9tz4JskvBhPXjR3"
    "x6SIGVaT/22OW77Kd45n/BsEcVOaz9XeHXezeIUV0WHClfZOSdYi0hJi8iAvp1YPV3zjGqumR9+FxLj08JBhi4oVatRXDyJnBQSz"
    "RLYcumWDBOXb/ZSEemVtXW3dtfeMOIFzzDYYpU0t4f1eddDl0YyiGqmxP4QUAnbKPfHpq3pG1oGEy2ESjKRguDJqIM9h/Bqpluxg"
    "qbDFBaUmnaCSnT+l5ZA6cmEjF0z3JU/0QJcs0MdKUAkT5qP6TvAExrPlnxRC8hMzI14CmLoDvuz5tjm2JpDCyFFjspiyGHZmBage"
    "sTGZFdwDc66nt/UoAkQEqUY/1AbUxdDeUDeeMZl8hnbFQDbMxGwG4i0QH2mPWQ2SEahMLsAGgzIr99FDlbjpOjJGapsgO+QCKAw5"
    "YU4bN3iPZorwW5gtblUwBP255uTwEIq0kWFYSIhnVQaz3rX4orv5eSwwDffe21KzGLKBAD2pumZEKJ3mP4eypfw0B5PnxREFjkB/"
    "P16BK4h5QcpSMXhr/7zj2y9anz+PGU2n4eEpfYm7PIzPymvqVqr2oUGst64DDmDpcKucykgg8IQ/N97jiHsvQhW0hLLpcDjrZbXi"
    "V969TPZxnriljWtvxXetVKH9Eo7ull5fwKejDYVQA7PRGaRKsKay6NXuXbiWKJ2uMrqhiCBOO/Z5AI5w4SmjjlfwQIVfQUcgI+15"
    "dh2v2rufdbTFbD15CExugIhgTYo/MGTOwagsPVKyN1cqnvWIInxKc/NohcbVylsdDAxASBYdjAleelNTO5ESOFOszNKYh/JyBiMj"
    "FYjUrO/ChDMJSr1NrQjVdXzbYLTML+FKzt/SNMhNqXhSYS65PHoy8AuRE6SLLnJNAp6Z4BBRud1KYlQyffRDIhH0vCOeTFFjCg5z"
    "ih4UZZZcVxdjpEqwaSJcSCILgGVBlmki7x6KdHIs+WkmAXVgV53ycv3KhH1tEITLJuqIQ97sDd8s3Ben4EBwtfI7FAb4uiDtNLxC"
    "y0k9jPx5MMo1YGYQC3+1RIHfn9PL4lZXBHhLcyz0pIJa3qqoPfwkeL2rAWG3d9ZteNna2VXjo3A3sDlwwVSVXC8bP+pqk4lWmDKi"
    "yCg3sofGH8seMmw8siSebxqbyYtyMwnjG5gl2MkIGzGocZQMD8cqvWeIr0Yexav2ukNIHbohMJc2hAdkNEMcLA7iokuqkU8yrh8+"
    "LOOCe6pGq+LtcC7Do95g/hQ769xDhJXg8miogKJCtW5q13dTDe7ly2bfatZ5hMMDSCogQVLO56FdqBFHxgF+FOHEITFjk952qhhq"
    "mb6scemg/06Dm9fQ2BDtvoXe0toNyF48tocHSECFTw3ml4GXKxXOqh6MyQXLZ1FgZPVtKM6/2JoTR86nDHKblPfWkNQv+7cOH4AM"
    "0uxIJJUR3HzytDkml3VgTR//6jNabtb3gDu0vwm/iE5uesPlleEWYucER6gKgpAgxH7z52pHMJwEh6g4FaEDIOZaagwJGMEucY6t"
    "pkVP+FovXgo8AE4e8vFIsOKuy8eY2/n0s49+DgjkFNUyfA9VXkjW39J35m9/1cQIwkHRt8e+BJS0q14wnfIjHvGiUoDcRjA5/Zpz"
    "KBT0ijoMgQZyjWWicWms9OKGr/ZaOoA0bH0ZCyE7Pcvlyo2JKbRgXzJgMgKCNfafB1PCKGXMd+NKTI9h/lbClWr40M+FAWmNOA0w"
    "C0LJQTM6u7rb40LbN+RkvSQVnvcxM3gQFaWkyPmxpQWez/k7TkBUDEajyGJr1OFt//rb3/3L7wTB4tCWnwnSqFNee3YYFNME9yqa"
    "4FGENcr20DbVuaY4dZXqYfqsfHvLuIeYa8SdBhebTJ8jigE7gZ6cqEdEsa5z0Pa8sa8XS/MD4fFdsAqLclzy6xk3MzrUuOEXedrz"
    "mUH44BbPihhRYkmvL2bEH1VWB2jsQxBdnZZvilzmnIko6BrxbTa6ruY8rGGcR8lz8f0AzYQp0Woj4xrYw2oCxcIECLB6iyt4H8L1"
    "dmqHNzQ2cyeYIKWYxVNCe9ElSeTopCWH5NNcfYHLlM+XzAmS+HeQfCsrmWY2QoLIZjK4NZXEOFXS1CCF+TqzCHSkEa1aZGBMIKkm"
    "M8Xg2sIhMV5IpY/MlI5OuMIjyJLm5O14GAxSqkcJVetXZVBh+ih0oTNAv74UCfjITQ0fpdVayNPQ7uHiumlSmFxs4i5r0oIo5AOj"
    "grF8CK0wQ7BPRYMlVus00v0b18FRr8LvgxyC/ydmk5av1XbrEEgIoZLmIOLieeuLVcCHvuzAL3l9HwnGjj5ucZIRpcNTHCnJjPGL"
    "OjgM1H4FSK0WXDD7pSD1ltDvkSLf2/7UZUdrEKS4I+IlCOyuU5MGODJYZd1S2TeHqhVvFYdXF0/cRMaZGMm3Bg9cCvs1gcTQHNOE"
    "SG6sNLGkMkEHiQOq95FRG5iQZ4d2Ns/bnnW7j2no1ASAXiN1P6+gnb9dL+kO+xNEMKmzXZGGDmL2uc6M5zUGMev1IGa9DmJmzys/"
    "LlCzYGxVXyU/g30r2dwIfia/wXGEk4L8DOz30l2RInR/TWWgRnl5bwFeg4eCuUAmiMOujprZZySkJRQikUBzQRrPTuBuZmY0vvPE"
    "SapUJWCyMcoNlxx6i9i2hIJCMHjBuAni9s79kS0Us1+HC21YxikQRxUyRrM6EGH4QGl+SoM3PO5v5kpvly3GkOhlWUSxMDFcCNvO"
    "ZrkFtWBm+k4e+hMHnGnr9TnGQm1sUy8g5QYCsourPHlvzolnQ0rvkA4pbomcMbzrCxruwNUSt/tGAqSC+7hNBmM3etl5R5D8058A"
    "oKPqT6pI9M7Cmm3raPHS6KI0MEabn7WKxd2RerpFb4mmswws8nrZwDYzQ5rFp7l3MyoH8TXMeqANNcjiAIfGAJjYJuZy8QAONh0L"
    "gWDa0DszzoRzIKSLKDv8TWyN/FbPYriwqMFqgP+4cENvw1wuXLzz1A+yB0jSybVAvJDKZbYfJ1Ej5lghe6JVnt8sE2+KU1BgDIZV"
    "QQiGDh3A7bOyGEeeuY2Jc4hJ7BsP9SjM4yVNu5iyjjzy8zPMiBOAXyW1q5bOQv8kQVncQkaijmzlew97XKr7XXLCYjgjMWGjp6mx"
    "KswmD30c2ilLYSIUehckfhVcnVNhnJ5SLcsUnHaSrcCnGEATbCejpek3ivw0KD+knIezZttROLSQFQwMQzHxV0KbYV0Ij8R5uk1w"
    "UzO7GilUnen2IY40hSJ0JhazqTt34VkSaQO3/N0dL9ueYjHs2jw21xShh24WQbR+C8RMcydR61i1b+pe6Odt37Q6tfI/VpU35q+J"
    "CWie0ggsvMSvf90kiLycWJuTgmOPFvFrmMvV55OiUZcSp1+cfoP2VU37rnMu0OHokDeCCHN/8tOl4h1DzLC9JxlHYHIeCz5istF2"
    "sYiPfZ2E2w5VTiFskcOliaIxfgAnnj+2SHXVhHy6BA7hMutvHCo5uLpG3CKY34eEkhyfQOf3N+0rGSA4nKJ1qEVKiyulAvIdacRt"
    "YGYBkgcX2b4J6S1im6E1LnfwcWeJeqdbVuRDHO3/Xtey+kx/+qsff6arPD/64kjJw1CXw23Rew8fcQGqR0fcBTt4RY1X0qPOHS2y"
    "ZMpl8HldJXKmOEzPBtQMvveD98GyiyuleXxu3RBgy05mQOBINI8jgHVUzElo1gB0ja9/cKHhz9JCT2kSqNIZfd1fErM1Z1im/CHO"
    "8P9vF6v6kP7m03qH1JxCLTWgfy7uCkfUWLi+42B7B1PKGryDiQibV9DAi/ze1QyRoiKCTT0FRXS425rvM4EVD1lnsiVDg2GiCKlB"
    "www1uoWBmgMlQ/0gB+r/bZM0B4F28iqK6Ipheo8+0xbAGXfQ+RB5NcchSJ4zaiH+piLb5KU/6SxobUisJKW+h8o4D3KiuX2dgfNQ"
    "6X+KS63FIVyjsbTvzjJxFy8XiRlUkfeh+Q74q2rXq1aRmhINK7uyEpjvuIVwTh3A3qwnjRHJQMBF0CqaB4pnvFEwCIMSpCtnS2FG"
    "D1TV6Dfhgx3P4ctUknRhXMiHmaKeBXUtrOghXkscCkJAYdSl5gAg4/XObRAFDAdHAiQ1599tz0++AP9jLxvvZVwkf/zRJzGZ/J+7"
    "17EbLghdhl2MvT9/6+I9j+LX1pRDfl73rqtx/X1cJphzYMOirJDUNFTk8UiSW8srNDEmUQmB2tVxhtTdR0wyTM+YwDsQ2GI1BgtM"
    "tSuu0lqHxEMAmA4IC+IfI0Vjex4elZaI0KZA1tIKydsLOMkpblPTiuhXtNAcw9igMJr0MggxlsaeO+C1uz9mnT7EDfrvYOXMVdBf"
    "w2mNNFJPDukvhH8Q6arRS7SHRoq43mqvKJqaaQJBJzqZVuegqon8vQ20IkYa2yzGtT5G/qidJdB2F7xyQd4xGHEIVyMQeJevEQR+"
    "/LK8iojmGpAjdmEJs8DAPbSP7BmxNLrOmksXxKy72ywCQTRbCl4QPpUs1TS5WKw5YOQJYwl4Wy4VgABEHCZANBSWw8js6jBzakCq"
    "XifswmuiQQNWNFNW3iIY6B5bFXkSkOshCyBHR01A0kpefQnl742B3TIvgIgFvLh0v8H2CwmKuGKAgWyacpfcGsalRdwi70CuQEsY"
    "hvalCWw9pQRyV8Pessd1LpU7HoovQ74YItEG1KOPd3d0PH+XemPNvHsa0KnTPUyJwCNETmefyNZKzx3W0QX/efAS4zh7VTbRO95h"
    "crCAIth34MxT6+Dky1XRLbKQNKwMP2v/aTSW3lSG1hE/R2lOTC9oQDfuZoC+CDuCAIqtQqnJGwliAvH9As9lLot8l+y/Mh8xqBj2"
    "kvaotHBdWpx3OuWh2LayjjxG8jPifKizfzZezOu1PqUcJnqhRJeRsoUjAfzhcCo8vsX5ogTrObRJlfpMKe/9WqrCYaRkLsKdGV6W"
    "oxuE1Cn6APMAnEskaAmRWnxAMntqbZfFXSvdjAaFydIqk1NeaE6PtVlzWCcL15wArqMt6IL8hXomUnxEP5NWPV0VwDfpYgFGmOgv"
    "vmsyC5Jlrj7hjWLzVbfDslhIBkVunaUdmZtgflCmYgo2jucA9ya6xuCimUnUvP+jhzbfKTWbac6/YShyLRGekUTEUJn4+xft17u+"
    "S3DavqxVLAKuP/c/XCNKPn/8Tu2r3yS0Qh4XN8MF6jisyXk/qQfzFUoSkdrgtodYIUEZcQFlmlVDemDCTh9942kivc8K2dHrQZNU"
    "rEigZ2H4wlOjx3dj7ENcVP2KpVJ7C/Hhxyti8uHhieF9SKQrq1CnEEwc4MQLoVoqnJvSOC/Rfki0XO6AdQv4pjBJoGdl1qD3qqye"
    "6iC7WXmnS5HT0bi3RqA1+KJmqgaWyyt7ZQAhcGcM58cu3oxxUgOD1ymJCM6hFuqxlA0m1MUKM2rmgj2uHYlYsWYYPNzJybB3DyYI"
    "pa9cf75LaqY4b+Tjz5Jg5BJkZJb13QTibOKLmpziFS1cqnyo+zqxRezrVghYoDKZnJWM+3qwOI3nQxaxnoH47gHET6mDJQHvuR60"
    "CwXLz6k5GEzt6ySyES0yfZq1JUpTGCRSChCkxrXoEFKJMo3oBoLSaKIAQjk45MM4aDlKSKp8d6OSyxWU1r5anUrv3dihkQz9Qqns"
    "xuvVaxP8ya5KeAWXEySyfIXXq2wNCdEd1ZQeLCtWDeVWMBQrjvnhhoMwlrld8fRMaXqS1eV3M27Rkb71zxCWWxEZlNlbA5XBEWRH"
    "FR/kClycFc0zcbEpqdoTKVnuN7BmPFMepeATK93rix9fWxmyrrpGhfzOIQmEyk4Fgb2eBzmttmn69S+aFCij+h/zQo11HzKmWWB7"
    "GChfnf0h19N78K9jDxbblJgUubOxivPhQT1mpflL3ggYU9czRMUD9HC1r1FPV/z5jlvp3q6xdnm73YFtd0mrgvjvvn3usRodtZOC"
    "uKys3PlxWbL8TQJal5W9RWxv8H2uW6PdkFKejKImI5YH8fqDyxskx9Uv4M0Ynwhej7/X/YpeZuIK3t6jvLwymAsPJkgOhKo3IS8k"
    "D8bNyPtem2ipfu4ezp2H74KbrPgfZg2HQVwYma1it/hxbYChAejH1cPBtUbrA/fiewEjPDGD4lWILPQ8a3v6khhW+GbUGtfiRGII"
    "kPuEeojFpDaL29zDAZfqJwsDYFgj236eU8zeYWLUIGNx6UVE/5C7wu1NHQqwwKRGXVIUs1VQvSoNxVwFM6dQF4jL+gXR6gUI8agr"
    "DlHNJ5xXaap9VAevTtP9o48HOsjZB9SAf52kZuOYuaaqDBe5ujIwVzmczLo4fOusar9NYfii2K4AzBOsX1I1hDB88e4p5kv/Cwgb"
    "gGDvcwPdUtnshV2eiUFn1DBMsZ51wD+NPpCsSgFWQp7wPreRmvICAcg9xfEQEJ8k1hbHw653ZaVA0Sh3Ro+SRjzMZVydFZuk18LT"
    "d2npCBeB3g3etPGl97qt0RmR0KJ/Lhi3QYxn66Y0NBuM76H017ruquuECWBaAwjqUet/+UgpPmGt2sbce15sF6TRUhNhxU1JcSZV"
    "Lrx6PWiUThKUwQ99x0Zv1W2qtLQfqUzc82waghNhCfdZUOc+rAIbX3UWMgEPJS6Mde3hGLS2t6hT3QrqWiQVWA+N2sEu/7fuERPn"
    "BA3II3i/UQ+xmIAkjKB3ADb9UOfrq1dfxByuyz5EeMTbSlwj5o3CwcjVUiwl3Csgj7BERK9igYG5gnEN6wcHWgCT5LvFLRKgIb+C"
    "2tijXHA16ar2RXrC97/G6UdFuUNmKoBRCudZOUx7GRjOtW3NW4M9FoaIqciRB5p0OwhVbwCvH6T/unAtgTgJMWgJLnJTpbcHUvpH"
    "UcXAwNKIuuYsQpi/lWERNqILhFhSVLzoYVDtcogI4/dQfySJ1E2NMiny1lpjiSA1bfD9NtD0oKeJ/beF257PGKOsWu9XJ3gFPpgp"
    "fbhNIu1mT2TMjXRcUZWZpJ/M8AOCcJqM7JbQY+PcvKE7tc6FSfRZdLdhJmPVOOQZSr0/+gj/5jJlAD1XJhLvpTlIWXA3TcOgqvQW"
    "dYayYfIYSxEmoLhqqjO+9IxRE9UhYsYqoUgK5CLuIT8XC5bFn+5Hv1FCg7qEaCiPjTjR7Dd+SSKDB3jRIGmlDlzuIY+ZTrYuP5q9"
    "vbd4U9UIIm60d+ckLelsPDttidfM7tzfgWj6QktMCV6RJBHRGFpOLKFYyDpN7vwEDjb4MNiiKv4XVwWv2oYR4hrWEzLerY0g16Wx"
    "KN6UbDpGhfLHdl0RV0WohSOADqA0YWcPC8etgXA/PtEQb9x1NE5FjDtBXv7uFY4Ws2aRSSpnljgaaRWjnNyJaEG4qjWMcpBKwrhc"
    "vp3iVwXl65hrsTFegr2Wdg7IH6GcU45eW/GccvRzoAi3nKK2ridRVQJtwJ+SgKzh54OqY8LOU3WG+0FyFJpJoYAmiTpPr8/FV3df"
    "Y0EYQKshoK3VqqWUjthCR/1eWyRbUbNBhkfP7JEhzxMpScSJFAoyD7CwbYDRFyu4Hhqe0HfrDA1ytzHTnj6NRpJHuScW44XQ+P9I"
    "6j23SvLmGPWJJ/B/0PoYb9vTLAy1PuXnxEDosouluJ4qXaNSTXLOosXADyM0+WrDrfaX8UGxI8jBp0R2AheJbbmSOImH39SAwu8B"
    "0KMMsO6Ia0n/cO492j8hZSEvDktcyKWLjREeQF6I92ACFBVAIsCEXkX5988/9v6tu8tCgtwBDkDtrFX1Bslt3GeYJyDyrZrpA1uB"
    "lwhZFph4ttw++DyhxntEhDtGTpqhn+UttYK8XGkK6QuNlqB2paHHOg4QrBXTVc/i+9ZGKOERPAP/3+WGMvuXrheFDADsNPNezMyM"
    "popPk4oAu7Q7hhc9etdpNbmubwydX5TmkrrW1pbo550mzTKSZKaFWsfALYkdOJ3WIixBmq07lhhj493sxbTE0K0BMRWRBFuS7dpj"
    "cmwopTTVhojx3bdOlrZKJgm31eMqAJkPnRJrDkH1qRsCnqV81LDKxcmuqFb214nVLyYjdinw5st9dJRXEgQX7c1rWAXK0u+hMsGF"
    "gLWeXCtebe2JlmjCcnXIj5KEiA3touXS8tfQpvlTwuYya+vl31QVbNRlko9ZvLL///6Kma3Oriqlofa2aoyIB1X6eLBodiXjjngb"
    "TknbUwEB1fGool+754tdqS6ClP7OaFGYVK9sqfMjT37W8R3KkT5IaQoma5lErdflXz0ei5oLbHNI6wsMLV8zPo9GHgxBbR1IwTGS"
    "34uQ2sqTZ5iMxBevAAdUmATfoJZ53F8ew8u9R7iVFdJHmmeX/Gr6DU8/6tlkCxW7T0ZGbLmEuNWLDoevtXyssris5YfYdXWA7KA1"
    "RovLyCB3+gzZBI0+cTDFMWbmCHs2DKn4qpKk0hD3GFJ56IXdVM8euoTE3THjKlKdc6BufHy2OP3IStsDHXufRBw4DuXIq3abFoY1"
    "S+MG0lg/6aWPUm7vw+aKdWaIEX0QNlDC6Wh+sM4OLh0TPXFxRQSErkrVqPTwIybSGhUf4nTqubZHmJ4+r0U3+umgjrv9ax/r5BQB"
    "y/p4ffu0aBaCVraIjj/EbbAh8mIVQIu1sCj5j8PT+CDPWdAxNxGs9WhmhnEX5Ijv3oYs2maeh0bA1eYjlzyC9ajMEk4O4de4+QwK"
    "Sn5HDw9+WO5Pa+KGnKcIEwHoO3tjCtYa8kC5rghaFkfwR2VzioBWsB8xsHqBZk+M/0HbKUFUcUwrpW0pHCmgMH3EJWDGS6CDX0L8"
    "wI0XHwdCfyAr9MsZZZWi6TOyBbo7egHCNkUxMJCUXJFSRqE7kiQiAdXbVLFMHhfGM6ddGd7oW0NVJZFmFuM1PJFClfW505z855NX"
    "L6O9QdJNQi3h8JCSqHKsi6OK1+eu3GRLN3l7XrqYpqkrR7v8BE49zAqvhoOr1BPE0e8jRTKiB5DRd2s+sFzWmg+1BsJ7mb91zQeu"
    "uKgVVSiMrQ/Tigx3yQmHqDHxGT13ELHq9toQS+P4jV1rHwoiB588GUgAS6V+1EwAWb/9cRVRDeADdR5oJLDcKs0NkxESgLTrhF4p"
    "czeKYwyawCmOfLAPpbdUxPwIzeWoqqV+e54B3tk8lLc4BCwuIM/n+iBrJGV5AA6Q4QMedA7lpf9kfhUm5sUGJcaGXhEYOkSAQv6P"
    "DPtE28blS88Y9q00e0SotnFlDcH4VDC5El4qyU1WeLHolphRFC7raIjgaJI4NHnBo6rbJxzdn3ueF0jPLMd1rRHuawIeQrCjKFBN"
    "rqbqJ4U6MN+Ti1KS0v8Bdq2bChliLLU3T7Fl9w7HBlyUv5ZckM5LdsqwDBZQsFv0uZoZUheEJgtIhT3cxcqrmMGp7MCxjRJRQHkF"
    "ZKkBGRR8YwxeuvB9KL19X5gTdRhObSBjlV+NQyNNUqhJZXuUbJDyTm0IJCNHlogKlafYYNEHuhSeTPIuhu8L1SssZh82YKGh3+Ix"
    "NJV3ULW2FF/gbuU7DtygGgqgZjmszAhBpAgspRrnrZM8EsCuOC+Gvjc7BXpqPnfmDry/yJWKaXuq8gOZN/0vMyNCf62QQNZj50Av"
    "sxmOaOJT2dSV6oCrvDjNXnfXA4j6IOvmVLFUUi6RhEBTOiI5FR9IaVVYKCGHO3OucXseoNVZyABiI4gqTde7btKxBjSISoVLhrc4"
    "sbtWNquYbqwZfY74RkEFw81m804OaCToYQaF8iu6Rf4vU2/F1BhzZ9+D1WKxlf5NsxW6tOiTxlUCJ5zIJZtRingVuCyjJCvTtVJY"
    "nT3yoPzq7H6nicfMweWOusBVXWHUsHPJDGPsa4ZZRkkUbpahVo3jxTz8uuhUe/gf0vc1n/LmqwdeGYF8bVLnliMqbSY1Mq7JMBWU"
    "EO4BjitbkBmGRNRUCp0SDQp7163roC/UBDWP0dIJiRJxEdMb4U0+PBKIkmwCc9M9r3Uf4DhQXcEuWBsxhG4fSHZYksEoBRd7DoUH"
    "+ysuryurgucNSmTQBNlgn8Jpl96lDH+gpm5/iBdLvJIot4bPyFOMdIlIQFSRwPRcnKZ3ROSByYSW+qFsFhFwBwU0XEyptepVSzq3"
    "W7lcKl3v0Hbvn1J0k4FFITiPnOvaG03EaOMCz3/zZyS5uYZTeTBtVmXdVQFmbW82P59m8oqL0yq6NLXoGncqrsNwpYlNHNysIuje"
    "CKbr3uG/GKTIXW0trU+kUR8ppAwq3xuIgg2RIvW9GGVU0SupVK3lm00eTORTheKQcSJiqA26Qo1KTaaai6wg6zglfe2ovQHGBo7m"
    "BSCQqx0sWiKkIK9YVoTMks8do2weTKdbHDmYKpTZp9HLG7xEuX8rswOoAikN9Ot7EGkWT5L6C9PPpbQEwMEolDU0IrARdFujF/s7"
    "0WC7YpO2G6BIQUtKTGKh9SlzXXJIlBUqG/lwahYoauonxV4srzPTXKQawX8dqzTzK8U5h4sSqcSmnKarI1EFIgvYaNj0zJUWjk0q"
    "YFyXVW0hHA9caFO99R1h29og6ieeN3jXNqisbf7uE2udSkZJhYAXFku7yIDKl6g7iaS/FVfObrjFFPIeemZ8HWKw2bvTgsdcNF1j"
    "rXHp3LN0eHmpdfM4eZXLtdKeMJEnU9pwgNfncokOO+L2hUmKGevPkmpeGo9EmJqHeZTqXuH46nCfdD+etD2Lu2nVyxgpBURGkTeT"
    "eyHKVo4RGWIWl6RFkEmZmDi8bFld4hosL3THI2kQ6jrEWF2hopUqQtvBSEzZaxvjKQsrhP1f29jf5G4wPW4NTtutt5Ribh0wNErj"
    "nQL72745VysNkb1y35RrHoS9iKxVZgen18nxAwdEwjTh4Hh4Oow/SmHOQHz/JXDXjrKrnIAKPiNKxfpwjCtO03ZxKFbYHASAoHpC"
    "Qoq2y/CwxoZcaIN8VLCe7mYMuEf0GM8KagmFW6G0lNcolCSxd5mpVmsY8Yep/nIWlWPnGpPhqbxZNhPTc8vpHvW6ygIdFkB2pYlj"
    "PJ0KY5VignjfmVOpd2NfHkUTOfVqYldg5e17a57uKMl0F2n8bRVZtzz5xkRbJRlDUd8/R8yGGEIsexhJqiXPNMfoFS8k4g0pg/Tz"
    "GbU6FCMQExooGdHBW7MgTR7iyWPJnAxbA+yL5udoYPCdtcH2JNG0p0UiWFnim0cHdKWCI1aRQREQ3KwiuTBRnZvHavRfIhXDsJOs"
    "jy53/dfJwg2T4BjHpP9SE604O4ZAQA4a49hjCa0a0zghY39afIN+OvMz+LmqxVq3TxU+q16x//bYKg+fMdFw60Rz1L92+jLvmllT"
    "H9cCQU3XztMGKR2DfCwqSU8CoXahgjbMjR7NpJBVb0p/V+dbMIBSXEH2GaaLnnnemsVlYf67BPRTMc3l5C1jQdk0U94WZmV5QfAA"
    "184F/N6OLUFj5K41UlQzX8XU9M6GSQ8VM/rdbXXj8ZMvXISOI5ymCYBna69vx+y2OuL5YIQ57o1JuR4Bh5wpukWN31QdOn0crVM7"
    "q5qxvWp/v9EZ35FnAmL/1RdidUI5tLd20dVp15rM1m9aSd0NrDsM1GYtnPOJqzysgpLQuDZUPmmFRk5u9mhBWPY0R52ojrnAYiBM"
    "WPogHRZ1RSQuQ7rxSmLadQSq2jDJ4sTafvnRFy2w1kJzf3yQGH9JbOKPOxf/uSvY3IWbqgv20BJWzS2YTLvpad8uN0MteZ08Vgdc"
    "gahqnAWpZSYpzB2UBi9QGwcb8NfwJ2LcoAjxM72tkt9t7KWQ4TFuX3R1VFfwmVpXFe8wGtA+C9xZ23csOrhcdeUjKit1fKytvaTv"
    "pVTWWhKJQasNbAfquakqUx4Ag5otekDSiYEhMiySeVwqtW8vSaxNGx2LqhXTUNOa4EhKca8528hxHJH0Wv4JL1kDW7i5fvQE1p0L"
    "Go9dKo6b9SggXU5dlTa2TR+zginopaywGWL9idIv4cPVP1EO4ptNh+m/JR0zWsuZAJsUhVd1nXPywtt40xD7oa3vetXu7zKXSi4y"
    "40V5gYgJ4YGarDS1AYq5TsePWlxnZ8bUH5MMaRqzqLzuA/hfCPRNl3J73XiTPnnk5YMkoeOfXG3wZ25RkMvjWQYgyEdR2w5n9eCZ"
    "cMDIKkNakl6gvE/QFA8uU0EvkfXOW0I2Jbg+sIhvqquBWfYaSSH6e4z4Cz8IlyZ/ru0RgwLRVyVJDhu2rOOTmM2QGdOJ6qR1Ad5z"
    "0m1ft77npDXcweq960s3Ra31Ev7FtKtdMyj80R4tHRO9ki2fTeG/0pcu7boFfZDZWyo9ttC+K7JuS3EQKFsRFt/SVla9ncbL0NGN"
    "C/2oasqkWhSOVy010viOWdzhKVeJT8Za9b/Ajav65hbksEkBBNpGir1zlE65ty5saHUzHYCh19qHQvOaWofnG0i4a2ytjLgM2P/W"
    "c8aNFY5jBpLAaUKO/XpR+/cRaboUdYUaNqGuFac9G7UKgHJgDCcNqdHKChvYo46qnEhKMJXAS75x+46ukhqS6BwgrpzL3UgBDWMT"
    "QguvHZGUUgk2nYjN6maQtosLS2CxbBJWn5NVZMCB4Por9g5lU8VdqXkv+MxLSMuoGgOXg4IW7VBqO0lSXfSdsLHJBstMfaaX+K2x"
    "jS0/r7UD8e1y+kh7FOj3TDnCNzF+Ci/+Ehk++N5kWu0JWr0YYh9zSvivNXyX1HrWGDxTRcjb9eVc/wKaQ9NJzTToEwyzOmIFe2Me"
    "X4Rg3hg55mbTkWVBI7th2MgB2JpZ1Zc5h+71UrN2ksLvADMZRXVoosrzeTBRYVqS2UtlyviBk1cDVwetVb7qihqSkDG0NHnL5mMb"
    "V46q+CdPgw8eBL/Ptp+Dg97W/hPsKmEjhz90MnYFNNen04CFAhevfHpmiulYCkA5gPeEicUPOis/AUNBfjCh96K8teYW8IfMh4Jx"
    "5qB2SlxAOMl9J/jzUyfww0UZksnx/Ltfn+Bl24+FBnVtxNyX9S0FnZh2qYJwch2LDbRbOseWhlhWS4J2MfpLw9PIG2qduP6F3fem"
    "iSwI187C5TFTOZVgWhC3s6qf+i3LielKwn05PhFo1kYVjMsbvolN5UxFnhtfPQp2BFvko65ZaX1wbUuzEVlmo7+UFBT75noHV3vp"
    "ib+gzXxF8dO3Me9ApZPOXbjOAZ6hgBoeMgJKAJBYaiwyt1nckDAxKXVtWXcrhGaceVqg8NCBYn+WzhSooxfelhOmMR4154qyAgn8"
    "X1AddGUySaSj9DNMtMh/WZUmJ0pO15wjliUUQJWXtFKkUyONlSWAsGVLVR+7+A/hgYdTYNQjqd6w4keHTShNo2A4hKN9jTOrXvfs"
    "z+uxQnhL7qFyvG9FG0F3BnYNCXgl5X2DFzOXfUsjv5y8E+LrMaN3YUBpW2O/CXf8YEs0WDtUR72O+eS1dTwtPNlQCiMGM7VFL5qW"
    "3spCS8De72Os7A2Slku4TXI5AUdBwY7hV+HhhPpn6j4TH7m2LqHJ6fLZBIsA0fVm/KhqLyha3Kbj8WDWRkPRy01cwajG+B27gFbQ"
    "dSoT/R3wfVB/5773U+B4sSv9IJgCS5ro0YOoZJAGDOc1lNaCIq2N1tNDNxawudRYZZqOQGnjMr5Q5uwVJiGpeZ8OJrwKa9ggUiuV"
    "YLhU9om4GII9o42khJKNVMO8qjCMsDa0eQXOav5UK3VoY+dXFH1i9lu3Ga2e5Wq6zdZJyo2ckMjwlJ7CBhvPo6sNrvWuxnoOcGFG"
    "+zx/zmx3+epYMYZwbfFHBcz7CbGWji8tCl6+5fsjXCNhxTPeiqQwATcn0cniretqobFrqH1Whg2tedW5fgNxB37AxdB4U2wG+R19"
    "Pxqd8Kn5M8Sg6+FSoba+Zeu42pPJmSC74nfLmA83JzWXiUUmgm5RGBaXx8rZt9o+0fNxFA3hv9KlmabzrA5Bdmj9VFtfSAxA0ky5"
    "ffg3DJeBVWVxIwIQWRZbhoRYQKdto6CdDk/paqpzltotpzfLw4PUBcekg0DMVSuzxBMTatu8skb7FpZ+SZNi+Aa+6sj36hBkdKFB"
    "BH/aoLTCW4EXzZ1fI2DzTmwidKcfa0L7oVVLnIiCgNlbkKqjZYWqgdLapOvNgutVx1JJpggLkFJbZX4AkTmC16bjIdGk0jISZlKD"
    "Zgwquo1N863pK1jPpKFzxqgO1Wu/B55SfQy/ib0EJrWriuLONa6pGXHacJKodcaKk1P6Ewu+TWkz4PglYOZdRJleeqNlCwh68JH6"
    "MBFRpo8wLUPICeSEMwuQPTABHQCzTvycAgqXT7BRJoUD/T87rlE8TOSRdxy6vS1XE9B48tJ4XREAzDhn1ilKM+vSMC+jJNCIQ7hK"
    "Sl56zbj17pQHUD44oZXPSKh4E9dcly6nkwRhYtfkXC6WdKbEmIzsQEfXCgbKncxC6WaMGhwKGi3ncMyEYtCLzLCLWP15qUHtmyE8"
    "cPI4DQWaeOMCywgpfCU6S8saaADLknGxqQlG/a+SLuDs8YpCRE4m6YQAYSgLoMmsSJyucxsl/8mCwNF9nyXInQ59t4Y4oGaC8ZMP"
    "cFf0Tph7/QCeMELk5da8diXSccghnNiIFppSbFK+cSCrJBcxCKGwEWFXVSkygwn5l9zSi1RVBUxR1j+nT1YQYBUC0Hrbpr8Cz2eK"
    "Js/Vqe0zRYIGhXYbW3ks7Tg62c/8PM3UJltQEW4XTKXxNPFP0qjolIMhFUc4UnkJxuRoN1WOF0xrKfmlrXc2KlAyJnyYFoIhDoUA"
    "Am43yXBMvMPzSfyV1a6LYivMKHyKmDBBteIb3zR3tjW3m0tdQwjR3PGntlZIt872KhCS9/xGUCS2jpHEr76d4KuVaYtzLiro1gBe"
    "I8zL57Vekn69kZdUh8OtZtAxin75ZUeLj6F01omxHzWWo06VTWX2+aAkg9EAnxsi+go8lDo0a/7pFlo0qu9BKW+4uTxAS8Ph7Duh"
    "QxUxvTOL43qsaVTxzyjp/vJ7yz+sfPNKKWrNNIoD1tIN4L+OB1V1pK2WV9iJEYCSHkUzO0MUgmehGGZ8THvFqevu4siOvTjWLApk"
    "l5hLTW38T9ueL5q9sLZ7pkYAID300FD2b42DU0NvLIwVmaJffS93bEPqDWnV8pidbLPOmdBLUvawWEfbB9vbQ2lrJIQSo/KoLhwz"
    "iD64THEiXHLcea/sWuH5yvaC8xKP9wvrFg5O/GkG7ikP0Wc2WLJOaUxfUxru5SfdakWr+7KDTJQt2glVVjdKSurKe2nJ+FY4dayY"
    "31rWTB2tYcWyk1LDsf+c0XCcB8nz0vlf3HDYE420u7uB+yJBLlow3vrb62ELNYXHBHDa/QmPGJnRAdZFy62Bjta+DRij7biHbLK7"
    "XjocwFI8yePcHv0L1a1QynKfpNO1T9CqM8d1rF0RV2aglRwqS41REN8DZ1LczavU5GImV/kHGaHcgmc+wJF96aHMcqzQQGN69U7v"
    "pCeG4O7q+1itz57Fk9BPeZCi3Qai+enXT/DDp18DLhgNlwnTjldffuUbaPyOhhc7HTMrPeDNosp8jcwoeKo0Px5pZ6AD5ZO8YqDE"
    "lFS2RA5fK2jcrT+qXuLwd4bnZlPA99fuADcbAtHKR5wQ/POD3LW6O+ajAT7AJXxcR+T96Jtm6O2rL40SPJG45GEL4YMYdnJM32nW"
    "PaoyFqgHNbzYc+Cql2CrSpc37jvHGj8SyCg7cHv8yGjIl3v7hlU7iBrQ3SvMU0fYUizTUHh4QANS7kkmk15TTlTXgrJmUswo8cm+"
    "cIn19Hu+Tsez7neEQayD4D8om3OUM3iopWXc5VW7ObAkOAyLBlML4R5BSrTZ+3odTolQNt43Qbsu+c/WNqL054VFrQpYBBtLd6Dc"
    "o26DRI+k0S0F6E20CRIOGK6M5xtH8UToeKggeZv+14TTWZlrRhy8HjFACukY7mxrZTAxxrxE4FixYRFTOliaJ67yIXmi1UImvyHS"
    "iQcO0Nz0sXusFoOho7urQxJyBfqCzrzkAZW0JR0AwUNqZZJRKCC2QHLP4+52QTLYg2onrF+HwwsOlKYQQrW91NWt6rhMa0YojQwR"
    "ELQNBg4yOlhs+ZWqIh71+8Wr4BzezkqqPqLm8X1YhMaMQMUKGtrYIdRJ6XGFAQRi4Pvihdpstdzdz2q5T52eUjI/G/KiaFcwwI9S"
    "KpRu9NN69PRCbfhKxYkHMUdvK/PnJAOHP36YA37GQYkaN3VwM5Foo30U354ZI4CVOoz3zLTbXksqk6LKXO76CiWhr898Hlk/WCfP"
    "5sa/0UrCtIamIGa0thB1bFqvWF8JfdXcZesv3fXRjtya2Hng5JtMJVth8iCoEtAIvCuqFBbtbQMfXLxDplQzI4ahef5UhaimHokX"
    "QrJ6+E7lkXocCPh72UKghhXRAZmLsiP2lQB8EWcU4eMNr9uA+CA8f26rPowS4hn0W2uLvJZCI7s2CEx54Ta9CqiK7VvC4TLUTdrQ"
    "oYf01QwFwOMbnldzTg+FM2wY22KgdNz9vVRwfW6YIoY/MQTowYX6dWarBYDTIHY2ANrfjHEUe8c1ZCuFrCPaAcxRnGi5fMxGdGem"
    "u+MFWiij87J/vIH0cvxX3O8LadaBDODiuKPNp2IZGyAkb4GJT9cu3dL/FJViCnBlsd4oQNzXhXpK8qfj+XIfmvqNNhzfs+anrV2W"
    "JcHuC3dTStVg/WLF/BtO6k95geCkbxWIo7WGTBhODQa5fc3o8L+jKSKHpafghzlUVkI9hLNRse7hbOzzlKukNNLPm9YrDUGX8pXJ"
    "BQbgBjPKkY6qhPLZOsJPkTLPXjCws8rKM3qqbDG+HPfdtSQhNRhZ2YCYwC/YJ5qV0mpVCqWHXkM2Sbj/qjKRZHziddYQ3CIqpch7"
    "GNIDab2JCrF2dT0kChMVWuqxiH7qyrnpqNJAMHRUaVPsTlqaR4OYNGwKVyATIafVTZ9no3MHdTYwq7cHtERWp7WXAScmjAACI+sz"
    "tKnJ1feITX3R1tlSpxJKCta7O75sFbBYrHeBpJT9dRO+XASQcdwbFVy963HCxorphGNvDMhJYtnamkH5jPHfxtwLjQb+OD6/GmUW"
    "sZk6KcVMwdCt9gU3hdMC9MPosOrRVZpa5HkFcm1oh/uAthlUgeul4/HS0U1jMof3Gl+VjxnHBlP4ytozSU/4wXYJqc60AlSYMoVc"
    "NiwkQIqx69a6a6T0UwYlmNF4oxEyOQOVBLSsaZ60UBfZCOA58LMPQBzF5d3wGgFJFUSWEtjW9znszU9cWgGBVi2ozMIoMTsXNfWM"
    "4SBjw6/oKYBHC3pKZIIkDxx4fFhvdgUNI0YyP3GUHdX3xDS1fBcm0q5S0cxmdI+yVMNK8G1R7KUe8up0o5uqGHsOKi4QomE+bnyb"
    "9Vya/jG4zcIzjhySS6YiA6XANtUHdGIKA1FpFUluwGt1Re5locSB9BQ0Kzx8TgQUXSLa4JaYUjBJ1FpOdnydeV7U0vQAm5xVQjAH"
    "rEYBDG+1cMfKw7l9+2vEb0GpX5LtGmWL1Jgonc2NOS9S4wKgBXShZEfIg4Mw1Wva9UokC/5MmB3yRu/Em8BCYxk6T6oZMnlA9gUq"
    "RKcNpQZT++JDLlXf25+wVY8fvWj+D9HLaBlG+NjH33vZCIiOrWyUqFZ+rNldmgw6DxDu3/ZpGL7uiEx6+fH7Hfd4zyJYvTYXLVSg"
    "RdLZ2J4e1kREtVtl8VQTsbyYcYCFKEJV440w82xnuKFZ1oLGcyqLbxTWr7e8AWzhWfMLxhzihC5uWh4tdzh8S02xf+EZc92tXT5J"
    "UTNK2jger0EG1uTLtmfdT7peffklPgyuBO0E9qJNpUdUH8Mdi4ASDV7Y3qYuY630afAudy78N330/fdVlGZMfY3sODnj0OhahQHi"
    "hYqUPgM/IG0yRlEJzQRh3Cp2tgOBrkDtSzcvD3vRyy9zO0V98E0SxVJFrGk3br0mx6SKg838EMyRkjeGTk3rbf4k6ruN8wXD7PqN"
    "2kQaSfIIsrw782FEYi0SRR0ejQjZy228oAckULQy4G8ElRwnnhlU46R2lbgCM6c0lLOnBsiU2+DF2R8SZCzTbn8RvK2r7PCCp5pr"
    "ELDphVcgSCYy6zsbY4hu6o0HflownWwQYlLMdTUw1pAPH5MajWJfWQFcSM/Io/97N8TJHIdvdEEGHlKvoqROnOHL5m9ao0BDTa+4"
    "KAoRG6L/rc8fe8kp+7PvH6wgrHd5Y/2mJIKgtcn8M7ShqUhumSFmuqVu7jlwcQTZYU3VUgxLe2TNLPlJUZtg1jySek60hdFYZKEg"
    "jVLSqEdxQRAl6yQy31BdKywcxFLIHtZFUquAYf2AbU8Rg6f+P75Tfg7D2ysLWAUGAdpb8iSeRlKHnIZbFOQ0F6jebmhJpyuqMRcr"
    "U2B8bWFY/T+ukHauc0UWPqON+pKmbaWQdRoEi1h8kffA4vm01qEjrgUfE+UXsEXUbnNI6/eGpNfAupx7HyNLqNZ8zc+NIeBRc3R0"
    "tz37Lv6zp4AHPREudmo+Tx3Xpz9YHw2FBzYynUlXuTOg0Ws6FXcrzuOgqJWSPgVu8iSOoo1h0WCbNpG0zEl/8lWCMiSIjs8rFpTR"
    "awmbuK6x8g3ESJTWV4zHN5XdjHKpMhRVFKoDiZooJI2uhqyVdrBRnBgTBJNJ7aPk6DwYtb7Z5CcR1teGH/ljASG80X6sOIRawipx"
    "eaYV4RoogU2U44q72yMIhC94mQ/tfKtOF2X5WrK0uGJM7cyCVgjBqfALk+tUgzsiLp1EvOKC9lDzF3501nvsFKaEvj+RqvFsBeon"
    "WAziVqjY0A8bCIwC0TBhESrMMMxsu6a6UbQuKoj1ipvxXkB/oWGxeZspU+h8sPiugev3dNP1taR1gEqVcCQNeZ1WrCQLO+MK4zgH"
    "WeIg+dbVCbLkYmJbysDMD+m89B5IIHiwlhtPwQDmiLNPNuFWRCp7WHGbRpLfaa0Xx4xJF47D1JykhadI/odId2E/SO8odE4faqbm"
    "/Uq1BL1R/FGre2IJfOvax5gc8T2DfmNvWVn9kjxsybsw5unyJsYKjq6JJjxJ+6umpzbDfhIqnlz/PjTKK48dea2J8f3SwpL7vhTX"
    "DTEJdJJ2ma+6OGGTJoCuWzBMw+XCMTNuvLLxZXRXRIvR/BiFo6541RV/iy+jvXOt8QP+VyXq6rQrONeTQeDznrmCWlVITOnYqnvd"
    "Dywb0iP8voJTm+gK01+i1LeprhPj8Rd5Ck7UJEiJkIkH50mNxpun0qknXdthHukEypxBg5+0FBn0e7HyYgMwaovTQNgBGf3xbLra"
    "yW0JYmUtrdC1lhcHw7e0KwwWIkZmIQ9T2WJs0tuky8xoTgHOjFOjJjw8pwFdw54AEaZd/+BVAEawwGvpRuD5pQbqJkhyW4nTiCpD"
    "UWFDr1WZ1MiYKL1nzBer/Xw7DzkkgPg1lhG15Eb/gT6sxYRKDWaeUCdaU2+glR3WxMsotUHtIr1jVKq6ozHhxizeqtRwbfQ8/yGq"
    "bhTgu7P89MrpkpkBXCeQYKsds8keSgWUoRrVGNfrrOV7id9SQjcm07G20bpmvHAq3pTm0BZKUCdLEN4RaOiIGL2nD2l6rhqWFt1y"
    "VO4bNCseIRBErTVkpzs1FnLvscXG6GkcInja/HVrV9wo6mx93vydmkQ/vHhQIhJ1hQBLHLZuYjk/UmzdzrLYBQ8FCGQxEaVdNMEv"
    "nEWw+bWhG9kVNrbfxddXHU5WPUEciLAHoCxdcE5Ec+s10Zg2ZSAyzqylmX4gNlYd5vWfrmXtgoA01+MHPbpebLb22RQ83lzcS4hP"
    "v2S6zOsVWS0i+N3hOwVWOoaHOMFKzSras/Xvr5xb2NCPfIpkZ+tTQqu6kWdo7favmWGRwItThhifqujMozx53HixP9QgTEYcFWNC"
    "c6Au4UMjiPbkQw1BOYJktxKa3Izf4fd5/nMU271s7oo4TrUcX3nyzamZGcEfNdJjUclp8qc4kfZD3trxxZ9kUj+mqNg9/31lgx8F"
    "ZAjw6ly7BWtPynclH2s2IH6rkNM0RJyeExOzJaQtAOsX6OemnUh3+VbXg0Gb+hI8hBhialwaEAjD/n7DTIjbvSrSFsh0ySfQi9rY"
    "hiZzjUqNhjPFYz64acHYlRJbJ6oMFBfCD6kGsJYpCc7McME0FD52c6tWah6YqYIaOz75sCwWG4QqB4+pRIV9DXP9cAIWgv7FCyQ0"
    "FtgNw9TxxWHoR9jLYP/RGRDWSRMzAuJUYWK5UdamCK5HIyEPpiff580KRpcK58NS/khPg4aKtW08TCOcgNr3xNfRWo+yX4S/qZqP"
    "fIKtIRbvqqUirObYMtvzq7FAtyUo8dtsw/Qe98CTf3/oarfAbsBlefpVc/uXDQgX3N1QYKdEAzwEo9BaSUps2aBWpBoMXySfNqxH"
    "QJQQXkinfVWuUfpqogULPv3p02puedHW3V09MWN/KwfP6JjOSqlnwDPsil2sh2n2RECdToGr1QefSQXevinHVt+AkWgpJTL2hbB0"
    "RnY0bm96sbbY1dTXW0GtJcpYvBpZ/YOXAbN/jmrPL6MigrjbpPauUlULe35BiBZWo8YnAjc9zFEmTecjcuCewWBTXP6BiI3dRLBU"
    "2eBqQBEgtSoCVx11Bh36bvT4a3uSJIpvB5Wp3pU+OeCWXUg4+v5ZLGeHmPoUvWfWHoX6+SGNlbjCoB/H5cP1bYQxelSVXGTc6NQ4"
    "DmCzD66OOQTQU2pnmeMNKrc357wR61Mm3TSyDSogrRmmi5E8EWAScc5MsKDAc2iHlPtq/eKuCQmn6Qgq1B9Xw0A4snu3ZTIt7fbz"
    "Dz6bHIqM6OQJycQVVShzZvcHVUw+EtSxyzpyYCUr0scBmsSiAgkkg22EPohlF/5je8QiTO7WpY1gbCbGHPwDOeueNne1Pnn6vKOr"
    "irgOlKmXMxwOosq5ZeVBEuz8cek1WutMOf5WDUrzZGNndgmqVNiPT9ipi0DCTtA/9J+ThXn2ME5FXwtS7azh7200VleHJlpaGgps"
    "m552K28cU6Z2/qB4kSp9bX9hb5sy5xolswKC05wa/hq+Y8nk9l35FPaGlmGsozmyQgPqDr6lE5C/9xm6HujK2pL0dL91WAubz3FU"
    "2IqLUIg2WjQxPioUvuKtDCIHYAFV1cF7yNH1hUcNmY6rx+Vd3Ijg2LAbaywUcAaxxsip4srdXTxM7pmhi5ubdrB65aD2KyS8Ls6G"
    "3hjRjmp646ruldrSkx//6DefffRRk2uEJyeRLPNVnTX1eRB/pMJKHfpFcU3axVXZB9BFQYy2ITZPPmdFMP6LjmoUEkv7Dhzm13ia"
    "BnYCKlaiBMOfP4xVk5YvK673EhO49qkI0stSjpj+rpfK578NWSoyA70f2CdQ/1ndvFFEdRUYnu80nWJdOMu0RcUQkltoUapflTg2"
    "18PwR0ijWV1SE4C7GbfEYgbFIWQh7qlUGVJB5HoKrh+Ve/hWKgLdc8AbUY+d3NdAp3cydKsZHxxLu44+Kua1EaC41aZ5bRXrkBRZ"
    "bGAiZm+lKXMNGbJtO1hP/nnVScoMrnlAv8cUWCeexuIMv0OzNp5ML7CJbotK2KuNePWQobsnG30t1Yiy2qc/th0ka1+DLqWSXQIB"
    "mZjY0lXCNIOUX+EKlCaO6pcE90yg57DmErn1y5cs8xCbi41Yhtf1iNfDw5D97QnDkl7l2JCj3gmu2O9Bu6kTD49gsFwzA7JEIke6"
    "QdWliv0CZBdfRX5818uObr9BSJO0425yfcqJH79GM45RUo6sbGA53/PB34Llv91RzLO5uMsoBJdbJlcH63ZoULkPTND4gFhB0wHc"
    "myXwoorH8HunxUqDDi5ce1EyLRxcNXEHOY+RJZpylyN6ON63PbU9j1W9j81xtPOiBIg682oKfx11DDs8HyMbZMYAH4yU61a3sF7v"
    "Z2di26QMxUv4Sjl/yV6jeuZGllDpIdceM2E3XGuT4lW2GV7C9FokteEcLz9KXGWayIre37z2W32zfxk5lWAsoD5KGiaiDmu2nz34"
    "lgcrqzNsCiYdUrXLqR6pCNeNKlY3cmKw0StI36TA9bt8OHHlXNE/tn/06We/lB6+4FkqwqlImIHob36OH+itRfuC6JdNfxkYb9Jp"
    "8FOcNd5QkSbc/rzCBSBGZ6IqgNPVIDeFubDtNq5YYUIMNraXJYBz7/bR4x8gcpwkqO4va9sGyzljC88c2X9j/SNrG8oK6QMbymoz"
    "WNdTlj5gbpSC2/aU/eH9YHEb/V7KbtJcj+v36F/9bVf1PEEG341OQvEDrrvdJF2ZmzRbpq11+cLrSeIdrqcUWuzafyObVOkjWz/8"
    "ylh3eOkVLl1218CYeV/M1m3rjLtDEam2zhhIqEYiMSrCV0rfCr4IdnnBzrbWZw0aFlaJ+8fRIeBfO4EEbwU1irRAsq2Ev/8gncvi"
    "BmBkUgkWqaU1Hg20Yl70j2ToKIUnvbyhEvDwKouk5LrK1WRfZul5qa2tK4NZ7pK9yNWpMlwYww6buaoks67ZrxtAOLQDeeWYbdwK"
    "i6SPIq4pci2KsfDIb23yoVq+6ese4CwKjhI4a7wJ0nzFuh+D+77e0TmWRwCokoJONNKYHY3I7GRBMRxVf+XBk6aPYcv+QkQZf/ZL"
    "23PXMRAp6RlwREp6ph/7FL+wp52MDlXW0tQVK5+1YbASVQrNieMmMnajtNJWaOG6wP9RNWmxC0Q7CKWsvhOD/NgOTTspaGkHUNr+"
    "CzWnLGhoGvjYVXzdN7mhbBYOTZmm5RtmZY7srOsW5xNgqLqvLhaTXf5PPAyRYeQdCMLQDxYb+yuS70hDlNDcBuucoPuB/RDIC5mb"
    "bA7m0Jm6fsZabBJj464od7NkS+AjyJPsOrJ5I7vPynNh5qSI0FPfVRujOwCQJs4BBhF1oe9SARcB9rQct7ApSQoTtXA4N3yMpoYa"
    "Q1JHTuCwl+62zQzYO1IMCTkBAzAw6EOIunAYe89gaVJTQ8fV9NGvP/vkI/zTXxX0RcfFcWqMlaiD7LgaLCgpMLtH8DRKQEuS8eaT"
    "mvByXIemczoLmok78nu1WyIhksEzY0hUrZbKZxhKGJCkr6Wx0YjgwzkQpvdbWrtR0x6jBlKQH7TtxBmOjxKPubR6dd8BT0+IYqhS"
    "GD8mrh8PRMTH6DMBtTbL82NZG8MNAnvRgqFIjyyJ3EacAQ4OyoOHHA3QRsrGOliQUxQBRx0zpDQQNdCvHAvQteWsEG0ONioA4OEV"
    "QixTG4pDohwpHlrKB16YWTcs1H/e/OKl3/obURfJM2n/QYNVhSfVc8AKD5zcxZxpQ6uonru84leEeS5Xv/GG5BzIcwErHrXeErNl"
    "YACtjUiI9b6jdrSeCoYvmMIVLFd0kvkr3l1IB5REMZJXiGPXHBW8wykFb1kiA6A9pCpT28uD5PG8HZaa2SVJp5/phphusdAnYBAQ"
    "Dnt8WBGMKh3wELHCiCVjn46TSUJTlgeraeVgBZDbPEWe2LNTiCEhe+gFqJ5ubHbyUW0TM5Oc0mCyXCnb0GwJTwkTRCwhes75sJXm"
    "oiRjBzlVh7WKawkjER+IUautV1cTxAxEMWuqYVeSgknQcUwkNJDrcoxVsvj+hveKG2hzfwxmSvkvloIYM0XrsdZq2G2mNV4hVqHU"
    "dC3ULmO2Z7BQHT/wwnX2q2buBUu7mhZkKjYg/8YVSNMxhzawnVTfWY3KJUMLx+aanig/5aU1QgB6xQTNREvS1WHRvwVOib4QrsBj"
    "tJvFk0mfxgry3tqe6+5S2SjUgmg1oahXDVi+nVKLhkkRt+wmw8bXa5KaBtHIOH5LDKf4NGqEqbBDAhOpBEnaCB8XTm0NSJ75H7Em"
    "IX5w4aIG3HYwcksYAsBkwpWUtqR3s6rjkkRRkzpTjjCYWG6xXCUuM4m4jH9OSwVW2dk82oJjztWMvNbZaml6HHZjZkT5kViK5iKa"
    "VUkmWLRp9TdXRmwEHvnsKb1tqJt4qMBjAJBz5okGU8a0sq0DMCOXIgalilUHWrlF7gFNAVLcVMFcIRLk+i3HeuSK60GOt8VRdIWs"
    "kkm2zCV24H+UhPnkB4gYH4KaJnmLsp5gdpwswrr7a5r74k4NAdq54RKdtJDEMnQKx1P5SC++wRduDWZJjEL3zaAnx1Y13pfVchX7"
    "Ge9lbcPeBKIzdbxAnoB6UQvfPsZxJyUZBCAuHrns0jgWLnDh7TqWuboDTFfzs1ZPfWuUhnFbiASE2CFCJLhN3QjjLofuHOs0D4s3"
    "wTXsm7xBmqPSZh2K77KufI6JYu1OsH+rfR/BoaPQfRurGwrPU2HPgZXSLqSlSQvdTLWCe8vDGxonwy+C9cHgugAuEv8+YH3B5gzN"
    "hkse7sdK8ET+kUvIbkrG3i+4aJyc8G+C6w/x/oeknn7CMOTjSIH9Z2o/uurQYogBWaIkIw3lBYYqBaiKyZRvX0xsV14ncRi06290"
    "OIU/GQJQqwkB4LHMHK+rpqVAGI3jgEuzsnOCU61FvNTl+Tkp993QK1Q7r3phmYiwLKr30edqq3Et2DUYAhFqfhgNxSCRXlrO/UhT"
    "Qk9uLMpg9I1t86kO0ccf+W3lbxUwHk4Keak4eRIMXUE4jPRhiERfnRCTtD6noCUuuMW+CjMnvLY7zSnKECUDxZPKnUZwUewoQwpM"
    "WNShw8IaFiZbn1vTo1Yw+bTtRw6j5IO4glF/8/ZnnQj4PdhzXNbloXbj/gdiGHyRHxo88pNI3Kv5W9pcMhksGie8nq+uh1Lpatv8"
    "UPHUKYOC1BI/kjvoptNoE7l7v/Loe+Nsu+8M15gLJhEb/ISfKRAZYNqNStG9YpzD9LrLpbHP6RTxCFBlhhIQXO7zt9zfq7sfTm0b"
    "cxpJX8GG3E9b2+0WxJg/+rTXpj8v+kjEGUczYszi4IrTEd/XUfJBdBK+JvYuzXiIK/mKzlFlrujnKlrRd9CHvGPQ9Ma44uycg8wG"
    "rEOoCxkoA/+avUE4WLM7mu5LJEvzl6W9zSgUw1SgcrKmz8NEDzMbF8eaWXUks7KPvEeQdgJgdCdBOmyRek1xJdysw1O/sdPwONwX"
    "44Gjhfr4uiZqHDGo2C2V1wWtHsBIufFxS0n7UbF3syUfVsGrWTHAJrHKSv3Kgif2TJxD0gPfUpKr+0KKxUormbrGN4YZLQRbAYlC"
    "VMwdWZ+Fj5S00J5HLpcdpOBEyftgZaG2e//H1HLCGtrJhwle6VLjTLif+6OJ2NcBKLnJWV5ggjnVVlUOdIWbxClcFVuFzmuO0Nrv"
    "Zmp3igyW2WEIar2NX7W1SETeL12qJxmtvHlIONZ8xoYQ6lyCmPBE1ACSL5vj+bM37X0lJIq3uQVPn7dpd3OpdZdIKnigxUTQdcOZ"
    "amt/+aq76e/033+vgKVvW7+QvnWxz2IZ+eT2rm9bO7v4dD0YIEt4/MicNdIZgOWgTXbY8eMGuWwgrc0fsbDUbOlDEvrTqrhtFvfL"
    "C0u5Nqn8jVwBjWhJuOpG75ej1hAzLSqSKxSq9t5eQjZIHh2r7OxBG6nv5GCPYhSrS6goTncLpC6NCD5lRYw7/TAsygdnZoeirOhf"
    "ExOa0YHiD5k3gLhl/jNI9jCWJ2YkEd44sfszIuM0ff3XxGTcqjZJunjwveHX7ZFtBhi862F9rzv00JmOfaKuxkenGlX6On9Y10Tb"
    "wNUfuVCD+v1OMs6LGfAD5+UTzx6zgXh38sL0tOo4veh4dMS1a0lYTMWSBE1NWVoupT+kNyI/V6URTxjQ+FwhR6yz4YRoYkDbdFKH"
    "2M6nfnGFw/CIJaYIYjbcFpw8qZFYaI943p7jY5EsOUQY0uvx0ncv1i8XpRBvZqxtrrXGxN53c36dKleZ7ZhkbZIi0u0T56b4lNW6"
    "PUgTOIbfOnV3viMrdYwPt1H69iufyl5g/Wya48L6joNerQsRz+9Nr+3rMM3bSfX2u8bU/vGnjLe3+APD6WEkeDDOcGpLdvsYP8Uy"
    "pQ6rPmIjsWSSheUNPFW8g5UTkANZTjL1VlWTx4q6yddo7i4l3MDG+FnXuLyz0Ju7NSNmFKUmqm42leWSKBRHJY7KI6DkRlOmC50b"
    "ghCKx15eRzLoXXxIMsQ+UZU/IQK9q8vkPd7j5gv4MZYWVxeMOfGVFEIUj2JQrWBgHIcc8VymS3Ppymp/rceO7xFHAtzkSsoDHA6M"
    "Y5Im/CWXDY9gfM8CDkz4QZhxNDrCWKI8VI06LYWFZFPD0NhFg7uI65JPS4xASD8nnktbEAZMd8KiqyRQhDV6f70e5Hm+TU4qPwT8"
    "hIHe+GDDcv4W00LNf2VuAbNEhAToO8wMT6GbXBgWVZFAAhVhAZwximJySweLg9hmH1qoPBc4KCjdQMCAwrF4bt7oQIQSw5Ql20Ik"
    "F49E/Ikf0I4ijiqVayTj1pIdYo7Bx3qdiBoc7N3f7QjwyMQzS0JRh6VgPNZLOsfa5CK4h6tzdYLENG3xu1Sjese64VQHVSUqQLFs"
    "QrW9DnfBNTxE1p11QhKP01mjCmKFF8YwSQK5A+D5RFGqn/YReqH/M70cD0W+Aw5nvTEZQxxwMedDGRwYwcIQHgAuRnLq+xrtV9o6"
    "rCt2gsM5Dh2C6vbWmSSNXuCAQNHzDchIsEWAkxPdKEEgB/5RSA8ONfQ8c82HfZWZ5EPoy1jcxy5TbhMhQrFdgAoMZw80titrxY5f"
    "DNwfT9P4k8ihQawsDrpQ1AMvFI3jcemp7JETYjqw1Sih2KOqa4YRikBZDWFF3V/FS4ftb1qbpX44Oo4X28hUKG2e9QUThrhJ4H28"
    "rBAVuWlEJbmkaP4ngTqYVFUTix4KGaEZbG3lJldRymXmhJAiEhmMkRWlDdGC2TWvjMdQM0ohktof/AtyplUkvQJ9V+ZDLfYzbMqm"
    "vfRwneIBbws0mesdKiEPkTcRTOcaybjMrhhY4MjdQB7X60r9p442eWLXC4/RykfNV9vGovQou/PTyqVQhT6xWq7j2bMnLa+6v6tG"
    "rLzr+2L/SYgZphKYDIvnqtQU314btzIlNs3PuuM9Zqt7FGhyRJj4WDjg4Zvk3wY2a5H/Gkn8IT2PiAGt39RACVtcTzLTmmn1LQyT"
    "yKJAElASX+RhyZ94HpYk1Wakx0mfRpIYFC4sGdIQTZhKGZhENNLKRu9QLCyi8ToqeIaX4RhCmythH5De0O9my3fGbmOUxoOUsHQg"
    "Huwp4pNucO5YPGmc6ioXDYOEOI2m14NUm2kLhQerMx8cGZqgCrhhDVWmEWUDlmfljW1BaQhc6tbEOGJu/1LagwD9CBJ716DQcY6r"
    "M00qaXKUHSpiTRMuRKII5MknVgKWh5f76rD+TO1YlITbG4ih2BbqbpD2lU9PzTGVc2Hy04KcI8+39J5lYdRcRMZvDqhtVF4fp2/b"
    "gxo8BX0kaRCYGfNb5rV2v+r0ueBAYgVInfiH4M8OBk+EBe4KLGog7nOUtYgyu7JgQAZdvY6Bv4OxFIDvzJiHN2vYUwPvNL9K6K+U"
    "6Nw0K4ahC3yFbEAVFyQPIgqTzg7rzaZhF57nrYArycl7bmNwpjJvmsJCa/K0P5AKxwebG9Q5wp0RsYO2wZAm4H7ZIm+KpTSCfvO8"
    "p4g6H8oH9hQqyXLoIbxYmp9i4blS8PZemdYHH6yhZq0wNuSKIsaffNva+rVMLVrg+sWTwuTjOqzGGoWGx7HhCzOgkG0en2hPEvUI"
    "1X41eX7Jlge5PGglHHJI7HTdI5406iou8PCIZibwJlUXGm937aW0WZthiL0ZxdOZA2CbwoQtfpNGBKbGTK+6Ptv90BQMEDjimk/p"
    "3NJHvL+JhIYQDG+evEVbVXBiymUsLWc0IvMumhN27PRlhm2drq1Mo0YCt1smFgQA2dvZiGYcNWS3Ce3TE2Z242enHu8JXe2a9/FI"
    "gRZeOn7ovHi8UruOnNXr9UsbihuJmBhSYML7VlcuMc8JbIP01QU4EseRk3m9r41Q7E1+9bKlWYCJ1dnj4PW42YzIrbeOj6CYTWGm"
    "96yvWz0C3ueonY6an7qHqRzjPVnfrcycIEdiiCBciZucMbaKVOFgT20svmC7sMTfXD3sD9EqgU+uewu1AYKXzZ1Gqr1HrTZJ+hdM"
    "M0wtIT7k2TVdIYXhSDmUvDaKmouVhKZ001FohriKLu70YKpPw+s11BMKExFkklR6PvCCh/klnr7qjicQu1q7u7HLXdXGjnQpMyY4"
    "aodzh9LAaqGSPMJttdc+Eb5ZZHYTNrEUGeJkGYWIjNU8a+ZheTQkQX9e0xChwWBcrS0DVWgPYvtOqPgyCoRRwGNG0oSvsZF94Vgu"
    "32cNLC0A7CjC0qW5mUNdIM4oqAuDZ3vYrOmwzODv89KIEkKwUa7JcgPTsMOQftd7oBJ7o3uKmhOORVpoB+c0Em4sLKW9a9xd4uVX"
    "Hd0dXe+egwluC8M8S11fp8I90yjFEVEbltS9Ma1IEF6xDNkU2PbD0mMMk+qV9xsKqC/XaFiO1cuwd71ziYW5BBeXJpH0OdEkvebm"
    "lclaMAU0IxUe6xoVGLciv0NAM0qeAKEZ33PGhgbO68pwEzm09aqE1sjF9Qi5cZrziCfmTRGZNiARZg5WUAkfhJDhS/eW3GhlACIy"
    "65HjRYw5wN5Ir1T0zY5TA+r7kehyHBe2S6tCa6i3hBrA8AHdzbNa38uTGLI14YJTU4BJCy/1W6+3ut2DGvor19rV/TMGse5U3g7R"
    "Dq3tLXV42+pvdF1ZGpG5OypUY5iwexD3v/r1LZ3N3/7nvD44rMJ3L9bHhcbb//6ot7rZSOAd1CjfdLQ9bfWn5Y/L7qtmioW/5q3L"
    "mmtxDM+fsDD7PGEO+c2qPB9oZttjuF7EOLgAdGjclG0PVN1aRatNidh54qaorjVWSFjCxpVN3U+etwlZo7W93aTrdIdzy+SLBm+Z"
    "qiheR/d0WFgOKnzL+hNn0k2dlhPS0szi1vWOod0e4H594gayZHFYiee1wRgrgd4Mh0sLzlEyk0GG5MNPRQpk9rSJspTIgwd5yYfQ"
    "RnMy3QOlNoTjR+hKk5IFY3jraXn6VceT+E2IF7c87Xj53U8/qd0dz1ue8F2PqtlcHUlPfCl5ZJSPbGHRrewPYbnhnOr7aNlpmD4x"
    "GjbXiQmxTsTEqhrxGG/C9t9Rago9BWFqF1ivUvHEMv7buFrUk8cV55ioIYi28hk9YO+yGkVYVXUNcj0ZhgaV9UaPtTakV/WmgRLQ"
    "2njM1LS1lJ4etSaeXakjFglA7399Sgnv2Tzq9JSTFaS8b0CT3kUUu+kooXZzMuVutC8F6+r2uNSqImNTKRrLdxuPM7dQSYyrraFm"
    "hYle1u9GzlhPTWtbx1Ua726mT4kojuPeiWmQp36J8naId+K4WOJmgbL3S47YsocNV+a3RfKZ4kXrGn35ysdsKOE3k2NiFpBhYNB3"
    "B7u62ZqZywWmr5auGHJ98g5HWg53YhzpqGoCJxKBCV1+eZNtkRFYo6TODJbTIP1LhfM0rZFSZC8QME5cL4K/gC2wgLyWDgjayRiB"
    "Q1j+2nScxQKm6hE5CkvrxEOB1o83RYYQEWlOkI8d0Yc6y2TOWB9NHw1mWKlF8u0xuPQcpzjt7hnlLZZBo7BcF8iYV8lJlAibN9QQ"
    "UwdHk+TElUyoZr6BCbLu6CUmn4iAOrDkhkGcUOrbh8oT0zTBoP/IoORd8yhwCPuS8ArCN6MIU6HCHUaVYG/5+7XDsDAKiDT4K/jP"
    "0Qx+guhN+WAMR/HmtbSBLwZpxL7AlHNXPky596LskmwGE7dh/xIgmUj+6rN1uFxfWKkGQoh4JxoPw8JJbwcT+TIQ6tBVylUgbpOi"
    "FetbbC9a21+5s4aALfy9cGeGuPqjG8BabIdE8cY08oOeqmHqwkWGUmycQhqC9Eo4cYADIQZ0IZgF7mDU+IfXy0pwDTpspEps0bki"
    "pKSFzCxf2NvPP2LNhkNvS8s90VWqY2l2tDTXUU4yHb+Zzy0NEUX5aKkyhFoxHUH6OjvbWjok6CHxuycIgnxd9Sp+CKjGp1/HlZRd"
    "aVwbR2IWznCmwnMACDjxO7wbtveDeR5TWd1djz5MffRTUBzE8FLh5iTunHS7vnujU7Xpz6WTygywYjcQfwCrMsZ4lsTFJXppbbsk"
    "dgJrpwqTwm60Hq6d4WHh8phg1IcQHuAVPzkJj5al2daqYyFCTkkSJVAOEm1Eiq+IixEMnBB88UbCjneLiFijFqMyc4x+taihCCel"
    "zvkQvU4Xg+Q5mf/lCLvyOVbGi+6ywoP5ZviJB/PBxS0J5+AqChU0fS4NrIkLpTx8FCVnp/zk8CqKNtxZeiBawqVEHPfZK80nAvDi"
    "yIy+96NG4ciOYWz2OK6c0aF8A9QcGJZgL8TOneYeK1pwJNlIB8aHUNX1652jqW3DzNRkpiy5mSouGuWwIv1mhAyo09mLu2J9dBSN"
    "QRX4rQ929MQ6bJnzTZNgRx1kPdnbYWXHK5/1I1gY/5RjVa33IN1BnR6tmAdEQXzR3NVH5SmOrlYLg3YMIdXsinFM1oa1NWyUkdDO"
    "2iz/RYj0qsj6YC9TjrFYwktt2KOgQY1hMLSyvuU88zSwEohY3SFkoM2voaj8HCl7HIMftIcx4f0dyj2yLswHxwAawbztkQ8iKB6s"
    "9SCeo7eMyXg0aegfcyEpBuQQ3UdVMAPnzDsqeLy0jX4+ufCUXf1sv5uGvnrnN7S0ol5aw7jihtojt2ZFJOrgYWN0trY+DCPVTXgQ"
    "GR19wJejKqWoNJbHCJlBvsDKI6KAbor4E872QTDUGPs/WmiyBzhbXdUPE++yHUa1rcSYFvrBFvvRIvf+8i2JpWBzypcks5GmZYRc"
    "g6gv4+TCHF87Kw9vhhuLmBxHlj5SywX1QHJgIjieQKaNWSYFa5CWcVZQU2MvmE1Joa8DfArFSxopxFRWzrWXgmOKdkVJkrXOMY4q"
    "fwEegFEh0yRaiTWFINKklZBaWztEtK6OecbuU8iCatV6VUwLjgWWBngXxEkBeNNgUuU1wj/bEkyixVXOnCPxJHiURX2tIq88x7Or"
    "+1VLVJBAzn/BebrMhRAyXS6F+9JDUUCMWnLu/0SvKmBorIfHz09N41+3WqaKK7Nb2l30Xo5UD3BQ39X2UKsfZv9wjR8/RN7jB1gC"
    "qsQNJ5tShOG0se5kB49U9moVnjQDEFWWz4B0QE7QDOQn95DnMc3mzmcXrOuatz2hidPID1UWZx0e8AoB+4MwscWjh9hDkQ21fKSG"
    "HkwHIIj+fjmEv0sKnYfN4AQl0KFWx+tzxiQT40SeCKG5Bks1j6PdiigUtw4IqCWCcamGKjOSP3ZRbA3OjjbWQD8q6UHKdTHHaGze"
    "BYFVE7jr8pB10RnL87huuJih9qpWLR4ODyFwoNaEk3511XM4nOWf+HM89QwFgwUZNnFhY0vNn4rdR8OI87SmlbZo4bGD5CmeqEvt"
    "hY31OmmbVXIbT2zrCferLRhrAEohxci0HExAm6h84YOvJclLNcSSMRohbw9MwyQcZDKWHwbZQSlysm2npPmTdArY5VFJFHFd+E8o"
    "6tTl/e1dkF94SLXJWke46rwzBEivlLpgknVt2CP7RuTThi806g39zVcvXMM89pAaJSth6bNfbOL3rkrs9S6LMy9Qk7Zk2qRfbBos"
    "vvxQow/SUVwHQUG/NozbRDUxcR5xf7Db5kq5Z/iBxkos8VseK2ffmt59O3c0NI9PVG85yEfbN2yk+iFki8k5129hIPnqSLgwcaGt"
    "iOEUJo9QXwfXELyYpeKSMg0RIgR+zRQ6NZ0GG9Pc1+Ka6e6r2W6aIgBB4FKfkeOyLNpSewkRmmC3IGpxzENsk/ixLsdSSMAz7lh7"
    "tZ+beioI65qArQMqsyD+Fl/UMk5i53r3hM36RLlfLdZh8db1vFGacPZbPCD87WITetAUVSxOg6JZN4mV2VJVaMbHZbLU+AAE8I+k"
    "ygxaSBj9IcpYSwID8xDnIgNfEoFQHCZTZV1djkFTMMtUVX6FIcqqZmV84QJ/F4y5fs38GQp2JQPmWxb0IG7yaJSCyIrJ3Gid4i3m"
    "/FYsiE0l++YqCjiQ8RjxO+yzXSsi/TYAiFqdJzeBL2Y7kCXbNhpYHpOJJ4IwY5pEa1yNqmevjgcQa29CA0zbH5T7pmAhuJd505c0"
    "pU5fC6oZmQDmZNh0pteNs0PSW6J4B1Y4XUtz9qFB6vMbaZvdl0Ncj4YM9DxBkhcackHQODgasyeD0sYxoUrqSbnfbc7UwNgkc6q9"
    "ZjkqSG7UkmuDIONdKHWHRlZJgnsMIpBVDbw9WHlfr8drFII3mV5HrZlZMHCzSYnmgtAfeA60IRM0mXWYpCYK2tkKNmE/mGELMyrF"
    "jLeI9Cd4hE9VzVOq7twRmDrah7Os5f7w66kkLne0raDeGrd84pk5Bix9LqKBCIhNnxNDfZPTbfMkX0tHR2e8+Y14SPPs6misa4MS"
    "2nVUa3WuC5lUFgzvuMotheTYYbBTPOsEEpWZMyCPHBxUmcwFpUBzWQmhDhb1DR55hiQ+Ht4zm4f/3neZWEEAH2nnjm+E9F3dMeJR"
    "EdoqfF0CJLOgM8WG1nhQP04byPLW73eHMNBQ1kui2JZWTBXgQa+vw33D/Esf6XZay3qJ8WeMPqPpEyZJBJOJyCkPxoXeJTMxINQ9"
    "6Li33BShCkCVs0mBiV1+M4yraZoyrC7gutSXn2F6lYcAyQuwlENHTxzhtRiXDYDuM3RLKg6Fwcl0CGm4nQbrRjB+EkzfxM8gYUge"
    "bw23QYbioQAyypc/ZNoeyvTU5pRa1QkU4xgLkH0q57lozEOeWY9QjihTjtquwqUfFVipP5SDalZfpenEUUTBsznlxGocmPX/Nf/n"
    "Obj2/COpYV5x5yfOwtUDDWh4lAM3e4j9q6uIIaoc4hNRcHJ2gbBV1JWOdPaIXO670JQzmst3N+wUYF/A8WkKApCexWnyay5PMfSw"
    "PuWRCUh3pU0lkHDqXrmCw95thtlsLUi8WNO+JiW2MlnsbZWPiZ8rwQHYqCrjeQHMG34KVtWkz7jwq7P1MlNENpHQony+pO+wiZBc"
    "XkoI74KRVbqKGeW46ENZrOt3giwn+r9L62O+wf1TAxbQenKZaARvnNC5TO9p6o2ZavXRNOgPuApapt6lXLWu0eT9c5Twsb4bEmlO"
    "KQL5HTaBl+mmYY3ghUUz1LQflZ5RWH/uzjWjDX4NgvSg9MtsTd2zi+vpunFXpoTsfRygwBMLxr/WLJrhRpEGtI0GzSICqDYLoKyT"
    "paibkvgQITF2JEFRQN0rpHlErx0EyDrWyUqFBKbatKX+Tc4PpXNbRQdWRpifUaChjJLSUCPZlKA1pIVvqFJk4K/SkyfZg1wd/ZpR"
    "aj05Pcr6MeTQcBWRC4SdrcUvkrsk687kqWPPJlAvP0NBvXLOgiIooNVFXorrAwJXLkkTTiPk/2LvTXvrurIswb8iuD92RMGOISMy"
    "0GggKspdGd2RkYmIyEIDWQGBtuiw0pKolmQ7XY0CSFGc53mmSJEUKc7UwHn4L1l+j+Sn/gu91l77nHvue/dRlMOKTHQnIMgy+d4d"
    "zrDPHtZe6/CsoFgZ1Wdsi49jXzlDaLIZw8dR8FG3BF42fk8jx2kPNSIWJl6M01eD60EpLWjTrOrvwioo9cUM+NiX1pK0KbClw8JQ"
    "xbcw3apfpWLvZ2sINuidTrUiAGc2BFNEwfTO7EhiUNq7pHZ2fE4q9Hgcz1ruvEoNzsWbXbJhdY0SGWk0l+Ag1UVpCmfXOOO4iIU/"
    "mqt+1hRxkJr9DBqf1nqf1W0AatNPgkxAjRi/7lFCSq2+25i6vda2uSJXY9dOkzX2Vpmk/PIWtY0M7lw+XtP7k5d7bhRl8nCiBWhb"
    "/Wd36j91icHvY6tWul/ZRmWWFIpJkEav8MMgPwPKAsUKgjGH8n8XTBa3zXGrBP+wRug7HLWeP+tV+fJ8bCTKmyDGa18tvelWTwE3"
    "UVBfQlVOm0LekQfxgdxGnDbBaXHBpP2NEKqf8qDA1scCs3za84hkEfjG9l83KuR8O/tavnQscil8/OLkdQr+T3Ysfwk/33ShuIhN"
    "3YknxBME16PxnPK3wuubblH5uC8WOat2ae+KXXQKB0tWLHE+vAe6JUlG4KlYa7RMEZQ1kKhDti/KOdZooAE28NMvYt9MxbXI37T5"
    "0hhwx2Pm0FAg7nC2gb10IM6JKMLpsU5H23G/TmLD1abDfhM31vCKECHuiUJW29qcQoeQ51S6CKCziJjkO+bvs/44t++nYNcrT8Ac"
    "mo9PqsLVNJWD9RdOd186owcaJCVlsHql7xVcMox79McsYSPl7Ign5JH8psnhRoUGRAMc3lOcsDXRAe9oQLLJy+q0ei/6QmHy0pn7"
    "fkyDTV1KnhIMQgjOFkeT/ofJYWZvkCbeecyC29xjQYEthXLiXhr81KlnaAIt94FYcEEWQTOhV+L7GLhIUs+aMAHOMIXl+dYsdbEI"
    "qQKhWUzmYysU+nuSbcqw6PmRVi3n8szq+/ZwUUKGQLaXg6zILqA6TDEVZObLr+YL9yhvEUeBjx9wPGEB2+uwCSuIUcsFEQeAGAsE"
    "F9IJFkwXT4EXh1a8dqtEF2Vmju0TM/2yj5rBwPHv6mwAX79pkTOgmI0/7yYRGwotF8YTGGloTKeqTbJpZTLG2MEKP3bxKT8wM5Z2"
    "3EDBkZPR1iHy9JrrHvjNR9c1O1e/Ll/R34+QTVDSIi+Nl0Br1dkWvSF7Ui33y2GjeUcj0ewa0zyGHfPeEbzHmxaUVvM2jP6EQbvg"
    "UzLoIxlml453i8j3X5BPe2o/tOYaKf5sj8RyGX8Zcb4IccEdYDxurgCtdEBk5+leFSGQefliaRyAwyrMOIPpznVOj1BEzX1ioaEu"
    "JDtnkGPp05njlCpXJ3Rs9HPAjjDiSXLf1z/10pAybIw8tw3FSKXvT2vhK8Lwa+g/UokxiQGslCuP6OLw0B2C4S2RjRo25jkrIiZE"
    "x3NrbJ5/poEo74nDqPYMxlztu6VWI6HtY0a+1LNMczH7mBYdq/+gBUKTyBVwfR92CjmG5YYBkvfCjHXvYKoQGYUP5fCogcsPd/PQ"
    "5PSzIUyNXnrQqMrBjMngC+sQfOzUjtimeAiS4Q54Y32AiqaBgdgibXCUjGEdyLa9a/INduu2eln/lb0vzYE9s+m8ZG/nXZ0It8Zf"
    "oVZWoy5vVw8r5QuKDNZnfYDGsDil+zFfhIe3W2YKL5BKbLibJax6j3z4rCVRKZsEbpetXgqufiQNzUxjLF/DD9cSRixf6K/eILkL"
    "xmscb120bMuepCvPIAZccG4UYhI6NtNe7L6WZbfyf3t5YN82B/E0ECw9H19VaEYczty+Et76jFYxFsk6GNxavQHP1hm8Q2Gpzzsm"
    "Sj3b1t3ASrP1ro2jSUinKjYDvhtbnWgsguSxl7ORXtaaBpXGybSq5AllGDuOThuV8hOQG4XKmmb9Pvhnbt9JGy61XCqxDcmS4FuG"
    "nkjvEXn04Ju3uDafAbJfIZ551KvVVB6ZZRBmOw5bPjoRJQiX5jdvIfhNoqiJz7TQK6fOXcAnE5z6gVcWJ/ZqwTO8QN2q/4Czavvf"
    "0ZaFTW0aogpYHY1p/oW0pKzyciBEcZyEcETFHVZsLMNmjAkTNlcRknW6TCZZyzxK+p1ISiwU9nu7Xq6XI00y1/W8gf0KFTiIjuJj"
    "ljljXTLIlHYG7AUWpsRfcbN95MjBSIbO29mA1+jCEBL7icX7eBD/Rm5CbqAfObLSQz2m1UsOB7WZqbKgw1Mpe536SXud/AE+7bF1"
    "+W2flvYsjTC0d7lz7KwSofkubzQ1EjTCZis1gzoJbHfEmzQKeI5nIsZk7g1rPxA9F2V1YTN1lC6ni3B6BrKf2lxwrHM//LLuTuCC"
    "o6MQRLCl+x3TuKFhj2i+uT3zyyZFC3K5Pw8kDKbO3MFn5y2b4HOIvgV+RWDos940vWjUApHOJfxYu5f3sJZbOpAoC7+xTMv6fAXp"
    "HaN5G8SYg9RCQIwq/8FcXSwMmLndFyLY40BiZnG8bu2zjJFICMvVxUp5PuHRHb9HD0KhsJaMXIJUYjgxbfTGSkNjpZHn/IMyemyc"
    "nN7Os7WGKnhTTTiHGYa3Hj4JAYb6KJVA0w4hGYvtnDAWTs7dKfYMKf9iXXF0BxedK88eOTXIODOINWoLRAJAqYy4X2FT4q3Ldt/w"
    "VdwTQsYZpQrWd8uIzNbl4BGG9OLZqDeTFr68aRjHaNyQHtEXc+lQ89qy1+/nPJkjw+33zga+0gy7SYFhl4/Xi7Ehh4+kqeM5nAlU"
    "h0QBrUrQqJbRDG5GjQYs90jCfe2wYEgxAdbXBR3CYrmHZ+idSVZ1Me2dPkwmHL/SjvFZTA6rchuVxwVEs9YfDbuCPaZEp48JE4R7"
    "1ci8jEJcxTuIKx0k/Xi+PDGI2JEzuNABzw/nUDC5eE7yWdjemR1RstpNIcQoO5oEa/KIDnRKMh5ro8ILlLvntVouxw6k+JaKStiY"
    "8BkABrBZNzVnpj50W3XFGfnpKuPlRlolgBLQWBwvVtlhA2Kd0tMuDgFs+8RgejSHzNXxEZJiwsgwF4Y/uOpR3/nhulLm9GcsaRcJ"
    "NMQmoqvQkmOY53fLgwNKCBCdut9/7vKi3qUHoAfKYdj9ViXUzEoew5zel7HbidxUmy+NFx8YjlHi/hNRPAOPjNAeYQ1A2rxvjfNu"
    "9eOQd6aVPXiZILovV8cUudaI1jITE92dNJVub8lBg91G9Xp5kDGuzWbk5ORBBvdBJQ19KHr8ZDXoHEKUj5eJVEp6DRWExbwWA1F2"
    "R+xveD/68qBGCnAJDpCdToZJ1qvK11LXJJ9z29R0R17HrSHpd2BK3BxbLrXY9Pi7Z4rEjJO1XrG4lDDVig9WNSy8UAftiPzA0Yyi"
    "F5tLgnAdRJ5cfMjU7czFzkGzydMRj2hcvnOc0azZJG0fUCc7ihAQhreW/hVioHg4mSSW1Ic2F7Bj04MzWHQ9PV4pFhiL+8W87Fxk"
    "dv9oWhKMZQqtWkXok1WgmX5OAlaUV0UbrOCTZMQ4peXobB5YjyCzQNi7wewIWoGECrxAq3so2CQIe58dIVklBp4UfngAf3HbszZO"
    "a9QlLDjt4JZxYlsXjVCeIrzOfHhMzvhrWiJjw2Qgf8aSb0ylpEk8ey+uOBilxack/EySYYIUMT4gkRgNByNwJXiUPCrsoBRpF7dO"
    "D+U3ojNhTQ9n8ClzVSzy8c+/4XIyMtHzhZHLk365jmRAQJEcEihzTYjmnCQZx0woh6nnIuEEp5pZ76CVvnaYqvNeEbrBONrRb1El"
    "xBi6SxdF8OAQ0V6yxcBFgMdoggssLkL0cL67EMtafC7/oHbsHTvjJHyUuIY9ZCWMsXLsl824zXy7UcC6LWZwlGrffoY/DtdtfcVe"
    "RixcgRawRpe7yqYcE7cVtjwsFBJL/b0c2cHht6fEisKy4leLwVomG2ypnbDHTI1r0deSeUAJsMUueX03stQ4SS5+NCDNtwK4wvV/"
    "2lLZiaBOdbEDpBwAWVeCARoljUdG8Q5lbLX5L56QgEqPS0e/lXRmiuUk8RNvp0UaFM54B90zj9MWigRF+cKyx7USLS6NV2zp3u41"
    "5vhYtA5/UDmXGVmNe6i2e90jhoaGITFVmdOhVhjL+9VTdle7DtHEBqjUzrR8eZeQXVYoeF2e2YoVaXunK3vti5/dIUztr4VB0VzQ"
    "aWlmZ0vmlyKJp2y0Bb2cYmP3YbM9SpdyQKqwT+kURNICuu3XJbXSsF6OTPO0hxMKLVseJaAWAnhuwTws4+Sx9KUJzO3YJ+c819Gy"
    "7UQLzX1yWuEsMEB8fnSxbYFwoEbidu+ysjF8326DJsvNtVEwLEX8X4GgKgqyyH0ovWrBb5pS1QmRHQ/JAVyzbRxGjE6tmOcGuKLw"
    "dzgVlMC1SAJumZ4MtWwQZZ5PbqYQZ4MEz7mgaOe4RzZLov6K86ffc3RfnAnHqvA/lnTwczglyZjYJ0fOLmde1/S3PmloeJRgNvqp"
    "dUQDZG+XdFrBK+jtiiRsyixUdnGFDEVkAHFx3g4d/Ai3HZltDTUw7pZqWkooTlJoBp0SMD20M+YtHR+kiKy3etA1gvRelvZtrqRV"
    "zQSPLYO35YQrGxxigZw0LsYCyOrG4DB45TjwlssKAK1G41LrUgoYCTEL8wxGmyTHBJ7gFmraRBamvDAZfaHLMZaiiPu1NiGYk4ue"
    "DoSC0WVx3CQoLx9C5h0ppQ9iPUuQw3ezrjUPxOBHatalDIbGEVTn6SnPqcnBSH0sfRdpUUY7bdrb1MkXIbTuxrI2lViZlIneCsgz"
    "c0q3Wby4DFKDDyoRMqfuW6KgmjVLKDzjQWknHCB9zFCgnnk4EgtFAANwZDtPSjsdsQ6kH4rStryy6sKB9g+l9AAbEKpVpWB3Cq2k"
    "GG5/1Oue2to464VwZu3tVTVi6XH8FCxFoCtwP7xpmzGJkatmEJfjGbPuJ+o0VxuP2NaMiXSVBaEhxH9bFYlNGxQlRBgvI/obnbZ6"
    "Qe6eflQsnagqqsvz7dD/+/Kstr1jW74hTUU1ZtcyI9gmSMoDHbMOZelvygpZHU34Yw5hEwiNC5trvANje0fZK1yH73zkknR6xtCk"
    "L3k7Anhyfa2E9rsmxYoIc2qaPjAGZUku9IqGQVZ2R48ZrxKizalB5iX1SPb8XOooviPVe9IDdjXu7gVmI1B8tkYrZclJ4Tw1CjPm"
    "uQmsZ5vfUJNeZK/1wkFMiuvoPp9fP381mi1qPmUkAaLSdL/7FFd7XXzRAo/2ZjoAeC5YCqfcsSWkV0+ARrfqoflUoxRc20mzmxdV"
    "P26Gx8pyfhpzBfLZioTzhKcJVdJCz6zWNX0SDSisCeH8YCIAXUYg9P0CYRyIVQsKE3ENeVB4yAo647FOkv52MEgkgFUMhC0L1qD6"
    "tvm/kN3sfEOizs6d8oynxxREyyOPdgSf116nTQ0oOtuP64ypJ1ZMQsmgpWbSI7u/Jy6HDmMRBcrgqqOo4/Yggk9jtZvXgjGDCIkp"
    "3AGBrf0INxC4HbhkuhMJnXINdRFpx6gHjDUD42rbK72cdLxefNzobhCrCSBd+yZpOaa3HfOdcz2ivAoDSWwWMsA1xVCJrTJN01wQ"
    "gXpYzZPMluHktRCZX0Qrx4mRyQSpZofVn4T/U+2E/Dm7ajpwplqQl0yNnq/NJUlAMdYzQttuT/yeCnIKparkbaX0iICqUpRIPRU9"
    "7d8eD6Qsefny/EAnLhcHoHTaRIccQOYnfVxgCKP7Qak/y36mBfTmdmWuwZ0cPe9X9UmOo3dJwsTnG4NxiI1CCE3Odg5MitkDIoqg"
    "YkHq2riLmsRdRGg2qovNK6BVQOnZym3cQ6BE4gtCCq5J5xRKq8/1pCn+3X7gYogw8MoDmJqs6RVFXLxWDVUVPaGQ8IpFjIuRpbT6"
    "kjEoGaPgkz4Pij3h5YIz1kAQSZ9w5ZT4xfnh5YkYFp3EGr3jgpUKT8yd+mwiaLNFJqef/fzGv7QO3vj5T25gssHAZCD9kfAGzkan"
    "pCoSAQA1IR6aaYzqCinVMZhuyt1N5YlNzI/gbrx5Ml0V0xu1v9dtnfVUr4f8cNIyza+IWDTQMPf92xvddxm5d5TuhcEGjV/9rZrm"
    "HUp7bJo1mpLEwoePRJItbRipHX1rh0HezUrYvGIc2WHG1yWV2Lw1OyklFxgX+T4LjdDMEfERZsakmFZL82tAedTMLyc8YbHhLAEA"
    "7c1Yb28HG0hswJMR5uAAKMKMTxPrdIujJri74jS7qGxBzKyNlrz6rCl8GK45nI1C7YEyqi1AJSP0Tz81ffhu9bfEtWkNAzhd0+YX"
    "P8IsxahfXZ1tvzgb5gcKSGZwqpO0pv7rhGjmSizcNfTeHRZT3M5oNfigB81ij1P15cMvdY1AzhFhFqpPGWtCbPBmRA4aAmPpJJYC"
    "mNu+pX9pHLY/M0509RLHFkYs0PnHAnkM2rn9qJpW3RymB1Xa5mJskUpXHbvceCjvGWINhU36Axbrip2FuWwqudRIqaRELg46LQpb"
    "3RPP872cN6+pmRrmNT65dxIT5x+KhdYgB8AqsSoic0SZYvf0Ytr4RKyelhpWdEexsIMc6ugA6464Tveq3rbC6fYo/FYdLWzWifHw"
    "yyjnASQYhsaqdA76wv9acS7auIuWs4uDDd4RhmrGUrBjs5qzQNBkhnGIQo6g9UsEEQxE3R5rowBYiA+ACS8L0TUqrDDbDklCn4kK"
    "3AcQH0ItFHH3YT98UP22tlfty2RoJw/Ujtr2zl89dW+rtz9TzUCfBeQT+nZVLKKpRj0NbteZtZqPHVlp+sg7+joUjLMAb2TeMHAo"
    "zHPMLIGCTe69iYrZLd92vsbBY/vD2pZxcBxkQbFVSBEh5hRMEPAZtbw8LkI3ZmdwILPKYnd5S4hlw5LEWGTBz5JnHatR+4UUXfYw"
    "/NtcyIq0u/826bmUdpGReBxEXxzdZjwut3dCFj4mCBFJwlhCqtqF7MEfgPU0dJx63IIZSR+EWayh3GCk6CxhCfFHFoqlpIBlBuFB"
    "UuqwHv/CJZNwAFw7V4dx94MF1D9jhrls6aGYILTUWk6ZarKTPFd/88VrFWNJ6DH4MDpfZxWCuzO3BwPq+VGEERDCskwrA6vZNdYH"
    "nkw6m8JcKyHEQPllRWALU2hycY4jUvn2GKiQLhS6TT+qkZpqLWz6A7ju26NxC1yUvGXRzbI7XkAFC+cBcWqXq1j7uwSKC148unF+"
    "MgACDt3P2YUM58nfDhAy5dkCLAZIAI2adnf3oTCa6n41zgdqe6MoBa9teRAuVdq8TY07irOW1hgVnTc/z3rTq6fuQf2n9bfvP8r1"
    "9Nl4YSmyO/wMLIpHpiLeHXwIjDG1NvsVP4F/hz+ZorbI5fwR8AcUpQv6vN5O3gsxPiLqja9FmpakzCIzaY9tSbROvbocM11EKGD1"
    "9Mvd1Q8tLFqiGiDGChAFfP2JLWubH0QiGGTtkZMhxhmHY4gunRiZKAELlg9mmK0z0sFS12mkxzdm325TtBuN5WTmJsBNsfcUXUfn"
    "vS8wfGpF6LJzztC3Gib1opR3UVgYQyMp/rj66tWmJIx5Sq5ed48YwWsIbyTpFMMryVa6gwajBvs4O4PEQGCOXkVyEH+cNLR7vXaC"
    "JXuo4IgkG4rm2zpJhLmknbNiOL0gg9Ni+kvPeFojce3YyaRdEXx/t1U/Fj9FLc4fqminNHnecA1/s8Oc/c3mhBwEP+N0mjReIJ4x"
    "riNL3Gw8j+TxGZFJBbmNxN9yTOaR0SUj1aGN3egIQnfqOwK50+hj0WN6RwfZvDoqmYKQYuFQPT8SOlKdRzjRL+fPcLRL1Q3HUnLh"
    "5r7I6JFt90Wl3skOuTCuWgFO0igHnblPX9SbDFfalhNo1XPMJST0cZcCPc4ICV1Jbw3jV8XvE4S0IquOCjyHthEARLQWT+IW7fQl"
    "tU3Cyp1wEiUcPvF+NHVNPcmkqp0PP5OghAaXiZy+tZSSpkq3KKR8vzb2ye+B+sGH8rorlS3IhyME48/MA5rsR7NQLshVu3yKwWMM"
    "xFwsfk1mKRMqyc0Aq2hBRyAs9Jib5tIM6lTlzTfKhWFx4TzK/EbYgPVnfI6WZyml1RUDyQGoWjhkCqJY2AsTNyKfFBRCiD0G3wWE"
    "UBJq0AdxvEDZh+eAQ1hqPwrrwZ6WPLb+tNjFQSSi4mpXP+St+jt1+QdEPMBFRVBWKlpu1bqVHPC6WsSgaqFKRYz9yV09Xrkwfta4"
    "rG0CBL7hNt8ciyu2ipan4Oktzrp5r+7u97FgP/myxloFPTYsd86k0kjiZASdwcsmzufBa6m5cmn0bTgLl6lzgSSPzUdIySBJYLA3"
    "T5k+b3clF8sKMze0NhE0ZR7rfx1eYoILEg+UPEjULMkAZ+yh2yDiXccMy3BRe2BmPhAq+JNPryjeMwRYV8akX72bnCkMuStLDUTh"
    "+xxFB4N4vCLlrfsjh42GQV6azC/vploeYLGb9DKMn3v7vHkxVfkhA9jYUTpgqvHhh5dLOwmY66Kdawt/+4tvRzoXwkgtpeBD3d8c"
    "9YTim4Yl9Vnd3Vw6VwpGFXIkz9sRT0rcl1eqoKTiKLycd/EI7Okxam5hkXMpB7kDCapHTkY440FQMUng8gvgXAbZAkiS8W+TThXp"
    "ombdkHJrpq/lH+Mt7WNV0oxeXNZeaiEVZhWnUOW7P5Ax+LN3UlQpuRY0xsf4ZCQdWo2HlSsrl7qj9XGE9m+opd3kukyBtvlVGifG"
    "9WCrWP5MTPZkl81UQILbIm8VJ/Tj9ZA2CgrquiOwNhV66R/82xahYGHSs3NXIAkqknuxId2k6Y/ajSDUc7SVXzXZdqPVXFK2NPeK"
    "aLBiggiy5RRSZLyX1cGd4MLa+Ci/fvCK8Q+8bbSXR44Li0SV497fJ3v3aaMLznavGrxw1SzPomshCBKg3GooxMf6c80E5xaCr1GP"
    "YPga04gbw3OOoZ7WfDnRb8gIvqJUy0td43grHr/9a+fU+XGVAcWaEU9A7R9npMlobNS12LRVM+MLQMabvZguf2uB+fsp0AZa8erV"
    "UimJ/Q6rpVpNu1PrOp/Yf9N1fjTOtMVxK5EjPWgqbQY1bsASIfvUsmERaWMscKDpRWcF8/BZEl4oMFK7gQQLNVW0fhp9uuTBWRFz"
    "YJlJhAKZguhicdJKL5NoHhUXtvDqNZfLdvPleEuqNVCwVi6nGysY/qFDUGqTZvceT+KgPRBk6K/gHqnQGrB7TT5Ob1dxr9L2JIoc"
    "MbFORizT+IDgPPqdbYrE7ehgyKl97JlIanytBZnw0L/HZZmy1BdSab/LWqzm3y4ip2D+s0W1lfPts4KpTfU00GcoxYwqrQxxHEfU"
    "Df2x6fXS/IAlpqyrafvMoBZHTlc0/8ZItodL+ydg4TWofCs6uPiT7dOorVVQrEImlhQdW6VnzXAVwgMDWfuKWPeLGR6kklhgBRFu"
    "orUDJeqFXnWnrnFWiQdri8U6dN1xboIa0rp7alEgFy0RMaC/x9XxkKCS6tWBbkcEwu9urPLfQ4WpZePGhz//xUcfVhVjiixAgYhg"
    "xZ6t3KR7L8u97VhWmbgRGtK2FOop7UYvvc+EPHvm2bpjmOD0BI4iBYigCUE5fkEkM7zww2V1LPE4tLnDPJJbBaiYN9ue8Gonx/AV"
    "Vg6HIvBulC4B71n7HnHJkacl3RA6EVGXRTpRhhtqSfjVjY8/+knNM26uDelLNl/PjyFKCZZ+6pTQuDebLtew+QZ/IjFc+eUBAYYd"
    "S0QwhII14nVoGKGbJPaGOqc0tTxA+2eJRzLXe2nnuov3YWCOen+m7d5nDxruPXpP65cL96+qTByqSWA73zhFbJ9JbDEfiUS8yQaA"
    "o8pYOE8R+tPhXlllKeXZmkRXS9uHpk7eU+5jp7cbrPZB9oAicj3cj9pK1YPsRxDoqDbG0cuedTdWHGV+MA6MR+04Mfaa59RD6tX5"
    "bvP82lL9uXcwShr29zm1gEFDFvc9TuzPqkKJosEtsEhgFYvmKLE/j/2bABnsUPwMG/cGZ/M1eFieBq/2YqvpvOMF9fuOD1RG4kdE"
    "1oz8WECkXHsmNErvcx7qHoBJ7T1usB9VnQwCp2g0VbvyRc4R1VjGAhsPZwxm3wLZ90fU3abyIjqfy+PGXOliiUygOfNbi2lxdpKK"
    "X8U4VhZOyU+B+g83cO/K1XGOohUeW2etBcY8zLOeXkKa7GKShnSgirjeDGv83+cM37oNH/T2p4/yGbzgWpuvt7eCQ5dgrzSVx6N4"
    "6jRWIL2QDv2Dw+XS017JLiKCAJCCzQhWM+AsnLwQZyPOTVQjufBf0uRFHmpLVuxTmLk8fCalhXBOhyPe0iFCKCFzFjxzaz5q/PV/"
    "+eGHf8UJ2ENyuNz14nxqU+dcEcdQj9FTr68zNLJwVTSC9Q/u3n508yE6Hj4vLCnnPpCwXO1Pl+YWL5YflzGJBylRTfhCfd2V18Ov"
    "kxI1MhvAZG0sKOAXOeqXn7zPlZB7r5SN0+afnJedKxprV5etGL2wkgqHNvLGcC3wWJxeU57T8djw6ka6Zf7opkFZ6eS553Ft95AO"
    "boWQzJDJD/MOTxAVXULfQKEIxuPx3vLGItMgNvMeSMBTai2vzBuWuVHf01vR2gCX+PKMHTC2wql92frGeANRq0LT7M5F07DQ1SY+"
    "h91Z2LDV3ZHeBuloFJntve/ev2NKIx98X/eN9Ei5dZoWfdPVwmerQjd7ruykF10teVwzKws41Uy+RQ/m/ijyNH3jir1RI8GvjPUw"
    "VhzzE57lulBOwZLbBGvEAfGI0dZNPqYrYqNki3PYZdqCSYlZm2ievu9lju321kVeuKeTdV74+1AiR0P51Kkt9UY1/3AZW8+72KRp"
    "I82bzAgS8VtEJyPdgWD9z13kpMMhgJFPybtYyg1YNdIMYAOubfnam5mXi/KdV/V3uFHFMjbj+K+7iKtn89/yOn5Y9+jmp3V37tR0"
    "y+he/ThZj8bxnolJGGk7wsWMesDo3x3tFDzVcgfbuIQ6uXjseiaYRnk7eHGkadkVbqT2EeGIE9i0d+hfgay8bxxst95VhH+bUJ8q"
    "FLDycaGzRsQqnfkBpOUyqGtEnqJlF6k+XZCVhNWkoMXu0ZNeFhXyzaFSGFClVEgJQ8qJv0YEXAy8jAnILkd0qnHPbBMF9JoVE4C3"
    "XAvWyKL88VA4NvUwYuoGkBBa4zIAY6N9KyuQAJGvkcJ7Az+UrSelwBefIKnuH9h7CZiRSa2OpMwTYUZt1YbwwdqapfAdO2qCAuBj"
    "jWRxjV8K6t6RIxzsaaN075DVKGRt8Dod4bAqyYEWT9Xtnvl0Cpqm8103Uqkhloxa893CX6Hscjk5XcH15QejxQ9pakbwQdy1GAwr"
    "5N+9TyK7WZWFkEzM2yxEtTFI+tZ2WbtNnikmN7D77jR88sk3V2qIhj16lYxoxWfy5kHrRFMLE6NaaNj9uv9VRSnbM24LfvxRAvP2"
    "vuFOeeKMoFpWyJJ++ExVFS4v26AYmbBB8zOjawOFLctBCwEip2BFRA3uLMBP+6GcwrLy5hgtcFTECHwGxsE1qL/ZazW26hl37l51"
    "f7mSoKpCO/jSZFhJPBJLXUA0jaOG7o+qDSHm0rjWRbvkvXCLo6GLfRthGrYsoJbsjts6UKmJC9a+jpXNJWxtJ4zRbVBIyNZFNV//"
    "oW1EIlcTNsCotGKJoKy03OwNJL3d6FOLzyfPN+tT7WuPOyklz7IxV6e2qNLFxlA9eox2rdjL+0B1rupWVSc9GiTsO+cTR4hsa3MK"
    "3qqvA6grUgr+6jc//NGPPvwZJyeMo8mlr2uhqFFN09kJpFeTkKyXw43lLYiM4y07XGKxAyiXDgyQNaJw0CiEXRns5eA2MDj7XTVN"
    "VpwssgBlzDdVM5Kuj2hLmQ6ABGVjY6QCE0ZBM60GFbe3FrRX4PpLx4fk/21CC9RhzmBQ0ycBFZsohgH0cSbTVepdQuPut6czlN5F"
    "U45TdLOA0DhY0bCH8jkAVRnxcEu7+IQc/G+kVGyUed6E7yrTRBhyXK1oMraNyIPQcH1xIBJ5i4phCSRAjWSYC+mMKFFStvPAooHk"
    "rMaOpzJIRIMZ72ZEQpGBvXkDvKgQRxCRDKYLf+dGs4ZhNfP3NsuafuhdTGuF+tKVlvUnP0kCXPWdGYtPNqJhpF12WeQpVreiKUxG"
    "1cVXLfgP+kBc64Pd+p5Qm/n2OTI9LR1LsQkSX7EZwCe6qzd25Z43bZw3ralTKoE0MbUPnex+smUh/AFoLmnkIfx/M/PR3CInYkXR"
    "KDuBwcg20aLWQenNU3s8c+HFmMm1ftGpKUFRaWDt37xLe/KlLnkjVWpRnizNfyRfWdp84Z1b0C/UZgbDlo0Pate1hMNRREC54vaD"
    "hwkwKXzH1zG6YWb6IkrIG0EN/OJ6fAPWgdS59O3ZZgomMg5l7lCDKsdH0kfcdXuz7fQsaiPC3JuolGiDtDJyTTU4moJMF0E8obMu"
    "73Y8yDr8NP46YaLmVOipfpd9watesS2icljYGT9L8sF2/kp7SCfv+dFrjJVODG3yUncLIePdvYJ5439xLeeQMKUWiu5ScGg+PXkZ"
    "fwSmm3D46hhzDJf4XbJOi7/9ww8//Osff0SrmD6C5OoAFkUiAOnJpq3a5xa7xwClacXR8uIa51YivFbpDpDVV3UZ65rxejEO6+mu"
    "FPISV2PRrkh9JJZ61B0IvFD+S5Wn+F3j7c/nRGucXLCt9eHo0nHEO4SbqwOEK5H6kO1ClInqRE4FOs88/AuFD7x7+GD8WfVPAqth"
    "vAr74xJOA9ezTqxR5fFzviJcm9tE+KtCwzO+39+PRDpGBO12jK0UM+ndCXWxlSXxDGkXxmBMUprqDI4GVl1BKr7ZPuoyiN5ywAf4"
    "MaFzEyR1Fq+JLrJi3uyFPHQfTkN34y1IbBQw8eXGJb5yU8ylU24OdFPo5TsydqLEbvqKC30nsXmkBoAmNZGx/PXvC6FiIcT5kNcU"
    "29vBUqS1oPvbQuiO6yJYAz8bWtpjlkKLwnUQo6IzKiyg6RjfdeSmLaLYjPq2JROZNUSg/v0un0SvqWY0/ODtwfCDd3fYZKCu67H9"
    "NMmLxZdEg4z7YYcVUltxnFz1M/Raxa+yAaXq23nD2r/F6j86+EBRkaR9ajQ1PrhrRIPqDBhOv8DDRVexKxqnAz6CTDAytRdbrdat"
    "p25BdbWNhDaiaTZPqcXF6Ue0cuAeDR9UdKwqJYNWw3Lf6+tlX9KMiuSgkbUkldSSW7l8iMR0omxgVweZ/OKSBHMt1nrwZ9Ol49bn"
    "HRaFf+OKVRFvFBbGX1e68nC94zaOBzKNjmUF6NeZk+udvUcDFRvH1kP4u8tB/TAmI8ZpQVhNszSb4TtyT41sJ+YrbEkFUEluLQqR"
    "GsfddgAP49TuMXzotqM2UVU7Bhf7ntnU3vh5D4yf7MfymtC+oPGX/JRgv1mPu6ZGCQ40KyD0HFtWF2S5E6o2DDpF+s4Y4NjQn+1r"
    "MguxBwZPvdXnKRdz28jkkHfbqjbNFgGfFS+bLgl099YXBNQKXzL+EiSdOleu+J72QefKOzrDdpVrL66//sWHH6ZECzOwzwG0EE5y"
    "op07Gpl2Mzit6YJ2M95HruOkzxIrHT4HCp4gYfniMONiB9uAkIgm8S73tclmbeex/41zLxCXJaky5YqQkbb8e2yUuZw/YInJUrec"
    "b8uR/j9kHZktj56Y/CgaiTfd4ACz0bMX1u6zCcWDpdG2Ut+GzsPCfKwrfoG3mcHUpPdBoy7WphSfgWwGLycWo2GxTHNsH1BHWmgb"
    "kOESTwjNJnCCoXkg66jUEauQS+ba4zCo1SbRs4jF2SshFmkrf4T3GxoM/zptB5yLg4UUIggdjJ8Ns6I0qaFIl1A701clzURrjA8k"
    "0sDx3AhPaEYFJls0C9ncPl4PLomH75ZPiU6Ev8fW64Q+x1aEOsfyQYCt3yu7fnUOpW25UfIBV+30Z0nPHqfzNYCZx72mUBkdhMot"
    "bkAfbTMPfRFatU5AKRyLKULO7jQ8rH+3ODUm1N8HaunHVZbKmG4qNlMAByZmIZJ0evocFzZdz2/P0DS9R6nS2hhLYWbTq+kiOVSp"
    "q/zJOpgPeDkFQvYZOYCitCq3v2Id5832FWrThYDOUHF8Kwjl7WWL99pRU133yKeIzqaBJSG56uYkViekQAN4Vj8C9OL1kjRJCY/d"
    "pwIfwEohFxt/YE3+r72GOL3iB0ghwvzgrDy4cT7ah3xniKJDbCID6WeQcbsqU+K4F5i5k95U/tNTvgaLZyGUPbGvkXwncg2Is7Gh"
    "wJHf7sd8YOu+AlMaHb1rOHdFtXPJxIhrBAk9kWa+07pSLevPW1hZ4PB+llVhdqu4ihLTWQni68t7CYz0Tt3d+zGQNmz1gXJOSm9Z"
    "8itLR/GKaMiRI4ekGKDqQX6q/HJIOUdgDSW0paqr8sVcAoMjNSfjqsctetjk8ODPbt6VrPT3+xZ5YY14ogktzSKMUeaEEtgEvXNL"
    "zDJ/uq4SRLyW+yCA4iihKIqocI2/4Kaw1qvvsC88jfsdd8UdaKZXCGDiLMDLJ8s51cCUikfkEo0pU+Q6TeDc+3BIMtx5QI6YrmUq"
    "wQ2BBJmICvoogDmBHFIql90tzJXsnYa+MrSYqfKaEa9JVVkZmqYEA+oPJ9UVe2SO8slZqfcZM76nyw44RRvgwkpkBOPRCyWMwU3L"
    "UDTTqbZWRwn/OEF6M5R7rMs8yHAL7fo/om5MBQJKF3LKsACM/aAKoKQnpu6umNR3HnutGeTmJsbqVXK2omzDO4gOsGlwLBI+E9TI"
    "EoGajsxjoFbkcnLrzxq+AVl47qOs4xjN8gL9J9OeeqDfYUxYqxfwZRL8nq/OWzHoG6mC+fwCcbRM9fCF9aoyibHDrpLLJ737Ybfu"
    "jqZ/PaVvkgjGpZFFgz2OLTKwRkoPlTvS6fWY1LLhhbejokCoqZkeLiskcVEJN5JolgPZHXSWof0cSgRYp66+p5O2p5OlaBTRzUDF"
    "eQLXN2dr2PhlDp+Gb8d85Lf7z5iJnEXS/rQ8vxu7uz0pahnR/Ev8MRWW8aVN42X68IxbgqY7bXjYQ84KjhxS0gz9feDItIxyXnKj"
    "W4i43jJII/jtTLSM6MPyAZUC1PMpp59rtI8Jh/QnoqkNeQtQrnsJfZVdpdwdwGdJ48L0I5RTJLHf0AxauUm3Ru8HRAUvuH3A1oDc"
    "xkLLt8ezpglxpo5AZ91nMZOPpl5U71e1+mNVX/XBuNuYqdl0wV+xtyNqxka6WRMX10kEQJ3PrnuOO4DZkkxEp2ZcWo6RO8fNdCIw"
    "61TGJ+vO3R8+70sav3C1v+l2cdw5Oi30ccdGLtns41kKr1ruim8xxlwCf4gW36PXOk0ZqRpnu3ocg15J7a5JsmgfXyy3q/QLQqRY"
    "1VezeEiw2AunRj8aZw5TGHTNvP+wb8wa/Jb186DKkSlamG1N7x4p6nymDkeu3HUBlaJlxY0dFhHwc3z541nqWFl+3euWy1sacH5m"
    "+/X3t/3+ry/roPuSz1KaxFOXXlQw5Nx1sw0Z1mVO/4HsC8fU+TES5PaYtffEjo0dj1jJ3cf+lBvWO+FnlkFA2DIZ2blhOg8AdVT+"
    "w8SJQL40x8YOQGbBngAqfSR5YcLWxrGzaZdBJbJPolzH0ATmd9FRAmzFMuUSqXPFwpbOQsF+lRJ9Op68B2C51kOq8mvaWf113e08"
    "s5w9vcCcfC7oMtgJkp1TxjfWpU5NCGNzKx3tghWQu+goprUF69U6hKGRtlTIcPIq5lnScrfN4UKiuyrNz8YcVPH5CSsC9MPjFfYN"
    "PZ1OuHmXjFd7jq1KYj63LGAQpZg7lmtjTHdWiOl4URpqki+jtH/W9HSQI2l8Ok0HnAUwlNcba/qlXeiH6tCEuTOd2lvTCAhehgtm"
    "tKPUpljZfhulsyRcj2wVFk0iQ4rqlqBKqTwAFq0k4EQ5yjznzquaWgt0lG8xWskId8eNh3Cg3LSlA1kGp5Zld6VX92/Nb+zG0J9E"
    "2FIswUUU4QepQUk3bGTbj9UCZwYF03uwpt+H4Wj4DGX8Lx/liX6t5ZpkLGrTr2k44vEVTWHFK5gPbhyZMdOAjU5jsTgNkJG8ptga"
    "LVEk/c1TebZoB+Ph8Anxjer+l89InGz5zTnp3Wn7fnXz/oPb9xwrXzs7Gac9n6CMwhVaNfIwnA01iP9hCVaSESY6XwXXLdwBwBpR"
    "0hssnqAAX90/X11QAseeG40NtxtuVUxKbu6NBtnGASz2MGALjWj/Fs22z3EgoimWl93czSYUmBSrJjWa40+f817Do/qHoND+J3AI"
    "3Ku7g389qq+7e+PbI/RAbIlPBp8y8ArOgvGn3x733Pifk1wZh55ERLIGGYPO9US7xF6GHQRehvE3Mvt+6Ah45PRaplPCfLxJXamr"
    "A6Ia4LQqd88KtkjRDmnyNm98ewDup14j0+qOWqW+e9W1bm5y+XWbad+2xkx575KLMIR/ZBh9zzC0nPJAMPZkmqGDMzoBPa1aOE6t"
    "ik1gQuixni8pUGgtpGICVr/k84IdD/y4HW1WSHsJNxHMXSpiUdYWp4xy3mTjnSc+M4MCCFJ/vAXpMonDY0vBYrMUZkNBulY0/0cY"
    "pQlz+RCLFQrtCVxZkIJBZD39tNS1WDpbc+waIABphUDNrykMMcIhzEM3oiprFqAY4lQfK5JgM0W4nStFODVj26G+GuV23G1G4Umq"
    "NnYx1gpDJ4UI/ktDq/4VrAb7MH6SGw85sudrXWKScklPjF6KlwvPHx+VZ4E9ag710d1YrELESR+k/k4kIA9n8fEsk7IGSBH3JKhF"
    "Lhdmdc+LJ6Pu2tjMs/dkjfOPrYaACK9gkzQFfyvkqjwdIKpUCZlxajbG4vOGAxI3wdSRqwHoUVhMyNV09brUcuco076do9J7U6eO"
    "iX+uM440MFHcSrb9rDtaGkHVU5reuvik/fLuJ6A6u1OXelbaolBjIo9W966JdRlt+24TRTraW1NarYbP6rIoBrtfy1k9ReC5IvDd"
    "0hSRKVJbamwrZu9EeVhR7hIKM82LSydb3KnRHU67Thir2mZG5MJNCUcL5MPPnmJ8kwdG39bn9Q//tR/5j7nU61e3H9426F52xBgD"
    "mjEuTpHQOUUIJgaUr4nUHUhAUMI4WyOJj23JclcbySAKsgrGUKe4C7FbEHj8QTIyxUeTDWzqbnTygOtfR3QQ02O2282sLj6VxLGX"
    "LfrXpaiQVanJU2VkU5wfo3BhtLp8IrIMyiL3rXraGye8BYLEiyZsqI7eQqTTdRzdTalI6iTibyFIZLrpYknllm1c1RXEofdM3Rfx"
    "wcEMSDZ6HXGD9CjIxLqwm0Frqw0MrodHkP5GWGTm7WQtkZ9hZMF8czsD8C7yVWYGIcd0+XINV7AC4mvCIxZf59STdYaSLRobsW/X"
    "WOoPpTvthF2Lr4OYxSqPyyc5eksIE4EwkaXuLVY0jydF+wcG2Tgd6RaKV8UjafCYK4QSrz3LW14Q9MC3Uri1sTraYcdSPp+miSxR"
    "4WB1ss5wR21UTl1Hl8AP3+6TpRmgFqV8OUQbz/lg/f163fKrefxJQNe756+Xy719KtbmOg5aXjHosbm0TqAts2uHiVwZXuqOCFVz"
    "NZFPHtXd+SI2pG0b+aSpQMXScJbzRb/M0mTio6j70D2KnjYihkLopLlhFAtmEjBSqpFqs1vggXOqHZATlUTiqQ9hW/ssKntK68w3"
    "Wee4prS8l0l/FuiVXWEA1ABctP11CuR4Kv3lxNR4xN4pknmBCQcbrrdPoXje/9F8m4AzrsdpMEptUQtz6YIydXYtT1QZqUEj3Wp0"
    "TtA1/XiF1KITHPPSAI0NONYREVDhiaL2lnZcxO6cRsKNn5fSsXGL4Vf/0jgOoPm/oPMm4LcLdjesKnUoQqvOZQvwHZv0OU/6Ehmc"
    "JMcmXYq4KHkJdJyJVg4pF3hJALf3bmewlIFZS3J2ehRamJkzTIiUF7xwYKdJ1YZMQ1hIIRgxkaVlSN7OPaUxkupzLG9fb3XYSV8j"
    "bnmWyyobf9oEbdPJoFGAo1d09PzJ86zXQkuhe8D3MaLwgMDM/HcTVZw53xwud4yXe5DD6XepXxDkth/kJMu7pXqgHt7yyAQ4fMQ5"
    "G1j7m1W60ybUmkq6bpwXHoYyYU9K1xkkE4zbnXfaGuYmBlAQEIG+rfP2nYJFXhqYcpfQWBbjHYBGgru8dVzab6fiJx5ipw2VTbty"
    "ek9B+0ARYeWdJr2XbgtL4QbF0FGONDp6Iv5g7x6cmBRFMvfC3oCix6hJgNXOPUrO7e3iZU+Db4NsGr7mWZ5OXK6uZLYdFwNQnMjZ"
    "OMwtexBP0NDyJjY0ZWMxzkVl0ljyrWLaxbyPQqCO8aKGY1q1LrONLctxPkPXSQ8ONuGXSR+OhxEV/Mhzyd/JKxOFOavPNgG4WmQb"
    "0qDKSeC52HWCbxW2IIaTruH2nZufNNQ9qnCYUdBx0fpwVPpQUZ7UUHKkhgDtLttkicFL40sc+yYcwCeODMYgSpYOhnGkp2cGIhFc"
    "A3pdydLTpJDeEghxvn529TG2vVDdS/jUw+6I8FbjYfxejv26+tXvP2j4p/pPcy+OuVOlwmo/hK0irU4W/zz17m2DGFVme7KhTCTt"
    "38XSJQc11CwM+RbVpkAZTDTmS0H3yNzHxNehg/asAQ5/6x/XN4G38+wMSbrEcpsJ1BgD099UftOiHXn+crC8cSQoLqK/i4m1qCzp"
    "AT5wicwKhryDO3+7rz3t+PjFRWsGIEy+IWuHdcEWQ3ipR6NabeSet/PYRITcI4j057ktySPKQEYiXci8l3HLOgyfH7Vi7+CPr1A7"
    "jLFftCQLt5WAgldvPRy8iRzmY0tLQPMAzvrQqiGocxZxaFX6NjSHYy8kfYktctFoywQs/XgwqTuwG2M9pnqLTnU0exuVlS/grpUq"
    "T7DCvX0I3aoI38dXqJMNBeNQrHP5YfSPWAyDTtwIxYtpJk5iIzljKNyB3DEALBvPIzK3vAP9yangrSXr+usGyCBd24HTYxcT91uG"
    "JsnnGVeGpz4sraQiLjt3MSwh6vfq/x6VXJUWBaSR0N69gWztljpfXb44VS03n4uTsXaMCXz8jikSvYKg7VmXrKU685kb36GHlXUc"
    "p3KsQOMSAW+nHVtm0biZTG9Ka96+RguMBptpysfnz2TlEangNkDGjbYBA2i0ZZLPFZ6fHhNBCENcywQkC+Tz23/6PHbP2Vbd3yS2"
    "6clkjE55zNEtjyGyi6xlulljm5ng6tAqa3JWFEjqyLhT3Z1Pvrxbcdjw+XufUkvncBEvrKukBvde3f3wdMg6njZGtV8U3SiWNjNn"
    "qYw+NskYSJu7DLT+m2PMXJvupnd3g/LeCPjRxmFqdvNJBuN6i9KGqjiqmF8As+/l4Iuc6xgVCeUx0V0lif1EEgEkCys2UXkf194p"
    "u6dfwvsc8Jpn12nSKCpHTO228su5JXuPgAnBn1rukIl9a5oP12Tni4baPkHyVVMB5OOfrGsYSZY/xbKeNhau6Alz0OtNtyenAJna"
    "l91JluO6lTEd2Axy9SPLsb+Jx6+I3pGf87Vu+VPlveNuqzJyyaN7AD3Wx4DbNKWj7Sp3bCgXy6qQvYkoHqxn6QQfpulTkn17OFNW"
    "uP760AIvVsaxeZROZF5zZLpRuTVZhCRAVm27vx0Y6hiDseNH68VEzqSQXWrbF18k9hBgfpcj097rODLNo9DWjirCINsFxy7NFIgn"
    "kMEHkBCsBvPd+TxN2Eb0Jbt6EK0oR2hGZlzVZzxZxalmSjrV011kjazuoIMnK3IntevFotq1CgMMxsg00AOzKQdCbRfJOzptbW+X"
    "sunqfwgaWPHEF4CrWv4tObA+qfv0Cx1Df0xtlp4eunYwz/aixevQEwl2OpuI8AKqQWQcONhAVVv0zYgFEXyDn91F7ydOgtJ7CgiB"
    "Ce7pY5uCfS4tLpVON/mnf4C4tJ69d/L/+KTXCoG90jo5lik5Bq6W8n4//xihM1wIwC6iwmm2nBQmoVbP9ROKQpcv1pHIvDhd852N"
    "o3TDz1H35Dp6td2jyVDbhkX8OhzJ9GRLoDS4Q8Ir+Uw5tyxUZ+hRGuc0u5NwViBZy4a4JxhSpddYFtoBU/5oeeZUQETKIlnytdSO"
    "/O4WoQxHe0lRKUtFGMO+oHeZwbfTjKfOyPNiU6yannASVLad3fWhsEeCx63GvSiSME0kPfIzwP2bKfFDDfi0zhNL65CBXgqPsSON"
    "gEE09VgJTUwriRPRZ8QDfQuwdd7/axk5Zw8H3gRhZAfkdntiLBULXbb/iTdcOUPGO5R7PHuOf/AZ5pkLinQtNbARn9ff+Szp61yx"
    "bDCrWAbQMZdt6jScSbbZPOje3zTP5CByExpfHDPvODNdjtusanmvO65bldr5Am78iUdzeF+hhEh80D/dqXv4EMxC9XX3UrwcUymb"
    "kwg9TTZ6gOG9zU0qxvOAMlbVEaNePVE6fHT7bv2DSNn9TJ2VRDDsUgkVf6tEap7EgCoDXqWzONMnNfZycyHIa5Q8rh4v0LZgJgeH"
    "S5NDOcFfcFUB1QZlVDXjrkK0a08FXp2j2FrXeLF0qJLX+/r2PcAWbt6//WmGHwqqLjlqq4wWq82EDCUiPX18PjOVVYUNUIzk5JqE"
    "kAVshPnJyjZBSIaSSiq4bOTljQ9expKg9os5/T3MLQW/oOBt/W0+qf8c75N0aVrLrGhMEkmj4RVpLEu9K57F5e45Z9OwF3Cl5SpA"
    "JrLJ0t1iug8pwYnXJE/KTcIDHhFZfsZKrP4FRCAvX+k4SWsUqL7AVTCtTu7PYNu4mFtD8hqrYHHZdn13NHGOQM8Bi/SSU+OgPGDC"
    "Gy9pq99b/xGaYjd3tzHNqNzo/DvV8DTktVIUmLPkiDKbWerf4R+EozJ4/f3RLgcv28+iqTOTZWbm20LuHjJJ2hxJtSjxYqUGLn3i"
    "1h6cIzWsuaU3XKJtIw1gbj34Jg2T9BwyRhJwkGmXSlZawWlo+OJdCh78+LUGS745rUIg+skqMtVoBe3FGHCApQvpC1awQvjCDYMT"
    "GcyiSCOg7mcWJqKzLk5bqRfX1U8PYQ8SNQs8WsGS2dJBMD8yHU/2rS97CH/KvQjt2pJ7qf+ZCVI7lJLVrGA9jGUsXcP+4ZpOe8Q3"
    "pCWjd4oH6xvIx9mloefqo7N+w72aZRN3zwIjVsXURpPQ8Agjj7Tarfp3mDVe4VpVKkYJiF/HT2Njrne8w5lBb7yxlsYy3sWzaQE+"
    "qlbpawo5lFq3zzd3hB4pMCRW+HFgLCvy041yl84Xmi6J3nyc1DuJiEkku6qABgiyOcFJ+iqM1j3s79u3/lSf1TVNVzlqwdG1sJJP"
    "8UOGgI7PiV4oRQt+epiDLlS26D3LfYPgvA30UsAO2icw8/KSojyPt19BsLd1QqcK9Eli/PHSxNZHt1UM9JIcti+yT+oNQCEB4J3N"
    "Z+ZQdbtSuJXwcIx7LmWGJUOib9fn3QIPrdJ5V9u4iXvSl7DSHifZWQkyEh6YEO4a0Eeh6nI4xTq03SgmND0DYiYOH5PHSocHNuxs"
    "PPpyLldq5RVvXUM+SZRUrRO6Oxp/WTZvXtYE8h8HXUaG2O0Ptt1EKM/ZGw2ICdZ2E7nRt4Q+C5qFszcxyoqKx1j1dZ89egt+Uu5Q"
    "AnL0HLFFbl49wzl1asVm/A10vbU2i9wfSBhhIaKXEeAQ0/CDL5bOyhurtQSfE08lFZWucivSFnmq0ZlejXI9yLRR5yGJLxSy4TkE"
    "fap1b/cr0te2tUrWBdQA7KHjK0UUFb01tVab2rUE8qJS/LulMGyPXREXQrNcABqJfiZZWIB7KE6UsQOpYU9f45FsXzMdqm6DL5Cr"
    "Q5jUYM9tjPnroefnz5AYatYGwdmbJBt4iHqY1VRssZW79k4ew2J4PasyXH+E9oa3AXkTPEgeyiu4ms5HLrmQrRVjpnGnnFJ1x9aq"
    "QCh6GKnQGd9kJfqjcFFkkJv8A4hjKta+bLUvClfEbG3X8eWwKx0LM2TSJUFiuehGEUBXgVnuPRLgkO1Tdt6aSxjwn8eUCnB+RUwr"
    "hICthsDC77N2tIVHKiwr06h4bUuBvZKhJUhUItykiImNKrs2BLrwMY9nuZ57WoXUci1P64vRKVk+eqHWGLUdsAfLqiZCp2aHWJep"
    "rHQV0K04VwWSypvPUqBJLUFUodf5JLlsiqgiAbGwGpG5n5s6bIIueET9Anpqic5YKnb3Ffnrkz4hJAnjDOBTYkMNEByJMEKhYN2C"
    "k1b2ke08vhzeVMAjDCdOrRqUjl617gHPT1TtVoMf45DuRMFVfYwS+uRknuxQU8oXBvtaLSnxwqStgQGbF9Ma03VvqDnB08ZqrYkk"
    "q79ph9B2jEqNZzDrYejHCn8Wwq2TofAv86ppkUl8tWl116d26qo9q0tUjUW+ERCh3iVLOInRPXW4MLnVbTFuwfmIpKN8EMBfjdpN"
    "aQBF2/wqpmh4M9c9CWEt+BbtrYE2jqPPs9sxLEM9SfMm3354NyLbAq/pUsLAZC9dnK+41dAAuoFUU5YPmPWYcOGillGD8Z8yzuBW"
    "ig0dObIxraAUjavWWDWSXD5bTIEPeQiatT1daWxR++YHsr2evUja7xDbmJAKRq0fEmZEcndKfRUGBSA2nwpjyVGJ1bEy6osFtgbc"
    "XgnLqHYz0xYPricXLvwBfCgPdwyPXZ4YpOlLEKFcRwDT4UR6yeZQtjVNt3O1t/fzY8db4JfGSGYrn828pnyNir8SakTrP8MKYbUb"
    "b4YaHB3VrVDZsj5SHEbyHgl+h0e0ldTjGdjbOqsoyZMH3fDWKiN+e7DDCgVmMlQSw1486RWUM2Y1mO5jarEP/ia1ASe2jHKf8iHS"
    "lzDOrTV3AKwvuTTXyoROz3wKn1V5Tixczp7b94oNgcvKVdKlAetqO968CXUHFtkO4Uk3sQGTRbExB9ia7DhF7wK6ksczihcBPigQ"
    "geKSrMq2uWsx1GuBPMzf3cSVL4fY+OBuHjzmF4cZ6LwyNLSJcudi6SCrU8ZJpMrUs+24JTKKoubuCPsyaxJSdUJYZ3yIMuEXu1w8"
    "Oqu8I6EHqbrFtFmh2BI8qrt/83OeUVnTHA/rOE2EpfSvp4OSFmwffFp3K0l7oe/oJpRC7mcpJ1J4o3dMyyun8i2BdM9S8ybL+UyD"
    "BLfhsK5NpOLePNNsxB0WSgRtlzMs2DMTHGpK9xfNrJkIiMiyoJrZYzhpjVae97UKI3e+bUx5YfAxUYdJo0v4eGx0TgNMB3PvzNE1"
    "wALswbk8JCg1cGTMKgRq25Avem2tuMCrYZbSV7aERgrJy4D4T9X2AmAvz+jt11Z8eIE/qkVG7F68O5wowOYZmrU+VbFCuGQWvPqb"
    "hZFLOlMcm9h4+cyCeUvtxb7sFOZ5zcMgIvvhyZXHlnLCzxGxaXMYUX2ocURGi7jj+Nxhx0WCi9pnQ5YyyJ0QcYGnwVrIcDihuWVw"
    "UCCTCCYtnshOipzgGJ++9S6s2pgXG7POolBHMoHFxizpAMjHyHnXemzrLU+cukkpegCPfN96d6vWCC0qFrbLCaS6p+QdiqnPoXEd"
    "Tj+AScFpAXBEPFeIRlSmqPBJGnAGJrfkbczIczRn13hF20qxyhOrMfRoDs6SfHbVpdH3l2dvS4WJFMrQaned+rlgXlyUha112fuo"
    "PeQvy01mwG4CP+BkYSlbuiJF72YNLwZWVY7BcyFqUN86ygCFwVcI9uJa3kLMvquLkPkCFCCUCEbqHNvMslEJPoJhoSj0LCUad43F"
    "7Lvkcd+fRiJDe1lAOQcaGojfAbpwh0coachQu7kvb47wjs8JyKV1PhlJTbfxGxF6huIhfjnQmDcorCFYPBFPjWBUi49JN9ymUiRj"
    "fZ0zJtfI4S8frYnsi4D3tJ2YU8viKW2YVuQf1X1zLbsWOlrramRktdurZrSzM80X4gkiGIzHxOg2vgZI3/9ohH1EGy4clq4EvIPH"
    "djBs/7ptn1zaLMo0wYOcl2AVy2W2WDHVPHpRM8IxabxrhP+R87LR1UDgFuFEsNOdHqr13xKe13hkvLDtavEwsIQ5svgVOBLGdnFZ"
    "ExRzBksntcClcM1AACsqE1LIWhJI+UNpnnCnNb/yE/0IwltdJjhsUSrW1Ga3HlVuTXTAE/rLszeYHG6B8D4YBt7Adq1GKPOc/P+8"
    "b9TqaPnu0XC1K54PXy66YOUV0nfQV6K1uGwcq/VUwb4k/r3F2czaWWUq//VQYXeh+MF1mr7xwNgNl2n+DUFeoVJH12D4wAcIvabt"
    "g0QCJJ3FxuLtqWfotyD+SFdWKIOTI5A0y/Qq2y+XxIFCpwsJH5I/mrtuXonabtsDE+ui52mqUan6Wt6bBOj6k2Sjc6uBswzuwvW3"
    "pxuLHCGQm4YgiZgiQ+10nDYUwQr7lFcH+FJqNzT9nJhfYecOfnjST6lx6xM4b9p2XfIJaFIvAJ9R6pmLvXvciKgWNg15nvN0ma1A"
    "h2tKa1BYAX6psbeU5+bJfIwiulW64HayAhATYki1sANDbIh7r/hAFsr4pE3PwHjS8I1tRoStmPTA6e1pIzsN5EZ5j9GbkEgSe0rk"
    "1uGx07JObApKamj3PRyWnVKBo7VHT6YSDv5EoH5kx4iAFgdO5UhQxjZ1WZFaxKQLdVStshmpTDp0omQyqz1N1FVFigt2qD3aAz7T"
    "88cgHPCklDQS7coWyWZdBMoqEskBpS3I2u+2l02cj6fe2ZqO7lrsJnTxQ2jpacONgEywzGXEKzCljt740iIqD+DiWgk9ylaLaFkr"
    "DS15j8Y6QuheVjj3Xyd5IksS8aHso4xG1G0XgGoJXv28+Tkw9jnUd3Vkd/ebe1mr8+XgkTWDMf9bOuwU3yKcF+b532wnm/ATZE4f"
    "ft5wv3AsiDeNq92smyIs8iYachTbJy8dqQxofaF2MH8B7cz6e0lTBLIYcOUo6zbTz5mvZSO8EClDYMq6kwZT5xJRHJ+qi/BAXNq4"
    "6ONWR1s3CnDcb4jAjjqdgrRjIMNHv1vKi86LtT7FVaLUgLki2XAzDXjwMnq8uaGuaa7Ctk28Ci1CmzijEFxROy1yNSn9NfoYsh4z"
    "suUgOW/z5faHvuNrPBXDVpNxBciAhWGuXkORwXWHk6Kla4wh5aZ+RLTgLjvvmHDb0zhCsYyBYcdzoKIISGPHbi7eBVxORTcsU9Uf"
    "i84D+1DFIsyQOJY4ZOiEFzcemspPZjAsCH3cqU+yD9Z5RvZHGIahFKjm6Et7KUDRMni+vHoz+8zHhlouSpcWWBvLR+hs9SR0uA4B"
    "I8pGm/V+h2PL3uIdVgHHfWlBXHao/p1vL1+0d8cssMN8jHmXHbYoDyLl/WwxUThNU+JOBjh1ilvQ2Nlq8aqv+XGsYz8+UB5RjEzn"
    "w6A17xc8EWccyUEiSQrNE0Ca2+x5jDj2AjVPATSjATOIr5YfxjOsSYL1DNrFk7FrJU2Mj5r+1qkDkxhedmODk0p06czYB6wM7Rm+"
    "Dr1DDJ+SD1rxZPRyfx5cE1og3sNGx7ZDDkxtG0sW8nxHudLLpaHjrOBtgHsPwSwVm39f4x3RuW1MMm0eA1p2S94xTR2WzdBxbGxz"
    "MmWg9MYG+aJayYPr+WbM4MMR4LclID7VyGvXBW7fa/ggsfY0GmMrBd3j72DStWcV411pz7VDuAM3d4njNpYF9ykDo0SszpU737CE"
    "HmRgyUDDmyylYWec9Gua9LQbvuFr25QJnM0toOECc5tkcNmZ5sbZwyj7mFX/anujlm3cS4/MUDqYG5UEQelNt1O/ouFqbBlOM9JW"
    "MehimNtxQKzzqlEKHXPaDfeArusVOSfeJABQsDWgBrRbSqDXfmT3YLCAJ1Lo4viApVdGK7bD3PLrMULqCR5aA91IPC0NRfIiSk0q"
    "1DNsdBdpKMxPxMvEnQdMwv6mNdmE4pllhdGmU9p7rj1SA2k1dWbJSv9a2qBkRM4ZW+zw5uWEmhG8sIz7m2rkZOiHf6nONDovQz2h"
    "rOpDZWR8pdbBKNvmdQisOrT2tUJIetyaB/s0EAbKPsn46OOplVIy6dE7d/To+mKNF2CcKqC61TZVItQLcLMDvJhXudDF5A1cPJ4/"
    "bx4XofD5MA/08kIHeDdKA1FVOnaTXWw/wx/z1zsrmTESsIJ8Ga4caj68cgoGyYRnCjdZ5HW9jebWJrMW3j5l41Bru8Bcw+4lrhBG"
    "ikl0Ke9w2inF0T/LPxim44N43nlEZ1J8inJAz4ofop8ChSUOU//q+dAe9kM4HPMKeBTqtZuHEH2jIxXx8AAZQMSNjtQ+F9HIJaxY"
    "JJtCnhRb1ry5jCI1/qIMT2TxSWyoYJ4yEkejYQHYb7zh1hRnB1DgjfGLpmHhf7COyTJ8chAVRfwIjII6mEEwmm4dXOxYr9tcn1JU"
    "UlIWn6TBfgL6hgElGrL2O7VLLMNESJ0srjVQrqbNOKTLozpTqfvocsIk05E/GHDBTJV+GCSNvXhbk82nDV/ee8T26azJJvNBRuxP"
    "mLwwfPkNksgXrvRIETq0BAu1bgLikUFRsHZpoAaM0rZFCKeiJ+WmQGrMe3fRD9ZW8zStvweE8p0ckScoNo4GIsVGnDZJppAVgFcc"
    "zwIcb2cAWLtjVz1B2NsXyx3ODnw2nqKMovyCyhpuR44GonacDwcnyFY497IiaEe199CWG08Jwe+mEM+7WnacbgR2shWt6LlgipGJ"
    "BC7nSV8uSQfsSnn91Eqni+XZSVEeCcthJ9AzvlBPzECocxGoIJKVdrrrczznvyapayPIT4BCBwM3JUCMPdvUL9vLGzBgQ+AdNL7M"
    "SWqJwJwrc7iJ6L9fGEXwaLL5sL+9Sv5GeYGQH+eCidwmEQJTMbUFCgO5JZquXbBcCqPo6xa00Dg2QwAdybZr2tKcH0Z09NtjYiXo"
    "6Pg/h7jAK3QBkrHAfKjQEER7XNy5+Ha36POgmRDJB4YAxt2UY2IsYKuEgqmLYWLQj6LmtbRvmw9bixOysnVbHQII7qXDaCibpqyJ"
    "w5I7DIaMgTaDvvCgM6CPF8wDp5/vcsH7uzOqMkKesuK0kqwSIB5ecgdseIslhfXh8kyrGggvOrfQdmeQhOfRWy/WJ1emFTenHRRt"
    "CKuyHhiFafz08/pPv8gOx1v1924j/UmAS6ocHthbOkWUIfYBVfl4xk1RU8XW9FuuDv6jqmt75+jUmbfYdVMAImNyq3kxcAbcwjn+"
    "VX1VqtZ5vUzS1aIYsG9EQZfUyvMrHwSQjV39WlSdEaavDL8y45gZwklxxC20OLq7rydbHNGqeiHEvsMEgKHbagA57Kqg1si1pGo5"
    "RKisoGxysb36asdUbMtOsO88Ym3SIho05bN1SxpKSJl7GQtDLUjmr4ET+mKrQ1E0DDdRADL5gcKiNr9J/b3geOXekTSMB0J9YPsD"
    "TJJMulQq8xMsdICPgLHbZwD99eG3VeyzRZirZseHy5dpJQcmtLzOXkSIcdsK+g6zLx441WvJNRaTpEX14GTlXucRnBcxzFdoeUSq"
    "hWeYtaFHek/XsBlbKvW2upYsMh4254GkpDGSlBQ+XGoBrvN03Pl2/YTS1cNnHOaW7SxtnxCUkveQuAl6n0WIpxFKiGatU7lGxkS9"
    "jPHwd2WTl/ZAeXIUkQf/uFTaD7IV83b+30j/x6eyMqpyWbD1Sv5JMUAhbzi6VTOGDAYG3Irpsr1sCoZfZyqSVmk5QeAM4il1UEMu"
    "C3xEF/M0aUxz9rRb+hTQ3+HLZ0/wsYLtL69ezyV1Dhwa6Wn9J7WdVAFFvroJHHIdzZpRKtc9MKMGfnfRRN9raLDApwAuo0fjNYmI"
    "NILkh1/fxtF7w+VtBtBC2/FB2mrn9I4mIvP4cvBpJstuQxaxKN8ezxnJoiHF6OxsR14/z2t/zQq3EyeHx/wu/P76kQm3zbEG/mz2"
    "26OjUqdYT5xgX0Zzhu+Neogd7CdMi/SOizI98l/QJZSAuYuVk37piJWqqU2AE6jgeIxD+hQ81OevLd6wf4A7ioqPAIdYLOeVAfsK"
    "U8L9axjp8mhbsXZOKqEVhZgw+iHVMDZX6j64bDFS+75+yC7jVt8etRCWiydK7mlmwb4818fb9sHS98YnxRsmn1U0pmajEIAuxBDH"
    "e56NoD9GXMWCe6dD4GBnUtQiV8VY5iHaM2tQMfIcDxvIcscBFqCNSrcKntQ2RP5mCmw4ITDW0BEwbsYuxucxleUZIXBQtR2aVM9e"
    "RBIq0eU9OuIDQWcanKoJYze358Wr6zDB7ZnesxpK8YtmG45Am5x7mvfCvwY6+EHD1zShn9++dYvfyRMOtjMyMamghMTd4M+V7gxO"
    "3eTTFWr29rOIT7W0JDfAxeY8URPmA6nwyi89NFvw6Z3bXEi2EmzWJ2/fu//loxv/S7oi/lfagfpPvBQZPsthsiEDMyUveO/h1y7E"
    "4XmSX3yEYbh7++HDiqX6wX/XvtYLXrGxJY+hjZp45LZTsWTUMiAHIKP3wvsLvVref1E6fG64P24vaAey8Aa7tr9f7GLha2kPpe2w"
    "3m5tvfNDSrNxnVlClDINVuBCDT6VijAm4AqpCJIcCyJrsFg+XMvIlYBYipXdr7uTIyKKwg64HMOC7tU8TRJZ/+u+fJigF/CTh1/e"
    "y9QlmLJWaR8AtRkecKWxWWn9JkWYvecMIgCOM+WRmMDMtXwb2A1XKbj3g3SCCDhohbjZaCRhB9g4hTUUKAZvdDAkngFPa0dEIaRr"
    "PBB7iEBafCSRgABz4md/fKTvcm6Q5B/vGE6PHKl/Nrg6WgtOyND71XGl6+nTU9HIxMaM1TyBlcckPgLvAuVj+4DWTQTxcZYzMjzB"
    "o8XGKF1OeEVOBoX2CZxbBPdZF6eQAMHXLYgv8emqKO2zhju3PkgIFqAqe+f2w0f1CSOAGVjSAZBSsrFJQArGuua8R0oPA0QppFBV"
    "d3Q7wTvmg1N7o9IaDL1j11BpBh2c2hwLHzCQKAOtoe6c4SaHTrAFziWCK/HhPCrhqz6OLNLOrKeRAu8G0IlxvNIoJ0Dytb6zFinA"
    "IA0Dl68tJI9IiFigvZWchpxTPUnC5Snl4q3Xwu47FgxRwhnFjoQBIiaFY/JGHdcpscA7hdC1F7hVJlPIs7VSON2QKRNWF0zj2iyO"
    "lSIeK39ZgZpjawdTp5CsQYOFicyn0FRaDYj+WMqCB3+IFarv9fnNTz+qBDOHuSOhtzGaxYNHpYpIScDxtYdImNCAeycCBLceY3hU"
    "AdW1Wb7e5sZtrVHHoorx87GRiF8lUOfgVZJxNowueIGVVahBHnC4z4YFq9iz6o2kRfM+uW+TzoWUUQBTkPKKsD8O4C1E6wDr21P4"
    "WoO7bxFRFCmN2FfXbTCIIDmZ5t8kWWFDQnM4j5Ci6o2bLy1pUIAFmMSQMGUOynKm3B5Z2yACtC26CFTXUu/M4WHofiPxH2vlQL4G"
    "zBPMjP3TfEoS/+pkDHmQAKSM3mJ2IJ7xLirFCJch0BtH3soN1JbpWgeNLKUQj4d1LoThlBhBlZNHDx4010YlpnTO1VuNQKv8nkhB"
    "Y15CCzE/gfj7TyN1okHzl1JMlylpPHfcsoFzi7MDLNVXbZGIA8B4ZoTt+ctxfq3b3TlXYdpD9Fyj4T07Oaq2fmTsUpcWc9XBBYa/"
    "E+GmtXb5jyptlHWrx0s4watd2lW4ksJb2GZ+hBpUld75sFV2M+vvu9w3T3E+ogeufW8OYSO116wfVwWRKDCVNXlWdWVFaM1fQthI"
    "a7hmhzFU3OBl5bIttTdLeKGk+q+8ugvyObuX6eHBavXN0b+Zn41tQsIhO4YqSpS8HhN5f/QeOk71jCIDj+Ih0S5nghXKV3Ealo+U"
    "eCnutWNkFpq4dDNkI3Maeb49zB8j2CCoISlZFx/N8mdeBJsgo3ieE4buDJktnGsfNU4SeKCWmVQ6/d2MM1yl4YzhQ3TqHaekpts4"
    "1aI2Es95oKXY5hwuW5i8rZRRwYJOqAe7enkshWkxxjF1Th/lSaUfNnz56PN3beVKF43tF1svH+RZCOPYD59WyOkIFOfSP+ERmeQL"
    "QkWeCYI9GVvU07vZ9F4/Fu1Tfn6+QjGP5vQMOymQJLFLpzIujQo54k0qmGnwd06ECtOqQjXLnOwWjB2IoUwkkpPIMy/1QKGvIwAJ"
    "v+JxYgje86cbNWLfMCRs0c8lFx/WJ/Tr1jV5qDZB3QPaxCZVdlBV7/n682+K9dBDUTKjdfNqkhcxDrtSLUNulWcTnNClkxQAVl/3"
    "VX2F5++VLeTATvqS6vGVz5WTlY9PVlli8Bav9jWZstjJGa73bgvBuz3sOlF6reLTqR1q5ga1wQAtgeEQ253FBJsbTJ+jTy56QFy1"
    "WzS1w1vpgg+ik76Qak0z+lRwV+Iq29eqx/z6rUq85rsNDemaPFmy54GKaqUduwQ82a7BigjNyfKsZ4z+tbNTwgT4X7r5nZ3JEI6s"
    "AqSYnS3QWST1Tfsqh9QOVtHWS7XWzhmQ7Y5690Jwl7K+YH8OzJ5VmMttg+XXXfjjynp9r6ijM8nDG/kUJigUaZ2NZ84wCNXHDJtt"
    "OIQ85ccbUq56w34XnP0KaU+emmfjKZMVni8yIZ8/3RS6g9/aWBXnmZMkhoXigoDGsfYXdBS0fooXBDRDiZVP6HosuMipamKJVYps"
    "CjujkoLCgQis4/uHTQNK25j4SqsNf5E3zwQ5c8CyZpcJv9hqouxsbheEggODMwAvj+blIsuFyXxTEAhE5fU3LYCUWZEgoEykiIlK"
    "jZi7pXrj17WgRajP6HmMLSOA4xUQQo+2IW4gLGV1AExVEiAnyBptBH170bYmO+zQEIBnM0qb+0dBBY3+rCOrRlhv5+XjN+WnRi9k"
    "N5NasAXonUTzQE2jb5Rp0p4mr5xNPgbrHuK06PI+v5x44gURC6q8SoBMLAVZDunonIwU+Wdk0SMcWk9EHI8ttgcurXo4fOOjn/3i"
    "ow9tfEet785xpxwxNFCAmRXqhQZAJabxGW0TIJZMmwWUJfuiMNpqQ8CYj7ymKoR5pwJJ1pQJxofRDYlVHN6Xd3nTZGxFexjG9OVK"
    "B7tcE8OnSfr1rpUdovm24gdazRAysznLciOlxR0sM5ZZepcwN/7qH3/0E8N3n5JYA4odJ0M3fv+3P/zwJx/9yEbclIW4CmnrDEAS"
    "L1CkEJ5QEdmiFiERvhIR34kDeb/uPusFFVqvGO3Cdn0ZUib2bGm5mbWfaDngqeDmGMuHL55sLWgT3q0Gd4Y9WFrsKc/tQ1y9YA+i"
    "VhtK7iRn1igZ2cMKe2HBNtb/hNyeSDkdGxPsxqkV4Haw5C8bTUcJtFaHAkYWLFzO1uFzKggeLbpmuu0SO32MGA6z009UGR9xczZL"
    "liBfetH2Ki0SGrDyNY+PjdPzk5fiTeP3N9k8Zyma7qR5DWARINiAb5PI7o0P//oXH34YUh6Sljfrofocht1Q3W1pVqt1QkgI7Jia"
    "qWFgmXG63fjtDz/62Q08FV6G8RRqM4eHBhD3dZrrxEhvfwOr9AZMVuxajtktbGTwztnqxcWK29Eq4UWVhVzpEbGd47gxFeV5IFJL"
    "pOvcZvptehlqHYDpdt2pdbR5Rm1xVsJ2Hyv9RBpIGArgx8LUalJrGQRmYyqmNaw/i2UqpzjxcFlXePSgvv5ReAUsmjYnu4MluTgd"
    "LXUfXmw8x9AqWcGwyKxxLquFLIhdH9k5OSGeD9wIfZLi8CstD2k62QcEEJOhfSVyb9cEqfrFWVPpGOigTa4z+HZIdqNW29Nkqs4v"
    "ZGZsC4QvN6KWjeVGRh00F7S1Zgk+u+W5U+/ol0a10Fgx7rWj1gf1n9bfvv/oT6CW/2NF5SmscdZ+jw/hDJwP71QZrQdf3kvBh3GV"
    "OmdO8PDixTLr45OSmB+MUGkETtwkxkk2r0MEWFm8KFqumHTAsmMrGfo+91/wlA1weML7wc6AREJo/rSGlB1xlOORLpp3VWm3vKhN"
    "PtcF7FKYP1D0cwsA+L14WO4CT90IzFHmY2PdQket9LhFmzxrMhXkytoUdBPhntT3puOSpIvHE/6kIURDKyJJYpZ7LNxLqXr3LcMW"
    "X40aMpOuHA57bbARRBlqn5XjErQv4/YOBIBz0l7DSq5tm0y0gSlfbMiAWkpKQh2NzBUj6ULc85plrH0jJo18aMnhpL86YolzX2hA"
    "RzSTEwTMl1at1GYA3irHiGjUapSngWG1pIwe5mpLlvUAOCNr/rEdnTY1G4bWPJJ1piYznnKT9uiwzHiXCW5sykY5M0Tyq/Php+i1"
    "tNpcT6Zj+lZYcm6zxT5gFPlslrHWedY1ToL8LDV2iSGDI3770/oCDETnLCXqbJNVpokSF6Ir70KIlM3e9HkulRdgRnazZINmtnLH"
    "ruh4n9WxHEL4o7/6xY9waDbKtMPRK9u2T18JBrs094YmJTzyf73Hr/1EJhEoSowBsF/4BDe3YV9zAafu6Qe5IVGi5TF9hU7KpswE"
    "jkvEMYDCWO6bu2KLFoOq6SfrHiW1T6BrQlgz3gOP8uOP2GIi0C1XLEsydl7j8ZBNhdtwcTZs66mbmnYSXLYchkaVOnIWSqDFwTv5"
    "+7uZGNipQUympzqfOIKXRsZKlCDhVqLk3n2Ywgoe3P6KOqkVKyD5rjIzSv5G7HNisG/VPxI4Dh11t+98c/PTujtCySdXv2LKL7bR"
    "tgiSDKgbj+am/Cc2d33dOH/4miZFj4QFY5a5fYRdWNeBKRxHlV4NRhcnFAJvPblhAElR0d/jJhmujgbd2JhwGKYQDC5ZEHAJyLmw"
    "cj73OKoQSAbdOiuflVfmz1+ZtYQHGntinXzcOPAFxGTyZeQMEXLIeBj9WHcL8wSmu8T8tRTLhk8FtRGYI8c+7yTNFr3r0ZzpJABg"
    "jSKiw9kj0IZ61sYl2ThogVVXHvBu92fQ9XpZlfXoZbavSTAKBweOPjxNDfEoI7tWu5gHKjt9sS9BY/qMRBX7GxG1g/0y03w50U+/"
    "w0IIGBd0O58fDaErJYSdO32lA+soGD2Q7Sa+ce9VCgmtRd3go02vh95msrhBEVtf97C+EAFDDhUzcsx5wOb0beRxMFoMsl9xGiMX"
    "oGeao2KIlnu43xXLPd2DYa3/7Bcf/pjmzSxmBmLXQrUChyHNwCT9WhgT54a1RaSVpTiQhV22Y0BScyLXCZ5x7M70VzLtTRGdIPOH"
    "8zdjoeFjsTMnnVa23Ngyiab0fH7zYnOxPLgIhz+1GmFeY5BhbgwsKKymoMdCr2at9NUWzDVm1K1p1PDKYmvt4brn22fJbN9quFdw"
    "kumTqk9U4JGqTNln6PIxfcKojor/v4mR8Pm1O3wnvJM9RBw9vAYhXPjcFl698cOAvDTFBMl38O0kJts+yQT9y/1KnFTBgVx63AM2"
    "9w8yIPI/31Ve+V791w/5Dlciqb6qe3C77p5PQWUdF2x4kDb4ur7+i1w1126dzocb3GTaYlghGEIs1dozFRdqrWqXy1MKGcNsjZg+"
    "TDQeASutGDJtg97sxiFr6gxBD5afRd1KdRCuYj4g0/37izpqy/PItEAlEP5vD/42gtNm+bTKqGDvHMzAUF5O7dq53hoptj22a9/O"
    "dqxlDCaT8D/5P5nZhLQ8+B7mXVwOt1B4CmvkuDGKGbl2FjQwDNnNG+5toV6pBIHxq5q4GwYYEO+5UWsvHHI68aOBXKVL/LcqmMt8"
    "OAVC/0Z5fiF2PGSlXYPWSLA544tLXS6JcZQ7h2wIPDVAjwU0LUH1V9E+nW6cltbMdD791KThEcsP5RnlxHeMHBzgUoDINL5KarZq"
    "ymDRxAaQlLNeSKZqu5EBNVJK1bTL2e9lBFbFcBwMtWuDAm/SPQBiEiMLt8oyLmSga7xPishBdwaQEQnlqcy/y1CjZ7J9koe6GfnM"
    "YLtStzVrQ5JxF+R4z8EEVdmJDdeyaQ1HDV7NuewCTyCdH4vGaj+LN8khpn7Cc5vkJfYN3r/VQqbhN3CvxIATlSGERWLIhJmJqvXY"
    "yM/GauhhOkBNoga6ZpX1vAcmRNvUAYsRHvVabV7s2xd4pv0IZ78I3EFxFzWRcgIBlaK/lMAUm6ypy4CmwaTxTGO44021DrcxnkeV"
    "gryyKmzXcaN6x7JzEx1Hkji3jDUXtanMGkB567xpwx0VSXrgcNt8QTrmhSY1H2YwHUa4mxk2uYD9wCSJ2ERMQbcuZ7zsbknWwN2H"
    "kaG2u4WtAzj5AUXVpIYOeFhbj0v6t5wAzsoTFLFTyv3YWjbMTOdYc3ki0wBzx22S848r/LSlqKaZPQmxHf37F7uGIt1Z9GxY33Mp"
    "h5QWdkXtrquJYyeN0W1tNbIiYN2Y6rcUdenFs1FRnVQsSvqh2FxpjOlPVIzyW9rIofwYm8MXQ2TROeuuDObSVnbGeXZENXGpBlmi"
    "fqlAbFpWi4hFNRUPeueq2rfjuKNNly8G+9g3IGy2y8v0Dl5sbahYhmQoXE07TodpPnDyWJcBfg5cgYucLQ9mQeWPfkqn2k1wSEEa"
    "+C5d3voofblY1M5wrE4tbHpyMX6PxFpRVJnjsL0TcTw5FlHDNhtXoBVN0QMNCxQbNkUdLinV2I/GjQybaBYzCsrYWLeLpV7UQTCC"
    "8VJFHbeDi1jjAZlqRQTxvFq+ChrxKTnRg0xr1cJn7FVq5mHkkLlhetogF2FBysHlMjBd+ri3ccu4btnRPrZZORQKzKyetFJpW/Bx"
    "WWDBj6hinyPM5n4zrg6Rz+iIZsJCPZ8mXSwWh7eBhz67Ddt7jy0xyUFDMjdoqpxyGQq6i3KDKMZSRZTPv8zp6JZ7ZqVhImwujQy+"
    "qxb8GRgKK8BMxSpnaajXNrQhY6VFIWbq7R1jlG2+ONlKmXRzRS0FNhbM8JC3YnFFugGnyoP6+3e+Sfz0R8D2IvhiW0da0LKYkqKl"
    "YkPRyxj/b6RcCNxBPwgvfo1OxgCjQ7IUyF1iQO3oMooS0qJGeInExwm4MKlxGmWUHu3vQsbMXjqqdtG09ZCOd2VLrsA8W0ss7hxs"
    "A+IdT5QYFSgwibC/8IqmdnMtrztqUjtX+sCsZjMWusU4jUx+FFgBgOuyrUNuEb94fEh08wmlR6yX6SDnkn579kI9zgzgA0NN5FyX"
    "fyBb4gzoyoNNgS5gFm/NgSSfRGOcW6OItarxblMWEw/vooO0goR9VCg9mEpAcqMP4CmctszBdk1x41GOCReaO94efYmD0TKSMndz"
    "jNsTmFsYUyhKGkwg8Z3NIiR9u65f13Z+uBzo5rzLGcZS4bu3ONs3eR/RKrGPW5Stg9S4tlnJvZ0b/8BhB78TsEUqDeo8a5rExhKH"
    "gG7PrKLdg8Qno23n3ZsQbOS7gNAQ2W/XD9ohBpdgqlUS0oy1eLuznPs+8IU0+3eNQxj2sTx3QA3Zp0vKelfp27uZ7pzNSQZ08unN"
    "LwWVzcXpwGXzSoxqoufpJNDTT/lYRq7meS/Urnsfl/cOihw7ALbNaWM+7/G6BMe9c4CnBmS2ODoiyWmaVBaNJUeMl3r7I2U4TvHB"
    "dfNTBjDNdu7Akq8xLfgK3crbGduvn6H9sXrSzGPU0jznzYui+hKhC5Jh0CkJNAP0O7XUi6AW+5vaYfoEOBCYw4Tc5f5zrImcwMu9"
    "hCrRAeL7z5V0sQbUXjZL9DdXsjfm+O4MPNe9yl2MTIT0xYyCvfhO/pp97VEckPXZXgOh965kLFVM6NBjx+ZpPpEie/GhUCy6dPte"
    "DaRTJeJNZtgpyoFCc2pTmmQGfITXbUZyHZ7K5p0Bo5IFcXtP1VGX00RBucejBKwaJJqMHE2qP/QX7Ta5VhHut7O1iCm7UhWC1wdg"
    "BYEwkMdB4C96So5IbpqOrpx9k+rHoEnBEdS0yX8vTIZUsipR7rZEUquDFo4BYfVLBJ1a9Yk+fj40KnC8/Jw2iyjJ0GhvSn3j6Tcj"
    "nQiqAvW3ckwk1ggG9QHsO11Ga4Dy3kXUKbpAdQ9+IrrJwDPU5yxgiwgqE2akuvDF4xdUWqWK4wERIcQEhyJCzPbLqqvizHZTNJAb"
    "FWGFEHEuhg8LyzPD9H3GIilS0Xs4+iGjMYSQ0YnTLPkWMoVrk88xNCHod8MSLPSbYuihHRO7o3zH+J2L94yvlq7K8x+eUsZxZ6Ep"
    "obILkyTxnX0cA1RnpjtqzRS8jGuQT6AKhlgD7Wg8jGRFtPOK3CGZIYJzU2siN33zK+Ws+MOmNnBYWey05rKndn7z3+0DCtcYC4LL"
    "GifN4TA9o8PhvE6s2p4qT1/7qY9e3xq3Qk4NVyizkGnMiSJ5NyOXWVuqoluwW/y0s7nmGapjrxUs8pNpgBJWyDf1D3P7BP5Akryr"
    "/myi/eyf5INVpzfST2Snb984SbTs9KeJmtvL99XEmvKgnAcxCgBbAB+gtHea0vSi4T1iYjRyCGPpA9gmsjKOqA8OpLvzHZcxX/m6"
    "a9gnCbxNGHZE+30mErr0OBuUqMoVNzzJH03xo3yULOUIys+tH3pjgpcfTkmLQ91tDHSA1t4eqJwAel1mhGk1FULJAQwWz8+KcdHm"
    "ceVYzkULPB2NbImmqn36dG6JZsb9eBLnvZrrasTT1qTMz9lYxYFKiciSNnQ/pvKxc7kLK2UmW9fJSpb8Ck08WlaucW2LuZWM15cq"
    "LslAdocNSex4t9P3quWIi+w9TTlNMyFwjKG4KMZWvuOirG6FTxKddqpY1TSvwC1MdCDy8tlEuCREuRUAnPLFQq3t89Yn0rilG7xs"
    "Aef4nI4la4xbVE46OhzWg2ttnbmbRO8iDjDeBh3HlWuVS/RkSJKGSNszFYd+T4k/XtWmni6JJ31lKlNUWK3c3Hh9Yrqrwu6uK+kQ"
    "DUimrdGeKSGEjFz1MhMV29X3VU4v1frBxlXZIjcnwJniQxzQ5lcmvuxqyxl939lMubup/LLj8mi81v10ngpTVLBTUeLIjb6lm586"
    "j8r6fKV4tvEu3VQi5DusV3+yd8vMX46/UVqeLomlAcWh6SxXxzPJ23g1qclDVgrOCY6QVJMqDyjuw7Uu5P8rTtVEDtUYdyMVnyJk"
    "NOswV46tY5liEZhi2cDSiXkrahaySILSVEIznzyxpZwRPmUKifYOyvAlj6BGpcnjrEAnO6K8PfKdxopMDzNJ4Jt+DlWcL1vwv5tF"
    "MZ2ptpHs4KzZUFtNgbCzq0K005T8rhUhmbpn8Ry7jMtCZTdI6p0B7nI+1Yf6BmNEqGsGsc+gZoHcjsHyYknGu6LBKoffzq6pC8EA"
    "49bR0Dojs0bfEWzHOAqR+xb06eS5i4tYHo3taHMsJKKY5XH99DZrF3jPg7No9/BkzFxY1CBqfz5A60sj5ptSbKbUC6E7k8qaMXdF"
    "uXbl6w6jNkhSkcWxAmlBdsbwTOF7WdM7efZtOJikPtzMC90Hi5nOG/UFwgFegNsRelFdDNDDlVQFjPHxk4zB+Ww2srK6MIkx4vBQ"
    "HHpesXl6hYQWcQJrpXiJkE3AgxesORKtwvTbfOdUEL9C30DW++dqkzInBjpJP/xlxjBI7RfWlnoknsuO6aYtN6yTYxqRnC7XbWpA"
    "XKtL9QqGwSJ5WD++LP5iYcISLqr6O588kLn9y5XOXOy7YT9o8p0q2TcNUOHWkhRubl9pnPWLbP/okIKp5QoLHKXaZJHuWu1GFq5u"
    "o3Lnpx4qlKiDz7UZ7HaSfQsLjZCQiNLBbDXuEKANL6IGZRXKNCtZU5q5WfRbVbpJpWFjrSezgLplbKhk/z+8KtTrjRPDaX7VgGdH"
    "JC2wCEAqc90GdHD6RLtoLkJ+8EnDveyo+6L+/qObX9R/E+H2/LzfbHYtK2Z2jhueaEo0+GjFc16H67dTci1fl7bWzaU2W4LEkhqc"
    "DCDVNg5eGfZoSuPF/Q0OEUvZRmiGkTEKu5DX04a+4iDP2/K8UHB7oM5z5HV7K7fZ3masL0Y6RJhTtRFgabgMkbEJ54ICHhdtfTxk"
    "tw9Bg+TWKa+E6AbK9AqV/XXMuamHVj1pQsAutLqoo4pmv5c5EX3tinm/fc+SOl5fNuES3sEEieQXsewXplnqECGm2o7qsWz57LGe"
    "jsVljstgt7I4GlDa2N1T9oROz4Se43cQCryd13RJjIBZ89xqkVnkkzZt2a7sgU2M+DyetC5wFSwA/kHoyLT1zstWBMBpVGTW2pGJ"
    "NRR/l9Du8n6z3HcEBBpZLl1Q/C20aaLyrro81L0yu2j5604qomG9P9mH8HTM/tKWrG3hD/NjGwspsEBTAqQ2wREtyxF/ITLO8oBN"
    "VS9VCMkqWmgiSqOdkWdW5CBXLBWltm6CMiDJhgRdXQcYYUoy4NT+ZnwmDFvWBB14jtgW2reRkqq/w7rwpytOUmDVt7Z8UMl6hP4/"
    "sxVcHq/XLjpMr3Oxh81fBkanWABIXW1dR2p31v7B0vUKbVtPhaw1dYDA5/+hAai5acj3KOg037d3D8sq0qaXtls5T0c8JtRdarKG"
    "T/R5teNejrfweVpbiNtCGrkD7UCHKNxlhIDExuI0CJULiq5BbBvf6TqNUiNKTd/49X/54Yd/dSPyUDnUI/xaAK+EQY2bg0AKnTpM"
    "bg2OuFsvi2OCtGyOAXHw2WwNne6XZ/oa/pZbru+kS8pk35OS8oNgergWRjccXxG+KZa+SIkShvynorLnIM00X7xeOR8dYJeV5UTK"
    "7aNliSxa6o+O8GNDBrUv4vpA7ZZa0NT4DOk45kdWukozbcRynDD3xDoamDuNCd9lRptXeAgctjO/E+bNsb5awDSTvO6CtU92pEcD"
    "7911HNPTtI7ovl06kTAEGybaW61fNVOIyFElgtfTWpwjlWOtUZTEr6MJrBlacoR6mPcoAMANgz710SdWnzHXGAdHOGld1W5jTGIY"
    "4A6XEQoP57rDJFFA15YYw2OsD6hrAOlx4Fj56VHGUPoeNcbCdYlT3B42bSIEGZOVEOhkstiWt+EobOJGOisS2lRlQKvy+dHy+dFG"
    "BZZynUWKjH3A3WHx5Zu2bMKZ/Wf639E9y4lv+4hE4nrGLUev4aSWX5+W9ry92R43eL7Rh9U/WBexrIo+4CR+TJx6R7sONyzWJbWa"
    "cw2Nr5Bd2bptagh7xzrRuz8pJEFQ5YEpuWwEH/ZjBJXeMzK7Rmfd3DS5U9zmNnClzQ7EuIKyOT6xtYXJVatOfJc3SE667zjeR7vE"
    "mLUsIxfssrxI2k4/lYYvOmJKAJ4+Xv/WemLZIGPjTaDGcSI5duVjs33zy3+O7AwP7zfkM0092HbILy+YZ33wikZh6jQtPPnv6Uvs"
    "P6eclFoQtpt1EJGN8aRH4m1KeSKZyeIqk0IHEZtbdQhA/w14egRVS4j/NyqwU7Yrw+8sx3rE2Mdaf2jOewfBQyGSO1z7o5//4qc/"
    "uRERFu6ebTbnDOUGKy3qHcnx4WRkxv/t84Yvbz6sM5SW7MYn9fcSngHC0+HkwbbNtBY8r35BAff2bTnF+ILQeciomAt5aPmWgqfj"
    "jErjaSoGXyCb+tHbHv8aD19gUCo6IwwgNsVZ1k9YNraaXuZJ4Zq/+pu/+90//D5ndLK736lr+Kfb9TcbbrnUOw+YwOYEBBUVwNP9"
    "k33xk4ZHFJAMX1JKRq3uwMlGcJ8GjYCY9oEaV3oIdNb9+/V1d7InACHCWascpdLOLFvZj4ET24dqdrlnM3eZunvf2JvFBgskZNFr"
    "8okAe5kMwIO7tx85GVbhb+rJSxhfBqmA4d0bFELa6FDjZ6EVcdWi+NhBOKnww4/q7oN1+142zqDFK/xgmpOOl86nsWuMpPWlhK8w"
    "MmpcuqHI2OsNoFboLn66jATVCLonKqerJsMh73Q8aatVC+3mb375Hz/+DX78j7Bof8SS/8PHv/tbLr8P6AedTJNKvqm/3Dhabm6B"
    "yAC3/S6qxp3ylOHmafbJV7G4o0MdA8v6Rc8m05yHa/hiqfWN3D+6Hf3PxRMvYyU3Bzzel9PWoH86pd5xXYdmeZpWtnRmHV7Wys9O"
    "DGBIAVkCEmrT+5vkDema3GWk6O7VF0Fdz4uAMwVR5Rk4KMctmDxDbhzaCBebp/q8aj7yMMXxwSp526p/BkrAUrT4wQfvO7zALf4V"
    "3Wnd/ftyS3k1W0h4gIuJyfLsEy6qISbOiT6nO9FEJPksPNEmdvRQKaAXNomUCzNt8Vuu6DXdcTm1h5E/P9yCqSntLce7XD2h4JMr"
    "dyEN3ltrZlXC/vZoAZBqDam+kr6CxRZtdKBl6/q2eExPzZ13tHNsp6iSeQHyYTB+jVglc++l1hszc/ZI+gp1I16NcE1SVZPfxZKO"
    "Hi1uh1tD4EGidrGTDM3A5Ykt3FoeouktjFvjhT0GShi92xRS79szd3+RM2609Pz5znz6Iv4VhnKcTS0VPANM98VZP/xuySGwP7+9"
    "v3TWQpwn3t12EEYAU+MbYQoamVC0RZmy6bx3q/SsGevTKrwdbGAGm/sUJDqPL9pexxH4dh+CLDsG79eqAGvkWbmr5eL1AlQ04kPi"
    "dGLZHt9aBkYG9IvNxjdstsKsBJFMHY3K+KRfwbRy9VqcgAXAVxhpt2zRK1/56MCdecpf2Xrmwl5fv8G0QRMD2SaG6cB6UCeavycr"
    "ms0Mt+OIrbU/ykje/Ptf/uePaSn/3VT+/9ZU/vEH//jvxvL/o8bS5vbfzeWfby5hL3/5n3/38cd/+/Fv/2DJXxtEuz3WmHrpLSNG"
    "spC/gCm1e/2IjWHft0G1K5PV4L2a1b9omvvfQnL3faRKP/xZXGzv1djavX5ui+19mVy7xV/H1/nLGF7rxTR+ovdjfu36iUH4Pkyw"
    "XZMb/30YYrv4j/XA72SO7Ys/Sb/4FzDKP/jg5u8//vi3N3//m1//fVFixipBudSLVzXy6Rhl95WK+Ztf//YPv+e17jQ0BJXTe9/T"
    "tWP3xFoOMhlrpYSi9W9kKjZQwhL9kLH2RlHktgoaGGM/OBXmxboxWF02Pnd+jH2OpgcE5a2S6WJmtAxPK+RuVcggKWkXWBmcetlK"
    "EWnb6md1hssNkoUZlbDp7UT1yqRnv/KNMwSNqXizy/54RkUTvQ8f18gQVDbnXuxciVX4GsNgH2WzU8bEU/iib3lBTJRzG7+n6Zc4"
    "bOtEJYdGFOWJdezYu6CWL8JPjLifPP42WgkGEuXm/mX9HQFrZDNIWh9VRDJG+cb8tKtxMc6bS8xCCMKmAgWpy5FpbbiKyRe5tD6W"
    "EEcXv2YKfVDtNQrRViwBTX7k6RJw8/t6WdastGxNbzp9cQcCiGHn/Uy/pAvYpTa0mpMrCHLCBE872DIZI4lCoYCNOlaok6LZBtn3"
    "oJFMUTqjhwwz4AwrQAwB/mMjA4YhcilYK3faEvEu81rz+as3NZTCJEYnHjDXTjO1DTqzyN4L/HKyrt1XsK+/w7tgqG/W3bGyVaL3"
    "ZmJUPMu0exoHNVCxh0QaX+W9bnE8RnWsACylOT2LJlSY7JQFQwTk8tjUIxNmQjwKxNrCKncsOQL6xbhTeIZaRRS3LjCvWKdaxIb3"
    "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"
    "RgkDoyFk9SY64CvL5d+UpGEI"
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
