"""グリッド、壁、床、天井、柱、置物、場所ごとの指定を変える操作。どれも Floor をその場で変える。"""

import copy
import math
import random

from ..errors import ToolError
from . import environment, family, fields, model, rules

ANGLES = {"north": 0, "east": 90, "south": 180, "west": 270}


def fail(message, target=None, code="value_invalid"):
	raise ToolError(code, message, target)


def inside(floor, rect):
	x, y, w, h = rect
	if w < 1 or h < 1 or not floor.inside(x, y) or not floor.inside(x + w - 1, y + h - 1):
		fail(f"範囲 {x},{y},{w},{h} がフロアに収まりません。大きさは {floor.width},{floor.height} です", floor.id)
	return [(i, j) for j in range(y, y + h) for i in range(x, x + w)]


def registered(floor, kind, number, zero=True):
	"""番号が登録済みかを確かめる。zero なら 0（なし）も認める。"""
	if number == 0 and zero and kind != "prop":
		return number
	if floor.slot(kind, number) is None:
		fail(f"{kind} の {number} 番は登録されていません。先に dfm slot set で登録してください", floor.id, "slot_undefined")
	return number


def used(floor, x, y):
	if not floor.inside(x, y):
		fail(f"{x},{y} はフロアの外です。大きさは {floor.width},{floor.height} です", floor.id)
	if not floor.used(x, y):
		fail(f"{x},{y} は使わないグリッドです。先に dfm cell で使うグリッドにしてください", floor.id, "cell_unused")


def counted(floor, before):
	"""変わったグリッドの数。"""
	return sum(any(floor.grid[g][y][x] != before[g][y][x] for g in model.GRIDS) for y in range(floor.height) for x in range(floor.width))


#-----------------------------------------------------------
# グリッドと壁

def clear(floor, x, y):
	"""使わないグリッドにし、中身を消す。床と天井の番号は、隣の穴の側面に使うため残す。(置物, 指定) の数を返す。"""
	for g in ("cells", *model.WALLS, *model.PILLARS):
		floor.grid[g][y][x] = 0
	props = floor.props
	if any(p.get("at") == [x, y] for p in props):
		props = [p for p, root in zip(props, family.roots(floor)) if root["at"] != [x, y]]
	faces = {k: v for k, v in floor.faces.items() if k[:2] != (x, y)}
	lost = len(floor.props) - len(props), len(floor.faces) - len(faces)
	floor.props, floor.faces = props, faces
	return lost


def occupy(floor, x, y):
	"""使うグリッドにし、床と天井がなければ 1 番にする。"""
	floor.grid["cells"][y][x] = 1
	for g in ("floor", "ceiling"):
		if not floor.grid[g][y][x]:
			floor.grid[g][y][x] = registered(floor, g, 1)


def cell(floor, parts, rect, use, wall=1):
	cells = [c for c in inside(floor, rect) if floor.used(*c) != use]
	registered(floor, "wall", wall)
	props = faces = 0
	for x, y in cells:
		if use:
			occupy(floor, x, y)
		else:
			a, b = clear(floor, x, y)
			props, faces = props + a, faces + b
	for x, y in cells:
		for face in model.WALLS:
			to = floor.neighbour(x, y, face)
			if to and floor.used(*to):
				other = floor.grid[model.OPPOSITE[face]][to[1]]
				if use:
					floor.grid[face][y][x] = other[to[0]] = 0
				elif not other[to[0]]:
					other[to[0]] = wall
			elif use:
				floor.grid[face][y][x] = wall
	return {"cells": len(cells), "lostProps": props, "lostFaces": faces}


def set_wall(floor, x, y, face, number, one_side=False):
	"""境界に置く。既定では、使うグリッドのある両側に置く。"""
	floor.grid[face][y][x] = number if floor.used(x, y) else 0
	to = floor.neighbour(x, y, face)
	if not one_side and to and floor.used(*to):
		floor.grid[model.OPPOSITE[face]][to[1]][to[0]] = number


