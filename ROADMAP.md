# Roadmap and goal tracker

Status: ✅ done · 🔨 in progress · 📋 planned · 💡 idea. Last reviewed 27 Nov 2026.

## Next steps (start here in a new chat)

**Code review and clean-up done (14 Nov 2026):** Data tab in four sections, habitat lists, shared terms, sturdier start-up and saved-state repair, parallel tests (details in `BUGS.md`). **Structure (14 Nov):** the app is now a page shell, `app.css` and twelve files in `js/`, formatted with Prettier, with a Tests workflow on every push. `DESIGN.md` explains why and lists the open design points.

**Prep session 27 Nov 2026:** feedback log `FEEDBACK.md` FB1-FB8 all done (Name as, clear monsters keeping players, save changes, edit effects, usable added actions with Reads as, quirk editing, flavour lists and Random effect); bugs D1, X1, X2 and W2 fixed (`BUGS.md`).

**Late 27 Nov:** FB9-FB24 done (player link, saving throw requests and record, rests, table feed, 10-step Undo, menus: + Add with Encounters, 📡 as the Data menu with Player permissions on top, no Close buttons). Details in `FEEDBACK.md`; for table test 2 also try these.

**Open items (reviewed 27 Nov 2026, in order):**
1. 📋 **Table test 2 (Wednesday 2 Dec)**, app as the only tracker. Also try today's changes at the table: added actions and spells, Name as, Save changes, Random effect, morale / tactic / quirk lines. ✅ Pre-checks under the security policy all confirmed by Andrew (14 Nov): linked Google Drive file Update, two-device remote session, Discord post. Live Supabase session repeated by Andrew on 27 Nov with 3 devices (2 phones, laptop): working. The automated tests use `?net=local` (BroadcastChannel), so only these hand tests check the real Supabase connection; before the session, open one player link on a phone and change something. During it: a timed effect in a real fight, combat sizing on the iPad.
2. ✅ **D&D Beyond items:** checked with a real sheet by Andrew (27 Nov), working.
3. 📋 **After table test 2: phone toolbar on iPad?** The phone bar was tidied 28 Nov (round number only, play icon, no Undo count, even spacing). Decide with the iPad in hand whether the iPad bar follows it (bug or roadmap item). The laptop keeps its own design on purpose. Icons for 📡 🛡 🗑 wait until the design settles after the table test and v1.0.
3. 📋 **v1.0 checklist:** not written yet; write it from the findings of table test 2.
4. ✅ **Player link: temp HP** (27 Nov).
5. 💡 **Dungeon Master's Vault import:** long term; the only player using it (Mortimer) has not sent a detailed sheet (27 Nov).
6. 📋 Saved target lists for effects; local monster images (storage options listed under Data and edition).
7. ✅ **Publish only after tests pass** (14 Nov): Pages source switched to GitHub Actions by Andrew; `tests` and `publish` confirmed green. Workflow files are checked before a push (`tools/check_workflows.py`).
8. 📋 **Code health, after table test 2 and before v1.0:** `BUGS.md` T14 (flaky session test) and R12 (split the `events.js` handlers), then the items under "Code health" below.

Decided 14 Nov (`DESIGN.md` A to C): publish after tests; stay with `localStorage` until size is a problem (plan in Stage 3); the Discord webhook link is left out of the backup file (done).

