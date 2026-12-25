"""通行、柱、階段など、フロアとパーツの情報から決まること。"""

import functools
import math

from . import family, model

SURFACE = 0.25		# parts.json に surface がない場合の、境界から壁の表面までの距離（m）
DECAL_GAP = 0.01	# 表面と重なってちらつかないための隙間（m）

# 角 (x, y) を囲むグリッド。(x のずれ, y のずれ, そのグリッドから見た柱の場所)。角 (x, y) はグリッド (x, y) の南西の角とする
AROUND = ((0, 0, "pillarSW"), (0, -1, "pillarNW"), (-1, 0, "pillarSE"), (-1, -1, "pillarNE"))


def kind_of(parts, name):
	"""パーツの種類。見つからない階段は名前から決め、パーツができる前でも編集できるようにする。"""
	found = parts.find(name)
	if found:
		return found["kind"]
	tail = name.partition("/")[2]
	return "stairsUp" if tail.startswith("stairs_up") else "stairsDown" if tail.startswith("stairs_down") else None


def see_through(parts, name):
	"""下が見える床（橋）か。側面を持つ床が 1 つもないセットでは、判定できないため普通の床とする。"""
	head, _, tail = name.partition("/")
	found = parts.find(name)
	if not found:
		return tail.startswith("bridge")
	return "side" not in found and any("side" in p for p in parts.sets[head].values() if p["kind"] == "floor")


def scatter(x, y, seed):
	"""グリッドの位置から決まる 32 ビットの値。ゲームでも同じ計算をする（documents/09-Deploy.md）。"""
	mask = 0xFFFFFFFF
	h = (x * 73856093 & mask) ^ (y * 19349663 & mask) ^ (seed * 83492791 & mask)
	for _ in range(2):
		h = ((h ^ h >> 16) * 0x45D9F3B) & mask
	return h ^ h >> 16


def outside(floor, x, y):
	"""外側のグリッドに置く床の (番号, 右回りの回転)。指定がないか、使うグリッドなら None。"""
	if not floor.outside or floor.used(x, y):
		return None
	h, weights = scatter(x, y, floor.outside["seed"]), sorted((int(k), v) for k, v in floor.outside["weights"].items())
	at = h % sum(v for _, v in weights)
	for number, weight in weights:
		if at < weight:
			return number, h >> 24 & 3
		at -= weight


def side_of(parts, name):
	"""床のパーツの、穴の側面。なければ None。"""
	side = (parts.find(name) or {}).get("side")
	return side and f"{name.partition('/')[0]}/{side}"


