# Feedback log

Findings from real use, logged as they come up; built later. Newest session first. Bugs still go in `BUGS.md`; a finding that turns out to be a bug moves there and keeps its ID in the note.

## 2026-11-27 - Preparing an encounter (Andrew)

| # | What happened | What was wanted | Notes / status |
|---|---------------|-----------------|----------------|
| FB1 | Couldn't find the monster namer while building an encounter by hand with the "Add" button | Find the namer where monsters are added | The switch exists but is hidden at Data → Encounters → Encounter generator → "More options", although it applies to every group added (`addMon()`), not only generated ones. Open: move it near Add |
| FB2 | No way to give a group its own base name: wanted to add Scouts but name them "Lizardfolk" | Fixed part chosen by the DM ("Lizardfolk") plus a varying adjective ("Bold Lizardfolk", "Scarred Lizardfolk") | Today the namer always uses the stat-block name (`adjName(m.name)`), and ✎ renames only one combatant at a time. Open: a base name per group when adding |
| FB3 | Couldn't find the quick way to clear a set-up encounter | Save and clear in one step from Data → Encounters → Prepared encounters ("Save current encounter"), to set up several encounters in a row before a session | The existing way is 🗑 **Clear** at the end of the toolbar (tap twice). It removes everything, players included, while "Save current encounter" saves only monsters and effects. Open: a "Save and clear" that keeps the players, the way Load already does. **Requirement:** clearing an encounter while preparing must keep the party, because the party's levels set the difficulty (XP budget) of the next encounter being built. Either a "clear monsters only" or a stored party that comes back after Clear |
| FB4 | Effects on the main board can't be edited the way monsters can (✎) | Edit an effect (name, initiative, DC, timing, wording) from its board row | Today an effect row has only show / hide for players and Remove; changing one means removing it and adding it again. Open |
| FB5 | A generated encounter saved to the library can't be tweaked and saved again | Load it, make small edits, then "Save changes" to overwrite it | Overwriting already works, but only if you type the exact same name in "Save current encounter" and confirm; Load doesn't remember which saved encounter is on the board, so there is no "Save changes" button. Open: remember the loaded encounter and offer "Save changes" (name and note filled in) |
