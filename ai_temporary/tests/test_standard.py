"""パーツの置き方（parts.json の placement）に従って、置物を置く。"""

import itertools
import math

import numpy as np
import pytest
from test_editing import do
from test_family import BARREL, FIRE, MOSS, TORCH, floor, make_parts  # noqa: F401

from dungeon_floor_master.floor import model, rules
from dungeon_floor_master.floor.cells import standard
from dungeon_floor_master.layout.arrange import CELL, place, placed

BOXES = {"barrel": ([-.5, 0, -.3], [.4, 1, .6]), "torch": ([-.1, 0, 0], [.1, 1, .4]), "moss": ([-.6, -.2, 0], [.8, .5, 0])}
NEXT = dict(zip(model.WALLS, (*model.WALLS[1:], model.WALLS[0])))
# 境界から見た、壁の外向き（描画の座標）
OUT = {"north": (0, 0, -1), "south": (0, 0, 1), "east": (1, 0, 0), "west": (-1, 0, 0)}


@pytest.fixture
def parts(monkeypatch):
	found = make_parts()
	for name, (low, high) in BOXES.items():
		found.sets["t"][name]["bounds"] = {"min": low, "max": high}
	monkeypatch.setattr("test_editing.PARTS", found)
	return found


def rule(parts, name, **value):
	parts.sets["t"][name]["placement"] = value


def wall(floor, *faces, cell=(2, 2), slot=1):
	for face in faces:
		floor.grid[face][cell[1]][cell[0]] = slot


def gaps(floor, parts, prop):
	"""置いたものの範囲の、面 → 壁の表面との間（m）。"""
	view = rules.View(floor, parts)
	flat = view.flat[floor.props.index(prop)]
	m = placed(view, flat)
	low, high = np.array(list(parts.find(floor.slot("prop", prop["slot"])["part"])["bounds"].values()), float)
	points = np.array(list(itertools.product(*zip(low, high)))) @ m[:3, :3].T + m[:3, 3]
	x, y = flat["at"]
	px, pz = place(x, y)
	out = {f: CELL / 2 - view.surface[floor.grid[f][y][x]] - (points @ OUT[f]).max() + np.dot(OUT[f], (px, 0, pz)) for f in model.WALLS}
	return {**out, "bottom": points[:, 1].min(), "top": CELL - points[:, 1].max()}, m


def test_without_rule(floor, parts):  # noqa: F811
	"""置き方のないパーツは、これまでどおり床の中央に置く。"""
	wall(floor, "north")
	assert do(floor, "prop add", at=[2, 2], slot=BARREL)["prop"] == {"id": 1, "slot": BARREL, "at": [2, 2], "anchor": "floor", "offset": [0, 0, 0], "rotation": 0, "scale": 1}


@pytest.mark.parametrize("face", model.WALLS)
@pytest.mark.parametrize("slot, name", [(BARREL, "barrel"), (MOSS, "moss")])
@pytest.mark.parametrize("on", ["floor", "ceiling"])
@pytest.mark.parametrize("scale", [1, 1.5])
def test_wall_side(floor, parts, face, slot, name, on, scale):  # noqa: F811
	"""壁際では、背面が壁の表面から gap だけ離れ、正面が部屋の内側を向く。"""
	rule(parts, name, on=on, align="wall", gap=.2)
	wall(floor, face, slot=4)
	prop = do(floor, "prop add", at=[2, 2], slot=slot, scale=scale)["prop"]
	found, m = gaps(floor, parts, prop)
	assert prop["anchor"] == on and .2 - 1e-6 <= found[face] < .2101
	if name == "barrel":
		assert np.allclose(m[:3, 2] / scale, np.multiply(OUT[face], -1))
	else:
		# 絵の上は、床では壁の側、天井では部屋の側を向く。DungeonModelMaster の試し置きと同じ
		assert np.allclose(m[:3, 1] / scale, np.multiply(OUT[face], 1 if on == "floor" else -1))


@pytest.mark.parametrize("face", model.WALLS)
@pytest.mark.parametrize("slot, name", [(BARREL, "barrel"), (MOSS, "moss")])
@pytest.mark.parametrize("on", ["floor", "ceiling"])
def test_corner(floor, parts, face, slot, name, on):  # noqa: F811
	"""隅では、2 つの壁の両方に寄せる。隅がなければ、壁際に置く。"""
	rule(parts, name, on=on, align="corner", gap=0)
	wall(floor, face, NEXT[face])
	found, _ = gaps(floor, parts, do(floor, "prop add", at=[2, 2], slot=slot)["prop"])
	assert all(-1e-6 <= found[f] < .0101 for f in (face, NEXT[face]))
	wall(floor, NEXT[face], slot=0)
	found, _ = gaps(floor, parts, do(floor, "prop add", at=[2, 2], slot=slot)["prop"])
	assert -1e-6 <= found[face] < .0101 and found[NEXT[face]] > 1


