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
    "alph4OJgmcys1VK9/gpUXMSn"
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
