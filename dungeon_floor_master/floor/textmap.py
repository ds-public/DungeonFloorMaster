"""文字の地図。形は documents/05-Commands.md の第 2 章に示す。"""

import re

from ..errors import ToolError
from . import cells, family, model, rules

DIGITS = "0123456789ABCDEF"
LIMIT = 32
LAYERS = ("floor", "ceiling", "pillar", "zone")
_ARROWS = {"east": "><", "north": "^v"}


def _name(floor, name):
	"""パーツセットが 1 つだけなら、セット名を省く。"""
	heads = {v.partition("/")[0] for items in floor.slots.values() for s in items if s for v in (s["part"],) if not v.startswith(model.EFFECT + "/")}
	return name.partition("/")[2] if len(heads) == 1 and not name.startswith(model.EFFECT + "/") else name


def glyph(view, stairs, x, y):
	floor = view.floor
	if not floor.used(x, y):
		return "#"
	if (x, y) in stairs:
		return "U" if stairs[x, y] == "stairsUp" else "N"
	ground, ceiling = floor.grid["floor"][y][x], floor.grid["ceiling"][y][x]
	if not ground:
		return "o" if ceiling else "O"
	return "^" if not ceiling else "=" if view.bridge[ground] else "."


def border(view, x, y, face):
	"""グリッド (x, y) の東か北の境界。(文字, 手前の番号, 奥の番号)。グリッドのない側は None。"""
	floor = view.floor
	dx, dy = model.step(face)
	i, j = x + dx, y + dy
	if floor.loop["x"]:
		x, i = x % floor.width, i % floor.width
	if floor.loop["y"]:
		y, j = y % floor.height, j % floor.height
	a = floor.grid[face][y][x] if floor.used(x, y) else None
	b = floor.grid[model.OPPOSITE[face]][j][i] if floor.used(i, j) else None
	if a is None or b is None or a == b:
		return DIGITS[a or b or 0].replace("0", " "), a, b
	# 片側だけに壁がある境界は、通れる向きを示す
	if not a and view.solid[b]:
		return _ARROWS[face][0], a, b
	if not b and view.solid[a]:
		return _ARROWS[face][1], a, b
	return "*", a, b


def _scale(first, count, step):
	"""X の目盛り。上から 1 桁ずつ縦に並べる。"""
	texts = [str(i) for i in range(first, first + count)]
	size = max(map(len, texts))
	return [" " * 6 + (" " * (step - 1)).join(t.rjust(size)[k] for t in texts).rstrip() for k in range(size)]


def draw(floor, parts, rect=None, layer=None):
	"""地図の行と、下に添える説明の行。"""
	view = rules.View(floor, parts)
	if layer is not None and layer not in LAYERS:
		raise ToolError("arguments", f"layer は {'、'.join(LAYERS)} のどれかにしてください")
	x, y, w, h = area = rect or [0, 0, floor.width, floor.height]
	cells.inside(floor, area)
	if layer:
		return _layer(floor, area, layer), []
	stairs = view.stairs()
	if not rect and max(w, h) > LIMIT:
		lines = [f"{j:4d}  " + "".join(glyph(view, stairs, i, j) for i in range(w)) for j in reversed(range(h))]
		return lines + _scale(0, w, 1), ["縮小版です。壁を見るには --rect で範囲を指定してください"]
	lines, notes = [], {"one": [], "both": []}

	def line(i, j, face):
		mark, a, b = border(view, i, j, face)
		if a is not None and b is not None and a != b:
			dx, dy = model.step(face)
			near, far = (i % floor.width, j % floor.height, face, a), ((i + dx) % floor.width, (j + dy) % floor.height, model.OPPOSITE[face], b)
			texts = [f"{p},{q},{f} = {v}" for p, q, f, v in (near, far) if v]
			notes["both" if a and b else "one"].append("、".join(texts))
		return mark
	for j in reversed(range(y, y + h)):
		lines.append("     +" + "+".join(line(i, j, "north") for i in range(x, x + w)) + "+")
		lines.append(f"{j:4d} " + "".join(line(i - 1, j, "east") + glyph(view, stairs, i, j) for i in range(x, x + w)) + line(x + w - 1, j, "east"))
	lines.append("     +" + "+".join(line(i, y - 1, "north") for i in range(x, x + w)) + "+")
	return [t.rstrip() for t in lines] + _scale(x, w, 2), _legend(view, area, notes)


def _base(prop):
	"""置物の基準。"""
	return f"id {prop['parent']} の子" + (f"（{prop['mount']}）" if "mount" in prop else "") if "parent" in prop else prop["anchor"]


