"""点光源の届く範囲、環境ゾーン、続けて再生するアニメーション、デカール、エフェクトの目印。"""

import copy
import json
import random

import numpy as np
import pytest
from dungeon_kit import animation
from dungeon_kit.dungeon import Grid
from dungeon_kit.render import LAMPS, Renderer
from PIL import Image
from test_layout import PARTS, new, put, view
from test_view import made, parts as plain  # noqa: F401

from dungeon_floor_master.files.project import Project
from dungeon_floor_master.floor import environment, inspect, model, rules
from dungeon_floor_master.layout.arrange import Layout, effect_box, prop_matrix
from dungeon_floor_master.preview.scene import Scene, atmosphere, blend

BURN = {
	"type": "dungeonAnimation", "formatVersion": 1, "name": "burn", "description": "", "target": "torch", "action": "burn", "duration": 2.0, "loop": True, "stagger": False, "events": [],
	"tracks": [{"node": "Fire", "property": "power", "keys": [{"time": 0, "value": 3}, {"time": 1, "value": 1}, {"time": 2, "value": 3}]},
		{"node": "Body", "property": "material", "slot": "surface", "keys": [{"time": 0, "value": "barrel"}, {"time": 1, "value": "wall"}]}],
}
OUT = {**BURN, "name": "out", "action": "out", "tracks": [{"node": "Body", "property": "visible", "keys": [{"time": 0, "value": False}]}, {"node": "Fire", "property": "power", "keys": [{"time": 0, "value": 0}]}]}


@pytest.fixture
def parts(plain):
	"""松明と、苔のデカールを加えたパーツセット。"""
	file = plain / "parts.json"
	value = json.loads(file.read_text(encoding="utf-8"))
	found = {p["id"]: p for p in value["parts"]}
	torch = found["torch"]
	del torch["mesh"]
	found["barrel"]["slots"] = {"surface": "barrel"}
	torch.update(bounds={"min": [-.1, 0, 0], "max": [.1, .3, .3]}, assembly=[{"node": "Body", "part": "barrel", "position": [0, 0, 0], "rotation": [0, 0, 0]}], lights=[{"name": "Fire", "position": [0, 1.5, .5], "color": "#FF8040", "power": 3, "range": 9}],
		animations=[{"name": n, "file": f"Models/{n}.anim.json", "loop": True} for n in ("burn", "out")])
	value["parts"].append({**found["wall"], "id": "moss", "kind": "decal"})
	for clip in (BURN, OUT):
		(plain / "Models" / f"{clip['name']}.anim.json").write_text(json.dumps(clip), encoding="utf-8")
	file.write_text(json.dumps(value), encoding="utf-8")
	return plain


@pytest.fixture
def dark(ok, made):
	"""プレイヤーの光と環境光を消した部屋に、松明を 1 つ置く。"""
	ok("environment", "set", made, 0, "light.on=false", "ambient.power=0", "fog.on=false")
	ok("slot", "set", made, "prop", 1, "test_set/torch", "--animation", "burn")
	ok("prop", "add", made, "1,0", "--slot", 1)
	return made


@pytest.fixture
def opened(root):
	"""フロアを開く。"""
	made = []
	def run(name, cell, **options):
		project = Project(root)
		renderer = Renderer((160, 90))
		made.append(renderer)
		return Scene(project, project.load(project.resolve(name)), renderer, cell, **options)
	yield run
	for r in made:
		r.close()


def mean(image):
	return float(np.asarray(image.convert("RGB"), float).mean())


#-----------------------------------------------------------
# 光の届くグリッド

@pytest.mark.parametrize("seed", range(30))
def test_same_as_kit(seed):
	"""dungeon_kit の計算と一致する。"""
	rng = random.Random(seed)
	floor, edges, doors = new(7, 6), {}, set()
	for y in range(6):
		for x in range(7):
			floor.grid["cells"][y][x] = rng.random() < .9
	for y in range(6):
		for x in range(7):
			for face, side in (("east", "E"), ("south", "S")):
				number = rng.choice((0, 0, 0, 1, 2, 3))
				if number and floor.neighbour(x, y, face):
					put(floor, x, y, face, number)
					edges[x, 5 - y, side] = {1: "wall", 2: "door", 3: "arch"}[number]
					if number == 2 and rng.random() < .5:
						doors.add((x, y, face))
	v = view(floor)
	open_doors = {v.edge(*d) for d in doors}
	grid = Grid.parse(["".join("." if floor.used(x, 5 - r) else "#" for x in range(7)) for r in range(6)], edges)
	from dungeon_kit.dungeon import edge_key
	closed = {edge_key(*k) for k, kind in edges.items() if kind == "door" and (k[0], 5 - k[1], {"E": "east", "S": "south"}[k[2]]) not in doors}
	for x, y in ((3, 3), (0, 0), (5, 2)):
		if floor.used(x, y):
			mine = {(x + i, 5 - y - j) for i, j in rules.lit(v, x, y, 3, open_doors)}
			assert mine == grid.lit(x, 5 - y, 15, closed=closed)