class View:
	"""スロットの番号ごとの性質をまとめ、グリッドごとの計算を速くする。"""

	def __init__(self, floor, parts):
		self.floor, self.parts = floor, parts
		walls = [None if s is None else kind_of(parts, s["part"]) for s in floor.slots["wall"]]
		self.solid = [s is not None and "door" not in s and k != "openingArch" for s, k in zip(floor.slots["wall"], walls)]
		self.doors = [s is not None and "door" in s for s in floor.slots["wall"]]
		self.kinds = [None if s is None else "doorWall" if "door" in s else k if k == "openingArch" else "wall" for s, k in zip(floor.slots["wall"], walls)]
		self.arches = {i for i, k in enumerate(self.kinds) if k == "openingArch"}
		self.surface = [0 if s is None else (parts.find(s["part"]) or {}).get("surface", SURFACE) for s in floor.slots["wall"]]
		self.bridge = [s is not None and see_through(parts, s["part"]) for s in floor.slots["floor"]]
		self.sides = [s and side_of(parts, s["part"]) for s in floor.slots["floor"]]
		# 上が見える天井（格子など）
		self.airy = [s is not None and (parts.find(s["part"]) or {}).get("openAbove", False) for s in floor.slots["ceiling"]]
		self.props = [None if s is None else "effect" if s["part"].startswith(model.EFFECT + "/") else kind_of(parts, s["part"]) for s in floor.slots["prop"]]

	@functools.cached_property
	def flat(self):
		"""親子を解消した置物。並びは props と同じ。"""
		return family.flat(self)

	def playing(self, entry, own=None):
		"""再生するアニメーションの名前。場所か置物の指定、スロットの指定、パーツの既定の順に決め、再生しなければ None。"""
		name = entry.get("animation") if own is None else own
		if name is None:
			name = (self.parts.find(entry["part"]) or {}).get("idle")
		return name or None

	def stairs(self):
		"""階段のあるグリッド → stairsUp か stairsDown。"""
		return {tuple(p["at"]): self.props[p["slot"]] for p in self.floor.props if "at" in p and self.props[p["slot"]] in ("stairsUp", "stairsDown")}

	def open(self, x, y, face):
		"""その面を通り抜けられるか。隣のグリッドは見ない。"""
		value = self.floor.faces.get((x, y, face), {}).get("passable")
		return not self.solid[self.floor.grid[face][y][x]] if value is None else value

	def door(self, x, y, face):
		"""その面に扉があるか。使わないグリッドには面がない。"""
		return self.doors[self.floor.grid[face][y][x]]

	def edge(self, x, y, face):
		"""境界の名前 (x, y, 場所)。どちらのグリッドから見ても同じになる。"""
		if face in ("south", "west"):
			to = self.floor.neighbour(x, y, face)
			if to:
				return *to, model.OPPOSITE[face]
		return x, y, face

	def clear(self, x, y, face, opened=()):
		"""光と視線が、その面を抜けるか。「なし」、アーチ、開いた扉なら抜ける。passable は見ない。opened は開いた扉の境界。"""
		number = self.floor.grid[face][y][x]
		return not number or number in self.arches or self.doors[number] and self.edge(x, y, face) in opened

	def move(self, x, y, face, ghost=False):
		"""移動した先のグリッド。移動できなければ None。ghost は壁抜け。"""
		to = self.floor.neighbour(x, y, face)
		if to is None or ghost:
			return to
		if not self.open(x, y, face) or not self.floor.used(*to) or not self.floor.grid["floor"][to[1]][to[0]]:
			return None
		return to


def around(floor, cx, cy):
	"""角を囲む、使うグリッド。[(x, y, 柱の場所)]。"""
	out = []
	for dx, dy, pillar in AROUND:
		x, y = cx + dx, cy + dy
		if floor.loop["x"]:
			x %= floor.width
		if floor.loop["y"]:
			y %= floor.height
		if floor.used(x, y):
			out.append((x, y, pillar))
	return out


def corners(floor, rect=None):
	"""範囲に含まれる角。loop で同じになる角は 1 度だけ返す。"""
	x, y, w, h = rect or (0, 0, floor.width, floor.height)
	xs = [i for i in range(x, x + w + 1) if not (floor.loop["x"] and i == floor.width and x == 0)]
	ys = [i for i in range(y, y + h + 1) if not (floor.loop["y"] and i == floor.height and y == 0)]
	return [(i, j) for j in ys for i in xs]


def walls_at(floor, cx, cy, numbers=None):
	"""角から北、東、南、西へ伸びる境界に、壁などがあるか。numbers を指定すると、その番号だけを数える。"""
	cells = {pillar: (x, y) for x, y, pillar in around(floor, cx, cy)}
	def has(*sides):
		found = [floor.grid[f][cells[p][1]][cells[p][0]] for p, f in sides if p in cells]
		return any(found) if numbers is None else any(n in numbers for n in found)
	return (
		has(("pillarSE", "east"), ("pillarSW", "west")), has(("pillarSW", "south"), ("pillarNW", "north")),
		has(("pillarNE", "east"), ("pillarNW", "west")), has(("pillarSE", "south"), ("pillarNE", "north")),
	)


# 直角に 2 つの壁がある角 → L 字の内側にあるグリッドから見た柱の場所
_INNER = {(True, True, False, False): "pillarSW", (False, True, True, False): "pillarNW", (False, False, True, True): "pillarNE", (True, False, False, True): "pillarSE"}


