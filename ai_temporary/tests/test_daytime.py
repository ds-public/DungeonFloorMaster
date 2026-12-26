"""時間帯、太陽の光、背景の絵。"""

import json

import numpy as np
import pytest
from dungeon_kit import daytime
from dungeon_kit.render import Renderer
from PIL import Image
from test_view import made, parts as plain  # noqa: F401

from dungeon_floor_master.files import view as views
from dungeon_floor_master.files.project import Project
from dungeon_floor_master.floor import environment
from dungeon_floor_master.preview.scene import Scene, atmosphere, blend

LAYER = {"texture": "test_set/trees", "bottom": 0, "top": 10}


@pytest.fixture
def outdoor(ok, made, plain):
	"""天井のないフロアと、右半分が赤い、背景の絵。"""
	picture = np.zeros((32, 64, 4), "u1")
	picture[..., 3], picture[:, 32:, 0], picture[:, :32, 1] = 255, 255, 255
	Image.fromarray(picture).save(plain / "Models/trees.png")
	file = plain / "parts.json"
	value = json.loads(file.read_text(encoding="utf-8"))
	value["materials"].append({"id": "trees", "color": "Models/trees.png", "normal": "Models/trees.png", "size": [20, 10], "alpha": "blend", "variants": []})
	value["backdrops"] = ["trees"]
	file.write_text(json.dumps(value), encoding="utf-8")
	ok("ceiling", made, "--rect", "0,0,4,4", "--slot", 0)
	ok("floor", "set", made, "upperWall=0")
	return made


@pytest.fixture
def opened(root):
	made = []
	def run(name, cell, **options):
		project, renderer = Project(root), Renderer((160, 90))
		made.append(renderer)
		return Scene(project, project.load(project.resolve(name)), renderer, cell, **options)
	yield run
	for r in made:
		r.close()


def mean(image):
	return np.asarray(image, float).mean((0, 1))


def test_presets_match():
	"""時間帯の値が、フロアの項目と範囲に収まる。"""
	assert environment.TIMES == daytime.TIMES and environment.TIME == daytime.CHOICES and tuple(environment.SPEC) == (*daytime.GROUPS, "screen")
	issues = []
	environment.check([environment.base(), {"name": "a", "times": daytime.PRESETS}], issues)
	assert not issues


def test_old_file(example):
	"""後から加えた項目のないファイルを、既定値で補って読む。"""
	from dungeon_floor_master.floor import model
	old = json.loads(json.dumps(example))
	first = old["environments"][0]
	assert all(z.pop("memo") for z in example["environments"])
	for zone, before in zip(example["environments"], old["environments"]):
		# 識別子のない頃は、名前を識別子とする
		del before["id"], before["memo"]
		zone["id"] = zone["name"]
	del first["time"], first["sun"], first["tone"], first["fog"]["reach"], first["sky"]["mist"], first["sky"]["tint"], first["sky"]["layers"]
	assert model.Floor.from_json(old).to_json() == example


def test_overrides(ok, dfm, made):
	"""時間帯ごとの値は、変えた項目だけを持つ。0 番と同じものは残さない。"""
	ok("environment", "set", made, 0, "time=clock", "times.night.fog.color=#102040")
	ok("environment", "add", made, "in", "times.night.fog.color=#102040", "times.day.ambient.power=1", "time=custom")
	zones = ok("show", made)["environments"]
	assert zones[0]["time"] == "clock" and zones[0]["times"] == {"night": {"fog": {"color": "#102040"}}}
	assert zones[1] == {"id": "in", "name": "in", "time": "custom", "times": {"day": {"ambient": {"power": 1}}}}
	ok("environment", "set", made, 0, "--unset", "times.night.fog.color", "--unset", "time")
	assert "times" not in ok("show", made)["environments"][0] and ok("show", made)["environments"][0]["time"] == "custom"
	for bad in ("times.noon.fog.color=#102040", "times.night.fog.x=1", "times.night=1", "time=noon", "times.night.fog.end=1", 'sky.layers=[{"top":3}]', 'sky.layers=[{"texture":"a/b","bottom":9}]', 'sky.layers=[{"texture":"b"}]'):
		assert dfm("environment", "set", made, 0, bad)[0] != 0, bad


