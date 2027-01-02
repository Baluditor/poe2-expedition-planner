import json
import math
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2 as cv
import numpy as np

from expedition.overlay import F6, F7, F9, HOME, SHIFT, GameOverlay, match_view, pin_view, render_overlay
from expedition.planner import (CHESTS, HIGH, MID, MODES, Marker, Profit, Settings, _extra_currency, _fit_extra_loot,
                                currency_counts, evaluate_placements, pick, plan, scout_status)
from expedition.preferences import Preferences
from expedition.render import (View, currency_text, export_screenshot, fit, map_image, names, rune_note,
                               reward_row, reward_text, step_text, step_value, strategy_text)
from expedition.rewards import RECIPES, ROOT, Reward, exchange_prices, market_prices, read_reward
from expedition.scout import Survey, analyze_frame, nearest, translation
from expedition.terrain import Terrain, wall_at, wall_stroke
from expedition.vision import (FEATURES, Bar, Icon, _glyph, charge_count, minimap_icons, ocr_rows, parchment,
                               player_crosses, rune_bars)


def example_frame(survey):
    """Make a test image from the recognition templates without storing player screenshots."""
    image = np.full((1014, 1253, 3), (51, 61, 76), np.uint8)
    colors = {"Remnant": (.48, .79, 1), "X": (.91, .94, 1),
              "Chest": (1, .83, .4), "Gold": (1, .83, .28),
              "Mystery": (1.2, 1, .65), "Start": (.98, 1, .95)}
    for icon in survey.landmarks():
        x, y = round(icon.x), round(icon.y)
        shape = FEATURES["map:" + icon.kind][:, :, None]
        image[y-9:y+9, x-9:x+9] = np.clip(shape*colors[icon.kind], 0, 255)
    return image


class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.survey = Survey([Marker((180, 100), "Chest"), Marker((180, 180), "Gold"),
                              Marker((260, 145), "Chest")], (100, 100))
        self.route = evaluate_placements(self.survey.start, self.survey.markers,
                                         Settings(3, 100, 20, CHESTS), {},
                                         [(180, 100), (180, 180), (260, 145)])

    def test_screen_coordinates_and_native_crops(self):
        known = self.survey.landmarks()
        visible = [replace(i, x=i.x+328, y=i.y-93) for i in known]
        self.assertEqual(match_view(known, visible, .75), View(.75, 246, -69.75))
        crop = [replace(i, x=i.x*.75, y=i.y*.75) for i in known]
        self.assertEqual(match_view(crop, visible, .75), View(1, 246, -69.75))
        pin = pin_view(self.survey.start, (870, 512), 1080)
        self.assertEqual(pin.screen(self.survey.start), (870, 512))
        self.assertEqual(pin.screen(self.route.centers[0]), (930, 512))

    def test_insufficient_or_ambiguous_matches_keep_the_overview(self):
        known = self.survey.landmarks()
        self.assertIsNone(match_view(known, known[:2], 1))
        self.assertIsNone(match_view(known, known + [replace(i, x=i.x+500) for i in known], 1))
        self.assertIsNone(match_view(known, known[:2]*2, 1))
        self.assertEqual(match_view(known, known[:3], 1), View(1, 0, 0))

    def test_overview_and_transparent_map(self):
        for size in ((640, 480), (1920, 1080), (3440, 1440)):
            card, x, y = render_overlay(size, self.survey, self.route, 20)
            self.assertLess(x+card.width, size[0])
            self.assertLess(y+card.height, size[1])
        layer, x, y = render_overlay((1280, 720), self.survey, self.route, 20,
                                     view=View(1, 300, 240), focus=0)
        self.assertEqual((x, y), (0, 0))
        self.assertEqual(layer.size, (1280, 720))
        self.assertEqual(layer.getpixel((0, 0))[3], 0)
        self.assertEqual(layer.getpixel((480, 340))[3], 255)
        self.assertEqual(layer.getpixel((480, 320))[3], 255)
        self.assertEqual(layer.getpixel((560, 385))[3], 0)
        no_rings, _, _ = render_overlay((1280, 720), self.survey, self.route, 0,
                                         view=View(1, 300, 240), focus=0)
        self.assertEqual(no_rings.getpixel((480, 320))[3], 0)

    @unittest.skipUnless(sys.platform == "win32", "Windows overlay")
    def test_one_capture_per_press_and_no_stale_placements(self):
        from expedition.windows import ClientRect
        client = ClientRect(10, -1920, 75, 1280, 720)
        guide = GameOverlay()
        guide.window = Mock()
        guide.capture = Mock()
        guide.capture.foreground.return_value = client
        guide.set_route(self.route)

        def tick(*keys):
            guide.capture.held.side_effect = lambda key: key in keys
            guide.poll(self.survey, 20, True)

        def finish_match():
            for _ in range(100):
                tick(F7)
                if guide.pending is None:
                    return
                time.sleep(.005)
            self.fail("Alignment did not finish")

        tick(F7)
        guide.capture.snapshot.assert_not_called()
        tick(F6)
        tick(F6)
        guide.window.show.assert_called_once()
        guide.capture.snapshot.assert_not_called()
        tick(F9)
        self.assertEqual(guide.focus, 0)
        tick()
        tick(F9)
        self.assertEqual(guide.focus, 1)
        tick()
        tick(SHIFT, F9)
        self.assertEqual(guide.focus, 0)
        tick(HOME)
        self.assertIsNone(guide.focus)
        view = View(.5, 400, 200)
        with patch("expedition.overlay.align_frame", return_value=view):
            tick(F7)
            guide.window.hide.assert_called()
            finish_match()
            tick(F7)
        self.assertEqual(guide.view, view)
        self.assertEqual(guide.window.show.call_args.args[:2], (-1920, 75))
        guide.capture.snapshot.assert_called_once_with(client)
        tick()
        guide.capture.snapshot.return_value = None
        tick(F7)
        finish_match()
        self.assertIsNone(guide.view)
        self.assertTrue(guide.notice)
        self.assertLess(guide.window.show.call_args.args[2].width, client.width)
        tick()
        guide.cursor = Mock(return_value=(320, 400))
        tick(SHIFT, F7)
        self.assertEqual(guide.view.screen(self.survey.start), (320, 400))
        self.assertEqual(guide.capture.snapshot.call_count, 2)
        guide.capture.foreground.return_value = None
        tick()
        self.assertIsNone(guide.view)
        self.assertIsNone(guide.drawn)
        guide.capture.foreground.return_value = client
        tick()
        tick(F7)
        guide.set_route(None)
        tick()
        self.assertFalse(guide.enabled)
        self.assertFalse(guide.requested)
        self.assertEqual(guide.capture.snapshot.call_count, 2)

    @unittest.skipUnless(sys.platform == "win32", "Windows overlay")
    def test_capture_discards_a_focus_change(self):
        from expedition import capture
        client = capture.ClientRect(1, 20, 50, 900, 600)
        with patch.object(capture.mss, "mss") as factory, patch.object(capture, "foreground") as front:
            grab = factory.return_value.__enter__.return_value.grab
            front.return_value = None
            self.assertIsNone(capture.snapshot(client))
            grab.assert_not_called()
            front.side_effect = [client, None]
            self.assertIsNone(capture.snapshot(client))
            grab.assert_called_once_with(client.capture_region())


class RoutingTests(unittest.TestCase):
    def check_route(self, start, markers, settings, result):
        self.assertLessEqual(len(result.steps), settings.count)
        seen = set()
        previous = start
        for step in result.steps:
            self.assertLessEqual(math.dist(previous, step.pos), settings.reach + 1e-6)
            covered = {i for i, marker in enumerate(markers)
                       if math.dist(marker.pos, step.pos) <= settings.radius + 1e-7}
            self.assertEqual(covered - seen, set(step.hits))
            self.assertFalse(any(markers[i].avoid for i in covered))
            seen.update(covered)
            previous = step.pos
        self.assertEqual(seen, set(result.choices))
        self.assertEqual(result.remnants, sum(markers[i].kind == "Remnant" for i in seen))
        self.assertAlmostEqual(result.score, sum(p.points for p in result.choices.values()))

    def test_barren_atoll(self):
        s, settings = Survey.load(ROOT / "barren_atoll.json")
        self.assertEqual(len(names(s.markers)), 7)
        self.assertEqual(settings.mode, MID)
        result = plan(s.start, s.markers, settings, {"chillingflux": 18})
        self.check_route(s.start, s.markers, settings, result)
        self.assertEqual((len(result.steps), result.remnants), (15, 6))
        self.assertEqual(result.priced_total, 18)
        self.assertGreater(result.net_profit, result.priced_total)

    def test_screenshot_route_priorities(self):
        s, settings = Survey.load(ROOT / "example.json")
        for mode in (MID, HIGH):
            st = replace(settings, mode=mode)
            route = plan(s.start, s.markers, st, {})
            self.check_route(s.start, s.markers, st, route)
            self.assertEqual(currency_counts(s.markers, route)["Gold"], (2, 2))
            self.assertEqual(route.remnants, 13)
            rounded = [tuple(round(x) for x in center) for center in route.centers]
            replay = evaluate_placements(s.start, s.markers, st, {}, rounded)
            self.assertEqual(replay.choices, route.choices)

    def test_mid_prioritizes_packs_over_incidental_chests(self):
        markers = [Marker((9, 0), frames=("Rebirth",)), Marker((19, 0), "Flag"),
                   Marker((-9, 0), "Gold", value_ex=100)]
        st = Settings(2, 10, 1, MID)
        result = plan((0, 0), markers, st, {})
        self.assertEqual(set(result.choices), {0, 1})
        self.assertEqual(result.choices[1].inherited, ("Rebirth",))
        self.assertGreater(result.choices[0].bonus, 0)
        self.assertEqual(set(plan((0, 0), markers, replace(st, mode=CHESTS), {}).choices), {2})

    def test_link_can_reach_an_extra_chest_without_changing_remnants(self):
        markers = [Marker((16, 0)), Marker((8, 5), "Chest")]
        settings = Settings(2, 10, 2, HIGH)
        orig = evaluate_placements((0, 0), markers, settings, {}, [(8, 0), (16, 0)])
        route = _extra_currency((0, 0), markers, settings, {}, orig)
        self.check_route((0, 0), markers, settings, route)
        self.assertEqual([s.hits for s in route.steps], [(1,), (0,)])
        markers.append(Marker((8, 5), "X", avoid=True))
        self.assertEqual(_extra_currency((0, 0), markers, settings, {}, orig), orig)

    def test_repeated_hits_count_one_chest_once(self):
        markers = [Marker((9, 0), "Gold"), Marker((20, 0), "Chest"), Marker((9, 1))]
        route = evaluate_placements((0, 0), markers, Settings(2, 10, 3, CHESTS), {}, [(8, 0), (10, 0)])
        self.assertEqual(route.incidental_remnants, 1)
        self.assertEqual(set(route.choices), {0})
        self.assertEqual(route.score, 3.5)
        self.assertEqual(currency_counts(markers, route), {"Chest": (0, 1), "Gold": (1, 1)})
        self.assertIn("1/1 shiny", currency_text(markers, route))

    def test_exact_limit_links_and_exclusions(self):
        markers = [Marker((33, 0)), Marker((33.1, 0)), Marker((20, 0), "Chest")]
        settings = Settings(3, 10, 3, MID)
        result = plan((0, 0), markers, settings, {})
        self.check_route((0, 0), markers, settings, result)
        self.assertEqual([s.hits for s in result.steps], [(), (2,), (0,)])
        markers[2].avoid = True
        self.assertEqual(plan((0, 0), markers, settings, {}).steps, ())

    def test_shared_circle_and_overlapping_exclusion(self):
        markers = [Marker((9, -4)), Marker((9, 4))]
        settings = Settings(1, 10, 4, MID)
        result = plan((0, 0), markers, settings, {})
        self.check_route((0, 0), markers, settings, result)
        self.assertEqual(result.remnants, 2)
        markers.append(Marker((9, 0), avoid=True))
        result = plan((0, 0), markers, settings, {})
        self.check_route((0, 0), markers, settings, result)
        self.assertEqual(result.remnants, 1)

    def test_order_changes_carry_bonus(self):
        early = Marker((10, 0), slots=("Power", "Moon"), crown=0)
        late = Marker((0, 10))
        result = plan((0, 0), [late, early], Settings(2, 15, 1, HIGH), {})
        self.assertEqual(result.steps[0].hits, (1,))
        self.assertEqual(result.choices[1].points, 5)
        late.pos = (10, 1)
        result = plan((0, 0), [late, early], Settings(1, 15, 2, HIGH), {})
        self.assertEqual(result.choices[1].points, 4)

    def test_empty_and_unreachable(self):
        for markers in ([], [Marker((16, 0))], [Marker((9, 0), avoid=True)]):
            settings = Settings(1, 10, 5, MID)
            self.assertEqual(plan((0, 0), markers, settings, {}).steps, ())