def wall(floor, parts, slot, faces=(), around=None, oneSide=False):
	registered(floor, "wall", slot)
	targets = [tuple(f) for f in faces]
	if around:
		x, y, w, h = around
		cells = set(inside(floor, around))
		for i, j in cells:
			targets += [(i, j, f) for f, edge in (("north", j == y + h - 1), ("south", j == y), ("east", i == x + w - 1), ("west", i == x)) if edge and floor.used(i, j)]
	if not targets:
		fail("面を X,Y,north の形で指定するか、around で範囲を指定してください", code="arguments")
	for x, y, face in targets:
		if face not in model.WALLS:
			fail(f"壁の面は {'、'.join(model.WALLS)} で指定してください: {face}")
		to = floor.neighbour(x, y, face) if floor.inside(x, y) else None
		if oneSide or not (to and floor.used(*to)):
			used(floor, x, y)
		set_wall(floor, x, y, face, slot, oneSide)
	return {"faces": len(targets)}


def weights(floor, kind, to):
	"""番号 → 割合 を確かめる。"""
	out = {}
	for k, v in to.items():
		try:
			number = int(k)
		except ValueError:
			fail(f"割合は 番号 → 数値 で指定してください: {k}")
		if not fields.is_number(v) or v <= 0:
			fail(f"割合は 0 より大きい数値にしてください: {k}")
		out[registered(floor, kind, number)] = v
	return out or fail("割合を 1 つ以上指定してください")


def mix(floor, parts, kind, rect, source, to, seed=None):
	"""source 番のものを、割合に従って置き換える。壁は、境界ごとに 1 度だけ選ぶ。"""
	registered(floor, kind, source)
	choices = weights(floor, kind, to)
	seed = random.randrange(2 ** 31) if seed is None else seed
	rng, count = random.Random(seed), 0
	def pick():
		return rng.choices(list(choices), list(choices.values()))[0]
	cells = [c for c in inside(floor, rect) if floor.used(*c)]
	if kind != "wall":
		grid = floor.grid[kind]
		for x, y in cells:
			if grid[y][x] == source:
				grid[y][x] = pick()
				if not grid[y][x]:
					floor.grid[kind + "Turn"][y][x] = 0
				count += 1
		return {"changed": count, "seed": seed}
	done = set()
	for x, y in cells:
		for face in model.WALLS:
			if floor.grid[face][y][x] != source or (x, y, face) in done:
				continue
			number, to_cell = pick(), floor.neighbour(x, y, face)
			floor.grid[face][y][x] = number
			done.add((x, y, face))
			other = model.OPPOSITE[face]
			if to_cell and floor.used(*to_cell) and floor.grid[other][to_cell[1]][to_cell[0]] == source and (*to_cell, other) not in done:
				floor.grid[other][to_cell[1]][to_cell[0]] = number
				done.add((*to_cell, other))
			count += 1
	return {"changed": count, "seed": seed}


def surface(floor, parts, kind, rect, slot=None, turn=None):
	"""床か天井を変える。使わないグリッドの番号も変え、隣の穴の側面に使う。"""
	if slot is None and turn is None:
		fail("slot か turn を指定してください", code="arguments")
	if slot is not None:
		registered(floor, kind, slot)
	if turn is not None and turn not in range(4):
		fail("turn は 0～3 にしてください")
	grid, turns = floor.grid[kind], floor.grid[kind + "Turn"]
	cells = inside(floor, rect)
	for x, y in cells:
		if slot is not None:
			grid[y][x] = slot
		if turn is not None:
			turns[y][x] = turn
		if not grid[y][x]:
			turns[y][x] = 0
	return {"cells": len(cells)}


def zone(floor, parts, rect, set):
	cells = inside(floor, rect)
	environment.enlist(floor, parts, set)
	for x, y in cells:
		floor.grid["zone"][y][x] = set
	return {"cells": len(cells)}


#-----------------------------------------------------------
# 柱

def pillar(floor, parts, slot, corner=None, oneSide=None):
	registered(floor, "pillar", slot)
	if (corner is None) == (oneSide is None):
		fail("角 X,Y か、片側の X,Y,NE のどちらか 1 つを指定してください", code="arguments")
	if oneSide:
		x, y, place = oneSide
		used(floor, x, y)
		floor.grid[place][y][x] = slot
		return {"places": 1}
	if not (0 <= corner[0] <= floor.width and 0 <= corner[1] <= floor.height):
		fail(f"角は 0,0～{floor.width},{floor.height} で指定してください")
	places = rules.around(floor, *corner)
	if not places:
		fail(f"角 {corner[0]},{corner[1]} の周りに、使うグリッドがありません", floor.id, "cell_unused")
	for x, y, place in places:
		floor.grid[place][y][x] = slot
	return {"places": len(places)}


