# Expedition Planner for Path of Exile 2

Plan a chain of explosives on a map made from your own screenshots. The planner finds remnants and currency chests, reads visible English rewards and draws numbered placements. You place the charges in the game.

## Install on Windows

1. Download **Expedition-Planner-Setup-1.0.0.exe** from [Releases](https://github.com/Baluditor/poe2-expedition-planner/releases/latest) or get that one file from the person sharing it.
2. Double-click the file. The planner opens when setup finishes.

Use the desktop or Start menu shortcut next time. Setup includes Python, English OCR and video support. It installs for your account on 64-bit Windows 10 or 11. You can uninstall it from Windows Settings under **Apps**. Close the app before running setup again.

This build is unsigned. Windows may show an unknown-publisher warning. Verify the file with the person who sent it if you are unsure where it came from.

## Plan your first route

Click **Try a 13-remnant route** to practice without opening the game.

1. For a real run, start with **Map menu → New blank map**. In the game, open the centered Tab map near the detonator.
2. Capture a screenshot with **Win+Shift+S** and paste it into the planner with **Ctrl+V**. Paste overlapping views at the same map zoom before calculating. Include at least three matching icons in each pair. You can also import screenshots or a video with **Add screenshots / clip**.
3. Check the gold start marker and charge count. Right-click the correct spot if a marker is missing. **Reach** and **Radius** are estimates. Use **Measure** to match them to the placement preview in your game.
4. Choose **Most remnants** or **Most currency**, then **Calculate best route**. Follow the arrows from **START**. Check the blast circles and terrain in the game before placing charges.

Press **F11** for a larger map. Click a number to inspect a step. Drag a charge to move it. **Ctrl+Z** undoes a move. Choose **Map menu → Export placements on screenshot** for one PNG.

## Read the results

- The currency row shows covered chests out of all the chests found. Mint rings show hits, orange rings show misses and stars mark rare chests. A small **c** marks a regular chest under a charge number.
- **Most remnants** prioritizes remnant count, then score. **Most currency** prioritizes total chests and favors rare chests on ties. The planner counts each marker once.
- **Remnant value** uses reward estimates and prices. **Priced items only** ignores unpriced rewards unless you give them a fixed score. The **ex** total covers priced picks. Chest scores of 2 and 18 points are estimates.
- Stand near a remnant to show its runes. Capture its English reward list to compare offers. Double-click a marker to review or correct it. **Map menu → Rescan currency** checks a saved screenshot again.

The search compares possible placements within your charge budget. It cannot predict exact loot or whether a wall will block a placement.

## Capture and privacy

**Record new map** starts a fresh survey. With the game in front, tap **F7** per view and **F9** to calculate. Auto capture is off by default and intended for authorized testing. The app reads screen pixels and sends no game inputs.

Screenshots and OCR stay on your computer. **Save map with screenshot** includes those pixels in the saved file. **Save map data only** omits them. An optional price refresh contacts [poe.ninja](https://poe.ninja/) with the chosen league and item categories.

## Development

[Build and test the installer](packaging/BUILD.md). Recipe reference data comes from [PoE2DB](https://poe2db.tw/us/Runeshape_Combinations). This independent tool is unaffiliated with Grinding Gear Games.
