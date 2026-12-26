"""範囲のコピー、回転、反転。規則は documents/04-Rules.md の第 7 章に示す。"""

import copy

from ..errors import ToolError
from . import cells, environment, family, model

_TURN = {"north": "east", "east": "south", "south": "west", "west": "north", "pillarNE": "pillarSE", "pillarSE": "pillarSW", "pillarSW": "pillarNW", "pillarNW": "pillarNE"}
_FLIP = {
	"x": {"east": "west", "west": "east", "pillarNE": "pillarNW", "pillarNW": "pillarNE", "pillarSE": "pillarSW", "pillarSW": "pillarSE"},
	"y": {"north": "south", "south": "north", "pillarNE": "pillarSE", "pillarSE": "pillarNE", "pillarNW": "pillarSW", "pillarSW": "pillarNW"},
}


class Block:
	"""範囲から取り出した中身。座標は範囲の南西の角を 0,0 とする。"""

	def __init__(self, floor, rect, decals):
		x, y, self.width, self.height = rect
		cells.inside(floor, rect)
		self.grid = {g: [bytearray(row[x:x + self.width]) for row in floor.grid[g][y:y + self.height]] for g in model.GRIDS}
		def held(i, j):
			return x <= i < x + self.width and y <= j < y + self.height
		# 子は、最も上の親と一緒に取り出す
		self.props = [copy.deepcopy(p) if "parent" in p else {**copy.deepcopy(p), "at": [p["at"][0] - x, p["at"][1] - y]} for p, root in zip(floor.props, family.roots(floor)) if held(*root["at"])]
		self.faces = {(i - x, j - y, f): copy.deepcopy(v) for (i, j, f), v in floor.faces.items() if held(i, j)}
		self.decals = decals

	def _apply(self, size, cell, names, turn, offset, angle, mirror=False):
		"""cell は元の座標 → 新しい座標。子は親に付いて回るため、反転（mirror）のときだけ、親から見た左右を入れ替える。"""
		width, height = size
		grid = {g: [bytearray(width) for _ in range(height)] for g in model.GRIDS}
		for g, rows in self.grid.items():
			new = grid[names.get(g, g)]
			for y, row in enumerate(rows):
				for x, v in enumerate(row):
					if v or g.endswith("Turn"):
						i, j = cell(x, y)
						number = self.grid[g[:-4]][y][x] if g.endswith("Turn") else 0
						new[j][i] = turn(v) % 4 if number else 0 if g.endswith("Turn") else v
		self.grid, self.width, self.height = grid, width, height
		for p in self.props:
			x, y, z = p["offset"]
			if "parent" in p:
				if mirror:
					p.update(offset=[-x, y, z], rotation=round(-p["rotation"] % 360, 1) % 360)
				continue
			dx, dz = offset(x, z)
			decal = p["anchor"] if p["slot"] in self.decals else None
			spin = angle(p["rotation"], decal)
			if p.get("axis", "y") != "y":
				# 壁から見た角度のため、壁ごと回しても変わらない。反転では、壁の法線での向きだけが反対になる
				spin = -p["rotation"] if mirror and p["axis"] == "z" else p["rotation"]
			p.update(at=list(cell(*p["at"])), offset=[dx, y, dz], rotation=round(spin % 360, 1) % 360, anchor=names.get(p["anchor"], p["anchor"]))
		self.faces = {(*cell(x, y), names.get(f, f)): v for (x, y, f), v in self.faces.items()}

	def rotate(self):
		"""右へ 90 度。"""
		w, h = self.width, self.height
		def angle(r, decal):
			return r + 90 if decal in (None, "floor") else r - 90 if decal == "ceiling" else r
		self._apply((h, w), lambda x, y: (y, w - 1 - x), _TURN, lambda t: t + 1, lambda x, z: (z, -x), angle)

	def flip(self, axis):
		w, h = self.width, self.height
		if axis == "x":
			self._apply((w, h), lambda x, y: (w - 1 - x, y), _FLIP["x"], lambda t: 4 - t, lambda x, z: (-x, z), lambda r, decal: 360 - r, True)
		else:
			self._apply((w, h), lambda x, y: (x, h - 1 - y), _FLIP["y"], lambda t: 6 - t, lambda x, z: (x, -z), lambda r, decal: 360 - r if decal in model.WALLS else 180 - r, True)

	def translate(self, source, target, parts):
		"""番号を、置く側のフロアの同じパーツの番号に直す。なければ空いた番号に登録する。

		同じパーツで既定のアニメーションが違うときは、場所ごとの指定を加え、動きを変えない。
		"""
		def playing(entry):
			return entry.get("animation", (parts.find(entry["part"]) or {}).get("idle") or "")
		used = {k: set() for k in model.SLOTS}
		for g in model.GRIDS:
			if model.slot_of(g):
				used[model.slot_of(g)] |= {v for row in self.grid[g] for v in row if v}
		used["prop"] = {p["slot"] for p in self.props}
		tables, moves = {}, {}
		for kind, numbers in used.items():
			table = tables[kind] = {0: 0} if kind != "prop" else {}
			items = target.slots[kind]
			for n in sorted(numbers):
				entry = source.slots[kind][n]
				if target.slot(kind, n) == entry:
					table[n] = n
					continue
				keys = [model.same_part(e) for e in items]
				if entry not in items and model.same_part(entry) not in keys:
					first = 0 if kind == "prop" else 1
					free = next((i for i in range(first, model.SLOTS[kind] + 1) if target.slot(kind, i) is None), None)
					if free is None:
						raise ToolError("limit", f"コピー先の {kind} に空いた番号がありません", target.id)
					items += [None] * (free + 1 - len(items))
					items[free] = dict(entry)
				table[n] = items.index(entry) if entry in items else keys.index(model.same_part(entry))
				if playing(items[table[n]]) != playing(entry):
					moves[kind, n] = playing(entry)
		for g in model.GRIDS if moves else ():
			for y, row in enumerate(self.grid[g] if model.slot_of(g) else ()):
				for x, v in enumerate(row):
					if (model.slot_of(g), v) in moves:
						self.faces[x, y, g] = {"animation": moves[model.slot_of(g), v], **self.faces.get((x, y, g), {})}
		for g in model.GRIDS:
			if model.slot_of(g):
				self.grid[g] = [bytearray(tables[model.slot_of(g)][v] for v in row) for row in self.grid[g]]
		for p in self.props:
			if ("prop", p["slot"]) in moves:
				p.setdefault("animation", moves["prop", p["slot"]])
			p["slot"] = tables["prop"][p["slot"]]


