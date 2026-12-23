# Expedition Planner for Path of Exile 2

Plan an Expedition around rune bonuses, runic rewards, currency chests or total profit in Exalted Orbs (ex). The planner finds remnants and currency chests in your screenshots, reads visible English rewards and draws numbered placements. You place the charges in the game.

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
3. Check the gold **START** marker. If it's missing or misplaced, choose **Set detonator** and click the correct point on the map. Scroll to zoom or press **Esc** to cancel. Moving START clears the old placements. The planner keeps your new start when you add more views.
4. Check your charge count. Use **Measure** to match **Reach** and **Radius** to the in-game preview. Right-click to add a missing chest. Double-click a chest to change whether it's shiny.
5. Click **Calculate best route**. If the planner needs a start point, click the detonator when prompted. Follow the arrows from **START** and check the terrain and blast circles in the game.

Press **F11** for a larger map. Click a number to inspect a step. Drag a charge to move it. **Ctrl+Z** undoes a move. Choose **Map menu → Export placements on screenshot** for one PNG.

## Follow your route in PoE 2

Leave the planner running with a calculated or hand-placed route. Use windowed or borderless mode in PoE 2. Choose **Show in game** in the planner or press **F6** in the game. You'll see the numbered route in a small panel.

Open the centered **Tab** map at the same zoom you used for scouting. Stand still and press **F7**. The planner reads one view and looks for at least three matching map icons. The crosshairs mark charge centers. The circles show your estimated blast radius. Use **Circles** in the planner to hide them.

**Press F7 again after moving or panning.** The guide stays fixed between presses. If the match is unclear, the compact route stays on screen. For manual alignment, point at the detonator icon on the Tab map and press **Shift+F7**. This pins START to your cursor without reading the screen. Manual alignment assumes the scale of a full game screenshot. Check the other landmarks before placing charges, especially if you scouted with cropped images.

| Key while the overlay is on | Action |
|---|---|
| F9 or Shift+F9 | Focus on the next or previous charge and see its targets. |
| Home | Show all charges. |
| F6 | Hide the overlay. Press again to reopen the compact route. |

Clicks pass through the overlay. You still place every charge yourself. The guide hides when you switch apps and returns to the compact view when you switch back. Changing routes turns it off. During recording, F7 and F9 keep their scouting functions.

## Pick a strategy

| Your setup | Select | What the route values |
| --- | --- | --- |
| Currency chests only, the default | **Currency chests only** | Each regular chest scores 1 point and each shiny chest scores 3.5. Other loot never scores or breaks ties. |
| A juiced run for rare monster drops | **High · Rare monsters** | Spread valuable gold-bordered runes to later packs. If routes tie on rune bonuses, prefer more estimated monster loot, then higher total profit. |
| A run for the rewards you choose at remnants | **Mid · Runic rewards** | Maximize the combined value of the best stack at each remnant. Capture the reward lists so the planner can compare prices. |
| Chests with extra loot along the way | **Low · Chests** | Maximize chest value using your ex estimates. Other loot breaks ties. |
| A mix of chests and remnants | Max profit | Compare total estimated profit across all loot with a smaller allowance for inherited runes. |
| A short encounter on a regular map | Normal map | Runic monster flags first. Right-click to add missing flags. This mode uses points. |

**Currency chests only** works without reward lists or market prices. At the default weight, one shiny chest beats three regular chests and four regular chests beat one shiny. Choose **Profit & prices** to set the weight to 3, 3.5 or 4. The planner counts each chest once. Equal scores favor more chests, then fewer charges. Blasts can still hit other markers. Double-click a marker and select **Avoid** to keep it outside every blast.

Choose a strategy at the top left and click **Calculate best route** to compare routes on the same map. For profit strategies, capture remnant reward lists and check the league, loot estimates and run cost in **Profit & prices**. **Mid** and **Low** ignore rune transfer and use total estimated profit to break ties.

**High** can pass up a valuable stack to spread a rune. The sidebar shows how much quoted value you give up at the selected remnants. Choose **Max profit** if you want to weigh the quoted stacks against estimated bonuses directly.

