"""ライトモードとダークモード、チェックボックスの枠。"""

import pytest
from test_gui import app, gui, made, parts, root, template  # noqa: F401

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QStyle

from dungeon_floor_master.gui import theme


@pytest.fixture(autouse=True)
def back(app):  # noqa: F811
	old = app.palette()
	yield
	theme.apply(theme.DEFAULT)
	app.setPalette(old)


def contrast(a, b):
	"""WCAG の明暗比。"""
	def light(c):
		parts = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in QColor(c).getRgbF()[:3]]
		return sum(v * k for v, k in zip(parts, (.2126, .7152, .0722)))
	x, y = sorted((light(a), light(b)), reverse=True)
	return (x + .05) / (y + .05)


@pytest.mark.parametrize("name", theme.PALETTES)
def test_readable(name):
	colors, palette = theme.COLORS[name], theme.PALETTES[name]
	assert palette.keys() == theme.PALETTES["dark"].keys() and colors.keys() == theme.COLORS["dark"].keys()
	for key in ("weak", "notice", "bad", "good", "frame"):
		assert contrast(colors[key], palette["Window"]) > 4.5, key
	assert contrast(colors["scale"], colors["ruler"]) > 4.5
	for front, ground in (("WindowText", "Window"), ("Text", "Base"), ("ButtonText", "Button"), ("HighlightedText", "Highlight")):
		assert contrast(palette[front], palette[ground]) > 4.5, front


def test_switch(gui):  # noqa: F811
	kept = []
	gui.keep_theme = kept.append
	for name in ("light", "dark", "light"):
		gui.theme_actions[name].trigger()
		assert [k for k, a in gui.theme_actions.items() if a.isChecked()] == [name] and theme.current() == name
		assert QApplication.palette().color(QPalette.ColorRole.Window) == QColor(theme.PALETTES[name]["Window"])
		# すでにある部品の文字の色も変わる
		assert theme.COLORS[name]["weak"] in gui.tip.styleSheet()
		assert gui.count.styleSheet().split()[1].strip(";") in theme.COLORS[name].values()
	assert kept == ["light", "dark", "light"]
	theme.apply("?")
	assert theme.current() == theme.DEFAULT


@pytest.mark.parametrize("name", theme.PALETTES)
def test_check_box_has_frame(app, name):  # noqa: F811
	"""印の有無によらず、周りの色と見分けられる枠がある。"""
	theme.apply(name)
	flag = QStyle.StateFlag
	seen = []
	for state in (flag.State_Enabled, flag.State_Enabled | flag.State_On):
		image = QImage(26, 26, QImage.Format.Format_RGB32)
		image.fill(QColor(theme.PALETTES[name]["Window"]))
		painter = QPainter(image)
		theme.check_box(painter, QRectF(3, 3, 20, 20), state, app.palette())
		painter.end()
		row = [image.pixelColor(x, 12) for x in range(9)]
		assert max(contrast(c, theme.PALETTES[name]["Window"]) for c in row) > 4.5
		seen.append(image)
	assert seen[0] != seen[1]
