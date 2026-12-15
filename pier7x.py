# -*- coding: utf-8 -*-
"""《第七码头》· 公开试玩版（单文件）

用法：
    import pier7x
    print(pier7x.cmd("help"))

安全说明：本文件只用标准库，没有 exec、eval、联网或子进程，唯一的文件读写是存档。
上半部分是引擎（明文）；文件末尾的 _DATA 是剧情文字数据（JSON 压缩后 base64），
运行时用 json.loads 读回成字典。它是剧透，请不要解开——但它不是代码。

"""
import base64
import zlib
import json
import os
import shutil

VERSION = "0.7.1b-case1"

DATA_NAMES = ("CHECKPOINT", "RAIN", "TITLE", "NOTICE", "HELP", "CHARS", "FACTS", "SCENES", "START", "JOIN_TEXT", "SWITCH_TEXT")


def load_content(d):
    globals().update({k: v for k, v in d.items() if k in DATA_NAMES})





def save_path():
    return os.environ.get("PIER7X_SAVE", "pier7x_071b_save.json")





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
        if not st["journal"]:
            return "日志是空的。journal add <文字> 写一句。"
        return "\n".join("[%s] %s" % ("通关后" if j.get("after") else self.label(j["who"]), j["text"]) for j in st["journal"])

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
        return "📡 " + json.dumps({"period":st.get("period",""), "pov": self.label(st["pov"]), "where": self.cur().get("where", ""),
                                  "ended": st["ended"]}, ensure_ascii=False, separators=(",",":"))

    def run(self, c):
        st = self.st
        if any(ch in c for ch in ";；\r\n"):
            return Fail("一次只选一个动作。本次未执行。")
        parts = c.strip().split()
        if not parts:
            return None
        if parts[0].isdigit():
            parts = ["choose"] + parts
        verb = ALIAS.get(parts[0], parts[0].lower())
        if verb == "report":
            return self.submit(c.strip()[len(parts[0]):].strip())
        fn = getattr(self, "c_" + verb, None)
        if not fn:
            return Fail("没有这个指令。help 看看。")
        if st["ended"] and (verb not in READ_ONLY | {"quit", "switch"} or
                            (self.has("fatal") and verb == "journal" and parts[1:2] == ["add"])):
            return Fail("这一段到这里了。journal、notes、team 还能看；new confirm 重新开始。")
        return fn(parts[1:])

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
        lines = ["next  本版新增段落","rain  雨天送客"]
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


def cmd(text):
    """一次一条，拒绝整批输入。"""
    if text.strip().lower() == "new confirm":
        return new_game(force=True)
    try:
        g = _load()
    except ValueError as error:
        return str(error)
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
    if not g.st.get("nobar") and os.environ.get("PIER7X_BAR", "1") != "0":
        g.say(g.bar())
    return "\n".join(g.out)


_DATA = (
    "eNrsveluY1eWLvgqgn470XZmVg5GoYBCIhtVjbp1G7cS3Q2UjQAtMWylFWKkpLDLnTBASqLEmZpHaqBEahZJDaGBFEXgPkpaZ+Cv"
    "fIVe31r77LMPSSnC6ahGo+9NGJEREnnOHtY8fOvP/X/45z/8y+/7P+3/IZpyTk8fbyednZhVuvohmu7/qP9f/+sf/vl3+O1f7xN2"
    "bNaOLrd3V+3N2b/eZ+zrpJVPufWTx0bTms+4lZrVmv4hOtFez9sr11a++tgo9/3pzdB4n7PfsO6j9Ku/3ifpmf/0+3/53+mJdmbm"
    "sVH66/36ZyN9ffZSzTpb6ftf+ga+ikTGwn1/79wvW/mbf+jr67NmM4+3UatQt9eq8lNro25V1mkJVjzmVm7dm0v6IZ4yHIl83dfj"
    "f9Z01imk6SntWNbJ1azCobM+JU/E10Yi4+GxHl+Tj7qttcfbY/dg3k1eYJMPK/Tlx3oa3xwPh171emF7dfvxPotPjH07ND7wVd/f"
    "W1tpWqSdWHYOatbc/T+Yq0vM2NldeQG+8sfIm9GR0DAdhve30OBg39/byzN0RP/ADx0Pjb8Z6/vvN31fhEb7Ii9f4q981PT/I+Fv"
    "8ZnR8OvI6Dgd5Oy0s3hO78NWbg6tTN1ZvHSrN27x0JqO2/nZx3oJq5DP0zHQZh/r6kN2cc8uJj4bsat5+7Ro5Y/dhwUrXqaTpE/J"
    "BdK1fjYyFvom3PcJrXg4Ehqkv1hnq1Z+2W1tWPV9opxP+tyZy75f0PXTpY0NR+g19naZroT+yd8YCf/HeN9jI2cXTp1kwl6uWbtb"
    "duWtO9skwrEO9OdGQ0Mj+Fx749AqHbWjMauyK5+gZbjVBq3XSmbdmWMrdfjY2nSW1rDURtP7/hehga/73NaitbFFXyBa/N/+6z//"
    "64s//P7/+gMI8uLSqt5ZF7d0v87xipWvPd6m6Ju0isdbUI+Vz7QbU+7UOu/5s5G/FPb7rJsL92CvvRijRYOo8lV7IfvYLOAIk0f0"
    "hn/7P//5D7/7J+8df4ku0n99fx4JvQp/3yf/wof+8I//jX795/7XkW/oU0Mj39APxwbCI2H610BkdHRoMDLa//1H/b/7p3/8b/+G"
    "D+Ij9H94Dn3ksblDXxgPfUl/p7+EhodCY/2f/nu/nZjr/7zHkz7qfxUZDA/Tj/75//jZx7+if49GhvEJtzZJN2PNrdKPXo9GXg7h"
    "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"
    "Q7tknTUcxpb6ULPybL0Uy/X/BVHbt/g="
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
