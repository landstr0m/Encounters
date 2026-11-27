// Encounters app, part 11 of 11: remote session (table and player links on other devices); its last lines start a viewer or resume a session.
// ================= REMOTE SESSION: table and player links on other devices =================
// The DM's device stays the source of truth. It broadcasts tableSnap() (a filtered copy: no monster HP numbers, notes,
// hidden effects, library or logs) on a channel named after S.sess.code. Viewers (?view=table&s=CODE) only render the strip.
// Player links (?view=player&s=CODE&p=LIBID&k=KEY) may send small requests, applied by netReq() if the DM's toggle is on.
// Transport: Supabase Realtime Broadcast (session.json: url + publishable key; supabase.js loaded on demand),
// or BroadcastChannel with ?net=local (same browser; used by the tests). Messages: {t:'snap'|'hello'|'req'}.
var NET = { st: "off", send: null, last: 0, t: 0, hb: 0, close: null };
// n random characters from an unambiguous alphabet (no 0/o, 1/l/i), from the secure random source: session codes and player keys
function rnd(n) {
  var a = "abcdefghjkmnpqrstuvwxyz23456789",
    o = "",
    u = new Uint8Array(n);
  crypto.getRandomValues(u);
  for (var i = 0; i < n; i++) o += a[u[i] % a.length];
  return o;
}
// The remote session settings (code, live flag, player permissions, player keys), created on first use
function sessOf() {
  if (!S.sess || !S.sess.code)
    S.sess = { code: rnd(10), on: false, edit: { hp: false, ac: false, init: false, st: false, rs: false }, keys: {} };
  S.sess.keys = S.sess.keys || {};
  return S.sess;
}
// A player's key in the session: their library id, else "c" + combatant id
function pkOf(c) {
  return String(c.libId || "c" + c.id);
}
// The only data sent to other devices: a whitelist of the table state (add a field here on purpose, never secrets such as S.hook)
function tableSnap() {
  var E = sessOf().edit;
  return {
    round: S.round,
    turnId: S.turnId,
    tc: S.tc || 0,
    ann: S.ann || null,
    sess: { edit: { hp: !!E.hp, ac: !!E.ac, init: !!E.init, st: !!E.st, rs: !!E.rs, dc: !!E.dc } },
    feed: (S.feed || []).slice(-25),
    askv: askView(E),
    rest: S.rest ? { k: S.rest.k } : null,
    list: S.list
      .filter(function (c) {
        return c.kind !== "fx" || (c.vis && !fxWait(c, S.round));
      })
      .map(function (c) {
        if (c.kind === "fx") return { id: c.id, kind: "fx", name: c.name, init: c.init, vis: true, conds: [], hp: 1, max: 1 };
        var o = {
          id: c.id,
          kind: c.kind,
          name: c.name,
          init: c.init,
          conds: c.conds.slice(),
          grp: c.grp,
          cg: c.cg,
          monId: c.monId,
          temp: 0,
        };
        if (c.kind === "pc") {
          o.hp = c.hp;
          o.max = c.max;
          o.temp = c.temp || 0;
          o.ac = effAC(c);
          o.pk = pkOf(c);
          if (c.base != null) o.base = c.base;
          if (c.ds) o.ds = { s: c.ds.s, f: c.ds.f };
          o.rx = !!c.rx;
          var as = acSheet(c);
          if (as != null) o.acs = as;
          var sh = saveHist(pkOf(c));
          if (sh.length) o.svh = sh.slice(-20);
          if (S.ask && S.ask.ids.indexOf(c.id) >= 0 && Date.now() - S.ask.at < 300000) {
            var af =
              S.ask.ab < 2 &&
              ["Paralyzed", "Stunned", "Unconscious", "Petrified"].some(function (x) {
                return c.conds.indexOf(x) >= 0;
              });
            o.ask = { n: S.ask.n, ab: ABF[S.ask.ab], m: pcSaveN(c, S.ask.ab), af: af, src: S.ask.src };
            if (E.dc && S.ask.dc) o.ask.dc = S.ask.dc;
            if (S.ask.res && S.ask.res[c.id]) o.ask.r = S.ask.res[c.id];
          }
          var sp = pcSlots(libOf(c));
          if (sp.slots.length || sp.pact) o.sl = { s: sp.slots, p: sp.pact, u: Object.assign({}, c.slu || {}) };
        } else {
          o.max = 2;
          o.hp = c.hp <= 0 ? 0 : c.hp * 2 <= c.max ? 1 : 2;
          if (c.fled) o.fled = true;
        }
        return o;
      }),
  };
}
// Open the realtime channel for a session code: Supabase Realtime Broadcast, or BroadcastChannel with ?net=local (tests).
function netOpen(code, onMsg, onSt) {
  if (NET.close) NET.close();
  NET.send = null;
  NET.close = null;
  if (NLOC) {
    var bc = new BroadcastChannel("enc-" + code);
    bc.onmessage = function (e) {
      onMsg(e.data);
    };
    NET.send = function (m) {
      bc.postMessage(m);
    };
    NET.close = function () {
      bc.close();
    };
    onSt("on");
    return;
  }
  onSt("wait");
  fetch("session.json", { cache: "no-store" })
    .then(function (r) {
      return r.json();
    })
    .then(function (cfg) {
      if (!cfg || !cfg.url || !cfg.key) {
        onSt("nocfg");
        return;
      }
      var go = function () {
        try {
          var sb = window.supabase.createClient(cfg.url, cfg.key, { auth: { persistSession: false, autoRefreshToken: false } });
          var ch = sb.channel("enc-" + code, { config: { broadcast: { self: false } } });
          ch.on("broadcast", { event: "m" }, function (p) {
            onMsg(p.payload);
          }).subscribe(function (st) {
            onSt(st === "SUBSCRIBED" ? "on" : st === "CLOSED" ? "off" : "err");
          });
          NET.send = function (m) {
            ch.send({ type: "broadcast", event: "m", payload: m });
          };
          NET.close = function () {
            try {
              sb.removeChannel(ch);
            } catch (e) {
              // channel already gone
            }
          };
        } catch (e) {
          onSt("err");
        }
      };
      if (window.supabase) go();
      else {
        var sc = document.createElement("script");
        sc.src = "supabase.js";
        sc.onload = go;
        sc.onerror = function () {
          onSt("err");
        };
        document.head.appendChild(sc);
      }
    })
    .catch(function () {
      onSt("nocfg");
    });
}
var wl = null;
// Keep the screen on while a session is live (Wake Lock, where the browser has it)
function wake() {
  try {
    if (navigator.wakeLock && !document.hidden)
      navigator.wakeLock
        .request("screen")
        .then(function (l) {
          wl = l;
        })
        .catch(function () {});
  } catch (e) {
    // no Wake Lock on this browser: the screen may dim, nothing else changes
  }
}
document.addEventListener("visibilitychange", function () {
  if (!document.hidden && (NETV || (S.sess && S.sess.on))) wake();
});
// ---- DM side ----
function netPush() {
  if (!NET || !S.sess || !S.sess.on || !NET.send || NET.st !== "on") return;
  clearTimeout(NET.t);
  NET.t = setTimeout(function () {
    if (NET.send) NET.send({ t: "snap", s: tableSnap() });
  }, 150);
}
// Go live: open the channel, answer "hello" with the table state and take player requests
function sessStart() {
  var Z = sessOf();
  Z.on = true;
  wake();
  netOpen(
    Z.code,
    function (m) {
      if (!m) return;
      if (m.t === "hello") netPush();
      else if (m.t === "req") netReq(m);
    },
    function (st) {
      NET.st = st;
      if (st === "on") netPush();
      renderBar();
      if (S.tab === "data" && ui.drawer) renderDrawer();
    },
  );
  clearInterval(NET.hb);
  NET.hb = setInterval(netPush, 20000);
}
// End the live session and close the channel
function sessStop() {
  if (S.sess) S.sess.on = false;
  clearInterval(NET.hb);
  if (NET.close) NET.close();
  NET.close = NET.send = null;
  NET.st = "off";
}
// Statuses a player may switch on their own link: only what a character enters or leaves by choice (Andrew, 27 Nov).
var PVOL = ["Prone", "Half cover", "3/4 cover", "Total cover", "Raging", "Invisible", "Dodging", "Readied", "Holding a spell"];
var MEMODE = [
  ["heal", "Heal"],
  ["temp", "Temp HP"],
];
// End a player's concentration and everything linked to it (a held spell is lost with it); returns the ended effects.
function meConcEnd(c) {
  var i = c.conds.indexOf("Concentrating");
  if (i >= 0) c.conds.splice(i, 1);
  var h = c.conds.indexOf("Holding a spell");
  if (h >= 0) c.conds.splice(h, 1);
  return ccEnd(c) || [];
}
// ---- Saving throw requests (FB15): the DM asks selected players to roll a save; their phones show the ability and their bonus ----
var ABF = ["Strength", "Dexterity", "Constitution", "Intelligence", "Wisdom", "Charisma"];
// A player's save bonus for ability i (0 = Str): from the sheet's saves, else ability modifier + proficiency; null if unknown
function pcSaveN(c, i) {
  var l = libOf(c),
    k = AK[i];
  if (!l) return null;
  if (l.saves && l.saves[k] != null) return +l.saves[k];
  if (l.abil && l.abil[k] != null) return Math.floor((l.abil[k] - 10) / 2) + ((l.saveProf || []).indexOf(k) >= 0 ? pcPb(l) : 0);
  return null;
}
// Send the request to the selected players (or all players in T); src names the action that needs it. Cleared on the next turn.
function askSave(T, i, src, dc, akey, rider) {
  var P = T.filter(function (c) {
    return c.kind === "pc" && !isPcDead(c);
  });
  if (!P.length) return "Select one or more players first.";
  S.askN = (S.askN || 0) + 1;
  S.ask = {
    n: S.askN,
    ab: i,
    ids: P.map(function (c) {
      return c.id;
    }),
    at: Date.now(),
    src: String(src || "").slice(0, 60),
    dc: dc ? +dc : null, // the action's DC, shown to players only with the Show the DC setting
    act: akey || null, // which running action an answer may set Saved / Failed on
    rider: !!rider, // the save after a hit: passed = hit but saved, failed = hit (a miss the DM marked stays a miss)
    res: {}, // answers: id -> { t: total } or { p: passed }
  };
  var who = P.map(function (c) {
    return esc(c.name);
  }).join(", ");
  logAdd("Asked " + who + " for a " + ABF[i] + " save" + (src ? " (" + esc(src) + ")" : ""));
  return "\ud83d\udcf1 Asked " + who + " for a <b>" + ABF[i] + "</b> saving throw on their phones.";
}
// ---- Rests (FB19): a short or long rest opens healing and spell slots on player links until the DM ends it ----
// Long rest (2024): all HP back, temp HP gone, all spell slots back, death saves cleared. Short rest: pact slots back;
// players spend Hit Dice themselves (Heal on their link) and tap slots that a feature such as Arcane Recovery gives back.
function restStart(k) {
  snap(k === "long" ? "long rest" : "short rest");
  S.rest = { k: k, at: Date.now() };
  S.list.forEach(function (c) {
    if (c.kind !== "pc" || isPcDead(c)) return;
    if (k === "long") {
      c.hp = c.max;
      c.temp = 0;
      c.slu = {};
      delete c.ds;
      ["Unconscious", "Stable"].forEach(function (x) {
        var i = c.conds.indexOf(x);
        if (i >= 0) c.conds.splice(i, 1);
      });
    } else if (c.slu && c.slu.p) c.slu.p = 0;
    c.rx = false;
  });
  var t = k === "long" ? "Long rest: HP and spell slots restored" : "Short rest: pact slots back, spend Hit Dice to heal";
  logAdd(t);
  feedAdd("<i>" + t + "</i>");
  return t + ". Players can heal and restore slots on their links until you end the rest.";
}
// End a short / long rest: player permissions go back to the settings; returns the message
function restEnd() {
  if (!S.rest) return "";
  S.rest = null;
  feedAdd("<i>Rest over</i>");
  return "Rest over: player permissions are back to your settings.";
}
// Short rest / Long rest / End rest buttons
function restHTML() {
  return (
    '<div class="row"><button data-act="rest" data-k="short"' +
    (S.rest ? " disabled" : "") +
    '>\ud83c\udfd5 Short rest</button><button data-act="rest" data-k="long"' +
    (S.rest ? " disabled" : "") +
    ">\ud83d\udecf Long rest</button>" +
    (S.rest ? '<button class="add" data-act="restend">End ' + (S.rest.k === "long" ? "long" : "short") + " rest</button>" : "") +
    "</div>"
  );
}
// ---- Save record (FB17): every answered save request, per character (pkOf), kept across sessions in saved state ----
function saveLogAdd(c, A, r) {
  var k = pkOf(c);
  S.saveLog = (S.saveLog || []).filter(function (x) {
    return !(x.q === A.n && x.k === k); // a changed answer replaces the earlier one
  });
  S.saveLog.push({ k: k, n: c.name, ab: A.ab, t: r.t != null ? r.t : null, p: r.p != null ? r.p : null, q: A.n, d: Date.now() });
  if (S.saveLog.length > 1000) S.saveLog = S.saveLog.slice(-1000);
}
// Saving throw answers of player k: [{ab ability, t total, p passed, d DC}]
function saveHist(k) {
  return (S.saveLog || [])
    .filter(function (x) {
      return x.k === k;
    })
    .map(function (x) {
      return { ab: x.ab, t: x.t, p: x.p, d: x.d };
    });
}
// The current request as the table sees it: ability, source, DC only when shown to players, and every answer (no cheating)
function askView(E) {
  var A = S.ask;
  if (!A || Date.now() - A.at > 300000) return null;
  return {
    ab: ABF[A.ab],
    src: A.src || "",
    dc: E && E.dc && A.dc ? A.dc : null,
    L: A.ids
      .map(function (id) {
        var c = findC(id),
          r = (A.res || {})[id];
        return c ? { n: c.name, t: r && r.t != null ? r.t : null, p: r && r.p != null ? r.p : null } : null;
      })
      .filter(Boolean),
  };
}
// Bar strip of one player's recorded saves: bar height = total (0-30), green passed, red failed, grey unknown; ✓ / ✗ in each tooltip
function saveChart(H) {
  var L = H.slice(-20),
    w = 10,
    hh = 40,
    bars = L.map(function (x, i) {
      var v = x.t == null ? (x.p ? 15 : 5) : Math.max(1, Math.min(30, x.t)),
        h = Math.round((v / 30) * (hh - 4)),
        col = x.p === true ? "var(--ok)" : x.p === false ? "var(--bad)" : "var(--muted)";
      return (
        '<rect x="' +
        (i * w + 1) +
        '" y="' +
        (hh - h) +
        '" width="' +
        (w - 2) +
        '" height="' +
        h +
        '" rx="2" fill="' +
        col +
        '"><title>' +
        ABS[x.ab] +
        " " +
        (x.t != null ? x.t : "") +
        (x.p === true ? " \u2713 passed" : x.p === false ? " \u2717 failed" : "") +
        "</title></rect>"
      );
    }).join("");
  var tl = L.filter(function (x) {
      return x.t != null;
    }),
    avg = tl.length
      ? (
          tl.reduce(function (q, x) {
            return q + x.t;
          }, 0) / tl.length
        ).toFixed(1)
      : null,
    pk = L.filter(function (x) {
      return x.p != null;
    }),
    ps = pk.filter(function (x) {
      return x.p;
    }).length;
  return (
    '<div class="svc"><svg viewBox="0 0 ' +
    Math.max(1, L.length) * w +
    " " +
    hh +
    '" width="' +
    Math.max(1, L.length) * w +
    '" height="' +
    hh +
    '" role="img" aria-label="Recorded saving throws">' +
    bars +
    '</svg><span class="muted">' +
    H.length +
    " save" +
    (H.length === 1 ? "" : "s") +
    (avg ? " \u00b7 average total " + avg : "") +
    (pk.length ? " \u00b7 passed " + ps + " of " + pk.length : "") +
    "</span></div>"
  );
}
// Data > Session: one row per character with a recorded save
function saveRecordHTML() {
  var by = {};
  (S.saveLog || []).forEach(function (x) {
    (by[x.k] = by[x.k] || { n: x.n, L: [] }).L.push(x);
    by[x.k].n = x.n;
  });
  var K = Object.keys(by);
  if (!K.length) return '<p class="muted">No saves recorded yet. Answers to save requests from player links show up here.</p>';
  return (
    K.map(function (k) {
      return '<div class="svr"><b>' + esc(by[k].n) + "</b>" + saveChart(by[k].L) + "</div>";
    }).join("") +
    '<div class="row"><button data-act="svlogclr">' +
    (ui.svClr ? "Tap again to clear" : "Clear record") +
    "</button></div>"
  );
}
// Answers to the current save request for the creatures in T: "Dex save: Hero 14 ✓ · Pal …" (pad and Defences)
function askResHTML(T) {
  var A = S.ask;
  if (!A || !A.res) return "";
  var L = T.filter(function (c) {
    return A.ids.indexOf(c.id) >= 0;
  });
  if (!L.length) return "";
  return (
    '<div class="askres">\ud83d\udcf1 ' +
    ABS[A.ab] +
    " save" +
    (A.dc ? " (DC " + A.dc + ")" : "") +
    ": " +
    L.map(function (c) {
      var r = A.res[c.id];
      return (
        "<b>" +
        esc(c.name) +
        "</b> " +
        (r ? (r.t != null ? r.t : "") + (r.p != null ? (r.p ? " \u2713" : " \u2717") : "") : '<span class="muted">\u2026</span>')
      );
    }).join(" \u00b7 ") +
    "</div>"
  );
}
// A player link asked for a change (HP, AC, initiative, condition): check the key and the DM's toggles, then apply it without an undo step.
function netReq(m) {
  var Z = S.sess;
  if (!Z || !Z.on) return;
  var c = S.list.find(function (x) {
    return x.kind === "pc" && pkOf(x) === String(m.p);
  });
  if (!c || !Z.keys[pkOf(c)] || Z.keys[pkOf(c)] !== m.k) return;
  var v = Math.floor(+m.v),
    f = m.f,
    E = Z.edit,
    R = !!S.rest, // during a rest players may heal and restore slots whatever the toggles say (Andrew, 27 Nov)
    msg = "";
  if ((f === "heal" || f === "temp") && (E.hp || R) && v >= 0 && v <= 999) {
    // players only heal themselves or set temp HP; damage stays with the DM (play test 27 Nov: self-damage confused players)
    if (f === "temp") {
      // temp HP don't stack: the player sets the number they keep (0 clears it)
      c.temp = v;
      msg = v ? "set temp HP to " + v : "cleared temp HP";
    } else {
      heal(c, v);
      msg = "healed " + v;
    }
  } else if (f === "ac" && E.ac && v >= 1 && v <= 40) {
    c.ac = v;
    msg = "set AC to " + v;
  } else if (f === "acreset" && E.ac && acSheet(c) != null) {
    msg = "reset AC to " + acReset(c) + " (character sheet)";
  } else if (f === "init" && E.init && v >= -4 && v <= 49) {
    c.init = v;
    msg = "set initiative to " + v;
  } else if (f === "cond" && E.st && PVOL.indexOf(m.v) >= 0) {
    // only statuses a character takes or drops by choice; Concentrating is never added here (it is linked to other effects)
    var x = m.v,
      i = c.conds.indexOf(x),
      cc = c.conds.indexOf("Concentrating") >= 0;
    if (i >= 0) {
      c.conds.splice(i, 1);
      incSync(c, false);
      msg = "removed " + nm(x);
    } else if (x === "Holding a spell" && c.conds.indexOf("Raging") >= 0) {
      msg = ""; // no spellcasting or concentration while raging
    } else if (!condBlocked(c, x)) {
      var ends = (x === "Raging" || x === "Holding a spell") && cc,
        gone = ends ? meConcEnd(c) : [];
      EXCL.forEach(function (g) {
        if (g.indexOf(x) >= 0)
          g.forEach(function (y) {
            var k = c.conds.indexOf(y);
            if (y !== x && y !== "Concentrating" && k >= 0) c.conds.splice(k, 1);
          });
      });
      c.conds.push(x);
      if (x === "Holding a spell") c.conds.push("Concentrating");
      incSync(c, true);
      msg = "added " + nm(x) + (ends ? " (concentration ended" + (gone.length ? ": " + gone.join(", ") : "") + ")" : "");
    }
  } else if (f === "conc" && E.st && m.v === "end" && c.conds.indexOf("Concentrating") >= 0) {
    var g2 = meConcEnd(c);
    msg = "ended concentration" + (g2.length ? ": " + g2.join(", ") : "");
  } else if (f === "asksv" && S.ask && m.v && +m.v.n === S.ask.n && S.ask.ids.indexOf(c.id) >= 0) {
    // a player's answer to the current save request: their total, or passed / failed when the DC was shown
    var A = S.ask,
      r = null;
    if (m.v.t != null && /^-?\d{1,2}$/.test(String(m.v.t)) && +m.v.t >= -10 && +m.v.t <= 60) r = { t: +m.v.t };
    else if (m.v.p === false) r = { p: false }; // failing on purpose or automatically; a pass always comes with a total
    if (r) {
      if (r.t != null && A.dc) r.p = r.t >= A.dc;
      A.res = A.res || {};
      A.res[c.id] = r;
      saveLogAdd(c, A, r);
      // set Saved / Failed on the pad while the same action is still running
      if (r.p != null && A.act && ui.act && actKey(ui.act) === A.act) {
        if (!A.rider) ui.out[c.id] = r.p ? "save" : "fail";
        else if (ui.out[c.id] !== "miss") {
          if (r.p) ui.out[c.id] = "rsave";
          else delete ui.out[c.id]; // default for an attack: hit, rider save failed
        }
      }
      msg = ABS[A.ab] + " save: " + (r.t != null ? r.t : "") + (r.p != null ? (r.t != null ? ", " : "") + (r.p ? "passed" : "failed") : "");
      toast("\ud83d\udcf1 <b>" + esc(c.name) + "</b> " + esc(msg));
      if (typeof renderPad === "function" && !RO) renderPad();
    }
  } else if (f === "rx" && E.rs && m.v === "use" && !c.rx && !rxBlocked(c)) {
    c.rx = true;
    msg = "used their reaction";
  } else if (f === "slotback" && R) {
    var kb = m.v === "p" ? "p" : Math.floor(+m.v);
    if (c.slu && c.slu[kb] > 0) {
      c.slu[kb]--;
      msg = "regained a " + (kb === "p" ? "pact" : "level " + kb) + " spell slot";
    }
  } else if (f === "slot" && (E.rs || R)) {
    var sp2 = pcSlots(libOf(c)),
      k2 = m.v === "p" ? "p" : Math.floor(+m.v),
      n2 = k2 === "p" ? (sp2.pact ? sp2.pact.n : 0) : sp2.slots[k2 - 1] || 0;
    c.slu = c.slu || {};
    if (n2 && (c.slu[k2] || 0) < n2) {
      c.slu[k2] = (c.slu[k2] || 0) + 1;
      msg = "used a " + (k2 === "p" ? "pact" : "level " + k2) + " spell slot";
    }
  } else if (f === "ds" && E.hp && c.hp <= 0 && !isPcDead(c) && ["dsS", "dsF", "ds20", "ds1"].indexOf(m.v) >= 0) {
    dsAct(c, m.v, null);
    msg = {
      dsS: "death save: success",
      dsF: "death save: fail",
      ds20: "death save: natural 20 (1 HP)",
      ds1: "death save: natural 1 (two fails)",
    }[m.v];
  }
  if (!msg) return;
  logAdd("<b>" + esc(c.name) + "</b> (player) " + esc(msg));
  undoNotePlayer(c.name + " " + msg);
  feedAdd("\ud83d\udcf1 <b>" + esc(c.name) + "</b> " + esc(msg));
  toast("📱 <b>" + esc(c.name) + "</b> " + esc(msg));
  save();
  renderBoard();
}
// The table-view link, or a player's own link for c (creates the player's key on first use)
function sessLink(c) {
  var Z = sessOf(),
    b = location.origin + location.pathname + "?view=" + (c ? "player" : "table") + "&s=" + Z.code + (NLOC ? "&net=local" : "");
  if (!c) return b;
  var k = pkOf(c);
  if (!Z.keys[k]) Z.keys[k] = rnd(8);
  return b + "&p=" + encodeURIComponent(k) + "&k=" + Z.keys[k];
}
// Data → Session → Player permissions (27 Nov: its own card above Rest, split from the links card). Kept when the
// session is off, so they can be set before it starts.
function sessPermHTML() {
  var Z = sessOf();
  return (
    '<div class="sesst"><b>Players may change:</b>' +
    [
      ["hp", "HP"],
      ["ac", "AC"],
      ["init", "Initiative"],
      ["st", "Conditions"],
      ["rs", "Reactions and spell slots (spend only)"],
      ["dc", "Show save DCs to players"],
    ]
      .map(function (x) {
        return (
          '<label><input type="checkbox" data-act="sesstog" data-k="' +
          x[0] +
          '"' +
          (Z.edit[x[0]] ? " checked" : "") +
          "><span>" +
          x[1] +
          "</span></label>"
        );
      })
      .join("") +
    "</div>"
  );
}
// Data → Session → Table view and links: live switch, status, links per player, new code
function sessHTML() {
  var Z = sessOf(),
    P = S.list.filter(function (c) {
      return c.kind === "pc";
    });
  var st = {
    off: "Off",
    wait: "Connecting…",
    on: "Live",
    err: "Connection problem: check Wi-Fi; if it stays, the Supabase project may be paused (restore it in the Supabase dashboard)",
    nocfg: "Not set up yet: add your Supabase project URL and publishable key to session.json (see README)",
  }[Z.on ? NET.st : "off"];
  var h =
    '<p><b>Other devices</b>: the table link shows the turn order; a player link also lets that player change their own character when you allow it in <b>Player permissions</b>. <span class="sst ' +
    (Z.on ? NET.st : "off") +
    '">' +
    esc(st) +
    "</span></p>" +
    '<div class="row"><button class="' +
    (Z.on ? "" : "add") +
    '" data-act="sesson">' +
    (Z.on ? "Stop session" : "Start session") +
    "</button>" +
    (Z.on
      ? '<button data-act="sesscopy" data-l="all">Copy all links</button>' +
        (S.hook ? '<button data-act="sessdisc" title="Posts only the view-only table link">Table link to Discord</button>' : "")
      : "") +
    '<button data-act="sessnew">' +
    (ui.sessNew ? "Tap again: old links stop working" : "New links") +
    "</button></div>";
  if (!Z.on) return h;
  var row = function (n, l, c) {
    return (
      '<div class="lib"><span class="grow"><b>' +
      esc(n) +
      '</b><br><span class="meta slk">' +
      esc(l) +
      '</span></span><button data-act="sesscopy" data-l="' +
      (c ? c.id : "t") +
      '">Copy</button></div>'
    );
  };
  h +=
    row("Table (view only)", sessLink(null), null) +
    P.map(function (c) {
      return row(c.name, sessLink(c), c);
    }).join("");
  if (!P.length) h += '<p class="muted">Add the party to get a link per player.</p>';
  return h;
}
// Session buttons: go live / stop, permission toggles, new code (asks first), copy links
function sessAct(act, b) {
  var Z = sessOf();
  if (act === "sesson") {
    if (Z.on) sessStop();
    else sessStart();
  } else if (act === "sesstog") {
    Z.edit[b.dataset.k] = b.checked;
  } else if (act === "sessnew") {
    if (!ui.sessNew) {
      ui.sessNew = true;
      renderDrawer();
      return;
    }
    ui.sessNew = false;
    var on = Z.on,
      E = Z.edit;
    sessStop();
    S.sess = null;
    sessOf().edit = E;
    if (on) sessStart();
  } else if (act === "sesscopy") {
    var l = b.dataset.l,
      t =
        l === "t"
          ? sessLink(null)
          : l === "all"
            ? "Table: " +
              sessLink(null) +
              "\n" +
              S.list
                .filter(function (c) {
                  return c.kind === "pc";
                })
                .map(function (c) {
                  return c.name + ": " + sessLink(c);
                })
                .join("\n")
            : sessLink(findC(l));
    ui.clip = t;
    try {
      navigator.clipboard.writeText(t).then(
        function () {
          toast("Copied");
        },
        function () {
          prompt("Copy this:", t);
        },
      );
    } catch (e) {
      prompt("Copy this:", t);
    }
  }
  if (act !== "sessnew") ui.sessNew = false;
  save();
  renderDrawer();
}
// ---- Viewer side (table or player link) ----
function meC() {
  return ME && ME.p
    ? S.list.find(function (c) {
        return c.pk === ME.p;
      })
    : null;
}
// The rule text behind a status on the player card: the condition, the spell, or the tracker's own one-line reminder.
function meRuleText(x) {
  var r = REF && !REF.loading && REF.conditions && REF.conditions[x];
  if (r) return r;
  var sp = typeof spRef === "function" ? spRef(nm(x)) : null;
  return (sp && sp.tx) || FX[x] || "";
}
// Label of the player link's Apply button for the chosen wheel (heal or temp HP) and amount
function meApplyLabel() {
  var a = ui.meAmt || 0;
  return ui.meMode === "temp" ? "Apply: temp HP " + a : "Apply: heal " + a;
}
// Send a player-link request to the DM screen ({t: "req", player, key, field, value}); the DM side checks it in netReq()
function meSend(f, v) {
  if (!NET.send) return;
  NET.send({ t: "req", p: ME.p, k: ME.k, f: f, v: v });
}
// Draw the player link screen ("me"): the player's card with only the controls their permissions allow
function renderMe() {
  var el = $("#me");
  if (!el) {
    el = document.createElement("div");
    el.id = "me";
    el.className = "me";
    $("#big").insertAdjacentElement("afterend", el);
    el.addEventListener("click", function (e) {
      var w = e.target.closest(".wi");
      if (w && w.parentNode && (w.parentNode.id === "mewheel" || w.parentNode.id === "memode")) {
        var mi = $("#meamtin");
        if (w.parentNode.id === "mewheel" && +w.dataset.n === (ui.meAmt || 0) && mi) {
          // tap the number in the middle to type one (as on the DM's pad)
          mi.parentNode.classList.add("typing");
          mi.focus();
          mi.select();
          return;
        }
        w.parentNode.scrollTo({ top: +w.dataset.n * IH, behavior: "smooth" });
        return;
      }
      var r = e.target.closest("[data-r]");
      if (r) {
        ui.meRule = ui.meRule === r.dataset.r ? null : r.dataset.r;
        ui.meSpin = 0;
        refLoad();
        renderMe(true);
        return;
      }
      var b = e.target.closest("[data-f]");
      if (!b || !NET.send) return;
      var f = b.dataset.f,
        c = meC();
      if (!c) return;
      if (f === "go") {
        meSend(ui.meMode === "temp" ? "temp" : "heal", ui.meAmt || 0);
        ui.meAmt = 0;
      } else if (f === "cond") {
        var x = b.dataset.v,
          on = c.conds.indexOf(x) >= 0;
        if (!on && (x === "Raging" || x === "Holding a spell") && c.conds.indexOf("Concentrating") >= 0) {
          if (!confirm(nm(x) + " ends your concentration on your current spell, and its effects end too. Are you sure?")) return;
        }
        meSend("cond", x);
      } else if (f === "conc") {
        if (!confirm("End your concentration? Effects you are keeping up end too.")) return;
        meSend("conc", "end");
      } else if (f === "askok") {
        ui.askSeen = +b.dataset.n; // only hides it on this phone
        renderMe(true);
        return;
      } else if (f === "askpf") {
        meSend("asksv", { n: +b.dataset.n, p: false });
      } else if (f === "askt") {
        var tv = (el.querySelector('[data-in="askt"]') || {}).value;
        if (tv === "" || tv == null || isNaN(+tv)) return;
        meSend("asksv", { n: +b.dataset.n, t: Math.round(+tv) });
      } else if (f === "ds") meSend("ds", b.dataset.v);
      else if (f === "rx") meSend("rx", "use");
      else if (f === "slotback") meSend("slotback", b.dataset.v);
      else if (f === "acreset") meSend("acreset", 1);
      else if (f === "slot") meSend("slot", b.dataset.v);
      else {
        var v = (el.querySelector('[data-in="' + b.dataset.i + '"]') || {}).value;
        if (v === "" || v == null || isNaN(+v)) return;
        meSend(f, +v);
      }
      b.disabled = true;
      ui.meSpin = 0;
      renderMe(true);
    });
    el.addEventListener("focusout", function (e) {
      if (e.target.id === "meamtin") e.target.parentNode.classList.remove("typing");
    });
    el.addEventListener("input", function (e) {
      if (e.target.id !== "meamtin") return;
      var d = e.target.value.replace(/\D/g, "").slice(0, 3);
      e.target.value = d;
      ui.meAmt = d === "" ? 0 : +d;
      var w = $("#mewheel");
      if (w) {
        ui.meIgnore = Date.now() + 250;
        w.scrollTop = Math.min(ui.meAmt, WMAX) * IH;
      }
      var go = el.querySelector('[data-f="go"]');
      if (go) go.textContent = meApplyLabel();
    });
    // wheels: the amount (0-200) and what to do with it; a redraw waits while a wheel spins
    el.addEventListener(
      "scroll",
      function (e) {
        var t = e.target;
        if (!t || (t.id !== "mewheel" && t.id !== "memode")) return;
        if (Date.now() < (ui.meIgnore || 0)) return;
        ui.meSpin = Date.now() + 1500;
        wheelSettle(t);
        var k = Math.round(t.scrollTop / IH);
        if (t.id === "mewheel") {
          ui.meAmt = Math.max(0, Math.min(WMAX, k));
          var inp = $("#meamtin");
          if (inp && document.activeElement !== inp) inp.value = ui.meAmt;
        } else ui.meMode = MEMODE[Math.max(0, Math.min(MEMODE.length - 1, k))][0];
        var go = el.querySelector('[data-f="go"]');
        if (go) go.textContent = meApplyLabel();
      },
      true,
    );
  }
  var age = Date.now() - NET.last,
    nb = "";
  if (NET.st === "nocfg") nb = "This link is not set up yet (session.json is empty).";
  else if (!NET.last) nb = NET.st === "err" ? "Cannot connect. Check your internet connection." : "Waiting for the DM’s screen…";
  else if (age > 60000) nb = "No signal from the DM for a while. This may be out of date.";
  var h = nb ? '<div class="netb">' + esc(nb) + "</div>" : "";
  var c = meC(),
    E = (S.sess || {}).edit || {};
  if (ME && ME.p && NET.last && !c) h += '<div class="mec muted">Your character is not in this encounter yet.</div>';
  if (c) {
    var ae = document.activeElement;
    if (ae && el.contains(ae) && ae.tagName === "INPUT" && !nb) return;
    if (Date.now() < (ui.meSpin || 0)) return; // a wheel is spinning: redraw after it settles
    if (ui.meAmt == null || isNaN(+ui.meAmt)) ui.meAmt = 0;
    var R = S.rest || null, // a rest opens healing and slots for everyone, whatever the toggles say
      any = E.hp || E.ac || E.init || E.st || E.rs || R,
      down = c.hp <= 0 && !isPcDead(c),
      ds = c.ds || { s: 0, f: 0 },
      dots = function (k, n) {
        var o = "";
        for (var i = 0; i < 3; i++) o += '<span class="dot ' + k + (i < n ? " on" : "") + '"></span>';
        return o;
      };
    var nx = typeof nextId === "function" ? nextId() : null,
      turn = S.turnId === c.id ? "Your turn!" : nx === c.id ? "You\u2019re up next" : "",
      sl = c.sl,
      pips = function (k, n) {
        var used = (sl.u || {})[k] || 0,
          o = "";
        for (var i = 0; i < n; i++)
          o +=
            i < n - used
              ? '<button class="pip on" data-f="slot" data-v="' +
                k +
                '" aria-label="Use a ' +
                (k === "p" ? "pact" : "level " + k) +
                ' slot"></button>'
              : R
                ? '<button class="pip" data-f="slotback" data-v="' +
                  k +
                  '" aria-label="Regain a ' +
                  (k === "p" ? "pact" : "level " + k) +
                  ' slot (rest)"></button>'
                : '<span class="pip" aria-label="used"></span>';
        return o;
      };
    var ak = c.ask && ui.askSeen !== c.ask.n ? c.ask : null;
    if (ak && ui.askBuzz !== ak.n) {
      ui.askBuzz = ak.n;
      try {
        if (navigator.vibrate) navigator.vibrate([150, 80, 150]);
      } catch (e) {
        // vibration not allowed: the banner still shows
      }
    }
    h +=
      (R
        ? '<div class="merest">' +
          (R.k === "long"
            ? "\ud83d\udecf <b>Long rest</b>: HP and spell slots are back. Note anything else you regain."
            : "\ud83c\udfd5 <b>Short rest</b>: spend Hit Dice and add the healing; tap an empty slot if a feature gives one back.") +
          "</div>"
        : "") +
      (ak
        ? '<div class="meask" role="alert"><div><b>\ud83c\udfaf Targeted!</b> Make a <b>' +
          esc(ak.ab) +
          "</b> saving throw" +
          (ak.af ? ": you fail it automatically" : "") +
          "</div>" +
          (ak.af
            ? ""
            : ak.m == null
              ? '<div class="askn">add your ' + esc(ak.ab) + " save bonus</div>"
              : '<div class="askm">' + sgn(ak.m) + "</div>") +
          (ak.dc ? '<div class="askdc">to beat <b>DC ' + ak.dc + "</b></div>" : "") +
          (ak.src ? "<small>" + esc(ak.src) + "</small>" : "") +
          (ak.r
            ? '<div class="asksent">Sent: ' +
              (ak.r.t != null ? "<b>" + ak.r.t + "</b> " : "") +
              (ak.r.p != null ? (ak.r.p ? "passed" : "failed") : "") +
              '</div><button data-f="askok" data-n="' +
              ak.n +
              '">OK</button>'
            : // the roll's total, or failing on purpose / automatically; never a bare "passed" (Andrew, 27 Nov)
              (ak.af
                ? ""
                : '<div class="mefield askt"><label for="askin">Your total</label><input id="askin" class="mein" data-in="askt" type="number" inputmode="numeric" min="-10" max="60" placeholder="type"><button data-f="askt" data-i="askt" data-n="' +
                  ak.n +
                  '">Send</button></div>') +
              '<div class="askpf"><button class="danger" data-f="askpf" data-v="0" data-n="' +
              ak.n +
              '">' +
              (ak.af ? "Fail (automatic)" : "Fail on purpose") +
              "</button></div>") +
          "</div>"
        : "") +
      (turn ? '<div class="meturn' + (S.turnId === c.id ? " now" : "") + '">' + turn + "</div>" : "") +
      '<div class="mec"><div class="meh"><b>' +
      esc(c.name) +
      '</b></div><div class="mestats"><div class="ms"><small>HP</small><b>' +
      c.hp +
      "</b><span>/ " +
      c.max +
      (c.temp ? " +" + c.temp + " temp" : "") +
      '</span></div><div class="ms"><small>AC</small><b>' +
      c.ac +
      '</b></div><div class="ms"><small>Initiative</small><b>' +
      (c.init == null ? "\u2014" : c.init) +
      "</b></div></div>" +
      // Player card order (27 Nov): who you are, what is urgent (death saves), statuses together (what you have, what you
      // can switch), combat resources, HP, AC / initiative, and your saving throw record at the bottom.
      (down && E.hp
        ? '<div class="ds medeath"><div class="dsl"><span class="dl">Saves</span><span class="dsr">' +
          dots("s", ds.s) +
          '</span><span class="dl">Fails</span><span class="dsr">' +
          dots("f", ds.f) +
          "</span>" +
          (ds.s >= 3 ? '<span class="stb">Stable</span>' : "") +
          '</div><div class="dsb"><button data-f="ds" data-v="dsS">Success</button><button data-f="ds" data-v="dsF">Fail</button><button data-f="ds" data-v="ds20">Nat 20</button><button data-f="ds" data-v="ds1">Nat 1</button></div></div>'
        : "") +
      // every status on the character, tap for its rule; concentration can be ended here, never started
      (c.conds.length
        ? '<div class="mest mechips">' +
          c.conds
            .map(function (x) {
              return (
                '<button class="chip' +
                (ui.meRule === x ? " on" : "") +
                '" data-r="' +
                esc(x) +
                '" title="Tap for the rule">' +
                esc(nm(x)) +
                "</button>"
              );
            })
            .join("") +
          (E.st && c.conds.indexOf("Concentrating") >= 0 ? '<button class="danger" data-f="conc">End concentration</button>' : "") +
          "</div>" +
          (ui.meRule && c.conds.indexOf(ui.meRule) >= 0
            ? '<div class="merule"><b>' +
              esc(nm(ui.meRule)) +
              ".</b> " +
              esc(meRuleText(ui.meRule))
                .replace(/\n ?\* /g, "<br>• ")
                .replace(/\n/g, "<br>") +
              "</div>"
            : "")
        : "") +
      (E.st
        ? '<div class="mesec">Statuses you can switch</div><div class="mer mest">' +
          PVOL.map(function (x) {
            return (
              '<button class="' +
              (c.conds.indexOf(x) >= 0 ? "on" : "") +
              '" data-f="cond" data-v="' +
              esc(x) +
              '">' +
              esc(nm(x)) +
              "</button>"
            );
          }).join("") +
          "</div>"
        : "") +
      // reaction and spell slots (FB10, FB11): players can only spend them; they come back by the normal rules or from the DM
      ((E.rs || R) && c.hp > 0
        ? '<div class="mesec">Reaction and spell slots</div><div class="mer mers">' +
          (rxBlocked(c)
            ? '<span class="rxu">No reactions</span>'
            : c.rx
              ? '<span class="rxb used">Reaction used</span>'
              : '<button class="rxb" data-f="rx" title="Tap when you use your reaction; it comes back at the start of your turn">Reaction ready</button>') +
          "</div>" +
          (sl
            ? '<div class="slots2 meslots"><b>Spell slots</b>' +
              (sl.s || [])
                .map(function (n, i) {
                  return '<span class="slv"><small>' + (i + 1) + "</small>" + pips(i + 1, n) + "</span>";
                })
                .join("") +
              (sl.p ? '<span class="slv"><small>Pact ' + sl.p.lvl + "</small>" + pips("p", sl.p.n) + "</span>" : "") +
              "</div>"
            : "")
        : "") +
      (E.hp || R
        ? '<div class="mesec">Heal yourself or add temp HP</div><div class="mewh"><div class="wheelbox"><div class="wheel" id="mewheel" aria-label="Amount wheel">' +
          WHEEL +
          '</div><div class="wband"></div><div class="wfade t"></div><div class="wfade b"></div><input class="amtin" id="meamtin" type="text" inputmode="numeric" pattern="[0-9]*" maxlength="3" value="' +
          (ui.meAmt || 0) +
          '" aria-label="Amount"></div><div class="wheelbox tbox"><div class="wheel twh" id="memode" aria-label="Damage, heal, set HP or temp HP"><div class="sp"></div>' +
          MEMODE.map(function (o, i) {
            return '<div class="wi" data-n="' + i + '">' + o[1] + "</div>";
          }).join("") +
          '<div class="sp"></div></div><div class="wband"></div><div class="wfade t"></div><div class="wfade b"></div></div></div>' +
          '<div class="mer"><button class="add" data-f="go">' +
          meApplyLabel() +
          "</button></div>"
        : "") +
      // one line per value: label, entry box, its own Set button (players mixed up boxes and buttons, 27 Nov)
      (E.ac || E.init
        ? '<div class="mesec">Change your AC or initiative</div>' +
          (E.ac
            ? '<div class="mefield"><label for="meac">New AC</label><input id="meac" class="mein" data-in="ac" type="number" inputmode="numeric" min="1" max="40" placeholder="type" value="' +
              c.ac +
              '"><button data-f="ac" data-i="ac">Set AC</button></div>' +
              (c.acs != null && c.acs !== c.ac
                ? '<div class="mefield"><span class="muted">Sheet AC ' +
                  c.acs +
                  '</span><span></span><button data-f="acreset">Reset AC</button></div>'
                : "")
            : "") +
          (E.init
            ? '<div class="mefield"><label for="meinit">New initiative</label><input id="meinit" class="mein" data-in="init" type="number" inputmode="numeric" min="-4" max="49" placeholder="type" value="' +
              (c.init == null ? "" : c.init) +
              '"><button data-f="init" data-i="init">Set initiative</button></div>'
            : "")
        : "") +
      (any || E.rs ? "" : '<div class="muted">The DM has not opened editing.</div>') +
      (c.svh && c.svh.length ? '<div class="mesec">Your saving throws</div>' + saveChart(c.svh) : "") +
      "</div>";
  }
  el.innerHTML = h;
  el.hidden = !h;
  var mw = $("#mewheel"),
    mm = $("#memode");
  ui.meIgnore = Date.now() + 250;
  if (mw) {
    wheelFit(mw);
    mw.scrollTop = Math.min(ui.meAmt || 0, WMAX) * IH;
  }
  if (mm) {
    wheelFit(mm);
    mm.scrollTop =
      Math.max(
        0,
        MEMODE.findIndex(function (o) {
          return o[0] === (ui.meMode || "heal");
        }),
      ) * IH;
  }
}
if (NETV) {
  ui.present = true;
  wake();
  netOpen(
    NETV,
    function (m) {
      if (!m || m.t !== "snap" || !m.s || !Array.isArray(m.s.list)) return;
      NET.last = Date.now();
      S = Object.assign(S, m.s);
      renderAll();
    },
    function (st) {
      NET.st = st;
      if (st === "on" && NET.send) NET.send({ t: "hello" });
      renderMe();
    },
  );
  setInterval(function () {
    if (!NET.last && NET.st === "on" && NET.send) NET.send({ t: "hello" });
    renderMe();
  }, 5000);
} else if (S.sess && S.sess.on) sessStart();