def test_lit_loop_and_one_side():
	floor = new(3, 3)
	floor.loop["x"] = True
	assert (-1, 0) in rules.lit(view(floor), 0, 1, 1)
	# 片側だけの壁は、光の側の面で決まる
	put(floor, 1, 1, "north", 1, both=False)
	assert (0, 1) not in rules.lit(view(floor), 1, 1, 1) and (0, -1) in rules.lit(view(floor), 1, 2, 1)


def test_sees():
	floor = new(4, 4)
	put(floor, 1, 1, "east", 1)
	v = view(floor)
	assert not rules.sees(v, (1, 1), (3, 1)) and rules.sees(v, (1, 2), (3, 2)) and rules.sees(v, (1.2, 1), (1.4, 1.3))
	put(floor, 1, 1, "east", 2)
	v = view(floor)
	assert not rules.sees(v, (1, 1), (2, 1)) and rules.sees(v, (1, 1), (2, 1), {v.edge(1, 1, "east")}) and not rules.sees(v, (3, 3), (9, 3))


#-----------------------------------------------------------
# 配置

def test_action_order():
	"""場所の指定、スロットの既定の順に使う。空の文字列なら再生しない。"""
	floor = new(3, 1)
	floor.slots["floor"][1]["animation"] = "glow"
	floor.faces[1, 0, "floor"], floor.faces[2, 0, "floor"] = {"animation": ""}, {"animation": "other"}
	floor.slots["prop"] = [{"part": "s/torch", "animation": "burn"}]
	base = {"slot": 0, "at": [1, 0], "anchor": "floor", "offset": [0, 0, 0], "rotation": 0, "scale": 1}
	floor.props = [base, {**base, "animation": ""}, {**base, "at": [2, 0], "animation": "out"}]
	layout = Layout(view(floor))
	assert [next(i.action for i in layout.cell(x, 0) if i.kind == "floor") for x in range(3)] == ["glow", None, "other"]
	assert [(i.action, i.where) for i, _, _ in layout.props] == [("burn", (1, 0, 10)), (None, (1, 0, 11)), ("out", (2, 0, 10))]


def test_idle():
	"""何も指定しなければ、パーツの既定の動きを再生する。スロットの空の文字列なら再生しない。"""
	parts = copy.deepcopy(PARTS)
	parts.sets["s"]["torch"]["idle"] = "sway"
	entry = {"part": "s/torch"}
	for slot, own, name in ((None, None, "sway"), ("", None, None), ("a", None, "a"), (None, "", None), ("a", "", None), ("", "b", "b"), (None, "b", "b")):
		floor = new(2, 1)
		floor.slots["prop"] = [{**entry, **({} if slot is None else {"animation": slot})}]
		floor.props = [{"slot": 0, "at": [1, 0], "anchor": "floor", "offset": [0, 0, 0], "rotation": 0, "scale": 1, **({} if own is None else {"animation": own})}]
		assert [i.action for i, _, _ in Layout(rules.View(floor, parts)).props] == [name], (slot, own)
	assert rules.View(floor, parts).playing({"part": "s/none"}) is None


