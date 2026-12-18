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
         "记得": "notes", "记录": "notes", "状态": "status", "退出": "quit", "帮助": "help"}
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

    def opts(self, sid=None):
        st = self.st
        sid = sid or st["scene"][st["pov"]]
        out = []
        for i, o in enumerate(SCENES[sid].get("opts", [])):
            key = "%s#%d" % (sid, i)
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

    def c_choose(self, arg, reason=None):
        st = self.st
        if len(arg) != 1 or not arg[0].isascii() or not arg[0].isdigit() or len(arg[0]) > 4:
            return Fail("choose <编号>。look 可以再看一遍现在的选项。")
        ops = self.opts()
        n = int(arg[0])
        key = "%s#%d" % (st["scene"][st["pov"]], n - 1)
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
    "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"
    "ygeLHDze8vzpl83tLR3ftHZ6Ty8tT5R2zu8v94O7Ph5umX+w3s+/F0/D9Hrp7Wyl76a0PxGsZ6El7y+zQerQPVElkXsaRlDO36ko"
    "xfLp0LkeSyPQUipOSltjwf6mvhc6F78V83sI+6Vfx8NhZsJ44yYu58KZg9IOZ+5e+rKtqyu+Rv/ys48+aQrWj8o9Ezp9Wkbycp5a"
    "eVU4ug9DiRc5v14+GAiyPdA4osuHSsN7pbfDQfICRr2x65P7+K174bcdnV/V7sh4pkney10/uwh65nDMOVGooMI6tGg4cVVJLOMh"
    "Qb6vfLFUWkyEE7ecOjZxfyfYHy2fHeJkwM4OF1fCqbHKzp6eLn3pi+aubu+lOrtK7xpm1/TRrz/9iAfZjCSZwqPwRRlO+QDTmvtL"
    "YqF8N4PJYXQ4Izjx5Y27ykKivNlTWsljDfDxvyQW9VVdbV+0N3gV7n6QTblXlfZh9gzodobzp7D/KitXpfk85oS7UCqmoIaDwQE3"
    "ic7Wrtbmzmdf+k8f7a/0bUOyVKbzeJauIddEPAWeu4ntSgLXuie4GRcLp1cPM0wVfAWLyWutx7aYuL9KuZe1tH4NI6n+2caSVBbf"
    "BBewORYgzCrTpzzJeEG+7764V8qv8BzKgQ+nl8PJZGVugZOW04B3h5N8TZDcC5JHuAXlg9Xy6tvKzomxqeX1alp4E705gjmEF2O3"
    "fvFxE4XO7ZbI6TX1DP92Pc9f/Ryu3hgUoPnnb+ixOAlVvjjA54Me/HOgVNhs+sWHTaWtcf3oL2GopGCvn8KID/c3Kj2voUNgVuEL"
    "vENXwxCE4UgKthLOJJ0elQmZq0oy60bd9fLp804R4W7g7uU4Au6FGb1jWPqFYXgMKjz1L3rKYEyWdu5KPYcwZM06L2TFZSzgGuC/"
    "XGEVr0OQkXNGlvsD6Wz1L7X5AOWIGHbYJDh1OCa8tdNbwSTkLX9F+QKb93iad1oMSR4ZOZxYAPz8/iYbjq9DkOPnVQKexxu+Fyx5"
    "K+n5NJHtOOqQqWqYhBM4a/DtD/3RNn/9NfV5zYCbxIccwtVWqcZ5q+t52IfR4PTh6MFGgzhi2EAOUdifg54w91YiCtivIH+F839f"
    "GAmueyHhESsIs3lK+NvF8lY/noDlMNcYQ+oUtfvwl/G5z7/jiGmx0oHiBopyhtTAgPF2/FDHr94+1zo1BlMAH8ARxLtUoPHy4uv4"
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
