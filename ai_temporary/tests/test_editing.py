"""マップを変える操作。Floor を直接使い、ファイルを介さずに確かめる。"""

import itertools
import json
import random

import pytest
from conftest import catalog

from dungeon_floor_master.errors import ToolError
from dungeon_floor_master.floor import environment, inspect, model, operations, region, rules, textmap

EXTRA = [("bridge", "floor"), ("grate", "floor"), ("stairs_up", "stairsUp"), ("stairs_down", "stairsDown"), ("moss", "decal"), ("deep", "wall")]


def make_parts():
	"""穴の側面、階段、デカール、壁の表面の深さを加えたパーツ。"""
	parts = {p["id"]: p for p in catalog()["parts"]}
	for name, kind in EXTRA:
		parts[name] = {**parts["wall"], "id": name, "kind": kind}
	parts["floor"]["side"] = "side"
	parts["deep"]["surface"] = 0.4
	parts["torch"]["bounds"] = {"min": [-0.1, 0, -0.12], "max": [0.1, 1, 0.2]}
	return inspect.Parts({"t": parts}, {"sparks": {"size": [1, 1, 1]}})


PARTS = make_parts()
SLOTS = {
	"wall": [None, {"part": "t/wall"}, {"part": "t/frame", "door": "t/door"}, {"part": "t/arch"}, {"part": "t/deep"}],
	"floor": [None, {"part": "t/floor"}, {"part": "t/bridge"}], "ceiling": [None, {"part": "t/ceiling"}], "pillar": [None, {"part": "t/pillar"}, {"part": "t/pillar", "animation": "a"}],
	"prop": [{"part": "t/stairs_down"}, {"part": "t/stairs_up"}, {"part": "t/barrel"}, {"part": "t/torch"}, {"part": "t/moss"}, {"part": "effect/sparks"}],
}


@pytest.fixture
def floor():
	f = model.Floor("a", 8, 6)
	f.slots = {k: [s and dict(s) for s in v] for k, v in SLOTS.items()}
	return f


def do(f, name, **values):
	"""操作を行い、結果の形式が正しいことも確かめる。"""
	out, warnings = operations.run(f, PARTS, name, values)
	model.Floor.from_json(json.loads(json.dumps(f.to_json())))
	return out if not warnings else (out, [w["code"] for w in warnings])


def fails(code, f, name, **values):
	before = f.to_json()
	with pytest.raises(ToolError) as e:
		operations.run(f.copy(), PARTS, name, values)
	assert e.value.code == code, e.value.message
	assert f.to_json() == before


def faces(f, x, y):
	return [f.grid[w][y][x] for w in model.WALLS]


def randomize(f, seed):
	"""あらゆる項目をでたらめに埋めたフロア。"""
	r = random.Random(seed)
	f.environments = ["base", "b", "c"]
	for y in range(f.height):
		for x in range(f.width):
			used = f.grid["cells"][y][x] = r.random() < .75
			f.grid["zone"][y][x] = r.randrange(3)
			f.grid["floor"][y][x], f.grid["ceiling"][y][x] = r.choice([0, 1, 1, 2]), r.choice([0, 1, 1])
			for g in ("floor", "ceiling"):
				f.grid[g + "Turn"][y][x] = r.randrange(4) if f.grid[g][y][x] else 0
			for w in model.WALLS:
				f.grid[w][y][x] = r.choice([0, 0, 1, 2, 3, 4]) if used else 0
			for p in model.PILLARS:
				f.grid[p][y][x] = r.randrange(3) if used else 0
			if used and r.random() < .5:
				f.props.append({"id": len(f.props) + 1, "slot": r.choice([2, 3, 4, 4, 5]), "at": [x, y], "anchor": r.choice(model.ANCHORS), "offset": [r.randrange(-200, 200) / 100, .5, r.randrange(-200, 200) / 100], "rotation": r.randrange(3600) / 10, "scale": 1.5})
			if used and r.random() < .3:
				f.faces[x, y, r.choice(model.WALLS)] = {"passable": r.random() < .5, "attributes": {"a": x}}
	return f