def copy_region(source, target, parts, rect, to, rotate=0, flip=None, home=False):
	"""回転してから反転し、to を南西の角として置く。source と target は同じフロアでもよい。home は、source が、同じフロアの前の内容か。"""
	if rotate not in (0, 90, 180, 270):
		raise ToolError("value_invalid", "rotate は 0、90、180、270 のどれかにしてください")
	if flip not in (None, "x", "y"):
		raise ToolError("value_invalid", "flip は x か y にしてください")
	decals = {i for i, s in enumerate(source.slots["prop"]) if s and (parts.find(s["part"]) or {}).get("kind") == "decal"}
	block = Block(source, rect, decals)
	for _ in range(rotate // 90):
		block.rotate()
	if flip:
		block.flip(flip)
	x, y = to
	places = cells.inside(target, [x, y, block.width, block.height])
	if source is not target:
		block.translate(source, target, parts)
	lost = [0, 0]
	for i, j in places:
		a, b = cells.clear(target, i, j)
		lost = [lost[0] + a, lost[1] + b]
	zoned = source is target or home and source.environments == target.environments
	if not zoned and source.part_set == target.part_set:
		_translate_zones(block, source, target, parts)
		zoned = True
	for g in model.GRIDS:
		# 環境はパーツセットが持つため、別のセットのフロアへは写さない
		if g != "zone" or zoned:
			for j, row in enumerate(block.grid[g]):
				target.grid[g][y + j][x:x + block.width] = row
	# 置物の番号を付け直し、範囲の中の親子を保つ
	numbers = {p["id"]: i for i, p in enumerate(block.props, family.new_id(target))}
	target.props += [{**p, "id": numbers[p["id"]], **({"parent": numbers[p["parent"]]} if "parent" in p else {"at": [p["at"][0] + x, p["at"][1] + y]})} for p in block.props]
	target.faces.update({(i + x, j + y, f): v for (i, j, f), v in block.faces.items()})
	_join(target, set(places))
	return {"size": [block.width, block.height], "props": len(block.props), "faces": len(block.faces), "lostProps": lost[0], "lostFaces": lost[1]}


def _translate_zones(block, source, target, parts):
	"""環境の番号を、コピー先のフロアでの番号に直す。コピー先になければ加える。"""
	table = {}
	for row, used in zip(block.grid["zone"], block.grid["cells"]):
		for x, v in enumerate(row):
			if not used[x]:
				row[x] = 0
				continue
			if v not in table:
				items = environment.listing(target, parts)
				name = source.environments[v]
				if name in items:
					environment.enlist(target, parts, items.index(name))
				# パーツセットからなくなった環境は、基本の環境にする
				table[v] = target.environments.index(name) if name in target.environments else 0
			row[x] = table[v]


def _join(floor, places):
	"""範囲の外側のグリッドの面を、置いた側に合わせる。"""
	for x, y in places:
		for face in model.WALLS:
			to = floor.neighbour(x, y, face)
			if to is None or to in places or not floor.used(*to):
				continue
			row = floor.grid[model.OPPOSITE[face]][to[1]]
			if floor.used(x, y):
				row[to[0]] = floor.grid[face][y][x]
			elif not row[to[0]] and floor.slot("wall", 1):
				row[to[0]] = 1