def test_flowing_picture(ok, made, plain, opened):
	"""流れる絵は、動きの指定がなくても動く。流れるパーツがなければ、時刻で変わらない。"""
	ok("environment", "set", made, 0, "ambient.power=1")
	scene = opened(made, (1, 0))
	a, b = (np.asarray(scene.draw(0, -30, time=t), int) for t in (0, .3))
	assert not scene.moving and (a == b).all()
	file = plain / "parts.json"
	value = json.loads(file.read_text(encoding="utf-8"))
	Image.fromarray(np.uint8([[[v] * 3 for _ in range(32)] for v in [255] * 8 + [0] * 24])).save(plain / "Models/floor_color.png")
	for material in value["materials"]:
		material["size"] = [2.5, 2.5]
	floor = next(p for p in value["parts"] if p["id"] == "floor")
	floor.update(slots={"surface": "floor"}, flow={"surface": [0, 1.25]})
	file.write_text(json.dumps(value), encoding="utf-8")
	scene = opened(made, (1, 0))
	a, b, c = (np.asarray(scene.draw(0, -30, time=t), int) for t in (0, .6, 2))
	assert scene.moving and abs(a - b).max() > 40 and abs(a - c).max() <= 2


def test_item_cells():
	"""境界のものは両側、柱は角を囲むグリッドの光を受ける。loop の続きでは、グリッドもずれる。"""
	floor = new(3, 3)
	put(floor, 1, 1, "north", 3)
	floor.grid["pillarNE"][1][1] = 1
	floor.loop["x"] = True
	layout = Layout(view(floor))
	arch, pillar = (next(i for i in layout.cell(1, 1) if i.kind == k) for k in ("openingArch", "pillar"))
	assert arch.cells == ((1, 1), (1, 2)) and pillar.cells[0] == (1, 1) and set(pillar.cells) == {(1, 1), (2, 1), (1, 2), (2, 2)}
	assert next(i for i in layout.cell(4, 1) if i.kind == "floor").cells == ((4, 1),)


# アンカー → 0 度のときの絵の上と右（X 東、Y 上、Z 北）。仕様書の表
TABLE = {"floor": ((0, 0, 1), (1, 0, 0)), "ceiling": ((0, 0, 1), (-1, 0, 0)), "north": ((0, 1, 0), (1, 0, 0)), "south": ((0, 1, 0), (-1, 0, 0)), "east": ((0, 1, 0), (0, 0, -1)), "west": ((0, 1, 0), (0, 0, 1))}
INSIDE = {"floor": (0, 1, 0), "ceiling": (0, -1, 0), "north": (0, 0, -1), "south": (0, 0, 1), "east": (-1, 0, 0), "west": (1, 0, 0)}


@pytest.mark.parametrize("anchor", model.ANCHORS)
def test_decal_direction(anchor):
	flip = np.array([1, 1, -1])
	prop = {"at": [0, 0], "anchor": anchor, "offset": [0, 0, 0], "rotation": 0, "scale": 2}
	m, turned = prop_matrix(prop, "decal")[:3, :3] / 2, prop_matrix({**prop, "rotation": 90}, "decal")[:3, :3] / 2
	up, right = TABLE[anchor]
	assert np.allclose(m[:, 1] * flip, up) and np.allclose(m[:, 0] * flip, right) and np.allclose(m[:, 2] * flip, INSIDE[anchor])
	# 内側から見て右回りなので、上を向いていた所は右を向く
	assert np.allclose(turned[:, 1], m[:, 0]) and np.allclose(turned[:, 2], m[:, 2]) and np.linalg.det(turned) == pytest.approx(1)


def test_effect_place():
	"""位置は底面の中央。天井では上面の中央。"""
	known = inspect.Parts(PARTS.sets, {"mist": {"name": "mist", "description": "", "size": [2, 1, 4]}})
	floor = new(3, 3)
	floor.slots["prop"] = [{"part": "effect/mist"}, {"part": "effect/none"}]
	floor.props = [{"slot": s, "at": [1, 1], "anchor": a, "offset": [0, 0, 0], "rotation": 0, "scale": 1} for s, a in ((0, "floor"), (0, "ceiling"), (1, "floor"))]
	layout = Layout(rules.View(floor, known))
	assert [(i.kind, *low.round(3), *high.round(3)) for i, low, high in layout.props] == [("effect", 4, 0, -7, 6, 1, -3), ("effect", 4, 4, -7, 6, 5, -3), ("effect", 4.5, 0, -5.5, 5.5, 1, -4.5)]
	assert effect_box(known, "effect/mist")[1] == (1, 1, 2)


#-----------------------------------------------------------
# 環境ゾーン

