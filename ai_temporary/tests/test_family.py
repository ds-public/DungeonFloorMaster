"""置物の親子。位置の計算、編集、検査、書き出し。"""

import copy
import json
import math
import random
from types import SimpleNamespace

import numpy as np
import pytest
from test_editing import PARTS as PLAIN, SLOTS, do, fails

from dungeon_floor_master.errors import ToolError
from dungeon_floor_master.files import deploy
from dungeon_floor_master.floor import binary, compare, family, inspect, model, rules
from dungeon_floor_master.gui import moving
from dungeon_floor_master.layout.arrange import Layout, matrix, prop_matrix

MOUNTS = [{"id": "fire", "position": [.1, .5, .3]}, {"id": "top", "position": [0, 1, 0]}]


def make_parts():
	parts = copy.deepcopy(PLAIN)
	# 1 グリッドに深い親子を作るため、最大数を上限まで上げておく
	parts.crowd = model.CROWD[1]
	parts.sets["t"]["torch"]["mounts"] = MOUNTS
	parts.sets["t"]["fire"] = {"id": "fire", "kind": "particle", "description": "", "bounds": {"min": [-1, -1, -1], "max": [1, 2, 1]}, "materials": [],
		"behaviors": [{"name": "burn", "lights": [{"name": "Fire", "position": [0, .2, .1], "color": "#FF8040", "power": 2, "range": 9}]}, {"name": "low"}], "animations": [{"name": "burn", "loop": True}, {"name": "low", "loop": True}], "idle": "burn"}
	return parts


PARTS = make_parts()
BARREL, TORCH, MOSS, SPARKS, FIRE = 2, 3, 4, 5, 6


@pytest.fixture
def floor(monkeypatch):
	monkeypatch.setattr("test_editing.PARTS", PARTS)
	f = model.Floor("a", 8, 6)
	f.part_set = "t"
	f.slots = {k: [s and dict(s) for s in v] for k, v in SLOTS.items()}
	f.slots["prop"].append({"part": "t/fire"})
	do(f, "cell", rect=[0, 0, 8, 6], use=True)
	return f


def view(floor):
	return rules.View(floor, PARTS)


def matrices(floor):
	"""id → 置いた行列。"""
	v = view(floor)
	return {p["id"]: prop_matrix(q, v.props[q["slot"]]) for p, q in zip(floor.props, v.flat)}


def grow(floor, seed, count=30, scales=(1, .5, 2)):
	"""でたらめな親子。"""
	r = random.Random(seed)
	for _ in range(count):
		uppers = [p["id"] for p in floor.props if p["slot"] in (BARREL, TORCH)]
		values = {"slot": r.choice((BARREL, TORCH, TORCH, SPARKS, FIRE)), "offset": [r.randrange(-100, 100) / 100 for _ in range(3)], "rotation": r.randrange(3600) / 10, "scale": 1}
		if uppers and r.random() < .7:
			up = r.choice(uppers)
			values.update(parent=up, **({"mount": r.choice(("fire", "top"))} if next(p for p in floor.props if p["id"] == up)["slot"] == TORCH and r.random() < .6 else {}))
		else:
			values.update(at=[r.randrange(8), r.randrange(6)], anchor=r.choice(model.ANCHORS), scale=r.choice(scales))
		do(floor, "prop add", **values)
	return floor


def tilt(floor, seed):
	"""壁の置物の半分を、X 軸か Z 軸で回す。"""
	r, v = random.Random(seed), view(floor)
	for p in list(floor.props):
		if p.get("anchor") in model.WALLS and v.props[p["slot"]] not in family.ALONE and r.random() < .5:
			do(floor, "prop set", id=p["id"], axis=r.choice("xz"), rotation=r.choice((0, 90, 180, r.randrange(3600) / 10)))
	return floor


#-----------------------------------------------------------
# 位置の計算