#-----------------------------------------------------------
# グリッドと壁

def test_cell(floor):
	assert do(floor, "cell", rect=[1, 1, 3, 2], use=True)["cells"] == 6
	assert faces(floor, 1, 1) == [0, 0, 1, 1] and faces(floor, 3, 2) == [1, 1, 0, 0] and faces(floor, 2, 1) == [0, 0, 1, 0]
	assert floor.grid["floor"][1][1] == floor.grid["ceiling"][1][1] == 1
	do(floor, "cell", rect=[4, 1, 1, 1], use=True)
	assert faces(floor, 3, 1) == [0, 0, 1, 0] and faces(floor, 4, 1) == [1, 1, 1, 0]
	do(floor, "ground", rect=[2, 1, 1, 1], slot=0)
	assert do(floor, "cell", rect=[1, 1, 3, 2], use=True)["cells"] == 0 and floor.grid["floor"][1][2] == 0
	do(floor, "prop add", at=[2, 1], slot=2)
	do(floor, "face set", places=[[2, 1, "north"]], attributes={"a": 1})
	assert do(floor, "cell", rect=[2, 1, 1, 1], use=False, wall=4) == {"cells": 1, "lostProps": 1, "lostFaces": 1}
	assert faces(floor, 1, 1)[1] == 4 and faces(floor, 2, 2)[2] == 4 and faces(floor, 2, 1) == [0] * 4
	fails("value_invalid", floor, "cell", rect=[7, 0, 2, 1], use=True)
	fails("slot_undefined", floor, "cell", rect=[0, 0, 1, 1], use=True, wall=9)


def test_cell_loop(floor):
	floor.loop["x"] = True
	do(floor, "cell", rect=[0, 0, 8, 1], use=True)
	assert faces(floor, 0, 0) == faces(floor, 7, 0) == [1, 0, 1, 0]
	do(floor, "wall", faces=[[7, 0, "east"]], slot=2)
	assert faces(floor, 0, 0)[3] == 2


def test_wall(floor):
	do(floor, "cell", rect=[0, 0, 4, 4], use=True)
	do(floor, "wall", faces=[[1, 1, "north"], [2, 2, "west"]], slot=2)
	assert faces(floor, 1, 2) == [0, 2, 2, 0] and faces(floor, 1, 1)[0] == faces(floor, 2, 2)[3] == 2
	do(floor, "wall", faces=[[1, 1, "north"]], slot=0, oneSide=True)
	assert faces(floor, 1, 1)[0] == 0 and faces(floor, 1, 2)[2] == 2
	assert do(floor, "wall", around=[1, 1, 2, 2], slot=1)["faces"] == 8
	assert faces(floor, 1, 1) == [0, 0, 1, 1] and faces(floor, 0, 1)[1] == 1
	# 使わないグリッドの側から指定しても、使うグリッドの面に置く
	do(floor, "wall", faces=[[4, 0, "west"]], slot=3)
	assert faces(floor, 3, 0)[1] == 3 and faces(floor, 4, 0)[3] == 0
	fails("cell_unused", floor, "wall", faces=[[4, 0, "west"]], slot=3, oneSide=True)
	fails("cell_unused", floor, "wall", faces=[[6, 0, "west"]], slot=3)
	fails("value_invalid", floor, "wall", faces=[[1, 1, "floor"]], slot=1)
	fails("value_invalid", floor, "wall", faces=[[9, 1, "north"]], slot=1)
	fails("arguments", floor, "wall", slot=1)