def test_blend():
	zones = [environment.base(), environment.base()]
	zones[1]["fog"]["end"], zones[1]["light"]["power"], zones[1]["sky"]["kind"] = 17, 0, "sky"
	a, b = atmosphere(zones[0], 27.0), atmosphere(zones[1], 17.0)
	half = blend(a, b, .5)
	assert half["distance"] == half["fog"][1] == 22 and np.allclose(half["color"], np.array(a["color"]) / 2) and len(half["sky"]) == 2
	assert blend(a, a, .3) == {**a, "color": pytest.approx(a["color"]), "offset": pytest.approx(a["offset"]), "fog": pytest.approx(a["fog"]), "fogColor": pytest.approx(a["fogColor"])}
	zones[1]["light"].update(kind="spot", power=1.6)
	assert max(blend(a, atmosphere(zones[1], 17.0), .5)["color"]) == 0


def test_zone_changes_slowly(ok, made, opened):
	"""ゾーンをまたぐと 0.5 秒で切り替え、その間は遠い方の表示距離で展開する。"""
	ok("environment", "add", made, "near", "fog.end=12")
	ok("zone", made, "--rect", "0,0,3,2", "--set", 1)
	scene = opened(made, (1, 2))
	scene.draw(0, now=10.0)
	scene.move((1, 1))
	assert scene.stage.distance == 27
	scene.draw(0, now=10.1)
	assert scene.changing and scene.air["distance"] == 27
	scene.draw(0, now=10.35)
	assert scene.air["distance"] == pytest.approx(19.5)
	scene.draw(0, now=10.7)
	assert not scene.changing and scene.stage.distance == scene.air["distance"] == 12
	# 時刻を渡さなければ、すぐに切り替わる
	scene.move((1, 2))
	scene.draw(0)
	assert not scene.changing and scene.air["distance"] == 27


def test_ambient_follows_the_place(ok, made, opened):
	"""離れた所からでも、置かれたグリッドのゾーンの環境光で見える。"""
	ok("environment", "set", made, 0, "light.on=false", "ambient.power=0", "fog.on=false")
	scene = opened(made, (1, 0))
	doors = {(1, 2, "north"): 1.0}
	assert mean(scene.draw(0, opened=doors)) == 0
	ok("environment", "add", made, "red", "ambient.color=#FF0000", "ambient.power=1")
	ok("zone", made, "--rect", "0,3,3,2", "--set", 1)
	image = np.asarray(opened(made, (1, 0)).draw(0, opened=doors).convert("RGB"), int)
	assert image[..., 0].max() > 40 and image[..., 1:].max() == 0 and image[-1].max() == 0


#-----------------------------------------------------------
# 灯りとアニメーション

def test_torch_lights_its_room(ok, dark, opened):
	scene = opened(dark, (1, 2))
	bright = mean(scene.draw(180))
	assert scene.playing and bright > 3 and mean(scene.draw(180, time=1.0)) < bright
	assert mean(scene.draw(180, time=2.0)) == pytest.approx(bright)
	# 扉の向こうへは、少しでも開いている間だけ届く
	ok("wall", dark, "0,2,north", "2,2,north", "--slot", 1)
	ok("prop", "add", dark, "1,2", "--slot", 1)
	scene = opened(dark, (1, 3))
	assert mean(scene.draw(0)) == 0 and mean(scene.draw(0, opened={(1, 2, "north"): .1})) > .1


def test_unlit_torch(ok, dark, opened):
	ok("prop", "set", dark, "1,0", "--index", 0, "--animation", "out")
	scene = opened(dark, (1, 2))
	assert not scene.sources and mean(scene.draw(180)) == 0
	item = scene.stage.lists[-1][0]
	assert item.part == "test_set/torch" and scene.library.pieces(item) == []


def test_material_switch(dark, opened):
	scene = opened(dark, (1, 2))
	item = next(i for items in scene.stage.lists for i in items if i.part == "test_set/torch")
	a, b = (scene.library.pieces(item, 0.0, t)[0][2]["barrel"] for t in (.5, 1.5))
	assert a is scene.library.textures["test_set", "barrel"] and b is scene.library.textures["test_set", "wall"]


def test_stagger_matches_spec():
	"""仕様書の式。"""
	x, y, n = 12, 7, 13
	assert animation.stagger(x, y, n) == ((x * 73856093 ^ y * 19349663 ^ n * 83492791) & 0xFFFFFFFF) % 1000 / 1000