def pillar_auto(floor, parts, slot, rect=None, ratio=0, seed=None):
	"""必要な角で、柱のない所に置く。ratio で、壁に接するほかの角にも混ぜる。"""
	registered(floor, "pillar", slot, False)
	if rect:
		inside(floor, rect)
	if not 0 <= ratio <= 1:
		fail("ratio は 0～1 にしてください")
	seed = random.randrange(2 ** 31) if seed is None else seed
	rng, count, arches = random.Random(seed), 0, rules.View(floor, parts).arches
	for cx, cy in rules.corners(floor, rect):
		places = rules.around(floor, cx, cy)
		empty = [(x, y, p) for x, y, p in places if not floor.grid[p][y][x]]
		if not empty:
			continue
		need = rules.needs_pillar(floor, cx, cy, arches)
		if not need and (len(empty) < len(places) or not any(rules.walls_at(floor, cx, cy)) or rng.random() >= ratio):
			continue
		for x, y, p in empty:
			floor.grid[p][y][x] = slot
		count += 1
	return {"corners": count, "seed": seed}


#-----------------------------------------------------------
# 置物と階段

def placement(floor, parts, slot, at, anchor, scale):
	"""指定のない位置と向き。壁のアンカーでは、部屋の内側を向け、壁の表面に接する位置に置く。"""
	view, (x, y) = rules.View(floor, parts), at
	kind, entry = view.props[slot], floor.slot("prop", slot)
	decal = kind == "decal"
	if anchor not in model.WALLS:
		gap = (rules.DECAL_GAP if anchor == "floor" else -rules.DECAL_GAP) if decal else 0
		return [0, gap, 0], 0
	depth = view.surface[floor.grid[anchor][y][x]]
	if decal:
		depth += rules.DECAL_GAP
	elif kind == "effect":
		depth += parts.effects.get(entry["part"].partition("/")[2], {}).get("size", [0, 0, 0])[2] / 2 * scale
	elif kind != "particle":
		# モデルの原点から、壁に付く背面までの距離
		depth -= min(0, (parts.find(entry["part"]) or {"bounds": {"min": [0, 0, 0]}})["bounds"]["min"][2]) * scale
	depth = math.ceil(round(depth * 100, 6)) / 100
	dx, dy = model.step(anchor)
	return [-dx * depth, 0, -dy * depth], 0 if decal else (ANGLES[anchor] + 180) % 360


def _reach(info, decal, on):
	"""壁際に寄せるものの、原点から、壁の側の端と、右の壁の側の端までの距離（m）。壁を背にしたとき、モデルの +X が右の壁を向く。"""
	low, high = info["bounds"]["min"], info["bounds"]["max"]
	if decal:
		# 面に沿わせるので、絵の上下が奥行きになる。上は、床では壁の側、天井では部屋の側を向く
		return high[1] if on == "floor" else -low[1], high[0]
	return -low[2], high[0]


def _parent(view, name, at, own, point):
	"""そのグリッドで、標準の親にする置物の id。own の取り付け位置が空いているものに限り、point に近いものを選ぶ。なければ None。"""
	floor, found = view.floor, []
	for i in at_cell(floor, at):
		prop = floor.props[i]
		if floor.slots["prop"][prop["slot"]]["part"] != name or view.props[prop["slot"]] in family.ALONE + family.LEAVES:
			continue
		if any(p.get("parent") == prop["id"] and p.get("mount") == own for p in floor.props):
			continue
		flat = view.flat[i]
		dx, dy = model.step(flat["anchor"]) if flat["anchor"] in model.WALLS else (0, 0)
		gap = math.dist(point, (flat["offset"][0] + dx * family.HALF, flat["offset"][2] + dy * family.HALF)) if point else 0
		found.append((gap, i, prop["id"]))
	return min(found)[2] if found else None