def test_mix(floor):
	do(floor, "cell", rect=[0, 0, 8, 6], use=True)
	do(floor, "wall", faces=[[x, y, "north"] for x in range(8) for y in range(5)], slot=1)
	do(floor, "wall", faces=[[0, 0, "north"]], slot=0, oneSide=True)
	other = floor.copy()
	a, b = (do(f, "wall mix", rect=[0, 0, 8, 6], **{"from": 1, "to": {"1": 1, "4": 1}}, seed=7) for f in (floor, other))
	assert a == b and floor.to_json() == other.to_json()
	assert {v for w in model.WALLS for row in floor.grid[w] for v in row} == {0, 1, 4}
	assert all(floor.grid["north"][y][x] == floor.grid["south"][y + 1][x] for x in range(1, 8) for y in range(5)) and floor.grid["north"][0][0] == 0
	do(floor, "ground", rect=[0, 0, 8, 6], slot=1, turn=3)
	do(floor, "ground mix", rect=[0, 0, 8, 6], **{"from": 1, "to": {"0": 1, "1": 1}}, seed=1)
	assert all((n == 0) == (t == 0) for n, t in zip(b"".join(floor.grid["floor"]), b"".join(floor.grid["floorTurn"])))
	fails("value_invalid", floor, "ground mix", rect=[0, 0, 1, 1], **{"from": 1, "to": {"1": 0}})


def test_surface_and_zone(floor):
	do(floor, "ground", rect=[0, 0, 2, 2], slot=2, turn=1)
	assert (floor.grid["floor"][1][1], floor.grid["floorTurn"][1][1]) == (2, 1)
	do(floor, "ground", rect=[0, 0, 1, 1], turn=2)
	do(floor, "ground", rect=[1, 0, 1, 1], slot=0)
	assert bytes(floor.grid["floor"][0][:2]) == b"\2\0" and bytes(floor.grid["floorTurn"][0][:2]) == b"\2\0"
	fails("arguments", floor, "ceiling", rect=[0, 0, 1, 1])
	fails("value_invalid", floor, "ceiling", rect=[0, 0, 1, 1], turn=4)
	fails("not_found", floor, "zone", rect=[0, 0, 1, 1], set=1)


#-----------------------------------------------------------
# 柱

def test_needs_pillar_all_combinations():
	"""角に集まる 4 つの境界と 4 つのグリッドの、すべての組み合わせ。"""
	# 角 (2, 2) を囲むグリッド: 北東、南東、南西、北西
	cells = [(2, 2), (2, 1), (1, 1), (1, 2)]
	sides = [((1, 2, "east"), (2, 2, "west")), ((2, 2, "south"), (2, 1, "north")), ((1, 1, "east"), (2, 1, "west")), ((1, 2, "south"), (1, 1, "north"))]
	for used in itertools.product((0, 1), repeat=4):
		for walls in itertools.product((0, 1), repeat=4):
			f = model.Floor("a", 4, 4)
			for (x, y), u in zip(cells, used):
				f.grid["cells"][y][x] = u
			real = []
			for w, pair in zip(walls, sides):
				placed = False
				for x, y, face in pair:
					if w and f.used(x, y):
						f.grid[face][y][x] = placed = True
				real.append(int(placed))
			if sum(real) == 1:
				expected = True
			elif sum(real) == 2 and real[0] != real[2]:
				# 北と東なら、内側は北東のグリッド
				inner = {(1, 1, 0, 0): 0, (0, 1, 1, 0): 1, (0, 0, 1, 1): 2, (1, 0, 0, 1): 3}[tuple(real)]
				expected = any(u for i, u in enumerate(used) if i != inner)
			else:
				expected = False
			assert rules.needs_pillar(f, 2, 2) == (expected and any(used)), (used, walls)


def test_pillars(floor):
	do(floor, "cell", rect=[0, 0, 4, 4], use=True)
	assert do(floor, "pillar auto", slot=1)["corners"] == 0
	do(floor, "wall", around=[1, 1, 2, 2], slot=1)
	do(floor, "pillar", oneSide=[1, 1, "pillarSW"], slot=2)
	assert [i["code"] for i in inspect.shapes(floor, PARTS, False)] == ["pillar_missing"] * 4
	assert do(floor, "pillar auto", slot=1)["corners"] == 4
	assert floor.grid["pillarSW"][1][1] == 2 and floor.grid["pillarNE"][0][0] == 1
	assert not inspect.shapes(floor, PARTS, False)
	count = do(floor, "pillar auto", slot=1, ratio=1)["corners"]
	assert count == 16 + 4		# 外周の角と、内側の部屋の辺の途中
	do(floor, "pillar", corner=[2, 2], slot=2)
	assert floor.grid["pillarNE"][1][1] == floor.grid["pillarSW"][2][2] == 2
	fails("cell_unused", floor, "pillar", corner=[6, 5], slot=1)
	fails("arguments", floor, "pillar", slot=1)