def test_nearest_lamps_and_fade(ok, dark, opened):
	"""近い 8 個までを使い、入れ替わる光は少しずつ変える。"""
	for x in range(3):
		for y in range(5):
			ok("prop", "add", dark, f"{x},{y}", "--slot", 1)
	scene = opened(dark, (0, 0))
	scene.draw(0, now=1.0)
	first = set(scene.levels)
	assert len(scene.sources) == 15 and len(first) == LAMPS and set(scene.levels.values()) == {1.0} and not scene.changing
	scene.move((2, 4))
	seen = []
	for i in range(1, 9):
		scene.draw(0, now=1.0 + i * .05)
		assert len(scene.levels) <= LAMPS
		seen.append(dict(scene.levels))
	assert any(0 < v < 1 for v in seen[0].values()) and set(seen[-1]) != first and set(seen[-1].values()) == {1.0} and not scene.changing


def test_edit_keeps_lights(ok, dark, opened, root):
	scene = opened(dark, (1, 2))
	before = mean(scene.draw(180))
	ok("prop", "remove", dark, "1,0", "--index", 0)
	project = Project(root)
	scene.replace(project.load(project.resolve(dark)), project.parts)
	assert before > 3 and mean(scene.draw(180)) == 0 and not scene.sources and not scene.playing


#-----------------------------------------------------------
# デカールとエフェクト

def test_decal_and_effect_commands(ok, dfm, dark, tmp_path):
	ok("environment", "set", dark, 0, "light.on=true")
	ok("project", "effect", "add", "mist", "--size", "1,1,1")
	ok("slot", "set", dark, "prop", 2, "test_set/moss")
	ok("slot", "set", dark, "prop", 3, "effect/mist")
	names, images = "abc", {}
	ok("prop", "add", dark, "1,1", "--slot", 3)
	for name, args in zip(names, ((), ("--no-effects",), ("--time", "1"))):
		path = tmp_path / f"{name}.png"
		ok("render", "view", dark, "--cell", "1,2", "--facing", "south", "--size", "320x180", "--out", path, *args)
		images[name] = path.read_bytes()
	assert len(set(images.values())) == 3
	assert ok("prop", "add", dark, "1,4", "--slot", 2, "--anchor", "north")["prop"]["offset"] == [0, 0, -0.26]
	assert dfm("render", "view", dark, "--cell", "1,2", "--time", "-1")[1]["errors"][0]["code"] == "value_invalid"


def test_marks_hide_behind_walls(ok, dark, opened):
	ok("project", "effect", "add", "mist", "--size", "1,1,1")
	ok("slot", "set", dark, "prop", 3, "effect/mist")
	ok("prop", "add", dark, "1,4", "--slot", 3)
	scene = opened(dark, (1, 2))
	scene.draw(0)
	assert scene.marks == []
	scene.draw(0, opened={(1, 2, "north"): 1.0})
	(name, x, y), = scene.marks
	assert name == "mist" and x == pytest.approx(.5) and 0 < y < 1
	scene.effects, scene.marks = False, []
	scene.draw(0, opened={(1, 2, "north"): 1.0})
	assert scene.marks == []


#-----------------------------------------------------------
# パーティクル