def test_settings():
	"""ゾーン、決まった値、ゾーンの時間帯ごとの値の順に重なる。"""
	zone = environment.resolve([{**environment.base(), "times": {"night": {"fog": {"color": "#112233"}}}}], 0)
	night = daytime.settings(zone, "night", zone["times"])
	assert night["fog"]["color"] == "#112233" and night["fog"]["end"] == pytest.approx(27 * .6) and night["sky"]["kind"] == "backdrop"
	assert daytime.settings(zone) == {g: zone[g] for g in daytime.GROUPS}
	assert [daytime.chosen(t, "evening") for t in ("custom", "clock", "day")] == [None, "evening", "day"]


def test_clock(ok, outdoor, opened, root):
	"""時刻に従うゾーンだけが切り替わる。夜は暗く、夕は赤い。"""
	ok("environment", "set", outdoor, 0, "time=clock")
	seen = {t: mean(opened(outdoor, (0, 0), clock=t).draw(0, 20)) for t in environment.TIMES}
	assert seen["day"].sum() > seen["morning"].sum() > seen["night"].sum() * 2 and seen["evening"][0] > seen["evening"][2] * 1.3
	scene = opened(outdoor, (0, 0), clock="day")
	scene.draw(0, 20, now=0.0)
	scene.set_clock("night")
	scene.draw(0, 20, now=1.0)
	half = mean(scene.draw(0, 20, now=1.25))
	assert scene.changing and seen["night"].sum() < half.sum() < seen["day"].sum()
	assert np.allclose(mean(scene.draw(0, 20, now=2.0)), seen["night"], atol=.5) and not scene.changing
	ok("environment", "set", outdoor, 0, "time=custom")
	assert np.array_equal(*(np.asarray(opened(outdoor, (0, 0), clock=t).draw(0)) for t in ("day", "night")))
	out = ok("render", "view", outdoor, "--cell", "0,0", "--clock", "night", "--size", "64x36")
	assert out["floor"] == outdoor


def test_sun(ok, outdoor, opened):
	"""太陽の光は、上の開いたグリッドにだけ当たる。"""
	ok("environment", "set", outdoor, 0, "light.on=false", "ambient.power=0", "fog.on=false", "sun.on=true", "sun.pitch=80")
	assert mean(opened(outdoor, (0, 0)).draw(0, -60)).max() > 5
	ok("ceiling", outdoor, "--rect", "0,0,4,4", "--slot", 1)
	assert mean(opened(outdoor, (0, 0)).draw(0, -60)).max() == 0


def test_backdrop(ok, dfm, outdoor, opened, root):
	"""背景の絵が、90 度ごとに同じ見え方になる。使えない絵は、警告して空だけにする。"""
	ok("environment", "set", outdoor, 0, "sky.kind=backdrop", f"sky.layers={json.dumps([LAYER])}")
	scene = opened(outdoor, (0, 0))
	layer, = scene.air["sky"].layers
	assert layer.turns % 4 == 0 and "backdrop_unreadable" not in [w["code"] for w in scene.library.warnings]
	assert "backdrop_missing" not in [i["code"] for i in dfm("check", outdoor)[1]["data"]["issues"]]
	ok("environment", "set", outdoor, 0, 'sky.layers=[{"texture":"test_set/none"}]')
	assert "backdrop_missing" in [i["code"] for i in dfm("check", outdoor)[1]["data"]["issues"]]
	scene = opened(outdoor, (0, 0))
	assert not scene.air["sky"].layers and "backdrop_unreadable" in [w["code"] for w in scene.library.warnings]


