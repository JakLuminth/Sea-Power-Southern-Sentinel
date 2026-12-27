# Southern Sentinel ’85 · Editing and playtest notes

## Content ownership

[The campaign](../mod/campaigns/southern-sentinel-85/campaign.ini) is a 19-node graph with 13 operations, six events and four points where optional missions expire. The last combat mission is node 17. Nodes 18 and 19 are the newspaper and service record. Keep their parent chain intact.

### Editing briefings

Edit the text and layout directly in each mission’s `_briefing/BriefingText_en.xml` file. For example, [Barrier at Addu Atoll](../mod/campaigns/southern-sentinel-85/missions/01%20Barrier%20at%20Addu%20Atoll_briefing/BriefingText_en.xml) contains the title, dated summary and four sections. For changes to Orders, Available forces, Tactical notes or On success, edit the corresponding `TextBlock` and save the XML. No build step is needed.

When changing the title or dated summary, update `Name` or `Description` under `[Language_en]` in the [matching mission INI](../mod/campaigns/southern-sentinel-85/missions/01%20Barrier%20at%20Addu%20Atoll.ini). The title combines `MapShortName_en` and `Name_en` from `campaign.ini`. Keep tactical popups, map labels, objectives and weather messages in the mission INIs.

Use the short code from the campaign map in player-facing material. Preserve existing filenames, formation names and reserve tags. A file prefix can differ from the current map code.

| Map | Node | INI prefix / reserve | Mission |
|---|---:|---|---|
| 01 | 3 | 01 / ss01 | Barrier at Addu Atoll |
| 02 | 4 | 02 / ss02 | Eight Degree Escort |
| 03A | 6 | 03A / ss03a | Silent Watch off Sabang |
| 03B | 7 | 03B / ss03b | The Missing Signal |
| 03 | 8 | 04 / ss04 | Sunda Gate Counterstrike |
| 04A | 9 | 04A / ss04a | Picket at the Sunda Gate |
| 04 | 11 | 06 / ss06 | Lombok Intercept |
| 05A | 12 | 06A / ss06a | Lifeline South |
| 05B | 13 | 05 / ss05 | Hammer from Learmonth |
| 05 | 14 | 07 / ss07 | Darwin Lifeline |
| 06A | 15 | 07A / ss07a | Northern Shield from Darwin |
| 06B | 16 | 08A / ss08a | Silent Ledger |
| 06 | 17 | 08 / ss08 | Last Light off Nicobar |

### Forces and persistence

- [Player roster](../mod/campaigns/southern-sentinel-85/player_task_force_roster.ini) defines the purchase pool and airbase identities. Every deployed airbase squadron needs a corresponding national identity even if the player cannot purchase it. Omitting it can stop the campaign during task force creation.
- [Reinforcement formations](../mod/campaigns/southern-sentinel-85/campaign_formations.ini) use each scheduled hull once. Check the first opening, a replay and a save/load around every arrival. A side mission must never be required to receive the next scheduled wave.
- [Stations](../mod/campaigns/southern-sentinel-85/campaign_airbases.ini) hold aircraft and stores. Tactical recovery points represent departure from the local action. Strategic fuel shipments are abstracted. Aircraft have finite fuel. Darwin’s coalition detachments include US aircraft at an Australian base.
- The [opposing roster](../mod/campaigns/southern-sentinel-85/enemy_theater_roster.ini) holds **69 persistent hulls**, 35 protected by mission tags. A formation station matches its own tag or `shared`. Keep the pool nation's suffix aligned with its formation. Coastal craft, air patrols and merchant pools are reusable. Both campaign and mission files point to the same two theater rosters.
- The [reserve tests](../scripts/test_reserves.py) derive each protected tag from the lowercased filename prefix with `ss` prepended. They check that each combination of maximum-size formations can draw distinct hulls from its own reserves after shared hulls are exhausted. Keep fixed merchant identities out of overlapping random draws. A standalone launch cannot establish that campaign attrition works.
- [Commander settings](../mod/campaigns/southern-sentinel-85/commander_settings.ini) hold the national choices, badge references and five fictional awards. Three conditional citations have one rule for each navy. The service record and citations reference the game's data bindings. Their samples use illustrative totals.

### Convoy routes

Sea Power applies `/SetTelegraph,0` when a ship **starts** the leg to that waypoint. Put an ordinary waypoint well inside the exit circle, then a separate stop waypoint farther along the same course, also inside. In 02, Klavdia uses `16,0,0.6|32,0,0.6|34,0,0.6/SetTelegraph,0`. Omitting the middle point leaves her stopped near 16 NM east of the origin, outside the exit. Check both ends of the final leg in 02, 04A, 05A and 05.

For single-ship sorties, address orders to `CO {SelectedUnitName}`. A ship deployed directly from Reserve can have `Reserve` as its task force name.

