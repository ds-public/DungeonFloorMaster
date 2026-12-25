"""フロアのグリッドを、パーツの配置に変える。

描画の座標は dungeon_kit に合わせ、X が東、Y が上、Z が南とする。フロアの座標との変換は place だけで行う。
"""

import itertools
import math
from dataclasses import dataclass

import numpy as np

from ..floor import compare, family, model, rules

CELL = 5.0
EYE_HEIGHT, EYE_BACK = 2.0, 1.6
LEVELS = 4		# 天井のないグリッドで、壁を積む段数
DEPTH = 3		# 穴の側面の段数
# 壁の表面は +Z を向くため、グリッドの内側を向くように回す角度
YAW = {"north": 0, "east": -90, "south": 180, "west": 90}
HEADING = {"north": 0, "east": 90, "south": 180, "west": 270}
# パーツが見つからないときに代わりに置く箱の大きさ。hole は床のないグリッドの目印
BOXES = {
	"wall": ((-2.5, 0, 0), (2.5, 5, .3)), "doorWall": ((-2.5, 0, 0), (2.5, 5, .3)), "openingArch": ((-2.36, 3.5, -.3), (2.36, 5, .3)),
	"door": ((-1.15, 0, -.05), (1.15, 3.2, .05)), "floor": ((-2.5, -.1, -2.5), (2.5, 0, 2.5)), "bridge": ((-1.25, -.2, -2.5), (1.25, 0, 2.5)),
	"floorSide": ((-2.5, -5, -.1), (2.5, 0, 0)), "hole": ((-2.3, -.1, -2.3), (2.3, -.02, 2.3)), "ceiling": ((-2.5, 5, -2.5), (2.5, 5.1, 2.5)), "pillar": ((-.5, 0, -.5), (.5, 5, .5)),
	"object": ((-.5, 0, -.5), (.5, 1, .5)), "stairsUp": ((-1.5, 0, -2), (1.5, 2, 2)), "stairsDown": ((-1.5, 0, -2), (1.5, .3, 2)),
	"decal": ((-.5, -.5, 0), (.5, .5, .02)),
}
# アニメーションの開始をずらす計算に使う、場所の番号。置物は PROP から数える
NUMBERS, PROP = {place: i for i, place in enumerate(("floor", "ceiling", *model.WALLS, *model.PILLARS))}, 10
# アンカーの面ごとの、デカールの絵の右と上（描画の座標）
FACING = {
	"floor": ((1, 0, 0), (0, 0, -1)), "ceiling": ((-1, 0, 0), (0, 0, -1)), "north": ((1, 0, 0), (0, 1, 0)), "south": ((-1, 0, 0), (0, 1, 0)),
	"east": ((0, 0, 1), (0, 1, 0)), "west": ((0, 0, -1), (0, 1, 0)),
}
# 角を囲むグリッドの向き。距離が同じときに優先する順（北東、南東、北西、南西）。値は描画の座標での (X, Z)
QUADRANTS = {"pillarSW": (1, -1), "pillarNW": (1, 1), "pillarSE": (-1, -1), "pillarNE": (-1, 1)}


def place(x, y):
	"""グリッドの中心の、描画の座標での (X, Z)。"""
	return x * CELL, -y * CELL


def aim(x, y, heading, point):
	"""グリッド (x, y) に立って point を見る (向き, 上下の向き)。heading は今の向き。

	視点は、向きと反対の側へ少し下がるため、point が近ければ、向かい合う 2 通りの向きのどちらからも見える。今の向きに近い方を選ぶ。
	真上や真下にあるものを見るときは、今の向きを保つ。
	"""
	px, pz = place(x, y)
	dx, dz = point[0] - px, point[2] - pz
	gap = math.hypot(dx, dz)
	if gap > .05:
		found = math.degrees(math.atan2(dx, -dz))
		off = (found - heading + 180) % 360 - 180
		if abs(off) > 90 and gap < EYE_BACK / 2:
			found, gap = found + 180, -gap
		heading = found
	return heading % 360, min(85.0, max(-85.0, math.degrees(math.atan2(point[1] - EYE_HEIGHT, gap + EYE_BACK))))


def cell_at(px, pz):
	"""描画の座標を含むグリッド。"""
	return math.floor(px / CELL + .5), math.floor(-pz / CELL + .5)


