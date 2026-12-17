# Expedition Planner for Path of Exile 2

Find the Expedition route with the highest estimated profit in Exalted Orbs (ex). The planner finds remnants and currency chests in your screenshots, reads visible English rewards and draws numbered placements. You place the charges in the game.

## Install on Windows

1. If you have version 1.1 or earlier, close it and uninstall **Expedition Planner** from **Windows Settings → Apps** first. This prevents a shortcut conflict. Your saved maps and profit settings stay on your PC.
2. [Download Expedition-Planner-Setup.exe](https://github.com/Baluditor/poe2-expedition-planner/releases/latest/download/Expedition-Planner-Setup.exe) and double-click it.

Use the desktop or Start menu shortcut next time. Setup includes Python, English OCR and video support. It installs for your account on 64-bit Windows 10 or 11.

This build is unsigned. Windows may show an unknown-publisher warning. Verify the file with the person who sent it if you are unsure where it came from.

## Automatic updates

Starting with version 1.2, the installed app checks GitHub in the background when you open it and every six hours while it stays open. Use **Map menu → Check for updates** to check sooner. If an update is ready, close the planner normally. You’ll get the new version the next time you open it.

The planner also checks for new recipes, icon patterns, league defaults and loot estimates. These take effect on the next launch so values stay consistent during your run. Your saved settings take priority. If GitHub is unavailable, you can still plan with the last working data or the copy included with the installer.

## Plan your first route

Click **Try a 13-remnant route** to practice without opening the game.

1. For a real run, start with **Map menu → New blank map**. In the game, open the centered Tab map near the detonator.
2. Capture a screenshot with **Win+Shift+S** and paste it into the planner with **Ctrl+V**. Paste overlapping views at the same map zoom before calculating. Include at least three matching icons in each pair. You can also import screenshots or a video with **Add screenshots / clip**.
3. Check the gold start marker and charge count. Right-click the correct spot if a marker is missing. **Reach** and **Radius** are estimates. Use **Measure** to match them to the placement preview in your game.
4. Capture each remnant’s reward list when you can. A map icon alone can’t reveal the item choices. Double-click a marker to fix a reading or enter a value.
5. Keep **Max profit** selected. In **Profit & prices**, check your league, adjust loot estimates and enter your cost per run. Click **Save**, then **Calculate best route**. Follow the arrows from **START**. Check each blast circle and the terrain in the game.

Press **F11** for a larger map. Click a number to inspect a step. Drag a charge to move it. **Ctrl+Z** undoes a move. Choose **Map menu → Export placements on screenshot** for one PNG.

## How Max profit chooses a route

The planner compares routes by **quoted rewards + estimated loot − cost per run**. A route with fewer remnants can win. The entry cost changes the net profit by the same amount on every route, so it only comes off once. A negative result means the modeled loot falls short of that cost.

- **Quoted rewards** use the stack size times the league price. The planner chooses one offer per remnant and counts each marker on its first hit. A stack of three orbs at 5 ex each beats a single 12 ex item. The planner never adds both.
- **Estimated loot** covers currency chests, unpriced remnants, manual values and the extra monster drops you expect from gold-bordered runes. A gold rune adds your estimate for each remnant on a later blast. It adds nothing for a second remnant on the same blast. See the [Grand Expedition guide](https://mobalytics.gg/poe-2/profile/lolcohol/guides/grand-expeditions-and-logbooks) for rune transfer mechanics.
- **Unpriced offers** appear in the sidebar. When a remnant has a quoted offer, the planner compares the quoted options. If none have a price, it uses one fallback for the whole remnant. Double-click a marker to supply its total in ex, including any rune bonus. Clear that field to restore automatic pricing.

The starting estimates are guesses. Change them in **Profit & prices** to match your runs. A **~** in the route means a step includes an estimate.

| Source | Starting estimate |
| --- | ---: |
| Regular currency or mystery chest | 0.5 ex |
| Rare currency chest | 3 ex |
| Remnant with no priced offers | 1 ex |
| Gold rune per later remnant | 0.1 ex |
| Runic monster flag or entry cost | 0 ex |

The search compares possible placements within your charge budget. It keeps a limited set of promising routes and checks whether shifting neighboring charges can collect extra loot. When you recalculate, it also compares your current placements at the same prices. It cannot guarantee the best possible route, predict random drops or detect every wall.

## Read the map

- The currency row shows covered chests out of all the chests found. Mint rings show hits, orange rings show misses and stars mark rare chests. A small **c** marks a regular chest under a charge number.
- New maps start in **Max profit**. Older saves keep their original mode. Switch the dropdown to **Max profit** and calculate again. Old point overrides have no effect on profit.
- **Most remnants** prioritizes remnant count. **Most currency** prioritizes total chests and favors rare chests on ties. **Remnant value** and **Normal map** use point scores. **Priced items only** ignores unpriced rewards unless you give them a fixed score.
- Stand near a remnant to show its runes. Capture its English reward list to compare offers. Double-click a marker to review or correct it. **Map menu → Rescan currency** checks a saved screenshot again.

## Capture and privacy

**Record new map** starts a fresh survey. With the game in front, tap **F7** per view and **F9** to calculate. Auto capture is off by default and intended for authorized testing. The app reads screen pixels and sends no game inputs.

Screenshots and OCR stay on your computer. Update checks fetch public files from GitHub without uploading maps, settings or results. **Save map with screenshot** includes those pixels in the saved file. **Save map data only** omits them. Both save the route settings and marker values.

By default, **Max profit** checks [poe.ninja](https://poe.ninja/) when you calculate a route with reward offers. The request includes the league and item category. The planner reuses quotes for an hour. If a refresh fails, it can use saved quotes for up to 24 hours. Turn off automatic checks in **Profit & prices** to use cached quotes and estimates offline.

## Development

[Build and test the installer](packaging/BUILD.md). Recipe reference data comes from [PoE2DB](https://poe2db.tw/us/Runeshape_Combinations). This independent tool is unaffiliated with Grinding Gear Games.
