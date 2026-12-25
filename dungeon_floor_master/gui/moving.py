"""プレビューで置物をドラッグするときの、位置、回転、大きさの計算。"""

import copy
import math
from dataclasses import dataclass

import numpy as np

from ..floor import family, model
from ..floor.rules import DECAL_GAP
from ..layout.arrange import CELL, NUMBERS, PROP, Item, place, placed
from .map import ANGLE, STEP, tidy

FINE = .01			# Shift を押している間の刻み（m）
EDGE = .25			# 視線と輪の面の角度がこれより浅ければ、輪をつかんでも、置物そのもののドラッグと同じに扱う
GRAZE = .12			# 視線と面の角度がこれより浅ければ、マウスの動きをそのまま面の上の動きに読み替える
FAR = 60.0
SWAY, GROW = .5, 150		# 置物そのものを左右に 1 画素動かしたときの角度（度）と、縮尺を 1 変える上下の動き（画素）


def normal(anchor):
	"""動かない軸（描画の座標の X、Y、Z の番号）。anchor は、最も上の親のもの。"""
	return {"north": 2, "south": 2, "east": 0, "west": 0}.get(anchor, 1)


def follow(start, now, grab, axis):
	"""grab をつかんだまま、マウスを start から now へ動かしたときの、面に沿った動き（描画の座標）。求められなければ None。

	start と now は Scene.ray の結果。
	"""
	if abs(start.way[axis]) >= GRAZE:
		if abs(now.way[axis]) < 1e-6:
			return None
		far = (grab[axis] - now.eye[axis]) / now.way[axis]
		if not 0 < far < FAR:
			return None
		out = now.eye + now.way * far - grab
	else:
		# 画面に平行な面での動き。右と上に分け、面の上の向きに当てはめる
		depth = (grab - start.eye) @ start.look
		moved = (now.way / (now.way @ now.look) - start.way / (start.way @ start.look)) * depth
		across, high = moved @ start.right, moved @ np.cross(start.right, start.look)
		ahead = np.cross((0, 1, 0), start.right)
		if axis == 1:
			out = start.right * across + ahead * high * 2
		else:
			# 壁に沿って見ているとき。画面の中央へ近づけるほど、奥へ動かす
			along = np.eye(3)[2 - axis]
			side = np.sign((grab - start.eye) @ start.right) or 1.0
			out = along * (np.sign(along @ ahead) or 1.0) * -side * across * 2 + np.array([0, high, 0])
	out = np.array(out, float)
	out[axis] = 0
	return out


def along(start, now, origin, axis):
	"""軸の矢印をつかんで、マウスを start から now へ動かしたときの、軸に沿った動き（描画の座標）。求められなければ None。

	axis は軸の番号、origin は矢印の根元。視線に最も近い軸の上の点が、マウスに付いてくるようにする。
	"""
	way = np.eye(3)[axis]
	if 1 - (start.way @ way) ** 2 < GRAZE ** 2:
		# 軸をほぼ正面から見ているとき。マウスを上へ動かすほど、奥へ動かす
		depth = (origin - start.eye) @ start.look
		high = (now.way / (now.way @ now.look) - start.way / (start.way @ start.look)) @ np.cross(start.right, start.look)
		return way * (np.sign(way @ start.look) or 1.0) * high * depth * 2
	def reach(ray):
		"""軸の上の点の、origin からの距離。"""
		slope, gap = ray.way @ way, origin - ray.eye
		flat = 1 - slope ** 2
		if flat < 1e-6:
			return None
		far = (gap @ ray.way - slope * (gap @ way)) / flat
		return far * slope - gap @ way if 0 < far < FAR else None
	a, b = reach(start), reach(now)
	return None if a is None or b is None else way * (b - a)