#-----------------------------------------------------------
# 通行

def test_move_all_combinations(floor):
	"""手前の面、指定、行き先の床と使用の、すべての組み合わせ。奥の面は影響しない。"""
	do(floor, "cell", rect=[1, 1, 2, 1], use=True)
	for near, far, passable, ground, used in itertools.product(range(5), (0, 1), (None, True, False), (0, 1, 2), (0, 1)):
		f = floor.copy()
		f.grid["east"][1][1], f.grid["west"][1][2] = near, far
		f.grid["floor"][1][2] = ground
		if passable is not None:
			f.faces[1, 1, "east"] = {"passable": passable}
		f.grid["cells"][1][2] = used
		view = rules.View(f, PARTS)
		open_ = near in (0, 2, 3) if passable is None else passable
		assert (view.move(1, 1, "east") == (2, 1)) == bool(open_ and ground and used)
		assert view.move(1, 1, "east", ghost=True) == (2, 1)
	view = rules.View(floor, PARTS)
	assert view.move(7, 0, "east", ghost=True) is None
	floor.loop["x"] = True
	assert view.move(7, 0, "east", ghost=True) == (0, 0)


def test_unreachable(floor):
	do(floor, "cell", rect=[0, 0, 5, 1], use=True)
	do(floor, "wall", faces=[[2, 0, "east"]], slot=1)
	assert rules.unreachable(rules.View(floor, PARTS)) == [(3, 0), (4, 0)]
	# 一方通行でも、行ければ問題にしない
	do(floor, "wall", faces=[[2, 0, "east"]], slot=0, oneSide=True)
	assert rules.unreachable(rules.View(floor, PARTS)) == []
	do(floor, "wall", faces=[[2, 0, "east"]], slot=1)
	do(floor, "wall", faces=[[3, 0, "west"]], slot=0, oneSide=True)
	assert rules.unreachable(rules.View(floor, PARTS)) == [(3, 0), (4, 0)]


#-----------------------------------------------------------
# 置物、階段、場所ごとの指定

def test_props(floor):
	do(floor, "cell", rect=[0, 0, 2, 2], use=True)
	torch = do(floor, "prop add", at=[0, 0], slot=3, anchor="west")["prop"]
	assert (torch["offset"], torch["rotation"]) == ([0.37, 0, 0], 90)
	assert do(floor, "prop add", at=[1, 1], slot=3, anchor="north", scale=2)["prop"]["offset"] == [0, 0, -0.49]
	assert do(floor, "prop add", at=[0, 0], slot=4, anchor="south")["prop"] == {"id": 3, "slot": 4, "at": [0, 0], "anchor": "south", "offset": [0, 0, 0.26], "rotation": 0, "scale": 1}
	assert do(floor, "prop add", at=[0, 0], slot=4, anchor="ceiling")["prop"]["offset"] == [0, -0.01, 0]
	assert do(floor, "prop add", at=[0, 0], slot=5, anchor="west")["prop"]["offset"] == [0.75, 0, 0]
	assert do(floor, "prop add", at=[0, 0], slot=2, rotation=-90, offset=[1, 0, -1.25])["index"] == 4
	assert do(floor, "prop set", at=[0, 0], index=4, to=[1, 0], animation="")["prop"]["rotation"] == 270
	assert "animation" not in do(floor, "prop set", at=[1, 0], unset=["animation"])["prop"]
	assert do(floor, "prop remove", at=[0, 0], index=0)["removed"] == 1
	assert do(floor, "prop remove", at=[0, 0], all=True)["removed"] == 3 and len(floor.props) == 2
	for bad in ({"scale": 3.1}, {"scale": 1.05}, {"scale": .05}, {"offset": [0, 21, 0]}, {"rotation": 361}, {"anchor": "up"}):
		fails("value_invalid", floor, "prop add", at=[0, 0], slot=2, **bad)
	fails("value_invalid", floor, "prop add", at=[0, 0], slot=5, animation="a")
	fails("slot_undefined", floor, "prop add", at=[0, 0], slot=9)
	fails("not_found", floor, "prop set", at=[0, 0], scale=1)
	fails("arguments", floor, "prop remove", at=[1, 0])


