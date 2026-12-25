"""置物の親子。親の位置、向き、縮尺を子に伝え、親子を解消した置物を求める。

位置はフロアの座標（X が東、Y が上、Z が北）で計算する。親を持つ置物のずれは、親から見た右、上、前とする。

壁の置物を X 軸か Z 軸で回すと、その置物と子は、Y 軸の回転だけでは表せない姿勢になる。姿勢は、置物から見た右、上、前の向きを
列に並べた行列（frame）で計算し、解消した置物には四元数（posture）で書く。
"""

import copy
import math
from collections import Counter

from . import fields, model

ALONE = ("stairsUp", "stairsDown", "decal")		# 親にも子にもできず、軸も選べない種類
LEAVES = ("effect", "particle")		# 親にできない種類
INWARD = {"north": 180, "east": 270, "south": 0, "west": 90}		# 壁の置物が、グリッドの内側を向く角度
HALF = 2.5		# グリッドの中心から境界まで、床から壁の中心まで（m）
POSTURE_DIGITS = 4		# 姿勢の四元数の、小数の桁数


def roots(floor):
	"""置物ごとの、最も上の親。親がなければ自身。並びは props と同じ。"""
	known, top, out = {p["id"]: p for p in floor.props if "id" in p}, {}, []
	for prop in floor.props:
		path = []
		while "parent" in prop and prop["id"] not in top:
			path.append(prop["id"])
			prop = known[prop["parent"]]
		found = top[prop["id"]] if "parent" in prop else prop
		top.update(dict.fromkeys(path, found))
		out.append(found)
	return out


def descendants(floor, number):
	"""自身と、すべての子孫の id。"""
	children = {}
	for p in floor.props:
		if "parent" in p:
			children.setdefault(p["parent"], []).append(p["id"])
	found, queue = {number}, [number]
	while queue:
		for child in children.get(queue.pop(), ()):
			found.add(child)
			queue.append(child)
	return found


def crowds(floor):
	"""{グリッド: 置物の数}。子は、最も上の親のグリッドに数える。"""
	return Counter(tuple(root["at"]) for root in roots(floor))


def crowded(floor, index, to, most):
	"""置物を子孫も含めて to（None なら同じグリッド）へ複製すると、そこで最大数を超えるときの (グリッド, 今の数, 複製する数)。超えなければ None。"""
	at = tuple(to or roots(floor)[index]["at"])
	count, number = crowds(floor)[at], len(descendants(floor, floor.props[index]["id"]))
	return (at, count, number) if count + number > most else None


def new_id(floor):
	return max((p.get("id", 0) for p in floor.props), default=0) + 1


def mount(view, prop, name):
	"""取り付け位置の、親から見た (右, 上, 前)。名前がないか、パーツになければ None。"""
	part = view.parts.find(view.floor.slots["prop"][prop["slot"]]["part"]) or {}
	found = next((m["position"] for m in part.get("mounts", ()) if m["id"] == name), None)
	# モデルの +X は、正面を向いたときの左になる
	return found and (-found[0], found[1], found[2])


def free(view, index):
	"""まだ子の付いていない取り付け位置の識別名。親にできない種類なら空。"""
	prop = view.floor.props[index]
	if view.props[prop["slot"]] in ALONE + LEAVES:
		return []
	part = view.parts.find(view.floor.slots["prop"][prop["slot"]]["part"]) or {}
	used = {p.get("mount") for p in view.floor.props if p.get("parent") == prop["id"]}
	return [m["id"] for m in part.get("mounts", ()) if m["id"] not in used]


def _turn(degrees):
	a = math.radians(degrees)
	return round(math.cos(a), 12), round(math.sin(a), 12)


#-----------------------------------------------------------
# 姿勢

def spin(axis, degrees):
	"""軸での回転の行列。x は上側が前へ倒れる向き、y は上から見て、z は正面から見て右回りを正とする。"""
	(c, s), i = _turn(degrees), "xyz".index(axis)
	out = [[0.0] * 3 for _ in range(3)]
	a, b = (i + 1) % 3, (i + 2) % 3
	out[i][i], out[a][a], out[b][b] = 1.0, c, c
	out[a][b], out[b][a] = -s, s
	return out


def _mul(a, b):
	"""行列の積。"""
	return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _move(m, v):
	return [sum(a * b for a, b in zip(row, v)) for row in m]


def _back(m):
	"""逆の回転。"""
	return [list(row) for row in zip(*m)]


