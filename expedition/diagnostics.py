"""Check the installed copy without connecting to a network or capturing the desktop."""
import sys
import tempfile
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .app import Planner
from .capture import ClientRect
from .overlay import render_overlay
from .planner import CHESTS, HIGH, MID, Marker, Settings, currency_counts, plan
from .render import export_screenshot
from .rewards import ROOT
from .scout import Survey
from .terrain import Terrain
from .vision import charge_count, ocr_rows, tesseract


def self_test(root):
    if getattr(sys, "frozen", False):
        assert Path(tesseract()).parent == ROOT / "ocr"
        assert (ROOT / "planner.ico").is_file()
    app = Planner(root)
    assert app.update_button.cget("text") == "Check for updates"
    app.update_button.invoke()
    assert "installed Windows app" in app.status.cget("text")
    assert str(app.overlay_button["state"]) == "disabled"
    assert app.mode.get() == app.defaults.mode
    assert tuple(app.choice["values"]) == (CHESTS, MID, HIGH)
    assert app.ground.cget("text") == "Terrain"
    app.mode.set(MID)
    app.set_busy("Recording")
    assert app.record.cget("text") == "Stop recording" and "Start scouting" in app.solve.cget("text")
    app.record.invoke()
    assert app.stop.is_set() and app.after_scan is None
    app.set_busy()
    app.mode.set(app.defaults.mode)
    ground = Terrain(np.ones((100, 160), np.uint8), (0, 0))
    ground.paint((75, 0), (75, 75), 8, False)
    target = Marker((140, 50), "Gold")
    detour = plan((12, 45), [target], Settings(7, 45, 10, terrain=ground), {})
    assert detour.score == 3.5 and any(y > 75 for x, y in detour.centers)
    app.detonator.invoke()
    assert app.start_action == "manual"
    app.set_detonator((15, 24))
    assert app.survey.start == (15, 24) and app.start_action is None
    markers = [Marker((-9, 0), "Gold"), Marker((9, 0), slots=("Power",), crown=0),
               Marker((19, 0), "Flag"), Marker((0, 9), value_ex=20)]
    for mode, hits in ((CHESTS, {0}), (HIGH, {1, 2}), (MID, {3})):
        assert mode in app.choice["values"]
        route = plan((0, 0), markers, Settings(2, 10, 1, mode), {})
        assert set(route.choices) == hits
        if mode == CHESTS:
            assert route.score == 3.5
    app.screenshot_example()
    root.update()
    assert app.route.remnants == 13
    app.wall_button.invoke()
    assert app.drawing
    app.toggle_walls()
    assert not app.drawing and app.route.remnants == 13
    assert app.mode.get() == HIGH
    assert any("Opulent" in p.inherited and p.size >= 7 for p in app.route.choices.values())
    app.overlay_button.invoke()
    assert app.overlay.enabled and app.overlay.route is app.route
    card, x, y = render_overlay((1920, 1080), app.survey, app.route, 40)
    assert card.mode == "RGBA" and card.width + x < 1920 and card.height + y < 1080
    app.overlay_button.invoke()
    assert not app.overlay.enabled
    assert app.route.net_profit is not None
    assert currency_counts(app.survey.markers, app.route)["Gold"] == (2, 2)
    app.wall_button.invoke()
    x, y = map(round, app.survey.start)
    app.change_walls((((x+60, y-35), (x+60, y+35)),))
    assert app.route is None and not app.settings().terrain.clear((x, y), (x+100, y))
    app.undo_wall.invoke()
    assert not app.survey.walls
    app.toggle_walls()
    assert ClientRect(1, 0, 0, 640, 480).capture_region()["width"] == 640
    survey, settings = Survey.load(ROOT / "barren_atoll.json")
    route = plan(survey.start, survey.markers, settings, {})
    assert route.net_profit > 0
    assert route.remnants == 6

    line = Image.new("L", (420, 46), 230)
    ImageDraw.Draw(line).text((12, 4), "1x Chilling Flux", font=ImageFont.truetype("segoeui.ttf", 28), fill=15)
    offer, = ocr_rows([np.full_like(line, 255), np.asarray(line)])
    assert offer.name == "Chilling Flux" and offer.row == 2
    names = ("Unique Ring", "Unique Belt", "Unique Amulet")
    rows = []
    for name in names:
        line = Image.new("L", (477, 44), 205)
        draw = ImageDraw.Draw(line)
        draw.rectangle((0, 3, 40, 40), fill=15)
        draw.text((470, 22), name, font=ImageFont.truetype("segoeui.ttf", 28), fill=15, anchor="rm")
        rows.append(np.asarray(line))
    offers = ocr_rows(rows)
    assert [(o.row, o.name) for o in offers] == list(enumerate(names, 1))
    assert offers[1].runes[1] == "Bond"
    box = Image.new("RGB", (50, 34))
    ImageDraw.Draw(box).text((25, 16), "19", font=ImageFont.truetype("segoeuib.ttf", 18),
                             fill="white", anchor="mm")
    frame = np.zeros((1440, 2560, 3), np.uint8)
    frame[1234:1268, 1689:1739] = np.asarray(box)
    assert charge_count(frame) == 19
    survey.background = frame
    with tempfile.TemporaryDirectory() as directory:
        image = Path(directory) / "route.png"
        export_screenshot(image, survey, route, settings)
        assert cv.imdecode(np.fromfile(image, np.uint8), cv.IMREAD_COLOR).shape == frame.shape
        video = str(Path(directory) / "sample.avi")
        writer = cv.VideoWriter(video, cv.VideoWriter_fourcc(*"MJPG"), 2, (320, 240))
        try:
            writer.write(frame[:240, :320].copy())
        finally:
            writer.release()
        reader = cv.VideoCapture(video)
        try:
            assert reader.read()[0]
        finally:
            reader.release()