For examples, see [Palsteron's hard run](https://www.youtube.com/watch?v=LWTuJyAirXg&t=855s), [the easier setup](https://www.youtube.com/watch?v=LWTuJyAirXg&t=1226s) and [the normal map](https://www.youtube.com/watch?v=LWTuJyAirXg&t=1613s).

## Read gold borders

Stand by the remnant and move your cursor away from its rune strip before capturing. A tooltip can hide a gold border. Capture the reward list too. A single blast can pick up multiple remnants, but a rune only benefits later blasts.

The planner reads up to two marked slots. Double-click a remnant to correct them by slot number, counting from the left, or specify the rune names directly. Use **None** to clear a slot or **Use scan** to restore the scan. A gold Opulent icon needs a gold border to carry. [Duplicate runes do not stack](https://poe.gnejs.app/poe2/expedition/runes).

In **High**, **★ Power → 4** means Power reaches four later packs. The planner counts each later remnant and each separate runic monster flag as one pack. Right-click the map and choose **Add runic monster** for a missing flag. Avoid marking the same pack twice. [Monster rarity varies](https://www.poe2wiki.net/wiki/Expedition), so a pack count only estimates your chances of reaching rares. **Max profit** counts later remnants only.

Turn on **Labels** to see runes on the map. Click a step or check **Markers** for the selected offer and inherited bonuses. After a reroll, use **Clear after reroll** on that remnant, then capture its new strip and list. The button clears that marker's old rewards, manual values and borders. It never uses Liquid Verisium in the game.

For easy runs, save your Liquid Verisium. On hard runs, check valuable stacks and long recipes before rerolling. [Lucky or minimum-rune maps](https://www.youtube.com/watch?v=LWTuJyAirXg&t=1827s) are better candidates. Check that the minimum applies to every remnant.

## How the planner estimates profit

The planner shows **quoted rewards + estimated loot − cost per run** for each profit strategy. A route with fewer remnants can win. The entry cost changes the net profit by the same amount on every route, so it only comes off once. A negative result means the modeled loot falls short of that cost.

- **Quoted rewards** use the stack size times the league price. The planner chooses one offer per remnant and counts each marker on its first hit. A stack of three orbs at 5 ex each beats a single 12 ex item. The planner never adds both.
- **Estimated loot** includes chests, monster drops and manual values. The planner uses Power as the reference for each later pack. Opulent gets 95% of that estimate. Oath, Bond, Death, Soul and Time each get 60%. Other runes get no bonus. These ratios are estimates for comparing routes. Choose your own ex values in **Profit & prices**.
- **Unpriced offers** get a single fallback per remnant if all quotes are missing. Where another reward has a quote, an unpriced offer can win on inherited loot alone. Entering a fixed total replaces all pricing and rune estimates for that marker.

The starting estimates are guesses. Change them in **Profit & prices** to match your runs. A **~** in the route means a step includes an estimate.

| Source | Starting estimate |
| --- | ---: |
| Regular currency or mystery chest | 0.5 ex |
| Rare currency chest | 3 ex |
| Remnant with no priced offers | 1 ex |
| Max profit, Power per later remnant | 0.1 ex |
| High, monster loot per remnant | 3 ex |
| High, Power per later pack | 1 ex |
| Runic monster flag or entry cost | 0 ex |

The search compares possible placements within your charge budget. It keeps a limited set of promising routes and checks whether shifting neighboring charges can collect extra loot. When you recalculate, it also compares your current placements at the same prices. It cannot guarantee the best possible route, predict random drops or detect every wall.

## Read the map

- The currency row shows covered chests out of all the chests found. Mint rings show hits, orange rings show misses and stars mark rare chests. A small **c** marks a regular chest under a charge number.
- New maps start in **Currency chests only** unless you saved another strategy in **Profit & prices**. Saved maps keep their own strategy. Older maps and preferences open **Juiced remnants** as **High** and **Easy chests** as **Low**.
- **Most remnants** prioritizes remnant count. **Most currency** prioritizes total chests and favors rare chests on ties. **Remnant value** and **Normal map** use point scores. **Priced items only** ignores unpriced rewards unless you give them a fixed score.
- Stand near a remnant to show its runes. Capture its English reward list to compare offers. Double-click a marker to review or correct it. **Map menu → Rescan currency** checks a saved screenshot again.

## Capture and privacy

**Record new map** starts a fresh survey. With the game in front, tap **F7** per view and **F9** to calculate. Auto capture is off by default and intended for authorized testing. The app reads screen pixels and sends no game inputs.

Screenshots and OCR stay on your computer. Update checks fetch public files from GitHub without uploading maps, settings or results. **Save map with screenshot** includes those pixels in the saved file. **Save map data only** omits them. Both save the route settings and marker values.

By default, all profit strategies check [poe.ninja](https://poe.ninja/) when you calculate a route with reward offers. The request includes the league and item category. The planner reuses quotes for an hour. If a refresh fails, it can use saved quotes for up to 24 hours. Turn off automatic checks in **Profit & prices** to use cached quotes and estimates offline.

## Development

[Build and test the installer](packaging/BUILD.md). Recipe reference data comes from [PoE2DB](https://poe2db.tw/us/Runeshape_Combinations). This independent tool is unaffiliated with Grinding Gear Games.
