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

DATA_NAMES = ("AGREEMENT", "CHECKPOINT", "RAIN", "TITLE", "NOTICE", "HELP", "CHARS", "FACTS", "SCENES", "START", "JOIN_TEXT", "SWITCH_TEXT", "CHORUS", "CHORUS_LABEL", "TERM_PAGES", "HINTS", "LAST_CARD", "IDLE", "AUX_FILE", "HINT_TRACE")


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
        if st["journal"]:
            return st["journal"][-1]["text"][:12]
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
        lines = ["[%s] %s" % ("通关后" if j.get("after") else self.label(j["who"]), j["text"]) for j in st["journal"]]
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
        if st["journal"]:
            own = st["journal"][-1]["text"].strip()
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
        b = g.bar()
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
