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
    "eNrsvWlvXFeWLfhXCH12om1nVjrTKBRQSGSjqlGvXuNVoruBSkOgRcpmWiJVJGWXu2AgOAdjYJAU50GcR5HBeYrgAPRPyeS9EfEp"
    "/0Kvtfc5554bA0XbqkZ3v5cwlBIZce8Z97j22v/x5A//+Id/+v2Tz5/8JZEq7e3dX/aVlnuC9dO/JNJPPnryz//1D//4O/72r9fJ"
    "sGc0TExVVmfCxdG/XmfC8+EglyoX3t0Xb4LxTDl/GNwN/iXRW5nLhdPnQe7gvrjR9G+v27qbSpvF4DqBX/31ehjP/Iff/9P/iieG"
    "maH74vpfr+f+2N7UFE4eBvvTTf9T07OvOzq6Wpv+tnQ9FeQu/q6pqSkYzdxfJoKFQjh7oD8N5gtBfg5DCAZ6yvnL8sUJfsinvOjo"
    "+Kapzv+CwWxpIY2nVHqypZHDYGG7NNevT+TX2ju6W7vqfE0/Wr6bvb/cLW+Nl4ePOcnbaXz5vpDmN7tbm1/We2FlZun+OstPdH3X"
    "1v3s66a/Dd6mMcgwOVXaOgzGrv/OH11yKMyu6gv4lT91vO5sb36BxbB/a25pafrbcGoIS/R38tDu5u7XXU3/10XTl82dTR3Pn/Ov"
    "stT4//bW7/iZztZXHZ3dWMjRwdLEEd7HqVxsB5lCaeKkfHBRXtkOBgfC3Oh9YZ2j0M9jGTDZ+4L5ULiyFq4k/9geHuTCvZUgt1u+"
    "fRMMbGAl8SndQGzrH9u7mr9tbfoEI37R0dyCvwT7M0Fuqnw3HxQ2cXI+aSoPnTT9EtuPTet60YHXhEsb2BL8U77R3vrv3U33xZFg"
    "bBvPLh/0lIZ3gtwhTk2w5T7U2dzWzg9V5reD9Z1wcSPIr+onMIbyQRGDDYaz5aHdILV9f7dYmpzlOIs39vtfNj/7pql8NxHMv8UX"
    "cBD/l//6j//89A+//z/+wNN4fBIcXAXHl9jc0u40Xn5/mcI3y6M395c8OkEuUyn2l/vnZMJ/bP/zwmZTcHFc3lqrTPSEU4c8UbmD"
    "8E32/maB6ze8gzf8y//+j3/43T/Yd/w5MYH/mv6jvfll6w9N+i9+6A9//9/w6/948qrjW3yqrf1b/LDrWWt7K/71rKOzs62lo/PJ"
    "Dx89+d0//P1/+xd+kB/B//E5+Mj9zTK+0N38Ff6OvzS/aGvuevL5vz4Jk2NPvqjzpI+evOxoaX2BH/3j//aLj3+Nf3d2vOAnyod9"
    "2JZgbAY/etXZ8byNP/3X/3jSjd3hrzcHK4urf0kkKsUxHFWKgIXdcv72vjAR5Pmd775ubee4nr/gWP71SWfr8xetz7rbOtqffPHD"
    "Dx+5B2Epw2FsWgInqJzqxTG8v90KF4Yrb85Lszd4dDiyEeTW6jzxTx1t7d1d8aeFw4ngCDuaCC57gyOImcRfr3P858J2kF6v85CX"
    "re2v44/QI18+3QyTFxzWwi7OVSUxV+fLXR0tzdWzOeB4cSuu53gi8+ulvv2gL1fny1+3NndXDT41yW/e3JUmtjnm+fng6jTIpuq9"
    "ubXz27ZnrVXfX+yrzI7im/fFAfylPHIRDl+VV6Zxze8vRyCHw/yZ96zO1uYWPuv50+5O3Ib4s0TcFSjibibxxN9/8ise8NJWERKi"
    "znieNXe1Pn32AtK6hc/5Agf03196xzI4zIXFlbonE5/Dh9uaO142t/tH9N9fPv26A1+OTujv/ssvPvk0OqGV2d3761PI0vonNJw8"
    "DRcKXMeL4/viTHg5UPdUPmtte1W1D+W70fJKRvZ+Tx+hh6gy21++GyudFEvFJSxD+TCJR1PojB7UO1nN7a+bX1St6sS2nipoqiDf"
    "E30rdgBvcsEij26QmYYMqv8hVXvh9EZpWy7PQQ7iEiemMjRUPt2v/x3VNnxwvif2djdmyJK2bt1C71jNzlXWeaxKk7vlTH/lcqU8"
    "n8blp0C8ORAp0FNaHcEPvSc2t38vmxEdMuzn6y5dkY/8n79slZ/F12lvIhjNcqTZ6fDtYt1D+6q1SpJA6pe27+6vlsO+A3717iwY"
    "KgQ5SI+Lug/4tiO6QTWb19bOX33klntqIdyjuAtG9yrT28FoEhoBN4oKAnZSIROsHT6RY9/lH/t/+S+/+PhXcmZrz3050YO7+US+"
    "wT/kg3XPP3T6C47n8+7O163un091aP9qX9IUHq9AbkKhBYUJ1WmwtUqFO/w9XMDAR6C4qLhh8BTuYGrxwAzsN338m88//Rh7eX8J"
    "VZXBkKq++8f20mwRgqCUOg8TPfzexXFlAieup+aDeHc4DOENg4AHJFifuy8MUoevZGig7U+X766goDDQ8lZP+W5IvvSXRAbGRWk7"
    "W9ofxg/+ksjKnjz5n//+d38QBff8aUtn83dt7V/JwsI8416PDOM/7G9pvUBlO39bKlzyEqzvYE6l3qvSwFZweRnkxmAayOSGaSbY"
    "FSofLHLweMvzp183t7d0fNva6T29tDxR2jm/v9wP7vp4uGX+wXo//148DVPrpXezlb6b0v5EsJ6Flry/zAbJQ/dElUTuaRhBOX+n"
    "ohTLp0PneiyNQEupOCltjQX7m/pe6Fz8VszvYeyXfh0Ph5kJ442buJwLZw5KO5y5e+nLtq6u+Br98y8++awpWD8q90zo9GkZyct5"
    "auVV4eg+DCVe5Px6+WAwyPZA44guHy6l90rv0sHABYx6Y9cP7OO37oXfdXR+U7sj45kmeS93/ewi6JnDMedEoYIK69Ci4cRVJbGM"
    "hwT5vvLFUmkxEU7ccurYxP2dYH+0fHaIkwE7O1xcCafGKjt7err0pS+au7q9l+rsKr1rmF3TJ7/5/BMeZDOSgSQehS/KcMoHmNbc"
    "nxML5bsZTA6jwxnBiS9v3FUWEuXNntJKHmuAj/85saiv6mr7qr3Bq3D3g2zSvaq0D7NnULcznD+F/VdZuSrN5zEn3IVSMQk1HAwN"
    "ukl0tna1Nnc++9p/+mh/pW8bkqUyncezdA25JuIp8NxNbFcSuNY9wc24WDi9ephhquArWExeaz22xcT9VdK9rKX1FYyk+mcbS1JZ"
    "fBtcwOZYgDCrTJ/yJOMF+b774l4pv8JzKAc+nF4OJwcqcwuctJwGvDuc5GuCgb1g4Ai3oHywWl59V9k5MTa1vF5NC2+iN0cwh/Bi"
    "7NavPm2i0LndEjm9pp7hX6/n+atfwtUbgwI0//wtPRYnocoXB/h80IN/DpYKm02/+riptDWuH/0bGCpJ2OunMOLD/Y1KzxvoEJhV"
    "+ALv0FUagjAcScJWwpmk06MyIXNVGci6UXe9fPq8U0S4G7h7OY6Ae2FG7xiWfiENj0GFp/5FTxmMydLOXannEIasWeeFrLiMBVwD"
    "/MkVVvE6DBk5Z2S5P5DOVv9Smw9Qjohhh02CU4djwls7vRVMQt7yV5QvsHmPp3mnxZDkkZHDiQXAz+9vsuH4OgQ5fl4l4Hm84XvB"
    "kreSnk8T2Y6jDpmqhkk4gbMG3/7QH23zq1fU5zUDbhIfchhXW6Ua562u52EfRoPTh6MHGw3iiGEDOURhfw56wtxbiShgv4L8Fc7/"
    "fWEkuO6FhEesIMzmKeFvF8tb/XgClsNcYwypU9Tuw1/G5778niOmxUoHihsoyhlSAwPG2/FDHb96+1zr5BhMAXwARxDvUoHGy4uv"
    "4+eHPfiVFc8qLruqRTOfJb6GHgxsJqaKiwZpjwdZYx736+i+8A6WXnA3zXvz2ee//DWO+HxQLIg864FRXj7ov78+LK/A8xgIly9x"
    "GTEmjBL34ePfQmjg/3/5SZNuvycZur6pMyYZTTa4TQZXx8EQj0c4cws1G8ziAqbKp6eQ2XSBr5fvb++C5A5+olsUzoxQNuKGDWe5"
    "vSJRocaa4DtUVs582fplR3d3TEfKy8PUTXA0XBnKcGVu76AAnLqk/4A4UmLW6PiRIm/cxFFpeCgoTIc7R3DTzRfpne+W3yzixpXw"
    "sfG+0ptzLiOuPaIEBciCE+yZ2i5V+w6JI5YxAiFUXhtXIV6SS7uX4504D3hJ7eM5r1edbd82dzs7zRw+PEbO0SwuC1U4lII8jIdI"
    "ZA+eitMUXaLuztbW7qfPOl60+Or1fIDaZeIcfjGunIoQI7vW5/AC9/3/8+uO10+7vkb8xhe7sPVyE1yYg9NwaRTnLujNwrCno/1u"
    "hv/cH6W8sKKyMnkXrg+Ub68YzHN34YBnyizkbSJc2cAHVMnieIYLS7jC5YPNyLLqiElQdVBgGqruVCFCmYyVX9iuzJxonCWcHQ/W"
    "d/HPyLSJSxTdI04EjsnGPk2hGscEf8I3wT/hmLjnvHrR2vJVTKbjzeMZfR40cJgZU3uV67F2WFk6obY7y+A2w5rgtYbViojSxZFv"
    "eKkb4e2UuHZczMFZnBzdGvVNsPHlu7fqktxfLcHsUCcF6+ke59wkb8KDh6U8DL8Uxqvvx6N5ji4HgixNSp0Bz2WiJ1y+wF42WpTS"
    "QB7rouYPJzefpu0ja2S25+qwnFvwR/Oi7cX3Nasf9m1SY4gkoLS43KQFNLCPex6kZ8oHB5gSdcWEGkG8RXzFxhX/KUYnz8pWj7mJ"
    "3sFt/q7m2KrxpjYsZIue3ODuHcPTMg3dMv8g19X/eLeeayq4xVGz11i+/juuxcWSr0B1NfXgc25Dy9g39Rv0BkSvk6sAs0BvQ5Vw"
    "kfDcExNBRSAzU8Ap4JihUiCPRzbC1AaOAF8Rv3w4mfgtAg46TZUbiOBEKuVFc8ef2lqfdrTEBIUM+r6YivwdWMIXS/S7ht+E6XkJ"
    "AfQGuXci8bLwypzIVotKVjPttuXL5vilMavSd6kr2sB6iU9fr7gzofDyJvNZqjB5oK9EcXp558ZS0LhcJ1+PPjOeuhlNZTYZbG3r"
    "CdEHweSWRcuGiREYwm7Sui88P0PLNMvWr8M0zVmcJUodMaUp4Ld6aE3fJnxD2W0ub1HvGjSNM5RhgEUCpjm2UjFfYG/vk1/hdji/"
    "+/5qEbsaYJrZCy59bpeqYP+2dHPM8GPfDZRQONdbun5jfRiYBrxS+9PONNC3atCmxhUr3yAuwZQKnoh9di4FfohzVelNlBiOz/hR"
    "gCa3QzoiiDI3IhjVAWNhvRA5EF9NiAhGKgupiZgMNFbpej+MkcpupknChyNL0IB4sItXSHRNLUq+L7HE8JjaGma81A6yAdbZ4dBh"
    "oGAM0cubn9dOHpZrmB4vFRejeTr/SB5YvltA5Aw2P0I5tIDdgMVVi4btDBn8NFgfCq4LSCWEOES5g9LpVpjYCJLn4f6qG03zM1/t"
    "ahQVT4NJ2eQsYdhY+bf3N29MXCGX8tZH74COHfa5yHdrStmtwNnD3/Vw8BwiCWWTasY1//r7mkHg8aK/aalRDqvPuj+tZhnNt+QY"
    "nD6ew5mDsO+knN+Rj4mvLJEZZ70962jvjs/TrOnKBixPvMKLPOC+6fRhOPkrYMxpSeGZ5AG0Ae4wgqpip3uXqhsBX3+H796Wirw/"
    "1ALxXcVlD7L0LZAZMl7M5TDSTThqqt5UzzGGAgW5B8d1Hw+JHPOO192tTzvbumoDG9C75TuaJ6XcPoydJrkupWJOHJqYW4qnRSdc"
    "RZHEnqYZNsD3PvmbJgqh0RHKkr4bmj69a0wqyrc1xhwJ39b2WJxAVQO+AEXgXGldbii0y7R3vTSQYsNf63yDaDJcBzqEycHK+JLz"
    "iFU6qCajppm6gjGs8k6Vk3OZo1BMa3PtMsFAFe+7jg3OXZ45UPOhkqC1QqULKw4/lOwAo3m034vw+2gyWYs5CungmRdLTTagowFE"
    "Gxd6+ap2MBvXWBIq8ouDUs8Bn3M3y3OwmBM1tw4/1D2h/ZPPOKWWOq6raheVwYsb4fAt3oxLqsNnrORqSeetI3IGsuYQI5PAuD4d"
    "dZZtJcOjRT2Xot1y1qNHi1uRhDfIBDy3QqLhuLrlM4bQwuFhaBToCcpmz/aKrk5MVRorsTjLBOU2YmoIYk3Db8KzRa4MatRdXxIJ"
    "tBaJLHa011mYcPiOgUMxScOUijHebVE4iPTdXxasGFcBjmRu+SCLbDN8RXPkcpDwI6oEPM+0uQXZpAZRq2B9KxgZUPs3PO1B7KPp"
    "d//0i08//fgzKjuRqbhyzEkvJHnTHh3EQB4Smj1M38GuBdAAljRfImJW7bf4AF/GJP3EWbh6oC4oQmb3d3mO67/84Rcf//aXn9A2"
    "OV0qn67pO+m0ZgruUBo1MFJktm9wj0buo4dMXThwEWQGOHBE5LCzPQe+ScKL8fRlc3dMiphhNfnf5rjlq3zneMa/QRA3pflc7d1x"
    "N4tXWIEZJlxp75RkLSItISYP8nJq9XDFN66xanr0XUiMSw8PGbaoWKFGffUgclZAMEtky6FbNkhQvt1PSahX1tbV1l17z4gTOMds"
    "g1Ha1BLe71UHXR7NKKqRGvvDSCFgp9wTn72uZ2QdSLgcJsFIEoYrowbyHMavkWrJDpUKW1xQatIJKtn5U1oOySMXNnLBdF/yRA90"
    "yQJ9rASVMGE+qu8ET2A8W/5JISQ/MTPiJYCpO+jLnu+aY2sCKYwcNSaLKYthZ1aA6hEbk1nBPTDnenpbjyKwQJBq9ENtQF0M7Q11"
    "4xmTyWdoVwxmw0zMZiDeAvGR9pjVIBmByuQCbDAos3IfPVSJm64jY6S2CbJDLoDCkBPmtHGD92imCL+F2eJWBUPQn2tODg+hSBtJ"
    "w0JCPKsylPWuxZfdzS9igWm4996WmsWQDQR2SdU1I0KpFP85nC3lpzmYPC+OKHAE+vvxClxBzAtSlorBW/sXHd992friRcxoOg0P"
    "T+lL3OVhfFbeULdStQ8PYb11HXAAS4db5WRGAoEn/LnxHkfcexGqoCWUTYXprJfVil959zLZx3nCjzauvRXftVKF9ks4ult6cwGf"
    "jjYUQg3MRmeQKsGayqJXu3fhWqJ0usrohiKCOO3Y54EbwoWnjDpewQMVRQUdgYy059l1vG7vft7RFrP15CEwuQEigjUp/sCwOQej"
    "svRIyd5cqXjWI4rwKc3NoxUaVyvvdDAwACFZdDAmeOlNTe1ESuBMsTJLYx7KyxmMjFQgUrO+CxPOJCj1NrUiVNfxXYPRMr+EKzl/"
    "S9MgN6XiSYW55PLoycAvRE6QLrrINQl4ZoJDROV2K4lRyfTRD4lE0IuOeDJFjSk4zEl6UJRZcl1djJEqwaaJcCGJLACWBVmmibx7"
    "KNLJseSnmQTUgV11ysv1KxP2tUEQLpuoIw55szd8u3BfnIIDwdXK71AY4OsCmNPwCi0n9TDy58Eo14CZQSz81RIFfn9OL4tbXRHg"
    "Lc2x0JMKanmrgu/wk+DNrgaE3d5Zt+FVa2dXjY/C3cDmwAVTVXK9bPyoq00mWmHKiCKj3MgeGn8se8iw8ciSeL4pbCYvys0kjG9g"
    "lmAnI2zEoMbRQHg4Vuk9Q3w18ihet9cdQvLQDYG5tGE8IKMZ4mBxCBddUo18knH98GEZF9xTNVoVb4dzGR71BvOn2FnnHiKsBJdH"
    "QwUUFap1k7u+m2pwL181+1azziNMDyKpgARJOZ+HdqFGHBkHhlGEE4fEjE1q26liqGX6ssalg/47DW7eQGNDtPsWektrNyB78dge"
    "HiABFT41mF8GXq5UOKt6MCYXLJ9FgZHVd6E4/2JrThw5nzLIbVLeW0NSv+zfOnwAMkizI5FURnDz6bPmmFzWgTV98uvPablZ3wPu"
    "0P4m/CI6uakNl1eGW4idExyhKghCghD7zZ+rHcFwEhyi4lSEDoCYa6kxJGAEu8Q5tpoWPeFrvXgp8AA4ecjHI8GKuy4fY27ns88/"
    "/iUgkFNUy/A9VHkhWX9L35m//XUTIwgHRd8e+wqI0K56wXTKj3jEi0oBchvB5NQbzqFQ0CvqMAQayDWWicalsdKLG77aa+kA0rD1"
    "VSyE7PQslys3JqbQgn3JoMkICGTYfx5MCaOUMd+NKzE90vythCvV8KGfCwPSGnEaYBaEkoNmdHZ1t8eFtm/IyXpJKjzvY2bwICpK"
    "SZHzY0sLPJ/zd5yAqBiMRgHC1qjD2/7ld7//598LgsWhLT8XpFGnvPbsMCimiNFVNMGTCGuU7aFtqnNNcuoq1cPUWfn2lnEPMdeI"
    "Ow0uNpk+RxQDdgI9OVGPiGJd56DteWPfLJbmB8Pju2AVFuW45NczbmZ0qHHDL/K05zND8MEtnhUxosSSXl/MiD+qrA7S2Icgujot"
    "3xS5zDkTUdA14ttsdF3NeVjDOI+S5+L7AZoJk6LVRsY1sIfVBIqFCRBg9RZX8D6E6+3UDm9obOZOMEFKMYunhPaiS5LI0UkbGJZP"
    "c/UFLlM+XzInSOLfwcA7WckUsxESRDaTwa2pJMapkqaGKMzXmUWgI41o1SIDYwJJNZkpBtcWDonxQip9ZKZ0dMIVHkGWNCdvx8Ng"
    "kFI9SqhavyqDClNHoQudAfr1lUjAJ25q+Cit1kKehnYPF9dNk8LkYhN3WZMWRCEfGBWM5UNohRmCfSoaLLFap5Hu37gOjnoVRR/k"
    "EPw/MZu0fK22W4dAQgiVNAcRF89bX6wCPvRVB37J6/tEMHb0cYuTjCgdnuJISWaMX9TBYaD2K0BqteCC2S8FyXeEfo8U+d72Zy47"
    "WoMgxR0RL0Fgd52aNMCRwSrrlsq+OVSteKs4vLp44iYyzsRIvjV44FLYrwkkhuaYJkRyY6WJJZUJOkgcUL2PjNrAhDw7tLN50fa8"
    "231MQ6cmAPQGqft5Be389XpJd9ifIIJJne2KNHQQsy90ZjyvMYhZrwcx63UQM3te+XGBmgVjq/oq+RnsW8nmRvAz+Q2OI5wU5Gdg"
    "v5fuihSh+2sqAzXKy3sL8Bo8FMwFMkEcdnXUzD4jIS2hEIkEmgvSeHYCdzMzo/GdJ05SpSoBk41Rbrjk0FvEtiUUFILBC8ZNELd3"
    "7j/ZQjH7dbjQhmWcAnFUIWM0qwMRhg+U5qc0eMPj/nau9G7ZYgyJXpZFFAsTw4Ww7WyWW1ALZqbv5KE/ccCZtl6fYyzUxjb1AlJu"
    "ICC7uMqT9/aceDak9A7pkOKWyBnDu76k4Q5cLXG7byVAKriP24Fg7EYvO+8Ikn/6EwB0VP1JMYjeWVizbR0tXhpdlAbGaPOzVrG4"
    "O1JPt+gt0XSWgUVeLxvYZmZYs/g0925G5SC+gVkPtKEGWRzg0BgAE9vEXC4ewMGmYyEQTBt6Z8aZcA6EdBFlh7+JrZHf6lkMFxY1"
    "WA3wHxdu+F2Yy4WLd576QfYASTq5FogXUrnM9uMkasQcK2RPtMrzm2XiTXEKCozBsLgHwdDhA7h9VhbjyDO3MXEOMYl946EehXm8"
    "pGkXU9aRR35+hhlxAvCrpHbV0lnonyQoi1vISNSRrXzvYY9Ldb9PTlgMZyQmbPQ0OVaF2eShj0M7ZSlMhELvgsSvgqtzKozTU6pl"
    "mYLTTrIV+BQDaILtZLQ09VaRnwblh5RzOmu2HfU/C1nBwDAUE38ltBnWhfBInKfbBDc1s6uRQtWZbh/iSFMoQmdiMZu6cxeeDSBt"
    "4Ja/u+NV2zMshl2bj8w1Reihm0UQrd8BMdPcSdQ6Vu3buhf6Rdu3rU6t/I9V5Y35S2ICmqc0Agsv8ZvfNAkiLyfW5qTg2KNF/Abm"
    "cvX5pGjUpcTpF6ffoH1V077vnAt0ODrkjSDC3J/8dKl4xxAzbO9JxhGYnMeCj5hstF0s4mPfDMBthyqnELbI4dJE0Rg/gBPPH1uk"
    "umpCPl0Ch3CZ9TcOlRxcXSNuEczvQ0JJjk+g8/ub9pUMEBxO0TrUIqXFlVIB+Y4U4jYwswDJg4ts34T0FrHN0BqXO/i4s0S90y0r"
    "8iGO9n+va1l9pj/79U8/01WeH31xpORhqMvhtui9h4+4ANWjI+6CHbyixivpUeeOFtlA0mXweV0lcqY4TM8G1Ay+94PHYNnFldI8"
    "PrduGLBlJzMgcCSaxxHAOirmJDRrALrG1z+40PBnaaGnNAlU6Yy+7s+J2ZozLFP+EGf4/7eLVX1If/tZvUNqTqGWGtA/F3eFI2os"
    "XN9zsL2DKWUN3sFEhM0raOBFfnQ1Q6SoiGBTT0ERHe625vtMYMVD1plsyfBQmChCatAwQ41uYbDmQMlQP8iB+n/bJM1BoJ28iiK6"
    "Ypjao8+0BXDGHXQ+RF7NcQgGzhm1EH9TkW3y0p91FrQ2JFaSUt9DZZwHOdHcvs7Aeaj0P8Wl1uIQrtFYyndnmbiLl4vEDKrI+9B8"
    "B/xVtetVq0hNiYaVXVkJzHfcQjinDmBv1pPGiGQg4CJoFc0DxTPeKBiEQQnSlbOlMKMHqmr0m/DBjufwZSpJujAu5MNMUc+CuhZW"
    "9BCvJQ4FIaAw6pJzAJDxeuc2iAKGgyMBkprz77bnZ1+A/7GXjfcyLpI/+fjTmEz+z93r2A0XhC7DLsben7918Z4n8WtryiG/qHvX"
    "1bj+IS4TzDmwYVFWSGoaKvJ4JMmt5RWaGJOohEDt6jhD6u4jJhmmZkzgHQhssRqDBabaFVdprUPiIQBMB4QF8Y+RorE9D49KS0Ro"
    "UyBraYXk7QWc5BS3qWlF9CtaaI5hbEiISXoZhBhLYc8d8NrdH7NOH+IG/XewcuYq6K/htEYaqSeH9BfCP4h01egl2kMjRVxvtVcU"
    "Tc00gaATnUyrc1DVRP7BBloRI41tFuNanyB/1M4SaLsLXrkg7xiMOISrEQi8y9cIAj9+WV5FRHMNyBG7sIRZYOAe2kf2jFgaXWfN"
    "pQti1t1tFoEgmi0FLwifSpZqmpQq1hww8oSxBLwtlwxAACIOEyAaCsthZHY1zZwakKrXCbvwmmjQgBXNlJV3CAa6x1ZFngTkesgC"
    "yNFRE5C0kldfQvl7Y2C3zAsgYgEvLtVvsP1CgiKuGGAgm6bcJbeGcWkRt8g7kCvQEoahfWkCW88ogdzVsLfsozqXyh0PxZchXwyR"
    "aAPq0ce7OzpevE+9sWbePQ3o1OkepkTgESKns09ka6XnDuvogv88eIlxnL0qm+g97zA5WEAR7Dtw5ql1cPLlqugWWUgaVoaftf80"
    "GktvKkPriJ+jNCemFzSgG3czwEKEHUEAxVah1OSNBDGB+H6B5zKXRb5L9l8JjBhUDHvJXlRauC4tzjud8lBsW1lHPkLyM+J8qLN/"
    "Nl7M67U+pRwmeqFEl5GyhSMB/OFwKjy+xfmiBOs5tEmV+kwpj34tVWEaKZmLcGeGl+XoBiF1ij7APADnEglaQqQWH5DMnlrbZXHX"
    "SjejQWGytMrklBea02Nt1hzWycI1J4DraAu6IH+hnokUH9HPpFRPVwXwTbpYgBEm+ovvmsyCZJmrT3ij2HzV7bAsFpJBkVtnaUfm"
    "JpgflKmYgo3jOcC9ia4xuGhmEjXv/+ShzXdKzWaa828ZilxLhGckETFUJv7+Rfv1vu8SnLYvaxWLgOvP/Q/XiJIvPnqv9tVvEloh"
    "j4ub4QJ1TGty3k/qwXyFkkSkNrjtIVZIUEZcQJlm1ZAemLDTR996mkjvs0J29HrQJBUrEuhZGL7w1Ojx3Rj7EBdVv2IZ0d5BfPjx"
    "iph8eHhieB8S6coq1CkEEwc48cKLlgznpjTOS7QfEi2XO2DdAr4pHCDQszJr0HtVVk91kN2svNOlyOlo3Fsj0Bp8UTNVA8vllb0y"
    "gBC4M4bzYxdvxjipgcHrNIAIzqEW6rGUDSbUxQozauaCfVQ7ErFizTB4uAcmw949mCCUvnL9+S6pmeK8kY8/GwAjlyAjs6zvJhBn"
    "E1/U5BSvaOFS5UPd14ktYl+3QsAClcnkrGTc14PFaTwfsoj1DMR3DyJ+Sh0sCXjP9aBdKFh+Ts3BYGpfJ5GNaJHp06wtUZrCIJFS"
    "gCA5rkWHkEqUaUQ3EJRGEwUQyqFhH8ZBy1FCUuW7G5VcrqC09tXqVHrvxg6NZOgXSmU3Xq9em+BPdlXCK7icIJHlK7xeZWtIiO6o"
    "pvRgWbFqKLeCoVhxzA83HISxzO2Kp2ZK05OsLr+bcYuO9K1/hrDcisigzN4arAyNIDuq+CBX4OKsaJ6Ji01J1Z5IyXK/gTXjmfIo"
    "BZ9Y6V5f/PjaypB11TUq5HcOSSBUdioI7PU8yGm1TdNvftWkQBnV/5gXaqz7kDHNAtvDQPnq7I+5nt6DfxN7sNimxKTInY1VnKeH"
    "9JiV5i95I2BMXc8QFQ/Qw9W+Rj1d8ed7bqV7u8ba5e12B7bdJa0K4r//9rnHanTUTgrisrJy58dlyfI3CWhdVvYWsb2hx1y3Rrsh"
    "pTwZRU1GLA/i9QeXN0iOq1/AmzE+EbwZf9T9il5m4gre3qO8vDKUCw8mSA6EqjchLyQPxs3IY69NtFS/dA/nzsN3wU1W/A+zhmkQ"
    "F0Zmq9gtflwbYGgA+nH1cHCt0frAvfhBwAhPzaB4FSILPc/anr4BDCt8O2qNa3EiMQTIfUI9xGJSm8Vt7uGgS/WThQEwrJFtP88p"
    "Zm+aGDXIWFx6EdE/5q5we5OHAiwwqVGXFMVsFVSvSkMxV8HMKdQF4rJ+QbR6AcIf6opDVPMJ51WKah/VwavTdP/o44EOcvYBNeBf"
    "J6nZOGauqSrDRa6uDMxVDiezLg7fOqvab5MYvii2KwDzBOs3oBpCGL549xTzpX8CwgYg2GNuoFsqm72wyzMx5IwahinWsw74p9EH"
    "klUpwErIEx5zG6kpLxCA3FMcDwHxA8Ta4njY9a6sFCga5c7oUdKIh7mMq7Nik/RaePouLR3hItC7wZs2vvSo2xqdEQkt+ueCcRvE"
    "eLZuSsOzwfgeSn+t6666TpgApjWAoB61/slHSvEJa9U25h55sV2QRktNhNw2KcWZVLnw6vWgUTpJUAY/9B0bvVW3ydLSfqQycc+z"
    "KQhOhCXcZ8GA+7AKbHzVWcgEPJS4MNa1h2PQ2t6iTnUrGGiRVGA9NGoHu/zfukdMnBM0II/g/UY9xGICkjCC3gHY9GOdr69ffxlz"
    "uC77EOERbytxjZg3CgcjV0uxlHCvgDzCEhG9igUG5grGNawfHGgBTJLvFrdIgIb8Cmpjj3LB1aSr2hfpCd//GqcfFeUOmakARimc"
    "Z+Uw7WVgONe2NW8N9lgYIqYiRx5o0u0gVL0BvH6I/uvCtQTiJMSgJbjITZXeHUjpH0UVAwNLI+qaswhh/laGRdiILhBiSVHxoodB"
    "tcshIozfQ/2RJFI3NcqkyFtrjSWC5LTB99tA04OeJvbfFm57PmOMsmq9X53gFfhgpvThdgBpN3siY26k44qqzAz4yQw/IAinychu"
    "CT02zs0bulPrXJhEn0V3G2YyVo1DnqHU++OP8W8uUwbQc2Ui8V6ag5QFd9M0DKpKb1FnKBsmj7EUYQKKq6Y640vPGDVRHSJmrBKK"
    "JEEu4h7yS7FgWfzpfvRbJTSoS4iG8tiIE81+429IZPAALxokrdSByz3kMdPJ1uVHs7f3Fm+qGkHEjfb+nKQlnY1npy3xmtmd+zsQ"
    "TV9oiSnBK5IkIhpDy4klFAtZp8mdn8HBBh8GW1TF/+Kq4FXbMEJcw3pCxru1EeS6NBbFm5JNxahQ/tiuK+KqCLVwBNABlCbs7GHh"
    "uDUQ7scnGuKNu47GqYhxJ8jL37/C0WLWLDJJ5cwSRyOtYpSTOxEtCFe1hlEOUkkYl8u3U/yqoHwdcy02xkuw19LOAfkjlHPK0Wsr"
    "npOOfg4U4ZZT1Nb1JKpKoA34UxKQNfx8UHVM2HmqznA/SI5CMykU0ORC5+n1ufjq7mssCANoNQS0tVq1lNIRW+ioH7VFshU1G2R4"
    "9MweGfI8kZJEnEihoEHlNmbR00/SAPLo9MQavBCm/Z9Iq+dWQN4cozXxhPmPmrvxpD2twTDqM35OlH+XXQjF7FTpEZVYkk8WDQXu"
    "F2GyV/tstb+MD4qNQH49JakTKEhsO5WgSbz3pgb0fA8AGmWAdUdcS+iHM+1R+gnhCjlvWL5CnlxsjHD88bA/guVPxDtJ/hJ6zeTf"
    "v/zE+7fuLosEcgc4ALWzVrUaDGzjrsL0AElv1Uwf2Aq8RIiwwLKz5fbB5wA1niGi1zHi0Qx9KG+pFcDlyk5ITWg0ADUnjTjWaIA8"
    "rZiqehbftzZC6Y3AGLj9LjeUtb90vSiF/mCemffiYWY0VVyZFPLYpd0xvOjJ+06ryWN9a6j6ohSW1Ky2tkQ/7zQplJEBZlGoUQyU"
    "kriA02ktsBIU2bpjgDH2281eTAMM3xqAUhEJriXZrj0mvoaTSkFtSBbff+tkaavkjfBWfVQFDvNhUWKpIWA+dUMws5SGGsa4OJEV"
    "Vcb+OnH4xYGIOQqc+HIfHZ2VBLhFM/MaVgGu9HuoOnDhXa0V12pWW1ei5ZewSh2qoyThX0OpaHmy/DW0KfykMLXM2lr4t1XFGHVZ"
    "4mPWrOz/v71m1qqzq0ohqC2t2iDiOJVWGyyIXcm4I96GU9L2TAA+dbyl6Nfu+WIzqvkvZb0zWvAllSlb6tjIk593fI9Sow9SdoLJ"
    "WpZQ61H5V4/HouYC2/zQ+gLDxteMvaNJB8NLWwdSTIzE9iKktnLgGZYi8bMrwPgUJsElqCUc95fH8GDvEUpl9fOR5tAld5p6y9OP"
    "WjXZQsXlk20RWy7ha/WQw/S1loZVFpe1tBC7rs6NHbTGX3EZGcBOnSFToJElDqY4xqwbIc2G/RRfVQJUGtke+ykPvTCX6tlDB5C4"
    "q2XcQJrrHKgbH58tDj0yzvZAx94n0QSOQ/nvql2ihbRmYNxAGusnvfRROu0xTK1YZ4YP0eNgA+WZjsIH6+yg0DHRExdXRDfoqlSN"
    "Sg8/4h2tUWEhTqeea3uE6cXzWnSj5Q1qtNu/8XFMThGwZI/Xt08LYiFoZYvo1EPcBhsiL1YBolgLi5LbODyND/KcxRpzE8Faj2Zd"
    "GFNB/vfuXciCbOZwaARcbT5xiSFYhsoa4eQQfo2bz4Cf5G708OCH5f6UJmXIZ4oQEEC8szemGK0hx5PreKAlbwR2VDanCFYFsxGD"
    "phfox8TYHrSdkj8Vx7QK2pa5kd4J00fMASa6BDH4JcQG3HjxcaDvB7NCrZxRxiiaPiNboLKjhS9MUhQDgwOSB1I6KDQwkiQjYHib"
    "KpbJ0cJY5bQrsRt9Z2ioJIrMQruGJ1JosL5wmpP/fPr6VbQ3SKhJGCVMDytBKse6OKpYfO7KTbZ0k7fnpYspmLpytMtPztTDo/Bq"
    "OChKPUEc/T5SJCN6ABlZt+YDS2Gt+VBrIDzK/K1rPnDFRa2oQmHcPE0rMtwl3xsiwsRe9NxBxKpLa8MnjWMzdq19mIccfHJgILkr"
    "VfhRowBk9PbHVUQ1gAbUeaCRwHKrNO9LtkeAza4TeqXM3SiOMSAChzfyrz6U3lIR8xM0l6OhltrseQZvZ/NQ3uIQsHCAHJ7rQ6x/"
    "lOVB4l+GD+jPOZSX/pO5U5iYFxuUGBt6RWDoEN0J+T+S9km01Z1DEtQwa6XY/0G1jStZCMangsmV8FIJbLLCeUW3xIyicFlHQwRH"
    "k8SYyQueVN0+4d/+wvO8QGhm+atrjXBfE/AQgvlEQWhyNVU/KYyBuZxclG6U3g6wa91UyP5iabt5ii1zdzg26CL4tcSBdF6yU4ZB"
    "sIBi3KLPw8xwuaAvWRwqzOAuDl7F+k1lB/5slH8CpisASg22oJgbY/BSgY+h6/Z9YU7U4TO1OYxVfjUOjTRAoSaV7VEiQco7tSGQ"
    "aBxZIuJTnmIDQR/oUngyybsYvi9Ur2iYPdaAc4Z+i8fHVN5B1doye4Gyle84cINYKIB25bAyI+SPIrCURpy3TnJEALLivBhq3uwU"
    "qKf53Jk7cPoiDyqm7anKD2TV9E9mPYTaWuF+rLXOgTpmMxzRpKYypSuNAVd5ES7CYXg9iIgOMmpOFUuV5BIJBjRdI5JTsX+UVoWF"
    "EvKzM+cak+cBWp2FDCDugYjRVL3rJt1oQHGoNLdkb4uTtmvVsorpxprR539vFFQwvGs2p+RARIIMZlAov6Jb5P8y+U5MjTF39j3I"
    "LBZbqd00E6FLix5oXCXwvYlcstmiiDOByzJKIjJdK4XM2SMPOq/O7veaeMwKXO6oC1zV8UUNO5eoMMa+Zo9llETYZhlG1RhdzMOv"
    "izy1h/8hfV/zKW++euCV7cfXJnVuOSLOZlIj45roUkEJ4R7guLK9mGE/RL2kUCXRoLB33boO+kJNPvMYLZ2QBBEXMbUR3uTDI4Ef"
    "ySYw79zzRvcBjgPVFeyCtRFD1vaBZIclEIzSa7HnUHiwd+LyujImeN6gRAZNkA32KZx2aS/K8Afq5faHebHEK4nyZviMPMVIl4jg"
    "QxUJTM/FaXpHRBWYLGepH8pmEcF00DvDxZQ6ql61pHO7lcul0vUObff+KUUuGcgTAu/Ip6691SSLNiXw/Dd/RpJ3aziVB1NiVdZd"
    "FRjW9l3zc2UmZ7g4raJL04YUZlNXxnkGBFZ50MQmDm5WEVBvBMF17/BfDMLjrraW1qfShI/0UAZx7w1EgYRIf/pejLKl6JVUGtby"
    "zSYPJnKlQl/IOBHx0QY5oUalJkrNRVYAdZxuvnbU3gBjA0djApDD1Q4W7Q6SkFcsGULWyOeFUaYOpsotRhwsFMra0+jlDV6ivL6V"
    "2UFUeJQG+/U9iDSLJ0n9hennkgrvdxAJZQSNyGkEudboxf5ONNiu2KTtBigK0BIOkzRofcpclxySYIXKRj6cmgVCmvpJcRXL68wi"
    "F6lG8KdjjGbupDjnME8ildhw03RsJGJAZAF7AZu2ttKesUkFjOugql1+44ELbZi3viNMWhtE9MTzBu/bBpW1zd9/aq1TyRapEPDC"
    "YikXGVD5EnUekdS2YsYRZ4ReQt5Dz4yvQwzuendasJaLpiOsNS6de5YKLy+1Jh4nr3K5VtoTlvGBpDYT4PW5XKLDjrh9YZJixvqz"
    "pJGXpiIRXuZhjqS6Vzi+Otwn3Y+nbc/jblr1MkZKAZFR5MTkXoiylWNE9pfFJWn/Y1ImJg4vW1aXlAbLC93xRJp/uu4vVleoaKWK"
    "0FYvElP2WsJ4ysIKYf/XNvY3uRtMj1uD03biLSWZNwfEjNJ4p8DetW/P1UpDZK/cN+UaA2EvImuVmb/pdfL3wAGRME04NB6epvGf"
    "0pMzEN9/CUy1o+MqJ6CCz4hAsT4c44rTtF0cQhU2B8EdqIyQkKLtIJzW2JALbZBrCtbT3YwB7oge41lBnaDwJpSW8hqFkgT1LrPQ"
    "ag0j/jDVX86iKuxcYzI8lTfLZmJ6bjndo15XNaDDAoCuNHGMp1NhrFJMEMs7cyq1bOy5o0ghp15N7AqMu33vzNMd3ZjuIo2/rSJr"
    "kiffmmirJGMo6vvniMcQQ4glDSMDaskzzTF6xQuJeEPSoPh8tqwOzf/HhAbKQXTw1ixIkWN48lgyJ2lrgH3Z/ALNCb63NtieJJr2"
    "tAAEK0vs8uigrlRwxAoxKAICl1UkFyaq8+5Yjf5LpGIYdpL10eWu/zpZuDTJi3FM+i810YqzY8gB5KAxjj2W0IowjRMy9qeFNeiV"
    "Mz+Dn6tarHX7VOGzohX7b4+tcuwZEw23TjRH/WunL/OumTX1cS0Q1HStOm2Q0rHDx6KS9CQQaheaZ8PK6FFIChH1pvRudb4FAyjF"
    "FWSfYbromeetWVwWVr9LwDoVr1weuGUsKJtiUYGFUFnODzzAtWoBd7djQtAYuWt7FNXDV7EwvbcZ0kOFin7nWt14/ORLF6HjCKdp"
    "AuDZ2sfbsbatjng+GCGMe2NSikcwIWeKTlDjN1WHTh9H69TOqmZsr9sfNzrjO/JMQOy//lKsTiiH9tYuujrtWm/Z+m0rabmBY4eB"
    "2qxFcT4plYdDUIIZ12LKJ6TQyMnNHi0Iy4zmaBHVMRfIC4QJyxqke6KuiMRlSCVeSUy7bj9VGyZZnFhLLz/6osXTWkTujw8S48+J"
    "TfznzsV/7go2d+Gm6oI9tIRVcwsmU2562pPLzVDLWSeP1QFXkKkaZ0FymUkKcweleQvUxsEG/DX8F7FpUIT4md5Wye829lLI3hi3"
    "L7o6qqvzTB2rincYDWiNBV6s7TsWFFyuutIQlZU6PtbNXtL3UppqLXfEoNUGtgP13FSVKQ8APc0WPSDpxMAQGRbJPC6V2reXJM2m"
    "jY5F1WpoqGlNcAxI4a4528hxHJHQWv4JL1kDW7i5fvQE1p0LGo9dKkabtSYgVE5elTa2TY+yginWpaywGWL9iVIr4cPVP1F+4ZtN"
    "h9e/JdUy2saZAJsUfFd1lHPywtt40+z6oa3vet3u7zKXSi4y40V5gX8JmYGarDS1AYq5TsWPWlxnZ8bUH5MMaQqzqLzpA7BfyPFN"
    "B3J73XiTPn3i5YMkoeOfXG3eZ25RkMvjWQb8x0dR26azevBMOGBklSEtSS9Q3idoigeXyaCXqHnnLSGbElwfWDQ31dXgLPuIJBH9"
    "PUb8hR+ES5M/19aHAdoBIDgmyWHDhHV8ErMZMmM6UZ20LsAjJ932TesjJ63hDlbmXV+6KWodl3ArplxdmkHYj/ZoWZjolWz5bAp/"
    "Ss+5lOsE9EFmb2ny2B77rsiaLMVBoCRFGHpLW1n1dhovQ0c3LvSTqimTRlH4W7WMSOM7ZnHTU67Knmy06n+B91b1zS2IXwcE7Geb"
    "JPbOUTrl3rmwodXNdACG32iPCc1rao2dbyDhrrFtMuIyYPZbzxk3VviLGUgCXwn58+tF7R8j0nQp6go1bEJdK077MSrCn3JgDCcN"
    "qdHKCpvTo0aqnBiQYCpBlXzj9h1dJTUk0RVAXDmXu5HiGMYmhPJdux0pXRJsOhGb1Y0ebYcWlrdi2SSsPieryIADgfNX7AvKhom7"
    "Us9e8FmVkJZRNQaeBgUt2qHUdomkuug7YdOSDZaQ+iwu8Vtjm1Z+UWsH4tvl1JH2H9DvmVKDb2PcE178JTJ88L3JlNoTtHoxxD7m"
    "lPCnNXyX1HrWGDxTRcjb9eVcbwKaQ9MDmmnQJxjWdMQK9sY8LgjBvDFyzM2mI8tiRXa6sJEDMDGzYi9zDt3rpWbtJIW7AWYyCubQ"
    "IJXn82CiwrQks5fKgvEjJ68Grg5aK3jVFTUEIGNoV/KOjcU2rhwN8c+fhux03ZSgbmBVsrG2HbALfZkiHkkSak7SpQprjOtOaQLm"
    "Z0l/eMxCPWBWN3e2PP0KPNJPu15/9RWahrCZlltZPVCU50LqpZkZa1JHuUIkHPYnnFA3mjhnsufMK5wnw54D5QiF4DW11qBiFFSa"
    "NpeKbteN67JmzqF13jTWQ3wk7v3w7YfbzKq8Eyd2MKHioLy15s7NjzmT1AczB3XmgAOJ2EDfCf77uRP48RIcOfQ47MAvufBABsfC"
    "7Lo2YsTE+pZibUwHWAF2uSbMBq0uzXBLw6wUJue8+Dql9DTSpVr6rn9hQ8FpAirCtbNwecwUgyWYDYVQqmoRf8sKaXrQ8NqOTwSR"
    "tlGFXvOGb0JyOVNk6MZXj1UeMSb5qOu/Wh9T3NJsJLXZ6K8k88ZWwJ7w0faA4iZpf2Kxd3hFzDtQvKVzF/p2YIYol9PDRi4L7hNL"
    "jUXmNov3FSYmpVQv68ShMKczPQ3wIZpq7M/ShwQb9sK7csL0+qPBsKJER1LRIGAWenCZAYgd/QzzS/InC+3kRMnpmnNcuURAqM6W"
    "7pD05aRXtMRNtmz17Ucu7EVU5OEUSALJE5hW2GzaRBA1+IdDONrXOKHsNQT/oh7RhbfkHhjJ+1a0EfTiYM6RU1gy/Td4MVP4t/Rt"
    "ygN3wuU9ZswN2I3aqdnvKx4/2BIE16bbUftmPnltHU8LTzaUlYkxXO06jD6st7LQkqfwWzMrIYVkIxNuk1wqxLFqsAn6VXg4oW6p"
    "Rg0IC11bl4jsdPlsgnWNaOQzflS1FxQtbtPxeJCFo0fq5SauYFQ2/Z5dQHfrOsWW/g74rre/cz/4mX+82FWzEEOCJU306EFUfkuD"
    "AfR6ZGuNlJZ76+mh9w60YHKsMk3/p7RxGV8oc/YKk5DUvE8HE17ROFSVlH8lGCWWfSIciBjXaCMpoWQj1R+pqnUjmg+dawEvmz/V"
    "4iOqrvyKgm7Mfus2o3u1XE232TpJuZETEhCf0lPYYON5dLVnt97VWBsFLsxon+fGmu0uXx0rtBIePf5TAfM4IdbS8ZUF/8u3fDeM"
    "ayREf8ZJk8wtUPbkblm8dY06NGSPKAWL3YbXvIJjvye6w3zgYmiYLTaD/I6+H71b+NT8GULv9eC4UFvfsRte7cnkTJBU8huAzIeb"
    "k5rCxSITOLgopJHLY+XsO+0I6bl2CgLxX+mya9N5FsUgKbZ+qt08xGaR7FpuH24do4QgilnciHBTlpiXkTDWBGonLGinw1N62OqT"
    "JnfLqc1yeoi64JgMFwg1a7GZOKDC1ptXImwf3KVf0lwgvoGvOj7BOpwfXeh5wZ82qCjxVuBlc+c3iFO9F5IJ3emH2NBRadVyQaIO"
    "YvYWPPHowqFqoLQ26drN4HrVsVQGkkRDSPWwklmAmx0xe9PEkSBa6YIJM6lBfwkV3cam+c60Sqxn0tAnZTCL6rXfw4ypPr7clPYI"
    "k9ooRuH2Gs5VIABtODHSnbHi5JT+xGKOk9rfOH4JCDgQUaaX3mjZAmI9fKQ+TESUaY1MyxByAqnwzAJkD0xAhzutkzaggMLlE0iY"
    "yVxB/8+Oa/ASE3niHYdub8vVBDQBDOklr8AHJtoz6xSlmXXpAZhRXmuEX1xxKC+9Jhp7d8qDqIic0GJu5JG8iWuKT5fTSYIwsWtS"
    "TRdLOlNCa0Z2oKNrBQPlTmahdDNGDQ4FjS56OGbCmugFpNgYrf681KD2zRAeOHmcRkBNmHWBlZEUvhKUpmUNEIQl/rjY1Lyq/qk8"
    "Ejh7vKIQkZMDcFHorckCaA4vEqfr3EZJ+7IOcnTfJz5yp0PfrZEdqJlg/OQD3BW9E+ZePwCjjICIuTWvA4s0UXLALvbWhaYUm5Rv"
    "HMwqb0cMOSkES9hVVYpM3EL+DWzpRaoqbKYo65/TJyv2sQr4aIMMpmUEz2eSJs/VqW2dRc4JRbQbW3ks5WhH2aL9PMWMLrtqEWUY"
    "TKXwNPFPUihSlYMhhVY4UnmJQeVoN1WOF0y3LPmlLeE2KlASRXyY1r8h/Ia4CW43+X1MmMfzSfyV1UaSYivMKGqMUDgB8+Ib3zZ3"
    "tjW3m0tdw3HR3PGntlZIt872KuyV9/xGCCx2w5F8t76dmLOVaQvvLirW2PnuFurzRa2XpF9v5CXVoaWrGXSs64D8sqPFh4466yQW"
    "cVCnymZw+3wsloGmgKIOiQzFW0r5nTX/dAstCNf3oJQK3VwegMThcPad0KGKyOuZvHJt4zSY+h+oUv/qB0uprBT6ypLqx0FYQjiI"
    "Px21q+pISwCgaBsjACUrjP58hvsEz0IN0PiYtr9T192Fzx0hc6z/Ffg7MZeacv+ftz1fNnvRfPdMjQBAeuihoezfGgdNiN5YGCsy"
    "RZ9QQO7YhpRZ0qrlMTvZZnk3EadkIWKNknZEdrcnnivVgvKI5wrqAmmdg1Ofhr/eRKPgWKxG3Uummjn+4EfEdFG8mFh8lZym1PQx"
    "nevFDQdp0QC+O3vQjxjpYU+cMtzJE0N6YsNllkWZfjcLreU8QvtpkweIWdueD+lpd3B1IMC5eHfaORT6Fyoy4Z/l1ZG22D6bq5KL"
    "4qArrNrn5nF1C1oa4u8MDqIKHm7IwCr/Qy4pt+BpYPiCrzx8Wo61HWhXrw7enXTKEMRefTel9fnzePr6GXc12hVgoZ998xQ/fPYN"
    "gIaRGcBUa8frr772bRx+RyN0nY6vlU7kZlHFpgY3FHZVmh+PFBxwhfJJnlIQZUoSXIJvbxRu7hYa9TJx4DwjXLNJVAbULjV3FYfX"
    "ihgcBfzzg6l6WfX3KvonVeqDklEDTj0HrowH1ou0MuM0qN/iM8TJdijvuhrPqrWYEvH5pnBidKk927Tjefd73FZr0PkPyuYc6wke"
    "apkBd7mvNweWh4VhrGBqIdwjloY2Vl+vg9MQccXNFVDmkv9s7WRJ/0uIvKrwL9CJuj7lHjXzxNuXXqu8ljfREon7lq6M5xtHXeSE"
    "e+AVeZv+acKfLCA1Iw7ejJh8vzStdraQEm0Y40siJiwssMJHB0t14gD6Ayda1GLi0XIVeByAIE0du8eadMT0jiuXEQ4A2u7OHODx"
    "kewaDTaB7WkBjRFT4F9ADsqjj3ZBDejvoWWaievXYXrBYacU6aa6Ul2Tqqa/1D7CqmO4aCDDMHDwoUHD5leqak3UTxMrkHN4NysZ"
    "5Ygdxvc5EMowtxcraJhLh1HOo8cVCgvctPfFC9WxtfTRz2vpN51QVD45G6KgHNGc9U+SYHS7aVf36OmFjPIlmLu8Yj7cVubPyUcN"
    "/+kwB5iHQ7w07ivgZiLRIfsovj0zRpwlBSbvmen4vDagZH4aDOCur1BO+cLTpzL9MOKO6+l3KhbZI7Ud9oTDKfZcfd1WFCL2LWGh"
    "DBOO8uP3kA2YbgiszfS8KjydoNMI9KsZpBl3fy8VXNsQRJxpywwj23uhNiWqxHgiJe/VwG8fBItqxhipveMaLpLawRFtqORYJbRC"
    "OaZc3ZHp7niJjrRoZOtvFcA1jk6IuupCeh8g+7A47ljIKSTHBomCWmDSxXWftowrRW2VAoSoqD1eBvd1xmYvJHczni/3oUfaaMPx"
    "PW9+1tplC9PtvnA3pToIZgNWzD+tZFKUFwg09VaxD1rexWTF1FCQ29dosnQgTxKsKS3aPowOtbftIWiDiigP2mCfp/QQpZF+0n/3"
    "Sn/FpXxlcoHO/1BGKacBBC+frcP1jRRT9oJO5SqLfWgls2PzctxvUBR4cigyT5BehUG1TwAhb96qpJGH3+CeSajxqjIxQN/oTdbw"
    "hcIjVrAzLJDBlAoARbW6UgpyM4k6KPVYEDXl/tx0BO4W2BLF8xSbPZbm0W8jBf3oahIisKq6CPPsG+3QpQbZ8u6AWnV1WqnhOTEp"
    "whbkTp9hoRxYfYRf/GUbEta1xSdSI9zd8VWr4HNiVPCSzvLXTehHEbzCcW9U4/K+xwm5JaYTjr01uBKJoynTvdLD4s/G5e6NBv5R"
    "fH41gjkih3RSilHK4Vtts2xqVSUNj9Fh1aOrNLXI8wqw0PAO9wFdCCjO10vH46Wjm8b1848aX5VxHodjUvjK2jNByNTndglplpQm"
    "x5mugVw2xA8A57CJ0brrS/NzBiUwvXjfBhLjAggCgKLpRbNQF0wGrC8giw+gysRX2PD6qgjwPEsJbEuqXN7/Zy6t4O6qFlRmYZSY"
    "nYuaLSLld3Vs+BWtXlAXQU+JTJDApcPrpvVmV8C/P5L5maPsqL4npkfg+2BodpWKZjaje5Sl/eeCa0uWUF+jvunqdKObqrBmDiou"
    "EKJhftT4Nuu5NO04cJuFthnxa5fIQfRbsUSqD2iQFwajahbyioBK6IpUtsJCAukpAEL41pwIWJFEtMHENtU3kiSyFNf4OnNMKF/o"
    "ARw0qxxMDsuKmgPeaqHilIdz+/bXiB2BUr8keTAqxagxUa2YG3MeEY1fhLFWNlwYy3Gg4CBM9Zrup+LrwzYPs8Pe6J14EyReLDvg"
    "STXDzQ2UtMAU6IAA3T21L/7QUvW9/Rlb9dGTl83/LnoZHZgIXfnkBy8SCtGxlY2SZEpJNLtLk0HnAf7y2z4NAdYdkUltffS44x5v"
    "AQOgk82DCbNikQwitkWCNRFRYFRZPNUkEC9mPLkrilDVeCOYMrvDbWiGp6AhhMriW0VS6y1vkDJ93vyS/nOcQ8NNy2M5DtO31BT7"
    "F54x193a5fPCNKOKiOPx+g3UAY1JY6WXbSo9opIE7liUpG3wwvY2dX9qpU+Dd7lz4b/p4x9+qGKRYth9ZMfJGQcAVuA7at0rUm2K"
    "3KV0HRhF8am2h4/Bhq3tQGwhgNLSHMnL+/byy9xOUR98k20ATxtMQv7ceg3MC3CevdEQmJAqI8acTCdj/iRqY4zzBcPs+q3aRBoV"
    "8TiJvDvzYURibRZcHR6NbtjLbbygByRQtDKgzAN7FyeeGVLjpHaVuAIzpzSUs6cGRJHb4MXZHxZUHkP++LAPpvfClhqHFaDbhVeT"
    "RfKnyZS/7ewml7rxgBcLpjEIwiUKc60G5Rku12OyUVHsayG2C08ZefT/0IZ4rAtqfJu2aUIoZ9KNoiIjc4sFnimtlQTwFEY5IMIQ"
    "3qroHCzu0fjBmhy884diBb3VoqL5hZGcXvl4R3fb8+/jP3uGXO5T4QKmqPDkV/0S3fXRULgKI1uDlGo7gxq6ohV2t+JMNJ5NKTtR"
    "lA0DWKNoo1U0iehNxMFz0h93lRk0iaDh8wrcYegqagVu4JubSTiVSj0p2vZtZTejfH/03YtSjitupuIHaJvJWmkHBU3qMzo4OaD5"
    "DVdyzpDVzSY/iZieEs7njyVj9Fb7ASJrqWVWEpRjABu2lJIsRLmGuH8ygijYghf21M6LaqXy8K8NlBZXjG2SWVAUO6yw6m7OVUh1"
    "Rxajk4jDY6lAmr984YFhvcdOYUroOxHdTU+48kJDxIodptFJ/bDJVypqABMWLC3DizPbrqljFN6Iira8pBLeC5wWRBI2bzNpivFs"
    "C+7GA9fv6abra1l6DBkk8RtaPjqtWNkAdsYVb3AOssRoFe5qWYiPndiWUgXzQ1p7vQfagb6Wv8lklvSIs08rc+OElXnAPhtDlt+Z"
    "XuQYMyZdOA6Tc5KAmCJBFQCehf0gtaM4B32omZr3K8V703zHf2qmTCyBE9j0/QaPcc+Q31hWVraq87NrEqpPlzfRuTq6JvTjJOWv"
    "mp7aDPnMVTxFbe6Xr8pjR15rTHy/tLDkvi8FIMOMAJ+kXNi7LqhLv07TbcGwYZYLxwy388rGl9FdES2Y8J06V179uutJQxntnWt1"
    "uPinStTVaVcUqSeDKLU9cwW18oUAoLFV97ofifHWI/xYwalNHIWNKlHq21RbkwHMizwFJwCkguc2AbQ86Xt481Q69aRqOxwj/kqZ"
    "M2TALraMm44CVl6sMoa5cBoIwyHrNJ5N32RgW7z+rKW+uDad7NO3LAkwWbdYwbU8TGWLUeK3Awp7EONDig9Gdlw9jYmnzWkEzFT4"
    "QoRp1ymYYWA3W+C1dCPwDHmDSxDYn4VNNyrn1hT+8BtVJjUyJortG9PBaj+/rx0QvkBcqvMXtYQFR3Yf1mJCpQZLeVDLVAMONZ2e"
    "TbFGRstvaxfpPaNS1R2NCTdm8Valhmvj5BlcUQWOoBRdwYNeOV0yM4DrBNKwtWM2qQOBqxs6PA0KvMlaToL4LSUSZzIVa1uqa8YL"
    "p+JNqbgsqpU6WaKWrshbR8RwJ41u0/PPMAnolqO61ECP8AjBi2hhCDstqbGQe8QWG6OnsU/1rPmb1q64UdTZ+qL5ezWJfnylh7hw"
    "dYUA8ahbN7EkCWlgbmeJTMZDASFfTERxas3uCa8Gm6ZLQyFWAG9sv49Tqjr+ZrqIZ8a0whWlk5JRJ/ROr4kGASkDkW4i8Hn6gWBC"
    "dVzMf7qWXgpcxVyPH/XoesGs2mdT8HhzcS8hmPCS+QWvV1m1iOB303eKgnFVyPFKr5pVtGfr3167Kq2GZV3PkB1qfUZCr24EZlu7"
    "/WtmKp3x4qQhb6YqOlv10TUNF/tDDUIPEeH9UoqrnuNDI4j25EMNQXksZLcSmg2K3+HHPP8FKiNeNXdFPHxaMqpczubUzIzgPzXS"
    "Y2Gcadb4O5H2Y97a8eWfZFI/pQLMPf+xssEPmzBmcnWu3Sq1J9r7sjU1GxC/VdoDXPCekRMTsyWEuppgU/q5KSfSXYLK8YRrU0ki"
    "BxB0SY4LSbawQO83DB273asiFoBMlwAsvaiNbWgy1yjPaDiD9PeRDQvGrpRgJCElKMMWDjM1gBVTLiATw1fQUPjYza1aqflldtoW"
    "Y8cnyJTFYoM65YkwZUOwr2GuH07AQtC/PLb9dv24XnxxWLUpDDuw/+gMCDOaSTsB26QYkdwogcRSH6Cktg/mcx7zZkUOSjnaYSl/"
    "pKdBY2vatlibm9e+J76O1nqU/SL2RdV85BNsDbPSSi0VYd7Fltm+NI0FusULx2+zjWt6haJP/+2hq90CuwGX5dnXze1ftcYsndq7"
    "YTrKMxrgwZeEekVyCMsmzS/QfXyRnK+wHoFgRXghlfJVuYY1q6tiLS7s50+rueVlW3d39cSM/a08EaNjOiulRwAXpkMmWw/T7Ikg"
    "urz+9XrsjMDbN7VzplQYoTvBfRv7QpjkIjsatze1WFuZZIohraDWejIsXo2s/tHLgNm/QGnOVxGsNO42qb2rdKrC8FyQqtjViJxf"
    "sGaHOcqk6XxEYNkzFGyKyz8YMQabCJYqG1wNKALkokTgqqPOoEPfjR5/pdAfQKXUkLIpO5y6Q7rYhYSj75/FcnaYuSLRe2btUVWZ"
    "H9ZYiUNx/zS+Ca5vI1DGk6psDONGp8ZxAONycHXMIYBCTbsfHG9Qub09541YnzLx+ZFt0FVogRddjIETQXKwjp8RaVTjDO+QFlqt"
    "X9w1IYozHemkTvsqDXgTu8datr3Sbj//w2cHhiMjeuCEhLfT26ZiFMMBQ7kqJh8G5hgQHYGlEmro44DlIHxVUBwoDacPYhkw/9ge"
    "MV2SXxCd5cdmYuyWP5JX6VlzV+vTZy86uqrIlUDrdznD4SCqnFtWrg4phTguvUH7hynHMahBaZ5s7MwuGc4VJ+GTyukikFQOtbr9"
    "52QKnT2M0yXXItQ6azgmG43VFQ2IlhbS623Td2nlrWNzU3Z6ihcpqXS8C3LblN3RKJkVkPDl1PDX8B3rW7bvyqewNxTwu47mnJpL"
    "rTv4lk5gpB4zdD3Q2nWdNUY2OW35hh1dqyaSFZ+JNiKMjwrNpHgrbI5uESjVwXvI0fWFJw3ZOKvH5V3ciITTMHBqLBT5X7HGWADv"
    "ahNdPEzumaE0mpt2mFrlSfXBy14XUUPBiWhHNQVnVYc1bWfHj3/8288//rjJNWuypQQXVd3f9HkQfyTxSB76FQxN2kVQS0XZGJpG"
    "2zCbd56zfAt/ousPhcTSvkPT+AU5psmSVOZoVavheE5j1aQtwYrrD8KMl30qgvSylCOmv+Clck5vQ5aKzAA/OXtZ6T+rG4yJqK5C"
    "wvKdplOhC2dJ6YwMYWALbfT0qxLH5nqYYl9pdKhLagJwN+OW/MakvaWy2z2VKkMq6lzfq/Wjcg/fSkWgew48GIrnBvY10OmdDN1q"
    "xgfHUq7rhIp5bVYlbrVpnlhFESEI6w1MxOytNAWtIey0rbHqyT+vMkTZa/mxGPteF0qEn8XiDL9HQyGeTC+wiY5gSiqpjSD1kKED"
    "HZvRLNWIstqnf2S7nNW+Bp30JLsEkhwxsYX53DQsk1/hCpQmjurXb/VMoOel9krh1i9fEuOt7d3RLCC9rke8HoCADEVPGZasasbn"
    "19Zqyay2sxUc/rAr/nZHHGWNCBUH+TntYVJbqOMTD8QW/ktUMH8d+fv6T4/tvkn6xja5hrpE5l6DWX6UheQrG1j3RoSKVU/+DpTV"
    "7Y4vmV1wXeohuNxyPD3IoWpFq4kuHxCFZVrVXpGiXZsbA4mnmW6/EVCsgODgwvXKY/3swVUTt5rzGFmizXc5oqfosX1U7cGtatJp"
    "zq2dF0VF1GZSK//WwUi0w4M0ssF6Z1T5S5lmda/V9X622bQdd1DigK+U85dsnKeHc2QJeHCRD5gJWzta4xWvsp2dEqZxGHm65igl"
    "UPEu00T69P7mjd+Tls14yJQBqwJVFNL9C9Uas/1sKLU8VFmdYYcbafenLftcA2mDmEUFlRs50a1ofKFvUkjwXT6cuHI+6x/bP/7s"
    "87+RhpRgzyjC+0iYgehvfokf6PUGF3f0y6Y/D4436TT4Kc4ab6hIt1h/XuECsHgz0SU6XQ1yU5gL+8PiLhYmxLJjr0RC4/Zun3z0"
    "I2STExnVzRJtD0w5Z+xHlyOVZawZWm13RCnlZXdE7WzoGiTSWcyNUsLbBok/vrkhbqPfGNRNmutx/YhmrN91Vc8TzMbdaIsRP+C6"
    "203SYrRJ02raJ5IvvJ4kMOJ6SkGbrk8t0k6VPlJPwwGNtTGWGkRpGbkG+rf7YrZuj1LcHcpSNYrGQC0yEslbkdJSIFPwZbVLIHa2"
    "tT5v0H2rSi98FB0C/rUTGNtWFLxLPw/bF/OHD9KGJ24pRraXVEy2tMbDhpY3RxSVpPIohSe9BKPREbjKIim5rnI12WRUGrhpn9bK"
    "UJa75HWCj2PgZvsN1aE0+nadK90AwuEdyCvHV/CkrtIgcyoYtMSqeOLz9H+o/kX6ugeYKIKjBM4ab4J0ErB+ytC+r3d0juWRC+02"
    "T1b42dGIokgWFMNR9Yc+8E2fwOj9lWul/je2gaTjlVAqG4BQlcpGP/YZfmFP+8O9xQ39mBSvO8YJY2BKX1gFbUlfd9ZWWZADYRHC"
    "j6jvxCA/ce3FhRbcNBZf2fBfqMlnwZnSE9B29b5tDmWzcGiKuSx5JmseZGdd6yO/rFnVfXUZjuzyf+JhiCwo70AQ4Huw2NixkcRI"
    "CqKEdjm4hAQ3DZCIYGPIx2GTNYfOJvZT22KTGGN4RYlIJa0CZ0KeZNeR9IJspSjPhZmTJAufOrna5dchhTTDDtSIqAt9lwq4iNBO"
    "i/YKm5LNMOENjl8C4/gYTQ01hoThkZBMLy9umbnZCE0MCTkBgzAw6GyIunDoZc9gaVJTQ8fV9PFvPv/0Y/zTXxU0+cXFcWqM9WpD"
    "bB8YLCjDJanQeRol8iVZe/NJzYw5BivTBphljwQo+Y2HLT0EmY2ZWiReUVvwZRhzGJTssCUn0NDhw8kS4gBaWrtR+RojfJAFp7ad"
    "OMPxUToZl3+vJtH29IQohiqF8VMSAPGIRXyMPr9Da7M8P5beMXXpsBctaopcn5LxrUueqXkEPV08eEjmAJakHHtDBTlFETmk4/uS"
    "bngGI5Zjmar2TxT6tKFG0GoeXqE5MVV3OCRan+/BqnyEhpl1w3LeF80vX/l9bBGekYSUNtNSLjy6XD0HxM7j5C7mTE9Fhf/c5RXo"
    "InxCufos8pKcIHEQrHhUhEpwlxEE9OkgzcljR+3I2hRmXDAlAViu6CTzV7y7kA4oNmHIrxAHuTleYwdoCt6x+AAQZkhV5sCXh8jO"
    "dpuWasQlybuf6YaY1ofQJ6gzFkJmfFihjiod8BCxwgg6I+n8ySQxLMtD1WRBsAJI1Jsk+9/ZKcSQuKK9gCvT381OPqntyGOyWBp1"
    "litlu/Ms4SlhgtAmhNk5H/aFW5Ss7RCn6kBZcS1hJOIDwWy19epqgpiBKGZNNT5LcjUJOo6JhEZ8XTKyShbf3/BecQNtkpBRTyms"
    "xFIQjKawPlaxpN1mWuOVnvrAhq6F2mVMCw0VqgMNXlzPftXMvWDJ9FICYcUG5N+60lM65tAGti3ge+v8uGToR9ZcQ/D/c15aIwSg"
    "V0x0TbQkXR0wlziElegLYYA6Ru9EPJmkOKzN7a1tIOwulQ1XLYhWE75l1YDl2ym1aJg9cctuUnHDrus1DaKRcfyWYE/xadQIU2GH"
    "TCdyDpLdEZYVnFpXbGyvBRNFYk1C/ODCRd1k7WBMwAaROiBmV5LaX9nNqo5LEkVN6kw5AmtiucVylbjMJOIy/jktFVi/ZBNuC44P"
    "UVP3WsGoRb9xfI6ZEeVHYimai2hWLUVnOZzV31wZsRF45LOn9LahbuKhAq+2Ws6ZJxpMgcjKtg7AjFyIipUAUB1oZSC4B4YFkHJT"
    "X3CFSJBrHhpr+CiuB5l7FkfR4qxKJtkCgtiB/0kS5tMfIWJ8rGqKFA/KjYDZcbKI/+6vaZKMOzUMDOiGy4jSQhLL0CkcT+UjD/kW"
    "X7g14CYxCt03g54c+y54X1bLVexnvJdUW3sTiM7U8QJ5AupFLXz7GMeddDgQgLh4ZChK4Vi4wIW361jm6nYGXc3PWz31rVEaBnhz"
    "bOxNESJRcOpGGHc5UM2v0zws3gTXsG/yBpJ+BEg1FN9lXfkcE8XKOb1/q03MwLShGH8bqxtW0mwrpV1IS7MbuplqBfeW0xsaJ8Mv"
    "0Ps5uC6UJmf9+4D1BUcnNBsuebgfK24S+UfGEbspGXu/4KJxcsKqBgYnJAYeknr6CcN7jCMFjpCp/eiqQ4shBmTpVIw0lBcoEzjh"
    "F5NJ376Y2K68GcBh0BaW0eEUVkwIQK3TAtLHch68qZqWImY0jgOGtMrOCU61lkdKq+c5KaTc0CtUO6/6TdEtq1RUaKbP1b65Wgpp"
    "wAYi1PwwGqpGIr20nPuJpoSe3FiUwegb27NOHaJPPvZ7JN8qsjycFEo6cfIkGLqCcBgpgBCJvjoheGl9TtFNXHALkhW+NXhtd5p8"
    "lCFKqoonlTuN4KLYUYbqkfipQweaNVwttvKxpuGigPdp248cRlkKcQWjZr3tzzsR8Huwga6sy0O9c/0PxMD6Ij80eORnm7hX87e0"
    "ubTnPPuE7wfr+erCKZWutmcFFU+deilILe1bjR1002m0idy9X3ukjHEOxfeGa8wFk4gNfsLPFAghML3zpJxZwdBhat0l3di0b6pf"
    "27Ubliow9M7fcn+v7n48YWHMaSQxALvLPmttt1sQ41To08Zx/rzoIxGQHM2IMYuDK05HfF9HxQjRSZyb2Ls04yGu5Cs6R5W5op9n"
    "NA4Gb/IxxAzvGTS9Ma74mN9ZWwbKwL9mbxAO1uyO5gUTA6X5y9LeZhSKYc5QmfZS52Gih5mNi2NNwTrqQNlH3iNIO0E6upMg7WJI"
    "0KQAFG7W4anfpSQ9DvfFeODoBzy+rokaR0ondkvlTUHLDDBSbnzcUtLmKmxEaiklVfBqVgz4SqyyEvqxMooNwOaQ9MC3RO3Dkk6y"
    "qmklU9f4xjCjhZB2GlnzTdlG5cIj2afnkctlB9Ur4fQ+qlkIsB7/mDoNNR7DDUiXGmfC/dwfTcSpC+TJTc6yPRL1qbaqMtsqLiVO"
    "HKggLBAHOprSKvpA2SkwL4bZNAT1+5qJWwnzkDis+YwNGtQ59jFxiTgBZF02xxNn79bjZCKW1izVQ5Lvs6p4aBbn1gv3uF56/I0c"
    "LY0USRjoRs+tIwMQ8yeqUisUqtbUHm520Rxlc3dIefVJHO5QjE11tRRG6U6XFIYRQqecZHFnGgq7fHBm1iHKNv4lMaGZEijUkPF4"
    "iDHmFYOBHsbIxDwjxBonYX9GZIemhf+SmIxbqyb5FQ9qN/y6PRjNQGN3PaxHdYceOjmxT9TVpOD1V2Wq82ezc8Bd4EKPXKih+ujz"
    "Ygb8wHn51LNzbIDbJLhzQHBPq+7QC4RHqzPtc6ubkiEJRpq6sFxSf0grX36uwjgeiKdRt0L+RGcbSWn8oPZyo2y27fH86gYHohEL"
    "RyG87MoqQHWSubATG+Jke45BQrLPEA1IW0vfX7+00r8X1sfyCSYkBO18ZXd+nYpUWeh4HG3wP9KZE+em+pPlsj0IvyvhRR33zB+C"
    "Bm7f13Tiu6994l/B1bPFgAuXO8Ze1doi9h5NmerrBs2HSfn0+8bU/slnjGO3+APD6WGEdSjOL2hrZvsYl8QyJQ+rPmIjnORxlO7c"
    "Vf0+LCksQMqcZPKdinyPk3CTr9GcWHKQ6XJjVKxrvNtZvs3dmmkyCkgTQDebPGV4CdAdjh4WpT+AqY0mTc8eNwQhiX2fVtG7+JBk"
    "iH2iKi9BCHhXl8knPOLmC/owlm5W14a55pUkXP8nMaxUMDiOQ444KdOQuVRltb/WE8b3iM8AcHEl6SH+BscxSRNWksuGRzBuZhP5"
    "xq0XLg+NOjBGJw9VY0lrUSHZ1OAy9sbQLuKlZAAS4wrSz4ln9KTGVKVx+24lgSqo0fvr9SDP821yPflh4BIMpMVH+5Xzt5gWiu4r"
    "cwuYJSIPgL9hZngK3c9CWlRFAolJuNs4YxTFCTK4Lg5hm31sH285BNVaArUTcMQpHIvn5o0OxSexQVmyLURI2Vt9+FbabAv/OqN+"
    "AkbmGsm4tWaGoN/0nU7b0EHv3d/tCKDHxAlLQqqFpWCc00vmxnopImiGq3N1goQvbdy7ZKOCw7phSocVZbbdotTmKGoTA649FLLZ"
    "LNSROJfOGmUIK7wwtrH5OpHfE0UpP9pHSIN+xfRyPMT3HpiZ9XJkDHEgw5wPEXBJfpvefwA5GMmpH2q0X2nrsK7YCQ7nOHQIqttb"
    "Z5I0eoED2ETPN+AdwewAz014oRJ1W1CNQmVwqKHnmcM97KvMDDwEf4zFU+wy5TYRehPbBWi7cPZAY6ayVuyPwoD48TSNP4nIGSTI"
    "4pAL8TzwQtE4HvuXyh45IaZfTY0Sij2qumgXLj7qWgjX6f46Xrtrf9PaLAW80XG82EYGQIm+rI+VMFQzApvjZYWoyE0j2sclRask"
    "CYDBpKqaWPRQyAjNDGvjG7mKUq8yJ4wQkchg7KkoTRsWzK55dTSGTE4qgdT+4F+Qi6yiFRXsuWE6l2o71TO2B2m6Dnrf2wJNknqH"
    "Srum800EqTnafZcxFQMLrJ4byI96rUv/1NEmT+x66XHw+LD1attYlB5ld35ayQyqUB1Wy3U8f/605XX399VIkPd9X+w/Cd3CVAL3"
    "WvFclZoCzGvjQabGpfl5d7wjXzV/tyYdhDuMyH0PNyT/NnBUC73XCN2P6RBBbGV9wm9lTHEdXEwji9V3MEwiiwLJNUkokQglf+J5"
    "WJKsmhHe+j6N0DDYWlgyrB2aiJQ6LIkUpJQL2qFDWMXisY17hpch+UFTECn/lwai7+eqdsZuY/TDgySWdCAepI/3WS84dyyetJlz"
    "pYOGwkGcxjAt9pyUeymB+YPlkQ+ODC3jBDSwhjLPiDMBy7Py1jbsMgwqdYtSHJWwfyntQYB+BIW0a+fkWJLVmSb5bfpO0EjrQljc"
    "q0kEhRL5zEbAyPByXx3Wn6kdi9IGewMxpMBCNgyasfLpqTmmci5M3lcQaWQmlk59rEyai6iwzQG13WzrA+VtMzWDU5C+rqxDyoz5"
    "DYZau193tnuFe2CRGiqofwjG32CIxWNMAl7C27xxJJuI3rq6XEDxXMGMgZWz1/MBXuThuBoy2uOd5lcJ/ZVSM5vWjjB0gVuQDahi"
    "r+NBRGXQ2WG92TRsuPCiFTAgOXkvbGzLlMZNU1hoUZy2glDh+CC1eJ0j3BkxKygJvbRM9esGeVMspxD0m+c9RWTfUD6wp1DKlUPH"
    "xcXS/JS2bHaVqz+feNwT3bXC2NDBiRh/+l1r6zcytWiB61cvCpWO60cXa6sWHseGL012hR7w+EQ7AqhHqParyZ9LFlq7kTtEjtjp"
    "ukc8adRVXOD0iEb88SZVFxrHdi1DtLWN4bS8GWWTesTW2dQpYavPhDrdFHnpVddnux8aID4BGa6hiM4NXapxfxMJDSEY4jp5ixLF"
    "c2LKvioNHzQi8z6eEfY382WGbTSrjd8i6vPbLRMLAjDr3WxEjIwirtuENrINM7vxs1OPeISuds37eKRAZC18+zovHq/krqOT9Doj"
    "0obiRiImhtSSEK/VlUvMHwIzIF0IATrEceRk3uxrGwJ7k1+/amkWwF91VjZ4M242I3LrreMj6GBTGek965tWjzL0BYqXo1Zx7mEq"
    "x3hP1ncrMyfIPRgmBldjJmeMjbVUONhTG4sv2B4I8TdXD/tDkLvzyXVvoVK2e1nSaaSwe9Rqk2R6wbQO0xreQ55d00NLKIaUxMhr"
    "OqU5TkkUSi8LhTyIq+jiTg+m0Jrbu77DKKu5HxR+IYgfKbV84AUPEzw8e90dT8x1tXZ3Y5e7qo2dDCmxjAmO4t0cKygA66gMHOG2"
    "2mufCN8uMmsIm1iq/HCyjEJEJmieReuwPBrSNr+ooXBvMBhX7MpAFRoaWKZ8FV9GgTAKeMxImhAmNrIvHM3kY9bA1uXDjiLcO7em"
    "vPwOPShoBoMTe9is6bBcxo95acTJIJgj15KygWnYYWiK6z1QqYjR70HNCcd7K7x/cxoJNxaW8s415sN/9XVHd0fX++dggtvCic1a"
    "0zfJcM+0dnDUuYamdG9Mkf5C7JUhnQEbFVh+ivQdVRruNxRQX67RsBytlqHPeu8SC3UILi5NIunMoMlvzXkr967k6mlGKuzUUasb"
    "tyK/Q6AwSokATRnfc8aGBs7rynATObQFo4SsyMX1KIRxmvOIJ+ZNcZa2TBBqDFYmCSGD0HdLv4ncaGUQIjLrsdNFlDXAtEhnOXQZ"
    "jXPz6fuR6HIkE7annUJWqLekNt8Q8tzNs1zey5MYtjMhY1NTgEmLBr2lbXsnuwc1/FOuEZ77Zwy63KnEGaIdWttb6hCn1d/ourI0"
    "op92XKTGMGG/E+5/9etbOpu/+895PZp3x3HTi/XxlvFmiT/prW42EngHN8m3HW3PWv1p+eOy+6pYPCGQeeey0Vp0wvOHvpn9dz5R"
    "l0NUs9rNB3BZQn/XuREHF0AJjZuSqF3VrVW02kaFXPk3RXWtsUJC0zWu/M9+irpN2BKt7e0mXac3k1smXzR4y1TFsTq6p8PCclDh"
    "W9qdOJVt8rSckFZaFg+udwzNrgCj6xM3kKWAaaXK5j+FwwH9ysOlBecomckgQ/Lhp2JaJkrLSalRBxHxkg9NjeZkendJzQXHj9CV"
    "JiULxvDW0/Ls646n8ZsQLxp51vHq+59/Urs7XrQ85bueVNOpOpac+FLyyCgh2MKiW9kfQzPDOdX30bLTMH1iPGiudwxinYiJVbUO"
    "Md6E7Rii3BB6CtD2GxiqUvHEcpTbuFrURcQVvZioIZiu8hk9YO+zGkVYVfU5cSzyw0NKO6PHWtv3qnrTQAl4ZTxqaNpa4nCzhsOz"
    "K3XEIgHo/a9PSaiDW4KQDCcrCHTfgCa/iih2w4GvdvNA0t1oXwrW1e1xqVXFhqZSNJbvNh5nbqGSGFdbQ80KE72s37uVsZ6aNpiO"
    "LDTej0mfEnEMx70T09JL/RIlzhDvJGrUHjMLxLjTHLGl70pX5rdF8pmiQOsaffXax2wo4zaTY2IWaKdyvxFXN7twcrlAtdXSFUOE"
    "T97hSMvhTowjHVXNoEQmrkter/ImO2AisEZJnRkqp8C6lwznaVojpcjuBeD/vV4ELwCb9gDRLK1rKwvH2HUEDmH5s6SLVQwbtpoQ"
    "OQrLq8RDcXUKMc8QIiLNCRKiI/pQZ5nMGeuj6aPBDCu1yH49Bpee4xSn3T2jvMXyYhRs6wLZRvSTKL01b6hhhg6OJklKK5lQzXwD"
    "E2Td0UtMPhEBdWDJpUFIUOrbh8oT0zTBoP/IkORd8ygcCPsG4BWEb0cRpkLlOIwqwbTy92uHYWFU6TD4z9EMfoLoTflgDEfx5o00"
    "zS0GKcS+QFVzVz5MuveinJEsARO3Yf8SoI5I/uqzdbhcX1ipBpqHeGfukBZOajuYyJeB/IauUg4AcZsUBVjfYnvZ2v7anTUEbOHv"
    "hTszxKsf3QDWYnu6iTemkR90NAyTFy4ylGSrB5b3p1bCiQMcCDGgC8EscAejxj+8XlaGafBRI1Vii7kVISVNL2b5wt5+/qd9koff"
    "lZZ7oqtUx9LsaGmuo5xkOn77kVsaIory0RJgCLViKgLOdXa2tXRI0EPid08RBPmm6lX8ENCCz76JKym70rg2jkUsnOFMhT8A0Oor"
    "adZ845ovmOcxldXd9eTD1B0/A3VAvPH75iTunHSCvXurU7Xpz6UTtHAPDm8g/gACZYzxbAAXl+ilte2S2AmsSSpMCr3Qerh2hoeF"
    "y2OC/R5GeIBX/OQkPFqW9kCrjgYIOSVJlEA5SLQRKb4iLkYweELwxVsJO94tImKNGofKzDG6RaI2IZyU+uFDdGdcDAbOSb0vR9iV"
    "pbHiXHSXFR7MN8NPPJgPLm7J+AZXUbiY6XNpYE1cKCXCoyg5O+Un06sohnBn6YFoCZcScdznrzWfCMCLYxP6wY8ahSM7hjLZI5ly"
    "RofW8VNzYFiCvRA7d5p7rGjBkYFGOjA+hKo+Re8dTW0TVKYmM2XJzVRxvCiJFPkvI2RAnV5E3BXro6MYC6rA7z2woyfWYcucbzoA"
    "etIh1mm9Sys9XfmsH8HC+KccrWm9B+kO6vRoxTwgCuKL5q4+KjpxdLUKF7xfCKlmV4xjspbWZpZRRkL72rKsFiHSqyLrbr1MOcZi"
    "GSe1mbeCBjWGwdDK+pbzzFPASiBidYeQgbaehaLyc6QA4SyCoLOHMeH9Hco9shnMB8cAGsG87ZEPIigerPUgnqO3jMl4dEnoH3Mh"
    "KQbkEN1HtS0D58w7Kii7tJ0GaV14yj5kiq95wFfv/JaWVtT9J40rbigzcmtWRKK+HDZGZ2tr93sgyNyEB/HH0Qd8OapSikpjeYyQ"
    "GeQLrDwiCuimiP/C2T4Ihhpj/ycLTXbgZXOe+mHiXfajqLaVGNM6YMdsNPW8v3xHwibYnPIlyWykaBkh1yDqyzi5MMfXzsrpzXBj"
    "EZPjyFJHarmgzkabijs4XmHCJH8gtqQQDNIyTstpatcFsykp9HWAT6F4Sc+EmMrKuTYzcFTNrthHstY5xlHlL8ADMCpk2toqs6Uw"
    "NJq0ElJra4eI1tUxz2D2w8001eBVMS04Flga4F0QJwXgTYNJlTcI/2xLMIkWVzlzjsST4FEW9bWKvPIcz67u1y0R0J+k+4LzdJkL"
    "ITq6XAr3peubgBi1lNv/iV5VwNBYZ46fn5pWpW61THVUZre0u+i9HKke4KC+r+36VD/M/uFa1X2IvMePsARUiRuuM6XewmljPccO"
    "Hqn00So8aQYgqiyfQTG/nKAZyE/uIc9jiu1ozy5YLzVvu9gSp5EfrizOOjzgFQL2B2Fii0cPsYciO1r5SA09mA5AEP39chh/lxQ6"
    "D5vBCUqgQ62ON+eMSSbGiTwRRnENlmoeR9sFUShuHRBQSwTjUg1XZSR/7KLY2pYd7WyBhlDSNZHrYo7R2LwLAqsmcNflIeuiM5bn"
    "cf07MUPtrqtaPEwPI3Cg1oSTfnXVc5jO8r/4czz1DAWDBUmbuLCxpeZPxe6jYcR5WtNKe6Tw2EHyFE/UpfbCxnqdtDEkyYUntvWE"
    "+9UWjDUApZBkZFoOJqBNVL7wwdcGyPc0zFIsGiHvDkzHIhxkUoYfBtkhKR6yfZ+k+5JQ9e/yqCSKuC78JxR18vL+9i7ILzyk2mSt"
    "vV7vzhAgbVHygknWtbTHto3Ipw1faNQb+puvXriGeewhNUpWwtJnv9jE71311ZtdFj1eoNZryTR2vtg0WHz5oUYfpAeyDoKCfi2N"
    "20Q1MXEecWqwP+BKuSf9QGcjls4tj5Wz7xSPi6aTNDSPT1RvOchH27ds/fghZIvJOdfvISD56ki4MHGhzVPhFA4coW4NriGIKUvF"
    "JWXwIUQIBJdJtEo6DTamua/FNdOPVLPdNEUAgsClhmiBPhNtqc18CE2wWxA1ZeUhtkn8WF9WKSTgGXe0udpQTT0VhHVNwNYBlVlo"
    "fosvankksXO9e0InfaLkqxbrsHjrms4oTzfixOyKiou1qX2/FYkHjmTdJFY8S7WeGR+XyXLTAxDA/yRVZtBCQqkPUcZaEhiYhzgX"
    "GfiSCITiMJnq5epyDJqCWaaq8isMUVZ1C+MLF/i7YMx1mOXPUAgrGTDfsqAHcZNHpxJEVkzmRuv/bjHnd2JBbCrbNldRwIGMx4jf"
    "YZ/tegHptwFA1Ko3uQl8MftxLNlGt8DymEw8EYQZ09ZW42pUPXt1PIBYfxEaYNp/oNw3BQvBvcybvqQpdfquAz0xJ2nTS1s3zg5J"
    "b4niHVjhdC3tpIeHqM9vpNFvXw5xPRoy0PMESV5oyAVB4+BozJ4MShvHMCqpJyVftzlTA2OTzKl2x+SoILlRo60deox3oZQYGlkl"
    "C+0xCDZWNfD2YEV7va6UUQjeZHodZWVmwcDNJiWaC0Z94DnQB0zQZNZhkpooaGcr2IRVYIY9xKgUM94i0p/gET5VNU+punNHYOpo"
    "H86yltHDr6eSuNzRvn56a9zyiWfmmKX0uYgGIiA2fU4M9U1Ot82TfC0dHZ3x7jPiIc2zraKxrg1KaNdRmNW5LmQoWTDE3yq3FJJj"
    "h8He1qwTSFRmzoA8cnBQpRIXlALNZSVaOljUN3ikFJL4eHjPbB7+B99lYgUBfKSdO74R0nd1x4hHRWir8HUJkMyCzhQbWuNB/TRt"
    "IMtbv+EcwkDDWS+JYntKMVWAB725DvcNoy59pNtpLZclxp8x+oymT5gkEUwmIqc8GBd6l8zEgFD3oOPeclOEKgBVziYFJnb5bRpX"
    "03RFWF3AdakvP8PUKg8BkhegCYeOnjjCazEuGwDdZ+iWFBcKg5PpENKAhuvzp8H4STB9Ez+DhCF5fDDcBhmKhwLIKGH9sOk7KNNT"
    "m1NqVSdQjGMsQDaKnOeiMQ95Zj1COaJMOWq/CJd+VGCl/lAOqll9laYTRxG1zeaUE6txYNb/1/yfF+Cw84+khnnFnZ84C1cPNKDh"
    "lfLf7CH2r64ihqhyiE9EwcnZBcJWUVs48skjcrnvQlPOaC7f3ZCq376A49MUBCA9i9PkrVyeYuhhfcor0pf2RptKzODUvXLwhr3b"
    "DLPZWpB4saZ9TVJsZdLI2yofEz9X4gCwPFXG8wKYN7wPrKpJnXHhV2frZaaIbCJRRPl8Sd9hEyG5vJQQ3gUjq3QVM8od0YeyWNdw"
    "BFlOdKyW3sN8g/unBiyg9eQy0QjeOKFzmdrT1Bsz1eqjadAfcBX0LL1Lumpdo8n75yjhY40vJNKcVATye2wCL9NNwxrBC4tmqOn/"
    "KU2bsP7cnWtGG/waBGkC6ZfZmrpnF9fTdeOuTAnb+jhAgScWjH+tWTTDOSIdYBsNmkUEUG0WQFknS1E3JfEhQmJsCYKigLpXSPOI"
    "Xj8GkGCsk+0JCUy1aUv9m5wfSue2ig6sjDA/o0DDGSV7oUayKUFrSAuPT6XIwF+lJ08SBbk6+jWj1HpyepT1Y8ih4SoiFwg7W4tf"
    "JHdJNpvJU8dKTaBefoaCeuWcBUVQQKuLvBTXBwSuXJJ+m0ZI4a5OstK1f5ErPoN7ZZg3vctoP46Ej1ZLYLLue7py3HabI2JiYmeG"
    "thpMD/ayQnOYXf2zbhaUDb4E+Jjzc0l6KXCl7cHQjG/dcKv+ygXDccHu3sHZoHU6PwgHnNEQbNH+qDb17oySwiMbWs6Oz+Ek8lCn"
    "9kzU8ujEFzjls3OyTKWniIwU+khwe+pDKQrfvuOO4yHi/uhejTKnCEUq8tM22ZTS+yhvA1Cb/sTS7zfw8Zu7PbJnrbt1odtHXZsH"
    "YjXybD9YI7Ny1a8IKLG5kMCdw+t3On/yXS9PIU1uNZqFtrU+f9H6zPT4+xBXtdr8ii4qo6RoWYTe5FV2GPq/gLJAfQWFMdv0fxoi"
    "i9fmelA77uGM0HYoDpZWRzR9WZqedP1F4OMld4OzjNYU8BLZ9kfIyumlUOvIOPGWNEa5YqzRYjoWXe5bV/2WigJXHwdM4mmbDsmi"
    "4Bu5fxlkyDk7+Vo8daykTfh4+ebUB/97N5a/hJ0vjZl4iKW9EjVEP5zrKaenzKwwfWkcFF7nXJKz5paObMtD56FYomSJ4Znr1FeS"
    "ZASWipRGqyhCxwoE6hDtc/0UGxTQABv47BtXN1P1LPIi5Y+FWXbGRQ4FBWIMziGwgo65PVHqbVqsC052vGrWbr+1okN+E/UB2VZE"
    "iLFE0ddaypxshZCJqaQJoBOPmKQ2Yu8z/7h8abRg+sQEYApi45MCcNcP5eD8We1ujs7UlS6SBmX+b/betLeuK8sS/CuG82M7Epbt"
    "jOlbVJS7MrojIxMRkYUGsgICJdFhpiVRRUl2ugsJkKI4z/NMkRIlSuKsiTP5X7L8HslP/Rd6rb32Offc9+6jKIcVmagKQLAl8r07"
    "nGGfPay9FlavBLaCS4Zxj/6YJWwkXR3xhDySX7c43KjQgGiAw3uKa7UmOuAdDUg2eVmdVu9FXyhMXjpzP4xpsKlLyVOCQQjB2dJ4"
    "0v8wPcrsDdLEW/dYcFu4JyiwpVAO3UuDnzrzEE2g5QEQ9j2SRdBM6JX4PgYuktayJkyAM0xhebE9S10sQQJAaBaTz9gIhf6+ZJsy"
    "LHqyr1XLuTy2+r49XJRmIZDtxTArso9QHaZICTLz5ZeLhXuUt4ijwMcPOJ6wgO112IQV1KDlgogDQIwFggvpBAumi6fAsz0rXrtV"
    "oosyt8D2iblB2UfNYODOd3k0gK9ft8kZUMzGn/eS4AyFllPj34s0NCYU1SHdsjIZY+xghR+79IAfmJtIO24gocjJ6OgSKXnNdQ/8"
    "5p2Lmp3zX5ev6O9HyCaoXpGXxkugtep4g96QPamW+9mo0aejkWh+hWkew4557wje43UbSqt5G0Z/wqBd8CkZ9JFkskfHu0XkO8/I"
    "Uz2zE1pzjWx+vk9qtYy/jJBeRLPgDjB+NJdgVjogsvP0PhchkHn5Yj8cgsMqzDiD6e5VTo9QRK0DYqGhMCM7Z5BjGdCZ45Qq5yd0"
    "bPRzwI4w4kly39c/BcuQMmyO/LGNxUilH07D4GvC8GsIMFIKMYkBrJQrj+h0b88dgtENkXgaNuYJKyKmBMdza2KRf2aBKO+Lw6j2"
    "DMZcnW9K7UbuOsCMfKlvmeZi/h4tOlb/bhuUHpEr4Pre6xZyDMsNAyTvhRnr/uFUojEqD8rhUQOXH+7mocnpZ0OYGr30oFHtghmT"
    "4WfWIXjPKROxTfEQJJkd8sb6ABVNAwOxMNrgKBnDOpBtexfFG+7VbfWy/it7X5oDe2bTT8nezrs6EW5NvkStrEZd3q4eVspXVPmr"
    "z/oAjblwRvdjvggPb7fMlFOgVdh4I0tY9e/78FlLolI2CdwuW71UPL0kEcsosVVRww/XEkYsX+iv3iC5C8ZrHGyctm3KnqQrzyAG"
    "XHBuFGISOjbTnr55Jctu5f/O8tCObQ7iaaAYejL5XKEZcTgLO0p46zNaxVgkq2Bwa/cGPFtn8A6FpT7pmir1bVp3AyvN1rs2iSYh"
    "narYDPhubHWisQiaw17ORnpZaxpUGoezqpInlGHsODpqVspPQG4UKmua9Vvgn2m4njZcarlUYhuSJcG3DD2R3iNyp+nbt7g2XwCy"
    "X6Feud+v1VQem2cQZjsOWz46ESUoh+Y3byH4Taqkic/0qF9OnbuA96c49UMvLU7s14JneIG61eAuZ9X2v6MtC5vaNEQVsDoa0/wL"
    "aUlZ5WVXiOI4CeGIijus2FiGzRgTJmyuIiTraJkMrZZ5lPY6kZRYKOz3dsFaL0eaZq0LagP7FSpwUP3Exyxzxrpk0AntDtgLLEyp"
    "r+JmO8iRg5EMnbfzAa/RgyEk9hOL994w/o7chNxAP3JkpUf6TCyXHA5qM1NlQYenUvY69ZP2OvkDfNoD6/LbPCptWxphZPts68BZ"
    "JULzXd5oaiRohM1WagZ1EtjuiDdpFvAcz0SMycJr1n6gOi4q6MJm6qgdThfh6BhkP7W54Fjnvn237nrggqOjEFSoJbwd07ihYY9o"
    "voVt88umRQtytrMIJAymztzBhydt6+BziL4FfkVg6MP+NL1o1AKRziX8WLuX97CWWzqQKAu/tkzL6mIF6R2jeRvEmIPUQkCMKv/B"
    "XF0sDJi5N89EsMeBxMzieN3YYRkj0fCVq4uV8mTKozt+jx6EQmEtGbkEqcZvYtrojZVGJkpjT/gHZfTYODm7mWdBDVXwlppwDjMM"
    "bz18EgIM9VEqgaYdQjIW2zlhLJz0ulvsGZLexbri6A4vOVeePXJqkHFmEGvUEYgEgFIZc7/CpsRbl+2+4au4J5SEM0oVrO+2MZmt"
    "s+F9DOnpw3FvJi18eRMRjtG4IT2iL+banea1Za8/yHkyR4bb750NfKUZdpMCwy4frx9jQw4faUPHczhTiA6JAlqVIBItoxncjBoN"
    "WO6RhPvaYcGQYgqsr490CIs9Hp6hdyZZ1cU0bQYwmXD8SlvGZzE9qsptlP4WEM1afzTsCvaYEp09IEwQ7lUz8zIKcRXvIK50kPS9"
    "xfLUMGJHzuCjLnh+OIeCycVzks/C9s78mJLVbgoh8tjVIliTR3SgU5LxWBkXXqDcu6jVcjaxKyW1VKzBxoTPADCAzbrJKTP1oduq"
    "K87IT58zXm6mVQIoAY3F8WKVHTYg1ik96OEQwLZPDadHc8hcHewjKSaMDHNh+IOr7g+c7K0qZU5/xpJ2kUBDbCK6Ci05hnnxTXl4"
    "SAkBolN3Bk9cttO79AD0QDkMu9+qhJpZyU6Y0/sidjuRm2r9hfHNA8MxTtx/IjZn4JEx2iOsAWiLD6xw3q1+HPLOtLK7LxJE99nz"
    "CUWuNaK1zMREdydNpdtbctBgt1G9Xh5mjGuzGTk5eZDBfVBJQx+KHj9ZDbpHEOXjZSKVkl5DBWExr8VAlN0RO2vej748rJECXIID"
    "ZKeTYZL1qvK11DXJ59w0ldqxV3FrSHsdmBI3x5ZLLTY9/u7xzS1O1nrF4lLCVCs+WNWw8EIdtCvyA0czil5sLgnCdRB5cvEhU7e1"
    "EDsHzSbPRjyicfkucEazZpO0fUCd7ChCQJndWvqfEgPFw8mkpqTqs/4IOzY9OINF19PjlWKBsbhfzMvORWb3D6bRwFim0KpVhD5Z"
    "BZrp5yRgRXlVtMEKPklGjFNajs76rvUIMguEvRvMjqAVSKjAC7S6h4JNgrB32BGSVWLgSeGHu/AXNz1r47RGPcKC0w5uGCe2ddEI"
    "5SnC68yHx+RMvqIlMjZMBvLHLPnGVEqaxLP34oqDUVp6QMLPJBkmSBHjAxKJ0XAwAleCR8mjwg5KkXZx6/RR1iI6E9b0cAyfMlfF"
    "Is/94msuJyMTPXk0dnY4KNeRDAgokkNaZKEF0ZyTJOOYCeUw9VwknOBUCesfttLXFlN13itCNxhHO/otqgQOQ3fpkggeHCLaT7YY"
    "uAjwGE3IgMVFiAku9hZiWYvP5Y9qx96xM06CQolr2EdWwhgrx37ZjNvMtxuFoTtiBkep9s2H+ONw3faX7GXEwhVoAWt0uadsiixx"
    "W2HLw0IhsTTYz5EdHn17SqwoLCt+tRisZXK8ltoJe8xUrpZ8LZkHlABb7JIXdyNLzdNkvEcD0mI7gCtc/0dtlZ0I6lQXO0DKAZB1"
    "JRigUZJzZBTvUsZWm//0Pgmo9Lh09NtJZ6ZYTtI58XZapEE5jHfQPfM4baFIUJQvLHtcKNHiknPFlu7tXmOOj0Xr8KPKuczIatxD"
    "td3rHjG0KQyJqcqcDrXCWN6vnrK72nWIJjZApXam5ct7hOyyQsGr8txGrEjbO53ba1/87A5h6nwlDIrmgk5LKztbMr8USTxloy3o"
    "5RQbuw+b7VG6lANShX1KpyCSFtBtvyiplYb1bGyWpz2cUGjE8igBtRDAc4/MwzJOHktfmnDbln1ywXMdbZtOtNA6IKcVzgIDxCf7"
    "p5sWCAdqJG73Hisbw/ftNWiy3FwbBcNSxH8KBFVRkEXuQ+lVC37TlKpOiOx4SA7gmm3jMGJ0asU8N8QVhf+GU0EJXIsk4JbpyVDL"
    "BlHmyfR6CnE2SPCCC3V2T3pk81jUX3H+9HuO7rNj4VgV/seSDn4OpyQZE/vk2PHZ3Kua/taVxsY7CWZjkBpCNED2dkmnFbyC/p5I"
    "wqbMQmUXV8hQRAYQF73t0sGPcNuR2dZQA+NuqabHCcVJCs2gUwKmh07GvKWD3RSR9VYPukaQ3s/Svs2VNKCZ4LFl8LaccGWDQyyQ"
    "k8bFWABZ3RgeBa8cB95yWQGg1Wxcaj1KASMhZmGewWiT5JjAE9xCLevIwpQfTUdf6GyCpSjifq1NCObktK8LoWB0WRw3CcrL25BP"
    "R0rpw1jPEuTw3axrzQMx+JGadSluoXEE1Xl6ygtqcjBSH0vfRVqU8W6b9g518kUIrbuxrE0lViZlorcC8tyC0m0WLy6D1ODDSoTM"
    "kfuWKKhmzRIKz3hQ2gkHSB8zFKhn7o3FQhHAABzZ7sPSVlesA+mHorQtP33ugnz2F6X0ABsQqlWlYHcKraQYbr/f757ayiTrhXBm"
    "7e1VNWLpcfIILEWgK3A/vGWTMYmRq2YQl4M5s+6H6jRXG4/Y1oyJ9DkLQiOI/zYqEps2KEqIMF5G9Dc+a/WC3D39qHh8qKqoLs+3"
    "Q//vi+Pa9o5t+YY0FdWYXcuMYIcgKU06Zh3KMtiSFbK6WvDHHMIWEBoXNtd4B8bmlrJXuA7fed+l3vSMoUlfsnEE8OT6Wgntd02K"
    "pyLMqWn6wBiUJbnQKxoGWdkdPWa8Sog2Z4aZl9Qj2fNzqaP4jlTvYR/Y1bi7HzEbgeKzNVopS04K55lxmDHPTWA92/yGmvQSe60f"
    "7cakuI7uk8XVk5fj2aLmU0YSICo4D7pPcb7XxRct8GgvpwOA54KlcModW0J69QRodK0e2t41SsG1nTS7eVH143J4rCznpzFXIJ+t"
    "SDhPeJpQJS30zGpd0yfRgMKaEM4PJgLQZQRCPywQxoFYtaAwEdeQB4WHrKAzHuskGewEg0QCWMVA2LJgDWpgk/+EnGX3axJ1dm+V"
    "5zw9piBaHnm0I/i89jptakDR2X5cZUw99dQklAxaaiY9svt74nJkLxZRoLitOoo6bncj+DRWu3ktGDOIkJhyHBDY2o9wA4HbgUum"
    "O5HQKddQF5F2jHrAWDM0qba90otpx+vFx43uBrGaANJ1rpOWY3bTMd851yPKqzCQxGYhA1xLDJXYKtMyywURqIfVPMlsGU5eC5H5"
    "RbRyHBqZTJBAdlj9YfiXaifkz3mjpgNnqgV5ycz4ycpCkgQUYz0jtM3OxO+pIKdQqkreVkqPCKgqRYnUU9HX+d3BUMqSly/PD3Xj"
    "cnEASkctdMgBZL4/wAWGMHoQlPrz7Gd6hN7cnsw1uJ6j5/26Pslx9D+W4O/J2nAcYqMQQpOznQPTYvaAOCGoWJC6Nu6iFnEXEZqN"
    "6mLrU9AqoPRs5TbuIVAi8QUHVjAZYu0rDT7Rk6b4d/uBiwzCwCsPYCqtplcUcfFaNVQr9IRCwisWMS5GltLuS8agZIyCDwc8KPaE"
    "lwvOWANBJH3ClVPiF+eHlydiWHQSa/RPClYqPDF36sOpoM0WmZx+8tMP/q19+IOffvYBJhsMTAbSHwtv4Gx0SqoiEQBQE+Khueao"
    "rpBSHYPpptzbUp5ax/wI7sabJ9NVMb1RU3vV1llf9XrIDyct0+JTEYsGGuaB/3ij+y4j946SuDDYoPGrv1bTvENpj02zRlOSWPjw"
    "kUiypQ0jtaPv7DDIu1kJm1eMI7vM+LqkEpu35qel5ALjIt/nUTM0c0R8hJkxKabnpcUVoDxq5pcTnrDYcJYAgLbnrLe3iw0kNuDJ"
    "CHNwABRhxqeFdbqlcROyfeo0u6hsQcysg5a8+qwpfBiuOZyNQu2BMqojQCUj9E8/Nd31XvW3xLVpDQM4XdPmFz/CLMWoX52fbT89"
    "HuUHCkhmcKqTtKb+m4Ro5lws3AV01B0WU9zOaDX4oLPMYo9T9eXDL3WNQM4RYRaqTxlrQmzwZkQOGgJj6SSWApjbgcf/1jxqf+ac"
    "6OoFji2MWKDzjwXyGLRz+1E1rbo5TA+qtM3pxBKVrrrecOOhvGeINRQ26Q9YrCt2FuayqeRSI6WSErk46LQobHVPPM/3ctK6omZq"
    "mNf45N5JTJx/KBZagxwAq8SqiMwRZYo3R6ezxidi9bTUsKI7ioUd5FDHh1h3xHV6n+ttK5xuj8Kv1dHCZp0Yt+9GOQ8gwTA0VqVz"
    "0Bf+acW5aONO245Pd9d4RxiqOUvBTsxrzgJBkxnGEQo5gtYvEUQwEHVnrI0CYCE+ACa8LETXqLDCbDskCX2mKnAfQHwItVDE3Yf9"
    "8GH129petS+ToZ08UFtq2zt5+cC9rf7BTDUDfRaQTxh4o2IRTTXqaXC7jq3VfGLfStP73tHXpWCcBXgj84aBQ2GeY2YJFGxy701U"
    "zG75tpMVDh7bH1Y2jINjNwuKrUKKCDGnYIKAz6jl5XERujE/hwOZVRa7y1tCLBuWJMYiC36WPOt6HrVfSNFlD8P/mgtZkXb33yY9"
    "l9IuMhKP3eiLo9uMx+XmVsjCxwQhIkkYS0hAu0A8+AOwnkYOUo9bMCPpgzCLNZIbjBSdJSwh/shCsZQUsMwgPEhKHdbjX7hkEg6A"
    "C+fqMO5+sID6Z8Iwl219FBOEllrbEVNNdpLn6m++eK1iLAk9Bh9G5+usQnB3FrZhQD0/ijACQliWaWVgNb/C+sD9aWdTWGgnhBgo"
    "v6wIbGEKTS7OcUQq3x0AFdKDQrfpRzVTU62NTX8A1323P2mBi5K3LLpZdscLqGDh3CVO7ew51v4bAsUFLx5fOzkcAgGH7ufsQobz"
    "5G+HCJnybAEWAySAxk0Tu3dPGE11vxrnAzWzUZSC17Y8DJcqbd6mxh3FWUsrjIpOWp9kvenVU9dUf7W+4dadXE+fjReWIrvDj8Gi"
    "uG/q3L3Bh8AYU2tzUPET+Hf4kxlqi5wt7gN/QFG6oM/r7eT9EOMjot74WqRpScosMpP22ZZE69TLswnTRYQCVt+g3F390MKix1QD"
    "xFgBooCv37dlbfODSASDrD1yOMI4Y28C0aUTIxMlYMHy7hyzdUY6WOo5ivT4xuzba4p247GczNwEuCm2H6Dr6KT/GYZPrQg9ds4Z"
    "+lbDpF6U8hsUFibQSIo/rr56vikJY56Sq9fdJEbwAsIbSTrF8Eqyle6gwajBPs7PITEQmKOfIzmIP04a2rtaO8GSPVRwRJINRfNt"
    "nSTCXNLOWTGcXpDBaTH9pYc8rZG4duxk0q4Ivr8G1Y/FT1GL84cq2ilNnjdcw9/sMmd/vTUhB8HPOJ0mjReIZ4zryBI3a08ieXxG"
    "ZFJBbiPxtxyTeWR0yUh1aGPXuoLQnfqOQO40fk/0mN7RQTavrkqmIKRYOFRP9oWOVOcRTvSzxWMc7VJ1w7GUXLh1IDJ6ZNt9Sal3"
    "skM+mlStACdplIPO3Kev6k2GK23LCbTqOeYSEvq4S4EeZ4SErqS3gvGr4vcJQlqRVUcFnj3bCAAiWosncYt2+pLaJmHlTjiJEg6f"
    "eD+aupa+ZFLVzoefSVBCg8tEzsBKSklTpVsUUr7fGPvkD0D94EN50ZXKFuS9MYLx5xYBTfajWSgX5KpdPsXgMQZiLha/JrOUCZXk"
    "ZoBVtKAjEBZ6zE1zaQZ1qvL6a+XCsLhwHmV+I2zA6kM+R9vDlNLqnIHkAFQtHDIFUSzsmYkbkU8KCiHEHoPvAkIoCTVoUxwvUPbh"
    "OeAQljr3w3qwpyWPrT8tdnEQiai42vkPea3+el3+AREPcFERlJWKllu17mkOeF0tYlC1UKUixv7knj6vXBg/a1zWNgEC33Cbr0/E"
    "FVtFy1Pw9BZnXb5Zd+OHWLBX7tZYq6DHhuXOmVQaSZyMoDN40cL53H0lNVcujYE1Z+EydS6Q5LH5CCkZJAkM9uYp0yedruRiWWHm"
    "hlamgqbMPf3T4SUmuCDxQMmDRM2SDHDGHro1It51zLAMF7UH5hYDoYI/+exTxXuGAOvJmPSrd5MzhSF3ZamBKHyfo+hgEI9XpLz1"
    "YOSw0TDIS5P55d1UywMsdp1ehvFzb560LqUqP2QAm9hPB0w1Pvzw7PFWAuY67eTawn/9xTcjnQthpJZS8KEebI16QvFNw5L6ou5G"
    "Lp0rBaMKOZInnYgnJe7LK1VQUnEUXiy6eAT29AQ1t7DIuZSD3IEE1SMnI5zxIKiYJHD5BXAug2wBJMn4u0mninRRs25IuRXT1/KP"
    "8Zb2sSppRi8uay+1kQqzilOo8t2bZAz+5J0UVUouBI3xMT4cS4dW42Hlysql7mh9HKGDa2ppN7kuU6BtfZnGiXE92CqWPxOTPdll"
    "MxWQ4LbIW8UJfW81pI2CgrruCKxNhV76h/+xRShYmPTs3DlIgorkXmxIN2n6/U4jCPUcbeVXTbbdaDUfK1uae0U0WDFBBNlyCiky"
    "3svq4E5wYW18lF/ffcn4B9422ssjx4VFospx7+yQvfuo2QVne58bvPC5WZ4l10IQJEC51VCIj/XnmgnODQRf4x7B8DVmETeG55xA"
    "Pa31bGrQkBF8RamWl3om8VY8fgdXTqjz4yoDijUjnoDaP85Ik9HYqGuxZaNmxheAjNfbMV3+1gLzD1OgDbTi1aulUhL7HVZLtZp2"
    "t9Z1PrH/uudkf5Jpi4N2Ikf60FTaCmrcgCVC9qltzSLS5ljgQNOLzgrm4bMkvFBgpHYDCRZqqmj9NPp0yYOzIubAMpMIBTIF0cXS"
    "tJVeptE8Ki5s4dVrLpfN1rPJtlRroGCtnM02VzD8Q4eg1CHN7m2exEF7IMjQn8M9UqE1YPeavpferuJepc1pFDliYp2MWKbxAcF5"
    "9DvbFInb0cGQMzvYM5HU+EILMuGhf4/LMmWpL6TSfpe1WM2/XUROwfxnm2orJ5vHBVOb6mmgz1CKGVVaGeI4jqgb+mOzq6XFIUtM"
    "WVfT5rFBLfadrmjxtZFsj5Z2DsHCa1D5dnRw8SebR1Fbq6BYhUwsKTo2Sg9b4SqEBway9iWx7qdzPEglscAKItxEawdK1Au96k5d"
    "46wSD9YWi3XouuPcBDWkdffUokAuWiJiQH+Pq+M2QSXVqwPdjgiE391Y5b+HClPb2gcf//Tnlz6uKsYUWYACEcGKPVu5SbdflPs7"
    "sawycSM0pG0o1FPajV76gAl59i2ydccwwekJHEUKEEETgnLwjEhmeOF7y+pY4nFoc4d5JLcKUDGvNz3h1UmO4XOsHA5F4N0oXQLe"
    "s85t4pIjT0u6IXQioi6LdKIMN9SS8KsPPr/0Wc0zbqED6Us2Xy9OIEoJln7miNC41+su17D+Gn8iMVz5xS4Bhl2PiWAIBWvE69Aw"
    "QjdJ7A11TmlqeYD2zxKPZK730s5FF+/twBz1/kzbzS+aGm/eeU/rlwv3x1UmDtUksJ2vHSG2zyS2mI9EIt5kA8BRZSycRwj96XA/"
    "fc5SysMVia6WNvdMnbyvPMBObzdYncPsAUXkurcTtZWqB9mPINBRrU2ilz3rbqw4yvxgHJqM2nFi7DXPqY/Uq4u95vl1pPpz72CU"
    "NOzvc2oBg4Ys7nuc2J9UhRJFg1tgkcAqFs1RYn/u+TcBMtii+Bk27geczVfgYXkQvNrTjZaTrmfU7zvYVRmJHxFZM/JjAZFy4ZnQ"
    "KL3PeahrApPae9xgn1SdDAKnaDRVu/JFzhHVWMYCGw9nDObAI7Lvj6m7TeVFdD6XJ4250sUSmUBz5rc20+LsJhW/inGsLByRnwL1"
    "H27g/qfnxzmKVnhsHbcXGPMwz3p6CWmyi0ka0oEq4mIzrPF/nzN8rQE+aMPVO/kMXnCtzdfbfopDl2CvNJXHo3jmKFYgvZAO/YO9"
    "5dKDfskuIoIAkILNCFYz4CwcPhNnI85NVCO58F/Q5EUeaktW7FCYuTx6LKWFcE6HI97SIUIoIXMWPHNrPmr+1X/90cc/5gRsIzlc"
    "7nl2MrOuc66IY6jP6KlXVxkaWbgqGsH6phsNdy7fRsfDl4Ul5dwHEparndnSwtLp8r0yJnE3JaoJX6ivO/d6+HVSokZmA5istUcK"
    "+EWOevfK+1wJufdK2Tht/sl52f1UY+3qshWjF1ZS4dBG3hiuBR6LsyvKczoeG17dWK/MH900KCsdPvE8ru0e0sE9JSQzZPLDvMMT"
    "REWX0DdQKILxeLK/vLbENIjNvAcS8JTay08XDcvcrO/prWhtgEt8ccwOGFvh1L5sf228gahVoWl267RlVOhqE5/D7ixs2OrtSm+D"
    "dDSKzPbeN25dN6WRD3+o+0Z6pNw6TYu+6Wrhs1Whmz1XdtiPrpY8rpmVBZxqJt+iB3N/FHmagUnF3qiR4FfGehgrjvkJz3JdKKdg"
    "ya2DNWKXeMRo66bv0RWxUbLFOeoybcGkxKxNNE8/9DLHdnvrIi/c08k6L/x9KJGjoXzmyJZ6s5p/uIyt511s0rSR5k1mBIn4LaKT"
    "sd5AsP6nLnLS4RDAyKfkXSzlBqwaaQawAVc2fO3NLcpF+d6r+nvcqGIZm3H8913E1bP5H3kd3667c/lq3fXrNd0yulefJuvRON4z"
    "MQkjbUe4mFEPGP27o52Cp1ruYhuXUCen91zPBNMobwcvjjQtu8KN1D4iHHECm/YO/SuQlQ9Mgu3Wu4rwdxPqU4UCVj4udNaIWKUz"
    "P4C0XAZ1jchTtOwi1acLspLwPClosXv0sJ9FhXxzqBQGVCkVUsKQcuKvEQEXAy9jArLLEZ1q3DObRAG9YsUE4C3XgjWyKH88FI5N"
    "PYyYuiEkhFa4DMDYaN/KCiRA5Guk8N7AD2XrSSnwpftIqvsHtl8AZmRSq2Mp80SYUVu1IXywtmYpfMeOmqAAeE8jWVzjl4K6d+QI"
    "B3vULN07ZDUKWRu8Tkc4rEpyoMVTdbtvMZ2Cltl8141Uaoglo9Z8r/BXKLucTc9WcH35wWjxQ5qaEXwQdy0Gwwr5d/NKZDershCS"
    "iXmbhag2Bknf2hvWbpNniskN7L7rjVeufHuuhmjYo+fJiFZ8Jm8etE40tTAxqoWG3a/7n1eUsj3jtuDTSwnM2/uGu+WJM4Jqe0qW"
    "9L2HqqpwedkGxciEDZqfGV0bKGxZDloIEDkFKyJqcGcBfjAI5RSWldcnaIGjIkbgMzAOrmH9l71WE889487dq+4vVxJUVWgLX5oO"
    "K4lHYqkHiKZJ1ND9UbUhxFwa17pol7wXbmk8dLFvIkzDlgXUkt1xG7sqNXHB2texsrmEre2EMboNCgnZeqjm6z+0jUjkasIGGJVW"
    "LBGUlZZbvYGkvxd9avH55PlmfaoDnXEnpeRZNubq1BZVutgYqkeP0a4Ve3kfqM5V3arqpEeDhH3nZGofkW1tTsFr9XUAdUVKwV/+"
    "+keffPLxTzg5YRxNLn1VC0WNaprObiC9WoRkPRttLm9AZBxv2eUSi11AuXRhgKwRhYNGIezKYC8Ht4HB2empabLiZJEFKGO+qZqR"
    "dH1EW8p0ACQom5sjFZgwCpppNai4vbWgvQLXXzrYI/9vC1qg9nIGg5o+CajYRDEMoI8zma5S/2M07n53NEfpXTTlOEU3CwjNwxUN"
    "eyifA1CVEQ+3dYpPyMH/RkrFRpknLfiuMk2EIcfViiZj24g8CA3XFwcikbeoGJZAAtRMhrmQzogSJWU7DywaSM5q7Hgqg0Q0mPFu"
    "RiQUGdhb18CLCnEEEclguvDf3GjWMKxm/t5mWdMPvYtprVBfOteyfvZZEuCq78xYfLIRDSPtsssiT7G6FU1hMqouvmrBf9AH4lof"
    "7tX3hNrMt8+R6enxgRSbIPEVmwF8onv6Y1fuScvaScuKOqUSSBNT+9DJHiRbFsIfgOaSRh7C/9czH80tciJWFI2yExiMbRItah2U"
    "3jy1zTMXXoyZXOsXnZkRFJUG1v7Ou3QmX+qRN1KlFuXJ0vxH8pWl9WfeuQX9Qm1mMGzZ+KB2XUs4HEUElCsamm4nwKTwHV/H6IaZ"
    "G4goIW8ENfCL6/ENWQdS9+PvjtdTMJFxKHOHGlQ5PpI+4q7b602nZ1EbEebeRKVEG6SVkWuqwdEUZLoI4gmddXm3oynr8NP464SJ"
    "mlOhp/pd9gWves62iMphYWf8JMkH2/kr7SGdvCf7rzBWOjG0yUu9bYSM9/YL5o1/4lrOIWFKLRTdpeDQYnryMv4ITDfh8NUx5hgu"
    "8btknRZ/9/sfffyzTy/RKqaPILk6gEWRCEB6smWj9rnF7jFAadpxtDy7wLmVCK9VugNk9VVdxrpmvF6Mw3q2J4W8xNVYtCtSH4ml"
    "HnUHAi+U/1LlKX7DePvzOdEaJxdsa304unQc8Q7h5uoA4UqkPmSnEGWiOpFTgc4zD/9C4QPvHj4Yf1b9k8BqGK/C/riE08D1rBNr"
    "VHn8nDwVrs1tIvxVoeEZ3+/sRCIdI4J2O8ZWirn07oS62MqSeIa0C2MwJilNdQZHA6uuIBXfbB/1GERvOeAD/JjQuQmSOovXRBdZ"
    "MW/2Qh66j6ahu/EWJDYKmPhy82O+ckvMpVNuDnRT6OXbN3aixG76igt9J7F5pAaAJjWRsfz1l4VQsRDifMhriu3tYCnSWtD9bSH0"
    "xnURrIGfDW2dMUuhReE6iFHRGRUW0HRMvnHkpi2i2Iz6tiUTmTVEoP7DLp9Er6lmNNz09mC46d0dNhmoi3psf5PkxeJLokHG/bC9"
    "CqmtOE6u+hl6reJX2YBS9e28YR3cYPUfHXygqEjSPjWaGptuGNGgOgNG0y/wcNFV7IrG6YCPIBOMTO3pRrt166lbUF1tY6GNaJbN"
    "U2pxcfoRrRy4R6O7FR2rSsmg1bA88Opi2Zc0oyI5aGQtSSX12K1cPkRiOlE2sKeLTH5xSYK5Fms9+LPp0nHr8w6Lwr9xzqqINwoL"
    "42eVrjxc77iN44FMo2NZAfp15uR6Z+/+UMXGsfUQ/tvjoH4YkzHjtCCsplWazfAduafGNhPzFbakAqgktxaFSI3jbjOAh3Fq9xk+"
    "dNNRm6iqHYCLfdtsan/8vAfG93dieU1oX9D4S35KsN+sx11TowQHmhUQek4sqwuy3A1VGwadIn1nDHBg6M/OFZmF2AODp94Y8JSL"
    "uW1kcsi7bVWbZoOAz4qXTZcEunvrCwJqhS8ZfwmSTt1Pz/me9kH303d0hu0qF15cP/v5xx+nRAtzsM8BtBBOcqKdu5qZdjM4remC"
    "9jLeR67jcMASK10+BwqeIGH5bC/jYgfbgJCIJvEu97XFZm3rnv8X514gLktSZcoVISNt+ffYKHO2uMsSk6VuOd+WI/3/yDoyXx4/"
    "NPlRNBKvu8EBZqNvO6zdh1OKB0vjHaWBNZ2HhflYV/wCbzODqWnvg0ZdrEMpPgPZDJ9NLUXDYpnm2D6gjrTQNiDDJZ4Qmk3gBEPz"
    "QNZRqSNWIZfMtcdhUKtNomcRi7NXQizSVv4I7zcyHP521Ak4FwcLKUQQOhg/G2ZFaVJDkT5G7UxflTQTrTE+kEgDx3MjPKEZFZhs"
    "0Sxkc3tvNbgkHr5bPiU6Ef4eG68S+hxbEeocywcBtn7P7frVOZS25UbJB1y1258lPXucztcAZh73mkJldBAqt7gBfbTNPPRFaNU+"
    "BaVwLKYIObveeLv+3eLUmFB/H6ilT6sslTHdVGymAA5MzEIk6fT0OS5sup7fHaNpeptSpbUxlsLMplfTRXKoUlf5k3UwH/BsBoTs"
    "c3IARWlV7nzJOs7rzXPUpgsBnaHi+FYQytvLFu+1o6a67pFPER3PAktCctX1aaxOSIEG8Kx+BOjFq8fSJCU8docKfAArhVxs/IE1"
    "+b/yGuLsUz9AChHmu8fl4bWT8QHkO0MUHWITGUg/g4zbVZkSx73AzB32p/KfnvI1WDwLoeyJfYXkO5FrQJxNjASO/E4/5gNb9zmY"
    "0ujoXcC5K6qdSyZGXCNI6Ik0853WlWpZf9rCygKH97OsCrNbxVWUmM5KEF93byYw0ut1N27FQNqw1bvKOSm9ZcmvLB3FK6IhR44c"
    "kmKAqgf5qfKLEeUcgTWU0JaqrsoXcwkMj9WcjPMet+hhk8ODP7t8Q7LSP+xb5IU14okmtDSLMEaZE0pgU/TOLTHL/OmqShDxWu6D"
    "AIqjhKIoosI1/oybwlqvvse+8DTu99wV16GZXiGAibMAL58s51QDUyoekUs0pkyR6zSBc+/DIclw9y45YnqWqQQ3AhJkIiroowDm"
    "BHJIqVz2tjFXsn0U+srQYqbKa0a8JlVlZWhaEgyoP5xUV+yROcqHx6X+h8z4Hi074BRtgI+eRkYwHr1QwhhetwxFK51qa3WU8I8T"
    "pLdCuce6zIMMt9Cu/zPqxlQgoHQhpwwLwNgPqwBKemLq7opJfeue15pBbm5irF4lZyvKJryD6ACbBscS4TNBjSwRqOnKPAZqRS4n"
    "t/6i8VuQhec+yjqO0Sw/ov9k2lNN+h3GhLV6AV+mwe/58qQdg76WKpgvPiKOlqkevrBeVSYxdthVcvmkd9/r1d3R9K+n9E0Swbg0"
    "smiwx7FFBtZI6aFyRzq9HpNaNrzwdlQUCDU108NlhSQuKuFGEs1yILuDzjK0n0OJAOvU1fd00vZ1sxSNIroZqDhP4PrmbI0av8ze"
    "g/DtmI/8buchM5HzSNoflRffxO5uT4paRjT/En9IhWV8adN4mT4845ag6U4bHvaQs4Ijh5Q0Q/8QODIto5yX3OwWIq63DNIIfjsT"
    "LSP6sLxLpQD1fMrp5xodYMIh/YloakPeApTrXkJ/zq5S7g7gs6RxYfoRyimS2G9kDq3cpFuj9wOigmfcPmBrQG7jUdt3B/OmCXGs"
    "jkBn3Wcxk4+mXlTvV7X6Y1Vf9e6k25iZ+XTBn7O3I2rGRrpVExfXSQRAncyveo47gNmSTES3ZlxajpE7x810IjDrVMaHq87dHz7v"
    "Sxq/cLW/2U5x3Dk6LfRxx0Yu2eyDeQqvWu6KbzHBXAJ/iBbf/Vc6TRmpGme7ehyDXkntrkmyaB+cLneq9AtCpFjVV7N4SLDYC6dG"
    "PxpnDlMYdM28/3Bgwhr8lvXzoMqRKVqYbU3vHinqfKb2xs7ddQGVomXFjR0WEfBzfPmDeepYWX7d65bLGxpwfmbz1Q+3/f773Tro"
    "vuSzlCbx1KMXFQw5d91sQ4Z1mdN/IPvCAXV+jAS5M2btPbFjY8cjVnL3sT/lA+ud8DPLICBsmYzs3DCdu4A6Kv9h4kQgX1pgYwcg"
    "s2BPAJU+krwwYSuT2Nm0y6AS2SFRrmNoAvO76CgBtmKZ8jGpc8XCls5CwX6VEn06nrwHYLnWQ6rya9pZ/U1dQ55Zzp5eYE4+F3QZ"
    "7ATJzinjG+tRpyaEsbmV9t+AFZC7aD+mtQXr1TqEoZG2VMhw8irmWdJydyzgQqK7Ki3OxxxU8fkJKwL0w72n7Bt6MJtw8z42Xu0F"
    "tiqJ+dyygEGUYuFAro0x3VkhputZaaRFvozS/lnT026OpPHBLB1wFsBQXm+u6Zf2oB+qSxPmznRqb00jIHgZLpjRiVKbYmX7bZTO"
    "knA9slVYNIkMKapbgiql8gBYtJKAE+Uo85xbL2tqLdBRvsZoJSPcnTQewqFyy4YOZBmcWpbdlV7dvzW/sRdDfxhhS7EEF1GEH6YG"
    "Jd2wkW0/VgucGRRM78Ga/hCGo/ELlPHv3skT/VrLNclY1KZf03DE4yuawopXMB/cODJjpgEbncZiaRYgI3lNsTVaokj6L0/l+aId"
    "jIfDJ8Q3qvufPSRxsuU3F6R3p+379eVbTQ03HStfOzsZpz2foIzCFVo18jCcDTWI/2EJVpIRJjpfBdct3AHAGlHSGyyeoAB/vnPy"
    "/JESOPbcaGxoaLxWMSm5uTcaZBsHsNjDgD1qRvu3aLZ9jgMRTbG87PqbbEKBSbFqUrM5/vQ5bzbeqb8NCu1/BofAzbrr+Nud+rob"
    "H3y3jx6IDfHJ4FMGXsFZMPngu4O+D/6PJFfGoScRkaxBxqBzMdEusZdhB4GXYfK1zL4fOgIeOb2W6ZQwH29SV+rqgKgGOK3KvfOC"
    "LVK0Q5q8rWvf7YL7qd/ItHqjVqnvXnWtm5tcftVh2rftMVPe/9hFGMJfMoy+ZxjajnggGHsyzdDuMZ2AvnYtHKdWxSYwIfRYz5cU"
    "KLQWUjEBq1/yecGOB37crg4rpL2AmwjmLhWxKGuLU0Y5b7LxLhKfmUEBBKk/2IB0mcThsaVgsVkKs6EgXSua/yOM0oS5fIjFCoX2"
    "BK4sSMEgsp59UOpZKh2vOHYNEIC0QqDm1xSGGOEQ5qEbUZU1C1AMcWaAFUmwmSLczpUinJqxY09fjXI77jaj8CRVG7sYa4Whk0IE"
    "/6WR5/4VrAb7MH6SGw85sicrPWKScklPjF6KlwvPHx+VZ4E9ag710dtcrELESR+m/k4kIA9n8cE8k7IGSBH3JKhFzh7N656n98fd"
    "tbGZZ+/JCucfWw0BEV7BJmkG/lbIVXk6QFSpEjLj1KxNxOcNByRugqkjVwPQo7CYkKvp6Xep5e5xpn27x6X3pk4dE/9cZRxpYKK4"
    "lWz7WXe0NIKqpzS9dfFJe/fGFVCdXa9LPSttUagxkUer942JdRlt+5sWinR0tqe0Wo1f1GVRDHa/lrN6isBzReC7pSkiU6S21MRG"
    "zN6J8rCi3CUUZpoXl062uFOjO5x2nTBWtc2MyIWbEo4WyIcfPsD4Jg+Mvq0v62//ez/yH3Kp168bbjcYdC87YowBzRgXZ0jonCIE"
    "EwPK10TqDiQgKGEcr5DEx7ZkuaeDZBAFWQVjqFPchdgtCDx+lIxM8dFkA5u6G9084AZXER3E9JjtdjOrSw8kcexli8FVKSpkVWry"
    "VBnZFOfHKFwYrS4fiiyDssgDzz3tjRPeAkHiRRM2VEdvIdLpOYjuplQkdRLxtxAkMt10saRyyzY/1xXEofdQ3RfxwcEMSDZ6HXHD"
    "9CjIxProTQatrTYwuB4eQfobYZGZt5O1RH6BkQXzTUMG4F3iq8wNQ47p7MUKrmAFxFeERyy9yqkn6wwlWzQ24sAbY6nfk+60E3Yt"
    "vQpiFs95XN7P0VtCmAiEiSx1b7CieTAt2j8wyMbpSLdQvCoeSYPHXCGUeO1Z3vKCoAe+lsKtjdXRDjuW8vk0LWSJCgerk3WGO2qj"
    "cuq6egR++G6HLM0AtSjlyyFae8IHGxzU65ZfLuJPArp+c/Jqudw/oGJtruOg7SWDHptL6wTaMLu2l8iV4aWui1A1VxO5cqfu+lex"
    "IW3TyCdNBSqWhrOcL/plHk8nPoq6D92j6OsgYiiETpobRrFgJgEjpRqp1nsFHjih2gE5UUkknvoQtrWPo7KntM58k3VPakrL25n0"
    "Z4Fe2TkGQA3ARdtfp0COp9JfTkyN++ydIpkXmHCw4foHFIrn/R/Ntwk443qcBqPUFrUwly4oU+dX8kSVkRo00q1G5wRd0/eeklp0"
    "imNeGqKxAcc6IgIqPFHU3tKOS9ids0i48fNSOjZuMfzq35onATT/N3TeBPx2we6GVaUORWjVOWsDvmOdPufhQCKDk+TYpEsRFyUv"
    "gY4z0coh5QIvCeD2/s0MljI0b0nObo9CCzNzhgmR8oIXDuw0qdqQaQgLKQQjJrK0DMnbuac0RlJ9juXti60OO+lrxC0Pc1ll40+b"
    "om06HDYKcPSKjp/cf5L1Wmgp9A75PkYUHhCYmf9uoopzJ+uj5a7Jch9yOIMu9QuC3M7dnGR5r1QP1MNbHpsCh484ZwNrf6tKd9qE"
    "WlNJ143zwsNQJuxJ6TqDZIJxu/NOG6PcxAAKAiIwsHHSuVWwyEtDM+4SGstivAPQSHCXNw5KO51U/MRDbHWgsmlXTu8paB8oIqy8"
    "06L30m1hKdygGDrKkUb798Uf7N2DU9OiSOZe2B5S9Bg1CbDauUfJub1ZvOxp8G2QTcPXPMujqbPnTzPbjosBKE7kbBzmtm2IJ2ho"
    "eRMbmrKxGOeiMmks+VYx7WLeRyFQ12RRwzGtWo/ZxrblOJ+h66QPB5vwy6QPx8OICn7sieTv5JWJwpzVZ5sAXC2yDWlQ5STwXOw5"
    "xLcKWxDDSdfYcP3ylca6OxUOMwo6LlofjkofKsqTGkqO1BCg3WWbLDF4aXyJY9+EA/jEkcEYRMnSwTCO9PTMQCSCa0CvK1l6mhTS"
    "WwIhztfPrj7BtheqewmfutcbEd5qPIzfy7FfV7/6rabGf66/mntxzJ0qFVb7IWwVaXWy+OepdxsMYlSZ7cmGMpG0fxdLlxzUULMw"
    "5FtUmwJlMNGYLwTdI3MfE197DtqzBjj8V3+5uAlsyLMzJOkSy20mUGMMzGBL+XWbduTJi+Hy2r6guIj+TqdWorKkB/jAJTIrGPIO"
    "7vy9eeVpx3vPTtszAGHyDVk7rAu2GMJL3R/XaiP3vJ3HJiLkHkGkP89tSR5RBjIS6ULmvUxa1mH0ZL8dewd/fIXaYYz9oiVZuK0E"
    "FDx/6+HgTeQw71laApoHcNZHnhuCOmcRR55L34bmcOKZpC+xRU6bbZmApR8PJnUHdmOsxlRv0amOZm+jsvIF3PO0yhOscG9vQ7cq"
    "wvfxFepkQ8E4FOtcfhj9IxbDoBM3QvFimomT2EzOGAp3IHcMAMvak4jMLW9Bf3ImeGvJuv6mETJIF3bg9NjFxP2WoUnyecaV4akP"
    "SyupiMvOXQxLiPq9+r9NJVelRQFpJLR3eyhbu6Xul2fPjlTLzefiZKwdYwIfv2uGRK8gaHvYI2upznzmxrfoYWUdx6kcK9C4RMDb"
    "aceWWTRuJtOb0pp3rtACo8FmlvLx+TNZeUQquA2RcaNjyAAaHZnkc4Xnp8dEEMIQ1zIByQL5suGPX8buOduqO+vENt2fjtEpjzm6"
    "5TFEdpG1TDdrYj0TXB15zpqcFQWSOjLuVHf9yt0bFYcNn7//AbV09pbwwrpKanBv1t0KT4es41FzVPtF0Y1iaXMLlsoYYJOMgbS5"
    "y0Drvz7BzLXpbnp3NyjvjYAfbRymZreYZDAutihtqIqjisVHYPY9G36Wcx2jIqE8JrqrJLGfSiKAZGHFJirv49o+Yvf0C3ifQ17z"
    "7DlKGkXliKndVn45t2T/PjAh+FPLHTKxb03z3orsfNFQ2ydIvmoqgHz8w1UNI8nyZ1jW08bCFT1hDnq92c7kFCBT+7I7yXJcNzKm"
    "A5tBrn5kOXbW8fgV0Tvyc77WLX+qvHfcbVVGLnl0D6AnBhhwm6Z0tF3lrjXlYlkVsjcRxYP1LB3iwzR9SrJvjmbKChdfH1rgxco4"
    "No/Sicxrjsw2K7cmi5AEyKptD3YCQx1jMHb8aL2YyJkUsksdO+KLxB4CzO9sbNZ7HcdmeRTa2lFFGGS74NilmQLxBDL4ABKC1WCx"
    "N5+nCduIvmRPH6IV5QjNyEyq+ownqzjVTEmnerqLrJHVHXTwZEXupHa9VFS7VmGAwRiZBvpgNuVAqO0ieUenre3vUTZd/Q9BAyue"
    "+AJwVcu/JQfWlbqrX+kY+kNqs/T00LWDebYXLV6Hnkiw09lEhB+hGkTGgd01VLVF34xYEME3+Nld9H7qMCi9p4AQmOC+AbYp2OfS"
    "4lLpaJ1/BoeIS+vbfif/j096oRDYK63TE5mSY+BqKe8M8o8ROsOFAOwiKpxmy0lhEmr1XD+hKHT2bBWJzNOjFd/ZOErX/Bx1T66r"
    "X9s9mgy1bVjEr8ORTE+2BErDWyS8ks+Uc8tCdYYepXFOszsJZwWStWyIu48hVXqNZaEtMOWPl+eOBESkLJIlX0udyO9uEMqwv50U"
    "lbJUhDHsC3qXGXw7zXjqjD0pNsWq6QknQWXb+Tc+FPZI8LjVuBdFEmaJpEd+Brh/MyV+qAGf1n1oaR0y0EvhMXakETCIph4roYlp"
    "JXEiBox4YOARbJ33/1pGztnDgTdBGNkFud2+GEvFQpftf+INnx4j4x3KPZ49x1/4DIvMBUW6lhrYiC/rr3+R9HU+tWwwq1gG0DGX"
    "beYonEm22Tzo3lk3z2Q3chMaXxwz7zgzXY7brGp5uzeuW5Xa+QJu/IlHc3hfoYRIfNA/Xq+7fRvMQvV1N1O8HFMp69MIPU02eojh"
    "vc1NKsbTRBmr6ohRr54oHd5puFHfFCm7H6qzkgiGN1RCxX9VIjVPYkiVAa/SWZzpkxp7ubkQ5DVKHlePF2hbMJPDo6XpkZzgL7iq"
    "gGqDMqqacZ9DtGtbBV6do9haF3ixdKiS1/um4SZgC5dvNVzN8ENB1SVHbZXRYnWYkKFEpGcPTuZmsqqwAYqRnFyRELKAjTA/Wdkm"
    "CMlQUkkFl7W8vPHui1gS1H4xp7+PuaXgFxS8rb/Nlfov8T5Jl6a1zIrGJJE0Gn0qjWWpd8WzuNy74Gwa9gKutFwFyEQ2WbpbTPch"
    "JTj1iuRJuUlo4hGR5WesxOpfQATy4qWOk7RGgeoLXAXT6uT+DLaNi7k9JK+xCpaWbdf3RhPnCPQcsEgvOTMJygMmvPGStvq99R+h"
    "KXZzbwfTjMqNLr5TDU9DXitFgTlLjiizmaXBLf5BOCqDNzgY7XLwsv0smjk2WWZmvi3k7iOTpM2RVIsSL1Zq4NInbu/DOVLDmlt6"
    "wyXa1tIA5lrTt2mYpOeQMZKAg0y7VLLSCk5j41fvUvDgxy80WPLNaRUC0U9WkalGK2gvxoADLF1IX7CCFcIXbhicyGAWRRoBdT+z"
    "MBGddXrUTr24nkF6CNuQqHnEoxUsmW1dBPMj03F/x/qyR/Cn3I/QriO5l/qfmSC1QylZzQrWw1jG0jXsH67ptEd8Q1oyeqd4sIGh"
    "fJxdGnmiPjrrN9yuWTZx9ywwYlVMbTQJjXcw8kirXat/h1njFS5UpWKUgPh18ig25nrHO5wZ9MYba2ks450+nBXgo2qVvqKQQ6l9"
    "82R9S+iRAkNihR8HxrIiP9ssd+nkUcsZ0Zv3knonETGJZFcV0ABBNic4SV+F0bqJ/d1w7Y/1WV3TdJWjFhxdCyv5FD9kCOj4nOiF"
    "UrTgp4c56EJli96zPDAMzttALwXsoH0CMy8vKcrzePsVBHvbp3SqQJ8kxh8vTGx9fFPFQC/JYfsi+6TeABQSAN5Zf2gOVa8rhVsJ"
    "D8e451LmWDIk+nZ10S3wyHM672obN3FP+hJW2uMkOytBRsIDE8JdA/ooVF32ZliHthvFhKZnQMzE4WPyWOnwwIYdT0ZfzuVKrbzi"
    "rWvIJ4mSqn1Kd0fjL8vmrcuaQP5lt8fIEHv9wTZbCOU5fq0BMcHaXiI3Bh6jz4Jm4fh1jLKi4jFWfd0Xd96Cn5Q7lIAcPUdskZtX"
    "z3BOHVmxGf8Fut5am0XuDySMsBDRywhwiFn4waePj8trz2sJPieeSioqXeVWpC3yVKMzvRrlepBpo85DEl8oZMNzCPpU697uV6Sv"
    "bWuVrAuoAdhDx1eKKCp6a2qtNrVrCeRFpfh3S2HYHjsnLoRmuQA0Ev1MsrAA91CcKGMHUsOevsYj2b5mOlS9Bl8gV4cwqcGe2xjz"
    "1yNPTh4iMdSqDYKzN0k28BD1MKul2GIrd+2dPIbF8HpWZbh+B+0NbwPyJniQPJRXcDWdj1xyIVsrxkzjTjmi6o6tVYFQ9DBSoTO+"
    "yUr0R+GiyCA3+QcQx1SsfdlqXxKuiNnanoOzUVc6FmbIpEuCxHLRjSKArgKz3L8vwCHbp+y8NZcw4D8PKBXg/IqYVggBWw2Bhd+H"
    "nWgLj1RYVqZR8dqWAnslQ0uQqES4SRETG1V2bQh04WMezHM997ULqeVantYXo1OyvP9MrTFqO2APllVNhE7NDrEeU1npKaBbca4K"
    "JJXXH6ZAk1qCqEKv80ly2RRRRQJiYTUicz/XddgEXfCI+gX01BKdsVTs7ivy14cDQkgSxhnAp8SGGiA4EmGEQsGqBSft7CPbunc2"
    "uq6ARxhOnFo1KB29at0Hnp+o2q0GP8YhvYmCq/oYJfTJyTzcoqaULwz2tVpS4plJWwMDtiimNabrXlNzgqeN1VoTSVZ/0y6h7RiV"
    "Gs9g1sMwiBX+MIRbhyPhb+ZV0yKT+Grd6q4P7NRVe1aPqBqLfCMgQr1LlnASo3vqcmFyq9ti3ILzEUlH+SCAvxq1m9IAirb5VUzR"
    "6HquexLCWvAtOtsDbRxHn2e3Y1hG+pLmTb796JuIbAu8po8TBiZ76eJ8xbXGRtANpJqyfMCsx4QLF7WMGoz/lHEGt1Js6MiRjWkF"
    "pWhctcaqkeTs4VIKfMhD0Kzt6Vxji9o3P5Dt9exF0n6H2MaEVDBq/ZAwI5K7W+qrMCgAsflUGEuOSqyOlVFfLLA14PZKWEa1m5m2"
    "aLqYXLjwB/ChPNwxPHZ5apimL0GEch0BTIcT6QWbQ9nWNNvJ1d45yI8dbIBfGiOZrXw285ryNSr+SqgRrf8QK4TVbrwZanB0VDdC"
    "Zcv6SHEYyXsk+B0e0UZSj2dgb+usoiRPHnTDW6uM+N3uFisUmMlQSQx78bBfUM6Y1WC6j6nFAfib1Aac2jDKfcqHSF/COLdW3AGw"
    "vuTSQjsTOn2LKXxW5TmxcDl77sBLNgQuK1dJlwasq5148xbUHVhk24Mn3cIGTBbFJhxga7LjFL0L6EoezyheBPigQASKS7Iq2/ob"
    "i6FeCeRh/u46rnw2wsYHd/PgMT/by0DnlaGhTZQ7F493szplnESqTD3cjFsioyhq7Y2wL7MmIVUnhHXGhygTfvqGi0dnlXck9CFV"
    "t5Q2KxRbgjt1ty5/yTMqa5rjYR2nibCUwdV0UNKCbdPVumtJ2gt9R5ehFHIrSzmRwhu9Y1peOZVvCaR7lpo3Wc5nGiS4DYd1ZSoV"
    "9+aZZiPusFAiaHucYcGemeBQU7o/bWXNREBElgXVzB7DSWu08ryvVRi5821jyguDj4k6TBpdwsdjo3MaYDqYe2uBrgEWYB/O5RFB"
    "qYEjY1YhUNuGfNEra8UFXg2zlL6yJTRSSF4GxH+gthcAe3lGb76y4sMz/FEtMmL34t3hRAE2z9Cs/YGKFcIls+A12CqMXNKZ4tjE"
    "5rOHFsxbai/2ZacwzwseBhHZD0+uPPE4J/wcEZs2hxHVhxpHZLSIO47PHXZcJLiofTZkKYPcCREXeBqshQyHE5pbBgcFMolg0uKJ"
    "7KTICY7x6VvvwqqNebEx6ywKdSQTWGzMkg6AfIyd9KzGtt7y1JGblKIH8Mj3rXe3ao3QomJhO5tCqntG3qGY+hwa1+X0A5gUnBYA"
    "R8RzhWhEZYoKn6QRZ2ByS97GjDxHc36FV7StFKs8sRpDj2b3OMlnV10afX959rZUmEihDK12z5GfC+bFRVnYWpe9hdpD/rLcZAbs"
    "JvADThaWsqUrUvRu1vBiYFXlGDwXogb1jf0MUBh8hWAvLuQtxOy7ugiZL0ABQolgpM6xzSwbleAjGBaKQs9SonHXWMz+hjzuO7NI"
    "ZGgvCyjnQEMD8TtAF+7wGCUNGWq3DuTNEd7xCQG5tM6HY6npNn4jQs9QPMQvh5rzBoU1BIsn4qkRjGrxMemG21SKZKwvcsbkGjn8"
    "5aM1kX0R8J62E3NqWTylDdOK/J26by9k10JHa12NjKx2e9WMdnen+UI8QQSD8ZgY38TXAOn7n82wj2jDhcPSk4B38NgOhh1cte2T"
    "S5tFmSZ4kIsSrGK5zBYrpppHL2pGOCaNd43wP3JeNrsaCNwinAh2utNDtf5bwvOa940XtlMtHgaWMEcWvwJHwsQbXNYExZzB0kkt"
    "cClcMxDAisqEFLKWBFL+UJon3GmtL/1E34fwVo8JDluUijW13qtHlVsTHfCE/vL4NSaHWyC8D4aBN7BdqxHKPCf/l/eNWh0t3z0a"
    "rnbO8+HLRResvEL6DvpKtBZnzRO1nirYl8S/tzibWTurTOW/HirsLhQ/vErTNxkYu+EyLb4myCtU6ugajO76AKHXtHOYSICks9hY"
    "vD31DP0WxB/pygplcHIEkmaZXmXn2WNxoNDpQsKH5I/mrptXorbbzsDEuuR5mmpUqr6W9yYBur6SbHRuNXCWwV24+PZ0Y5EjBHLT"
    "ECQRU2SonY6zhiJ4yj7l50N8KbUbmn5OzK+wcwc/PByk1Lj1CZy0bLou+RQ0qR8Bn1HqW4i9e9yIqBa2jHie82iZrUB7K0prUFgB"
    "fqmxt5QXFsl8jCK6VbrgdrICEBNiSLWwA0NsiNsv+UAWyvikzc7BeNLwTaxHhK2Y9MDp7WkjOw3kRnmP0euQSBJ7SuTW4bHTtkps"
    "CkpqaPfdG5WdUoGjvU9PphIO/kSgfmTHiIAWB07lSFAm1nVZkVrEpAt1VK2yGalMunSiZDKrfS3UVUWKC3aoM9oDPtOTeyAc8KSU"
    "NBLtyhbJZl0EyioSyQGlLcjav+ksmzgfT73jFR3dtdhN6OKH0NLThmsBmWCZy4hXYEodvfGlJVQewMX1NPQoWy2ibaU08th7NFYR"
    "QvezwrnzKskTWZKID2UfZTSibrsAVEvw6ietT4Cxz6G+qyO7G9/ezFqdz4b3rRmM+d/SXrf4FuG8MM//ejPZhFeQOb39ZeOtwrEg"
    "3jSudrNuirDIm2jIUWyfvHSkMqD1hdrB/AW0M+tvJk0RyGLAlaOs29wgZ76WjfBCpAyBKetOG0ydS0RxfKouwgPx8drpALc62rpR"
    "gON+QwS23+0UpF1DGT763VJedF6s9SmuEqUGzBXJhptpwN0X0ePNDXVNcxW2beJVaBHaxBmF4FO10yJXk9Jfo48h6zEjWw6S8zZf"
    "bn/oO77CUzFsNRlXgAxYGObqNRQZXHc4KVq6xhhSbhlERAvuspOuKbc9zWMUyxgadTwHKoqANHa9ycW7gMup6IZlqvpj0XlgH6pY"
    "hBkSxxKHDJ3w4sZDU/nJDIYFoY/r9Un2wTrPyP4IwzCSAtUcfWkvBShaBs+XV29mn/nYUMtF6dICa2P5CJ2tnoQO1yFgRNlos97v"
    "cGzZW7zDKuC4P34kLjtU/042l087e2MW2GE+xrzLDluUB5HyfriUKJymKXEnA5w5wi1o7Gy1eNXX/DjWse/tKo8oRqaTUdCaDwqe"
    "iDOO5CCRJIXmCSDNTfY8Rhx7gZqnAJrRgBnEV8sP4xnWJMF6Bu3iydjzNE2Mj5v+1pEDkxhe9mKDk0r08bGxD1gZ2jN8XXqHGD4l"
    "H7TiyfjZziK4JrRAvIeNjm2XHJjaNpYs5PmOcqWXSyMHWcHbAPceglkqNv++xjuic9uYZDo8BrTslrxjmjosm5GD2NjmZMpA6U0M"
    "80W1kodX882YwYcjwG9DQHyqkdeuCzTcbPwwsfY0GhNPC7rH38Gka88qxjvXnmuHcAeuvyGO21gW3KcMjBKxOlfufs0SepCBJQMN"
    "b/I4DTvjpF/QpKfd8I3f2KZM4GxuAQ0XmNskw8vONDfJHkbZx6z6V9sbtWzjdnpkhtLBwrgkCEqve536FQ1XE8twmpG2ikEXw9yu"
    "XWKdnxul0AGn3XAP6Lp+KufEmwQACrYG1IB2Swn0OvftHgwW8EQKXRwf8Pil0YptMbf8aoKQeoKHVkA3Ek9LQ5E8i1KTCvUMG91D"
    "GgrzE/EycecBk7Czbk02oXhmWWG06ZS2n2iP1EBazRxbstK/ljYoGZFzxhY7un42pWYELyzj/qYaOR364V+oM43Oy0hfKKv6UBkZ"
    "X6l9OMq2eR0Cqw6tfe0Qkp605sEBDYSBsg8zPvp4aqWUTHr07i09ur5Y4wUYpwqobrVNlQj1AtzsAC/mVS50MXkDp/cWT1onRSh8"
    "MsoDvfyoC7wbpaGoKh27yU43H+KP+evdlcwYCVhBvgxXDjUfXjoFg2TCM4WbLPK62EZza5NZC2+fsnGotV1grmH3ElcII8UkupR3"
    "OO2U4hic5x8M08FuPO88ojMpPkU5oGfFD9FPgcISh2nw+cnINvZDOBzzCngU6rWbhxB9rSsV8fAAGUDEta7UPhfRyCWsWCSbQp4U"
    "W9a8uYwiNf6iDE9k6X5sqGCeMhJHo2EB2G+84cYMZwdQ4LXJ05ZR4X+wjskyfLgbFUX8CIyCOphBMJpu7J5uWa/bwoBSVFJSFp+k"
    "wX4C+oYBJRqydrq1SyzDREidLK41UD5Pm3FIl0d1plLv/tmUSaYjfzDkgpkq/TBImnj2tiabq413b95h+3TWZJP5IGP2J0xeGL78"
    "BknkC5/2SRE6tAQLtW4C4pFBUbB2aaAGjNKmRQhHoiflpkBqzHt30Q/WUfM0rb8JhPL1HJEnKDb2hyLFRpw2SaaQFYBXnMwCHG9n"
    "AFi76416grC3T5e7nB34eDJFGUX5BZU13I7sD0XtOB8OTpCtcO5lRdCOau+jLTeeEoLfTSGed7XsON0I7GQrWtFzwRQjEwlczv2B"
    "XJIO2JXy6pGVTpfK89OiPBKWw06gh3yhvpiBUOciUEEkK+121+dgwX9NUtdmkJ8AhQ4GbkqAGHu2qV92ltdgwEbAO2h8mdPUEoE5"
    "V+ZwHdH/oDCK4NFk8+FgZ5X8jfICIT/OBRO5TSIEpmJqCxQGcks0XbtguRRG0dctaKFxbIYAOpJt17SlOT+M6Oi3x8RK0NHxfwJx"
    "gZfoAiRjgflQoSGI9ri4c/HtbtGXQTMhkg+MAIy7LsfEWMCeEwqmLoapYT+KWlfSvm0+bC1OyMrWbXUIILiXDqOhbFqyJg5L7jAY"
    "MgbaDPrCg86APl4wD5x+vssF7+/NqMoIecqK00qySoB49LE7YKMbLCmsjpbn2tVAeNq9gbY7gyQ8id56sT65Mq24Oe2gaENYlfXA"
    "KEzj1S/rr36VHY7X6m82IP1JgEuqHB7YW7pFlCH2AVX5eMbNUFPF1vRbrg7+o6pre+fozLG32PVSACJjcqt5MXAGXMM5/nV9VarW"
    "eb1M0tWiGLBvREGX1MrzKx8GkI1d/UJUnRGmrwy/MuOYGcJJccQ9anN090BftjiiVfVCiH2HCQBDt9UActhVQa2Ra0nVcohQWUHZ"
    "5GJ79dWOqdiWnWDfecTapEU0aMpn65Y0lJAy9zIWhtqQzF8BJ/TpRpeiaBhuogBk8gOFRW1+k/qbwfHKvSNpGHeF+sD2B5gkmXSp"
    "VOYnWOgAHwFjt88A+qujb6vYZ4swV82OD5cv00oOTGh5nb2IEOO2FfQdZl88cKrXkmssJkmL6sHJyr3IIzgvYpiv0PKIVAvPMGtD"
    "j/SermEz8bjU3+5assh42JwHkpLmSFJS+HCpBbjI03Hn2/UTSlcPn3GYW7aztHlIUEreQ+Im6H8YIZ5GKCGatW7lGhkT9TPGw38r"
    "m7y0B8rT44g8+Mel0j7KVszb+X8j/R+fysqoymXB1iv5J8UAhbzh6FbNGDIYGHArpsv2sikYfp2pSFql5RCBM4in1EENuSzwEZ0u"
    "0qQxzdnXaelTQH9Hzx7ex8cKtr+8ej2X1DlwaKSn9R/VdlIFFPn6MnDIdTRrRqlc12RGDfzuoom+2dhogU8BXEaPxmsSEWkEybe/"
    "acDR+4HL2wyhhbbrw7TVzukdTUTm3tnwg0yW3YYsYlG+O1gwkkVDitHZ2Yy8fp7X/oYVbidODo/5ffj99SMTbltgDfzh/Hf7+6Vu"
    "sZ44wb6M5hzfG/UQO9gPmRbpnxRleuS/oEsoAXMXKyf90j4rVTPrACdQwfEAh/QReKhPXlm8YX8BdxQVHwEOsVjOKwP2FaaEB1cw"
    "0uXxjmLtnFRCKwoxYfRDqmFiodS7e9ZmpPYDg5Bdxq2+228jLBdPlNzTzIJ9eWGAtx2Ape+PT4o3TD6raEzNRiEAfRRDHO95NoL+"
    "GHEVC+4djYCDnUlRi1wVY5mHaM+sQcXIczxsIMtdu1iANiq9KnhS2xD5mxmw4YTAWENHwLgZuxifx1SWZ4TAQdWxZ1I92xFJqESX"
    "9+iIDwSdaXCqpozd3J4Xr67DBLdnes9qKMUvmm04Am1y7mneC/8G6OCmxm8yPxyRAGMREwdKaNsN8FzpwOCcTT5doV9vP4uIVEtE"
    "csmfri8SJ2Fej0qtH2or6Q7n7CUpUmhvJE6wbQ7MklD6OnMzRi08gACj5Z1npb0nBrXjioZcH2tdMCU7O8VeDb6Wti3aou7v1Wo/"
    "2aMaGqfWcpBURrCaEsreqTqDke9WqDOQV1ioVEOi8uHaxs7FoFIf7Fbd9Rz3T9RSwOXoifc+zzMTkWi/7u7tBDCAn9y+ezMTdGCW"
    "WNV0YMLmeKaUJuYlr5vUPbaf0G8HHs3EPmLOMNdlbfgyXKXg3k3pBLHG3w49sfHIew58b4okKBDpXetiFDoHatSuWPhPF1ng0hBn"
    "syhAYs8/5iRbXnqk72OqyauPdwwGO8ejnw2uTrOCQym0W3Wd6+359FT0DrEX4nmeM8rDAB+Bd0HPEbGvdRNxc5zljH9OiGQRIEoK"
    "E46I8y+hYwFHBfF01jip4ntwLwtCOny6KjD6ovH6tQ8TTgMIuV5vuH2nPmnCN5vGDnyyODa3CLvA8NL85ciiYRgkefEqpI5vJhDD"
    "fDxob1RagW11uBiKu2BgU2dh4QMG3mIAJNQQM9riaAV2nbkqbyUkm6cT3MN7kbjZyew0UqC6ACAwjlcaWAQUvNZ31pUE5KHBzvLp"
    "/OQRicoKTLNSsJA/qCdJ6DMlFrzxSnB5h1/BMT+mvpBgN4SBcExeq8k57eV/p6i19gK3YmCKMrbuBWf4MTHA6hplXJvF4UmEQOUv"
    "Kxxx7KZgthIqMehpMF33FA1KqwGdHcsS8KwN7nn1vb68fPVSJX44zB05tI1ELB48qg5EFgCOrz1EQj4GqDlBF7j1BCOSCnSszfLF"
    "Njdua70x5shPnkyMRcgosTG7L5Mkr8FiQcWrQL5Gv/7eDnsErEjOQjPyBK07pJtNmgXSJn5MQUrlwZY04KUQIAMfb0/haw0etgUh"
    "URc0wk1dKsFQeaRBWnydJGINfMzh3EdWqD9uvrSKQM0TwABDjpJpH0tTcntknXqIiTboIlDQSu0qe3uh4YxceyxPA2waYEYwM/ZX"
    "c+PItauTMaQeAnYxOmjZgXjMu6j6ISiEcGYcecvwU86lZxXMrVQfPBjVuRCGU/z/VV4WnWYwSxt7lzIo5281YpvyeyLFaXnVKoTZ"
    "xL7vPIhshYaGf5zCqEy84olDhQ0PWxyQszpetUVi6R3jmXGk5y/H+bUGc6c5hWkPAWuNHvPs5Kja+pEkS41RTA8HHxT+TkR41trl"
    "n1TaKGsQj5dwTlW7tAtf5QTrtc38CDV0KN3jUSumZtbfd7lvnuIUQB986/4cqEUCq1kLrGoQUdMp66usaoSKaJY/h5aQ1nDNpl4I"
    "p8HLyiU4am+W8EJJwV2pbNfAc0Itk6CD1RpYoH+zOB87cwT9ddhSVAV5NSG+/Og9dB3pGcW/HfU6ol3ONCKUIuI0LO8r11Hc3sbQ"
    "KPRN6WZIAOZk6Xx7mD/G+n4QIFJ+LD6apay87jRFEu88DQvdGZJJOL09yorkzED5MCku+rsZTbeqsRmphhjMu47IBrd2pEVtvJmL"
    "ACixszhctjBfWqlcggWdsP319PNYCtNiJF9qVt7P8zjfbrx758t37Z5KF43tF1svH+aJ/+LYjx5VKNgIh+ZqO+ERmVcL2kCefIE9"
    "mVjS07vZ9PY61slTSny+QjF15ewcmxeQl7BLp8opzQo54k0qyGDw35zuE6ZVtWFWFtmgF5v+QmVGvCKR2l2CfQI8R8wPfsXjxECz"
    "Jw/WasS+YUjYFZ/L592uTxjPrVFxT515ugfkgE0dbLeqxPLNl98WS5CHOmDGpOYFHK8b7PWk8oHcKg+nOKGPD1PMVX3d1/UVnr8X"
    "k5B2OhxICrbnPldOyT0+WWVW37uqOldkymLzZLjeuy0Eb7Cw60S1s4pPp3aolRvUBgNMAAb963TiEGxukGuO3z/tA1fUm6KpHd1I"
    "F3zQefSFVGua0RqCuxLK2LlSPeYX7w7iNd9taMiQ5MmSbQ9UVJ7sekOMke0arIjQDyzPes4YV7u7pQWAf9LN7+5OhnDsOXCB2dkC"
    "aUOyzXQ+55DawSqmeAnF2jkDfttxbxgI7lLWiuvPgdmzom65Y7j8qgd/XMxu4CWla6Z5eCOfwgSFIq3jycwZBof5hMGhrfSfZ9l4"
    "TZZT75HvgbNfoabJU/N4MiWPwvNF8uGTB+sCVPBba89FM+a8hGGhuAaf0Zr9GR0FrZ/iBQGZTsLTX+UE7Jm1T4QsscQqdS0FV1EW"
    "X+FAxLLx/cOmAYtsTHylCf4/y5tnGpg5LFerK3OfbrRQ6TW3C0KOn8EZsI77i3KR5cJkvil69qPY+es2oLgsLx+AHRKhRHFEZNkS"
    "mvHrWtAioGX0PCaWEcDxCgihxzsQNxAJ8nwI5FDS/CauGcj9ge1oW5Mdtmegu+M5Zar9o2BfRkvUvhUArJ3y7N7r8gNj9LGbSaDX"
    "AvRuAmggYDEwzjRpX4sXq6bvgegOcVp0eZ+cTd33GoQFVZ6YRyaWGih7dHQOx4r8MxLXEYGsJyJ0xhZbk6uZ7o1+cOknP7/0sY3v"
    "uLW6OdSTI4aeBZChQjDQMJ+EET6kbQKqkWmzAGxkKxJGW8h/jPnYKwoxmHcqXGJNZV58GA2IWMXhfXmX1y1GELSNYUxfrrT7hmti"
    "9ChJv96wTH8031ZvQHcXQmb2Q1lupLS0hWXGykb/Y8yNv/rnlz4zSPURuSwgknE48sHv/u5HH3926RMbcRPz4SqkrTPMRrxAkSh3"
    "wv5ji1ocQPhKBFknDuStulvUyq6QV8VoF3bIy5AysWdLy82s/UTLAU8FN8eINXzxZGtBm/BGNZ4y7MHSUl95YQd65gV7EOXRUOUm"
    "H7JGyfgVnrL9FARfg/dJp4mU04GRr64dWc1rC0v+rNmki8AktScsYsHC5WztPaFo3/6Sy5TbLrHTx7jYMDuDBHLxEdfns2QJ8qWn"
    "HS/TupxhGV/x+Fg7Ojl8Iaoyfn+d/WqWoulN+sWAzwBoDJAy6dp+8PHPfv7xxyHlITV3sx4qiWHYDUjdkWa12qcEPsCOqZkaBnwY"
    "p9sHv/nRpZ98gKfCyzCeQm1mb88w2b5Oc80P6e0/wCr9ACYrNgrH7BY2MqjebPXiYsUdYJWInsraqSSA2EFx0Jzq4DSJRxLpOreZ"
    "fpt+hlq7IJdddTYbbZ5xW5yVSNl7Sj+ReRGGApCtMLWa1FoGgdmYimkN689imcopTjxc1hXuNNXX3wmvgEXT4fxysCSnR+Ol3r3T"
    "tScYWiUrGBaZNc5ltZAFsesjOycnxPOBa6E1UbR5peURTSdbb4AbMoCtdOXtmuAxPz1uKR0AkLPOdQbfDslulEf7WkxI+ZnMjG2B"
    "8OVmlI+x3EhiAzx/R3uW4LNbnjjbjX5p7AbNFeNeO2ptqr9a33Drzh/B5v6HispTWOMstx7swRk4Gd2qMlpNd2+meL+4Sp2mJnh4"
    "8WKZ9fFJScwPRqg0BiduGuMkm9clzqksXhQTVkw6YNmxewutljvPeMoGBDoR9SBEQCIh9FtaD8iWaMHxSKetb1TctryoTT7XBexS"
    "mD+w4nMLAGu9tFfuATXcGMxR5mNj3UK6rHSvTZs86+sUysk6A3QTQY3UaqbjkjyHB1P+pCFEQ/cfeVmW+yzcS9lxdyzDFl+Nsi3T"
    "LtYNe21IDUQZ6liV4xLkJuP2Dpx7C5I7w0qubZtMJ4EpX2zIABRKSkJdzcwVI+lCqPGKZax9Iya9c+iC4aS/3GeJc0cAPAcRk4YD"
    "ZJNWrdRmAMQpR0JobGZUhIFhtaSMHuZ8S5bB7p0ENf/YDgibmQ9Dax7JKlOTGTW4qWl0WWa8xzQu1mWjnIwh+dXJ6AO0N1ptri+T"
    "Dn0rEji32WLrLYp8NstY6zzrmqfBN5Yau8SQwRFvuFpfAELonqcqnG2yyjRR4kL05F0I8aDZmz7JpfICssdulmzQzFZu2RUdYvN8"
    "IgfKvfTjn3+CQ7NZph2OXtm2ffpKMNilhdc0KeGR/9tNfu0zmUQAFzEGgFvhE9zcBjfNBZy6px/kBv6IlsckDbqpVDIXaCURxwB9"
    "Yrlv7ooNWgwKlR+uepTUOYVGBcG7eA88yqeX2NUhnCtXLEsydl7j8ZBNhdtwejxq66mXMnLSOLYchkaV0m0WSqCrwJvnB3uZGNiq"
    "wQWmpzqZ2oeXRpJIlCDhVqLk3ruXwgqaGr6mNGnFCki+q8yMkr8RbpwY7Gv1d4RHQxNbw/VvL1+tuy5genL1c6b8dBOdguClgKDw"
    "eG7KP7O5G+jF+cPXNPV3JCwYsyzsIOzCug7k3Diq9GowujihEHjryQ12R1aIwT43yXB1NOhGgITDMIVgcMmC80rYyUdPTxbuReJ/"
    "KY9bM+PD8tPFk5dmLeGBxjZU5/s22nlhH5l8GTtGhBwyHsb41dvGPIFJHTF/LZGw0SNBbQTmyBG+Oy+yRe96tChKH2nFSZQiwgZ0"
    "fh53cEk2D1tg1ZPHmNv9GXS9WlZlPXqZnSvSaMLBgaMPT1NDr8n4pdWh5YHK1kBsBdCYPiQ3xM5aRO1gv8y1nk0N0u+wEALGBQ3G"
    "J/sjaAQJYefWQGnXQPzju7LdhBRuv0xRmLXYEny06fXQ20wWN1hZ6+tu1xciYEhbYkaOOQ/YnIG1PA5Gi0H2K05jpN/zTHMU6dBy"
    "D/c7Z7mnezCs9Z/8/ONPad7MYma4cS1UK3AY1Avkza+EMXE6VltEWlmKA1nYZQcEVCyncs3XGa3t3GAlud0M0Qkyfzh/M+IXPhab"
    "YdJpZZeLLZNoSk8W10/Xl8rDS3D4U6sR5jUGGebGwILCagrtK8Bo1r1ebcFc1kUNksbGriy21h6ue7J5nMz2tcabBSeZPqn6RAUe"
    "qcqUfYHGGpMEjIKk+PdljITPr93he+Gd7CHi6OE1COHC5zbw6s0fB7CjiRRIMYNvJ/3Wzmkm6F/sVOKkCg7k0r0+EKh/mGF//+WG"
    "8so367+5zXc4F0n1dV1TQ91Nn4LKOi4I6KAm8E19/Ve5aq7dOp0PN7jJtMWwQjCEWKq1Zyou1FrVLpenFDKG2RqRa5hOOwJWWjFk"
    "2oa9v4xD1tIdgh4sP4u6leogXMV8QKb7d5Z01JYXkWmBMB/83z781zhFW+XTKqOCvbM7B0N5NvPGzvX2yGrtsV3nZrZjLWMwnYT/"
    "yb9kZhOe8OB7mHdxNtpGrSeskYPmqB/kclWQnTAwNW+4vYF6pRIERmlqemoYYKCqF8ato2/EGbz3h3KVLlHOqmAu8+GsA4Nr5cVH"
    "sckgK+0atEYayRlFW+pySf+i3D1iQ+CpAXosYEYJQruK9ul047S0/qGT2Qemxo5YfiRP4iaKYeTgAJcCRKb5ZVKzVR8EiyY2gGR5"
    "9UIyhdKNf6eZ6qUmF84WK+OMKobjYKhdjhN4k94hcIEYP7dVlnEhwznjfVJEDhoigIxIWEZl/l35GW2KndM81M3IZwbbxbGtPxoq"
    "iG/AR/cE5EuVzc9wLVtWcNTg1Zw+LlDz0fmxaKz2s3hfGmLq+zy3yRdi3+D92y1kGn0N90qkM1GMQVgkhkyYmSgUj438cKKGBKUD"
    "1KQjoGtWWc+bIB+0TR2wGOFRL9RZxVZ5gWc693H2izMdrHJRhijHyV+ps0vVSRG4mqALmBFMjc5kfbteV0tfG8l4FAbIi5nCdh00"
    "q10rOzfR5CNVcctYc1GbsKsBlDdOWtbcUZGKBg639WdkQH7Uon6/DKbDCHc9wyYXEA6YChD7dqmh1uMkk71tyRq4cTuSwva2Ea2P"
    "kx9QVE1qaDqHtfW4ZHDDOdesPEHdOKXcD6xLwsx0jqiWJzINMHfcOmn2uMKP2opqmtmTENsxuHP6xlCkW0ueDRt4IrGO0qM3YlPX"
    "1URrk8botraaWRGwBki1OIot9PThuNhFKhYl/VBsrjTG9CcqRvk9Xsuh/BibwxdDZNE9764M5tJWdkYztk8Bbwn1WKL+cYG+s6wW"
    "EYvq4x32ZlF1TMdxR2csXwz2cWBI2GxXdOkfPt1YU7EMyVC4mnacjtJ84OQxmD9+DlyB64otD2dB5Sd/Q6faTXBIQRr4Ll3e+ih9"
    "uVjUznCszuZrEm4xfo9cVlHHmOOwuRVxPDniTsM2Gz2fFU3RdgwLFHskxdYt9dLYAsaNDJtoFjNquNhYd4oYXmw9MILxUkVNrsNL"
    "WOMBmWpFBFGrSql+cSXlA2rK5E0tfMZepUwdRg6ZG6anDXIRFqQcXC4Dk4KPexu3jOuWTeQT65VDocDM6klPK20LPi4LLPgRheNz"
    "HNXcb0aPIb4XHdFMWKjN0tSCRZzwNvDQFw2wvTfTLhQefeBPg4zJEZehoLsoN4jVKxUh+fJuTrq23Dcv2RBhc2lk8F11vc/BUFgB"
    "ZiZWOUsj/bahDRkr+QeRQW9uGYlr6+nhRkpemytqKbCxYIaHvBWLK9INOFWa6m9d/zbx0+8A24vgi20daUHLYkrqhIqARC9jlLuR"
    "5SDQ9XwUXvwCzYMBRodkKZC7xIDa0WWsIGQijfAS6X0TcGHq3jTKKD3afwtJKvvpqNpF024/Ot6VXbAC82w8ZnFndxMQ73iixKhA"
    "gUmE/YVXNIGZC3ndUQba6cmH5jWbsdAtkmdk8qOmCQBcZx1dcov4xYM9opsPqfbBLquj3ZxL+t3xM7UVM4APpDCR5lz+gWyJk44r"
    "DzaDDv15vDUHkhQOzXFujZXVqsZvWrKYePQNmjYreM/HhdKDqQQkN/oAnsLpyBxsl/E26uKYcKG54+3RCjgcLSNZatcnuD2BuYUx"
    "hYijwQQS39ksQtIq65JxHSd7y4HhzRuLYSwVvntXsX2T9xGTEVunxZI6TFlpm5Xc27nxD7Rx8DsBW6S4n86zlmlsLLXt6/bMKto9"
    "yDUy3nHSuw6NRL4LOASR/XbJni1icAmmek4OmIk27zCWcz8Aio5W/67R9sI+lhd2Kdv64LGy3lWS8m6mu+dzLP3dfHrzS8Eec3o0"
    "dNb6NEY10fN03uXZB3ws4zPzvBdq1/33ytu7RY4dANvmtDGfd29VGt/eOcBTA8pWHB3x0rRMK4vGkiPGS+30kaUbp/jwqvkpQ5hm"
    "O3dgyVeYFnyJBuHNjGDXz9DBWD1p5TFqaZ6T1iWxa4lDBckwSIOEzn76nVrqRVCLnXXtMH0CtAPMYUJhcucJ1kROU+Vmwk7oAPGd"
    "J0q6WM9nP5slBlsrCRNzFHMGnut9zl2MTIQkvYz1vPhO/poDnVGPj/XZfgOh9z/NiKGY0KHHjs3TeigR9OJDoVjnqOFmDaRTJeJN"
    "ZthZwYFCczZRmmQGfITXrUc+G57K5p0Bo5IFcdsP1FGXkyFBucejBKwaJJqMj0xCO/QX7Ta5VhHut+OViCk7V4iB1wdgBYEwkMdB"
    "Uy96So5IbpmNrpx9k4LDYCbBEdSyzr8/mg6pZFWi3G2JPFK7bRwDwuofE3Rq1Sf6+PnQqMDx8nPaLKJUOqO9KQ1Mpt+MDB6oCtRf"
    "y5F/WCMYCP+x73QZrQEqahexlegC1W3vic4lA89Qn7OALSKoTAuRgr6n955R3JTCibtEhBATHIoIMdsvq66KM9tN0bNt7H8V2r+5"
    "GD4sLM8M0/eZiDxERe/h6IeMORDaQYfObORbyESlTbHG0IRgvA1LsNBviqGHdkzsjvId43cu3jO+Wnoqz394ShmtnIWmhMo+miZv"
    "7vy9GKA6Gdx+eyaaZfR+fAJVMETUZ0fjXuQHop1X5A6VCnGKm0AS6eBbXypnxR+2dIA2ymKnFVcatfObf+8cUrjGWBD00Thp9kbp"
    "Ge2N5qVZ1fZUefraT330Bla4FXICtEKZhUxjTofIuxm5zDpS4dqC3eKnnc01z1Ade+0gbp9OA5SwQr6tv53bJ/AHkuRd9WcTuWX/"
    "JB+sOr2RfiI7fQcmyVtlpz9N1MJ2vq8m1pSH5Ty4BP3uC/gApe2jlBm37vZXEROjkUMYSx/ANpGVccQ2sCupm++5jPnKF13DPkmg"
    "SsKwI9ofMF3Ox/eyQYlCWHHDk2/RRDbK+8lSjqD83PqhNyZ4+d6M5C/U3cZAB2jtzaHKCaDXZUaYVlMhlBzAYPH8rJgUUx1XjuVc"
    "tMDT0ciWaCqUp0/nlmhm3A+mcd6rua5GPG1NyvycjVUcqJT7K2lD92MqHzuXe7BS5rJ1naxkKZ7QxKNl5QLXtphbyXh9qeKSDGS3"
    "2JDEjnc7fc9bjrjI9oOURjTT3sYYiv5h4un3XJTVrfBJotNOFaua5kWvhYkO3Fk+mwiXhCi3AoCzrFiotXnSfl+ysnSDly3gnFzQ"
    "sWSNcUvKSUeHw3pwra0zd5PoXcQBxtug47hyrXKJHo5IRRBpe6bi0O8pvcXz2tTTJXF/oEwxiAqrlZsbr0/M9lTY3VUlHaIByeQs"
    "OjPxgZCRq15mYj87/77K6aXyOti4Klvk5gQ4U3yIA9r60vSOXeA4Y8w7niv3tpRfdJ3tT9a6n85TYYoKdipKHLnRt3TzA6cuWV2s"
    "1Ks2qqPLSoR8j/XqT/ZumfmzyddKy9MlsTSgaCudWOpgLnkbrya1eMhKjTfBEZJqUuUBxX240oP8f8WpmiiQGsltZL9ThIxmHebK"
    "sXUsUyzOUCwbWDqRXUWZQBZJUJpKmN2TJ7aUM8KnTJTQ3kEZvuQR1Kg0fZAV6GRHlLdHvtOIiOlhJgl8k6yhcPJZG/65XhTTmVAa"
    "yQ6OWw211RI4MnsqdDJNPO9CEZIJahbPsSunPKrsBkm9M8BdTmYGUN9gjAhBy6CvGQQkkNsxWF4syXhXNIjc8Nv5FXUhGGDcOhra"
    "52TW6DuCYBhHIXLfgj4dPnE9D8ujsR1tgYVEFLM8rp/dZO0C77l7HO0enoyZC4saxKbPB2h/YVx4M4rNlHohdGdaWTPmrqiQrnzd"
    "XpTjSCqyOFag5sfOGJ4pfC9reie1vQ0Hk9R763lt+WAx03kjpX84wAtwO0IvqosBErRSh4AxPrifkSYfz0ciVNcCMUYcHoojTyo2"
    "T7+Q0CJOYK0ULxGyCXjwgjVHblOYfpvvnPDg1+gbyHr/XOBR5sRAJ+mH72akfpRbYW2pT3q17Jhu2XDDOj2hEclJYTVQduFCXarn"
    "kPoVKbL68WXxFwsTlnBR1d8p3IHMHVyudOZi3w37QZPvVCmtaYAKt5bUZ3P7SuOsX2T7R4cUTC1XWKAF1SaLDNNqN7JwdROVOz/1"
    "UKFEHXyhw2C30+xbeNQM1Yao1stW4y4B2vAialBWoUyzkjWlmZtFv1Wlm1SNNdZ6MguoW8aGSvb/w6tCvd44MZxZVw14dkTSAosA"
    "pDLXbUAHZyy0i+Yi5KYrjTezo+6r+lt3Ln9V/22E2/PzfrP5layY2T1peKIZMc+jFc95HS7eTsm1fFGmWDeX2mwJEksCbDKAFLjY"
    "fWnYoxmNF/c3OEQsZRuhGcZ/KOxCXsIakobDPG/Li0LBbYOtzpHXne3cZtvrsb4YGQhhTtVGgKXhyj9G4JsLCnhcdAzwkN3cAw2S"
    "W6e8+KAbKJMIVPbXMecm2Fn1pAnnudDqoo4qmv1+5kT0tXPmveGmJXW8vmxaIbyDaQDJL2LZL0yzBBlCTLUZBVvZ8tlnPR1LyxyX"
    "4V5lcTSgtLFvjtgTOjsXeo7fQZuvIS+jkhgBs+a51SKzyCdt2bBd2QebGPF5PGldUypYAPyF0JFZ652XrQiA0yiCrLUjE2so/h6h"
    "3eX9ZrnvCAg0flq6oPiv0KaJsLrq8hDUyuyi5a+7KUKG9X5/B1rPMftLW7KygT/Mj609SoEFmhIgtQmOaFuO+AvxX5aHbKr6KfxH"
    "Is9CE1Ea747UriIHOWepKLV1GZQBSTYkSNk6wAhTkgGndtbjM2HYsibowHPEttCBtZTH/B3WhT9dcZICq7697cNK1iP0/5mt4PJ4"
    "tXLaZRKZS31s/jIwOvn5waNq6zqyqbP2D5aul2jbeiBkrRHyBwr9jw1AzU1DikVBp/m+/dtYVpGpvLTZznna5zGh7lJTEryvz6sd"
    "92yyjc/T3kbcFtLIXWgH2kPhLiMEJDYWp0GoXFDnDPrW+E7PUVT3UGr6g1/91x99/OMPIg+VQz3CrwXwShjUuDkIpNCpw+TW8Ji7"
    "9bI4pgHL5hhw9R7P15DGfnGsr+G/csv1nXRJmdJ6UlJuCqaHa2F8zfEV4Zti6YuUKGHI/0bs8RykudbTV09PxofYZWU5kXLneFm6"
    "hpb6oyN8z5BBnUu4PlC7pTY0NT5EOo75kac9pbkOYjkOmXtiHQ1kmUY+78qerU95COx1Mr8T5s2xvlrANJO87iNrn+xKjwbeu+cg"
    "pqdpHdF9+/hQWgxsmOhst37VTJQhR5UIKk1rcY5UjrVGUaq6jiawZmgpAOph3iPnPjcM+tTHTZFerjEOjnDSupDc2oT0J0DXLSMU"
    "Hs6lfkmigK4tkXTHWB9Q1wDS48Cx8tOnjKEkNWqMhUsBp7g9bNpEezEmK6GJyWSxLW/DUdjEjXVXJLQphIBW5ZP95ZP9tQos5SqL"
    "FBn7gLvDoqg3OdeEpvpP9L+je5bTu/YRiVzxjFv2X8FJLb86Km17e7M9bvB8ow+rv7AuYlkVfcBJ/Jg49Y52HW5YrI/Vas41NPmU"
    "hMbWbVNDSzvWid79SaHCgSoPTMlZMyio7yGo9J6R+RU66+amyZ3iNreBK613IcYVlM3xie1tTK5adeL7vEFy0n3P8d5/Q4xZ2zJy"
    "wa6Ei6Tt7APJ5qIjpgTg6b3V76wnlg0yNt4EahwkKl/nPjbbN+/+i/dp4CF/+bd//9t//F1u8WQUutfrGv+5of5y4zVXyaahCKw8"
    "QMJQPDkdh+yLVxrvUHsvfEmhtVqWgXeMIC05QwQ2dA7VuNJtoGxu3aqvu549ARrbj9t14JW25tmSfAC8zw4Eh8t967nL1N381t4s"
    "AuWRWEPPwBUBrzIG9aYbDXec1KjwN/Xkl4svg5Bu9M0H1JBZ61IDX+FqcMGX+NhBc6ZY4jwn2s67DKwXfjDNLcZL59ORNUbS+gvC"
    "V+jhNj/+QBGO543RIt9b/HQZmaUxHU9VTldNpjre6WDaVp0W2uVf/+I/ff5r/PifsDL/ANv1+89/+3dcfh/yPDucJQt3y2C5ebzc"
    "2gZ+dp4Ib1D965bHg+Nas0/egaUtGWcMLPPQfetMV+2t4Iul9tc6xnl8DD4RxbZMpY4rsHWfzVqj9dGMeoB1HW6vWe6W0rF16lhL"
    "NhH1wAICegJEy7r3qehU0zWJ7yDVcr++CNZvXgTcF4gOjsElOGlBwTFynKCVP10/0ueVu5enIK4GVjs7nvtnIKIqMYCPPnzfbiJu"
    "8e/oFunuP5R7wavZQsIDnE5Nl+fvc1GNMAFKFDGPhRYigufhUbSwM4Mk6/2wSWydn+uI33IxpNmus5ltjPzJ3gZMTWl7Od7l/AkF"
    "L1i5B+nM/lozq1Lkd/uPAI3VkOor6SuYj9hBR0i2bmCDgnkzCyddnRzbGQoMnoJEFsxNY1aR2n6h9cYMiz2SvkLK/ZdjXJMUJOR3"
    "saSjZ4Lb4dbgxpceWOwIQlNneWoDt9ZJb1T1kwagt8dAKrp/kxrUA9vmti1xxo1enD/fWkxfxL9Cl5yzqaWCZ4DpPj0ehP8kJnn2"
    "WXcOlo7biNfDu9sOwghganwjzEBeEGKgKDe1nPRvlB62Yn1apa6Ljahg5Z6BuuHBacerOALf7UDLYstg2loVYP87Lve0nb56BAGC"
    "+JA4nVh+xbeWgXUAjV6r8caarTArQURKV7Mi9/QrmFauXvP3sAD4CmOdFvW/9JWPTsq5B/yVrWcu7NXVDxj+tTAgaWG4hZo9JXb5"
    "e7Jb2cxwO47ZWvuDjOTlf/jFf/mclvIvpvJ/W1P5h4/+6S/G8n9RY2lz+xdz+aebS9jLX/yX337++d99/pvfWxLPBtFujzWmnmjL"
    "bJD04c9gSu1en7DB54c2qHZldqe/V7P6Z01X/kdI0r2PlNfHP4mL7b0aW7vXT22xvS+Ta7f4WXydP4/htZ4645l5P+bXrp8YhB/C"
    "BNs1ufHfhyG2i3+qB34nc2xf/Cz94p/BKH/04eXfff75by7/7te/+oeixIxl9HOpF89O59MxytIqFfO3v/rN73/Ha11vbAwCkTd/"
    "oGtHFPxKDvoWa16EFA2uZWokUDQSjYyxr0Y92Y4KOg/rYj8SdsFQ9awSGi83P8Z+NdN1gYJSySQFs/b6BxVKoUpIk1yyB931TqFr"
    "KeW0/fCLOsNXBrW3jBLWdFOi8F/Se135xhkSwgSQ2S19MKfkt4u743GtqV3lT+7F7qexmlpjGOyjbFrJGFUKX/QtL4iJco7a9zT9"
    "0tVsn6rkQojiKrEeGTHoat0hjMAI2MnHbqOVYNlQNhxc1n8j8Ihd6UkLm4oBxgzenJ92NaDFeXN1ThD621SgsHA2Nuuy6vnJF0mw"
    "PpYQABe/ZlrCVg0tanhWLAFNfuRbEgDvh3pZ1h60bE2qN31xL+iKKeX9TL8o6NltNPI8RzsflFgJgnXQXDJGEvdBIRL1iFDvQtME"
    "mm+CvCzFxYzmL8yAM2UA+QEYh40MmGLYE28tuSm0/V3mtebzV29qKD5JVEx8Tq6BZaoJdGaRvReI4XBVu69gX3+Pd8FQX667bkDX"
    "RLfLRIV4lmn3NA9roGIvgLSaytu94uqLKkcBIEhzehxNqLC1KZuBiKTlsanXIcyE+uGJmYRV7nrsSNZnk07FGGoVURe4wLxinWoR"
    "G24L1WzpuwgnogMCZjd5WnaJJWLs1cbS+w81Xza/QdAFw/effvHby7/49e85grev1rPnDlW0O3VfsTp+q/FrK5YcA3fKof6//v4f"
    "f/ubX/zaj+DCKoYO1cu//+0vfvk5PgIfofAPSfESoulf/+J3v7/8y1/89j9bFh/1MypNNkcAvQIuhqM1vHRdUR44cwU559kIAs2v"
    "Zh7sV//515+bbOq16/WpqCgby6kS/WHFo5GA/1N0qDfe/GPFL6P28zTAdWFRE4uNtuaXOsFLhtEXfl9ckJXzxmUVkPpqdMJHCf80"
    "nru4rKylLyp1MgrZfZD/iJr9Cjv90u/5/f/H142garz9r7aXW10YJ+AcpIMRQGz4F/k0xw8i/qBHj0vHxdA21Iuw+3o/QgC0h+FR"
    "W0HyA/mJ6Q+STse8MI8GJKfNI4BjVcXy0Jvu9WZcSJV1xo9qrNgLlRY/SqpvWEaood2pXCzYIb/4x//n8v/5K60w1u4iNqgayHNZ"
    "UJi/vvMvd5KmvNrAH5B6CTFkRNFdf9aQWpvWkD34/79NDoUf6R30d/tx+MVF/lTgUP6bqRf/8m8//+X//Q9//6vfmEmi/fn4r3/6"
    "15eu/ugqmPcuRaNE1WOOWt0N1f35L7Ch4Ti/wekxqoif/81PTEeAwIcv6q7frqfm9RVaXP+XG7xEQ9llBj7KmNVMYtUua//+svEG"
    "gdNG0no7fpW10RsNt2+DIUlEmXW379hfvrlt/wO2Qvr2rEV/0cSF4f9oqtc3btVBU/a6/RVXbLjjH2j4o5g3m1BYrr/c1HDbrwKf"
    "9Wq9f/GP/tm6L/SXuqu6d901eyTh6EDjWXft8g395qaauVMG+X+54Yq3jf5seNe7t+/W6ZFu1esitrf0E6AU/hg/SWJQ+/v/+2Xj"
    "3cu3v2xsuuPjkBX/NYb/ZD28saD8pw3ae3vY/wgzcpfepDEBNjY1/BHIFquSxxEzf7Ux2wm24D/DIOtBfk6AHO70c77tX33MJesj"
    "XPjFv6nxxU/0xcDkV/m1n1Z/7cu7V/7qb/QtTWDhFy99XPxNf9A44cVfvlT85Uvxy1wgxV/9pPir/p62oOIXzZ74936cfM/Mxs8T"
    "Y5AswKIvf1Lwsl8x6Ki/GV74Vv3N4q9+WnRfMrH5y2qRF371s6KvXqm/43fUnij8ZsFq0FfD44Zd9NZv5x7ZBznZdoXf/1nh3cE0"
    "XN8UpjjZqkWX+PRS4SVugDUzewff34XL5NPqd4BQmz+/W4PiL1avk4w0+V+jAfme301szve9u/+28NsFu5lv/VefhgH7Y61v/qzG"
    "Nz/zu9IQFhusAot1pamh/otPwjTRdhZ/tfplsUIavvjWvxdtbfG3f1L17TrwTt323RFsc7GxvFT13dt1dwgL15dvRuqSqm9+VvhN"
    "+8K/Jua/+MvVj5x5LAzl6q7CK20SBYS5JX85L97zefEXG/IXG/K/lg1hHPA//uIJ/W/jCXHOG6/crm+CjgN+qZaam7eusunqSwuk"
    "4tez732WXZ/2EdDqr+qbwo3RO3vzjhgMrn51GRe5+pX6tkJ6MV4HP7sKwPJNIJx/DtzvnZv1lkH/Vyd+tCX85WUL2J3/EiN9yVna"
    "9RNrbLhtGbqm+v8e7bF+KSN7LX62kbk8/d3WTe5KeEb2DlzmBsCgpVOjD1yrs3m+9FHlm4VLmvrJtcs2bPwYF0rjXaYP/BP1X3wR"
    "fgHLlrs7kxtoKGm8XZ+pHt5qUM8GmgJAidlwrbEJE/aR9UPbX5Sm/SvmRPzQ9r98Ev7yY/4FiHC8rP1WZ63+/2P/f/j5Jf//J/7/"
    "z8LP+YH/fhe8kjAq9mnf7vb3K3XXrzbeDPf+Otwo29PZ3z/NPsJ73L5z95oeNWzjcHHtrvjzT/wN7Zt8aiyvpvjNsBmSf/xE/4hr"
    "/KOKlYt/cY2GB8EqMVy7BpcnThhIO/PsM36E+V8+C3/h09hJo7Gwv30S/qbnjgcR35jTxb9hyL5oarypW+rAsb/q9NDw2GHgt+c/"
    "rjdeufJt9q+GL+7Y9f3Q0A3wd8P2x4/hluCJjR/kGaEH4Eqzv0Gw9/K1u3d4/z8ktdB/eouoIHaGNIq4GuNa9HHLVt3/3975vEQV"
    "RXH8XxlcP4Z4gdayZZsWrQUXYhLFLLLaDSgyKqYWtWgTQuAqKCMCMwb6Z2yw/6Lv+XnPteswWmLZ3c17znnzvOfMPc9zPN+PxFAI"
    "oLDeKZJSHLmjU9xYqIRA8TAJQWJxEQIhOj5zu5lJZY8fyoLDzWnuPHNdcJy7zZ0WXBYdFtyVnBVdlTkquMmcFFw0FUGoVE6bBw+t"
    "V2GnfwJ2yv/R0u0UGaezvbbbOR9gdLZ3vduZCCaK/f7urdt3xta8Ja+PL3nPtGcteXMaSgXvxScazVe54N0oiLA5jW/VRFrMhdfG"
    "m0hXaDIRbL7y/SUau6oF9Ivx8KSrXwvytSBf/wytBflaTKvFtAmKaZaByqY3SqYGoU85q2g8fa1kbKjXPM2d8wKSGcvGbcnYUYxZ"
    "Ni3tBdPFbdAIdjH7Fq2L+z5RgfopWZcMZ9qSoTzt1uZJbZ7U/b7u93W/P/t+X3tG/+XD+r+X4v/CRlcz5g6YC8aVe12Vm6fewMOF"
    "e1xNnn/AJYvw8QIXu8JttvY322xNYEDriQib01MBjkwXztZb3/KIHxNr56527i6hcxcaQ2xhjxaySk9xMXSKHtuRfIOCGXbEBbPT"
    "vO5uxJ5tr433645ZWjT3gaxoZ9O+xULa9DUyj0NEkH+A/sTYdiNDe5T4Aqm72m68/HZjiqkYUTGesmjKYkkOvM00p3X2HHbtsGEH"
    "lIb05ZHkcSRRJIeS4GNDFGhmmpiDyj5DLaQPalLWKvuuSAtV+Bx+EW1kpS4amI/GckGMEDzX6vujQwwW7zA9JEh+r2+5YrqOBH5e"
    "/7H8PAxnEjuCx5v8xUnOsIAvFMOFVuPht6Ph7mh7TYawkmA7Mzwhnaycb8GIJegVnWMKIt0vZqYGhKSgC6x9oh7r19cCmjmGhsDG"
    "AZQiBGb9ffstqWtnREWM2A73jwcfGZW2g/lcEGtdtBQCz0Rk5IFOn97O2Z8QFheANgSioTvybA8gBocrJnyi4hj2DHKE5X9Dg2bO"
    "rxCxUhEIdV4FjaQlWIVieYWDYngL+s0+EIuRpuIP9klrm2c9XeldR0JhKCrvr96pyWBD3owzvwxtD3cJYMJCn5gw1dWDoipPOcf7"
    "91sl8PUJwW+M1m0tp56zXHf0kgDNgjZEe9t6zhKAoxcrMgvO9PpNIaAiHjE9xR1mGtDlyMAUN3kYZDqoMzPWdarf/wkvvmMx"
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