@pytest.mark.parametrize("slot, grid, code", [(0, "floor", "N"), (1, "ceiling", "U")])
def test_stairs(floor, slot, grid, code):
	do(floor, "cell", rect=[0, 0, 3, 3], use=True)
	do(floor, "wall", faces=[[1, 1, "west"]], slot=4)
	out = do(floor, "stairs add", at=[1, 1], slot=slot, direction="east")
	assert out["prop"]["rotation"] == 90 and floor.grid[grid][1][1] == 0
	assert faces(floor, 1, 1) == [1, 1, 1, 4] and faces(floor, 2, 1)[3] == 1
	assert textmap.draw(floor, PARTS)[0][-2 * 2 - 1][8] == code
	assert not [i for i in inspect.shapes(floor, PARTS) if i["code"] == "stairs_opening"]
	floor.grid[grid][1][1] = 1
	assert "stairs_opening" in [i["code"] for i in inspect.shapes(floor, PARTS)]
	fails("value_invalid", floor, "stairs add", at=[0, 0], slot=2, direction="east")
	fails("cell_unused", floor, "stairs add", at=[5, 5], slot=slot, direction="east")
	do(floor, "stairs add", at=[0, 0], slot=slot, direction="north", noWalls=True)
	assert faces(floor, 0, 0) == [0, 0, 1, 1]


@pytest.mark.parametrize("slot, grid", [(0, "floor"), (1, "ceiling")])
def test_stairs_change(floor, slot, grid):
	"""置き換えと回転では、開いている側の壁を入れ替える。消すと、空けた床か天井を、正面のグリッドと同じものでふさぐ。"""
	do(floor, "cell", rect=[0, 0, 4, 4], use=True)
	do(floor, "ground" if grid == "floor" else "ceiling", rect=[0, 0, 4, 4], slot=1)
	do(floor, "stairs add", at=[1, 1], slot=slot, direction="east")
	order = dict(zip(model.WALLS, range(4)))
	def opened():
		return [w for w in model.WALLS if not faces(floor, 1, 1)[order[w]]]
	assert opened() == ["west"]
	assert do(floor, "stairs turn", at=[1, 1])["direction"] == "south" and opened() == ["north"] and floor.props[0]["rotation"] == 180
	assert do(floor, "stairs turn", at=[1, 1], steps=-1)["direction"] == "east" and opened() == ["west"]
	do(floor, "stairs turn", at=[1, 1], noWalls=True)
	assert opened() == ["west"] and floor.props[0]["rotation"] == 180
	do(floor, "stairs turn", at=[1, 1], steps=-1, noWalls=True)
	do(floor, "stairs add", at=[1, 1], slot=1 - slot, direction="north")
	other = "ceiling" if grid == "floor" else "floor"
	assert opened() == ["south"] and len(floor.props) == 1 and floor.grid[grid][1][1] == 1 and floor.grid[other][1][1] == 0
	do(floor, "stairs add", at=[1, 1], slot=slot, direction="north")
	do(floor, "stairs remove", at=[1, 1])
	assert floor.props == [] and floor.grid[grid][1][1] == 1 and opened() == ["south"]
	fails("not_found", floor, "stairs remove", at=[1, 1])
	fails("not_found", floor, "stairs turn", at=[1, 1])