def standard(floor, parts, slot, at, scale=1, anchor=None, point=None):
	"""パーツの置き方（parts.json の placement）に従う、{anchor, offset, rotation} か {parent, mount}。

	置き方がないか、そのグリッドに付ける相手がないか、指定した anchor に合わなければ None。
	壁や角は、point（グリッドの中央から東と北へのずれ。m）に最も近いものを選び、省けば北から右回りに最初のものとする。扉とアーチには付けない。
	"""
	entry, view = floor.slot("prop", slot), rules.View(floor, parts)
	info = parts.find(entry["part"]) or {}
	rule = info.get("placement")
	if not rule or anchor and rule["on"] != ("wall" if anchor in model.WALLS else anchor):
		return None
	(x, y), on, align, gap = at, rule["on"], rule.get("align"), rule.get("gap", 0)
	if on == "prop":
		if view.props[slot] in family.ALONE:
			return None
		up, name = rule["parent"], f"{entry['part'].partition('/')[0]}/{rule['parent']['part']}"
		known = up["mount"] in [m["id"] for m in (parts.find(name) or {}).get("mounts", ())]
		found = _parent(view, name, at, up["mount"] if known else None, point)
		return None if found is None else {"parent": found, **({"mount": up["mount"]} if known else {})}

	def near(*faces):
		"""面か角の、マウスからの近さ。小さいほど近い。"""
		steps = [model.step(f) for f in faces]
		return -sum(a * b for step in steps for a, b in zip(step, point)) if point else 0
	walls = [anchor] if anchor in model.WALLS else sorted((w for w in model.WALLS if view.solid[floor.grid[w][y][x]]), key=near)
	if on == "wall":
		if not walls:
			return None
		where, angle = placement(floor, parts, slot, at, walls[0], scale)
		dx, dy = model.step(walls[0])
		return {"anchor": walls[0], "offset": [round(where[0] - dx * gap, 2) + 0.0, round(rule["height"] - family.HALF, 2), round(where[2] - dy * gap, 2) + 0.0], "rotation": angle}
	where, angle = placement(floor, parts, slot, at, on, scale)
	if align == "pillar":
		corners = {"pillarNE": ("north", "east"), "pillarSE": ("south", "east"), "pillarSW": ("south", "west"), "pillarNW": ("north", "west")}
		found = sorted((p for p in corners if floor.grid[p][y][x]), key=lambda p: near(*corners[p]))
		if not found:
			return None
		where = [where[0] + family.HALF * sum(model.step(f)[0] for f in corners[found[0]]), where[1], where[2] + family.HALF * sum(model.step(f)[1] for f in corners[found[0]])]
	elif align in ("wall", "corner"):
		right = {w: model.WALLS[(i + 1) % 4] for i, w in enumerate(model.WALLS)}
		# 隅がなければ、壁際に置く
		found = sorted((w for w in walls if right[w] in walls), key=lambda w: near(w, right[w])) if align == "corner" else []
		back = next(iter(found or walls), None)
		if back is None:
			return None
		decal = view.props[slot] == "decal"
		for face, reach in zip((back, right[back]) if found else (back,), _reach(info, decal, on)):
			dx, dy = model.step(face)
			away = family.HALF - math.ceil(round((view.surface[floor.grid[face][y][x]] + gap + reach * scale) * 100, 6)) / 100
			where = [where[0] + dx * away, where[1], where[2] + dy * away]
		angle = (ANGLES[back] if on == "floor" else -ANGLES[model.OPPOSITE[back]]) % 360 if decal else family.INWARD[back]
	return {"anchor": on, "offset": [round(v, 2) + 0.0 for v in where], "rotation": angle}


def _upright(anchor):
	"""Y 軸で回す置物の、始めの向き。"""
	return family.INWARD.get(anchor, 0)


def _axis(floor, parts, prop, axis, angle):
	"""prop に回す軸を付け、その軸での始めの回転を返す。angle は、Y 軸のときの値。"""
	if axis not in model.AXES:
		fail(f"axis は {'、'.join(model.AXES)} のどれかにしてください", code="arguments")
	if axis == "y":
		return angle
	registered(floor, "prop", prop["slot"])
	if not family.choosable(rules.View(floor, parts), prop):
		fail("軸を選べるのは、壁に付けた置物だけです。デカールと階段では選べません", floor.id)
	prop["axis"] = axis
	return 0


