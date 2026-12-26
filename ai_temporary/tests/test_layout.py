"""配置、重なりの選択、展開の範囲、移動。画面を使わない。"""

import numpy as np
import pytest
from conftest import catalog
from dungeon_kit.render import Camera

from dungeon_floor_master.floor import inspect, model, operations, rules
from dungeon_floor_master.layout import arrange, walk
from dungeon_floor_master.layout.arrange import CELL, Layout, viewpoint
from dungeon_floor_master.layout.stage import Stage, reach
from dungeon_floor_master.layout.walk import Walker

PARTS = inspect.Parts({"s": {p["id"]: p for p in catalog()["parts"]}}, set())


def new(width=9, height=9, use=True):
	floor = model.Floor("a", width, height)
	floor.slots["wall"] += [{"part": "s/wall"}, {"part": "s/frame", "door": "s/door"}, {"part": "s/arch"}]
	floor.slots["floor"].append({"part": "s/floor"})
	floor.slots["ceiling"].append({"part": "s/ceiling"})
	floor.slots["pillar"].append({"part": "s/pillar"})
	for y in range(height):
		for x in range(width):
			floor.grid["cells"][y][x] = use
			floor.grid["floor"][y][x] = floor.grid["ceiling"][y][x] = 1
	return floor


def put(floor, x, y, face, number, both=True):
	floor.grid[face][y][x] = number
	to = floor.neighbour(x, y, face)
	if both and to:
		floor.grid[model.OPPOSITE[face]][to[1]][to[0]] = number


def view(floor):
	return rules.View(floor, PARTS)


def shown(floor, eye, kind):
	layout = Layout(view(floor))
	return [i for y in range(floor.height) for x in range(floor.width) for i in layout.cell(x, y) if i.kind == kind and i.shown(np.array(eye, float))]


#-----------------------------------------------------------
# 座標と配置

def test_coordinates():
	assert arrange.place(2, 3) == (10, -15) and arrange.cell_at(10, -15) == (2, 3) and arrange.cell_at(12.4, -17.4) == (2, 3)
	for heading, ahead in ((0, (0, 0, -1)), (90, (1, 0, 0)), (180, (0, 0, 1)), (270, (-1, 0, 0))):
		eye, look, front, right = viewpoint(2, 3, heading)
		assert np.allclose(front, ahead) and np.allclose(look, ahead) and np.allclose(np.cross(front, (0, 1, 0)), right)
		assert np.allclose(eye, np.array([10, 2, -15]) - np.array(ahead) * 1.6)
	assert viewpoint(0, 0, 0, 30)[1][1] > 0


def test_walls_face_inside():
	floor = new(1, 1)
	for face in model.WALLS:
		put(floor, 0, 0, face, 1)
	walls = [i for i in Layout(view(floor)).cell(0, 0) if i.kind == "wall"]
	assert len(walls) == 4
	for item in walls:
		# 表面の向き（+Z）は、境界からグリッドの中心へ向かう
		assert np.allclose(item.matrix[:3, 2] * CELL / 2, -item.matrix[:3, 3])


def test_turn_is_clockwise():
	floor = new(1, 1)
	floor.grid["floorTurn"][0][0] = 1
	m = next(i for i in Layout(view(floor)).cell(0, 0) if i.kind == "floor").matrix
	# 北（-Z）を向いていたものが、東（+X）を向く
	assert np.allclose(m[:3, :3] @ (0, 0, -1), (1, 0, 0))


def test_prop_matrix():
	base = {"at": [1, 2], "slot": 0, "anchor": "floor", "offset": [1, .5, 2], "rotation": 0, "scale": 2}
	m = arrange.prop_matrix(base)
	assert np.allclose(m[:3, 3], (6, .5, -12)) and np.allclose(m[:3, :3] @ (0, 0, 1), (0, 0, -2))
	assert np.allclose(arrange.prop_matrix({**base, "rotation": 90})[:3, :3] @ (0, 0, 1), (2, 0, 0))
	assert np.allclose(arrange.prop_matrix({**base, "anchor": "ceiling", "offset": [0, -1, 0]})[:3, 3], (5, 4, -10))
	assert np.allclose(arrange.prop_matrix({**base, "anchor": "north", "offset": [0, 0, 0]})[:3, 3], (5, 2.5, -12.5))
	assert np.allclose(arrange.prop_matrix({**base, "anchor": "east", "offset": [0, 0, 0]})[:3, 3], (7.5, 2.5, -10))