def test_faces(floor):
	do(floor, "cell", rect=[0, 0, 2, 1], use=True)
	do(floor, "face set", places=[[0, 0, "north"]], passable=True, attributes={"a": 1, "b": "x"})
	do(floor, "face set", places=[[0, 0, "north"]], attributes={"b": False}, unset=["passable", "attributes.a"])
	assert floor.faces == {(0, 0, "north"): {"attributes": {"b": False}}}
	do(floor, "face set", places=[[0, 0, "north"]], unset=["attributes"])
	assert not floor.faces
	assert do(floor, "face set", rect=[0, 0, 8, 6], attributes={"damage": 5})["places"] == 2
	fails("value_invalid", floor, "face set", places=[[0, 0, "floor"]], passable=True)
	fails("value_invalid", floor, "face set", places=[[0, 0, "ceiling"]], attributes={"a": 1})
	fails("arguments", floor, "face set", places=[[0, 0, "floor"]])


def test_surface_change(floor):
	do(floor, "cell", rect=[0, 0, 2, 1], use=True)
	do(floor, "prop add", at=[0, 0], slot=3, anchor="west", offset=[0.5, 0, 0.1])
	do(floor, "prop add", at=[0, 0], slot=4, anchor="floor")
	out, codes = do(floor.copy(), "wall", faces=[[0, 0, "west"]], slot=4)
	assert codes == ["prop_surface_changed"]
	a, b = floor.copy(), floor.copy()
	assert do(a, "wall", faces=[[0, 0, "west"]], slot=4, fitProps=True)["fitted"] == 1
	assert a.props[0]["offset"] == [0.65, 0, 0.1] and a.props[1] == floor.props[1]
	do(b, "slot clear", kind="wall", number=4)
	assert do(b, "slot set", kind="wall", number=1, part="t/deep", fitProps=True)["fitted"] == 1
	assert b.props[0]["offset"] == [0.65, 0, 0.1]
	assert "fitted" not in do(floor, "wall", faces=[[0, 0, "west"]], slot=0, fitProps=True)


#-----------------------------------------------------------
# 回転、反転、複製

@pytest.mark.parametrize("seed", range(5))
def test_transforms_return(floor, seed):
	randomize(floor, seed)
	for steps in (["r"] * 4, ["x"] * 2, ["y"] * 2, ["r", "x", "r", "x"], ["x", "y", "r", "r"]):
		block, start = (region.Block(floor, [1, 1, 5, 3], {4}) for _ in range(2))
		for s in steps:
			block.rotate() if s == "r" else block.flip(s)
		assert (block.width, block.height, block.grid, block.props, block.faces) == (start.width, start.height, start.grid, start.props, start.faces), steps


def test_rotate_once(floor):
	do(floor, "cell", rect=[0, 0, 2, 1], use=True)
	do(floor, "wall", faces=[[0, 0, "west"]], slot=2)
	do(floor, "ground", rect=[0, 0, 1, 1], slot=2, turn=3)
	do(floor, "pillar", oneSide=[0, 0, "pillarNW"], slot=1)
	do(floor, "prop add", at=[0, 0], slot=2, offset=[-1, 0, 2], rotation=350)
	do(floor, "prop add", at=[1, 0], slot=4, anchor="ceiling", rotation=30)
	do(floor, "copy", rect=[0, 0, 2, 1], to=[4, 2], rotate=90)
	assert floor.used(4, 2) and floor.used(4, 3) and not floor.used(5, 2)
	assert faces(floor, 4, 3) == [2, 1, 0, 1] and floor.grid["floorTurn"][3][4] == 0 and floor.grid["pillarNE"][3][4] == 1
	assert floor.props[2] == {"id": 3, "slot": 2, "at": [4, 3], "anchor": "floor", "offset": [2, 0, 1], "rotation": 80, "scale": 1}
	assert (floor.props[3]["at"], floor.props[3]["rotation"]) == ([4, 2], 300)