def matrix(position, yaw=0.0, scale=1.0):
	"""yaw は上から見て左回り（度）。"""
	a = math.radians(yaw)
	# 90 度単位の回転に誤差を残さない
	c, s = (round(v, 12) * scale for v in (math.cos(a), math.sin(a)))
	return np.array([[c, 0, s, position[0]], [0, scale, 0, position[1]], [-s, 0, c, position[2]], [0, 0, 0, 1.0]])


def viewpoint(x, y, heading, pitch=0.0):
	"""(視点, 向き, 前, 右)。x と y は移動の途中の値でもよい。heading は 0 が北で右回り、pitch は上向きが正（度）。"""
	a, p = math.radians(heading), math.radians(pitch)
	ahead, right = np.array([math.sin(a), 0, -math.cos(a)]), np.array([math.cos(a), 0, math.sin(a)])
	px, pz = place(x, y)
	return np.array([px, EYE_HEIGHT, pz]) - ahead * EYE_BACK, ahead * math.cos(p) + np.array([0, math.sin(p), 0]), ahead, right


@dataclass(frozen=True, slots=True)
class Item:
	"""置いたパーツ。kind は、パーツが見つからないときの箱の種類。part が None なら必ず箱で表示する。

	side は境界に 1 つだけあるものの表示の条件で、(軸, 境界の位置, 表示する側, 境界の上も含むか)。
	corner は柱の表示の条件で、(角の X, 角の Z, 自分の向き, 角を囲む使うグリッドの向き)。
	door は扉板の境界の名前。
	cells は、当たる光と環境光を決めるグリッド。境界の扉板とアーチでは両側、柱では角を囲むグリッドとし、先頭が置いたグリッドとする。
	action は再生するアニメーションか、パーティクルの挙動の名前、where は開始をずらす計算に使う (X, Y, 場所の番号)。
	spot は、画面で選んだときに対象とする (X, Y, 場所の番号)。省くと where と同じ。
	"""

	kind: str
	part: str | None
	matrix: np.ndarray
	side: tuple | None = None
	corner: tuple | None = None
	door: tuple | None = None
	cells: tuple = ()
	action: str | None = None
	where: tuple = (0, 0, 0)
	spot: tuple | None = None

	@property
	def owner(self):
		return self.spot or self.where

	def shown(self, eye):
		"""重なるもののうち、カメラに近い側のグリッドのものか。"""
		if self.side:
			axis, at, sign, inclusive = self.side
			far = (eye[axis] - at) * sign
			return far > 0 or inclusive and far == 0
		if self.corner:
			x, z, mine, others = self.corner
			return nearest(eye[0] - x, eye[2] - z, others) == mine
		return True

	def moved(self, dx, dz):
		"""loop で、離れた場所に続きとして置く。"""
		m = self.matrix.copy()
		m[0, 3] += dx
		m[2, 3] += dz
		side = self.side and (self.side[0], self.side[1] + (dx if self.side[0] == 0 else dz), *self.side[2:])
		corner = self.corner and (self.corner[0] + dx, self.corner[1] + dz, *self.corner[2:])
		sx, sy = round(dx / CELL), round(-dz / CELL)
		return Item(self.kind, self.part, m, side, corner, self.door, tuple((x + sx, y + sy) for x, y in self.cells), self.action, self.where, self.spot)


def nearest(dx, dz, quadrants):
	"""角から見たカメラの位置に、中心が最も近いグリッドの向き。quadrants は優先する順に並べておく。"""
	return max(quadrants, key=lambda q: q[0] * dx + q[1] * dz)


def bounds(kind, found, m):
	"""置いたパーツを囲む箱。"""
	low, high = (found["bounds"]["min"], found["bounds"]["max"]) if found else BOXES[kind]
	points = np.array(list(itertools.product(*zip(low, high)))) @ m[:3, :3].T + m[:3, 3]
	return points.min(0), points.max(0)