@pytest.mark.parametrize("seed", range(6))
def test_tilted(floor, seed):
	"""傾いた置物と、その子孫も、行列を順に掛けたものと同じ所に置く。書き出しでは、傾いたものだけに姿勢を付ける。"""
	tilt(grow(floor, seed, 40), seed)
	v, known = view(floor), {p["id"]: p for p in floor.props}
	def world(p):
		if "parent" in p:
			start = next((m["position"] for m in MOUNTS if m["id"] == p.get("mount")), [0, 0, 0])
			x, y, z = p["offset"]
			return world(known[p["parent"]]) @ matrix(start) @ matrix((-x, y, z)) @ matrix((0, 0, 0), -p["rotation"], p["scale"])
		if "axis" not in p:
			return prop_matrix(p, v.props[p["slot"]])
		# 壁の内側を向く姿勢から、モデル自身の軸で回す。Z は、正面から見て右回りを正とする
		a = math.radians(p["rotation"]) * (1 if p["axis"] == "x" else -1)
		c, s, turn = math.cos(a), math.sin(a), np.eye(4)
		i, j = {"x": (1, 2), "z": (0, 1)}[p["axis"]]
		turn[i, i] = turn[j, j] = c
		turn[i, j], turn[j, i] = -s, s
		return prop_matrix({**p, "rotation": family.INWARD[p["anchor"]]}, "object") @ turn
	flat, tilted = v.flat, 0
	for p, q, root in zip(floor.props, flat, family.roots(floor)):
		if v.props[p["slot"]] == "effect" and "parent" in p and root["anchor"] == "ceiling":
			continue
		assert np.allclose(prop_matrix(q, v.props[p["slot"]]), world(p), atol=.0081), p
		assert "axis" not in q and "frame" not in q and ("posture" not in q or root.get("axis"))
		tilted += "posture" in q
		if "posture" in q:
			assert q["rotation"] == 0 and np.linalg.norm(q["posture"]) == pytest.approx(1, abs=2e-4)
	assert tilted
	out = deploy.flattened(floor, PARTS)
	assert binary.decode(binary.encode(out, [{"id": "base"}], None))[0].to_json() == {**out.to_json(), "description": ""}


@pytest.mark.parametrize("anchor, normal", [("north", (0, 0, -1)), ("east", (-1, 0, 0)), ("south", (0, 0, 1)), ("west", (1, 0, 0))])
def test_axis(floor, anchor, normal):
	"""0 度でグリッドの内側を向く。Z は部屋から見て右回り、X は上側が手前に倒れる。向きの計算は、フロアの座標（東、上、北）で確かめる。"""
	p = do(floor, "prop add", at=[2, 2], slot=BARREL, anchor=anchor, axis="z")["prop"]
	assert p["axis"] == "z" and p["rotation"] == 0
	straight = view(floor).flat[0]
	assert "posture" not in straight and straight["rotation"] == family.INWARD[anchor]
	assert np.allclose(np.array(family.frame(straight))[:, 2], normal, atol=1e-9)
	do(floor, "prop set", at=[2, 2], rotation=90)
	m = np.array(family.frame(view(floor).flat[0]))
	# 部屋から見た右は、内側を向いた置物から見た左
	assert np.allclose(m[:, 2], normal, atol=1e-3) and np.allclose(m[:, 1], -np.array(family.frame(straight))[:, 0], atol=1e-3)
	do(floor, "prop set", at=[2, 2], axis="x")
	assert floor.props[0]["axis"] == "x" and floor.props[0]["rotation"] == 0
	do(floor, "prop set", at=[2, 2], rotation=90)
	m = np.array(family.frame(view(floor).flat[0]))
	assert np.allclose(m[:, 1], normal, atol=1e-3) and np.allclose(m[:, 0], np.array(family.frame(straight))[:, 0], atol=1e-3)
	# Y に戻すと、保存する値は軸のない今までの形になる
	assert "axis" not in do(floor, "prop set", at=[2, 2], axis="y")["prop"] and floor.props[0]["rotation"] == family.INWARD[anchor]