def test_upper_walls():
	floor = new(3, 1)
	floor.grid["ceiling"][0][1] = 0
	put(floor, 1, 0, "north", 2)
	count = lambda: [i.matrix[1, 3] for i in Layout(view(floor)).cell(1, 0) if i.kind == "wall"]
	assert count() == []
	floor.upper_wall = 1
	# 番号のある北と、隣に天井のある東西。南はフロアの外で番号もない
	assert sorted(count()) == sorted([5, 10, 15] * 3)
	floor.grid["ceiling"][0][2] = 0
	assert sorted(count()) == sorted([5, 10, 15] * 2)


def test_missing_and_holes():
	floor = new(2, 1)
	floor.grid["floor"][0][0] = 0
	assert [i.part for i in Layout(view(floor)).cell(0, 0) if i.kind == "hole"] == [None]
	floor.grid["cells"][0][1] = 0
	assert Layout(view(floor)).cell(1, 0) == [] and Layout(view(floor)).cell(5, 5) == []


def deep(width=5, height=5):
	"""側面のある床 1、2 番、橋 3 番、格子の天井 2 番を持つフロア。"""
	value = {p["id"]: p for p in catalog()["parts"]}
	for name, extra in (("floor", {"side": "side"}), ("floor_b", {"side": "side_b"}), ("side", {"kind": "floorSide"}), ("side_b", {"kind": "floorSide"}), ("bridge", {}), ("grate", {"kind": "ceiling", "openAbove": True}), ("up", {"kind": "stairsUp"}), ("down", {"kind": "stairsDown"})):
		value[name] = {**value["floor"], "id": name, **extra}
		if name not in ("floor", "floor_b"):
			value[name].pop("side", None)
	floor = new(width, height)
	floor.slots["floor"] += [{"part": "s/floor_b"}, {"part": "s/bridge"}]
	floor.slots["ceiling"].append({"part": "s/grate"})
	floor.slots["prop"] += [{"part": "s/up"}, {"part": "s/down"}]
	return floor, inspect.Parts({"s": value}, set())


def sides(floor, parts, x, y):
	"""グリッドから出る側面。(境界の向き, 高さ, パーツ)。"""
	px, pz = arrange.place(x, y)
	names = {(0, -2.5): "north", (2.5, 0): "east", (0, 2.5): "south", (-2.5, 0): "west"}
	return sorted((names[i.matrix[0, 3] - px, i.matrix[2, 3] - pz], i.matrix[1, 3], i.part) for i in Layout(rules.View(floor, parts)).cell(x, y) if i.kind == "floorSide")


def test_pit_sides():
	floor, parts = deep()
	ground = floor.grid["floor"]
	ground[2][2] = 0
	ground[3][2] = 2
	found = sides(floor, parts, 2, 2)
	assert len(found) == 12 and {h for _, h, _ in found} == {0, -5, -10}
	# 側面は、隣の床の番号に合わせる
	assert {(f, p) for f, _, p in found} == {("north", "s/side_b"), ("east", "s/side"), ("south", "s/side"), ("west", "s/side")}
	items = Layout(rules.View(floor, parts)).cell(2, 2)
	assert [i.matrix[1, 3] for i in items if i.kind == "floor"] == [-15] and not [i for i in items if i.kind == "hole"]
	for item in items:
		if item.kind == "floorSide":
			assert np.allclose((item.matrix[:3, 3] + item.matrix[:3, 2] * 2.5)[[0, 2]], arrange.place(2, 2))
	# 橋とつながって、1 つの穴になる
	ground[2][3] = 3
	assert {f for f, _, _ in sides(floor, parts, 2, 2)} == {"north", "south", "west"} and {f for f, _, _ in sides(floor, parts, 3, 2)} == {"north", "south", "east"}
	kinds = [(i.kind, i.matrix[1, 3]) for i in Layout(rules.View(floor, parts)).cell(3, 2)]
	assert ("bridge", 0) in kinds and ("floor", -15) in kinds


