"""時間帯、太陽の光、背景の絵。"""

import json

import numpy as np
import pytest
from dungeon_kit import daytime
from dungeon_kit.render import Renderer
from conftest import air
from PIL import Image
from test_view import made, parts as plain  # noqa: F401

from dungeon_floor_master.files import view as views
from dungeon_floor_master.files.project import Project
from dungeon_floor_master.errors import ToolError
from dungeon_floor_master.floor import edit, environment, inspect, model
from dungeon_floor_master.preview.scene import Scene, atmosphere, blend

LAYER = {"texture": "trees", "bottom": 0, "top": 10, "repeat": 0, "turn": 0, "color": "#FFFFFF", "haze": 0, "far": False}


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


def test_values_match():
	"""環境の値が、時間帯の値と同じ項目を持つ。"""
	assert environment.TIMES == daytime.TIMES and tuple(environment.VALUES) == daytime.GROUPS
	assert all(set(items) <= set(environment.VALUES[g]) for own in daytime.PRESETS.values() for g, items in own.items())


def test_settings():
	"""環境、決まった値、環境の時間帯ごとの値の順に重なる。"""
	zone, = environment.of_set("s", [{"id": "a", "times": {"night": {"fog": {"color": "#112233"}}}}])
	night = daytime.settings(zone, "night", zone["times"])
	assert night["fog"]["color"] == "#112233" and night["fog"]["end"] == pytest.approx(27 * .6) and night["sky"]["kind"] == "backdrop"
	assert daytime.settings(zone) == {g: zone[g] for g in daytime.GROUPS}
	assert [daytime.chosen(t, "evening") for t in ("custom", "clock", "day")] == [None, "evening", "day"]


def test_clock(ok, outdoor, opened, root, plain):
	"""時刻に従うゾーンだけが切り替わる。夜は暗く、夕は赤い。"""
	air(plain, "base", "time=clock")
	seen = {t: mean(opened(outdoor, (0, 0), clock=t).draw(0, 20)) for t in environment.TIMES}
	assert seen["day"].sum() > seen["morning"].sum() > seen["night"].sum() * 2 and seen["evening"][0] > seen["evening"][2] * 1.3
	scene = opened(outdoor, (0, 0), clock="day")
	scene.draw(0, 20, now=0.0)
	scene.set_clock("night")
	scene.draw(0, 20, now=1.0)
	half = mean(scene.draw(0, 20, now=1.25))
	assert scene.changing and seen["night"].sum() < half.sum() < seen["day"].sum()
	assert np.allclose(mean(scene.draw(0, 20, now=2.0)), seen["night"], atol=.5) and not scene.changing
	air(plain, "base", "time=custom")
	assert np.array_equal(*(np.asarray(opened(outdoor, (0, 0), clock=t).draw(0)) for t in ("day", "night")))
	out = ok("render", "view", outdoor, "--cell", "0,0", "--clock", "night", "--size", "64x36")
	assert out["floor"] == outdoor


def test_sun(ok, outdoor, opened, plain):
	"""太陽の光は、上の開いたグリッドにだけ当たる。"""
	air(plain, "base", "light.on=false", "ambient.power=0", "fog.on=false", "sun.on=true", "sun.pitch=80")
	assert mean(opened(outdoor, (0, 0)).draw(0, -60)).max() > 5
	ok("ceiling", outdoor, "--rect", "0,0,4,4", "--slot", 1)
	assert mean(opened(outdoor, (0, 0)).draw(0, -60)).max() == 0


def test_backdrop(outdoor, opened, plain):
	"""背景の絵が、90 度ごとに同じ見え方になる。使えない絵は、警告して空だけにする。"""
	air(plain, "base", "sky.kind=backdrop", f"sky.layers={json.dumps([LAYER])}")
	scene = opened(outdoor, (0, 0))
	layer, = scene.air["sky"].layers
	assert layer.turns % 4 == 0 and "backdrop_unreadable" not in [w["code"] for w in scene.library.warnings]
	air(plain, "base", 'sky.layers=[{"texture":"none"}]')
	scene = opened(outdoor, (0, 0))
	assert not scene.air["sky"].layers and "backdrop_unreadable" in [w["code"] for w in scene.library.warnings]