def test_axis_rules(floor):
	"""軸を選べるのは、壁に付けた、階段でもデカールでもない、親のない置物だけ。"""
	add = lambda **k: do(floor, "prop add", **k)["prop"]
	a, b, moss = add(at=[1, 1], slot=BARREL)["id"], add(at=[1, 1], slot=TORCH, anchor="west", axis="x", rotation=20)["id"], add(at=[1, 1], slot=MOSS, anchor="west")["id"]
	child = add(parent=b, slot=BARREL, rotation=30)["id"]
	for number in (a, moss, child):
		with pytest.raises(ToolError):
			do(floor, "prop set", id=number, axis="z")
		do(floor, "prop set", id=number, axis="y")
	for values in ({"at": [1, 1], "axis": "z"}, {"parent": a, "axis": "z"}, {"at": [1, 1], "anchor": "west", "axis": "w"}):
		with pytest.raises(ToolError):
			add(slot=BARREL, **values)
	# 別の壁へ移しても軸を保ち、床へ移すか、選べない種類に替えると、始めの姿勢に戻る
	get = lambda number: next(p for p in floor.props if p["id"] == number)
	do(floor, "prop set", id=b, anchor="north")
	assert (get(b)["axis"], get(b)["rotation"]) == ("x", 20)
	do(floor, "prop set", id=b, anchor="floor")
	assert "axis" not in get(b) and get(b)["rotation"] == 0
	issues = []
	model.check_prop(floor, {**get(a), "axis": "z"}, "p", issues)
	model.check_prop(floor, {**get(a), "axis": "q"}, "p", issues)
	model.check_prop(floor, {**get(a), "axis": "y"}, "p", issues)
	assert len(issues) == 2


def test_axis_detach(floor):
	"""今の位置のまま、付けて切り離せる。1 つの軸で表せない姿勢では、何も変えずに止める。"""
	up = do(floor, "prop add", at=[3, 3], slot=TORCH, anchor="east", axis="z", rotation=40)["id"]
	child = do(floor, "prop add", parent=up, slot=BARREL, offset=[.5, .25, .1])["id"]
	before = matrices(floor)[child]
	do(floor, "prop detach", id=child)
	found = floor.props[1]
	assert (found["axis"], found["rotation"]) == ("z", 40) and np.allclose(matrices(floor)[child], before, atol=.006)
	do(floor, "prop set", id=child, parent=up, keep=True)
	assert floor.props[1]["offset"] == [.5, .25, .1] and floor.props[1]["rotation"] == 0
	do(floor, "prop set", id=child, rotation=25)
	same = copy.deepcopy(floor.props)
	with pytest.raises(ToolError):
		do(floor, "prop detach", id=child)
	with pytest.raises(ToolError):
		do(floor, "prop remove", id=up, detachChildren=True)
	other = do(floor, "prop add", at=[3, 3], slot=BARREL)["id"]
	with pytest.raises(ToolError):
		do(floor, "prop set", id=other, parent=up, keep=True)
	assert floor.props[:2] == same


@pytest.mark.parametrize("rotate, flip", [(90, None), (180, None), (270, None), (0, "x"), (0, "y"), (90, "x")])
def test_axis_copy(floor, rotate, flip):
	"""範囲を回転、反転しても、壁から見た姿勢を保つ。反転では、Z 軸の向きだけが反対になる。"""
	from dungeon_floor_master.floor import region
	for i, (axis, angle) in enumerate((("z", 30), ("x", 15))):
		do(floor, "prop add", at=[i, 0], slot=BARREL, anchor="north", axis=axis, rotation=angle)
	region.copy_region(floor, floor, PARTS, [0, 0, 2, 1], [4, 3], rotate, flip)
	found = {p["axis"]: p["rotation"] for p in floor.props[2:]}
	assert found == {"z": 330 if flip else 30, "x": 15}