def test_pit_edges():
	"""フロアの外、使わないグリッド、階段との境界には側面を出し、loop の続きには出さない。"""
	floor, parts = deep()
	ground = floor.grid["floor"]
	ground[0][0] = ground[0][4] = 0
	floor.grid["cells"][1][0], ground[1][0] = False, 0
	assert {(f, p) for f, _, p in sides(floor, parts, 0, 0)} == {(f, "s/side") for f in model.WALLS}
	floor.loop["x"] = True
	assert {f for f, _, _ in sides(floor, parts, 0, 0)} == {"north", "east", "south"}
	floor.loop["x"] = False
	ground[0][1] = 0
	operations.run(floor, parts, "prop add", {"at": [1, 0], "slot": 1})
	assert "east" in {f for f, _, _ in sides(floor, parts, 0, 0)}
	# 階段のグリッドには、何も出さない
	assert not [i for i in Layout(rules.View(floor, parts)).cell(1, 0) if i.kind in ("floorSide", "hole") or i.matrix[1, 3] < 0]


def test_open_above():
	floor, parts = deep()
	floor.upper_wall = 1
	roof = floor.grid["ceiling"]
	roof[2][2] = 2
	upper = lambda x, y: sorted(i.matrix[1, 3] for i in Layout(rules.View(floor, parts)).cell(x, y) if i.kind == "wall")
	assert upper(2, 2) == sorted([5, 10, 15] * 4) and [i.part for i in Layout(rules.View(floor, parts)).cell(2, 2) if i.kind == "ceiling"] == ["s/grate"]
	# 天井のない所と格子は、つながった 1 つの吹き抜けになる
	roof[2][3] = 0
	assert upper(2, 2) == upper(3, 2) == sorted([5, 10, 15] * 3)
	# 上り階段の囲いは裏が見えないため、階段のほうを向く側にも壁を出す
	roof[2][1] = 0
	operations.run(floor, parts, "prop add", {"at": [1, 2], "slot": 0})
	assert upper(2, 2) == sorted([5, 10, 15] * 3) and upper(1, 2) == []


def test_edit_reuses_layout():
	"""一部だけ求め直した配置が、全部を求め直した配置と同じになる。"""
	floor, parts = deep(7, 7)
	floor.upper_wall = 1
	rng, layout = np.random.default_rng(5), Layout(rules.View(floor, parts))
	flat = lambda v: [(i.kind, i.part, i.matrix.tolist(), i.side, i.corner, i.door) for i in v]
	for _ in range(60):
		for y in range(7):
			for x in range(7):
				layout.cell(x, y)
		floor = floor.copy()
		x, y, what = *map(int, rng.integers(0, 7, 2)), rng.integers(4)
		if what == 0:
			floor.grid["floor"][y][x] = int(rng.integers(0, 4))
		elif what == 1:
			floor.grid["ceiling"][y][x] = int(rng.integers(0, 3))
		elif what == 2:
			floor.grid["cells"][y][x] = not floor.grid["cells"][y][x]
		else:
			put(floor, x, y, "north", int(rng.integers(0, 4)))
		view = rules.View(floor, parts)
		layout, fresh = Layout(view, layout), Layout(view)
		assert all(flat(layout.cell(i, j)) == flat(fresh.cell(i, j)) for i in range(7) for j in range(7))


#-----------------------------------------------------------
# 重なりの選択

@pytest.mark.parametrize("kind,number", [("door", 2), ("openingArch", 3)])
@pytest.mark.parametrize("face,axis", [("north", 2), ("east", 0)])
def test_shared_is_shown_once(kind, number, face, axis):
	floor = new(3, 3)
	put(floor, 1, 1, face, number)
	edge = -7.5 if axis == 2 else 7.5
	matrices = []
	for gap in (-1, 0, 1):
		eye = [5.0, 2, -5.0]
		eye[axis] = edge + gap
		items = shown(floor, eye, kind)
		assert len(items) == 1, gap
		matrices.append(items[0].matrix)
	# どちらから見ても、同じ場所に同じ向きで置く
	assert all(np.array_equal(m, matrices[0]) for m in matrices)