✅ **Closed 14 Nov (before table test 2):** security policy on the page (Content-Security-Policy) with the host list agreed (file hosts for links; D&D Beyond, Kanka, Open5e, D&D 5e API and Dungeon Master's Vault listed ahead of use), timed effects (start round, number of rounds), legendary actions listed once.

**2014 / 2024 switch built (14 Nov):** player spells and Paladin / Ranger slots follow the character's edition (default in Data → Sources, override per character); a stat block's older names (`aka`) find it in the search. Monsters, conditions and budgets stay 2024. Possible follow-ups: read the edition from the D&D Beyond sheet, 2014 versions of more spells through a file of your own, 2014 conditions if ever wanted.

**Play test 1 done (12 Nov 2026).** Worked well: monster cards, tap attacks with preloaded damage/statuses, target chips, HP, random HP, initiative, status and concentration tracking. Follow-ups, in order:
- ✅ **Remote session** (built 13 Nov): table link + per-player links, DM toggles for HP / AC / initiative / conditions. Supabase project connected; Andrew's two-device test passed (13 Nov): table view, initiative, AC and HP from player links all work. Next: use it in a full session.
- ✅ **Combat sizing on iPad** (13 Nov): combat buttons 40–44 px (Use, cast, Multiattack circles, chips, death-save dots, legendary pips, status menu), turn card up to 58 % of the screen, **＋ Status** on every row opens the status menu in one tap, 📡 toolbar button opens the player toggles. Check at the next table test.
- ✅ **Table line names the source** (13 Nov): damage, healing and statuses applied with the pad on someone's turn show as "Hero → Goblin: …" on the table view and in the log; death saves show on player tokens (also on other devices).
- ✅ **Encounter generator** (13 Nov): Data tab; random monsters inside the party's XP budget for Low / Moderate / High, with environment, creature type and group shape; Roll again, ⓘ stat block, Add to encounter (one Undo). Environments are rules on creature type + name keywords (`GENV`), because the stat-block data has no habitat.
- ✅ **Monster namer** (13 Nov): Data-tab switch; groups get adjectives ("Mean Ogre", "Smelly Ogre") instead of numbers.
- ✅ **Treasure and Discord** (13 Nov): Data → Session → Treasure. A GP value (filled in by End combat, or typed for a quest reward) becomes coins plus up to three valuables (gems, art objects, jewellery) and diamonds: one worth 300 GP from 300 GP, plus one worth 500 GP from 1,000 GP. Split per player (valuables to whoever has least, coins even it out) and posted to a Discord channel through a webhook link kept on the device. The Remote session block can post the view-only table link the same way. Real webhook confirmed by Andrew (13 Nov): the treasure post arrives as expected. Gem names now cover the full gemstone lists by value (checked against the DMG, 13 Nov); art objects stay our own descriptions.
- 💡 Discord: post the end-of-combat summary automatically; a "who takes what" poll; per-player private links by DM (needs a bot, not a webhook).
- ✅ **Habitat data** (14 Nov): a stat block can carry a habitat list (`hab`) that the generator uses first; `tools/appendix_b.py` adds the lists to a file of your own.
- ✅ **Generator extras** (13 Nov): keep (lock) a monster and roll the rest; 12 theme packs (Goblin warband, Undead rising, Cult ritual…); a twist per encounter (26 terrain / hazard / objective / timing / social prompts, added as a hidden effect at initiative 20); morale + quirk line per monster on its turn card (switch); skip monsters used in the last 30 days (`S.seen`, set at combat start); Save to library; Rescale when the party changes (adds or drops monsters to fit the new budget).
- ✅ **Defeat / Fled** (13 Nov): pad buttons for selected monsters. Defeat = 0 HP at once. Fled = leaves the fight with its HP remembered, counts as defeated (XP yes, loot no), "↺" brings it back.
- ✅ **End-of-combat summary** (13 Nov): XP total and per player, defeated / fled counts, suggested loot (coins by CR for creatures that carry things, 1-in-6 consumable); in the log and Data → Session. Loot checked by Andrew against the DMG (13 Nov): fine.
- ✅ **Player link: temp HP** (27 Nov): **Temp HP** next to Damage / Heal / Set HP sets the number (temp HP don't stack; 0 clears).
- 💡 **Player link: full character edit** with one DM switch (a player version of the DM's ✎ sheet: max HP, abilities, saves, defences), so the DM never has to set max HP by hand. Today Kanka / D&D Beyond imports cover max HP well.
- ✅ **Equipment reference** (13 Nov): 237 SRD 5.2 items (all gear, tools, weapons, the four Potions of Healing, 18 magic potions and oils) in `reference.json`; search or the **Equipment** filter in Spells & Conditions.
- ✅ **Consumables on the player card** (13 Nov): tap an item on a player's turn → targets → Apply, like monster actions. With effects: Acid, Alchemist's Fire, Holy Water, Oil, Net, Caltrops, Ball Bearings, Hunting Trap, Basic Poison, Potions of Healing (4 grades), Poison, Heroism, Invisibility, Speed. Other items open their rules text.
- ✅ **D&D Beyond items:** `dndbeyond.py` exports each character's inventory (name + quantity); carried consumables show first on the card. Checked with a real sheet by Andrew (27 Nov).
- ✅ **Named poisons** (13 Nov): the 14 SRD 5.2 sample poisons (Assassin's Blood … Wyvern Poison) in the reference (summarised in `build_reference.py`, as the open5e data lacks them) and under **Poisons ▾** in Consumables, with the Con save DC, damage, half-on-save and conditions preloaded. Serpent Venom confirmed against the book (13 Nov): DC 11 Con, 3d6 Poison, half on a save.
- 💡 Consumables: count down carried quantities; more potion effects (Resistance type picker, Giant Strength, Growth); spell scrolls; let players tap their own consumables from the player link.
- 📋 Repeat the table test with the app as the only tracker (paper + app confused players).
- 💡 **Dungeon Master's Vault character import** (one player, Mortimer, keeps his sheet there): same character shape as the Kanka / D&D Beyond imports. Long term: waiting for a detailed sheet.

1. ✅ **Controlled live table test** (12 Nov) on the iPad with the tap-to-use flow (monster turns, legendary bar, player spells, table view line). Log findings in `BUGS.md`, then fix before v1.0.
2. ✅ **Data tab redesign** (14 Nov): four sections, one on screen at a time: *Encounters* (generator, prepared encounters), *Session* (last combat, treasure, table view and player links, combat log), *Sources* (Kanka / D&D Beyond, monster files, what is loaded), *Backup* (export / import). Earlier clean-up (6 Nov: one backup file incl. monster files, effect templates, Rules tab renamed Spells & Conditions): group into *Backup* (export / import), *Session* (combat log, table window, prepared encounters) and *Sources* (monster files, spells, Kanka / D&D Beyond), with one line of help each.
3. 📋 **v1.0 checklist** (below).
4. Then pick from Stage 2: character library groups, compact stat block (effects "after N rounds" and the 2014/2024 switch are done).

## Code health: easier to read and change without missing links (28 Nov 2026)

Goal: Claude (or anyone) finds every use of a name, field or button on the first pass before changing it, so a rename or removal cannot silently break a screen.

- ✅ **Code index** (`tools/code_index.py`): `where NAME` (definition, its comment, every whole-word use including tests), `fields S|ui` (every state field and its files), `check` (unused names, orphaned `data-act` buttons, unused CSS). Runs in the Tests workflow, so dead code stops publishing.
- ✅ **ESLint** (`eslint.config.mjs`, dead or wrong code inside functions only: unused locals, unreachable code, duplicate keys, empty blocks without a comment). In the Tests workflow.
- ✅ **Search rules** in `CLAUDE.md` ("Reading and changing the code"): `grep -nw` or `code_index.py where`, never awk `\b` or line-range filters.
- 📋 **R12: split the `events.js` click handlers** into one small named function per action in a table per area (`BUGS.md`). After it: ESLint `no-redeclare` on.
- 📋 **T14: flaky `remote_session_links`** (`BUGS.md`), and the same treatment for the rest of the suite: replace fixed sleeps (`wait_for_timeout`, 89 in all) with waits for the expected state, so tests are both faster and steadier.
- 📋 **State field reference:** one commented list of every `S` field (44) and `ui` field (90) where they are set up in `js/state.js`: what it holds, saved or screen-only, sent to other devices or not. `code_index.py check` then reports a field that is used but not listed. Today the meaning of most fields is only in the code that uses them.
- 📋 **Data shapes:** one comment block each for a combatant (`c`), a stat block (`m`), a library character (`l`) and a parsed action (`p`): every field and its meaning (`c.ue`, `c.mu`, `c.lc` ...), next to `fixIds()` / `cleanMon()` which already force those shapes. Needed before the scene layer and the session file add more fields.
- 📋 **Names built from strings:** where code assembles a class or `data-act` name (`"s-" + state`, `selHTML("fmax", ...)`), a comment lists the full names it can produce, so a plain search finds them too.
- 📋 **Session file schema first** (already planned under "Scene layer"): a written, versioned schema with a test, before the second app or MCP server reads the same data.
- Order: R12 and T14 first (they unblock the lint rule and steady the tests), then the field reference and data shapes, before the scene layer starts. No behaviour changes in any of these; full tests after each step.

## Stage 1: table-ready tracker (alpha → v1.0)

| Goal | Status | Notes |
|---|---|---|
| Initiative, HP, AC, conditions, death saves, Undo | ✅ | |
| Damage types, resistances/immunities, concentration, legendary/lair, reactions | ✅ | |
| Kanka player sync (GitHub Action) | ✅ | Also checks levels against session reports |
| D&D Beyond public character import (GitHub Action), per-field Keep / Use merge | ✅ | Unofficial and fragile; public sheets only |
| Your files: own stat blocks and spells, loaded on the device (Data → Sources) | ✅ | Kept on the device and in the backup |
| Your files by link (Dropbox, Gist, Supabase Storage; Google Drive with an API key), with Update | ✅ | 14 Nov; read once and stored, so still offline at the table |
| File integrity check: known fields only, forced types, size limits; script in file text never runs | ✅ | 14 Nov; `cleanMon()` / `cleanSpell()` / `cleanAliases()`; test `hostile_or_broken_file_is_harmless` |
| Tests run everywhere on a made-up book (`tests/fixtures/test-book.json`); own file only for one optional check | ✅ | 14 Nov; 89 tests on GitHub, none skipped there |
| Content-Security-Policy on the page (second lock: even a missed escape could not run script or send data elsewhere) | ✅ | 14 Nov; own scripts only, listed hosts only (Supabase, Discord, Drive API, Dropbox, GitHub raw); linked files from other hosts are refused with a message; D&D sources listed ahead of use; host list agreed by Andrew; test `security_policy_holds` |
| Tell the user what a file check dropped or cut, per entry | 💡 | Today only the count of skipped entries is shown |
| Encounter XP / difficulty while planning | ✅ | 2024 DMG budgets; hidden while combat runs |
| End combat without clearing | ✅ | Keeps creatures, HP and statuses |
| Spells & Conditions tab: SRD 5.2 spells (SRD 5.1 for 2014 rules), full condition text, offline | ✅ | `reference.json`, `reference-2014.json` |
| Effects (lair actions, hazards) with damage / save / status | ✅ | |
| Action pad: number and type wheels, Half, + Extra, Max HP −, statuses, one Apply | ✅ | Heal / Temp HP / Max HP in the type wheel |
| Status list: General section, spell names, single-condition spells linked, concentration prompts | ✅ | |
| Monster actions parsed (341/341) and shown as tappable cards | ✅ | `tools/check_actions.py` |
| Action economy: actions / bonus / reactions per turn, Multiattack circles, recharge, X/Day per encounter | ✅ | |
| Tap-to-use: targets, hit/miss or failed/saved, preloaded damage, crit, reactions, one Apply | ✅ | |
| Monster spells, legendary actions, grapples through the same flow | ✅ | |
| Player spells against monsters (D&D Beyond spell lists) | ✅ | |
| Table view line (save DC to roll, player damage to write down) | ✅ | |
| Combat log per encounter, downloadable | ✅ | |
| Phone layout for building encounters; iPad/desktop one-line toolbar | ✅ | |
| Code map, CLAUDE.md, README user manual | ✅ | Reviewed 6 Nov 2026 |
| Controlled live table test | ✅ | 12 Nov; follow-ups at the top |
| v1.0 | 📋 | After the live test; see checklist |

### Before v1.0 (checklist)
- [x] Live table test on the iPad; log findings in BUGS.md (12 Nov)
- [ ] Code health: BUGS.md T14 (flaky session test, 30 passing runs in a row) and R12 (events.js handlers split) fixed, after table test 2

## Tap-to-use monster actions (mini roadmap A–G) ✅ complete 6 Nov 2026

| Stage | What | Status |
|---|---|---|
| A | Parser: attacks, saves, damage parts, Multiattack, Spellcasting, limits; coverage report | ✅ 341/341 monsters, 188/188 Multiattacks; 12 entries are text-only effects the DM reads |
| B | Cards: limit tags, spell groups, roll tables as sub-cards, two per row | ✅ |
| C | Action economy: Use, hidden used cards, X/Day per encounter (no long rest), Multiattack circles | ✅ |
| D + E | Targeting: chips in the pad, Miss without target, failed/saved per target, preloaded damage, adv/crit reminders | ✅ |
| F | Monster spells (DC, upcast dice, status, concentration), legendary action buttons, grapples linked | ✅ |
| G | Crit toggle, reactions on targets (Shield, Uncanny Dodge, monster reactions), combat log, table view line, player spells | ✅ |

Open follow-ups from A–G:
- ✅ (14 Nov) Legendary actions are no longer repeated in the turn card's Traits fold (the between-turns bar is the tappable version; the full text is in the stat block).
- ✅ Player spell slots (from class levels, tap to use).
- 💡 Clay Golem's and Aboleth's Multiattack summaries read slightly off (see BUGS.md); the full sentence is shown, so low priority.

## Stage 2: planned features

### Effects
- ✅ Damage, save and timed status; Apply on the effect's turn.
- ✅ (14 Nov) "After N rounds": an effect can start in a set round and last a set number of rounds, then ends by itself (README: Timed effects).
- 📋 Saved target lists.

### Encounter difficulty extensions (💡)
- CR / XP for effects and hazards, counted in the encounter XP.
- Lair XP (2024 stat blocks list a higher XP in lair).
- "Rounds to defeat" estimate from party damage.

### Reference extensions
- ✅ Status list sorted: General section first, spells the creatures in the encounter can cast listed first, real spell names.
- ✅ Player spell lists (from D&D Beyond).
- 💡 Compact stat block setting (Failure / Success inline).
- ✅ (27 Nov) Status chips: tap the name for the rule (conditions and spells), × removes.

### Character library (📋)
- ✅ Search, ticked first, pinned Add, Delete all; Kanka and D&D Beyond import into one library.
- ✅ Groups / tags (e.g. "Blackrock regulars", "guest players"), filter by group, tick whole group; source shown per character.

### Data and edition (📋)
- 📋 **Local monster images** (kept out of the repo, like book data). Images do not fit in `localStorage`, so this feature brings its own storage. Options, to choose when it is built:
  1. **IndexedDB on the device** (suggested start): the browser's built-in database, no practical size limit, works offline, no account. Images are added like "Your files" (a zip or a folder pick). Cost: per device, and lost if the browser data is cleared, so the source files stay the backup.
  2. **Thumbnails only:** shrink each image on the way in (about 200 px WebP, 10 to 20 KB), so 500 monsters take 5 to 10 MB. Combines with any option below and keeps the iPad fast.
  3. **Origin Private File System:** real files inside the browser's own storage; good for very large sets, but newer and harder to inspect than IndexedDB. Only if option 1 proves too slow.
  4. **Read from a link at the table** (your Google Drive / Dropbox folder, cached by the service worker after the first view): nothing to copy per device, but needs the internet once per image, a host in the security policy, and the Drive API allowance.
  5. **Supabase Storage (private bucket):** one upload, every device; needs a login so the images stay private, which is a new security surface (accounts, access rules). Fits together with the cloud backup in Stage 3, not before.
  - Not an option: images in the repository or on GitHub Pages (not open content).
  - In all cases the images stay out of the backup file (too large); the backup notes which image set was loaded.
- ✅ 2014 / 2024 rules switch (14 Nov): SRD 5.1 spells for 2014 characters, half-caster slots, 2014 monster names.
- 💡 Data files (reviewed 6 Nov 2026): Kanka and D&D Beyond exports share one character shape. Monster actions stay as stat-block text parsed in the app (your own files use the same format and need no build step). Possible later: monster saves / resistances / immunities as fields in `monsters.json` to drop about 15 lines of text matching in `defs()` / `saveOf()`.

### Blackrock levelling (Kanka)
- ✅ Level check in the Kanka workflow: sessions per character from report links, expected level, Discord message for the Loremasters (`kanka_levels.md`). Flags reports with no characters named.
- 💡 If Andrew gets edit rights on the Blackrock Kanka: write the new level to each character's "Class, Subclass & Levels" field automatically after each report (needs a token with write access and a way to pick which class gets the level for multiclass characters).

## Stage 3: network features (📋, deliberately postponed)
- ✅ Cross-device table view and player links (Supabase Realtime Broadcast, see README *Remote session*); confirmed on two devices 13 Nov.
- Cloud backup / sync of app state (today: manual Export / Import).
- 💡 **Storage beyond `localStorage`** (decided 14 Nov: not until needed). Today everything is in the browser's `localStorage`: about 5 MB per device, one browser only. Move when storage used (Data → Sources → Loaded now) passes about 3.5 MB, a save fails, or local monster images arrive. Steps, smallest first:
  1. A warning in the app when storage used passes 70 %.
  2. Monster files (the largest part) into IndexedDB: no practical size limit, same offline behaviour; state stays where it is.
  3. Ask the browser to keep the data (`navigator.storage.persist()`), so iOS does not clear it after a week unused.
  4. Images: see *Local monster images* under Data and edition for the storage options.
  5. Cloud backup (above), which also covers a lost or replaced device.

## Later ideas (from the original plan)
- 💡 Encounters generated from DM notes: an AI writes a prepared-encounter file (documented schema) that the app imports with Load / Add.
- MCP server / voice input at the table, with an at-a-glance status.
- Scene and encounter library; tracking which scenes land well (the combat log is a first data source).
- Kanka articles / reports after the session (the combat log can feed them).
- Lights (Lumi?) and music (Pocket Bard) on scene changes.

## Comparison with other tools (re-scored 6 Nov 2026, afternoon)

Score 0–5 against popular trackers (D&D Beyond Encounter Builder, Improved Initiative, Shieldmaiden, Kobold+ Fight Club). "3 Nov" = previous review; – = not scored then.

| Feature | 3 Nov | Now | Notes |
|---|---|---|---|
| Initiative, rounds, turn card | 5 | 5 | Turn card shows only what the creature can still do |
| Batch damage/heal/temp HP + Undo | 5 | 5 | One Apply for damage, half on save, statuses; Undo covers the whole action |
| Damage types (resist/immune/vulnerable) | 5 | 5 | Two damage types per action, each checked separately |
| Conditions with rule text + auto-effects | 5 | 5 | Single-condition spells linked; save-ends buttons, staged effects (Petrification, Sleep), damage ends Sleep / Hypnotic Pattern |
| Concentration links, auto-expiry | 5 | 5 | Prompt to end concentration when no targets are left |
| Legendary/lair, reactions | 5 | 5 | Legendary actions tappable; reactions flagged on targets |
| Monster actions: tap to use (attack / save / spell) | – | 5 | Preloaded damage, targets, crit, per-target outcome; spells inside other actions, roll-table legendaries (Eye Rays) |
| Player spells (upcast, multi-ray, cantrip scaling, Hex/Mark riders) | – | 5 | Each ray/beam its own pick; per-hit riders default 0 |
| Action economy tracking (multiattack, recharge, X/Day) | – | 5 | |
| Saves view, player DCs | 4 | 5 | DCs from Kanka or D&D Beyond; save bonuses on target chips |
| Monster library + homebrew import | 4 | 4 | 2014 names find 2024 stat blocks; no 2014 stat blocks |
| Prepared encounters / reinforcements | 4 | 4 | |
| Encounter difficulty / XP budget | 4 | 4 | No lair XP or hazard CR yet |
| Spell / rules lookup | 4 | 4 | Spells & Conditions tab; both editions of SRD spells; more through your own files |
| Lair actions / hazards that act | 4 | 4 | Templates + saved templates; start-of-turn damage one tap; start round and number of rounds |
| Building encounters on a phone | 4 | 4 | |
| Party library management | 3 | 4 | Groups/tags, filter, tick a whole group, source per character |
| Character import | 3 | 4 | Kanka + D&D Beyond; links found in Kanka descriptions import automatically (name/class checked) |
| Player view on another device | 2 | 5 | Remote session (13 Nov): table link and per-player links on other devices (Supabase Realtime), DM toggles for HP / AC / initiative / conditions |
| Combat log / session record | – | 4 | Per encounter, downloadable; not yet fed into reports |
| Backup / restore | – | 4 | One file with everything incl. monster files; still manual |
| Cross-device sync / cloud save | 0 | 1 | Live table and player links only; app state is still manual Export/Import |
| Dice roller | 0 | n/a | Deliberately absent: dice are physical |
| Maps / tokens | 0 | n/a | Out of scope for in-person play |
| Voice input | 0 | 0 | Long-term goal |

DM pain points: tracking HP, conditions and durations ✅; forgotten triggers ✅; book flipping ✅ (cards, spells, conditions); flipping between sources ✅ (actions applied from the card); balancing encounters ✅ (XP); players not ready on their turn ❌ (idea: an "on deck" line in the table view); slow setup ✅ (party library, prepared encounters, imports).

## Player link permissions by phase (waiting for table test 2, Andrew 27 Nov)
Andrew's current routine: **AC** on once at the start of the session, **Initiative** on at the start of each combat, then **Reactions and spell slots**, **Conditions** and **HP** on during combat (HP possibly switched on only while players heal themselves).
- 💡 **Auto-switch on Start combat** (only if the routine holds after the play test): starting combat turns AC and Initiative off and Conditions, Reactions and spell slots (and HP) on; ending combat puts the earlier settings back. Rests already open HP and slots by themselves (`restStart()`).
- 💡 **Shield on / off** for players during combat, if AC changes a lot at the table: a one-tap +2 AC toggle on the player card (like a status, so the DM sees it and it can go back), instead of opening AC editing in combat.

## Scene layer: skill checks, social encounters, scenes and clues (ideas, Andrew 27 Nov)
One layer for everything outside combat, built on what save requests already do (push a prompt to the table and phones, collect answers, show them in the open: `askSave()`, `S.ask`, `askView()`). Guiding principle: **guide the start, never close options.** The DM decides what is shown and when; players stay free to do anything not on the screen.
- 💡 **Skill checks like saves:** skill proficiencies (and expertise) from Kanka / D&D Beyond; "📱 Ask for a Perception check" with each player's bonus, optional DC, totals and pass / fail on the table view, kept in a record like the saving throw record.
- 💡 **Social encounters:** an NPC card with attitude (Hostile / Indifferent / Friendly, the 2024 Influence rules), drives, beliefs, weaknesses and desires, what they want from the party, and the clues they hold. Attitude moves with the conversation; the card keeps the scene goal-oriented and reminds the DM of planned clues before the NPC leaves.
- 💡 **Scene introductions:** a scene with a read-aloud intro, a picture of the place or NPC when available, and a few **points of interest** ("rickety drawbridge", "life-like gargoyles", "bored guard"). Each point is hidden until the DM shows it (for example when players seem stuck) and can be hidden again when it no longer matters; the table view lists only what is shown.
- 💡 **Clue tracking:** points and clues marked followed up / found / missed, so planned notes don't slip; a check before the scene ends for critical clues not yet found (the three-clue rule: each conclusion should have more than one way in).
- 💡 **Progress clocks** (agreed 27 Nov): segmented clocks for chases, heists, rituals and countdowns, shown on the table view or kept secret. Linked to rolls: a successful check or save fills a segment, a failure fills the enemy's clock; full clock triggers a note or effect.
- 💡 **Handouts and loot to phones** (agreed 27 Nov): letters, maps and pictures pushed to player links; at the end of combat each player's loot share (already built for Discord: `lootSplit()`, `lootText()`) also goes to their phone.
- 💡 **Scene / combat switch** (agreed 27 Nov): one table view for both; the scene layer shows scene points, clocks and handouts, combat shows the strip and feed.
- 💡 **End-of-session report** (agreed 27 Nov): drafted from the combat log, clues found, saves and clocks, with highlights per combat (crits, near-deaths, defeats, saves against the odds). The DM and every player can add their own favourite moments from their phone before it is finalised. Feeds the Kanka report item above.
- 💡 **Session builder** (Andrew, 27 Nov): turn DM notes into one session file (scenes, NPCs, clues, encounters, clocks, handouts) that Encounters imports and runs, as in the game-flow planning of 26 Nov. Could be a separate project, which would move encounter building out of the run-time menus and make them simpler.
  - **Decision note (27 Nov), the case against splitting now:** two apps share one file format, so every change to it must stay in step in both (versioning, migrations, tests on both sides), and the builder would need its own copy of monster and spell lookups. Plan: first define and version the session file inside Encounters (import / export, a schema, tests with made-up data), run real sessions from it, and only then decide whether the builder becomes its own tool. This also keeps to "one format to v1.0 first".

## Dice statistics (idea, Andrew 27 Nov)
- 💡 **Record every unmodified die roll** per character (attacks, saves, checks; d20 first), across all encounters and games, kept with the character in the library rather than in one session.
- 💡 **Distribution per player:** a histogram of their d20 results against the fair expectation (each face 5%), with the number of rolls and a plain-language note on how sure the comparison can be (a chi-square test needs a few hundred rolls before "cursed dice" means anything). Players see their own; the DM sees all. Builds on the saving throw record (`S.saveLog`, `saveChart()`), which today stores totals with modifiers, not the raw die.

## Table view: text and pictures for the players (idea, Andrew 27 Nov)
- 💡 **Hazard and trap text on the table view:** an effect or trap can push a short text for the players to read (like the save request banner), built on the save requests (`askSave()`, `S.ask`) and the table feed.
- 💡 **Pictures** on the table view and player links once monster / scene images arrive (see the image storage options).