In 05A and 05, keep `TaskForceModeIgnoreUnit=True` and `JoinTaskForce=True` on Canberra and Hobart. This keeps the local ship on station when the fleet is generated. Pair each survival condition's `_Units` with `_UnitsSpawnAnchor` at the deployment anchor. In a tactical save, check that the condition lists just the ships the player deployed. A bare reference can lose its target. The anchor selects the whole group, so 05A requires the assigned escort and 05 requires at least one deployed ship to survive.

Settle outstanding objectives before issuing a final result. `Action_ObjectivesCancel` can overwrite a completed objective. Guard cancellations with the original completion triggers. For example, in Picket, sinking the submarine earns credit even if the convoy fails. A surviving submarine leaves the search canceled when the mission ends. Check both cases in the after-action report.

### Withdrawal orders

An active trigger remembers a satisfied `UnitsInTheArea` condition even after the ship leaves. In 03A and 06B, keep the escape trigger disabled until the oiler sinks. In 03B, enable withdrawal after either team lands. Keep the exit circle on the briefing map for planning. The tactical circle appears when withdrawal becomes available.

To check the order, enter the exit early and sail back out. Complete the strike or delivery, acknowledge the message and let the clock run outside the circle. Victory should wait until the unit returns.

### Retrying missions

Campaign variables can persist after defeat. Exit to the campaign map and launch again when testing retries. Check that a failed island transfer leaves both routes and the deadline available on retry, a previous submarine kill gives no credit when the next search expires, and a past loss at Darwin does not block a clean convoy award. Preserve support earned in earlier missions.

In Hammer, check each retry starts with three armed F-111Cs. Return all three without a strike, then repeat with one safely home and two lost. Allow weapons in flight to resolve before judging the result. A recovered aircraft counts as a survivor, but cannot make a second sortie.

## Local validation

Run the offline suite from the repository root with Python 3.10 or later. It uses only the standard library and works without a game installation.

```powershell
python -m unittest discover -s scripts -p "test_*.py"
```

The suite checks campaign progression, mission outcomes, fleet availability, reserves and plotted routes. It also verifies briefing paths, XML structure, section order, titles and summaries. To run a single group of checks, replace `test_*.py` with a filename such as `test_outcomes.py`.

### With an installed copy

Set the installation path for the local Steam library. These checks read the game's data in place.

```powershell
$game = 'C:\Program Files (x86)\Steam\steamapps\common\Sea Power'
$original = Join-Path $game 'Sea Power_Data/StreamingAssets/original'
python scripts/check_installation.py --original-root $original
python scripts/check_terrain.py --original-root $original
```

The terrain check samples the initial positions, plotted legs, formation envelopes, player deployment areas, island transfer routes and submarine exits every quarter nautical mile, under both a minute grid and a latitude-corrected projection. Its 15 m water threshold screens for land and shoals. It also checks submarine legs against conservative screening depths of 40 m for shallow orders and 200 m for below-layer orders. These are test margins. Actual layer depth, draft, underwater clearance, steering, player choices and AI behaviour require live tests.

## Evidence from the 0.9.3 review

- The offline reserve audit covered 58 dynamic slots, two rosters and 23 combinations of maximum-size formations. The installation check resolved 526 unique vessel and squadron identities on Steam public build **0.9.3-261116** (26712472) and checked selected capacities, loadouts, scripted ammunition and UI references.
- The regression tests include all 128 combinations of winning or skipping the seven side missions. The outcome model feeds observations to the authored conditions. Its two-ship stand-ins for generated groups check that a surviving follower matters. It does not simulate AI, combat, scoring, the engine's trigger scheduler or save persistence.
- The tests compare each area objective with its briefing circle. The terrain pass covered 93 routes and sea areas, 15 submarine legs and two land sites.
- Off-screen WPF layout checks covered the 13 briefings at 406 × 700, 490 × 795 and 570 × 860. Nine original orders overlapped their footers at the narrowest size. The revised orders all cleared them by at least 32 layout units. Check the in-game rendering separately, especially small labels.
- All five rules tabs fit or scrolled vertically at three WPF sizes. The revised service record showed 11 ships and eight squadrons in a 735 × 849 panel without scrolling. A 46-ship sample scrolled to the last row. The game supplies the flags, controls and PNG export. Check those in Sea Power.
- A Royal Navy **Historical Reinforcements** run on this build reached all 13 operations, completed the seven optional sorties and opened the victory Gazette and service record with five ribbons. It included retries, save reloads, time compression, simulated losses and disabling attacks for selected checks. Silent Ledger and Last Light also reached victory with normal weapons and prior knowledge of the opposition. Use this as evidence of progression. Balance and first-time difficulty still need independent play.
- On **Points-Based / Difficult**, a Royal Navy captain purchased Avenger, Brazen, Cardiff and four Lynx for 379 of 400 points. A failed withdrawal in each of 03A and 03B left both optional benefits off at Sunda. Skipping Picket left the Lombok leader unidentified by headquarters. This run stopped at Darwin’s opening.
- Compare ammunition at sea. In Historical play, Moosbrugger started Darwin with seven Harpoons before Lifeline South and eight after winning it, despite the planner still showing seven. In Points-Based play, after reloading and skipping both Darwin sorties, Cardiff carried over 20 of 22 Sea Darts and Perth four of six Harpoons.
- At Addu, **Starting Airborne Flights** showed **0/1 None** in both fleet modes while the map showed **1 x P-3C** and **Manage** reserved two Harpoons and four torpedoes. In Historical play, launching unchanged put Trident 1 under **Formation Manager → Air**. It responded to a waypoint order. In Points-Based play, selecting **None** in **Manage** removed the map label and released the weapons. Selecting the P-3C again restored both.
- Developer mode can stage losses through **F10 → Units** and **Damage**. Check the selected ship before applying damage. Inspect **Score** and the final report. At Addu, **Declare Victory** showed a Pyrrhic Victory while the objectives remained open. Leaving that result did not unlock Eight Degree Escort. That session also logged repeated `KeyNotFoundException` entries in `SeaPower.DM_TestTools.ScoreWindow`.
- Closing the campaign map window sometimes logged `NullReferenceException` in `SeaPower.LinearCampaign.OnDestroy`. This also occurred in **Pacific Strike** with the campaign mod enabled and in **UK01** with all mods disabled. The **AR01** session closed cleanly.