def _legend(view, area, notes):
	floor, (x, y, w, h) = view.floor, area
	def held(i, j):
		return x <= i < x + w and y <= j < y + h
	names = []
	for i, s in enumerate(floor.slots["wall"]):
		if s:
			label = "（扉）" if "door" in s else "" if view.solid[i] else "（アーチ）"
			names.append(f"{DIGITS[i]} = {_name(floor, s['part'])}{label}")
	out = ["壁: " + ("、".join(names) or "なし")]
	out += ["片側だけ: " + ("、".join(dict.fromkeys(notes["one"])) or "なし"), "両側で異なる: " + ("、".join(dict.fromkeys(notes["both"])) or "なし")]
	count = {}
	for p, root in zip(floor.props, family.roots(floor)):
		i, j = root["at"]
		index = count[i, j] = count.get((i, j), -1) + 1
		if held(i, j):
			out.append(f"置物: {i},{j} の {index} 番目 {_name(floor, floor.slots['prop'][p['slot']]['part'])}（id {p['id']}）、{_base(p)}、回転 {p['rotation']}{'（' + p['axis'].upper() + ' 軸）' if 'axis' in p else ''}" + (f"、アニメーション {p['animation'] or 'なし'}" if "animation" in p else ""))
	for (i, j, place), v in sorted(floor.faces.items(), key=lambda f: (f[0][1], f[0][0], model.PLACES.index(f[0][2]))):
		if held(i, j):
			texts = [{True: "通れる", False: "通れない"}[v["passable"]]] if "passable" in v else []
			texts += [f"アニメーション {v['animation'] or 'なし'}"] if "animation" in v else []
			texts += [f"{k} = {str(a).lower() if isinstance(a, bool) else a}" for k, a in v.get("attributes", {}).items()]
			out.append(f"指定: {i},{j},{place} " + "、".join(texts))
	return out


def _layer(floor, area, layer):
	x, y, w, h = area
	if layer == "pillar":
		lines = []
		for cy in reversed(range(y, y + h + 1)):
			row = ""
			for cx in range(x, x + w + 1):
				found = {floor.grid[p][j][i] for i, j, p in rules.around(floor, cx, cy)}
				row += ("*" if len(found) > 1 else DIGITS[found.pop()].replace("0", ".") if found else " ") + " "
			lines.append(f"{cy:4d}  {row}".rstrip())
		return lines + _scale(x, w + 1, 2)
	turn = floor.grid.get(layer + "Turn")
	def text(i, j):
		number = DIGITS[floor.grid[layer][j][i]]
		return number + (str(turn[j][i]) if turn else "")
	step = 3 if turn else 2
	return [f"{j:4d}  " + " ".join(text(i, j) for i in range(x, x + w)) for j in reversed(range(y, y + h))] + _scale(x, w, step)


#-----------------------------------------------------------
# 読み取り

def _invalid(message, line=None):
	raise ToolError("map_invalid", message + (f": {line}" if line is not None else ""))


