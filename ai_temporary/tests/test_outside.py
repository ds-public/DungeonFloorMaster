"""外側のグリッド。指定、選び方、並べ方、影響しない範囲。"""

import json
from pathlib import Path

import numpy as np
import pytest
from dungeon_kit import boards
from dungeon_kit.render import Renderer

from dungeon_floor_master.errors import ToolError
from dungeon_floor_master.files.project import Project
from dungeon_floor_master.floor import binary, edit, model, rules
from dungeon_floor_master.layout.arrange import Layout
from dungeon_floor_master.preview.scene import Scene

F = "森"


@pytest.fixture
def wood(ok, root):
	"""4×4 のうち 2 グリッドだけを使い、床を 3 つ登録したフロア。"""
	ok("floor", "new", F, "--set", "test_set", "--size", "4,4")
	for i, part in enumerate(("floor", "floor_b", "floor_c")):
		ok("slot", "set", F, "floor", i + 1, f"test_set/{part}")
	ok("slot", "set", F, "ceiling", 1, "test_set/ceiling")
	ok("cell", F, "--rect", "1,1,2,1", "--use", "on", "--wall", 0)
	ok("ground", F, "--rect", "1,1,2,1", "--slot", 1)
	return lambda: (lambda p: p.load(p.resolve(F)))(Project(root))


def test_command(ok, dfm, wood):
	before = wood().to_json()
	assert "outside" not in before
	ok("outside", F, "--weights", "2:3,3:1")
	assert wood().outside == {"weights": {"2": 3, "3": 1}, "seed": 1}
	assert ok("show", F)["outside"] == wood().outside
	ok("outside", F, "--seed", 9)
	assert wood().outside == {"weights": {"2": 3, "3": 1}, "seed": 9}
	for args in (("--weights", "8:1"), ("--weights", "0:1"), ("--weights", "2:0"), ("--weights", "2:1001"), ("--weights", "2:0.5"), ("--seed", -1), ("--clear", "--seed", 1)):
		assert dfm("outside", F, *args)[0] != 0, args
	ok("outside", F, "--clear")
	assert wood().to_json() == before
	assert dfm("outside", F, "--seed", 1)[0] != 0
	ok("undo")
	assert wood().outside["seed"] == 9


def test_slots_follow(ok, dfm, wood):
	"""番号の入れ替えに追従し、使っている番号は外せない。"""
	ok("outside", F, "--weights", "2:3,3:1")
	floor = wood()
	assert floor.uses("floor", 2) == 1
	assert dfm("slot", "clear", F, "floor", 2)[0] != 0
	ok("slot", "swap", F, "floor", 1, 2)
	assert wood().outside["weights"] == {"1": 3, "3": 1} and wood().grid["floor"][1][1] == 2


@pytest.mark.parametrize("change", [{"weights": {}, "seed": 1}, {"weights": {"1": 1}}, {"weights": {"01": 1}, "seed": 1}, {"weights": {"1": True}, "seed": 1}, {"weights": {"1": 1}, "seed": 1.5}, {"weights": {"16": 1}, "seed": 1}, None, 3])
def test_invalid(wood, change):
	with pytest.raises(ToolError):
		model.Floor.from_json({**wood().to_json(), "outside": change})


def test_choice():
	"""仕様書の式のとおりに、位置だけで決まり、割合に近く、向きも偏らない。"""
	assert [rules.scatter(*v) for v in ((0, 0, 0), (0, 0, 1), (-3, 7, 1), (127, -40, 2 ** 31 - 1))] == [0, 3687960087, 3135228283, 3833790581]
	floor = model.Floor("a", 1, 1)
	floor.slots["floor"] = [None, {"part": "s/a"}, {"part": "s/b"}]
	floor.outside = {"weights": {"2": 1, "1": 3}, "seed": 5}
	got = [rules.outside(floor, x, y) for x in range(-50, 50) for y in range(-50, 50)]
	assert abs(sum(n == 1 for n, _ in got) / len(got) - .75) < .02
	assert all(abs(sum(t == k for _, t in got) / len(got) - .25) < .02 for k in range(4))
	# 隣り合うグリッドに、決まった並びが出ない
	same = np.mean([rules.outside(floor, x, y) == rules.outside(floor, x + 1, y) for x in range(-50, 50) for y in range(-50, 50)])
	assert abs(same - (.75 ** 2 + .25 ** 2) / 4) < .03


def test_layout(ok, wood, root):
	"""使わないグリッドと端の外にだけ並び、通行と柱は変わらない。指定がなければ何も置かない。"""
	parts = Project(root).parts
	plain = Layout(rules.View(wood(), parts))
	assert plain.cell(0, 0) == [] and plain.cell(-3, 9) == []
	inside = [[(i.kind, i.part) for i in plain.cell(x, 1)] for x in (1, 2)]
	ok("outside", F, "--weights", "2:1")
	view = rules.View(wood(), parts)
	after = Layout(view, plain)
	assert [[(i.kind, i.part) for i in after.cell(x, 1)] for x in (1, 2)] == inside
	for at in ((0, 0), (-3, 9), (200, 1)):
		item, = after.cell(*at)
		assert item.kind == "floor" and item.cells == (at,)
		assert np.allclose(item.matrix[:3, 3], (at[0] * 5, 0, -at[1] * 5))
	assert after.open(0, 0) and not plain.open(0, 0)