### Stock campaign checks

These checks reproduced three UI issues with all mods disabled. Repeat them after a game update before changing campaign data.

- **AR01 Grytviken Convoy, Historical Reinforcements.** The [flight summary](https://steamcommunity.com/app/1286220/discussions/2/358763441347090563/) read **Recon 0/1 None** and **Strike 0/2 None** before and after opening **Manage**. Leave the assignments unchanged and compare the map with **Formation Manager → Air**. Both showed one 707 and two Canberras.
- **AR01, same mission.** Compare the two merchants in Formation Manager with **Allied Units** after **Esc → Exit**. With both objectives in progress, the [After Action Report](https://steamcommunity.com/app/1286220/discussions/2/358763441347090603/) listed ARA Bahía San Blas and MISSING TEXT in place of MV Río Gualeguay and MV Río Carcarañá.
- **UK01 Operation Paraquet, Points Based / Difficult.** With **Ships include their airwing** off, confirm Brilliant F90 alone. **Airwing** showed an empty hangar (0/2). The [Add tooltip](https://steamcommunity.com/app/1286220/discussions/2/358763441347090629/) under **Builder → Aircraft** promised a free escort air group. Adding one Lynx HAS.2 to the purchase list correctly reduced the balance from 137 to 108 points.

## Live regression checklist

1. **New campaigns.** Check that Historical Reinforcements is selected by default and that Perth, Moosbrugger and Brilliant form the first group. Switch to Points-Based. Start each navy, compare same-nation prices and check the British name pool, ranks, eight ships, Lynx and Australian AS.350. On Difficult, verify that the player can equip an affordable escort with a helicopter. Inspect Reserve after each scheduled wave and after reloading.
2. **Deployment.** Launch all operations at each difficulty. Check formation minimums, random starts, local depth, convoy turns, warning times and fuel. Try moving the selected group inside and outside the blue box. Verify the one-escort limit for Picket and Lifeline South.
3. **Main actions.** At Addu keep a single follower or either supply ship alive. At Sunda compare runs with and without each detached mission. At Lombok kill the submarine first, kill it during the timed search and let the timer expire. Check that every primary objective and the awarded score agree with the tactical outcome.
4. **Convoys.** Try combat first and arrivals first. Lose one ship in Eight Degree, two in Picket, and two in each Australian convoy. Check the exit counts after a ship is lost inside an exit. Confirm that merchants hold inside the circles without joining the fleet.
5. **Detached actions.** Test helicopter delivery, boat delivery, a lost transport, late delivery and withdrawal in 03B. In both submarine patrols cross the exit before the strike, then repeat after sinking the correct oiler. In Hammer verify the three-aircraft limit. Check Darwin's fighter launches, Badger approach and aircraft recovery during Northern Shield.
6. **Carry-over.** Compare a minimal route with all seven sorties. Check three-minute contact reports, the relief boat, Darwin rearm, patrol removal, replacement Orion, two Australian ship transfers and all ribbon criteria. Check a shared sunk hull, a surviving damaged hull and ammunition on return. Save and reload a tactical encounter and a campaign between missions.
7. **Presentation.** Inspect the dispatches and both Gazette issues at the smallest supported UI size. After Last Light open the victory paper, service record and awards. Compare the exported PNG with the surviving fleet. Review the Unity log for generation, UI binding, save and shutdown errors.