def _checked(floor, prop):
	issues = []
	model.check_prop(floor, prop, "prop", issues)
	if issues:
		raise ToolError("value_invalid", f"置物を置けません: {issues[0]['message']}", issues[0]["path"], issues)
	return model.tidy_prop(prop)


def at_cell(floor, at):
	"""グリッドにある置物の、props の番号。子は、最も上の親のグリッドにあるものとする。"""
	return [i for i, root in enumerate(family.roots(floor)) if root["at"] == list(at)]


def check_crowd(floor, before, parts):
	"""置物が増えて、1 グリッドの最大数を超えたグリッドがあれば止める。before は、変える前の family.crowds。"""
	for at, n in family.crowds(floor).items():
		if n > parts.crowd and n > before[at]:
			fail(f"{at[0]},{at[1]} には、置物をこれ以上追加できません。1 グリッドの最大数（{parts.crowd} 個）に達しています", floor.id, "props_full")


def _find(floor, at, index, id):
	"""指した置物の、props の番号。id か、グリッドの中で何番目かで指す。"""
	if id is not None:
		if at is not None:
			fail("グリッドと id は、どちらか 1 つを指定してください", code="arguments")
		found = next((i for i, p in enumerate(floor.props) if p["id"] == id), None)
		if found is None:
			fail(f"id が {id} の置物はありません", floor.id, "not_found")
		return found
	if at is None:
		fail("グリッドか id を指定してください", code="arguments")
	found = at_cell(floor, at)
	if not 0 <= index < len(found):
		fail(f"{at[0]},{at[1]} に {index} 番目の置物はありません（{len(found)} 個）", floor.id, "not_found")
	return found[index]


def _put(floor, i, prop):
	"""i 番目（len なら最後）を prop にする。親子のつながりが正しくなければ、何も変えない。"""
	props = list(floor.props)
	props[i:i + 1] = [_checked(floor, prop)]
	issues = []
	if "parent" in prop:
		model.check_family(props, "props", issues)
	if issues:
		raise ToolError("value_invalid", f"置物を置けません: {issues[0]['message']}", floor.id, issues)
	floor.props = props
	return props[i]


def _scale(value):
	"""入力した縮尺を確かめる。"""
	issues = []
	fields.number(value, "scale", *model.SCALE_INPUT, issues, 1)
	if issues:
		fail(f"縮尺は、{issues[0]['message']}")


def prop_add(floor, parts, at=None, slot=0, anchor=None, parent=None, mount=None, offset=None, rotation=None, scale=1, animation=None, axis=None):
	registered(floor, "prop", slot)
	_scale(scale)
	prop = {"id": family.new_id(floor), "slot": slot}
	if (at is None) == (parent is None):
		fail("グリッドか parent の、どちらか 1 つを指定してください", code="arguments")
	usual = None
	if parent is None:
		if not floor.inside(*at):
			used(floor, *at)
		if anchor and anchor not in model.ANCHORS:
			fail(f"anchor は {'、'.join(model.ANCHORS)} のどれかにしてください")
		if offset is None:
			usual = standard(floor, parts, slot, at, scale, anchor)
		if usual and "parent" in usual:
			parent, mount = usual["parent"], mount or usual.get("mount")
	if parent is None:
		anchor = anchor or (usual or {}).get("anchor", "floor")
		where, angle = (usual["offset"], usual["rotation"]) if usual else placement(floor, parts, slot, at, anchor, scale)
		prop.update(at=list(at), anchor=anchor)
		if axis:
			angle = _axis(floor, parts, prop, axis, angle)
	else:
		if anchor:
			fail("anchor は、親を持つ置物には指定できません", code="arguments")
		if axis not in (None, "y"):
			fail("親を持つ置物は、親の上下の軸（y）だけで回せます", code="arguments")
		where, angle = [0, 0, 0], 0
		prop["parent"] = parent
	if mount:
		prop["mount"] = mount
	prop.update(offset=where if offset is None else offset, rotation=angle if rotation is None else rotation, scale=scale)
	if animation is not None:
		prop["animation"] = animation
	prop = _put(floor, len(floor.props), prop)
	return {"index": len(at_cell(floor, family.roots(floor)[-1]["at"])) - 1, "id": prop["id"], "prop": prop}