class GuideTests(unittest.TestCase):
    def test_only_three_strategies_and_legacy_migration(self):
        self.assertEqual(MODES, ("Chest only", "Mid juiced propagation", "Max juiced propagation"))
        self.assertEqual(Settings().mode, CHESTS)
        for group, names_ in (
            (CHESTS, ("Most currency", "Low · Chests", "Currency chests only", "Easy chests")),
            (MID, ("Max profit", "Mid · Runic rewards", "Remnant value", "Priced items only")),
            (HIGH, ("Normal map", "Most remnants", "Juiced remnants", "High · Rare monsters")),
        ):
            for old in names_:
                self.assertEqual(Settings(mode=old).mode, group)
        with self.assertRaises(ValueError):
            Settings(mode="other")

    def test_opulent_before_s_before_a(self):
        markers = [Marker((0, 8), slots=("Oath",), crown=0),
                   Marker((8, 0), slots=("Opulent",), crown=0),
                   Marker((-8, 0), slots=("Power",), crown=0)]
        for mode in (MID, HIGH):
            result = plan((0, 0), markers, Settings(3, 18, 1, mode), {})
            self.assertEqual([step.hits for step in result.steps], [(1,), (2,), (0,)])
            self.assertEqual(result.choices[0].inherited, ("Opulent", "Power"))

    def test_tier_weights_and_gold_frame_required(self):
        for name, weight in (("Opulent", 2), ("Power", 1), ("Death", 1), ("Bond", 1),
                             ("Time", .5), ("Oath", .5), ("Rebirth", .5), ("Soul", 0), ("Cold", 0)):
            m = Marker((10, 0), slots=(name,))
            self.assertEqual(pick(m, {}, HIGH, 1).bonus, 0)
            m.crown = 0
            self.assertEqual(pick(m, {}, HIGH, 1).bonus, weight)
            self.assertEqual(pick(m, {}, MID, 1, Profit(carry=1)).bonus, weight)
            self.assertEqual(pick(m, {}, CHESTS, 1).points, 0)
            m.value_ex = 2
            self.assertEqual(pick(m, {}, HIGH, 10).points, 2)

    def test_two_transfers_and_no_same_blast_bonus(self):
        markers = [Marker((9, 0), slots=("Power","Opulent"), crown=0, second_crown=1),
                   Marker((10, 0)), Marker((18, 0)), Marker((27, 0))]
        route = evaluate_placements((0, 0), markers, Settings(3,10,2,HIGH), {}, [(9,0),(18,0),(27,0)])
        self.assertEqual(route.choices[0].carry, "Power + Opulent")
        self.assertEqual(route.choices[0].later, 2)
        self.assertEqual(route.choices[0].bonus, 6)
        self.assertFalse(route.choices[1].inherited)
        self.assertAlmostEqual(route.net_profit, sum(p.points for p in route.choices.values()))

    def test_duplicate_changes_reward_choice(self):
        offers = (Reward("A", 1, ("Power",)), Reward("B", 1, ("Time",)))
        markers = [Marker((9, 0), slots=("Power",), crown=0), Marker((18, 0), crown=0, offers=offers),
                   Marker((27, 0)), Marker((36, 0))]
        settings = Settings(4, 10, 1, HIGH)
        prices = {"a": 25, "b": 4}
        route = plan((0,0), markers, settings, prices)
        self.assertEqual(route.choices[1].offer, offers[1])
        self.assertEqual(route.choices[1].bonus, 1)
        self.assertEqual(route.choices[1].inherited, ("Power",))
        self.assertEqual(route.choices[1].forgone_quote, 21)
        balanced = replace(settings, mode=MID, profit=Profit(carry=1))
        route = plan((0,0), markers, balanced, prices)
        self.assertEqual(route.choices[1].offer, offers[0])
        self.assertEqual(route.choices[1].bonus, 0)
        self.assertEqual(route.choices[1].repeats, ("Power",))
        self.assertFalse(route.choices[1].inherited)
        self.assertEqual(route.choices[0].later, 2)
        self.assertEqual(route.priced_total, 25)

    def test_save_big_remnant_for_later(self):
        for mode in (MID, HIGH):
            markers = [Marker((0, 8), slots=("Fire",)*7), Marker((8, 0), frames=("Opulent",)),
                       Marker((-8, 0), frames=("Power",))]
            st = Settings(3, 18, 1, mode, Profit(carry=1))
            result = plan((0, 0), markers, st, {})
            self.assertEqual([s.hits for s in result.steps], [(1,), (2,), (0,)])
            self.assertEqual(result.choices[1].bonus, 6)
            self.assertEqual(result.choices[2].bonus, 2)
            self.assertIn("Keep", rune_note(markers[0], result.choices[0], mode))
            self.assertIn("7 runes", step_text(result.steps[-1], Survey(markers), result, names(markers)))

    def test_late_opulent_and_price_protection(self):
        choices = (Reward("Cheap", 1, ("Opulent",)+("Fire",)*7), Reward("Stack", 3, ("Fire",)*7))
        markers = [Marker((8, 0), offers=choices)]
        st = Settings(1, 10, 1, HIGH)
        prices = {"cheap": 1, "stack": 5, "divineorb": 16}
        route = plan((0, 0), markers, st, prices)
        self.assertEqual(route.choices[0].offer, choices[0])
        prices["divineorb"] = 15
        for mode in (HIGH, MID):
            result = plan((0, 0), markers, replace(st, mode=mode), prices)
            self.assertEqual(result.choices[0].offer, choices[1])
            self.assertIn("Divine", rune_note(markers[0], result.choices[0], mode))
        markers[0].offers = choices[:1] + (Reward("Divine Orb"),)
        self.assertTrue(plan((0, 0), markers, st, {}).choices[0].keep)

    def test_scout_progress_and_manual_rune_count(self):
        markers = [Marker((4, 0)), Marker((8, 0), slots=("Fire",""), crown=1),
                   Marker((12, 0), frames=(), slot_count=8), Marker((16, 0), avoid=True),
                   Marker((20, 0), "Flag"), Marker((24, 0), value_ex=20)]
        self.assertEqual(scout_status(markers), (4, [0, 1]))
        markers[1].offers = (Reward("A", 1, ("Fire","Rebirth")),)
        markers[0].frames = ("Time",)
        self.assertEqual(scout_status(markers), (4, []))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"map.json"
            Survey(markers, (0, 0)).save(path, Settings(mode=MID))
            survey, _ = Survey.load(path)
            self.assertEqual(survey.markers, markers)
            self.assertEqual(survey.markers[2].size(), 8)
            data = json.loads(path.read_text())
            data["markers"][2]["slot_count"] = 999
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                Survey.load(path)

    def test_reroll_tip_requires_weak_small_early_stone(self):
        markers = [Marker((8, 0), crown=0, offers=(Reward("W", 1, ("Fire",)*5),)), Marker((18,0))]
        st = Settings(2, 10, 1, HIGH)
        route = plan((0, 0), markers, st, {"w": 1})
        self.assertIn("reroll", rune_note(markers[0], route.choices[0], HIGH))
        markers[0].slot_count = 7
        route = plan((0, 0), markers, st, {"w": 1})
        self.assertNotIn("reroll", rune_note(markers[0], route.choices[0], HIGH))

    def test_gold_frames_are_separate_from_glyph_color(self):
        frame = np.zeros((180, 400, 3), np.uint8)
        # A dim gold crest even on an empty socket indicates a propagating slot.
        for x in (94, 246):
            frame[56:65, x-10:x+10] = (85, 109, 128)
        frame[78:102, 158:182] = (105, 175, 235)
        with patch("expedition.vision.peaks", return_value=[(324, 90, 1)]), \
                patch("expedition.vision._glyph", side_effect=["", "Opulent", "Time"]):
            bar, = rune_bars(frame)
        self.assertEqual((bar.crown, bar.second_crown), (0, 2))
        self.assertEqual(bar.slots, ("Time", "Opulent", ""))

    def test_overrides_round_trip_and_old_preferences(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            (path/"profit.json").write_text(json.dumps({"league":"Old", "auto_prices":False,
                                                        "profit":{"regular": 8, "carry": 2}}))
            prefs = Preferences.load(path)
            self.assertEqual((prefs.profit.regular, prefs.profit.carry, prefs.mode), (8, 2, CHESTS))
            prefs = replace(prefs, mode=HIGH)
            prefs.save(path)
            self.assertEqual(Preferences.load(path), prefs)
            survey = Survey([Marker((10,0), crown=0, second_crown=1, frames=("Power","3"),
                                    slots=("Fire","Moon","Soul"))], start=(0,0))
            survey.save(path/"map.json", Settings(mode=HIGH))
            saved, st = Survey.load(path/"map.json")
            self.assertEqual(st.mode, HIGH)
            self.assertEqual(saved.markers[0].transfers(), ("Power",))
            self.assertEqual(saved.markers[0].second_crown, 1)


class StrategyTests(unittest.TestCase):
    def test_high_keeps_different_orders_until_the_next_pack(self):
        markers = [Marker((8, 0), crown=0, offers=(Reward("A", 1, ("Fire",)), Reward("B", 3, ("Power",)))),
                   Marker((0, 8), crown=0, offers=(Reward("C", 3, ("Time",)), Reward("D", 2, ("Power",)))),
                   Marker((0, -8), "Flag")]
        prices = {"a": 14, "b": 2, "c": 5, "d": 6}
        route = plan((0, 0), markers, Settings(3, 18, 1, HIGH), prices)
        self.assertEqual([s.hits for s in route.steps], [(0,), (1,), (2,)])
        self.assertEqual(route.choices[2].inherited, ("Power", "Time"))
        self.assertAlmostEqual(route.profit_rank[0], 2.5)

    def test_three_routes_from_one_detonator(self):
        markers = [Marker((9, 0), crown=0, offers=(Reward("A", 1, ("Power",)), Reward("B", 1, ("Fire",)))),
                   Marker((19, 0), "Flag"), Marker((-9, 0), "Gold"), Marker((-19, 0), "Chest"),
                   Marker((0, 9), offers=(Reward("C", 3), Reward("B"))), Marker((0, 19), "Mystery")]
        prices = {"a": 1, "b": 15, "c": 10}
        for mode, target, gross in [(HIGH, {0, 1}, 5), (MID, {4, 5}, 30.5), (CHESTS, {2, 3}, 4.5)]:
            with self.subTest(mode=mode):
                settings = Settings(2, 10, 1, mode, Profit(cost=2))
                route = plan((0, 0), markers, settings, prices)
                self.assertEqual(set(route.choices), target)
                self.assertEqual(route.score, gross)
                self.assertEqual(route, evaluate_placements((0, 0), markers, settings, prices, route.centers))
                if mode != CHESTS:
                    self.assertEqual(route.net_profit, gross - 2)
                    self.assertEqual(route.priced_total + route.estimated_loot, gross)
                if mode == HIGH:
                    self.assertEqual(route.choices[0].offer.name, "A")
                    self.assertEqual(route.choices[1].inherited, ("Power",))
                    self.assertIn("14.00 ex more", rune_note(markers[0], route.choices[0], HIGH))
                if mode == MID:
                    self.assertEqual(route.choices[4].offer, Reward("C", 3))

    def test_pack_timing_repeats_and_exclusions(self):
        markers = [Marker((9, 0), frames=("Power",)), Marker((9, 1), "Flag"),
                   Marker((18, 0), "Flag"), Marker((19, 1), frames=("Power",)),
                   Marker((27, 0), "Flag"), Marker((27, 1), "Gold")]
        settings = Settings(4, 10, 2, HIGH)
        route = evaluate_placements((0, 0), markers, settings, {}, [(9, 0), (18, 0), (18, 0), (27, 0)])
        self.assertEqual((route.choices[0].later, route.choices[0].bonus), (2, 2))
        self.assertEqual(route.choices[3].repeats, ("Power",))
        self.assertEqual([route.choices[i].inherited for i in range(6)],
                         [(), (), ("Power",), (), ("Power",), ()])
        self.assertEqual(route.profit_rank[0], 2)
        self.assertIn("2 packs", strategy_text(route, HIGH))
        self.assertIn("2 later packs", rune_note(markers[0], route.choices[0], HIGH))
        markers[4].avoid = True
        route = plan((0, 0), markers, settings, {})
        self.assertNotIn(4, route.choices)
        # A separate blast for the nearby flag lets it inherit Power, too.
        self.assertEqual(route.steps[0].hits, (0,))
        self.assertEqual(route.choices[1].inherited, ("Power",))
        self.assertFalse(route.choices[3].inherited)
        self.assertEqual(route.profit_rank[0], 2)

    def test_mid_uses_stack_values_and_one_fallback_per_unpriced_stone(self):
        offers = (Reward("A", 2, ("Power",)), Reward("B", 3, ("Fire",)))
        markers = [Marker((9, 0), offers=offers, crown=0), Marker((19, 0), offers=(Reward("Z"), Reward("Y"))),
                   Marker((-9, 0), "Gold", value_ex=500)]
        settings = Settings(2, 10, 1, MID, Profit(unread=2, juiced_carry=100))
        prices = {"a": 5, "b": 4}
        route = plan((0, 0), markers, settings, prices)
        self.assertEqual((route.choices[0].offer, route.choices[0].carry), (offers[1], ""))
        self.assertEqual((route.priced_total, route.estimated_loot, route.net_profit), (12, 2, 14))
        other = evaluate_placements((0, 0), markers, settings, prices, [(-9, 0)])
        self.assertGreater(other.net_profit, route.net_profit)
        self.assertLess(other.profit_rank, route.profit_rank)

    def test_high_selects_a_real_offer_without_prices(self):
        offers = (Reward("A", 1, ("Fire",)), Reward("B", 2, ("Rebirth",)))
        markers = [Marker((9, 0), slots=("Power",), crown=0, offers=offers), Marker((19, 0), "Flag")]
        route = plan((0, 0), markers, Settings(2, 10, 1, HIGH), {})
        self.assertEqual(route.choices[0].offer, offers[1])
        self.assertEqual(route.choices[1].inherited, ("Rebirth",))
        self.assertEqual(route.choices[0].forgone_quote, 0)
        self.assertAlmostEqual(route.net_profit, 4.5)

    def test_adjustment_prefers_a_pack_in_both_propagation_modes(self):
        markers = [Marker((9, 0), "X"), Marker((9, 3), "Chest"), Marker((9, -3), value_ex=100)]
        for mode in (HIGH, MID):
            settings = Settings(1, 10, 2, mode)
            route = evaluate_placements((0, 0), markers, settings, {}, [(9, 0)])
            for refine in (_extra_currency, _fit_extra_loot):
                self.assertEqual(set(refine((0, 0), markers, settings, {}, route).choices), {0, 2})

    def test_saved_strategy_names_and_values(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            for saved, mode in (("Easy chests", CHESTS), ("Juiced remnants", HIGH), ("Max profit", MID),
                                ("Mid · Runic rewards", MID), ("High · Rare monsters", HIGH), (MID, MID)):
                prefs = Preferences("Test", False, Profit(rare=9), mode)
                prefs.save(path)
                survey = Survey([Marker((9, 0), "Chest")], start=(0, 0))
                survey.save(path/"map.json", Settings(mode=mode, profit=prefs.profit))
                for name in ("map.json", "profit.json"):
                    f = path/name
                    data = json.loads(f.read_text("utf-8"))
                    data.get("settings", data)["mode"] = saved
                    f.write_text(json.dumps(data), encoding="utf-8")
                self.assertEqual(Preferences.load(path), prefs)
                self.assertEqual(Survey.load(path/"map.json")[1], Settings(mode=mode, profit=prefs.profit))


class CurrencyOnlyTests(unittest.TestCase):
    def test_default_beats_three_regular_chests_but_four_beat_one_shiny(self):
        self.assertEqual(Preferences().mode, CHESTS)
        self.assertEqual(Settings().mode, CHESTS)
        settings = Settings(1, 10, 2)
        markers = [Marker((-9, 0), "Gold", value_ex=0), Marker((9, 0), "Chest", override=10_000),
                   Marker((10, 1), "Chest"), Marker((10, -1), "Chest")]
        route = plan((0, 0), markers, settings, {})
        self.assertEqual((set(route.choices), route.score), ({0}, 3.5))
        markers.append(Marker((8, 0), "Chest"))
        route = plan((0, 0), markers, settings, {})
        self.assertEqual((set(route.choices), route.score), ({1, 2, 3, 4}, 4))

    def test_non_currency_never_scores_or_breaks_a_tie(self):
        settings = Settings(3, 10, 2, profit=Profit(rare=0, regular=0, cost=99, shiny_weight=4))
        markers = [Marker((9, 0), "Mystery", value_ex=200), Marker((9, 1), "Flag", override=999),
                   Marker((19, 0), crown=0, offers=(Reward("C", 3, ("Power",)),)),
                   Marker((19, 1), "X", value_ex=20)]
        prices = {"c": 500}
        self.assertEqual(plan((0, 0), markers, settings, prices).steps, ())
        markers.extend([Marker((9, -1), "Gold"), Marker((19, -1), "Chest")])
        route = plan((0, 0), markers, settings, prices)
        manual = evaluate_placements((0, 0), markers, settings, prices, [(9, 0), (19, 0), (19, 0)])
        self.assertEqual(route.choices, manual.choices)
        self.assertEqual((set(manual.choices), manual.score, manual.remnants), ({4, 5}, 5, 0))
        self.assertEqual([step_value(s, manual) for s in manual.steps], ["4 pts", "1 pt", ""])
        self.assertIsNone(manual.net_profit)
        self.assertEqual(manual.priced_total, 0)
        self.assertEqual(route.centers, plan((0, 0), markers[4:], settings, {}).centers)
        markers[0].avoid = True
        markers[0].pos = markers[4].pos
        self.assertNotIn(4, plan((0, 0), markers, settings, {}).choices)
        with self.assertRaisesRegex(ValueError, "excluded"):
            evaluate_placements((0, 0), markers, settings, prices, [(9, 0)])

    def test_chest_only_saved_weight_and_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            prefs = Preferences(profit=Profit(shiny_weight=3))
            prefs.save(path)
            self.assertEqual(Preferences.load(path), prefs)
            survey = Survey([Marker((9, 0), "Gold")], start=(2.25, 0))
            survey.save(path/"map.json", Settings(profit=prefs.profit))
            loaded, settings = Survey.load(path/"map.json")
            self.assertEqual(loaded.start, survey.start)
            self.assertEqual(settings.mode, CHESTS)
            self.assertEqual(plan(loaded.start, loaded.markers, settings, {}).score, 3)
            with self.assertRaises(ValueError):
                Profit(shiny_weight=0)

    def test_example_gets_all_thirteen_chests(self):
        survey, settings = Survey.load(ROOT / "example.json")
        settings = replace(settings, mode=CHESTS)
        route = plan(survey.start, survey.markers, settings, {})
        self.assertEqual(currency_counts(survey.markers, route), {"Chest": (11, 11), "Gold": (2, 2)})
        self.assertEqual(route.score, 18)
        self.assertLessEqual(len(route.steps), settings.count)
        self.assertEqual(route, evaluate_placements(survey.start, survey.markers, settings, {}, route.centers))


class ProfitTests(unittest.TestCase):
    def test_move_two_neighbors_to_gain_a_rare_chest(self):
        st = Settings(2, 10, 2, MID)
        markers = [Marker((8, 0)), Marker((18, 0)), Marker((21, 0), "Gold")]
        route = evaluate_placements((0, 0), markers, st, {}, [(7, 0), (17, 0)])
        self.assertEqual(_extra_currency((0, 0), markers, st, {}, route), route)
        improved = _fit_extra_loot((0, 0), markers, st, {}, route)
        self.assertGreater(improved.net_profit, route.net_profit)
        rounded = [(round(x), round(y)) for x, y in improved.centers]
        self.assertEqual(evaluate_placements((0, 0), markers, st, {}, rounded).choices, improved.choices)
        markers[-1].avoid = True
        self.assertEqual(_fit_extra_loot((0, 0), markers, st, {}, route), route)

    def test_mid_prefers_the_best_stack_over_more_remnants_or_points(self):
        markers = [Marker((9, 0), offers=(Reward("A", 3), Reward("B"))),
                   Marker((-9, 0), offers=(Reward("C"),), override=9000),
                   Marker((-9, 1), offers=(Reward("C"),))]
        st = Settings(1, 10, 2, MID)
        self.assertEqual(st.mode, MID)
        prices = {"a": 5, "b": 12, "c": 7}
        route = plan((0, 0), markers, st, prices)
        self.assertEqual(route.choices[0].offer, Reward("A", 3))
        self.assertEqual((route.priced_total, route.net_profit, route.remnants), (15, 15, 1))
        prices["c"] = 8
        route = plan((0, 0), markers, st, prices)
        self.assertEqual((route.net_profit, route.remnants), (16, 2))
        markers[2].avoid = True
        self.assertEqual(plan((0, 0), markers, st, prices).net_profit, 15)

    def test_chest_estimates_can_change_the_route(self):
        markers = [Marker((9, 0), "Chest"), Marker((10, 0), "Chest"),
                   Marker((-10, 0), "Gold", override=0)]
        for regular, expected in ((.5, {2}), (2, {0, 1})):
            st = Settings(1, 10, 2, MID, profit=Profit(regular=regular, rare=3))
            route = plan((0, 0), markers, st, {})
            self.assertEqual(set(route.choices), expected)
            self.assertEqual(route.priced_total, 0)
            self.assertEqual(route.net_profit, max(3, 2*regular))
            self.assertTrue(step_value(route.steps[0], route).startswith("~"))

    def test_net_cost_overlaps_and_manual_override(self):
        st = Settings(2, 10, 2, MID, profit=Profit(regular=2, unread=4, cost=25))
        markers = [Marker((9, 0), "Chest"), Marker((11, 0), offers=(Reward("A", 5),)),
                   Marker((10, 0), "Gold", value_ex=7), Marker((12, 0))]
        route = evaluate_placements((0, 0), markers, st, {"a": 2}, [(9, 0), (11, 0)])
        self.assertEqual((route.priced_total, route.estimated_loot, route.net_profit), (10, 13, -2))
        self.assertEqual(step_value(route.steps[0], route), "~19.00 ex")
        self.assertEqual(step_value(route.steps[1], route), "~4.00 ex")
        self.assertEqual(plan((0, 0), markers, st, {"a": 2}).net_profit, -2)
        self.assertIsNone(pick(markers[2], {}, MID).price)

    def test_only_later_remnants_benefit_from_a_gold_rune(self):
        offers = (Reward("A", 1, ("Power",)), Reward("B", 1, ("",)))
        early = Marker((10, 0), crown=0, offers=offers)
        markers = [early, Marker((0, 10)), Marker((1, 10), "Gold")]
        st = Settings(2, 15, 2, MID, profit=Profit(carry=3, unread=1, rare=2))
        prices = {"a": 10, "b": 12}
        route = plan((0, 0), markers, st, prices)
        self.assertEqual((route.choices[0].offer, route.choices[0].bonus), (offers[0], 3))
        self.assertEqual((route.priced_total, route.estimated_loot, route.net_profit), (10, 6, 16))
        markers[1].pos = (10, 1)
        route = evaluate_placements((0, 0), markers, st, prices, [(10, 0)])
        self.assertEqual((route.choices[0].offer, route.net_profit), (offers[1], 13))

    def test_unpriced_offers_and_legacy_points_do_not_inflate_quotes(self):
        marker = Marker((9, 0), slots=("Power",)*9, offers=(Reward("Unknown", 50), Reward("A")), override=500)
        profit = Profit(unread=8)
        choice = pick(marker, {"a": .1}, MID, profit=profit)
        self.assertEqual((choice.price, choice.points), (.1, .1))
        offline = pick(marker, {}, MID, profit=profit)
        self.assertEqual((offline.offer, offline.price, offline.points), (Reward("Unknown", 50), None, 8))
        marker.value_ex = 50
        self.assertEqual(pick(marker, {}, MID).points, 50)
        self.assertEqual(pick(marker, {}, HIGH).points, 50)

    def test_local_preferences_and_saved_maps(self):
        prefs = Preferences("Test League", False, Profit(regular=1.5, cost=18))
        survey = Survey(start=(0, 0), markers=[Marker((1, 0), value_ex=12)])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            prefs.save(path)
            self.assertEqual(Preferences.load(path), prefs)
            survey.save(path / "survey.json", Settings(profit=prefs.profit))
            saved, st = Survey.load(path / "survey.json")
            self.assertEqual(saved.markers[0].value_ex, 12)
            self.assertEqual(st.profit, prefs.profit)
            (path / "profit.json").write_text("invalid")
            self.assertEqual(Preferences.load(path), Preferences())
        for amount in (-1, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                Profit(cost=amount)

    @patch("expedition.rewards.urlopen", side_effect=OSError("offline"))
    def test_offline_calculation_uses_valid_cache_and_estimates(self, http):
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "prices-test.json"
            cache.write_text(json.dumps({"Currency": {"prices": {"a": 3, "bad": -42},
                                                       "checked": time.time()-7200}}))
            prices, missing = market_prices("Test", refresh=True, directory=Path(d))
        self.assertEqual(http.call_count, 1)
        self.assertIn("Currency", missing)
        self.assertEqual(prices, {"exaltedorb": 1, "a": 3})
        markers = [Marker((9, 0), offers=(Reward("A", 2),)), Marker((9, 1), "Gold")]
        self.assertEqual(plan((0, 0), markers, Settings(1, 10, 2, MID), prices).net_profit, 9)


class RewardTests(unittest.TestCase):
    def test_full_and_partial_glyphs(self):
        row = Bar(0, 0, ("Cold", "Cyclonic", "Prismatic", "Death", "Tidal", "Moon"), 4)
        self.assertEqual(row.selected[0].name, "Chilling Flux")
        self.assertEqual(Bar(0, 0, ("", "Ward", "")).selected, ())

    def test_ocr(self):
        self.assertEqual(read_reward("6x Armourers Scrap").label, "6x Armourer's Scrap")
        self.assertEqual(read_reward("Ix Chilling Flux").count, 1)
        self.assertIsNone(read_reward("12x Unknown reward"))
        self.assertIsNone(read_reward("Chilling Flux"))
        self.assertEqual(read_reward("Uncut Spirit Gem"),
                         Reward("Uncut Spirit Gem", 1, ("Prismatic", "Celestial")))
        self.assertIsNone(read_reward("Uncut Spirit Gem (Level 20)"))
        self.assertIsNone(read_reward("Uncut Spirit Gem fragment"))

    def test_unique_items_without_quantities_need_a_complete_name(self):
        uniques = [r for r in RECIPES if "Unique" in r.name]
        self.assertEqual(len({r.name for r in uniques}), 24)
        for r in uniques:
            with self.subTest(name=r.name):
                self.assertEqual(read_reward(r.name), r)
                self.assertEqual(read_reward(r.label), r)
        self.assertEqual(read_reward("  Unigue   Belt "), read_reward("Unique Belt"))
        for text in ("Unique", "2x Unique Belt", "Unique Ring fragment", "Unique Box", "Divine Orb"):
            self.assertIsNone(read_reward(text))
        boots, gloves = read_reward("Unique Boots"), read_reward("Unique Gloves")
        self.assertNotEqual(boots, gloves)
        self.assertEqual(boots.runes, gloves.runes)
        self.assertFalse(Bar(0, 0, boots.runes).selected)

    def test_stack_or_carry_but_only_one_offer(self):
        offers = (Reward("A", 3, ("Moon", "Sky")), Reward("B", 1, ("Power", "Fire")))
        m = Marker((1, 1), offers=offers, crown=0)
        prices = {"a": 5, "b": 12}
        self.assertEqual(pick(m, prices, HIGH, 0).price, 15)
        self.assertEqual(pick(m, prices, HIGH, 2).price, 12)
        self.assertEqual(pick(m, prices, MID, 2).price, 15)
        self.assertEqual(pick(Marker((0, 0)), prices, MID).points, Profit().unread)

    def test_exchange_rates(self):
        data = {"core": {"rates": {"exalted": 150}, "primary": "divine"},
                "items": [{"id": "exalted", "name": "Exalted Orb"}, {"id": "test", "name": "Sample"}],
                "lines": [{"id": "test", "primaryValue": .5}, {"id": "exalted", "primaryValue": .01}]}
        self.assertEqual(exchange_prices(data), {"exaltedorb": 1, "sample": 75, "divineorb": 150})
        data["core"] = {"primary": "exalted", "rates": {"divine": .005}}
        self.assertEqual(exchange_prices(data)["divineorb"], 200)

    @patch("expedition.rewards.urlopen")
    def test_offline_cache_expiry(self, http):
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "prices-test.json"
            for age, expected in [(60, True), (7200, True), (90000, False)]:
                cache.write_text(json.dumps({"Currency": {"prices": {"orb": 3},
                                                           "checked": time.time()-age}}))
                prices, missing = market_prices("Test", directory=Path(d))
                self.assertEqual("orb" in prices, expected)
                self.assertEqual("Currency" in missing, age >= 3600)
        http.assert_not_called()


class ScreenshotTests(unittest.TestCase):
    def setUp(self):
        self.survey, self.settings = Survey.load(ROOT / "example.json")
        self.survey.background = example_frame(self.survey)
        self.route = evaluate_placements(self.survey.start, self.survey.markers,
                                         self.settings, {}, self.survey.saved_centers)

    def test_native_map_and_partially_covered_stones(self):
        s = Survey()
        s.set_map_image(self.survey.background[:, :, ::-1].copy())
        self.assertEqual(s.start, (814, 752))
        self.assertEqual(s.origin, (0, 0))
        self.assertEqual(len(names(s.markers)), 13)
        self.assertTrue(np.array_equal(s.background, self.survey.background))
        self.assertEqual((len(self.route.steps), self.route.remnants), (21, 13))
        self.assertEqual(len(set(i for t in self.route.steps for i in t.hits)),
                         sum(len(t.hits) for t in self.route.steps))

    def test_strongest_start_is_unique_and_tracks_scaled_icons(self):
        image = np.full((220, 280, 3), 48, np.uint8)
        self.assertEqual(minimap_icons(image, crop=False), [])
        image[81:99, 111:129] = FEATURES["map:StartCrisp"][:, :, None]
        for scale in (.75, .85, 1, 1.15, 1.25):
            view = cv.resize(image, None, fx=scale, fy=scale)
            starts = [i for i in minimap_icons(view, crop=False) if i.kind == "Start"]
            self.assertEqual(len(starts), 1)
            self.assertLess(math.dist((starts[0].x, starts[0].y), (120*scale, 90*scale)), 2)
        image[141:159, 181:199] = FEATURES["map:Start"][:, :, None]
        self.assertEqual(sum(i.kind == "Start" for i in minimap_icons(image, crop=False)), 1)

    def test_unrecognized_start_leaves_room_to_set_it_by_hand(self):
        frame = np.full((1440, 2560, 3), (10, 30, 60), np.uint8)
        icons = [Icon("Chest", 800, 700, 1), Icon("Gold", 820, 720, 1)]
        s = Survey()
        with patch("expedition.scout.analyze_frame", return_value=(frame, icons, [], False)), \
                patch("expedition.scout.rune_bars", return_value=[]), \
                patch("expedition.scout.charge_count", return_value=15):
            s.process(frame)
        self.assertIsNone(s.start)
        self.assertGreater(s.origin[0]+s.background.shape[1], 1300)
        point = (1280.5, 720.25)
        view = fit((980, 600), s, None, 40)
        x, y = view.screen(point)
        self.assertTrue(0 < x < 980 and 0 < y < 600)
        s.set_detonator(view.world(x, y))
        s.merge([Icon("Start", 770, 710, .99)], (0, 0))
        self.assertLess(math.dist(s.start, point), 1e-6)
        self.assertTrue(s.start_mismatch)
        s.set_detonator((810, 700))
        self.assertFalse(s.start_mismatch)
        self.assertEqual(plan(s.start, s.markers, Settings(), {}).score, 4.5)

    def test_terrain_does_not_hide_chests_under_a_false_panel(self):
        image = self.survey.background[:, :, ::-1].copy()
        with patch("expedition.scout.parchment", return_value=[np.ones((44, 644), np.uint8)]):
            _, icons, rows, _ = analyze_frame(image)
        self.assertFalse(rows)
        self.assertEqual(sum(i.kind == "Chest" for i in icons), 11)

    def test_recording_joins_two_color_views_and_revisits_the_first(self):
        image = self.survey.background
        right = image[:, 220:, ::-1].copy()
        left = image[:, :-220, ::-1].copy()
        s = Survey()
        s.process(right)
        first_count = len(s.markers)
        s.process(left)
        self.assertGreater(len(s.markers), first_count)
        self.assertEqual(s.origin, (-220, 0))
        self.assertEqual(s.start, (594, 752))
        np.testing.assert_array_equal(s.background, image)
        s.process(right)
        self.assertEqual((s.frames, s.skipped), (3, 0))
        self.assertEqual(len(s.markers), len(self.survey.markers))
        self.assertEqual(len(names(s.markers)), 13)
        self.assertEqual(currency_counts(s.markers), {"Chest": (0, 11), "Gold": (0, 2)})
        np.testing.assert_array_equal(s.background, image)

    def test_currency_across_icon_sizes(self):
        image = self.survey.background[:, :, ::-1].copy()
        for scale in (.75, .9, 1., 1.25):
            with self.subTest(scale=scale):
                view = cv.resize(image, None, fx=scale, fy=scale)
                icons = minimap_icons(view, crop=False)
                for kind, count in (("Chest", 11), ("Gold", 2)):
                    targets = [m.pos for m in self.survey.markers if m.kind == kind]
                    detected = [(i.x/scale, i.y/scale) for i in icons if i.kind == kind]
                    self.assertEqual(len(detected), count)
                    for target in targets:
                        self.assertLess(min(math.dist(p, target) for p in detected), 3)

    def test_rescan_currency_on_registered_screenshot(self):
        s = self.survey
        s.set_map_image(s.background[40:, 44:, ::-1].copy())
        s.markers = [m for m in s.markers if m.kind not in ("Gold", "Chest")]
        s.markers.append(Marker((772, 144), "Chest", source="Manual", override=7))
        prior = list(s.markers)
        s.rescan_currency()
        self.assertEqual(currency_counts(s.markers), {"Chest": (0, 12), "Gold": (0, 1)})
        self.assertEqual(s.markers[len(prior)-1].kind, "Chest")
        self.assertEqual(s.markers[:len(prior)], prior)
        self.assertTrue(any(math.dist(m.pos, (104, 525)) < 2 for m in s.markers))
        after = list(s.markers)
        s.rescan_currency()
        self.assertEqual(s.markers, after)
        with self.assertRaisesRegex(ValueError, "no screenshot"):
            Survey().rescan_currency()

    def test_map_stitch_drops_window_edges_and_keeps_new_chests(self):
        s = Survey()
        views = []
        for dx in (0, 220, 0):
            frame = np.full((1440, 2560, 3), (10, 30, 60), np.uint8)
            frame[:120] = frame[1230:] = frame[:, 2050:] = (0, 0, 255)
            icons = [Icon("Start", 770+dx, 700, 1), Icon("Remnant", 1180+dx, 765, 1)]
            if dx:
                icons.append(Icon("Chest", 980+dx, 720, 1))
                frame[714:726, 974+dx:986+dx] = (32, 118, 170)
            else:
                icons.append(Icon("Gold", 1250, 550, 1))
            views.append((frame, icons, [], False))
        with patch("expedition.scout.analyze_frame", side_effect=views), \
                patch("expedition.scout.rune_bars", return_value=[]), \
                patch("expedition.scout.charge_count", return_value=15):
            for _ in views:
                s.process(None)
        self.assertEqual((s.frames, s.skipped), (3, 0))
        self.assertLess(s.background.shape[0], 600)
        self.assertLess(s.background.shape[1], 900)
        self.assertFalse((s.background[:, :, 0] == 255).any())
        self.assertEqual(currency_counts(s.markers), {"Chest": (0, 1), "Gold": (0, 1)})
        x, y = s.origin
        self.assertEqual(tuple(s.background[720-y, 980-x]), (170, 118, 32))

    def test_existing_route_alignment(self):
        s = self.survey
        image = s.background[40:, 44:, ::-1].copy()
        s.set_map_image(image)
        self.assertEqual(s.origin, (44, 40))
        self.assertEqual(s.start, (814, 752))
        self.assertFalse(s.start_mismatch)
        old_image = s.background
        with self.assertRaises(ValueError):
            s.set_map_image(np.zeros_like(image))
        self.assertIs(s.background, old_image)
        s.start = (565, 726)
        s.set_map_image(image)
        self.assertTrue(s.start_mismatch)
        self.assertEqual(s.start, (565, 726))

    def test_full_color_export_and_original(self):
        s = self.survey
        size = (1253, 1014)
        view = View(1, 0, 0)
        raw = map_image(size, s, self.route, 40, view, original=True)
        self.assertTrue(np.array_equal(s.background, np.asarray(raw)))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"route.png"
            export_screenshot(path, s, self.route, self.settings)
            output = cv.imread(str(path))[:, :, ::-1]
        self.assertEqual(output.shape, (1014, 1253, 3))
        # A regular chest at (506, 492) now has a ring. Plain ground stays untouched.
        np.testing.assert_array_equal(output[515:615, 500:600], s.background[515:615, 500:600])
        self.assertFalse(np.array_equal(output[480:505, 494:519], s.background[480:505, 494:519]))
        for x,y in self.route.centers:
            x,y = round(x),round(y)
            self.assertFalse(np.array_equal(output[y-8:y+8, x-8:x+8],
                                            s.background[y-8:y+8, x-8:x+8]))
        for size in [(640, 480), (1950, 1100)]:
            view = fit(size, s, self.route, 40)
            for center in self.route.centers:
                np.testing.assert_allclose(view.world(*view.screen(center)), center)

    def test_save_placements_with_or_without_photo(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"survey.json"
            for keep in (False, True):
                self.survey.save(path, self.settings, self.route, include_image=keep)
                loaded, settings = Survey.load(path)
                self.assertEqual(settings, self.settings)
                self.assertEqual(loaded.saved_centers, self.route.centers)
                self.assertEqual(loaded.background is not None, keep)
                if keep:
                    np.testing.assert_array_equal(loaded.background, self.survey.background)

    def test_manual_placement_checks_both_neighbors_and_exclusions(self):
        markers = [Marker((11, 0)), Marker((14, 0)), Marker((10, 4), avoid=True)]
        def place(*points):
            return evaluate_placements((0,0), markers, Settings(2, 10, 3, MID), {}, points)
        self.assertEqual([t.hits for t in place((9,0), (12,0)).steps], [(0,), (1,)])
        with self.assertRaisesRegex(ValueError, "Charge 1"):
            place((11,0), (12,0))
        with self.assertRaisesRegex(ValueError, "Charge 2"):
            place((1,0), (12,0))
        with self.assertRaisesRegex(ValueError, "excluded"):
            place((9,2), (12,0))
        with self.assertRaisesRegex(ValueError, "charges"):
            place((6,0), (9,0), (12,0))


class TerrainTests(unittest.TestCase):
    def test_marker_only_map_loses_the_temporary_boundary_when_last_wall_is_removed(self):
        s = Survey([Marker((180, 95))], (100, 80))
        wall = ((132, -20), (131, 135))
        s.set_walls((wall,))
        self.assertFalse(s.terrain.clear(s.start, s.markers[0].pos))
        s.set_walls(())
        self.assertIsNone(s.terrain)
        s.set_walls((wall,))
        s.background = np.full((220, 340, 3), 35, np.uint8)
        s.scan_terrain()
        self.assertEqual(s.terrain.source, "Bounds")
        self.assertEqual(s.walls, (wall,))
        self.assertFalse(s.terrain.clear(s.start, s.markers[0].pos))
        s.set_walls(())
        self.assertTrue(s.terrain.clear(s.start, s.markers[0].pos))

    def test_drawn_diagonal_blocks_both_links_to_charge_four(self):
        view = View(1.05, 1000, 420)
        start, *old = [view.world(x, y) for x, y in (
            (1254, 521), (1358, 565), (1277, 648), (1179, 586), (1082, 524), (1090, 624))]
        wall = wall_stroke([view.world(1058, 585), view.world(1145, 530)])
        base = Terrain(np.ones((300, 410), np.uint8), (0, 0), "Bounds")
        layer = base.with_walls([wall])
        self.assertFalse(layer.clear(old[2], old[3]))
        self.assertFalse(layer.clear(old[3], old[4]))
        self.assertTrue(all(layer.allows(p) for p in old))
        for mode in MODES:
            with self.subTest(mode=mode):
                markers = [Marker(p, "Gold" if mode == CHESTS else "Remnant", value_ex=30) for p in old]
                settings = Settings(10, 112, 40, mode, terrain=layer)
                evaluate_placements(start, markers, replace(settings, terrain=base), {}, old)
                with self.assertRaisesRegex(ValueError, "link to charge 4"):
                    evaluate_placements(start, markers, settings, {}, old)
                route = plan(start, markers, settings, {})
                self.assertEqual(set(route.choices), set(range(len(old))))
                for a, b in zip([start, *route.centers], route.centers):
                    self.assertTrue(layer.clear(a, b))
                self.assertEqual(route, evaluate_placements(start, markers, settings, {}, route.centers))

    def test_walls_survive_both_save_modes_and_realign_when_the_map_grows(self):
        image = np.full((150, 260, 3), 38, np.uint8)
        s = Survey([Marker((160, 35))], (10, 32), background=image, origin=(-46, -23))
        s.scan_terrain()
        line = wall_stroke([(70, -5), (70, 38), (70, 70), (110, 97)])
        self.assertEqual(len(line), 3)
        s.terrain = s.terrain.with_walls([line])
        self.assertEqual(wall_at(s.terrain.walls, (90, 84), 3), 0)
        self.assertIsNone(wall_at(s.terrain.walls, (135, 80), 3))
        self.assertFalse(s.terrain.clear(s.start, (155, 32)))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "walls.json"
            for photo in (True, False):
                s.save(path, Settings(terrain=s.terrain), include_image=photo)
                saved, settings = Survey.load(path)
                self.assertEqual(saved.terrain.walls, (line,))
                self.assertFalse(settings.terrain.clear(s.start, (155, 32)))
            bad = json.loads(path.read_text())
            bad["terrain"]["walls"] = [[[1, 2], [4, "bad"]]]
            path.write_text(json.dumps(bad))
            with self.assertRaisesRegex(ValueError, "wall"):
                Survey.load(path)
        s.origin = (-86, -73)
        s.background = np.pad(image, ((50, 0), (40, 0), (0, 0)))
        s.scan_terrain()
        self.assertEqual(s.terrain.walls, (line,))
        self.assertFalse(s.terrain.allows((70, 36)))
        s.terrain.paint((70, 58), (70, 65), 4, False)
        self.assertFalse(s.terrain.allows((70, 58)))
        removed = s.terrain.with_walls([])
        self.assertTrue(removed.allows((70, 36)))
        self.assertFalse(removed.allows((70, 58)))
        s.terrain.clear_blocks()
        self.assertFalse(s.terrain.allows((70, 58)))

    @unittest.skipUnless(sys.platform == "win32", "Windows desktop")
    def test_draw_walls_on_main_map_undo_remove_and_calculate(self):
        import tkinter as tk
        from types import SimpleNamespace
        from expedition.app import Planner

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with patch.object(Preferences, "load", return_value=Preferences()), \
                patch("expedition.app.market_prices", return_value=({}, ())):
            app = Planner(root)
        app.mode.set(CHESTS)
        app.survey = Survey([Marker((218, 48), "Gold")], (24, 50),
                            terrain=Terrain(np.ones((165, 250), np.uint8), (0, 0)))
        camera = app.view = View(2, 30, -10)
        app.change_positions([(123, 48), (218, 48)])
        self.assertTrue(app.route)
        app.wall_button.invoke()
        def at(x, y, shift=False):
            u, v = camera.screen((x, y))
            return SimpleNamespace(x=u, y=v, state=int(shift))
        def draw(shift):
            app.press(at(105, 0, shift))
            app.move(at(122, 50))
            app.release(at(105, 108))

        app.press(at(20, 42))
        app.release(at(36, 74))
        self.assertEqual(app.survey.terrain.walls, ())
        self.assertTrue(app.route)
        draw(True)
        self.assertEqual(app.view, camera)
        self.assertEqual(app.survey.terrain.walls, (((105, 0), (105, 108)),))
        self.assertIsNone(app.route)
        self.assertIsNone(app.overlay.route)
        self.assertFalse(app.history)
        app.context(at(106, 54))
        self.assertFalse(app.survey.terrain.walls)
        app.undo_wall.invoke()
        self.assertTrue(app.survey.terrain.walls)
        draw(False)
        self.assertEqual(len(app.survey.terrain.walls[-1]), 3)
        app.clear_walls.invoke()
        self.assertFalse(app.survey.terrain.walls)
        app.undo_charge()
        self.assertEqual(len(app.survey.terrain.walls), 2)
        app.undo_charge()
        self.assertEqual(len(app.survey.terrain.walls), 1)

        def calculate(task, work):
            app.set_busy(task)
            app.events.put((task, work()))

        with patch.object(app, "worker", side_effect=calculate):
            app.solve.invoke()
            app.poll()
        self.assertFalse(app.drawing)
        self.assertEqual(set(app.route.choices), {0})
        self.assertTrue(any(y > 108 for _, y in app.route.centers))
        app.clear()
        self.assertIsNone(app.survey.terrain)

    def test_tab_outline_and_islands_use_map_coordinates(self):
        image = np.full((460, 700, 3), (142, 49, 18), np.uint8)
        edge = (113, 109, 136)
        border = np.int32([(30, 30), (280, 30), (280, 210), (395, 210),
                           (395, 30), (660, 30), (660, 420), (30, 420)])
        cv.polylines(image, [border], True, edge, 2)
        cv.ellipse(image, (205, 275), (65, 50), 0, 0, 360, edge, 2)
        image[150:160, 275:285] = (142, 49, 18)
        t = Terrain.scan(image, (-200, 30), [Marker((240, 110)), Marker((360, 340))], (-125, 150))
        self.assertEqual(t.source, "Auto")
        for p in [(-125, 150), (240, 110), (360, 340), (145, 300)]:
            self.assertTrue(t.allows(p))
        for p in [(145, 130), (5, 305), (-188, 120), (550, 210)]:
            self.assertFalse(t.allows(p))
        self.assertFalse(t.clear((-125, 150), (240, 110)))
        self.assertTrue(t.clear((-125, 150), (-125, 330)))

    def test_detours_respect_every_link_in_all_modes(self):
        ground = np.ones((165, 250), np.uint8)
        ground[:108, 94:132] = 0
        t = Terrain(ground, (0, 0))
        start = (24, 50)
        target = (218, 48)
        for mode in MODES:
            with self.subTest(mode=mode):
                settings = Settings(8, 49, 12, mode, terrain=t)
                markers = [Marker(target, "Gold" if mode == CHESTS else "Remnant")]
                r = plan(start, markers, settings, {})
                self.assertEqual(set(r.choices), {0})
                self.assertTrue(any(y >= 108 for _, y in r.centers))
                self.assertEqual(r, evaluate_placements(start, markers, settings, {}, r.centers))
                for a, b in zip([start, *r.centers], r.centers):
                    self.assertTrue(t.clear(a, b))
                    self.assertLessEqual(math.dist(a, b), 49.000001)
                self.assertEqual(plan(start, markers, replace(settings, count=4), {}).steps, ())

    def test_no_shortcuts_or_blocked_manual_centers_but_blast_can_overlap(self):
        t = Terrain(np.ones((100, 220), np.uint8), (0, 0))
        t.ground[:, 75:101] = 0
        st = Settings(3, 125, 15, terrain=t)
        markers = [Marker((79, 45), "Gold"), Marker((169, 45), "Chest")]
        start = (25, 45)
        with self.assertRaisesRegex(ValueError, "obstacle"):
            evaluate_placements(start, markers, st, {}, [(80, 45)])
        with self.assertRaisesRegex(ValueError, "link"):
            evaluate_placements(start, markers, st, {}, [(140, 45)])
        result = plan(start, markers, st, {})
        self.assertEqual(set(result.choices), {0})
        self.assertTrue(all(x < 75 for x, y in result.centers))
        with self.assertRaisesRegex(ValueError, "START"):
            plan((88, 30), markers, st, {})

    def test_unclear_map_bounds_and_saved_manual_edits(self):
        image = np.full((220, 340, 3), 35, np.uint8)
        s = Survey([Marker((180, 95))], (100, 80), background=image, origin=(-12, 9))
        s.scan_terrain()
        self.assertEqual(s.terrain.source, "Bounds")
        self.assertFalse(s.terrain.allows((-20, 15)))
        s.terrain.paint((20, 40), (105, 40), 12, False)
        s.terrain.paint((66, 40), (66, 40), 6, True)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"map.json"
            for photo in (True, False):
                s.save(path, Settings(terrain=s.terrain), include_image=photo)
                saved, settings = Survey.load(path)
                self.assertEqual(saved.background is not None, photo)
                self.assertIs(saved.terrain, settings.terrain)
                self.assertEqual(saved.terrain.source, "Manual")
                self.assertEqual(saved.terrain.origin, s.origin)
                np.testing.assert_array_equal(saved.terrain.ground, s.terrain.ground)
        s.background = np.pad(image, ((50, 0), (40, 0), (0, 0)))
        s.origin = (-52, -41)
        s.scan_terrain()
        self.assertTrue(s.terrain.allows((66, 40)))
        self.assertFalse(s.terrain.allows((90, 40)))


def draw_player(frame, x, y, center=(25, 82, 205)):
    # Orange core and four bright tips on a dark background.
    for dx in (-1, 1):
        cv.line(frame, (x-3, y-2*dx), (x+3, y+2*dx), center, 2)
        for dy in (-1, 1):
            cv.circle(frame, (x+dx*3, y+dy*2), 1, (30, 180, 246), -1)


class RewardRowTests(unittest.TestCase):
    def test_wrapped_recipe_is_one_row_and_purple_rims_can_be_empty(self):
        frame = np.zeros((1440, 800, 3), np.uint8)
        frame[203:254, 67:714] = frame[255:300, 67:714] = (165, 184, 203)
        panel = parchment(frame)
        self.assertEqual(len(panel), 1)
        self.assertGreater(panel[0].shape[1], 600)
        slot = np.zeros((68, 68, 3), np.uint8)
        slot[:, :, 1] = cv.resize(FEATURES["empty"], (68, 68))
        cv.circle(slot, (34, 34), 29, (200, 80, 143), 2)
        self.assertEqual(_glyph(slot), "")
        self.assertEqual(read_reward("ix Transcendent Alloy").runes[6], "Death")
        self.assertIsNone(read_reward("prefix Transcendent Alloy"))

    def test_ocr_keeps_gaps_and_repeated_rewards_in_physical_order(self):
        def word(y, x, text):
            return f"5\t1\t1\t1\t1\t1\t{x}\t{y}\t40\t30\t85\t{text}\n"
        output = "".join(word(y, x, text) for y in (40, 296, 424)
                         for x, text in [(250, "Orb"), (5, "1x"), (80, "Chaos")])
        rows = [np.full((44, 500), 255, np.uint8)]*4
        with patch("expedition.vision.tesseract", return_value="engine"), \
                patch("expedition.vision._read_text", return_value=output.encode()):
            offers = ocr_rows(rows)
        self.assertEqual([o.row for o in offers], [1, 3, 4])
        self.assertEqual(offers[1], read_reward("1x Chaos Orb"))
        m = Marker((5, 6), offers=offers, source="OCR")
        self.assertEqual(reward_text(m, offers[1]), "3rd · Chaos Orb")

    def test_estimates_only_for_legacy_scans_and_ordinal_suffixes(self):
        offers = (Reward("Greater Jeweller's Orb"), Reward("Chaos Orb", 2))
        m = Marker((5, 6), offers=offers, source="OCR")
        self.assertEqual(reward_text(m, offers[1]), "2nd? · 2x Chaos Orb")
        m.source = "Runes"
        self.assertEqual(reward_text(m, offers[0]), "Greater Jeweller's Orb")
        for n, label in ((1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"),
                         (12, "12th"), (13, "13th"), (21, "21st")):
            self.assertEqual(reward_row(m, replace(offers[0], row=n)), label)

    def test_selected_reward_survives_reload_and_restores_automatic_options(self):
        offers = (Reward("Chaos Orb", row=2), Reward("Divine Orb", row=4))
        selected = replace(read_reward("1x Transcendent Alloy"), row=3)
        m = Marker((9, 0), offers=offers, source="OCR", selected_reward=selected, crown=6)
        self.assertFalse(m.needs_scout)
        settings = Settings(2, 10, 1, MID)
        prices = {"chaosorb": 20, "divineorb": 200, "transcendentalloy": 2}
        s = Survey([m, Marker((18, 0))], (0, 0), unmatched=[offers])
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/"manual.json"
            s.save(path, settings)
            saved, _ = Survey.load(path)
            data = json.loads(path.read_text())
            data["markers"][0]["selected_reward"]["row"] = -2
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "row numbers"):
                Survey.load(path)
        self.assertEqual([o.row for o in saved.unmatched[0]], [2, 4])
        self.assertEqual([o.row for o in saved.markers[0].offers], [2, 4])
        route = plan(saved.start, saved.markers, settings, prices)
        self.assertEqual(route.choices[0].offer.row, 3)
        self.assertEqual(route.choices[0].price, 2)
        self.assertEqual(route.choices[0].carry, "Death")
        self.assertIn("R1  3rd · Transcendent Alloy", step_text(route.steps[0], saved, route, names(saved.markers)))
        saved.markers[0].selected_reward = None
        self.assertEqual(pick(saved.markers[0], prices, MID).offer.row, 4)


@unittest.skipUnless(sys.platform == "win32", "Windows desktop")
class RewardPickerTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from expedition.app import Planner
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        with patch.object(Preferences, "load", return_value=Preferences()), \
                patch("expedition.app.market_prices", return_value=({"greaterjewellersorb": 25, "chaosorb": 4}, ())):
            self.app = Planner(self.root)
        self.app.mode.set(HIGH)

    def test_both_context_menus_and_manual_choice_while_scouting(self):
        import tkinter as tk
        app = self.app
        app.survey = Survey([Marker((180, 180)), Marker((270, 180), "Chest")], (100, 100))
        app.view = View(1, 0, 0)
        app.refresh()
        app.set_busy("Scouting")
        app.scout_start_frame = 0
        menus = []
        event = SimpleNamespace(x=180, y=180, x_root=0, y_root=0)
        with patch.object(tk.Menu, "tk_popup", lambda menu, *pos: menus.append(menu)), \
                patch.object(app.rows, "identify_row", side_effect=app.rows.get_children()), \
                patch.object(app, "select_manually") as choose:
            app.context(event)
            app.row_context(event)
            app.row_context(event)
            self.assertEqual(len(menus), 2)
            for menu in menus:
                self.assertEqual(menu.entrycget(0, "label"), "Select manually")
                menu.invoke(0)
                choose.assert_called_with(0)
            self.assertEqual(choose.call_count, 2)
        picker = app.select_manually(0)
        picker.search.set("transcendent alloy")
        self.assertEqual(len(picker.table.get_children()), 1)
        picker.borders[0].set("7")
        picker.row.set("0")
        picker.confirm.invoke()
        self.assertIsNone(app.survey.markers[0].selected_reward)
        picker.row.set("1")
        picker.confirm.invoke()
        with patch("expedition.capture.held", return_value=False):
            for kind in ("Frame", "Scouting"):
                incoming = Survey([Marker((180, 180)), Marker((270, 180), "Chest")], (100, 100), frames=1)
                app.events.put((kind, incoming))
                app.poll()
                m = app.survey.markers[0]
                self.assertEqual(m.marked, ("7",))
                self.assertFalse(m.needs_scout)
                self.assertEqual(app.rows.item(app.rows.get_children()[0], "values")[1],
                                 "✓ 1st · Transcendent Alloy")
        picker = app.select_manually(0)
        picker.auto.invoke()
        self.assertIsNone(app.survey.markers[0].selected_reward)

    def test_display_and_override_follow_the_calculated_pick(self):
        app = self.app
        offers = (Reward("Greater Jeweller's Orb", 1, ("Power",), 1), Reward("Chaos Orb", 1, ("Time",), 2))
        markers = [Marker((9, 0), slots=("Power",), crown=0), Marker((18, 0), crown=0, offers=offers, source="OCR"),
                   Marker((27, 0)), Marker((36, 0))]
        app.survey = Survey(markers, (0, 0))
        app.charges.set("4")
        app.reach.set("10")
        app.radius.set("1")
        app.refresh()

        def second():
            return app.rows.item(app.rows.get_children()[1], "values")[1]

        self.assertEqual(second(), "1st · Greater Jeweller's Orb")
        app.route = plan((0, 0), markers, app.settings(), app.prices)
        original = app.route.centers
        app.refresh()
        self.assertEqual(second(), "2nd · Chaos Orb")
        app.show_tab("Route")
        self.assertIn("R2  2nd · Chaos Orb", second())
        app.rows.selection_set(app.rows.get_children()[1])
        app.select_row()
        self.assertTrue(app.detail.cget("text").startswith("Take 2nd · Chaos Orb"))
        picker = app.select_manually(1)
        picker.table.selection_set("0")
        picker.show()
        picker.confirm.invoke()
        self.assertEqual(app.route.centers, original)
        self.assertIn("R2  1st · Greater Jeweller's Orb", second())
        self.assertEqual(markers[1].offers, offers)
        app.select_manually(1).auto.invoke()
        self.assertIn("R2  2nd · Chaos Orb", second())


@unittest.skipUnless(sys.platform == "win32", "Windows desktop")
class RecordingFlowTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from expedition.app import Planner

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        self.enterContext(patch.object(Preferences, "load", return_value=Preferences()))
        self.enterContext(patch("expedition.app.market_prices", return_value=({}, ())))
        self.enterContext(patch("expedition.capture.foreground", return_value=True))
        self.held = self.enterContext(patch("expedition.capture.held", return_value=False))
        self.prompt = self.enterContext(patch("expedition.app.messagebox.askyesno"))
        self.app = Planner(root)
        self.enterContext(patch.object(self.app, "worker", side_effect=self.defer))
        self.survey = Survey([Marker((10, 0)), Marker((20, 0), "Chest")], (0, 0), frames=1)

    def defer(self, task, work):
        self.app.stop = threading.Event()
        self.app.set_busy(task)
        self.work = work

    def send(self, kind, value):
        self.app.events.put((kind, value))
        self.app.poll()

    def record(self, mode):
        self.app.mode.set(mode)
        self.app.record.invoke()
        self.assertEqual(self.app.record["text"], "Stop recording")
        self.send("Frame", self.survey)

    def test_scout_button_finishes_recording_then_locks_the_final_map(self):
        app = self.app
        self.record(MID)
        camera = app.view = View(1.7, -30, -40)
        app.scout_button.invoke()
        self.assertTrue(app.stop.is_set())
        self.assertEqual(app.busy, "Recording")
        self.assertEqual(app.solve["state"], "disabled")
        self.survey.frames = 2
        self.survey.markers.append(Marker((42, 0)))
        self.send("Recording", self.survey)
        self.assertEqual((app.busy, app.scout_start_frame, app.view), ("Scouting", 2, camera))
        self.assertEqual(app.record["text"], "Stop scouting")
        self.assertFalse(app.stop.is_set())
        app.find_button.invoke()
        self.assertEqual(app.highlight, 0)
        app.find_button.invoke()
        self.assertEqual(app.highlight, 2)
        self.assertEqual(app.view, camera)
        app.record.invoke()
        self.send("Scouting", self.survey)
        self.assertFalse(app.busy)
        self.assertIsNone(app.route)
        self.prompt.assert_not_called()

    def test_one_f9_starts_scouting_and_the_next_calculates(self):
        app = self.app
        self.record(HIGH)
        self.assertIn("Start scouting", app.solve["text"])
        self.held.return_value = True
        self.send("Recording", self.survey)
        app.poll()
        app.on_f9()
        self.assertEqual(app.busy, "Scouting")
        self.assertFalse(app.stop.is_set())
        self.held.return_value = False
        app.poll()
        self.held.return_value = True
        app.poll()
        self.assertTrue(app.stop.is_set())
        self.survey.markers[0].frames = ("Bond",)
        self.send("Scouting", self.survey)
        self.assertEqual(app.busy, "Calculating")
        self.send("Calculating", self.work())
        self.assertTrue(app.route.steps)
        self.prompt.assert_not_called()

    def test_stop_for_review_then_choose_an_estimate_without_a_popup(self):
        app = self.app
        self.record(CHESTS)
        self.assertEqual(str(app.choice["state"]), "readonly")
        app.mode.set(MID)
        app.mode_changed(None)
        self.assertIn("Start scouting", app.solve["text"])
        app.record.invoke()
        self.send("Recording", self.survey)
        self.assertFalse(app.busy)
        self.assertIs(app.survey, self.survey)
        self.assertEqual(app.solve["text"], "Estimate route")
        app.solve.invoke()
        self.send("Calculating", self.work())
        self.assertIn("Partial route", app.status["text"])
        self.prompt.assert_not_called()

    def test_chest_only_still_calculates_immediately(self):
        app = self.app
        self.record(CHESTS)
        self.assertEqual(app.solve["text"], "Stop and calculate")
        app.solve.invoke()
        self.send("Recording", self.survey)
        self.assertEqual(app.busy, "Calculating")
        self.send("Calculating", self.work())
        self.assertTrue(app.route.chest_only)

    def test_no_remnants_or_cancelled_switch_does_not_start_a_worker(self):
        app = self.app
        self.record(MID)
        app.solve.invoke()
        app.cancel()
        self.send("Recording", self.survey)
        self.assertFalse(app.busy)
        self.record(HIGH)
        app.solve.invoke()
        self.send("Recording", Survey())
        self.assertFalse(app.busy)
        self.assertIn("No remnants found", app.status["text"])
        self.prompt.assert_not_called()


class ScoutingTests(unittest.TestCase):
    def test_unique_jewellery_panel_passes_bond_from_the_second_row(self):
        bar = Bar(1403, 450, ("", "", "", "Wisdom"), 1, 2)
        frame = np.zeros((1439, 2557, 3), np.uint8)
        icons = [Icon("Remnant", 1287, 700, .9), Icon("Remnant", 1676, 653, .9),
                 Icon("Chest", 1430, 660, .9)]
        survey = Survey()
        survey.merge(icons, (-1278, -700))
        rows = [np.full((44, 433), 200, np.uint8)]*3
        text = "".join(f"5\t1\t1\t1\t1\t1\t{x}\t{y}\t80\t40\t96\t{word}\n"
                       for y, item in zip((42, 170, 298), ("Ring", "Belt", "Amulet"))
                       for x, word in ((600, "Unique"), (800, item)))
        with patch("expedition.scout.analyze_frame", return_value=(frame, icons, rows, False)), \
                patch("expedition.scout.rune_bars", return_value=[bar]), \
                patch("expedition.vision.tesseract", return_value="engine"), \
                patch("expedition.vision._read_text", return_value=text.encode()):
            survey.process(frame, scout_only=True)
        first = survey.markers[0]
        self.assertIn("3/3 rewards read", survey.scout_note)
        self.assertFalse(first.needs_scout)
        self.assertEqual(first.marked, ("2", "3"))
        self.assertEqual([(o.row, o.name, o.runes) for o in first.offers], [
            (1, "Unique Ring", ("Celestial", "Sky", "Cold", "Wisdom")),
            (2, "Unique Belt", ("Celestial", "Bond", "Ward", "Wisdom")),
            (3, "Unique Amulet", ("Celestial", "Cold", "Fire", "Wisdom")),
        ])
        for mode in (MID, HIGH):
            route = plan((0, 0), [first, Marker((18, 0))], Settings(2, 10, 1, mode), {})
            choice = route.choices[0]
            self.assertEqual(reward_text(first, choice.offer), "2nd · Unique Belt")
            self.assertIsNone(choice.price)
            self.assertEqual(choice.carry, "Bond")
            self.assertEqual(route.choices[1].inherited, ("Bond",))

    def test_rescan_of_generic_unique_requires_the_same_runes(self):
        belt = read_reward("Unique Belt")
        old = Reward("Unique", runes=belt.runes)
        marker = Marker((1280, 700), offers=(old,), source="Runes")
        survey = Survey([marker], start=(1150, 725))
        frame = np.zeros((1440, 2560, 3), np.uint8)
        rows = [np.full((44, 350), 200, np.uint8)]
        with patch("expedition.scout.analyze_frame", return_value=(frame, survey.landmarks(), rows, False)), \
                patch("expedition.scout.rune_bars", return_value=[]), \
                patch("expedition.scout.ocr_rows", side_effect=[(read_reward("Unique Ring"),), (belt,)]):
            survey.process(frame, scout_only=True)
            self.assertEqual(marker.offers, (old,))
            rows[0][:, 220:260] = 0
            survey.process(frame, scout_only=True)
        self.assertEqual(marker.offers, (belt,))
        self.assertEqual(marker.source, "OCR")

    def test_panned_map_uses_player_for_rune_bar_and_rewards(self):
        frame = np.zeros((1437, 2528, 3), np.uint8)
        draw_player(frame, 1066, 866)
        draw_player(frame, 1318, 1150, (70, 177, 200))  # Yellow checkpoint
        self.assertEqual(player_crosses(frame), [(1066, 866)])
        bar = Bar(1500, 380, ("Prismatic", "", "", ""), 1, 2)
        panel = [frame[:44, :350, 0]]
        rewards = (read_reward("1x Greater Jeweller's Orb"),)
        # A second stone sits at the position a centered map would predict.
        icons = [Icon("Remnant", 1285, 691, .91), Icon("Remnant", 1086, 860, .88),
                 Icon("Chest", 988, 825, .93), Icon("Remnant", 1254, 765, .91)]
        for split in (False, True):
            with self.subTest(split=split):
                survey = Survey()
                survey.merge(icons, (-380, -469))
                pinned = survey.landmarks()
                captures = [(frame, icons, panel, False)]
                if split:
                    captures.insert(0, (frame, icons, [], False))
                with patch("expedition.scout.analyze_frame", side_effect=captures), \
                        patch("expedition.scout.rune_bars", side_effect=[[bar], []]), \
                        patch("expedition.scout.ocr_rows", return_value=rewards):
                    if split:
                        survey.process(frame, scout_only=True)
                        self.assertEqual(survey.last_bar, 1)
                        self.assertIn("Open the reward list", survey.scout_note)
                        self.assertTrue(survey.markers[1].needs_scout)
                    survey.process(frame, scout_only=True)
                self.assertEqual(survey.landmarks(), pinned)
                self.assertEqual(scout_status(survey.markers), (3, [0, 3]))
                self.assertEqual(survey.markers[0].slots, ())
                self.assertEqual(survey.markers[1].offers, rewards)
                self.assertEqual(survey.markers[1].marked, ("2", "3"))
                self.assertIn("R3 · 1/1", survey.scout_note)
                self.assertEqual(survey.unmatched, [])

    def test_conflicting_player_crosses_leave_the_panel_unassigned(self):
        frame = np.zeros((1440, 2560, 3), np.uint8)
        draw_player(frame, 1280, 700)
        draw_player(frame, 920, 820)
        s = Survey([Marker((1280, 700)), Marker((920, 820))], (1120, 630), last_bar=0)
        panel = [frame[:44, :350, 0]]
        rewards = (Reward("Chaos Orb"),)
        with patch("expedition.scout.analyze_frame", return_value=(frame, s.landmarks(), panel, False)), \
                patch("expedition.scout.rune_bars", return_value=[Bar(1280, 460, ("Power", "Death"), 1)]), \
                patch("expedition.scout.ocr_rows", return_value=rewards):
            s.process(frame, scout_only=True)
        self.assertIn("Multiple player markers", s.scout_note)
        self.assertEqual(s.unmatched, [rewards])
        self.assertEqual(scout_status(s.markers), (2, [0, 1]))
        self.assertIsNone(s.last_bar)

    def test_missing_rune_bar_gives_feedback(self):
        frame = np.zeros((1440, 2560, 3), np.uint8)
        s = Survey([Marker((1280, 700)), Marker((1350, 800))], (1130, 630), last_bar=0)
        with patch("expedition.scout.analyze_frame", return_value=(frame, s.landmarks(), [], False)), \
                patch("expedition.scout.rune_bars", return_value=[]):
            s.process(frame, scout_only=True)
        self.assertIn("No clear rune bar", s.scout_note)
        self.assertIsNone(s.last_bar)

    @unittest.skipUnless(sys.platform == "win32", "Windows desktop")
    def test_scout_button_preserves_pan_and_zoom_through_each_preview_and_finish(self):
        import tkinter as tk
        from expedition.app import Planner

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with patch.object(Preferences, "load", return_value=Preferences()), \
                patch("expedition.app.market_prices", return_value=({}, ())):
            app = Planner(root)
        app.mode.set(MID)
        app.survey = Survey([Marker((1280, 700)), Marker((1430, 810))], (1520, 870))
        camera = app.view = View(1.7, -1860, -1040)
        app.refresh()
        app.find_unread()
        self.assertEqual(app.view, camera)
        frame = np.zeros((1440, 2560, 3), np.uint8)
        readings = []

        def capture(stop, automatic):
            for _ in range(2):
                yield frame
                app.poll()
                readings.append((app.view, app.survey.frames))
                self.assertIn(f"Scan {len(readings)} · 1/2 checked", app.status.cget("text"))

        def run(task, work):
            app.set_busy(task)
            app.events.put((task, work()))

        with patch.object(app, "worker", side_effect=run), \
                patch("expedition.capture.held", return_value=False), \
                patch("expedition.capture.live_frames", side_effect=capture), \
                patch("expedition.scout.analyze_frame", return_value=(frame, app.survey.landmarks(), [], False)), \
                patch("expedition.scout.rune_bars", return_value=[Bar(1280, 460, ("Power", "Death"), 0)]):
            app.scout_current()
            app.poll()
        self.assertEqual(readings, [(camera, 1), (camera, 2)])
        self.assertEqual(app.view, camera)
        self.assertEqual(scout_status(app.survey.markers), (2, [1]))
        self.assertIsNone(app.survey.background)
        self.assertFalse(app.busy)

    def test_scouting_reads_shifted_bar_and_panel_without_rebuilding_the_map(self):
        frame = np.zeros((1440, 2560, 3), np.uint8)
        panel = [frame[:32, :210, 0]]
        bar = Bar(1280, 460, ("Cold", "Cyclonic", "Prismatic", "Death", "Tidal", "Moon"), 4)
        for scale in (1, .75):
            with self.subTest(scale=scale):
                markers = [Marker((240*scale, 300*scale)), Marker((310*scale, 400*scale)),
                           Marker((120*scale, 240*scale), "Chest"), Marker((390*scale, 400*scale), "Gold")]
                survey = Survey(markers, (410*scale, 230*scale))
                pixels = survey.background = np.full((480, 640, 3), 34, np.uint8)
                weights = survey._weight = np.full((480, 640), 70, np.uint8)
                survey.origin = (-41, 32)
                survey.last_shift = (28, 63)
                landmarks = survey.landmarks()
                ids = names(survey.markers)
                # The player moved. The new view includes a new remnant, a conflicting
                # detonator and a shiny reading where the map has a regular chest.
                icons = [Icon("Remnant", 1280, 700, 1), Icon("Remnant", 1350, 800, 1),
                         Icon("Gold", 1430, 800, 1), Icon("Remnant", 1300, 280, 1),
                         Icon("Start", 1700, 820, 1), Icon("Gold", 1160, 640, 1)]
                sample = frame[:round(1440*scale), :round(2560*scale)]
                with patch("expedition.scout.analyze_frame", side_effect=[
                        (frame, icons, [], False), (frame, [], panel, False)]), \
                        patch("expedition.scout.rune_bars", side_effect=[[bar], []]), \
                        patch("expedition.scout.ocr_rows", return_value=bar.selected), \
                        patch("expedition.scout.charge_count") as read_count:
                    survey.process(sample, scout_only=True)
                    self.assertEqual(survey.last_bar, 0)
                    survey.process(sample, scout_only=True)
                read_count.assert_not_called()
                self.assertEqual(survey.landmarks(), landmarks)
                self.assertEqual(names(survey.markers), ids)
                self.assertIs(survey.background, pixels)
                self.assertIs(survey._weight, weights)
                self.assertTrue(np.all(pixels == 34))
                self.assertEqual((survey.origin, survey.last_shift), ((-41, 32), (28, 63)))
                self.assertFalse(survey.start_mismatch)
                self.assertEqual(scout_status(survey.markers), (2, [1]))
                self.assertEqual(tuple(markers[0].bordered()), ("Tidal",))
                self.assertEqual(markers[0].source, "OCR")
                self.assertEqual(markers[0].offers, bar.selected)
                self.assertEqual(survey.unmatched, [])

    def test_scouting_rejects_ambiguous_frames_and_unrecorded_neighbors(self):
        s = Survey([Marker((1302, 700)), Marker((1100, 600), "Chest")], (1140, 820))
        frame = np.zeros((1440, 2560, 3), np.uint8)
        icons = s.landmarks()
        repeated = icons + [replace(i, x=i.x+450) for i in icons]
        extra = icons + [Icon("Remnant", 1280, 700, 1)]
        s.last_bar = 0
        with patch("expedition.scout.analyze_frame", side_effect=[
                (frame, repeated, [frame[:32, :210, 0]], False), (frame, extra, [], False)]), \
                patch("expedition.scout.rune_bars", return_value=[Bar(1280, 460, ("Bond", "Death"), 1)]), \
                patch("expedition.scout.ocr_rows", return_value=(Reward("Chaos Orb"),)):
            s.process(frame, scout_only=True)
            self.assertEqual(s.unmatched, [(Reward("Chaos Orb"),)])
            self.assertEqual(s.skipped, 1)
            self.assertIsNone(s.last_bar)
            s.process(frame, scout_only=True)
        self.assertIn("No matching remnant", s.scout_note)
        self.assertIsNone(s.background)
        self.assertEqual(s.landmarks(), icons)
        self.assertEqual(s.markers[0], Marker((1302, 700)))
        self.assertIsNone(s.last_bar)

    def test_scout_badges_stay_on_the_marker_even_with_labels_off(self):
        s = Survey([Marker((50, 80)), Marker((150, 80), avoid=True)])
        s.background = np.full((180, 240, 3), 61, np.uint8)
        args = (240, 180), s, None, 25, View(1, 0, 0)
        pending = np.asarray(map_image(*args, scouting=True))
        s.markers[0].frames = ("Opulent",)
        checked = np.asarray(map_image(*args, scouting=True))
        changed = np.any(pending != checked, axis=2)
        self.assertTrue(changed[72:89, 42:59].any())
        changed[68:93, 38:63] = False
        self.assertFalse(changed.any())
        np.testing.assert_array_equal(np.asarray(map_image(*args, scouting=True, original=True)), s.background)
        np.testing.assert_array_equal(np.asarray(map_image(*args))[:, :90], s.background[:, :90])

    def test_translation_rejects_a_single_match(self):
        first = [Icon("Remnant", 3, 9, 1), Icon("Gold", 60, 70, 1)]
        second = [Icon("Remnant", 13, 5, 1), Icon("Gold", 70, 66, 1)]
        self.assertIsNone(translation(first, second[:1]))
        self.assertEqual(translation(first, second), (-10, 4))
        s = Survey()
        s.merge(first, (0, 0))
        s.merge(second, (-10, 4))
        self.assertEqual(len(s.markers), 2)

    def test_no_guess_between_close_remnants(self):
        self.assertIsNone(nearest([Marker((10, 0)), Marker((20, 0))], (14, 0)))

    def test_blank_hud(self):
        self.assertIsNone(charge_count(np.zeros((1440, 2560, 3), np.uint8)))

    @patch("expedition.vision.tesseract", return_value="tesseract")
    @patch("expedition.vision.subprocess.run")
    def test_two_digit_counter_rejects_a_dropped_digit(self, run, engine):
        frame = np.zeros((1440, 2560, 3), np.uint8)
        frame[1244:1256, 1705:1708] = 255
        frame[1244:1256, 1714:1719] = 255
        run.return_value.stdout = b"5"
        self.assertIsNone(charge_count(frame))
        run.return_value.stdout = b"19"
        self.assertEqual(charge_count(frame), 19)
        frame[1244:1256, 1705:1708] = 0
        run.return_value.stdout = b"5"
        self.assertEqual(charge_count(frame), 5)

    def test_rune_strip_is_not_a_second_remnant(self):
        s = Survey()
        icons = [Icon("Start", 1229, 916, 1), Icon("Remnant", 1251, 706, .99),
                 Icon("Remnant", 1055, 519, .75)]
        bar = Bar(938, 511, ("Cold", "Cyclonic", "Prismatic", "Death", "Tidal", "Moon"), 4)
        with patch("expedition.scout.analyze_frame", return_value=(
                np.zeros((1440, 2560, 3), np.uint8), icons, [], False)), \
                patch("expedition.scout.rune_bars", return_value=[bar]):
            s.process(None)
        self.assertEqual([m.pos for m in s.markers], [(1251, 706)])
        self.assertEqual(s.markers[0].offers, bar.selected)

    def test_import_preserves_manual_choice(self):
        manual = Reward("Chaos Orb", 2)
        m = Marker((1280, 700), offers=(manual,), source="Manual")
        survey = Survey([m], start=(1150, 720))
        icons = [Icon("Remnant", 1280, 700, .97), Icon("Start", 1150, 720, .95)]
        bar = Bar(1280, 460, ("Cold", "Cyclonic", "Prismatic", "Death", "Tidal", "Moon"), 4)
        frame = np.zeros((1440, 2560, 3), np.uint8)
        with patch("expedition.scout.minimap_icons", return_value=icons), \
                patch("expedition.scout.rune_bars", return_value=[bar]), \
                patch("expedition.scout.parchment", return_value=[frame[:35, :350, 0]]), \
                patch("expedition.scout.ocr_rows", return_value=bar.selected):
            survey.process(frame)
        self.assertEqual(m.offers, (manual,))
        self.assertEqual(m.source, "Manual")
        self.assertEqual(survey.unmatched, [bar.selected])

    def test_save_reload(self):
        s, settings = Survey.load(ROOT / "barren_atoll.json")
        s.markers[0].avoid = True
        s.markers[1].override = 12.5
        s.unmatched = [(Reward("Chilling Flux"),)]
        s.background = np.ones((100, 100), np.uint8)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "map.json"
            s.save(path, settings)
            loaded, restored = Survey.load(path)
        self.assertEqual(loaded.markers, s.markers)
        self.assertEqual(loaded.unmatched, s.unmatched)
        self.assertEqual(settings, restored)
        self.assertIsNone(loaded.background)
        self.assertEqual(plan(loaded.start, loaded.markers, restored, {}),
                         plan(s.start, s.markers, settings, {}))

    @unittest.skipUnless(sys.platform == "win32", "Windows capture")
    def test_auto_capture_discards_a_focus_change(self):
        from expedition.windows import ClientRect
        from expedition.capture import live_frames
        client = ClientRect(1, 0, 0, 640, 480)
        stop = Mock()
        stop.wait.side_effect = [False, False, False, True]
        stop.is_set.return_value = False
        with patch("expedition.capture.held", return_value=False), \
                patch("expedition.capture.foreground", side_effect=[None, client, None, client, client]), \
                patch("expedition.capture.time.monotonic", side_effect=[0, 0, 1, 1]), \
                patch("expedition.capture.mss.mss") as factory:
            reader = factory.return_value.__enter__.return_value
            reader.grab.side_effect = [np.zeros((2, 2, 4), np.uint8), np.ones((2, 2, 4), np.uint8)]
            frames = list(live_frames(stop, automatic=True))
            self.assertEqual(reader.grab.call_count, 2)
            self.assertEqual(len(frames), 1)
            self.assertTrue(frames[0].all())

    @unittest.skipUnless(sys.platform == "win32", "Windows capture")
    def test_second_manual_capture_can_arrive_during_processing(self):
        from expedition.capture import live_frames
        stop, second, closed = threading.Event(), threading.Event(), threading.Event()

        def capture(stop, automatic):
            try:
                yield 1
                second.set()
                yield 2
                stop.wait(3)
            finally:
                closed.set()

        with patch("expedition.capture._capture_frames", side_effect=capture):
            stream = live_frames(stop, automatic=False)
            try:
                self.assertEqual(next(stream), 1)
                self.assertTrue(second.wait(2))
                self.assertEqual(next(stream), 2)
            finally:
                stream.close()
        self.assertTrue(stop.is_set())
        self.assertTrue(closed.is_set())

    @unittest.skipUnless(sys.platform == "win32", "Windows capture")
    def test_one_capture_when_f7_held_and_no_capture_outside_game(self):
        from expedition.windows import ClientRect
        from expedition.capture import live_frames
        client = ClientRect(1, 0, 0, 640, 480)
        stop = Mock()
        stop.wait.side_effect = [False, False, False, False, True]
        stop.is_set.return_value = False
        with patch("expedition.capture.held", side_effect=[False, True, True, False, True]), \
                patch("expedition.capture.foreground", side_effect=[client, client, client, client, None]), \
                patch("expedition.capture.mss.mss") as factory:
            reader = factory.return_value.__enter__.return_value
            reader.grab.return_value = np.zeros((480, 640, 4), np.uint8)
            frames = list(live_frames(stop, automatic=False))
            self.assertEqual(len(frames), 1)
            self.assertEqual(frames[0].shape, (480, 640, 3))
            reader.grab.assert_called_once_with(client.capture_region())


if __name__ == "__main__":
    unittest.main()
