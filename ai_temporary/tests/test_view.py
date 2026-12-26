"""プレビューの描画と render view。"""

import json

import numpy as np
import pytest
from conftest import catalog, put_set
from dungeon_kit import model as models
from dungeon_kit.render import Renderer
from PIL import Image

from dungeon_floor_master.files import view as views
from dungeon_floor_master.files.project import Project
from dungeon_floor_master.layout.arrange import NUMBERS, PROP
from dungeon_floor_master.preview.library import box
from dungeon_floor_master.preview.scene import Scene

FLAT = ((-2.5, -.1, -2.5), (2.5, 0, 2.5))
BOXES = {
	"floor_b": FLAT, "floor_c": FLAT,
	"wall": ((-2.5, 0, .2), (2.5, 5, .3)), "floor": FLAT, "ceiling": ((-2.5, 5, -2.5), (2.5, 5.1, 2.5)),
	"pillar": ((-.5, 0, -.5), (.5, 5, .5)), "barrel": ((-.5, 0, -.5), (.5, 1, .5)), "leaf": ((0, 0, -.05), (5, 4.8, .05)), "frame": ((-2.5, 4.8, .2), (2.5, 5, .3)),
}
OPEN = {
	"type": "dungeonAnimation", "formatVersion": 1, "name": "open", "description": "", "target": "door", "action": "open", "duration": 1.0, "loop": False,
	"tracks": [{"node": "Leaf", "property": "rotation", "keys": [{"time": 0, "value": [0, 0, 0], "ease": "Linear"}, {"time": 1.0, "value": [0, 90, 0]}]}], "events": [],
}
COLORS = {"floor_b": "#40C040", "floor_c": "#40C040", "wall": "#C04040", "floor": "#40C040", "ceiling": "#4040C0", "pillar": "#C0C040", "barrel": "#40C0C0", "leaf": "#C0C0C0", "frame": "#C04040"}


@pytest.fixture
def parts(tmp_path):
	"""小さなモデルを持つパーツセット。扉は左に開く 1 枚の板。"""
	folder = put_set(tmp_path / "sets")
	(folder / "Models").mkdir()
	value = catalog()
	value["parts"].append({**value["parts"][0], "id": "leaf", "kind": "door"})
	for part in value["parts"]:
		name = part["id"]
		if name == "door":
			del part["mesh"]
			part["assembly"] = [{"node": "Leaf", "part": "leaf", "position": [-2.5, 0, 0], "rotation": [0, 0, 0]}]
			part["animations"][0]["file"] = "Models/open.anim.json"
		elif name in BOXES:
			mesh = box(*BOXES[name])
			mesh.name, mesh.materials = name, [name]
			(folder / "Models" / f"{name}.mesh.json").write_bytes(models.encode(mesh))
			part["mesh"], part["materials"] = f"Models/{name}.mesh.json", [name]
			for kind, color in (("color", COLORS[name]), ("normal", "#8080FF")):
				Image.new("RGB", (4, 4), color).save(folder / "Models" / f"{name}_{kind}.png")
			value["materials"].append({"id": name, "color": f"Models/{name}_color.png", "normal": f"Models/{name}_normal.png", "variants": []})
	(folder / "Models" / "open.anim.json").write_text(json.dumps(OPEN), encoding="utf-8")
	(folder / "parts.json").write_text(json.dumps(value), encoding="utf-8")
	return folder


@pytest.fixture
def made(ok):
	"""3×5 の部屋。中央の (1,2) の北に扉がある。"""
	ok("floor", "new", "f", "--set", "test_set", "--size", "4,5")
	for args in (("wall", 1, "test_set/wall"), ("wall", 2, "test_set/frame", "--door", "test_set/door"), ("floor", 1, "test_set/floor"), ("ceiling", 1, "test_set/ceiling"), ("prop", 0, "test_set/barrel")):
		ok("slot", "set", "f", *args)
	ok("cell", "f", "--rect", "0,0,3,5", "--use", "on")
	ok("ground", "f", "--rect", "0,0,3,5", "--slot", 1)
	ok("ceiling", "f", "--rect", "0,0,3,5", "--slot", 1)
	ok("wall", "f", "--around", "0,0,3,5", "--slot", 1)
	ok("wall", "f", "1,2,north", "--slot", 2)
	return "f"


def pixel(path, x=.5, y=.5):
	with Image.open(path) as image:
		return np.array(image.convert("RGB"), int)[int(image.height * y), int(image.width * x)]


def hue(path, *at):
	"""最も強い色の成分。"""
	return "RGB"[int(pixel(path, *at).argmax())]