#-----------------------------------------------------------
# 位置の計算（親子）

@pytest.mark.parametrize("seed", range(6))
def test_flat_matches_matrices(floor, seed):
	"""親の行列、取り付け位置、ずれ、回転、縮尺を順に掛けたものと同じ位置になる。"""
	grow(floor, seed)
	v, known = view(floor), {p["id"]: p for p in floor.props}
	def world(p):
		if "parent" not in p:
			return prop_matrix(p, v.props[p["slot"]])
		up = known[p["parent"]]
		start = next((m["position"] for m in MOUNTS if m["id"] == p.get("mount")), [0, 0, 0])
		x, y, z = p["offset"]
		# モデルは +Z が正面で、+X は左
		return world(up) @ matrix(start) @ matrix((-x, y, z)) @ matrix((0, 0, 0), -p["rotation"], p["scale"])
	for p, m in zip(floor.props, matrices(floor).values()):
		lift = 0
		if v.props[p["slot"]] == "effect" and "parent" in p and family.roots(floor)[floor.props.index(p)]["anchor"] == "ceiling":
			lift = np.linalg.norm(m[:3, 1])		# 天井を基準とするエフェクトは、上面の位置で表す
		assert np.allclose(m - [[0] * 4, [0, 0, 0, lift], [0] * 4, [0] * 4], world(p), atol=.0051 + .002), p


def test_directions(floor):
	"""北を向く親では、右が東、前が北になる。東を向く親では、右が南、前が東になる。"""
	for angle, expected in ((0, [1, .5, 2]), (90, [2, .5, -1])):
		up = do(floor, "prop add", at=[1, 1], slot=BARREL, rotation=angle)["id"]
		do(floor, "prop add", parent=up, slot=BARREL, offset=[1, .5, 2], rotation=30)
		assert view(floor).flat[-1] == {"slot": BARREL, "at": [1, 1], "anchor": "floor", "offset": expected, "rotation": angle + 30, "scale": 1}


def test_deep_chain(floor):
	"""深さを制限しない。"""
	floor.props = [{"id": 1, "slot": BARREL, "at": [0, 0], "anchor": "floor", "offset": [0, 0, 0], "rotation": 0, "scale": 1}]
	floor.props += [{"id": i, "slot": BARREL, "parent": i - 1, "offset": [0, 0, .01], "rotation": 0, "scale": 1} for i in range(2, 1900)]
	random.Random(1).shuffle(floor.props)
	floor = model.Floor.from_json(floor.to_json())
	last = next(i for i, p in enumerate(floor.props) if p["id"] == 1899)
	assert view(floor).flat[last]["offset"] == [0, 0, 18.98] and not inspect.families(floor, PARTS)
	assert family.descendants(floor, 1) == set(range(1, 1900))


#-----------------------------------------------------------
# 形式

@pytest.mark.parametrize("change, path", [
	(lambda p: p[1].update(at=[0, 0]), "props[1].at"), (lambda p: p[1].update(anchor="floor"), "props[1].anchor"), (lambda p: p[0].update(mount="fire"), "props[0].mount"),
	(lambda p: p[1].update(parent=9), "props[1].parent"), (lambda p: p[1].update(parent=2), "props[1].parent"), (lambda p: p[1].update(parent=3), "props[1].parent"),
	(lambda p: p[1].update(id=1), "props[1].id"), (lambda p: p[1].update(id=0), "props[1].id"), (lambda p: p[1].update(id=True), "props[1].id"), (lambda p: p[1].update(parent="1"), "props[1].parent"), (lambda p: p[1].update(mount=""), "props[1].mount"),
	(lambda p: p[0].pop("at"), "props[0].at"),
])
def test_invalid(floor, change, path):
	up = do(floor, "prop add", at=[0, 0], slot=TORCH)["id"]
	do(floor, "prop add", parent=do(floor, "prop add", parent=up, slot=TORCH)["id"], slot=FIRE)
	value = floor.to_json()
	assert model.Floor.from_json(value).to_json() == value
	change(value["props"])
	with pytest.raises(ToolError) as e:
		model.Floor.from_json(value)
	assert path in [i["path"] for i in e.value.issues]