def test_loop_repeats(ok, wood, root):
	"""つながるフロアでは、反対側と同じ並びになる。"""
	ok("floor", "set", F, "loop.x=true")
	ok("outside", F, "--weights", "2:1,3:1")
	layout = Layout(rules.View(wood(), Project(root).parts))
	assert layout.wrap(-1, 0) == (3, 0) and layout.wrap(-1, -1)[1] == -1


def test_binary(wood, ok):
	ok("outside", F, "--weights", "3:7,2:1000", "--seed", 2 ** 31 - 1)
	floor = wood()
	data = binary.encode(floor)
	assert binary.decode(data).outside == floor.outside
	floor.outside = None
	assert len(data) - len(binary.encode(floor)) == 4 + 3 * 2


def test_diff(ok, wood):
	ok("outside", F, "--weights", "2:1")
	assert "outside" in json.dumps(ok("diff"), ensure_ascii=False)


#-----------------------------------------------------------
# 見本の森を使い、まとめて描く処理を確かめる

@pytest.fixture(scope="module")
def forest():
	try:
		renderer = Renderer((320, 180))
	except Exception as e:
		pytest.skip(f"OpenGL を使えない: {e}")
	project = Project(Path(__file__).resolve().parents[2] / "Samples/DungeonFloor")
	yield project, project.load(project.resolve("森")), renderer
	renderer.close()


def test_moving_equals_opening(forest):
	"""歩いて来たときと、その場所で開いたときで、同じ絵になる。"""
	project, floor, renderer = forest
	walked = Scene(project, floor, renderer, (3, 12), 45.0, "day")
	for y in (13, 14, 15):
		walked.move((3, y))
	fresh = Scene(project, floor, renderer, (3, 15), 45.0, "day")
	assert len(walked.rows) >= len(fresh.rows) > 1000
	a, b = (np.asarray(s.draw(0, 0, (3, 15)), int) for s in (walked, fresh))
	assert (abs(a - b).max(-1) > 2).mean() < .001


def test_grouped_rows(forest):
	"""まとめて求めた行は、1 つずつ求めた行と同じ。板を持つパーツと、外側のグリッドだけを扱う。"""
	project, floor, renderer = forest
	scene = Scene(project, floor, renderer, (3, 14), 20.0, "day")
	found = {id(i): i for items in scene.stage.lists for i in items}
	assert scene.spans and not scene.library.warnings
	for key, span in scene.spans.items():
		item = found[key]
		assert np.allclose(scene.rows[span], [r for *_, r in scene.library.rows(item, True)], atol=1e-4)
		assert scene.library.special(item.part) or not floor.used(*item.cells[0])
	assert scene.rows.shape[1] == boards.WIDTH


def test_replacing_floor(forest):
	"""外側の指定を外すと、外側のものが消え、戻すと元の絵になる。"""
	project, floor, renderer = forest
	scene = Scene(project, floor, renderer, (3, 14), 20.0, "day")
	before = np.asarray(scene.draw(0, 0, (3, 14)), int)
	bare = model.Floor.from_json(floor.to_json())
	edit.set_outside(bare, clear=True)
	scene.replace(bare, project.parts)
	assert (abs(np.asarray(scene.draw(0, 0, (3, 14)), int) - before).max(-1) > 8).mean() > .05
	scene.replace(floor, project.parts)
	assert (abs(np.asarray(scene.draw(0, 0, (3, 14)), int) - before).max(-1) > 2).mean() < .001


def test_wind(forest):
	"""葉が風で動く。"""
	project, floor, renderer = forest
	scene = Scene(project, floor, renderer, (3, 14), 20.0, "day")
	a, b = (np.asarray(scene.draw(0, 0, (3, 14), time=t), int) for t in (0.0, 1.0))
	assert scene.playing and (abs(a - b).max(-1) > 8).mean() > .01


def test_backdrop_gap(ok, dfm, wood):
	"""背景の近くの絵が、どれも地面に届かなければ知らせる。遠景は数えない。"""
	def found(layers):
		ok("environment", "set", F, 0, "sky.kind=backdrop", "sky.layers=" + json.dumps(layers))
		return "backdrop_gap" in [i["code"] for i in dfm("check", F)[1]["data"]["issues"]]
	near, far = {"texture": "test_set/a", "bottom": .9, "top": 10}, {"texture": "test_set/a", "bottom": -2, "top": 10, "far": True}
	assert found([far, near]) and not found([far]) and not found([far, {**near, "bottom": -.2}]) and not found([near, {**near, "bottom": 0}])


def test_no_gap_under_backdrop(forest):
	"""見本の森で、道の先の地面と背景の間に、空の色が覗かない。"""
	project, floor, renderer = forest
	scene = Scene(project, floor, renderer, (6, 11), None, "day")
	for x, y, facing in ((6, 11, 90), (8, 11, 90), (14, 11, 270), (14, 6, 0)):
		scene.move((x, y), True)
		a = np.asarray(scene.draw(facing, 0, (x, y)).convert("RGB"), int)[91:115]
		assert not ((a[..., 2] > 200) & (a[..., 2] > a[..., 0] + 25) & (a[..., 1] > 170)).any(), (x, y, facing)