def prop_set(floor, parts, at=None, index=0, id=None, to=None, anchor=None, parent=None, mount=None, keep=False, unset=(), axis=None, **changes):
	i = _find(floor, at, index, id)
	old, changes = floor.props[i], {k: v for k, v in changes.items() if v is not None}
	prop = copy.deepcopy(old)
	if "scale" in changes:
		_scale(changes["scale"])
	if parent is not None:
		if to or anchor:
			fail("to と anchor は、parent と同時に指定できません", code="arguments")
		up = next((j for j, p in enumerate(floor.props) if p["id"] == parent), None)
		if up is None:
			fail(f"id が {parent} の置物はありません", floor.id, "not_found")
		if parent != old.get("parent"):
			prop = {k: v for k, v in prop.items() if k not in ("at", "anchor", "mount", "axis")}
			if keep:
				view = rules.View(floor, parts)
				near = family.attached(view, view.flat[i], family.exact(view)[up], mount)
				if near["rotation"] is None and changes.get("rotation") is None:
					fail("傾きが親と違うため、今の向きのまま付けられません。先に、向きを親に合わせてください", floor.id)
				prop.update(near)
			else:
				prop.update(offset=[0, 0, 0], rotation=0)
		prop["parent"] = parent
	elif keep:
		fail("keep は、parent と一緒に指定してください", code="arguments")
	elif "parent" in prop and (to or anchor):
		fail("親を持つ置物は、親に合わせて動きます。offset でずらすか、先に prop detach で切り離してください", floor.id)
	if to:
		prop["at"] = list(to)
	if anchor:
		prop["anchor"] = anchor
	if mount:
		prop["mount"] = mount
	if axis and "parent" in prop:
		if axis != "y":
			fail("親を持つ置物は、親の上下の軸（y）だけで回せます", code="arguments")
	elif axis and axis != prop.get("axis", "y"):
		prop["rotation"] = _axis(floor, parts, {**prop, **changes}, axis, _upright(prop["anchor"]))
		prop["axis"] = axis
	elif "axis" in prop and family.axis_of(rules.View(floor, parts), {**prop, **changes}) == "y":
		# 基準か番号を変えて軸を選べなくなったら、始めの姿勢に戻す
		del prop["axis"]
		prop["rotation"] = placement(floor, parts, changes.get("slot", prop["slot"]), prop["at"], prop["anchor"], 1)[1]
	prop.update(changes)
	for k in unset:
		if k not in ("animation", "mount"):
			fail(f"取り除けるのは animation と mount だけです: {k}", code="arguments")
		prop.pop(k, None)
	return {"prop": _put(floor, i, prop)}


def prop_copy(floor, parts, at=None, index=0, id=None, to=None, offset=None, rotation=None):
	"""置物を、子孫も含めて複製する。親があれば、同じ親に付ける。"""
	i = _find(floor, at, index, id)
	source = floor.props[i]
	if rules.View(floor, parts).props[source["slot"]] in ("stairsUp", "stairsDown"):
		fail("階段は複製できません。stairs add で置いてください", floor.id)
	if to and "parent" in source:
		fail("親を持つ置物は、別のグリッドへ複製できません。offset でずらすか、先に prop detach で切り離してください", floor.id)
	wanted = family.descendants(floor, source["id"])
	over = family.crowded(floor, i, to, parts.crowd)
	if over:
		(x, y), count, number = over
		fail(f"{x},{y} には置物が {count} 個あり、{number} 個を複製すると、1 グリッドの最大数（{parts.crowd} 個）を超えます", floor.id, "props_full")
	family_props = [p for p in floor.props if p["id"] in wanted]
	numbers = {p["id"]: i for i, p in enumerate(family_props, family.new_id(floor))}
	new = []
	for p in family_props:
		p = {**copy.deepcopy(p), "id": numbers[p["id"]]}
		if p.get("parent") in numbers:
			p["parent"] = numbers[p["parent"]]
		if p["id"] == numbers[source["id"]]:
			p.update({k: v for k, v in (("at", to and list(to)), ("offset", offset and list(offset)), ("rotation", rotation)) if v is not None})
		new.append(_checked(floor, p))
	floor.props = [*floor.props, *new]
	return {"id": numbers[source["id"]], "copied": len(new), "prop": next(p for p in new if p["id"] == numbers[source["id"]])}


