"""2D の地図画像。北が上。"""

import math

from PIL import Image, ImageDraw, ImageFont

from ..errors import ToolError
from ..floor import cells, model

PAPER, ROCK, GROUND, PIT, GRID, INK = "#F6F1E4", "#CFC7B4", "#FFFDF6", "#3A3F4A", "#DDD5C3", "#2B2A28"
DOOR, ARCH, PILLAR, PROP, OPEN, MARK = "#A0561E", "#6C8F3C", "#5B5348", "#1F6FB2", "#9CC7E8", "#C0392B"
BRIDGE = "#C9A66B"
PARTICLE = "#C2410C"
ZONES = ("#4A90D9", "#D0453A", "#58A55C", "#B07CC6", "#E0A030", "#2FA9A0", "#8A6D3B", "#D86FA0")
MARGIN, LIMIT = 28, 8192


def draw(view, rect=None, size=0):
	floor = view.floor
	x0, y0, w, h = rect or [0, 0, floor.width, floor.height]
	cells.inside(floor, [x0, y0, w, h])
	size = size or max(12, min(48, 1600 // max(w, h)))
	if not 8 <= size <= 128 or max(w, h) * size > LIMIT:
		raise ToolError("value_invalid", f"1 グリッドは 8～128 画素で、画像の一辺が {LIMIT} 画素に収まるようにしてください")
	image = Image.new("RGB", (w * size + 2 * MARGIN, h * size + 2 * MARGIN), PAPER)
	pen, font = ImageDraw.Draw(image, "RGBA"), ImageFont.load_default(max(9, min(13, size // 2)))
	stairs = view.stairs()

	def corner(x, y):
		"""フロアの座標（角）→ 画素。"""
		return MARGIN + (x - x0) * size, MARGIN + (y0 + h - y) * size
	cells_in = [(x, y) for y in range(y0, y0 + h) for x in range(x0, x0 + w)]
	for x, y in cells_in:
		_cell(pen, view, x, y, corner(x, y + 1), size, stairs.get((x, y)))
	for x, y in cells_in:
		if floor.used(x, y):
			for face in model.WALLS:
				_wall(pen, view, x, y, face, corner, size)
	r = max(2, size // 9)
	for x, y in cells_in:
		for pillar in model.PILLARS:
			if floor.grid[pillar][y][x]:
				px, py = corner(x + pillar.endswith("E"), y + (pillar[6] == "N"))
				pen.rectangle((px - r, py - r, px + r, py + r), fill=PILLAR)
	for p in view.flat:
		if x0 <= p["at"][0] < x0 + w and y0 <= p["at"][1] < y0 + h and view.props[p["slot"]] not in ("stairsUp", "stairsDown"):
			_prop(pen, p, corner, size, font, PARTICLE if view.props[p["slot"]] == "particle" else PROP)
	every = 1 if size >= 20 else 5 if size >= 9 else 10
	for x in range(x0, x0 + w):
		if x % every == 0:
			px, _ = corner(x, y0)
			for py in (MARGIN // 2, MARGIN + h * size + MARGIN // 2):
				pen.text((px + size / 2, py), str(x), INK, font, anchor="mm")
	for y in range(y0, y0 + h):
		if y % every == 0:
			_, py = corner(x0, y)
			for px in (MARGIN // 2, MARGIN + w * size + MARGIN // 2):
				pen.text((px, py - size / 2), str(y), INK, font, anchor="mm")
	return image


def _cell(pen, view, x, y, at, size, stairs):
	floor, (px, py) = view.floor, at
	box = (px, py, px + size, py + size)
	if not floor.used(x, y):
		pen.rectangle(box, fill=ROCK)
		return
	ground = floor.grid["floor"][y][x]
	pen.rectangle(box, fill=PIT if not ground else GROUND, outline=GRID)
	if ground and view.bridge[ground]:
		turned = floor.grid["floorTurn"][y][x] % 2
		inset = size // 4
		pen.rectangle(box, fill=PIT)
		pen.rectangle((px, py + inset, px + size, py + size - inset) if turned else (px + inset, py, px + size - inset, py + size), fill=BRIDGE)
	elif ground > 1:
		pen.rectangle((px + size * .3, py + size * .3, px + size * .7, py + size * .7), outline="#C8B98F")
	zone = floor.grid["zone"][y][x]
	if zone:
		color = ZONES[(zone - 1) % len(ZONES)]
		pen.rectangle(box, fill=color + "38")
	if not floor.grid["ceiling"][y][x]:
		pen.rectangle((px + 3, py + 3, px + size - 3, py + size - 3), outline=OPEN, width=max(1, size // 16))
	if stairs:
		_stairs(pen, view, x, y, px, py, size, stairs)


def _stairs(pen, view, x, y, px, py, size, kind):
	"""進む向きに細くなる段で示す。"""
	angle = next(p["rotation"] for p in view.floor.props if p.get("at") == [x, y] and view.props[p["slot"]] == kind)
	color = "#F2D27A" if kind == "stairsDown" else "#C77B30"
	dx, dy = math.sin(math.radians(angle)), -math.cos(math.radians(angle))
	cx, cy = px + size / 2, py + size / 2
	for i in range(5):
		t, half = (i - 2) * size * .16, size * (.34 - .05 * i)
		mx, my = cx + dx * t, cy + dy * t
		pen.line((mx - dy * half, my + dx * half, mx + dy * half, my - dx * half), fill=color, width=max(2, size // 12))


def _wall(pen, view, x, y, face, corner, size):
	"""グリッドの内側に寄せて描き、片側だけの壁も見分けられるようにする。"""
	floor = view.floor
	number = floor.grid[face][y][x]
	passable = floor.faces.get((x, y, face), {}).get("passable")
	left, top = corner(x, y + 1)
	right, bottom = left + size, top + size
	thick = max(2, size // 12)
	def bar(a, b, depth, fill):
		"""境界に沿って a～b（割合）、内側へ depth 画素の帯。"""
		return {
			"north": (left + size * a, top, left + size * b, top + depth), "south": (left + size * a, bottom - depth, left + size * b, bottom),
			"west": (left, top + size * a, left + depth, top + size * b), "east": (right - depth, top + size * a, right, top + size * b),
		}[face], fill
	bars = []
	if number:
		entry = floor.slots["wall"][number]
		if view.solid[number]:
			bars = [bar(0, 1, thick, INK if number == 1 else ("#6A3D7C", "#2F5D62", "#7A4B2A")[number % 3])]
		else:
			bars = [bar(0, .25, thick, INK), bar(.75, 1, thick, INK), bar(.25, .75, thick * 1.6 if "door" in entry else thick, DOOR if "door" in entry else ARCH)]
	if passable is not None:
		bars.append(bar(.4, .6, thick * 2, "#2E9E4F" if passable else MARK))
	for box, fill in bars:
		pen.rectangle(box, fill=fill)


def _prop(pen, prop, corner, size, font, color):
	x, y = prop["at"]
	dx, dy = model.step(prop["anchor"]) if prop["anchor"] in model.WALLS else (0, 0)
	u = min(1, max(0, .5 + dx / 2 + prop["offset"][0] / 5))
	v = min(1, max(0, .5 + dy / 2 + prop["offset"][2] / 5))
	px, py = corner(x + u, y + v)
	r = max(2, size / 9)
	pen.ellipse((px - r, py - r, px + r, py + r), fill=color)
	if size >= 24:
		# 台座に付けた炎の番号が、台座の番号と重ならないようにする
		pen.text((px + r + 1, py - (r * 2.4 if color == PARTICLE else 0)), str(prop["slot"]), color, font, anchor="lm")


def label(image, marks):
	"""エフェクトの名前を、プレビューの画像に書き込む。marks は (名前, 位置)。"""
	pen, font = ImageDraw.Draw(image, "RGBA"), ImageFont.load_default(max(10, image.height // 40))
	for text, x, y in marks:
		at = x * image.width, y * image.height - 4
		pen.rectangle(pen.textbbox(at, text, font, anchor="mb"), (0, 0, 0, 150))
		pen.text(at, text, (255, 200, 90), font, anchor="mb")