def slide(view, index, moved, step=STEP, wrap=lambda x, y: (x, y), axis=None):
	"""置物を moved（東, 上, 北、m）だけ動かした、(prop set に渡す値, 面を親とする形に直した置物, 実際の動き)。置けない所なら None。

	axis は、軸の矢印で動かすときの軸の番号。このときは、面から離れる向きにも動かす。
	"""
	floor, prop, flat = view.floor, view.floor.props[index], view.flat[index]
	anchor = family.roots(floor)[index]["anchor"]
	fixed = normal(anchor)
	moved = [0.0 if i != axis and (i == fixed or axis is not None) else float(v) for i, v in enumerate(moved)]
	old = flat["offset"]
	offset, at = [tidy(o + m, step) + 0.0 if m else o for o, m in zip(old, moved)], list(flat["at"])
	if axis == fixed:
		offset[axis] = min(model.OFFSET[1], max(model.OFFSET[0], offset[axis]))
	if "parent" in prop:
		up = next(i for i, p in enumerate(floor.props) if p["id"] == prop["parent"])
		new = {**flat, "offset": offset}
		near = family.attached(view, new, family.exact(view)[up], prop.get("mount"))["offset"]
		if fixed == 1 and axis != 1:
			near[1] = prop["offset"][1]
		return {"offset": near}, new, [a - b for a, b in zip(offset, old)]
	if anchor in model.WALLS:
		# 壁の幅と高さの中に収める
		offset = [v if i == fixed else min(CELL / 2, max(-CELL / 2, v)) for i, v in enumerate(offset)]
		return {"offset": offset}, {**flat, "offset": offset}, [a - b for a, b in zip(offset, old)]
	shift = [int(np.floor(offset[i] / CELL + .5)) for i in (0, 2)]
	place = at[0] + shift[0], at[1] + shift[1]
	cell = wrap(*place)
	if not (floor.inside(*cell) and floor.used(*cell)):
		return None
	real = [a - b for a, b in zip(offset, old)]
	offset = [round(offset[0] - shift[0] * CELL, 2) + 0.0, offset[1], round(offset[2] - shift[1] * CELL, 2) + 0.0]
	values = {"offset": offset, **({"to": list(cell)} if list(cell) != at else {})}
	return values, {**flat, "at": list(cell), "offset": offset}, real


#-----------------------------------------------------------
# 一覧からの配置

def landing(view, item, point, slot):
	"""視線が item の point（描画の座標）に当たったとき、そこを原点として置物を置く、prop add の値。置けない所なら None。

	置けるのは、使うグリッドの床、天井、壁だけとする。壁の向きは、prop add の既定（グリッドの内側）に任せる。
	"""
	floor, (x, y, number) = view.floor, item.owner
	if number >= PROP or not floor.used(x, y) or item.matrix[1, 3]:
		return None
	anchor = list(NUMBERS)[number]
	wall = anchor in model.WALLS
	if item.kind not in (("wall", "doorWall", "openingArch") if wall else ("floor", "bridge", "ceiling")) or wall and point[1] > CELL:
		return None
	# loop の続きでは、item.cells がフロアの外の座標になる
	px, pz = place(*item.cells[0])
	offset = [float(v) for v in (point[0] - px, point[1], pz - point[2])]
	dx, dy = model.step(anchor) if wall else (0, 0)
	fixed, inward = (0, -dx) if dx else (2, -dy) if dy else (1, -1 if anchor == "ceiling" else 1)
	# パーツは、グリッドの端から少しはみ出すことがある
	offset = [v if i in (1, fixed) else min(CELL / 2, max(-CELL / 2, v)) for i, v in enumerate(offset)]
	if wall:
		offset = [offset[0] - dx * CELL / 2, offset[1] - CELL / 2, offset[2] - dy * CELL / 2]
	elif anchor == "ceiling":
		offset[1] -= CELL
	if view.props[slot] == "decal":
		offset[fixed] += inward * DECAL_GAP
	return {"at": [x, y], "slot": slot, "anchor": anchor, "offset": [tidy(v, FINE) + 0.0 for v in offset]}


def joined(view, joint, slot):
	"""置物の取り付け位置に付けたときの、(prop add の値, Item)。joint は Scene.joints のもの。"""
	values = {"parent": view.floor.props[joint.index]["id"], "mount": joint.name, "slot": slot}
	new = copy.copy(view)
	new.floor = copy.copy(view.floor)
	new.floor.props = [*view.floor.props, {**values, "id": family.new_id(view.floor), "offset": [0, 0, 0], "rotation": 0, "scale": 1}]
	flat = family.flat(new)
	home, prop = placed(view, flat[joint.index]), flat[-1]
	# loop での続きは、離れた分だけずらす
	return values, _item(view, prop).moved(*(joint.item.matrix[:3, 3] - home[:3, 3])[[0, 2]])