def test_blend():
	"""背景のない空からも、背景のある空へなだらかに変わる。同じ絵は重ねずに色だけを変える。"""
	picture = lambda name: (name, (20, 10))
	zones = [environment.base() for _ in range(3)]
	for z, tint in zip(zones[1:], ("#FFFFFF", "#000000")):
		z["sky"].update(kind="backdrop", tint=tint, layers=[environment.full_layer(LAYER)])
	a, b, c = (atmosphere(z, 27.0, picture) for z in zones)
	half = blend(a, b, .5)["sky"]
	assert half.veil == .5 and [v.opacity for v in half.layers] == [.5]
	half = blend(b, c, .5)["sky"]
	assert len(half.layers) == 1 and half.layers[0].color == pytest.approx((.5, .5, .5)) and half.layers[0].opacity == 1


def test_view_remembers(root, made):
	name = Project(root).resolve(made)
	views.write(root, name, (0, 0), clock="night")
	assert views.read(Project(root))["clock"] == "night"
	path = views.path(root)
	value = json.loads(path.read_text(encoding="utf-8"))
	del value["clock"]
	path.write_text(json.dumps(value), encoding="utf-8")
	assert views.read(Project(root))["clock"] == "day"


def test_deployed_times(ok, made, tmp_path):
	ok("deploy", "--to", tmp_path / "out")
	assert json.loads((tmp_path / "out/DungeonFloorList.json").read_text(encoding="utf-8"))["times"] == daytime.PRESETS


def test_swap_environment(ok, dfm, made):
	"""環境の番号を入れ替えても、どのグリッドも、どの時間帯でも、見た目が変わらない。"""
	from dungeon_floor_master.floor import edit, environment, model
	f = model.Floor("a", 4, 2)
	edit.set_environment(f, 0, {"time": "clock", "fog.end": 30, "times.night.fog.color": "#111111", "times.day.screen.on": False})
	edit.add_environment(f, "one", {"name": "一", "memo": "説明", "time": "night", "sky.kind": "sky", "light.power": 3, "times.night.light.power": 2, "times.day.sky.kind": "dark", "times.evening.fog.end": 50})
	edit.add_environment(f, "two", {"fog.end": 12, "tone.tint": "#ABCDEF", "times.night.fog.color": "#222222"})
	f.grid["zone"][0][:], f.grid["cells"][0][:] = bytes([0, 1, 2, 1]), bytes([1, 1, 1, 0])

	def seen():
		out = []
		for i, zone in enumerate(f.environments):
			z = environment.resolve(f.environments, i)
			times = {t: {g: v for g, v in own.items() if g != "screen"} for t, own in z["times"].items()}
			out.append((zone["id"], zone["name"], zone.get("memo"), z["time"], daytime.settings(z), [(daytime.settings(z, t, times), z["times"].get(t, {}).get("screen", z["screen"])) for t in daytime.TIMES]))
		return out
	for a, b in ((0, 1), (1, 2), (2, 0), (0, 1)):
		before, cells = seen(), list(f.grid["zone"][0])
		edit.swap_environment(f, a, b, daytime.PRESETS)
		order = {a: b, b: a}
		assert seen() == [before[order.get(i, i)] for i in range(3)]
		assert list(f.grid["zone"][0][:3]) == [order.get(v, v) for v in cells[:3]]
		# 使わないグリッドは、0 番を入れ替えるときだけ、番号を保つ
		assert f.grid["zone"][0][3] == (cells[3] if 0 in (a, b) else order.get(cells[3], cells[3])) and not any(f.grid["zone"][1])
		issues = []
		environment.check(f.environments, issues)
		assert not issues and environment.compact(f.environments) == f.environments
	ok("environment", "add", "f", "x", "fog.end=9")
	ok("environment", "swap", "f", 0, 1)
	assert ok("show", "f")["environments"][0]["id"] == "x"
	assert dfm("environment", "swap", "f", 0, 5)[0] != 0