def test_copy_joins_neighbours(floor):
	do(floor, "cell", rect=[0, 0, 1, 1], use=True)
	do(floor, "wall", faces=[[0, 0, "east"]], slot=2)
	do(floor, "cell", rect=[4, 0, 3, 1], use=True)
	do(floor, "prop add", at=[5, 0], slot=2)
	assert do(floor, "copy", rect=[0, 0, 1, 1], to=[5, 0])["lostProps"] == 1
	assert faces(floor, 5, 0) == [1, 2, 1, 1] and faces(floor, 6, 0)[3] == 2 and faces(floor, 4, 0)[1] == 1
	do(floor, "copy", rect=[2, 0, 1, 1], to=[5, 0])
	assert not floor.used(5, 0)
	fails("value_invalid", floor, "copy", rect=[0, 0, 2, 1], to=[7, 0])
	fails("value_invalid", floor, "copy", rect=[0, 0, 1, 1], to=[2, 2], rotate=45)


def test_copy_overlapping(floor):
	randomize(floor, 3)
	block = region.Block(floor, [0, 0, 5, 5], {4})
	do(floor, "copy", rect=[0, 0, 5, 5], to=[2, 1])
	after = region.Block(floor, [2, 1, 5, 5], {4})
	# 複製したものには、新しい番号を付ける
	assert not {p["id"] for p in after.props} & {p["id"] for p in block.props}
	for p in after.props + block.props:
		del p["id"]
	assert after.grid == block.grid and after.props == block.props and after.faces == block.faces


def test_copy_to_other_floor(floor):
	do(floor, "cell", rect=[0, 0, 2, 1], use=True)
	do(floor, "wall", faces=[[0, 0, "east"]], slot=2)
	do(floor, "prop add", at=[0, 0], slot=3)
	other = model.Floor("b", 5, 5)
	other.slots["wall"] = [None, {"part": "t/deep"}, None, {"part": "t/wall"}]
	region.copy_region(floor, other, PARTS, [0, 0, 2, 1], [1, 1])
	assert faces(other, 1, 1) == [3, 2, 3, 3] and other.slots["wall"][2] == SLOTS["wall"][2]
	assert other.slots["prop"] == [SLOTS["prop"][3]] and other.props[0]["slot"] == 0
	model.Floor.from_json(other.to_json())


def test_copy_zones_to_other_floor():
	"""同じパーツセットのフロアへは、番号を直して環境も写す。違うセットのフロアへは写さない。"""
	parts = inspect.Parts({"t": PARTS.sets["t"]}, {}, {"t": environment.of_set("t", [{"id": i} for i in "abcd"])})
	source, target = model.Floor("a", 5, 4), model.Floor("b", 5, 4)
	source.part_set = target.part_set = "t"
	source.environments, target.environments = ["a", "b", "c", "gone"], ["c", "d"]
	source.grid["cells"][0][:4], source.grid["zone"][0][:] = b"\1\1\1\1", bytes([0, 1, 2, 3, 1])
	other = target.copy()
	region.copy_region(source, target, parts, [0, 0, 5, 1], [0, 0])
	assert [target.environments[v] for v in target.grid["zone"][0]] == ["a", "b", "c", "c", "c"]
	other.part_set, other.grid["zone"][0][:] = "u", bytes([1] * 5)
	region.copy_region(source, other, parts, [0, 0, 5, 1], [0, 0])
	assert other.environments == ["c", "d"] and list(other.grid["zone"][0]) == [1] * 5


#-----------------------------------------------------------
# 文字の地図

@pytest.mark.parametrize("seed", range(8))
@pytest.mark.parametrize("loop", [False, True])
def test_map_round_trip(floor, seed, loop):
	"""map の出力を、そのままの場所に draw しても、何も変わらない。"""
	randomize(floor, seed)
	floor.loop = {"x": loop, "y": loop}
	do(floor, "slot set", kind="floor", number=1, part="t/floor")
	for rect in (None, [2, 1, 4, 3], [7, 5, 1, 1]):
		before = floor.to_json()
		assert do(floor, "draw", map="\n".join(textmap.draw(floor, PARTS, rect)[0]) + "\n\n壁: 1 = wall")["changed"] == 0
		assert floor.to_json() == before