class Layout:
	"""グリッドと置物の配置。求めたものは覚えておく。"""

	def __init__(self, view, previous=None):
		"""previous は編集前の配置。変わらない所は、求め直さずに引き継ぐ。"""
		self.view, self.floor = view, view.floor
		self.stairs = view.stairs()
		self.cells, self.made = {}, {}
		if previous and self._same(previous):
			changed = compare.cells(previous.floor, self.floor)
			# 壁の上の段と柱は、隣のグリッドの中身でも変わる
			dirty = {self.wrap(x + i, y + j) for x, y in changed for i in (-1, 0, 1) for j in (-1, 0, 1)}
			self.cells = {k: v for k, v in previous.cells.items() if k not in dirty}
			self.made = previous.made
		self._place_props()

	def _same(self, previous):
		"""グリッドの中身のほかに、配置に関わるものが同じか。"""
		a, b = previous.floor, self.floor
		return previous.view.parts is self.view.parts and (a.width, a.height, a.slots, a.upper_wall, a.loop, a.outside) == (b.width, b.height, b.slots, b.upper_wall, b.loop, b.outside) and previous.stairs == self.stairs

	def wrap(self, x, y):
		"""loop の方向の続きを、フロアの中のグリッドに直す。"""
		return x % self.floor.width if self.floor.loop["x"] else x, y % self.floor.height if self.floor.loop["y"] else y

	def cell(self, x, y):
		"""グリッドに置くもの。loop の方向では、フロアの外の座標も使える。"""
		at = self.wrap(x, y)
		if at not in self.cells:
			self.cells[at] = list(self._cell(*at) if self.floor.used(*at) else self._outside(*at))
		if at == (x, y):
			return self.cells[at]
		(ax, az), (bx, bz) = place(x, y), place(*at)
		return [i.moved(ax - bx, az - bz) for i in self.cells[at]]

	def _outside(self, x, y):
		"""使わないグリッドと、フロアの端の外に置くもの。選ぶ床と向きは、グリッドの位置だけで決まる。"""
		found = rules.outside(self.floor, x, y)
		if found:
			(number, turn), (px, pz) = found, place(x, y)
			yield Item("floor", self._part("floor", number), matrix((px, 0, pz), -90 * turn), None, None, None, ((x, y),), self.view.playing(self.floor.slots["floor"][number], None), (x, y, NUMBERS["floor"]))

	def open(self, x, y):
		"""空の光が当たるグリッドか。"""
		return self.above(x, y) if self.floor.used(x, y) else bool(self.floor.outside)

	def spread(self, items):
		"""グリッドに置いたものが、グリッドの端から横へはみ出す長さ。葉の茂る柱のように、カメラを向く板を持つものだけを調べる。"""
		out = 0.0
		for item in items:
			found = item.part and self.view.parts.find(item.part)
			if found and any("facing" in i or "sway" in i for i in found.get("assembly", ())):
				low, high = bounds(item.kind, found, item.matrix)
				x, z = place(*item.cells[0])
				out = max(out, high[0] - x, x - low[0], high[2] - z, z - low[2])
		return out - CELL / 2

	def _part(self, slot, number, key="part"):
		return self.floor.slots[slot][number][key]

	def _playing(self, x, y, place, slot, number):
		"""再生するアニメーションの (名前, 開始をずらす場所)。"""
		return self.view.playing(self.floor.slots[slot][number], self.floor.faces.get((x, y, place), {}).get("animation")), (x, y, NUMBERS[place])

	def _cell(self, x, y):
		floor, grid, here = self.floor, self.floor.grid, ((x, y),)
		px, pz = place(x, y)
		ground, roof = grid["floor"][y][x], grid["ceiling"][y][x]
		below, above, under = self.below(x, y), self.above(x, y), (x, y, NUMBERS["floor"])
		if ground:
			yield Item("bridge" if self.view.bridge[ground] else "floor", self._part("floor", ground), matrix((px, 0, pz), -90 * grid["floorTurn"][y][x]), None, None, None, here, *self._playing(x, y, "floor", "floor", ground))
		if below:
			if len(self.view.sides) > 1 and self.view.sides[1]:
				# 背景が空でも底に空の色が見えないよう、闇に溶けきった深さを床でふさぐ
				yield Item("floor", self._part("floor", 1), matrix((px, -DEPTH * CELL, pz)), cells=here, spot=under)
			elif not ground:
				yield Item("hole", None, matrix((px, 0, pz)), cells=here, spot=under)
		if roof:
			yield Item("ceiling", self._part("ceiling", roof), matrix((px, 0, pz), -90 * grid["ceilingTurn"][y][x]), None, None, None, here, *self._playing(x, y, "ceiling", "ceiling", roof))
		for face in model.WALLS:
			number = grid[face][y][x]
			dx, dy = model.step(face)
			at = (px + dx * CELL / 2, pz - dy * CELL / 2)
			if number:
				yield from self._wall(x, y, face, number, at)
			to = floor.neighbour(x, y, face)
			if below and not (to and self.below(*to)):
				side = self._side(to)
				for level in range(DEPTH if side else 0):
					yield Item("floorSide", side, matrix((at[0], -level * CELL, at[1]), YAW[face]), cells=here, spot=under)
			if above and floor.upper_wall:
				if number or to and floor.used(*to) and not self.above(*to):
					for level in range(1, LEVELS):
						yield Item("wall", self._part("wall", floor.upper_wall), matrix((at[0], level * CELL, at[1]), YAW[face]), cells=here, spot=(x, y, NUMBERS[face]))
		for pillar, (sx, sz) in QUADRANTS.items():
			number = grid[pillar][y][x]
			if number:
				# このグリッドから見た柱の角
				cx, cz = px - sx * CELL / 2, pz - sz * CELL / 2
				around = {q for _, _, q in rules.around(floor, x + (sx < 0), y + (sz > 0))}
				others = tuple(v for k, v in QUADRANTS.items() if k in around)
				# 角から見た向きの差が、そのままグリッドの差になる
				cells = tuple(sorted(((x + (v[0] - sx) // 2, y - (v[1] - sz) // 2) for v in others), key=lambda c: c != (x, y)))
				yield Item("pillar", self._part("pillar", number), matrix((cx, 0, cz)), None, (cx, cz, (sx, sz), others), None, cells, *self._playing(x, y, pillar, "pillar", number))

	def below(self, x, y):
		"""下が見えるグリッドか。階段のグリッドは、側面をパーツが持つため含めない。"""
		ground = self.floor.grid["floor"][y][x]
		return self.floor.used(x, y) and (x, y) not in self.stairs and (not ground or self.view.bridge[ground])

	def above(self, x, y):
		"""上が見えるグリッドか。"""
		roof = self.floor.grid["ceiling"][y][x]
		return self.floor.used(x, y) and (x, y) not in self.stairs and (not roof or self.view.airy[roof])

	def _side(self, to):
		"""隣のグリッドの床の側面。フロアの外と、床の番号や側面がない所では、1 番の床のものを使う。"""
		sides = self.view.sides
		number = self.floor.grid["floor"][to[1]][to[0]] if to else 0
		return number and sides[number] or (sides[1] if len(sides) > 1 else None)

	def _wall(self, x, y, face, number, at):
		"""枠は面ごとに、扉板とアーチは境界に 1 つ置く。境界のものの向きは、どちらの側でも同じにする。"""
		kind = self.view.kinds[number]
		axis = 2 if face in ("north", "south") else 0
		side = (axis, at[1] if axis else at[0], 1 if face in ("north", "west") else -1, face in ("north", "west"))
		shared = matrix((at[0], 0, at[1]), YAW["north" if axis else "west"])
		(dx, dy), playing = model.step(face), self._playing(x, y, face, "wall", number)
		both = (x, y), (x + dx, y + dy)
		if kind == "openingArch":
			yield Item(kind, self._part("wall", number), shared, side, None, None, both, *playing)
			return
		yield Item(kind, self._part("wall", number), matrix((at[0], 0, at[1]), YAW[face]), None, None, None, both[:1], *playing)
		if self.view.doors[number]:
			yield Item("door", self._part("wall", number, "door"), shared, side, None, self.view.edge(x, y, face), both, spot=playing[1])

	#-----------------------------------------------------------
	# 置物

	def _place_props(self):
		"""置物と、置物を囲む箱が重なるグリッドを求める。"""
		self.props, self.cover, known, self.made, count = [], {}, self.made, {}, {}
		self.spots = []		# 置物ごとの (X, Y, 場所の番号)。並びは floor.props と同じ
		for p in self.view.flat:
			kind, name = self.view.props[p["slot"]], self._part("prop", p["slot"])
			at = tuple(p["at"])
			index = count[at] = count.get(at, -1) + 1
			action = self.view.playing(self.floor.slots["prop"][p["slot"]], p.get("animation"))
			self.spots.append((*at, PROP + index))
			key = (p["slot"], *at, index, p["anchor"], *p["offset"], p["rotation"], *p.get("posture", ()), p["scale"], action)
			if key not in known:
				item, found = Item(kind or "object", name, placed(self.view, p), None, None, None, (at,), action, (*at, PROP + index)), self.view.parts.find(name)
				if kind == "effect":
					low, high = effect_box(self.view.parts, name)
					found = {"bounds": {"min": low, "max": high}}
				known[key] = (item, *bounds(item.kind, found, item.matrix))
			item, low, high = self.made[key] = known[key]
			index = len(self.props)
			self.props.append((item, low, high))
			(x0, y1), (x1, y0) = cell_at(low[0], low[2]), cell_at(high[0], high[2])
			for x in range(x0, x1 + 1):
				for y in range(y0, y1 + 1):
					at = self.wrap(x, y)
					self.cover.setdefault(at, []).append((index, at[0] - x, at[1] - y))

	def props_at(self, x, y):
		"""グリッドに重なる置物。(何番目か, loop で何グリッド離れた続きか)。"""
		ax, ay = self.wrap(x, y)
		return [(i, x - ax + dx, y - ay + dy) for i, dx, dy in self.cover.get((ax, ay), ())]

	def middle(self, spot):
		"""(X, Y, 場所の番号) にあるものの、見た目の中心。何もなければ None。

		パーツの原点は、天井でも床の高さにあるため、注目する点には使えない。
		"""
		if spot[2] >= PROP:
			_, low, high = self.props[self.spots.index(spot)]
			return (low + high) / 2
		x, y = spot[:2]
		found = [i for i in self.cell(x, y) if i.owner == spot]
		if not found:
			return None
		item = found[0]
		if item.kind == "hole" or item.matrix[1, 3] < 0:
			return np.array([place(x, y)[0], 0.0, place(x, y)[1]])
		low, high = bounds(item.kind, item.part and self.view.parts.find(item.part), item.matrix)
		return (low + high) / 2

	def prop(self, index, sx, sy):
		"""続きの位置に置いた置物と、囲む箱。"""
		item, low, high = self.props[index]
		if not sx and not sy:
			return item, low, high
		dx, dz = place(sx, sy)
		return item.moved(dx, dz), low + (dx, 0, dz), high + (dx, 0, dz)


def effect_box(parts, name):
	"""エフェクトの目印の箱。位置は底面の中央とし、天井のアンカーでは上面の中央とする。"""
	w, h, d = family.effect_size(parts, name)
	return (-w / 2, 0, -d / 2), (w / 2, h, d / 2)


def placed(view, prop):
	"""親子を解消した置物を、実際に置く行列。"""
	kind = view.props[prop["slot"]]
	out = prop_matrix(prop, kind)
	if kind == "effect" and prop["anchor"] == "ceiling":
		out[1, 3] -= effect_box(view.parts, view.floor.slot("prop", prop["slot"])["part"])[1][1] * prop["scale"]
	return out


def prop_matrix(prop, kind=None):
	"""モデルの正面は +Z（南）なので、0 度で北を向くように半周回す。デカールは、アンカーの面に沿わせる。"""
	px, pz = place(*prop["at"])
	x, y, z = prop["offset"]
	if prop["anchor"] == "ceiling":
		y += CELL
	elif prop["anchor"] in model.WALLS:
		dx, dy = model.step(prop["anchor"])
		x, y, z = x + dx * CELL / 2, y + CELL / 2, z + dy * CELL / 2
	if "posture" in prop and kind != "decal":
		# モデルの +X は、正面を向いたときの左で、描画の Z は南になる
		out = np.eye(4)
		out[:3, :3] = np.diag((1, 1, -1)) @ family.frame(prop) @ np.diag((-1, 1, 1)) * prop["scale"]
		out[:3, 3] = px + x, y, pz - z
		return out
	if kind != "decal":
		return matrix((px + x, y, pz - z), 180 - prop["rotation"], prop["scale"])
	right, up = np.array(FACING[prop["anchor"]], float)
	a = math.radians(prop["rotation"])
	c, s = round(math.cos(a), 12), round(math.sin(a), 12)
	# 部屋の内側から見て右回り
	out = np.eye(4)
	out[:3, 0], out[:3, 1], out[:3, 2] = right * c - up * s, up * c + right * s, np.cross(right, up)
	out[:3, :3] *= prop["scale"]
	out[:3, 3] = px + x, y, pz - z
	return out