def test_copy(floor):
	"""子孫も含めて複製し、id と親だけを付け替える。親のある置物は、同じ親に付ける。"""
	up = do(floor, "prop add", at=[2, 2], slot=TORCH, anchor="west", offset=[.3, .5, .4], rotation=80, scale=1.2, axis="y")["id"]
	child = do(floor, "prop add", parent=up, mount="top", slot=TORCH, offset=[.1, 0, .2], rotation=20, scale=.8, animation="")["id"]
	do(floor, "prop add", parent=child, mount="fire", slot=FIRE)
	before = copy.deepcopy(floor.props)
	out = do(floor, "prop copy", id=up, offset=[.3, .5, -1])
	assert (out["id"], out["copied"]) == (4, 3) and floor.props[:3] == before
	assert floor.props[3:] == [{**before[0], "id": 4, "offset": [.3, .5, -1]}, {**before[1], "id": 5, "parent": 4}, {**before[2], "id": 6, "parent": 5}]
	assert do(floor.copy(), "prop copy", id=up, rotation=0)["prop"]["rotation"] == 0
	# 途中の置物は、元と同じ親に付ける
	out = do(floor, "prop copy", id=child, offset=[1, 0, 0])
	assert out["copied"] == 2 and floor.props[6:] == [{**before[1], "id": 7, "offset": [1, 0, 0]}, {**before[2], "id": 8, "parent": 7}]
	# 別のグリッドへも置ける。元の値とは共有しない
	barrel = do(floor, "prop add", at=[1, 1], slot=BARREL)["id"]
	assert do(floor, "prop copy", id=barrel, to=[2, 1])["prop"]["at"] == [2, 1] and floor.props[-2]["at"] == [1, 1]
	assert floor.props[-1]["offset"] is not floor.props[-2]["offset"]
	fails("value_invalid", floor, "prop copy", id=child, to=[1, 1])
	fails("not_found", floor, "prop copy", id=99)


def test_ids_are_given(floor):
	"""番号のない置物には、使っていない番号を付ける。"""
	for _ in range(3):
		do(floor, "prop add", at=[0, 0], slot=BARREL)
	value = floor.to_json()
	del value["props"][0]["id"], value["props"][1]["id"]
	assert [p["id"] for p in model.Floor.from_json(value).props] == [4, 5, 3]


#-----------------------------------------------------------
# 編集

def test_children_follow(floor):
	torch = do(floor, "prop add", at=[2, 2], slot=TORCH, anchor="west")["id"]
	out = do(floor, "prop add", parent=torch, mount="fire", slot=FIRE)
	assert (out["index"], out["id"]) == (1, 2) and out["prop"] == {"id": 2, "slot": FIRE, "parent": 1, "mount": "fire", "offset": [0, 0, 0], "rotation": 0, "scale": 1}
	before = matrices(floor)
	do(floor, "prop set", id=torch, to=[4, 3], offset=[.5, 0, 1])
	do(floor, "prop set", at=[4, 3], index=1, rotation=5)
	after = matrices(floor)
	assert np.allclose(after[2][:3, 3] - before[2][:3, 3], after[1][:3, 3] - before[1][:3, 3], atol=.011)
	assert do(floor, "prop remove", at=[4, 3], index=0)["removed"] == 2 and not floor.props


