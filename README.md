# Expedition Planner for Path of Exile 2

Choose a currency chest route or spread rune bonuses to later packs. The planner finds remnants and chests in screenshots, reads visible English rewards and draws numbered placements. You place the charges in the game.

## Install on Windows

1. If you have version 1.1 or earlier, close it and uninstall **Expedition Planner** from **Windows Settings → Apps** first. This prevents a shortcut conflict. Your saved maps and profit settings stay on your PC.
2. [Download Expedition-Planner-Setup.exe](https://github.com/Baluditor/poe2-expedition-planner/releases/latest/download/Expedition-Planner-Setup.exe) and double-click it.

Use the desktop or Start menu shortcut next time. Setup includes Python, English OCR and video support. It installs for your account on 64-bit Windows 10 or 11.

This build is unsigned. Windows may show an unknown-publisher warning. Verify the file with the person who sent it if you are unsure where it came from.

## Update from the planner

Click **Check for updates** in the lower-right corner. The installed Windows app checks for a new version and game data in the background. When a download is ready, click **Install & restart** or **Restart for new game data**. Confirm when you're ready. You can also keep planning and close normally to install later.

If a map is open when you choose to restart, the planner saves a temporary copy on your PC, including the screenshot, walls and placements. It checks the copy before closing, reopens it after the update and removes the temporary file once the map loads.

On versions 1.2 through 1.8, use **Map menu → Check for updates**, save your map, then close and reopen the planner when the download finishes. The installed app also checks automatically on startup and every six hours.

The planner also checks for new recipes, icon patterns, league defaults and loot estimates. These take effect on the next launch so values stay consistent during your run. Your saved settings take priority. If GitHub is unavailable, you can still plan with the last working data or the copy included with the installer.

## Plan your first route

Click **Try a 13-remnant route** to practice without opening the game.

1. For a real run, start with **Map menu → New blank map**. In the game, open the centered Tab map near the detonator.
2. Capture a screenshot with **Win+Shift+S** and paste it into the planner with **Ctrl+V**. Paste overlapping views at the same map zoom before calculating. Include at least three matching icons in each pair. You can also import screenshots or a video with **Add screenshots / clip**.
3. Check the gold **START** marker. If it's missing or misplaced, choose **Set detonator** and click the correct point on the map. Scroll to zoom or press **Esc** to cancel. Moving START clears the old placements. The planner keeps your new start when you add more views.
4. Check your charge count. Use **Measure** to match **Reach** and **Radius** to the in-game preview. Right-click to add a missing chest. Double-click a chest to change whether it's shiny.
5. Choose a mode. For Mid or Max, [scout the remnants](#scout-for-mid-and-max) first. Use **Draw walls** to trace any barriers the route must go around. Click **Calculate best route** and follow the arrows from **START**. Check the terrain and blast circles in game.

Press **F11** for a larger map. Click a number to inspect a step. Drag a charge to move it. **Ctrl+Z** undoes a move. Choose **Map menu → Export placements on screenshot** for one PNG.

## Check the terrain

Choose **Draw walls** beside **Set detonator**. Drag along each wall on the map. For a straight wall, hold **Shift** as you drag or check **Straight lines**. Leave gaps at doorways. Scroll to zoom and drag with the middle mouse button to pan.

Each red line takes effect when you release the mouse. Right-click a line to remove it. **Ctrl+Z** undoes a wall edit, including **Clear walls**. **Done** keeps your lines. You can also press **F9** to calculate directly. Changing a wall clears the old route and its in-game overlay. Both map save options keep your walls.

The planner reads the pale Tab map outline and looks for enclosed obstacles. Open **Terrain** to see blocked ground in red. If the button says **Terrain ?**, the outline was unclear. The planner only knows the screenshot bounds and gaps between images until you mark obstacles.

- Drag to block an area. Right-drag to reopen it. The brush button cycles through four sizes. Scroll to zoom and drag with the middle mouse button to pan.
- Use **Undo** to reverse a brush stroke, **Scan again** to read the screenshot again or **Clear blocks** to remove the terrain mask. These controls keep your drawn walls. **Cancel** discards your changes in this window.
- Click **Apply**, then **Calculate best route**. Both save options keep your terrain edits. Scouting leaves them in place.

All three modes check charge centers and connecting lines, including steps that only connect two targets. A blast circle can overlap blocked terrain. If a saved route crosses a blocked area, the planner keeps your map and asks you to recalculate. The outline is an estimate, so check the preview in game.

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

| Mode | When to use it | How the planner chooses a route |
| --- | --- | --- |
| **Chest only** | Quick currency runs. A Tab map is enough. | Each regular currency chest scores 1 point. A shiny chest scores 3.5 by default. Only these chests count, including on ties. |
| **Mid juiced propagation** | You want to keep valuable remnant rewards while spreading strong runes. | Compares the value of one reward stack per remnant plus the estimated value of the rune bonuses that reach later packs. |
| **Max juiced propagation** | Your build can handle large packs with several inherited bonuses. | Prioritizes spreading distinct high-tier runes, especially to remnants with seven or more runes. On ties it favors large remnants with their own Opulent, then estimated pack value. |

Chest only is the default. Change the shiny weight to 3, 3.5 or 4 in **Profit & prices**. Mint rings show hits, orange rings show misses and stars mark shiny chests. Check the chest counts under the map. Use **Map menu → Rescan currency** to check a screenshot again.

Chest routes can still hit remnants. Double-click any marker, select **Avoid** and recalculate to keep it outside every blast.

When you open an older map or saved preference, chest and Low strategies open as Chest only. Runic rewards and price-based strategies open as Mid. High, Juiced remnants, Most remnants and Normal map open as Max. Recalculate to compare the new routes.

## Scout for Mid and Max

1. Choose Mid or Max. While recording, press **F9** or click **Start scouting**. The planner finishes the current view and locks the map. To review or edit the map first, click **Stop recording**. For a stopped, pasted or imported map, click **Scout remnants** when ready. Your screenshot, zoom, marker positions and remnant numbers stay fixed as you move in game.
2. Stand by a remnant with the Tab map open. Keep the orange player X visible, especially if you pan the map. Move the cursor off the rune bar and press **F7**. Open the English reward list and press **F7** again. If the bar and list are both visible, one press can read both.
3. Check the **Markers** tab. A gold question mark means the border still needs checking. A green check means the marker is accounted for. The symbols work with **Labels** off. **Find next** highlights an unchecked remnant without moving the map. Press **F9** to calculate, or click **Stop scouting** to keep your readings and edit the map. **Estimate route** gives a partial route if you haven't checked any gold slots.
4. Double-click a remnant to correct up to two gold slots, counting from the left. You can also enter a priority rune by name, set **Rune count** or select **Confirmed no gold borders**. **Use scan** restores the detected slots. Right-click and choose **Add runic monster** for a separate flag. Count each pack once.

The status line shows the scan number, the matched remnant and the slots or rewards read. Empty gold slots may need the reward list before the checked count changes. If the player X is hidden, the planner assumes the map is centered. Recenter the Tab map and try again if a scan misses.

### Choose the reward in game

Count down from the top of **Runeshape Combinations**. For **R3  1st · Transcendent Alloy**, take the first reward at R3. A recipe that wraps onto two lines still counts as one row. **Markers** previews each remnant on its own. Calculate the route to see the final picks, which can change when a different reward passes a useful rune to later packs. Select a row for the rune details.

An older save may show **2nd?**. The planner only knows the order of the rewards it recognized in that scan. Check the name in game or press **F7** on the full list again to confirm the row.

### Select a reward manually

Right-click a remnant on the map or in **Markers** and choose **Select manually**. This works while scouting. You can also right-click a charge in **Route** and choose the remnant it covers.

Pick a scanned reward or search the catalog by item or rune. If the scan missed a reward, you can enter its game row and correct the gold slots. Count slots from the left. Click **Use reward**. A check mark beside the reward in **Markers** means you chose it manually. The planner keeps the other offers and updates the current route's value without moving charges.

Your pick survives rescans and saved maps. Choose **Select manually → Use automatic** to let the planner compare offers again. After a reroll, use **Edit → Clear after reroll** and rescan.

### Import saved captures

To scout from saved captures, choose **Map menu → Scout from screenshots / clip**. Keep the same in-game map zoom and include at least three shared icons. The planner leaves uncertain readings unassigned. If a remnant is missing, finish scouting, right-click to add it and scout again. Use **Add screenshots / clip** to extend the map or **Record new map** to start over.

If you skip some borders, the result is a partial estimate. A checked border alone doesn't confirm a market price.

The [guide's route example](https://www.youtube.com/watch?v=xzfxFLZ2pCQ&t=561s) puts Opulent early, then Power, Death and Bond. Time, Oath and Rebirth come next. Save big remnants for the end so they benefit from the earlier runes. [Only gold-bordered slots transfer a rune](https://poe.gnejs.app/poe2/expedition/runes). A gold icon alone doesn't qualify.

Select a route step to see the chosen reward and inherited bonuses. **★ Power → 4** means four later packs benefit from Power. Packs in the same blast share the earlier bonuses. They can't pass new bonuses to each other. A duplicate rune adds nothing, even when the receiving pack already has that rune of its own.

**Keep** marks a Divine Orb or a stack quoted at one Divine Orb or more. At that remnant the planner considers only qualifying offers. It can still skip the remnant if another path scores higher. Stock up on Liquid Verisium for weak early rolls of five runes or fewer. Check the stack price first. After a reroll in game, use **Clear after reroll** on the marker and capture both views again.

## How the planner estimates profit

Both propagation modes show **quoted stacks + estimated loot − cost per run** in Exalted Orbs. A **~** marks an estimate. A manual total replaces that marker's reward and outgoing bonuses. Chests along the way break ties between otherwise equal pack routes. The planner deducts the run cost once.

Each remnant or separate runic flag counts as one pack. The planner can't tell how many rares will spawn. Its weights are estimates for comparing routes. Opulent counts twice as much as Power, Death or Bond. Time, Oath and Rebirth count half as much. Other runes get no transfer credit. A remnant with seven or more runes gets double credit for each bonus it inherits. Max also favors an eight-rune or larger remnant with its own Opulent when propagation ties.

Adjust the starting estimates and league under **Profit & prices**.

| Source | Starting estimate |
| --- | ---: |
| Regular currency or mystery chest | 0.5 ex |
| Shiny currency chest | 3 ex |
| Remnant with no priced offers | 1 ex |
| Mid, Power per later pack | 0.1 ex |
| Max, monster loot per remnant | 3 ex |
| Max, Power per later pack | 1 ex |
| Runic monster flag or entry cost | 0 ex |

The planner compares a limited set of promising routes within your charge budget. It checks nearby placements for extra loot and compares your current route at the same prices. It can't guarantee the best possible path, predict drops or detect every wall.

## Capture and privacy

**Record new map** starts a fresh survey. With the game in front, tap **F7** per view. In Chest only, **F9** calculates the route. In Mid and Max, **F9** starts scouting and the next **F9** calculates. **Esc** in the planner stops recording or scouting and keeps your progress. Auto capture is off by default and intended for authorized testing. The app reads screen pixels and sends no game inputs.

Screenshots and OCR stay on your computer. Update checks fetch public files from GitHub without uploading maps, settings or results. **Save map with screenshot** includes those pixels in the saved file. **Save map data only** omits them. Both save the route settings and marker values.

By default, both propagation modes check [poe.ninja](https://poe.ninja/) when you calculate a route with reward offers. The request includes the league and item category. The planner reuses quotes for an hour. If a refresh fails, it can use saved quotes for up to 24 hours. Turn off automatic checks in **Profit & prices** to use cached quotes and estimates offline.

## Development

[Build and test the installer](packaging/BUILD.md). Recipe reference data comes from [PoE2DB](https://poe2db.tw/us/Runeshape_Combinations). This independent tool is unaffiliated with Grinding Gear Games.