def test_one_sided_door():
	floor = new(3, 3)
	put(floor, 1, 1, "north", 2, both=False)
	assert len(shown(floor, (5, 2, -5), "door")) == 1 and not shown(floor, (5, 2, -10), "door")


def test_pillar_nearest():
	floor = new(2, 2)
	for x, y, p in rules.around(floor, 1, 1):
		floor.grid[p][y][x] = 1
	eyes = {(5, -5): (1, -1), (5, 0): (1, 1), (0, 0): (-1, 1), (0, -5): (-1, -1), (2.5, -2.5): (1, -1), (2.5, 0): (1, 1)}
	for (x, z), quadrant in eyes.items():
		items = shown(floor, (x, 2, z), "pillar")
		assert [i.corner[2] for i in items] == [quadrant], (x, z)
	# 近いグリッドに柱がなければ、出さない
	floor.grid["pillarSW"][1][1] = 0
	assert not shown(floor, (5, 2, -5), "pillar")
	# 使わないグリッドは数えず、次に近いグリッドの柱を出す
	floor.grid["cells"][1][1] = 0
	assert len(shown(floor, (5, 2, -5), "pillar")) == 1


def test_arch_needs_pillars():
	floor = new(3, 3)
	put(floor, 1, 1, "north", 3)
	assert {tuple(i["at"]) for i in inspect.shapes(floor, PARTS, False) if i["code"] == "pillar_missing"} == {(1, 2), (2, 2)}
	# 壁が続いていても、アーチの端には要る
	put(floor, 0, 1, "north", 1)
	put(floor, 2, 1, "north", 1)
	operations.run(floor, PARTS, "pillar auto", {"slot": 1})
	assert floor.grid["pillarNW"][1][1] and floor.grid["pillarNE"][1][1]
	assert not any(i["code"] == "pillar_missing" and i["at"][0] in (1, 2) for i in inspect.shapes(floor, PARTS, False))


#-----------------------------------------------------------
# 展開の範囲

def test_stage_round_trip():
	floor = new(40, 40)
	stage = Stage(Layout(view(floor)), (20, 20), 25)
	n = reach(25)
	assert n == 6 and len(stage.cells) == 13 ** 2
	assert stage.move((20, 20)) == (0, 0)
	assert stage.move((21, 20)) == (13, 0)
	assert stage.move((20, 20)) == (0, 0) and stage.move((21, 20)) == (0, 0)
	assert stage.move((22, 20)) == (13, 13)
	stage.move((0, 0))
	assert len(stage.cells) == 7 ** 2


def test_stage_loop():
	floor = new(6, 6)
	floor.grid["ceiling"][0][5] = 0
	floor.loop["x"] = True
	put(floor, 0, 0, "west", 2)
	layout = Layout(view(floor))
	assert not any(i.kind == "ceiling" for i in layout.cell(-1, 0)) and layout.cell(0, -1) == []
	eye = np.array([-1.0, 2, 0])
	# 端の境界の扉は、続きの側のグリッドのものが 1 つだけ見える
	doors = [i for x in (-1, 0) for i in layout.cell(x, 0) if i.kind == "door" and i.shown(eye)]
	assert [tuple(i.matrix[:3, 3]) for i in doors] == [(-2.5, 0, 0)]
	other = [i for x in (-1, 0) for i in layout.cell(x, 0) if i.kind == "door" and i.shown(np.array([1.0, 2, 0]))]
	assert len(other) == 1 and other[0].door == doors[0].door
	stage = Stage(layout, (0, 3), 25)
	assert {x for x, _ in stage.cells} == set(range(-6, 7)) and {y for _, y in stage.cells} == set(range(6))


def test_props_span_cells():
	floor = new(40, 5)
	floor.slots["prop"].append({"part": "s/barrel"})
	number = len(floor.slots["prop"]) - 1
	floor.props.append({"slot": number, "at": [10, 2], "anchor": "floor", "offset": [2, 0, 0], "rotation": 0, "scale": 1, "animation": None})
	layout = Layout(view(floor))
	# 試験用の樽は幅が 5 m あり、東の隣のグリッドにもかかる
	assert layout.props_at(10, 2) and layout.props_at(11, 2) and not layout.props_at(9, 2)
	stage = Stage(layout, (11 + reach(10), 2), 10)
	assert (11, 2) in stage.cells and (10, 2) not in stage.cells and len(stage.props) == 1
	stage.move((30, 2))
	assert not stage.props