def test_operations_fail(floor):
	torch = do(floor, "prop add", at=[2, 2], slot=TORCH)["id"]
	child = do(floor, "prop add", parent=torch, slot=TORCH)["id"]
	fails("arguments", floor, "prop add", slot=FIRE)
	fails("arguments", floor, "prop add", at=[0, 0], parent=torch, slot=FIRE)
	fails("arguments", floor, "prop add", parent=torch, anchor="floor", slot=FIRE)
	fails("value_invalid", floor, "prop add", parent=9, slot=FIRE)
	fails("value_invalid", floor, "prop set", id=torch, parent=child)
	fails("value_invalid", floor, "prop set", id=torch, parent=torch)
	fails("value_invalid", floor, "prop set", id=torch, mount="fire")
	fails("value_invalid", floor, "prop set", id=child, to=[0, 0])
	fails("value_invalid", floor, "prop set", id=child, anchor="floor")
	fails("value_invalid", floor, "prop detach", id=torch)
	fails("not_found", floor, "prop set", id=9, scale=1)
	fails("not_found", floor, "prop set", id=torch, parent=9)
	fails("arguments", floor, "prop set", scale=1)
	fails("arguments", floor, "prop set", at=[2, 2], id=torch, scale=1)
	fails("arguments", floor, "prop set", id=torch, keep=True)
	fails("arguments", floor, "prop remove", id=torch, all=True)
	fails("arguments", floor, "prop remove", all=True)


@pytest.mark.parametrize("seed", range(4))
def test_detach_and_attach_keep_places(floor, seed):
	"""切り離しても、今の位置のまま付け直しても、どれも動かない。"""
	grow(floor, seed, scales=(1, 2))
	r, start = random.Random(seed), matrices(floor)
	def still(margin):
		now = matrices(floor)
		for k, m in now.items():
			assert np.allclose(m, start[k], atol=margin), floor.props
	for p in [p for p in floor.props if "parent" in p][::2]:
		do(floor, "prop detach", id=p["id"])
	still(.03)
	for p in [p for p in floor.props if "at" in p and p["slot"] in (SPARKS, FIRE)]:
		near = [q["id"] for q in floor.props if q["slot"] == TORCH and family.roots(floor)[floor.props.index(q)]["at"] == p["at"]]
		if near:
			do(floor, "prop set", id=p["id"], parent=r.choice(near), mount="top", keep=True)
	still(.06)


def test_remove_keeps_children(floor):
	torch = do(floor, "prop add", at=[2, 2], slot=TORCH, anchor="north")["id"]
	child = do(floor, "prop add", parent=torch, mount="top", slot=TORCH)["id"]
	do(floor, "prop add", parent=child, mount="fire", slot=FIRE)
	before = matrices(floor)
	assert do(floor, "prop remove", id=torch, detachChildren=True)["removed"] == 1
	assert ["parent" in p for p in floor.props] == [False, True] and all(np.allclose(m, before[k], atol=.011) for k, m in matrices(floor).items())


def test_reparent_resets_offset(floor):
	a, b = (do(floor, "prop add", at=[i, 0], slot=TORCH)["id"] for i in (0, 1))
	fire = do(floor, "prop add", parent=a, mount="fire", slot=FIRE, offset=[1, 0, 0])["id"]
	assert do(floor, "prop set", id=fire, parent=a, mount="top")["prop"]["offset"] == [1, 0, 0]
	assert do(floor, "prop set", id=fire, parent=b)["prop"] == {"id": fire, "slot": FIRE, "parent": b, "offset": [0, 0, 0], "rotation": 0, "scale": 1}
	do(floor, "prop set", id=fire, mount="top")
	assert "mount" not in do(floor, "prop set", id=fire, unset=["mount"])["prop"]


def test_cells_take_families(floor):
	"""親のグリッドを消す、縮める、上書きすると、子孫も消える。"""
	torch = do(floor, "prop add", at=[6, 2], slot=TORCH)["id"]
	do(floor, "prop add", parent=torch, slot=FIRE, offset=[-15, 0, 0])
	assert do(floor.copy(), "cell", rect=[6, 2, 1, 1], use=False)["lostProps"] == 2
	assert do(floor.copy(), "floor resize", size=[5, 5], force=True)["props"] == 2
	assert do(floor.copy(), "copy", rect=[0, 0, 1, 1], to=[6, 2])["lostProps"] == 2
	other = floor.copy()
	do(other, "prop set", id=2, scale=2)
	assert compare.cells(floor, other) == {(6, 2)}