def choosable(view, prop):
	"""回す軸を選べるか。壁に付けた、階段でもデカールでもない置物だけとする。"""
	return prop.get("anchor") in model.WALLS and view.props[prop["slot"]] not in ALONE


def axis_of(view, prop):
	"""置物を回す軸。"""
	return prop.get("axis", "y") if choosable(view, prop) else "y"


def _settle(frame):
	"""姿勢を表す値。上を向いたままなら、Y 軸の回転に直す。"""
	if frame[1][1] > 1 - 1e-9:
		return {"rotation": math.degrees(math.atan2(frame[0][2], frame[2][2])) % 360}
	return {"rotation": 0, "frame": frame}


def frame(prop):
	"""親子を解消した置物の姿勢。"""
	if "frame" in prop:
		return prop["frame"]
	if "posture" not in prop:
		return spin("y", prop["rotation"])
	size = math.hypot(*prop["posture"])
	x, y, z, w = (v / size for v in prop["posture"])
	return [
		[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
		[2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
		[2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
	]


def _posture(m):
	"""姿勢の行列を、四元数 [ x, y, z, w ] に直す。符号は、0 でない最後の値が正になるように揃える。"""
	x, y, z = m[0][0], m[1][1], m[2][2]
	t = 1 + x - y - z, 1 - x + y - z, 1 - x - y + z, 1 + x + y + z
	i = t.index(max(t))		# 最も大きい成分で割り、誤差を抑える
	a, b, c = m[2][1] - m[1][2], m[0][2] - m[2][0], m[1][0] - m[0][1]
	d, e, f = m[1][0] + m[0][1], m[0][2] + m[2][0], m[2][1] + m[1][2]
	q = [(t[0], d, e, a), (d, t[1], f, b), (e, f, t[2], c), (a, b, c, t[3])][i]
	q = [fields.tidy(v / (2 * math.sqrt(t[i])), POSTURE_DIGITS) for v in q]
	return [fields.tidy(-v, POSTURE_DIGITS) for v in q] if next(v for v in reversed(q) if v) < 0 else q


def fixed(view, prop):
	"""親子を解消した prop を、面を親とする置物として保存するときの、軸と回転。1 つの軸で表せない姿勢なら None。"""
	if "frame" not in prop:
		return {"rotation": prop["rotation"]}
	if prop["anchor"] not in model.WALLS or view.props[prop["slot"]] in ALONE:
		return None
	m = _mul(_back(spin("y", INWARD[prop["anchor"]])), prop["frame"])
	for axis, i, (a, b) in (("z", 2, (0, 1)), ("x", 0, (1, 2))):
		if m[i][i] > 1 - 1e-9:
			return {"axis": axis, "rotation": math.degrees(math.atan2(m[b][a], m[a][a])) % 360}
	return None


def _lift(view, prop, anchor, scale):
	"""天井を基準とするエフェクトは、上面の中央で位置を表すため、底面の中央との差を補う。"""
	return effect_size(view.parts, view.floor.slots["prop"][prop["slot"]]["part"])[1] * scale if anchor == "ceiling" and view.props[prop["slot"]] == "effect" else 0


def effect_size(parts, name):
	"""エフェクトの目印の箱の、幅、高さ、奥行き。"""
	return parts.effects.get(name.partition("/")[2], {}).get("size", (1, 1, 1)) if isinstance(parts.effects, dict) else (1, 1, 1)


def _below(view, prop, up):
	"""up に付けた prop。up は、面を親とする形に直したもの。"""
	start = mount(view, up, prop.get("mount")) or (0, 0, 0)
	right, high, ahead = ((a + b) * up["scale"] for a, b in zip(start, prop["offset"]))
	(c, s), (x, y, z) = _turn(up["rotation"]), up["offset"]
	out = {k: v for k, v in prop.items() if k not in ("id", "parent", "mount")}
	if "frame" in up:
		moved = _move(up["frame"], (right, high, ahead))
		return {**out, "at": list(up["at"]), "anchor": up["anchor"], "offset": [a + b for a, b in zip(up["offset"], moved)], **_settle(_mul(up["frame"], spin("y", prop["rotation"]))), "scale": up["scale"] * prop["scale"]}
	return {**out, "at": list(up["at"]), "anchor": up["anchor"], "offset": [x + right * c + ahead * s, y + high, z - right * s + ahead * c], "rotation": up["rotation"] + prop["rotation"], "scale": up["scale"] * prop["scale"]}


def exact(view):
	"""親子を解消した置物。並びは props と同じで、値は丸めない。Y 軸の回転だけで表せないものには、姿勢の frame を付ける。"""
	props = view.floor.props
	index, out = {p["id"]: i for i, p in enumerate(props) if "id" in p}, [None] * len(props)
	for i in range(len(props)):
		path = []
		while out[i] is None and "parent" in props[i]:
			path.append(i)
			i = index[props[i]["parent"]]
		if out[i] is None:
			out[i] = {k: v for k, v in props[i].items() if k not in ("id", "axis")}
			axis = axis_of(view, props[i])
			if axis != "y":
				out[i].update(_settle(_mul(spin("y", INWARD[props[i]["anchor"]]), spin(axis, props[i]["rotation"]))))
		for j in reversed(path):
			out[j] = _below(view, props[j], out[index[props[j]["parent"]]])
	return out


def flat(view):
	"""親子を解消し、面を親とする置物に直したもの。書き出しと表示に使う。並びは props と同じ。

	Y 軸の回転だけで表せないものは、rotation を 0 とし、posture を付ける。
	"""
	out = exact(view)
	for i, p in enumerate(view.floor.props):
		if "parent" in p or "axis" in p:
			out[i] = _flat(view, p, out[i])
	return out


def _flat(view, prop, found):
	x, y, z = found["offset"]
	lift = _lift(view, prop, found["anchor"], found["scale"]) if "parent" in prop else 0
	return model.tidy_prop({**found, "offset": [x, y + lift, z], **({"posture": _posture(found["frame"])} if "frame" in found else {})})


def changed(view, index, values):
	"""index 番目の置物の値を変えたときの、その置物と子孫の、面を親とする形。{番号: 置物}。編集はしない。"""
	floor, props = copy.copy(view.floor), view.floor.props
	mine, whole = descendants(floor, props[index]["id"]), descendants(floor, roots(floor)[index]["id"])
	there = [i for i, p in enumerate(props) if p["id"] in whole]
	floor.props = [{**props[i], **values} if i == index else props[i] for i in there]
	new = copy.copy(view)
	new.floor = floor
	return {i: p for i, p in zip(there, flat(new)) if props[i]["id"] in mine}


def heading(prop):
	"""親子を解消した置物の、上から見た正面の向き（度）。真上か真下を向いていれば None。"""
	if "posture" not in prop:
		return prop["rotation"]
	m = frame(prop)
	return None if math.hypot(m[0][2], m[2][2]) < 1e-3 else math.degrees(math.atan2(m[0][2], m[2][2])) % 360


def detached(view, index):
	"""今の位置のまま、面を親とする置物にしたもの。1 つの軸で表せない姿勢なら None。"""
	prop, found = view.floor.props[index], exact(view)[index]
	values = fixed(view, found)
	if values is None:
		return None
	return {"id": prop["id"], **_flat(view, prop, {**{k: v for k, v in found.items() if k != "frame"}, **values})}


def _origin(prop):
	"""アンカーの位置（m）。"""
	x, y = prop["at"]
	dx, dy = model.step(prop["anchor"]) if prop["anchor"] in model.WALLS else (0, 0)
	return (x * 2 + dx) * HALF, {"floor": 0, "ceiling": 2 * HALF}.get(prop["anchor"], HALF), (y * 2 + dy) * HALF


def attached(view, prop, up, name=None):
	"""面を親とする prop を、見た目を変えずに up に付けたときの、ずれ、回転、縮尺。up は面を親とする形に直したもの。

	親の上下の軸だけで表せない姿勢なら、回転は None とする。
	"""
	start, scale = mount(view, up, name) or (0, 0, 0), up["scale"]
	here = [a + b for a, b in zip(_origin(prop), prop["offset"])]
	here[1] -= _lift(view, prop, prop["anchor"], prop["scale"])
	x, y, z = (a - b - c for a, b, c in zip(here, _origin(up), up["offset"]))
	c, s = _turn(up["rotation"])
	near, rotation = (x * c - z * s, y, x * s + z * c), prop["rotation"] - up["rotation"]
	if "frame" in up or "posture" in prop:
		back = _back(frame(up))
		near, m = _move(back, (x, y, z)), _mul(back, frame(prop))
		# 丸めた四元数で比べるため、わずかな差は許す
		rotation = math.degrees(math.atan2(m[0][2], m[2][2])) if m[1][1] > 1 - 1e-6 else None
	offset = [v / scale - w for v, w in zip(near, start)]
	return {"offset": [round(v, 2) for v in offset], "rotation": None if rotation is None else round(rotation % 360, 1) % 360, "scale": round(prop["scale"] / scale, model.SCALE_DIGITS)}