@pytest.fixture
def fire(parts, dark, ok):
	"""松明の上に付ける炎。色の付いた粒子と、揺らぐ光を持つ。"""
	emitter = {"name": "Flame", "textures": ["spark"], "frames": "random", "blend": "add", "facing": "camera", "rate": 20, "position": [0, 0, 0], "shape": {"kind": "sphere", "radius": .1}, "lifetime": [.5, 1], "direction": [0, 1, 0], "spread": 10,
		"speed": [.5, 1], "gravity": [0, 0, 0], "drag": 0, "size": [.4, .6], "aspect": 1, "rotation": [0, 0], "spin": [0, 0], "color": "#2040FF", "sizeOverLife": [], "colorOverLife": [], "opacityOverLife": [], "glow": 1}
	light = {"name": "Blue", "position": [0, .2, 0], "color": "#4060FF", "power": 3, "range": 9, "flicker": {"amount": .5, "speed": 6}}
	value = {"type": "dungeonParticle", "formatVersion": 1, "name": "fire", "description": "", "behaviors": [{"name": "burn", "seed": 1, "emitters": [emitter], "lights": [light]}, {"name": "calm", "seed": 2, "emitters": [emitter], "lights": []}]}
	(parts / "Models/fire.particle.json").write_text(json.dumps(value), encoding="utf-8")
	file = parts / "parts.json"
	listing = json.loads(file.read_text(encoding="utf-8"))
	for kind, color in (("color", (255, 255, 255, 255)), ("normal", (128, 128, 255, 255))):
		Image.new("RGBA", (4, 4), color).save(parts / f"Models/spark_{kind}.png")
	listing["materials"].append({"id": "spark", "color": "Models/spark_color.png", "normal": "Models/spark_normal.png", "variants": []})
	listing["particles"] = [{"id": "fire", "description": "炎", "file": "Models/fire.particle.json", "bounds": {"min": [-.6, -.5, -.6], "max": [.6, 1.6, .6]}, "materials": ["spark"], "behaviors": [{"name": "burn", "lights": [light]}, {"name": "calm"}]}]
	next(p for p in listing["parts"] if p["id"] == "torch")["mounts"] = [{"id": "fire", "position": [0, 1.5, .5]}]
	file.write_text(json.dumps(listing), encoding="utf-8")
	ok("slot", "set", dark, "prop", 5, "test_set/fire")
	ok("prop", "set", dark, "1,0", "--animation", "out")
	return dark


def test_particles_keep_playing(ok, dark, fire, opened):
	"""粒子や揺らぐ光がある間だけ、描き続ける。"""
	ok("prop", "remove", dark, "1,0", "--all")
	assert not opened(dark, (1, 1)).playing
	ok("prop", "add", dark, "1,0", "--slot", 5, "--animation", "")
	assert not opened(dark, (1, 1)).playing
	ok("prop", "set", dark, "1,0", "--animation", "calm")
	assert opened(dark, (1, 1)).playing


def blue(image):
	r, _, b = np.asarray(image.convert("RGB"), float).reshape(-1, 3).mean(0)
	return b - r


def test_fire(ok, dfm, fire, opened):
	"""台座に付けた炎が見え、光り、揺らぎ、親と一緒に動く。"""
	assert ok("parts", "--kind", "particle")["parts"][0]["animations"] == ["burn", "calm"]
	scene = opened(fire, (1, 1))
	none = blue(scene.draw(180))
	assert abs(none) < 1 and not scene.sources
	number = ok("prop", "add", fire, "--parent", 1, "--mount", "fire", "--slot", 5)["id"]
	scene = opened(fire, (1, 1))
	images = [blue(scene.draw(180, time=t)) for t in (0, .13, .26)]
	assert min(images) > none + 5 and len(set(images)) == 3 and len(scene.sources) == 1
	# 光だけを消した挙動、止めたもの
	ok("prop", "set", fire, "--id", number, "--animation", "calm")
	scene = opened(fire, (1, 1))
	assert none + .1 < blue(scene.draw(180)) < min(images) and not scene.sources
	ok("prop", "set", fire, "--id", number, "--animation", "")
	scene = opened(fire, (1, 1))
	assert blue(scene.draw(180)) == none and not scene.sources
	# 親を扉の向こうへ動かすと、炎も光も届かなくなる
	ok("prop", "set", fire, "--id", number, "--unset", "animation")
	ok("prop", "set", fire, "--id", 1, "--to", "1,4")
	scene = opened(fire, (1, 1))
	scene.draw(0)
	assert (1, 2) not in scene.masks and (1, 3) in scene.masks and [s.cell for g in scene.sources.values() for s in g] == [(1, 4)]
	scene.draw(0, opened={scene.view.edge(1, 2, "north"): 1.0})
	assert (1, 2) in scene.masks
	assert dfm("check", fire)[1]["data"]["count"]["error"] == 0


def test_particle_unreadable(ok, fire, opened, parts):
	ok("prop", "add", fire, "1,0", "--slot", 5)
	(parts / "Models/fire.particle.json").write_text("{", encoding="utf-8")
	scene = opened(fire, (1, 1))
	scene.draw(180)
	assert "particle_unreadable" in [w["code"] for w in scene.library.warnings]


def test_particle_thumbnail(fire, opened):
	from dungeon_floor_master.preview import thumbs
	assert blue(thumbs.draw(opened(fire, (1, 1)).library, "particle", "test_set/fire")) > 5