@pytest.mark.parametrize("rotate, flip", [(90, None), (180, None), (270, None), (0, "x"), (0, "y"), (90, "x")])
def test_copy_keeps_families(floor, rotate, flip):
	"""複製したものは、元の親子を解消してから複製したものと同じ所に来る。取り付け位置が左右の中央なら、反転でも変わらない。"""
	up = do(floor, "prop add", at=[0, 1], slot=TORCH, anchor="west", offset=[.3, 0, .4], rotation=80)["id"]
	child = do(floor, "prop add", parent=up, mount="top", slot=BARREL, offset=[.5, 0, .25], rotation=20)["id"]
	do(floor, "prop add", parent=child, slot=TORCH, offset=[0, .2, .3], rotation=10)
	plain = floor.copy()
	while any("parent" in p for p in plain.props):
		do(plain, "prop detach", id=next(p["id"] for p in plain.props if "parent" in p))
	for f in (floor, plain):
		do(f, "copy", rect=[0, 0, 2, 2], to=[4, 3], rotate=rotate, **({"flip": flip} if flip else {}))
	assert [p.get("parent") for p in floor.props] == [None, 1, 2, None, 4, 5]
	a, b = matrices(floor), matrices(plain)
	assert all(np.allclose(a[k], b[k], atol=.021) for k in a)


#-----------------------------------------------------------
# 検査

def codes(floor):
	return [(i["code"], i["level"]) for i in inspect.families(floor, PARTS)]


def test_checks(floor):
	torch = do(floor, "prop add", at=[2, 2], slot=TORCH)["id"]
	child = do(floor, "prop add", parent=torch, slot=BARREL)["id"]
	assert codes(floor) == []
	for slot in (0, 1, MOSS):
		f = floor.copy()
		do(f, "prop set", id=child, slot=slot)
		assert codes(f) == [("prop_parent", "error")]
	for slot in (0, 1, MOSS, SPARKS, FIRE):
		f = floor.copy()
		do(f, "prop set", id=torch, slot=slot)
		assert codes(f) == [("prop_parent", "error")]
	for values, code in (({"mount": "none"}, ("mount_missing", "warning")), ({"scale": 2}, None), ({"offset": [15, 0, 0]}, ("prop_limit", "error"))):
		f = floor.copy()
		do(f, "prop set", id=torch, scale=1.6 if "scale" in values else 1.4)
		do(f, "prop set", id=child, **values)
		assert codes(f) == ([code] if code else [("prop_limit", "error")])
	do(floor, "prop set", id=torch, scale=.1)
	do(floor, "prop set", id=child, scale=.1)
	assert codes(floor) == []
	do(floor, "prop add", parent=child, slot=BARREL, scale=.9)
	assert codes(floor) == [("prop_limit", "error")]


def test_detached_scale(floor):
	"""入力は 0.1 刻みだが、切り離したものは、掛け合わせた縮尺をそのまま持つ。"""
	torch = do(floor, "prop add", at=[2, 2], slot=TORCH, scale=.8)["id"]
	child = do(floor, "prop add", parent=torch, slot=BARREL, scale=.8)["id"]
	assert do(floor, "prop detach", id=child)["prop"]["scale"] == .64
	assert do(floor, "prop set", id=child, rotation=10)["prop"]["scale"] == .64
	fails("value_invalid", floor, "prop set", id=child, scale=.65)


def test_parts_missing(floor):
	"""パーツが見つからないときは、取り付け位置のことは知らせず、親の原点に置く。"""
	floor.slots["prop"][TORCH] = {"part": "t/none"}
	torch = do(floor, "prop add", at=[2, 2], slot=TORCH, offset=[1, 0, 0])["id"]
	do(floor, "prop add", parent=torch, mount="fire", slot=FIRE)
	assert codes(floor) == [] and view(floor).flat[1]["offset"] == [1, 0, 0]