def needs_pillar(floor, cx, cy, arches=()):
	"""壁の端、外側が見える L 字の角、通路のアーチの端のどれかか。arches はアーチの番号。"""
	cells = around(floor, cx, cy)
	if not cells:
		return False
	# アーチは角まで届かないため、隣の壁の断面を隠せない
	if arches and any(walls_at(floor, cx, cy, arches)):
		return True
	walls = walls_at(floor, cx, cy)
	inner = _INNER.get(walls)
	return sum(walls) == 1 or inner is not None and any(p != inner for _, _, p in cells)


def unreachable(view):
	"""行き来できる最も広い区画から、歩いて行けないグリッド。穴は除く。"""
	floor = view.floor
	nodes = [(x, y) for y in range(floor.height) for x in range(floor.width) if floor.used(x, y) and floor.grid["floor"][y][x]]
	ahead = {n: [t for t in (view.move(*n, f) for f in model.WALLS) if t] for n in nodes}
	back = {n: [] for n in nodes}
	for n, targets in ahead.items():
		for t in targets:
			back[t].append(n)
	order, seen = [], set()
	for n in nodes:
		stack = [(n, iter(ahead[n]))] if n not in seen else []
		seen.add(n)
		while stack:
			top, rest = stack[-1]
			new = next((t for t in rest if t not in seen), None)
			if new is None:
				order.append(top)
				stack.pop()
			else:
				seen.add(new)
				stack.append((new, iter(ahead[new])))
	best, seen = set(), set()
	for n in reversed(order):
		if n not in seen:
			group = _spread([n], back, seen)
			best = group if len(group) > len(best) else best
	reached = _spread(best, ahead, set())
	return [n for n in nodes if n not in reached]


def _spread(start, links, seen):
	found, queue = set(start), list(start)
	seen |= found
	while queue:
		for t in links[queue.pop()]:
			if t not in seen:
				seen.add(t)
				found.add(t)
				queue.append(t)
	return found


def lit(view, x, y, steps, opened=()):
	"""グリッド (x, y) の光が届くグリッドの、(x のずれ, y のずれ)。dungeon_kit の Grid.lit と同じ決まりで求める。

	loop の続きでも使えるよう、ずれで返す。
	"""
	found, edge = {(0, 0)}, [(0, 0, x, y)]
	for step in range(1, steps + 1):
		nexts = []
		for dx, dy, cx, cy in edge:
			for face in model.WALLS:
				i, j = model.step(face)
				at = dx + i, dy + j
				# 遠回りしないと届かないグリッドは除く
				if at in found or abs(at[0]) + abs(at[1]) != step or not view.clear(cx, cy, face, opened):
					continue
				to = view.floor.neighbour(cx, cy, face)
				if to and view.floor.used(*to):
					found.add(at)
					nexts.append((*at, *to))
		edge = nexts
	return found


def sees(view, start, end, opened=()):
	"""上から見て、2 つの位置の間に壁や閉じた扉がないか。位置はグリッドを単位とし、グリッドの中心を整数とする。"""
	delta = [b - a for a, b in zip(start, end)]
	crossings = []
	for axis in (0, 1):
		low, high = sorted((start[axis], end[axis]))
		for line in range(math.floor(low + .5), math.floor(high + .5)):
			crossings.append(((line + .5 - start[axis]) / delta[axis], axis))
	cell = [math.floor(v + .5) for v in start]
	for _, axis in sorted(crossings):
		ahead = delta[axis] > 0
		face = (("west", "east"), ("south", "north"))[axis][int(ahead)]
		at = [v % n if loop else v for v, n, loop in zip(cell, (view.floor.width, view.floor.height), (view.floor.loop["x"], view.floor.loop["y"]))]
		if not view.floor.inside(*at) or not view.clear(*at, face, opened):
			return False
		cell[axis] += 1 if ahead else -1
	return True