def test_blend():
	"""背景のない空からも、背景のある空へなだらかに変わる。同じ絵は重ねずに色だけを変える。"""
	picture = lambda name: (name, (20, 10))
	zones = [environment.base() for _ in range(3)]
	for z, tint in zip(zones[1:], ("#FFFFFF", "#000000")):
		z["sky"].update(kind="backdrop", tint=tint, layers=[dict(LAYER)])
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


def test_swap_environment():
	"""環境の番号を入れ替えても、どのグリッドも環境が変わらない。フロアにない番号も入れ替えられる。"""
	parts = inspect.Parts({"s": {}}, {}, {"s": environment.of_set("s", [{"id": i} for i in ("base", "one", "two", "three")])})
	f = model.Floor("a", 4, 2)
	f.part_set, f.environments = "s", ["base", "one", "two"]
	f.grid["zone"][0][:], f.grid["cells"][0][:] = bytes([0, 1, 2, 1]), bytes([1, 1, 1, 0])
	for a, b in ((0, 1), (1, 2), (2, 0), (0, 1), (0, 3)):
		cells = list(f.grid["zone"][0])
		seen = [f.environments[v] for v in cells[:3]]
		edit.swap_environment(f, parts, a, b)
		order = {a: b, b: a}
		assert [f.environments[v] for v in f.grid["zone"][0][:3]] == seen
		# 使わないグリッドは、0 番を入れ替えるときだけ、番号を保つ
		assert f.grid["zone"][0][3] == (cells[3] if 0 in (a, b) else order.get(cells[3], cells[3])) and not any(f.grid["zone"][1])
	assert sorted(f.environments) == ["base", "one", "three", "two"]
	with pytest.raises(ToolError):
		edit.swap_environment(f, parts, 0, 4)


def merged(zones, screen):
	"""ゲーム側の読み方。1 番以降は、書いていない項目を 0 番から引き継ぐ。"""
	out = []
	for zone in zones:
		full = {"times": {}, "screen": {"on": True}, "time": "custom"}
		for own in zones[:1] if zone is zones[0] else (zones[0], zone):
			for k, v in own.items():
				if k == "times":
					for t, groups in v.items():
						for g, items in groups.items():
							full["times"].setdefault(t, {}).setdefault(g, {}).update(items)
				elif isinstance(v, dict):
					full.setdefault(k, {}).update(v)
				else:
					full[k] = v
		shown = {**(screen or {}), **full["screen"]}
		out.append((full["id"], full["time"], [daytime.settings(full, t, full["times"]) for t in (None, *daytime.TIMES)], {k: v for k, v in shown.items() if k != "on"} if shown["on"] and screen else None))
	return out


def test_packed():
	"""組み込み用の形を、0 番から引き継いで読むと、どの時間帯でも、元の環境と同じになる。"""
	leaf, snow = ({"texture": ["a"], "motion": m, "density": 3} for m in ("leaf", "snow"))
	items = environment.of_set("s", [
		{"id": "a", "time": "clock", "fog": {"end": 30}, "times": {"night": {"fog": {"color": "#111111"}, "sky": {"mist": 1}}}},
		{"id": "b", "time": "night", "sky": {"kind": "sky"}, "light": {"power": 3}, "times": {"night": {"light": {"power": 2}}, "day": {"sky": {"kind": "dark"}}}, "screen": leaf},
		{"id": "c", "fog": {"end": 12}, "times": {"night": {"fog": {"color": "#222222"}}}, "screen": snow}, {"id": "d"},
	])
	for order in ((0, 1, 2, 3), (1, 0, 3, 2), (3, 2), (2, 1), (0, 3), (3,)):
		chosen = [items[i] for i in order]
		zones, screen = environment.packed(chosen, daytime.PRESETS)
		expected = [(e["id"], e["time"], [daytime.settings(e, t, e["times"]) for t in (None, *daytime.TIMES)], e.get("screen")) for e in chosen]
		assert merged(zones, screen) == expected
		assert all("screen" not in z for z in zones) or screen