def test_visible():
	floor = new(40, 40)
	stage = Stage(Layout(view(floor)), (20, 20), 25)
	size = len(stage.cells)
	for heading in (0, 90, 180, 270):
		eye, look, _, _ = viewpoint(20, 20, heading)
		found = stage.visible(eye, Camera(eye, look, 60).matrix(16 / 9))
		spots = {arrange.cell_at(i.matrix[0, 3], i.matrix[2, 3]) for i in found if i.kind == "floor"}
		dx, dy = model.step(model.WALLS[heading // 90])
		assert (20 + dx * 5, 20 + dy * 5) in spots and (20 - dx * 3, 20 - dy * 3) not in spots
		assert len(spots) < size / 2 and len(stage.cells) == size


#-----------------------------------------------------------
# 移動

def test_walk_and_turn():
	floor = new(3, 3)
	w = Walker(view(floor), (1, 1))
	for way, cell in (("forward", (1, 2)), ("back", (1, 1)), ("right", (2, 1)), ("left", (1, 1))):
		assert w.go(way) == "moved" and w.cell == cell
	w.turn(1)
	assert w.facing == "east" and w.go("forward") == "moved" and w.go("forward") == "blocked" and w.cell == (2, 1)
	w.turn(-2)
	assert w.facing == "west" and w.go("left") == "moved" and w.cell == (2, 0)


def test_walk_blocked():
	floor = new(3, 3)
	put(floor, 1, 1, "north", 1)
	put(floor, 1, 1, "east", 3)
	floor.grid["floor"][0][1] = 0
	floor.grid["cells"][1][0] = 0
	w = Walker(view(floor), (1, 1))
	assert (w.go("forward"), w.go("back"), w.go("left")) == ("blocked",) * 3
	# アーチは通れる
	assert w.go("right") == "moved"
	w = Walker(view(floor), (1, 1), ghost=True)
	assert w.go("forward") == "moved" and w.go("forward") == "blocked"


def test_door_sides():
	"""どの向きで開けたかを、記録に直して戻しても変わらない。フロアの端では、隣のグリッドがなくてもよい。"""
	floor = new(3, 3)
	v = view(floor)
	for face, side in (("north", 1), ("west", 1), ("south", -1), ("east", -1)):
		for cell in ((1, 1), (0, 0), (2, 2)):
			opened = walk.doors(v, [(*cell, face)])
			assert opened == {v.edge(*cell, face): side} and walk.places(v, opened) == [(*cell, face)]
			assert walk.facing(v, cell, v.edge(*cell, face)) == side


def test_doors():
	floor = new(3, 3)
	put(floor, 1, 1, "north", 2)
	w = Walker(view(floor), (1, 1))
	assert w.go("forward") == "door" and w.toggle() is True and w.go("forward") == "moved"
	w.turn(2)
	# 反対側からも、同じ扉として扱う
	assert w.toggle() is False and w.go("forward") == "door"
	w.toggle()
	# 面しているうちは開いたままにし、離れると閉じる
	assert w.shut() == {} and w.opened == {(1, 1, "north"): -1}
	w.cell = 0, 0
	assert w.shut() == {(1, 1, "north"): -1} and not w.opened
	w.cell = 1, 2
	w.turn(1)
	assert w.toggle() is None
	w.turn(1)
	w.ghost = True
	w.turn(2)
	assert w.go("forward") == "moved"


def test_walk_loop():
	floor = new(3, 3)
	floor.loop["x"] = True
	put(floor, 0, 1, "west", 2)
	w = Walker(view(floor), (0, 1), "west")
	assert w.go("forward") == "door"
	w.toggle()
	assert w.go("forward") == "moved" and w.cell == (-1, 1) and w.at == (2, 1)
	w.turn(2)
	assert w.toggle() is False