def test_map_wide(floor):
	do(floor, "floor resize", size=[120, 40])
	do(floor, "cell", rect=[95, 5, 20, 20], use=True)
	lines, _ = textmap.draw(floor, PARTS, [95, 5, 20, 20])
	assert [t[6] for t in lines[-3:]] == [" ", "9", "5"] and [t[16] for t in lines[-3:]] == ["1", "0", "0"]
	before = floor.to_json()
	do(floor, "draw", map="\n".join(lines))
	assert floor.to_json() == before
	small, notes = textmap.draw(floor, PARTS)
	assert len(small) == 43 and small[39 - 5][6 + 95] == "." and notes


def test_draw(floor):
	text = "\n".join(["     +1+ +", "   2 1.<=1", "     + +v+", "   1 1o ^1", "     +1+1+", "      3 4"])
	out = do(floor, "draw", map=text)
	assert out["rect"] == [3, 1, 2, 2]
	assert [floor.grid["floor"][y][x] for x, y in ((3, 2), (4, 2), (3, 1), (4, 1))] == [1, 2, 0, 1]
	assert [floor.grid["ceiling"][y][x] for x, y in ((3, 2), (4, 2), (3, 1), (4, 1))] == [1, 1, 1, 0]
	view = rules.View(floor, PARTS)
	assert view.move(4, 2, "west") and not view.move(3, 2, "east") and view.move(4, 2, "south") and not view.move(4, 1, "north")
	assert [i["at"] for i in inspect.shapes(floor, PARTS) if i["code"] == "outer_wall_missing"] == [[4, 2]]
	do(floor, "prop add", at=[3, 2], slot=2)
	assert do(floor, "draw", map="     + +\n      # \n     + +", at=[3, 2])["lostProps"] == 1
	assert not floor.used(3, 2) and faces(floor, 3, 1)[0] == 0


@pytest.mark.parametrize("text", [
	"", "壁", "     +1+\n   0 1x1\n     +1+\n      0", "     +1+\n   0 1.1\n     +9+\n      a", "     +1+\n   0 1.1\n     +1+",
	"     +1+\n   0 1.1\n   1 1.1\n     +1+\n      0", "     +1+\n   0 1.1\n     +1+\n   1 1.1\n     +1+\n      0", "     +1+1+\n   0 1.1.1\n     +1+1+\n      0 2",
	"     +1+\n   0 1N1\n     +1+\n      0", "     +1+\n   0 1.1\n     +1+\n      8", "     +1+\n   0 <.1\n     +1+\n      0",
])
def test_draw_invalid(floor, text):
	before = floor.to_json()
	with pytest.raises(ToolError):
		operations.run(floor.copy(), PARTS, "draw", {"map": text})
	assert floor.to_json() == before


def test_layers(floor):
	do(floor, "cell", rect=[0, 0, 2, 1], use=True)
	do(floor, "ground", rect=[1, 0, 1, 1], slot=2, turn=1)
	do(floor, "pillar", oneSide=[0, 0, "pillarSE"], slot=1)
	assert textmap.draw(floor, PARTS, [0, 0, 2, 1], "floor")[0] == ["   0  10 21", "      0  1"]
	assert textmap.draw(floor, PARTS, [0, 0, 2, 1], "pillar")[0] == ["   1  . . .", "   0  . * .", "      0 1 2"]


def test_describe_matches_functions(floor):
	assert json.loads(json.dumps(operations.describe())).keys() == operations.OPERATIONS.keys()
	fails("arguments", floor, "cell", rect=[0, 0, 1, 1])
	fails("arguments", floor, "cell", rect=[0, 0, 1], use=True)
	fails("arguments", floor, "cell", rect=[0, 0, 1, 1], use=True, x=1)
	fails("arguments", floor, "roof")