def test_render_view(ok, made, root, tmp_path):
	out = ok("render", "view", made, "--cell", "0,1", "--size", "320x180")
	assert out["size"] == [320, 180] and out["facing"] == "north" and out["openDoors"] == [] and out["file"] == str(root / ".DungeonFloorMaster/renders/floor_001_view.png")
	path = tmp_path / "a.png"
	ok("render", "view", made, "--cell", "2,1", "--facing", "west", "--out", path, "--size", "320x180")
	assert hue(path) == "R" and hue(path, .5, .97) == "G" and hue(path, .5, .02) == "B"


def test_door_opens(ok, made, tmp_path):
	a, b, c = (tmp_path / f"{n}.png" for n in "abc")
	ok("render", "view", made, "--cell", "1,2", "--out", a)
	data = ok("render", "view", made, "--cell", "1,2", "--open", "1,3,south", "--out", b)
	# 反対側の面で指定しても、同じ扉が開く
	assert data["openDoors"] == [[1, 2, "north"]]
	ok("render", "view", made, "--cell", "1,2", "--open", "1,2,north", "--out", c)
	assert b.read_bytes() == c.read_bytes() and np.abs(pixel(a) - pixel(b)).max() > 20


def test_door_swings_away(ok, made, parts, root):
	"""開けた側から見て、奥へ開く。逆向きの動きがない扉は、どちらからも同じ向きに開く。"""
	def tip(side):
		"""開いた扉板の先の、境界からの距離。北が負。"""
		project = Project(root)
		with Renderer((160, 90)) as renderer:
			scene = Scene(project, project.load(project.resolve(made)), renderer, (1, 2), 20)
			door = next(i for i in scene.layout.cell(1, 2) if i.kind == "door")
			(_, matrix, _), = scene.library.pieces(door, side)
		return (matrix @ [5, 0, 0, 1])[2] - door.matrix[2, 3]
	assert tip(1.0) == pytest.approx(-5) and tip(-1.0) == pytest.approx(-5)
	back = {**OPEN, "name": "open_back", "action": "open_back", "tracks": [{**OPEN["tracks"][0], "keys": [{"time": 0, "value": [0, 0, 0]}, {"time": 1.0, "value": [0, -90, 0]}]}]}
	(parts / "Models" / "back.anim.json").write_text(json.dumps(back), encoding="utf-8")
	value = json.loads((parts / "parts.json").read_text(encoding="utf-8"))
	next(p for p in value["parts"] if p["id"] == "door")["animations"].append({"name": "open_back", "file": "Models/back.anim.json", "loop": False})
	(parts / "parts.json").write_text(json.dumps(value), encoding="utf-8")
	assert tip(1.0) == pytest.approx(-5) and tip(-1.0) == pytest.approx(5)


def test_invalid(dfm, made, snapshot):
	before = snapshot()
	for args, status, code in (
		(("--cell", "9,9"), 1, "value_invalid"), (("--cell", "1,1", "--open", "1,1,north"), 1, "value_invalid"), (("--cell", "1,1", "--open", "1,1,floor"), 1, "value_invalid"), (("--cell", "1,1", "--pitch", "90"), 1, "value_invalid"),
		(("--cell", "1,1", "--distance", "5"), 1, "value_invalid"), ((), 2, "arguments"), (("--cell", "1,1", "--size", "9x9"), 2, "arguments"), (("--view", "current"), 1, "view_missing"), (("--view", "current", "--cell", "1,1"), 2, "arguments"),
	):
		got, out = dfm("render", "view", made, *args)
		assert (got, out["errors"][0]["code"]) == (status, code), args
	assert snapshot() == before


def test_view_current(ok, dfm, made, root, tmp_path):
	assert dfm("view")[1]["errors"][0]["code"] == "view_missing"
	project = Project(root)
	name = project.resolve(made)
	views.write(root, name, (1, 2), "east", -5, 20, [(1, 2, "north")], [0, 0, 2, 1])
	data = ok("view")
	assert (data["cell"], data["facing"], data["selected"], data["openDoors"]) == ([1, 2], "east", [0, 0, 2, 1], [[1, 2, "north"]])
	a, b = tmp_path / "a.png", tmp_path / "b.png"
	ok("render", "view", "--view", "current", "--out", a)
	ok("render", "view", made, "--cell", "1,2", "--facing", "east", "--pitch", "-5", "--distance", "20", "--open", "1,2,north", "--out", b)
	assert a.read_bytes() == b.read_bytes()
	for text in ("{", "[]", "{}", json.dumps({**json.loads(views.path(root).read_text(encoding="utf-8")), "cell": [50, 0]})):
		views.path(root).write_text(text, encoding="utf-8")
		assert dfm("view")[1]["errors"][0]["code"] == "view_missing"


def test_missing_and_broken_parts(ok, dfm, made, parts):
	(parts / "Models/barrel.mesh.json").write_text("{", encoding="utf-8")
	(parts / "Models/ceiling_color.png").unlink()
	ok("slot", "set", made, "floor", 2, "test_set/floor_b")
	ok("prop", "add", made, "1,1", "--slot", 0)
	status, out = dfm("render", "view", made, "--cell", "1,1")
	assert status == 0 and sorted(w["target"] for w in out["warnings"] if w["code"] == "model_unreadable") == ["test_set/barrel", "test_set/ceiling"]