def _item(view, prop):
	entry, at = view.floor.slot("prop", prop["slot"]), tuple(prop["at"])
	return Item(view.props[prop["slot"]] or "object", entry["part"], placed(view, prop), cells=(at,), action=view.playing(entry), where=(*at, PROP))


def planned(view, values, item):
	"""landing の値で置いたときの Item。item は、視線が当たったもの。"""
	turn = 0 if view.props[values["slot"]] == "decal" else family.INWARD.get(values["anchor"], 0)
	return _item(view, {**values, "rotation": turn, "scale": 1}).moved(*(a - b for a, b in zip(place(*item.cells[0]), place(*values["at"]))))


#-----------------------------------------------------------
# 回転と大きさ

@dataclass
class Ring:
	"""回す軸と、0 度と 90 度のときに目印が指す向き（描画の座標）。"""

	letter: str
	start: np.ndarray
	quarter: np.ndarray
	angle: float

	@property
	def way(self):
		return np.cross(self.start, self.quarter)

	def pose(self, angle=None):
		"""+X が今の向き、+Z が軸になる行列。"""
		a = math.radians(self.angle if angle is None else angle)
		now = self.start * math.cos(a) + self.quarter * math.sin(a)
		return np.stack((now, np.cross(self.way, now), self.way), 1)


def ring(view, index):
	"""置物を回す輪。目印は、Y 軸では置物の正面、ほかの軸では置物の上を指す。"""
	prop = view.floor.props[index]
	decal = view.props[prop["slot"]] == "decal"
	letter = ("z" if prop["anchor"] in model.WALLS else "y") if decal else family.axis_of(view, prop)
	side = 2 if letter == "y" and not decal else 1
	ways = [placed(view, family.changed(view, index, {"rotation": r})[index])[:3, side] for r in (0, 90)]
	return Ring(letter, *(w / np.linalg.norm(w) for w in ways), prop["rotation"])


def faces(ring, ray):
	"""輪の面が見えていて、輪に沿ってなぞれるか。"""
	return abs(ray.way @ ring.way) >= EDGE


def twist(ring, start, now, origin):
	"""輪をつかんで、マウスを start から now へ動かしたときの角度（度）。求められなければ None。"""
	if abs(now.way @ ring.way) < 1e-6:
		return None
	found = []
	for ray in (start, now):
		far = (origin - ray.eye) @ ring.way / (ray.way @ ring.way)
		if not 0 < far < FAR:
			return None
		at = ray.eye + ray.way * far - origin
		found.append(math.degrees(math.atan2(at @ ring.quarter, at @ ring.start)))
	return (found[1] - found[0] + 180) % 360 - 180


def sway(ring, ray, right, down):
	"""置物そのものを、画面の右と下へ right、down 画素だけ動かしたときの角度（度）。

	手前の側が、マウスに付いてくる向きにする。軸を正面から見ているときは、右へ動かすと右に回す。
	"""
	facing = ring.way @ ray.look
	if abs(facing) > .7:
		return math.copysign(right * SWAY, facing)
	moved = np.cross(ray.look, ring.way)
	across, low = moved @ ray.right, -(moved @ np.cross(ray.right, ray.look))
	size = math.hypot(across, low)
	# 軸が水平に見えるときは、上下に加え、左右でも回せるようにする
	return (right * (across / size if abs(across) > size / 2 else 1) + down * (low / size if abs(low) > size / 2 else 0)) * SWAY


def turned(angle, fine=False):
	"""刻みに揃えた角度。"""
	step = 1 if fine else ANGLE
	return round(float(angle) / step) * step % 360


def sized(scale):
	low, high = model.SCALE_INPUT
	return min(high, max(low, round(float(scale), 1)))


def posed(view, index, values):
	"""値を変えたときの、置物と子孫の (面を親とする形, 置く行列)。{番号: 値}。"""
	return {i: (p, placed(view, p)) for i, p in family.changed(view, index, values).items()}