def _detach(floor, parts, targets):
	"""今の位置のまま、面を親とする置物にする。"""
	view = rules.View(floor, parts)
	found = {i: family.detached(view, i) for i in targets}
	if None in found.values():
		fail("親と一緒に傾いているため、今の向きのまま切り離せません。先に、親の回転か、この置物の向きを 0 にしてください", floor.id)
	floor.props = [_checked(floor, found[i]) if i in targets else p for i, p in enumerate(floor.props)]


def prop_detach(floor, parts, at=None, index=0, id=None):
	i = _find(floor, at, index, id)
	if "parent" not in floor.props[i]:
		fail(f"id が {floor.props[i]['id']} の置物に、親はありません", floor.id)
	_detach(floor, parts, {i})
	return {"prop": floor.props[i]}


def prop_remove(floor, parts, at=None, index=None, id=None, all=False, detachChildren=False):
	if (index is not None) + (id is not None) + bool(all) != 1:
		fail("index、id、all のどれか 1 つを指定してください", code="arguments")
	before = len(floor.props)
	if all:
		if at is None:
			fail("all は、グリッドと一緒に指定してください", code="arguments")
		gone = {floor.props[i]["id"] for i in at_cell(floor, at)}
	else:
		number = floor.props[_find(floor, at, index, id)]["id"]
		if detachChildren:
			_detach(floor, parts, {i for i, p in enumerate(floor.props) if p.get("parent") == number})
		gone = family.descendants(floor, number)
	floor.props = [p for p in floor.props if p["id"] not in gone]
	return {"removed": before - len(floor.props)}


def stairs(floor, parts, at, slot, direction, wall=1, noWalls=False):
	"""階段を置き、床か天井を空け、左右と奥の、何もない境界に壁を置く。すでに階段があれば、置き換える。"""
	registered(floor, "prop", slot)
	registered(floor, "wall", wall)
	used(floor, *at)
	if direction not in model.WALLS:
		fail(f"direction は {'、'.join(model.WALLS)} のどれかにしてください")
	view, (x, y) = rules.View(floor, parts), at
	kind = view.props[slot]
	if kind not in ("stairsUp", "stairsDown"):
		fail(f"prop の {slot} 番は階段ではありません", floor.id)
	if tuple(at) in view.stairs():
		_, old = stairs_at(floor, view, at)
		stairs_remove(floor, parts, at)
		if not noWalls:
			_swap(floor, view, x, y, model.OPPOSITE[old], model.OPPOSITE[direction])
	surface(floor, parts, "floor" if kind == "stairsDown" else "ceiling", [x, y, 1, 1], 0)
	if not noWalls:
		for face in model.WALLS:
			if face != model.OPPOSITE[direction] and not floor.grid[face][y][x]:
				set_wall(floor, x, y, face, wall)
	return {"kind": kind, **prop_add(floor, parts, at, slot, rotation=ANGLES[direction])}


def stairs_at(floor, view, at):
	"""グリッドの階段の (props の番号, 進む向き)。"""
	used(floor, *at)
	for i, p in enumerate(floor.props):
		if p.get("at") == list(at) and view.props[p["slot"]] in ("stairsUp", "stairsDown"):
			return i, min(ANGLES, key=lambda k: abs((p["rotation"] - ANGLES[k] + 180) % 360 - 180))
	fail(f"{at[0]},{at[1]} に階段はありません", floor.id, "not_found")


def _swap(floor, view, x, y, front, new):
	"""階段の正面が front から new へ変わったとき、new の壁を、開いていた front に移す。new の先が使わないグリッドなら、何もしない。"""
	to, number = floor.neighbour(x, y, new), floor.grid[new][y][x]
	if front != new and to and floor.used(*to) and view.solid[number] and not floor.grid[front][y][x]:
		set_wall(floor, x, y, front, number)
		set_wall(floor, x, y, new, 0)