#-----------------------------------------------------------
# 配置と書き出し

def test_particle_layout(floor):
	"""指定のない挙動は先頭のもの、空の文字列は止めたものになる。"""
	torch = do(floor, "prop add", at=[2, 2], slot=TORCH, anchor="west")["id"]
	for name in (None, "low", ""):
		do(floor, "prop add", parent=torch, mount="fire", slot=FIRE, **({} if name is None else {"animation": name}))
	layout = Layout(view(floor))
	assert [(i.kind, i.action, i.cells, i.where) for i, _, _ in layout.props][1:] == [("particle", a, ((2, 2),), (2, 2, 11 + n)) for n, a in enumerate(("burn", "low", None))]
	floor.slots["prop"][FIRE]["animation"] = "low"
	assert Layout(view(floor), layout).props[1][0].action == "low"
	assert not inspect.places(floor, PARTS)
	do(floor, "prop set", id=2, animation="none")
	assert [i["code"] for i in inspect.places(floor, PARTS)] == ["animation_missing"]
	# 壁では、粒子の範囲によらず、表面に置く
	assert do(floor, "prop add", at=[0, 0], anchor="west", slot=FIRE)["prop"]["offset"] == [.25, 0, 0]


@pytest.mark.parametrize("seed", range(4))
def test_deploy_is_flat(floor, seed):
	"""書き出したものは親子を持たず、置いた位置は変わらない。"""
	grow(floor, seed, scales=(1, .8, 1.3))
	for p in floor.props[::3]:
		p["scale"] = .7
	out = deploy.contents(floor, PARTS, "a", ("json", "binary"))
	value = json.loads(out["Floors/a.json"])
	assert not any({"id", "parent", "mount"} & set(p) for p in value["props"])
	again = binary.decode(out["Floors/a.bytes"])[0]
	assert value["environments"][0]["fog"]["end"] == 27
	for p, q in zip(floor.props, again.props, strict=True):
		q["id"] = p["id"]
	same = [np.allclose(a, b, atol=1e-6) for a, b in zip(matrices(floor).values(), matrices(again).values())]
	assert all(same) and len(same) == len(floor.props) == len(binary.decode(out["Floors/a.bytes"])[0].props)
	exact = family.exact(view(floor))
	assert max(abs(math.log(p["scale"] / q["scale"])) for p, q in zip(value["props"], exact)) < .001


@pytest.mark.parametrize("scale", [1, 1.5])
@pytest.mark.parametrize("slot", [BARREL, SPARKS, FIRE])
@pytest.mark.parametrize("up", [{"anchor": "floor", "rotation": 40, "offset": [1, 0, .5]}, {"anchor": "ceiling"}, {"anchor": "west", "axis": "z", "rotation": 30}, {"anchor": "north"}])
def test_joined(floor, up, slot, scale):
	"""取り付け位置に付けたときの見た目は、実際に付けた結果と同じになる。付けると、その位置は空きでなくなる。"""
	do(floor, "prop add", at=[2, 2], slot=TORCH, scale=scale, **up)
	before = view(floor)
	assert family.free(before, 0) == ["fire", "top"]
	item = Layout(before).props[0][0]
	at = item.matrix @ [*MOUNTS[0]["position"], 1]
	for dx in (0, 40):
		values, shown = moving.joined(before, SimpleNamespace(item=item.moved(dx, 0), index=0, name="fire"), slot)
		assert np.allclose(shown.matrix[:3, 3], at[:3] + (dx, 0, 0), atol=.006)
	do(floor, "prop add", **values)
	after = view(floor)
	made = Layout(after).props[1][0]
	assert np.allclose(made.matrix, shown.matrix - np.outer((1, 0, 0, 0), (0, 0, 0, 40))) and made.action == shown.action
	assert family.free(after, 0) == ["top"] and family.free(after, 1) == []