def parse(text):
	"""(X, Y, 幅, 高さ, グリッドの行, 縦の境界の行, 横の境界の行)。行は南から並べる。目盛りがなければ X と Y は None。"""
	lines = [t.rstrip() for t in text.replace("\r\n", "\n").split("\n")]
	marks = [i for i, t in enumerate(lines) if t.startswith("     +")]
	if len(marks) < 2:
		_invalid("地図が見つかりません。境界の行は、5 文字の空白の後に + で始めてください")
	first, last = marks[0], marks[-1]
	if marks != list(range(first, last + 1, 2)):
		_invalid("境界の行とグリッドの行を、交互に並べてください")
	width = max((len(lines[i]) - 5) // 2 for i in marks)
	rows, numbers = [], []
	for i in range(first, last + 1):
		line = lines[i][5:].ljust(2 * width + 1)
		if len(line) > 2 * width + 1:
			_invalid("行の長さが、ほかの行と合いません", lines[i])
		if (i - first) % 2 == 0:
			if set(line[::2]) != {"+"} or not set(line[1::2]) <= set(" *^v" + DIGITS[1:]):
				_invalid("境界の行を読めません", lines[i])
			rows.append(line[1::2])
		else:
			if not re.fullmatch(r"[.=#o^OUN]*", line[1::2]) or not set(line[::2]) <= set(" *<>" + DIGITS[1:]):
				_invalid("グリッドの行を読めません", lines[i])
			label = lines[i][:5].strip()
			if label and not label.isdigit():
				_invalid("Y の目盛りを読めません", lines[i])
			numbers.append(int(label) if label else None)
			rows.append((line[1::2], line[::2]))
	height = len(numbers)
	edges, inner = rows[::2][::-1], rows[1::2][::-1]
	y = numbers[-1]
	if y is not None and numbers != list(range(y + height - 1, y - 1, -1)):
		_invalid("Y の目盛りが、1 ずつ減っていません")
	digits = []
	for t in lines[last + 1:]:
		if not re.fullmatch(r" {6}[ \d]*\d", t):
			break
		digits.append(t[6:].ljust(2 * width))
	x = None
	if digits:
		texts = ["".join(d[2 * i] for d in digits).strip() for i in range(width)]
		if not all(t.isdigit() for t in texts) or [int(t) for t in texts] != list(range(int(texts[0]), int(texts[0]) + width)):
			_invalid("X の目盛りを読めません")
		x = int(texts[0])
	return x, y, width, height, [c for c, _ in inner], [b for _, b in inner], edges


def paint(floor, parts, map, at=None):
	"""地図からグリッドと壁を置き換える。"""
	x, y, w, h, body, vertical, horizontal = parse(map)
	if at:
		x, y = at
	if x is None or y is None:
		_invalid("置く場所が分かりません。目盛りを書くか、at で南西の角を指定してください")
	cells.inside(floor, [x, y, w, h])
	view = rules.View(floor, parts)
	before = {g: [bytes(r) for r in floor.grid[g]] for g in model.GRIDS}
	stairs, lost = view.stairs(), [0, 0]
	bridge = next((i for i, b in enumerate(view.bridge) if b), None)
	for j in range(h):
		for i in range(w):
			mark, cx, cy = body[j][i], x + i, y + j
			if mark in "UN":
				if stairs.get((cx, cy)) != ("stairsUp" if mark == "U" else "stairsDown"):
					_invalid(f"{cx},{cy} の {mark} は今の階段と合いません。階段は dfm stairs add で置いてください")
				continue
			if mark == "#":
				if floor.used(cx, cy):
					a, b = cells.clear(floor, cx, cy)
					lost = [lost[0] + a, lost[1] + b]
				continue
			floor.grid["cells"][cy][cx] = 1
			ground, ceiling = floor.grid["floor"][cy][cx], floor.grid["ceiling"][cy][cx]
			if mark in "oO":
				cells.surface(floor, parts, "floor", [cx, cy, 1, 1], 0)
			elif mark == "=":
				if bridge is None:
					raise ToolError("slot_undefined", "橋がスロットに登録されていません", floor.id)
				floor.grid["floor"][cy][cx] = ground if ground and view.bridge[ground] else bridge
			elif not ground or view.bridge[ground] and mark == ".":
				floor.grid["floor"][cy][cx] = cells.registered(floor, "floor", 1)
			if mark in "^O":
				cells.surface(floor, parts, "ceiling", [cx, cy, 1, 1], 0)
			elif not ceiling and mark in ".o=":
				floor.grid["ceiling"][cy][cx] = cells.registered(floor, "ceiling", 1)

	def put(cx, cy, face, mark):
		"""(cx, cy) は境界の西か南のグリッド。フロアの外のこともある。"""
		here = (cx, cy) if floor.inside(cx, cy) else None
		if here is None and (floor.loop["x"] and face == "east" or floor.loop["y"] and face == "north"):
			here = (cx % floor.width, cy % floor.height)
		dx, dy = model.step(face)
		there = floor.neighbour(*here, face) if here else (cx + dx, cy + dy)
		sides = [(here, face), (there, model.OPPOSITE[face])]
		if mark == "*":
			return
		if mark in "<>v^":
			if not all(c and floor.used(*c) for c, _ in sides):
				_invalid(f"{cx},{cy},{face} の {mark} は、両側が使うグリッドの境界にだけ書けます")
			# 通れる向きの、出る側が 0、反対側が壁
			blank = 0 if mark in ">^" else 1
			wall_cell, wall_face = sides[1 - blank]
			free_cell, free_face = sides[blank]
			now = floor.grid[wall_face][wall_cell[1]][wall_cell[0]]
			floor.grid[wall_face][wall_cell[1]][wall_cell[0]] = now if now and view.solid[now] else cells.registered(floor, "wall", 1)
			floor.grid[free_face][free_cell[1]][free_cell[0]] = 0
			return
		number = 0 if mark == " " else cells.registered(floor, "wall", DIGITS.index(mark))
		for c, f in sides:
			if c and floor.used(*c):
				floor.grid[f][c[1]][c[0]] = number
	for j in range(h):
		for i in range(w + 1):
			put(x + i - 1, y + j, "east", vertical[j][i])
	for j in range(h + 1):
		for i in range(w):
			put(x + i, y + j - 1, "north", horizontal[j][i])
	return {"rect": [x, y, w, h], "changed": cells.counted(floor, before), "lostProps": lost[0], "lostFaces": lost[1]}