def stairs_remove(floor, parts, at):
	"""階段を取り除き、空けた床か天井を、階段の正面のグリッドと同じものでふさぐ。周りの壁は残す。"""
	view, (x, y) = rules.View(floor, parts), at
	i, direction = stairs_at(floor, view, at)
	name = "floor" if view.props[floor.props[i]["slot"]] == "stairsDown" else "ceiling"
	grid, turns, to = floor.grid[name], floor.grid[name + "Turn"], floor.neighbour(x, y, model.OPPOSITE[direction])
	if not grid[y][x]:
		if to and floor.used(*to):
			grid[y][x], turns[y][x] = grid[to[1]][to[0]], turns[to[1]][to[0]]
		elif floor.slot(name, 1):
			grid[y][x] = 1
	return prop_remove(floor, parts, id=floor.props[i]["id"])


def stairs_turn(floor, parts, at, steps=1, noWalls=False):
	"""階段を、その場で右へ 90 度ずつ回す。noWalls なら、周りの壁を変えない。"""
	view = rules.View(floor, parts)
	i, direction = stairs_at(floor, view, at)
	order = list(ANGLES)
	new = order[(order.index(direction) + steps) % 4]
	floor.props[i] = {**floor.props[i], "rotation": ANGLES[new]}
	if not noWalls:
		_swap(floor, view, *at, model.OPPOSITE[direction], model.OPPOSITE[new])
	return {"direction": new}


#-----------------------------------------------------------
# 場所ごとの指定

def face(floor, parts, places=(), rect=None, passable=None, animation=None, attributes=None, unset=()):
	"""rect を指定すると、範囲の使うグリッドの床をまとめて変える。"""
	targets = [tuple(p) for p in places]
	if rect:
		targets += [(x, y, "floor") for x, y in inside(floor, rect) if floor.used(x, y)]
	if not targets or passable is None and animation is None and not attributes and not unset:
		fail("場所と、変える内容を指定してください", code="arguments")
	for x, y, place in targets:
		if place not in model.PLACES:
			fail(f"場所は {'、'.join(model.PLACES)} のどれかにしてください: {place}")
		if not floor.inside(x, y):
			used(floor, x, y)
		value = copy.deepcopy(floor.faces.get((x, y, place), {}))
		for k in unset:
			head, _, name = k.partition(".")
			if k in ("passable", "animation", "attributes"):
				value.pop(k, None)
			elif head == "attributes" and name:
				value.get("attributes", {}).pop(name, None)
			else:
				fail(f"取り除けるのは passable、animation、attributes、attributes.名前 です: {k}", code="arguments")
		if passable is not None:
			value["passable"] = passable
		if animation is not None:
			value["animation"] = animation
		if attributes:
			value.setdefault("attributes", {}).update(attributes)
		issues = []
		model.check_face(place, value, f"{x},{y},{place}", issues)
		if issues:
			raise ToolError("value_invalid", issues[0]["message"], issues[0]["path"], issues)
		value = {k: v for k, v in value.items() if v != {}}
		if value:
			floor.faces[x, y, place] = value
		else:
			floor.faces.pop((x, y, place), None)
	return {"places": len(targets)}


#-----------------------------------------------------------
# 壁の差し替えと、壁に付いた置物

def shifted(floor, before, parts):
	"""壁の表面の深さが変わった面に付いている置物。[(props の番号, 深さの差)]。"""
	old, new, out = rules.View(before, parts), rules.View(floor, parts), []
	known = {repr(p) for p in before.props}
	for i, p in enumerate(floor.props):
		# 子は、親と一緒に動く
		if "parent" in p:
			continue
		x, y = p["at"]
		if p["anchor"] not in model.WALLS or not before.inside(x, y) or repr(p) not in known:
			continue
		a, b = before.grid[p["anchor"]][y][x], floor.grid[p["anchor"]][y][x]
		if a and b and abs(new.surface[b] - old.surface[a]) > 1e-6:
			out.append((i, new.surface[b] - old.surface[a]))
	return out


def fit(floor, moves):
	"""置物を、深さの差だけグリッドの内側へ動かす。"""
	for i, depth in moves:
		dx, dy = model.step(floor.props[i]["anchor"])
		x, y, z = floor.props[i]["offset"]
		floor.props[i] = _checked(floor, {**floor.props[i], "offset": [round(x - dx * depth, 2), y, round(z - dy * depth, 2)]})