def test_on_wall(floor, parts):  # noqa: F811
	"""壁では、決めた高さに付ける。基準だけを指定しても、高さは置き方に従う。扉とアーチは選ばない。"""
	rule(parts, "torch", on="wall", height=2.4, gap=.1)
	wall(floor, "north", slot=2)
	wall(floor, "east", slot=3)
	wall(floor, "south", "west")
	first = do(floor, "prop add", at=[2, 2], slot=TORCH)["prop"]
	assert (first["anchor"], first["offset"], first["rotation"]) == ("south", [0, -.1, .35], 0)
	assert gaps(floor, parts, first)[0]["bottom"] == pytest.approx(2.4)
	given = do(floor, "prop add", at=[2, 2], slot=TORCH, anchor="west")["prop"]
	assert (given["anchor"], given["offset"], given["rotation"]) == ("west", [.35, -.1, 0], 90)
	assert do(floor, "prop add", at=[2, 2], slot=TORCH, anchor="west", axis="z", rotation=20)["prop"]["offset"] == given["offset"]
	# 場所か、合わない基準を指定したときは、置き方を使わない
	assert do(floor, "prop add", at=[2, 2], slot=TORCH, offset=[1, 0, 1])["prop"]["anchor"] == "floor"
	assert do(floor, "prop add", at=[2, 2], slot=TORCH, anchor="ceiling")["prop"]["offset"] == [0, 0, 0]
	# 付ける壁がなければ、床の中央に置く
	alone = do(floor, "prop add", at=[4, 4], slot=TORCH)["prop"]
	assert (alone["anchor"], alone["offset"], alone["rotation"]) == ("floor", [0, 0, 0], 0)


@pytest.mark.parametrize("pillar, where", [("pillarNE", [2.5, 2.5]), ("pillarSE", [2.5, -2.5]), ("pillarNW", [-2.5, 2.5]), ("pillarSW", [-2.5, -2.5])])
def test_pillar(floor, parts, pillar, where):  # noqa: F811
	rule(parts, "barrel", on="floor", align="pillar")
	assert do(floor, "prop add", at=[2, 2], slot=BARREL)["prop"]["offset"] == [0, 0, 0]
	floor.grid[pillar][2][2] = 1
	assert do(floor, "prop add", at=[2, 2], slot=BARREL)["prop"]["offset"] == [where[0], 0, where[1]]


def test_on_prop(floor, parts):  # noqa: F811
	"""同じグリッドの、取り付け位置の空いた標準の親に付ける。なければ、床の中央に置く。"""
	rule(parts, "fire", on="prop", parent={"part": "torch", "mount": "fire"})
	assert do(floor, "prop add", at=[2, 2], slot=FIRE)["prop"]["anchor"] == "floor"
	do(floor, "prop add", at=[1, 2], slot=TORCH)
	ups = [do(floor, "prop add", at=[2, 2], slot=TORCH, offset=[v, 0, 0])["id"] for v in (-1, 1)]
	for up in ups:
		out = do(floor, "prop add", at=[2, 2], slot=FIRE)
		assert (out["prop"]["parent"], out["prop"]["mount"], out["prop"]["offset"]) == (up, "fire", [0, 0, 0])
	assert do(floor, "prop add", at=[2, 2], slot=FIRE)["prop"]["anchor"] == "floor"
	# 親に、その取り付け位置がなければ、親の原点に付ける。貼り付けるものは、親に付けられない
	rule(parts, "fire", on="prop", parent={"part": "torch", "mount": "gone"})
	assert "mount" not in do(floor, "prop add", at=[2, 2], slot=FIRE)["prop"]
	rule(parts, "moss", on="prop", parent={"part": "torch", "mount": "fire"})
	assert do(floor, "prop add", at=[2, 2], slot=MOSS)["prop"]["anchor"] == "floor"


def test_near(floor, parts):  # noqa: F811
	"""マウスの位置を渡すと、最も近い壁、隅、柱、親を選ぶ。"""
	wall(floor, *model.WALLS)
	for p in model.PILLARS:
		floor.grid[p][2][2] = 1
	points = {"north": (.2, 1), "east": (1, .2), "south": (.2, -1), "west": (-1, .2)}
	rule(parts, "torch", on="wall", height=1.6, gap=0)
	assert all(standard(floor, parts, TORCH, [2, 2], point=p)["anchor"] == f for f, p in points.items())
	for align in ("corner", "pillar"):
		rule(parts, "barrel", on="floor", align=align, gap=0)
		for point in itertools.product((-1, 1), (-1, 1)):
			x, _, z = standard(floor, parts, BARREL, [2, 2], point=point)["offset"]
			assert (math.copysign(1, x), math.copysign(1, z)) == point and min(abs(x), abs(z)) > 1.5
	rule(parts, "fire", on="prop", parent={"part": "torch", "mount": "fire"})
	west, east = (do(floor, "prop add", at=[2, 2], slot=TORCH, anchor=a)["id"] for a in ("west", "east"))
	assert [standard(floor, parts, FIRE, [2, 2], point=(v, 0))["parent"] for v in (-1, 1)] == [west, east]