def test_draw_twice_is_same(ok, made, root):
	"""向きを変えて戻しても、グリッドを移って戻っても、同じ画像になる。"""
	project = Project(root)
	floor = project.load(project.resolve(made))
	with Renderer((320, 180)) as renderer:
		scene = Scene(project, floor, renderer, (1, 1))
		first = np.asarray(scene.draw(0)).copy()
		scene.draw(90)
		scene.move((1, 2))
		scene.draw(180)
		scene.move((1, 1))
		assert np.array_equal(first, np.asarray(scene.draw(0)))
		assert not np.array_equal(first, np.asarray(scene.draw(45, 10, (1.5, 1))))


def test_part_is_crop_of_large_picture(ok, made, root):
	"""一部を拡大して描いた画像は、全体を大きく描いた画像の、同じ所と一致する。"""
	ok("prop", "add", made, "1,1", "--slot", 0)
	project = Project(root)
	floor = project.load(project.resolve(made))
	with Renderer((960, 540)) as renderer:
		whole = np.asarray(Scene(project, floor, renderer, (1, 1)).draw(20, -10)).astype(int)
	with Renderer((320, 180)) as renderer:
		scene = Scene(project, floor, renderer, (1, 1))
		for x, y in ((0, 0), (1, 1), (2, 1), (1, 2)):
			part = np.asarray(scene.draw(20, -10, part=(x / 3, y / 3, 1 / 3, 1 / 3))).astype(int)
			assert abs(whole[y * 180:(y + 1) * 180, x * 320:(x + 1) * 320] - part).mean() < .5


def seen(scene, x, y, **options):
	return scene.pick((x, y), 0, **options)


def test_pick(ok, made, root):
	"""画面の点にある、最も手前のものを答える。"""
	ok("prop", "add", made, "1,2", "--slot", 0)
	project = Project(root)
	floor = project.load(project.resolve(made))
	with Renderer((640, 360)) as renderer:
		scene = Scene(project, floor, renderer, (1, 1))
		# 画素の中央を調べる
		points = {(x, y): ((x * 40 + .5) / 640, (y * 40 + .5) / 360) for x in range(1, 16) for y in range(1, 9)}
		spots = {k: seen(scene, *p) for k, p in points.items()}
		image = np.asarray(scene.draw(0))
		# 色の違う箱なので、選んだものが画像の色と合う
		names = [*NUMBERS]
		kinds = {"floor": 1, "ceiling": 2, "wall": 0}
		checked = set()
		for (x, y), spot in spots.items():
			name = "prop" if spot[2] >= PROP else names[spot[2]]
			kind = "wall" if name in ("north", "south", "east", "west") else name
			color = image[y * 40, x * 40]
			assert kind not in kinds or color.argmax() == kinds[kind], (x, y, spot, color)
			checked.add(kind)
		assert {"floor", "ceiling", "wall", "prop"} <= checked
		# 拡大していても、同じ点では同じものになる
		for (x, y), spot in spots.items():
			(u, v), left, top = points[x, y], min(x / 16, .75), min(y / 9, .75)
			assert seen(scene, (u - left) * 4, (v - top) * 4, part=(left, top, .25, .25)) == spot


def test_outline(ok, made, root):
	"""選んだものの周りにだけ線を引く。線は指定した太さで、選んでいなければ画像を変えない。"""
	ok("prop", "add", made, "1,2", "--slot", 0)
	project = Project(root)
	floor = project.load(project.resolve(made))
	with Renderer((640, 360)) as renderer:
		scene = Scene(project, floor, renderer, (1, 1))
		screen = renderer.ctx.framebuffer([renderer.ctx.texture((640, 360), 4)])
		def shot(spot):
			scene.choose(spot)
			assert scene.draw(0, output=screen.glo) is None
			return np.frombuffer(screen.read(components=3, alignment=1), "u1").reshape(360, 640, 3)[::-1].astype(int)
		plain = shot(None)
		assert np.array_equal(plain, np.asarray(scene.draw(0)))
		changed = (abs(shot((1, 2, PROP)) - plain).max(2) > 40)
		ys, xs = np.nonzero(changed)
		assert 100 < changed.sum() < 20000
		# 樽の中は変えない
		middle = (ys.min() + ys.max()) // 2, (xs.min() + xs.max()) // 2
		assert not changed[middle] and seen(scene, middle[1] / 640, middle[0] / 360) == (1, 2, PROP)
		row = np.flatnonzero(changed[middle[0]])
		assert 3 <= np.flatnonzero(np.diff(row) > 1)[0] + 1 <= 6
		assert np.array_equal(shot(None), plain)
