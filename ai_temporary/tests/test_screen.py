"""画面全体の演出。指定、粒の動き、描画、ゾーンと時間帯ごとの表示。"""

import json
from pathlib import Path

import numpy as np
import pytest
from dungeon_kit.overlay import Overlay
from dungeon_kit.render import Renderer

from dungeon_floor_master.errors import ToolError
from dungeon_floor_master.files.project import Project
from dungeon_floor_master.floor import binary, edit, model, screen
from dungeon_floor_master.preview.scene import Scene

F = "庭"
SAMPLE = Path(__file__).resolve().parents[2] / "Samples/DungeonFloor"
LEAF = {"texture": ["forest/leaf_green"], "motion": "leaf"}


@pytest.fixture
def yard(ok, root):
	ok("floor", "new", F, "--set", "test_set", "--size", "4,4")
	return lambda: (lambda p: p.load(p.resolve(F)))(Project(root))


@pytest.fixture(scope="module")
def renderer():
	with_ = Renderer((320, 180))
	yield with_
	with_.close()


def test_command(ok, dfm, yard):
	before = yard().to_json()
	assert "screen" not in before and ok("show", F)["screen"] is None
	assert dfm("screen", F, "--texture", "test_set/b")[0] != 0 and dfm("screen", F, "--motion", "leaf")[0] != 0
	ok("screen", F, "--texture", "test_set/b,test_set/c", "--motion", "leaf", "--wind=-0.5", "--density", 40)
	value = yard().screen
	assert value == {**screen.DEFAULTS["leaf"], "texture": ["test_set/b", "test_set/c"], "motion": "leaf", "wind": -0.5, "density": 40}
	assert ok("show", F)["screen"] == value
	# 動かし方を変えると、数、大きさ、光を合わせ、ほかは保つ
	ok("screen", F, "--motion", "spore", "--density", 7)
	snow = yard().screen
	assert (snow["density"], snow["size"], snow["glow"], snow["wind"]) == (7, screen.DEFAULTS["spore"]["size"], screen.DEFAULTS["spore"]["glow"], -0.5)
	for args in (("--density", 0), ("--density", 301), ("--size", "0.2,0.1"), ("--size", "0,0.1"), ("--motion", "rain"), ("--color", "red"), ("--texture", "test_set/b,test_set/b"), ("--texture", "a"), ("--speed", 6), ("--clear", "--speed", 1)):
		assert dfm("screen", F, *args)[0] != 0, args
	assert yard().screen == snow
	ok("screen", F, "--clear")
	assert yard().to_json() == before


def test_missing_picture(dfm, ok, yard):
	ok("screen", F, "--texture", "test_set/b", "--motion", "leaf")
	code, out = dfm("check", F)
	assert code == 3 and "screen_missing" in json.dumps(out, ensure_ascii=False)


@pytest.mark.parametrize("change", [{}, {"motion": "leaf"}, {"texture": []}, {"texture": "a/b"}, {"texture": [["a/b"]]}, {"size": [1]}, {"size": 3}, {"glow": True}, {"density": 1.5}, {"other": 1}, None, 3])
def test_invalid(yard, change):
	value = yard().to_json()
	value["screen"] = {**LEAF, **change} if isinstance(change, dict) and change and change != {"motion": "leaf"} else change
	with pytest.raises(ToolError):
		model.Floor.from_json(value)


def test_defaults_are_filled(yard):
	"""省いた項目は補って保存し、バイナリでも同じ内容になる。"""
	value = {**yard().to_json(), "screen": LEAF}
	floor = model.Floor.from_json(value)
	assert floor.to_json()["screen"] == {**LEAF, **screen.DEFAULTS["leaf"]}
	assert binary.decode(binary.encode(floor)).screen == floor.screen


def test_zone_switch(yard):
	"""使うのが既定。0 番で使うなら、組ごと書かない。"""
	floor = yard()
	edit.add_environment(floor, "中", {})
	assert all("screen" not in z for z in floor.to_json()["environments"])
	edit.set_environment(floor, 1, {"screen.on": False})
	assert floor.to_json()["environments"][1]["screen"] == {"on": False}
	edit.set_environment(floor, 0, {"screen.on": False})
	zones = floor.to_json()["environments"]
	assert zones[0]["screen"] == {"on": False} and "screen" not in zones[1]
	edit.set_environment(floor, 0, {"screen.on": None})
	assert "screen" not in floor.to_json()["environments"][0]
	assert model.Floor.from_json(floor.to_json()).to_json() == floor.to_json()


#-----------------------------------------------------------
# 粒の動き

ASPECT = 16 / 9


def value(motion, **more):
	return {**screen.DEFAULTS[motion], "motion": motion, "color": (1, 1, 1), **more}


def inside(rows):
	return rows[(np.abs(rows[:, 0]) < ASPECT) & (np.abs(rows[:, 1]) < 1)]


@pytest.mark.parametrize("motion", screen.MOTIONS)
@pytest.mark.parametrize("aspect", [0.5, ASPECT, 3])
def test_count(motion, aspect):
	"""画面の形によらず、指定した数が見える。"""
	o, found = Overlay(), []
	for i in range(60):
		r = o.rows(value(motion, density=300, size=[.02, .12]), i * .7, aspect)
		found.append(((np.abs(r[:, 0]) < aspect) & (np.abs(r[:, 1]) < 1)).sum())
	assert np.mean(found) == pytest.approx(300, rel=.1)


@pytest.mark.parametrize("motion", screen.MOTIONS)
@pytest.mark.parametrize("step", [.1, -.1, 0])
def test_spread(motion, step):
	"""歩き続けても、旋回し続けても、散らばりが偏らない。"""
	o, n = Overlay(), np.zeros((3, 3))
	for i in range(900):
		r = inside(o.rows(value(motion, density=300), i * .016, ASPECT, 0 if step else i * 2, 0, (0, i * step)))
		if i > 300:
			n += np.histogram2d(r[:, 1], r[:, 0], bins=3, range=[[-1, 1], [-ASPECT, ASPECT]], weights=r[:, 9])[0]
	assert .7 < n.min() / n.mean() and n.max() / n.mean() < 1.35


@pytest.mark.parametrize("motion", screen.MOTIONS)
def test_smooth(motion):
	"""見えている間は、位置が飛ばない。"""
	o, v = Overlay(), value(motion, density=200)
	# 並びは近さの順で変わらないため、同じ行が同じ粒を指す
	last = o.rows(v, 0, ASPECT)
	for i in range(1, 600):
		now = o.rows(v, i / 60, ASPECT)
		seen = (np.abs(now[:, 0]) < ASPECT) & (np.abs(now[:, 1]) < 1) & (np.abs(last[:, 0]) < ASPECT) & (np.abs(last[:, 1]) < 1) & (now[:, 9] > .01)
		assert np.abs(now[seen, :2] - last[seen, :2]).max() < .04, i
		last = now


def moved(before, after):
	keep = np.abs(after[:, :2] - before[:, :2]).max(1) < .6
	return before[keep], after[keep]


def test_turn_and_walk():
	"""右を向くと左へ、右へ動くと左へ、前進すると外へ、後退すると中へ流れる。手前ほど大きい。1 回転で元に戻る。"""
	v = value("snow", density=300)
	def pair(first, second):
		o = Overlay()
		return moved(o.rows(v, 1, ASPECT, *first), o.rows(v, 1, ASPECT, *second))
	a, b = pair((0, 0, (0, 0)), (10, 0, (0, 0)))
	shift = b[:, 0] - a[:, 0]
	assert (shift < 0).all() and shift[-20:].mean() < shift[:20].mean() * 1.5
	a, b = pair((0, 0, (0, 0)), (360, 0, (0, 0)))
	assert len(a) > 200 and np.allclose(a[:, :5], b[:, :5], atol=1e-4)
	# 東を向いているとき、南への移動は右への移動になる
	a, b = pair((90, 0, (0, 0)), (90, 0, (0, -1)))
	assert ((b[:, 0] - a[:, 0]) < 0).all()
	for step, sign in ((1, 1), (-1, -1)):
		a, b = pair((90, 0, (0, 0)), (90, 0, (step, 0)))
		grown = np.hypot(b[:, 0], b[:, 1]) - np.hypot(a[:, 0], a[:, 1])
		assert np.mean(np.sign(grown) == sign) > .9
	a, b = pair((0, 0, (0, 0)), (0, 0, (0, 95)))
	assert np.array_equal(a, b)


def test_same_time_same_place():
	"""動かなければ、位置は時刻だけで決まる。"""
	a, b = Overlay(), Overlay()
	for t in (0, .5, 2):
		a.rows(value("leaf"), t, ASPECT)
	assert np.array_equal(a.rows(value("leaf"), 3, ASPECT), b.rows(value("leaf"), 3, ASPECT))


#-----------------------------------------------------------
# 描画

def scene(renderer, name="森", change=None, cell=(3, 14), clock="day"):
	p = Project(SAMPLE)
	f = p.load(p.resolve(name))
	if change:
		change(f)
	return Scene(p, f, renderer, cell, None, clock)


def picture(s, **options):
	return np.asarray(s.draw(0, 0, tuple(s.stage.center), **options).convert("RGB")).astype(int)


def test_drawn_over_everything(renderer):
	plain = picture(scene(renderer, change=lambda f: edit.set_screen(f, clear=True)), time=2)
	s = scene(renderer)
	assert s.playing
	fallen = picture(s, time=2)
	assert 0 < (np.abs(fallen - plain).max(-1) > 20).mean() < .3
	assert not np.array_equal(fallen, picture(s, time=2.3))
	assert not s.library.warnings


def test_hidden_by_zone_and_time(renderer):
	"""消したゾーンと時間帯では、演出のないフロアと同じ画像になり、描き直しも続けない。"""
	plain = picture(scene(renderer, change=lambda f: edit.set_screen(f, clear=True)), time=2)
	assert np.array_equal(picture(scene(renderer, change=lambda f: edit.set_environment(f, 0, {"screen.on": False})), time=2), plain)
	s = scene(renderer, change=lambda f: edit.set_environment(f, 0, {"times.day.screen.on": False}))
	assert np.array_equal(picture(s, time=2), plain)
	s.set_clock("night")
	picture(s, time=2)
	assert s.air["screen"] == 1


def test_fades_between_zones(renderer):
	def change(f):
		edit.add_environment(f, "中", {})
		edit.set_environment(f, 1, {"screen.on": False})
		f.grid["zone"][15][3] = 1
	s = scene(renderer, change=change)
	s.draw(0, now=0.0)
	s.move((3, 15))
	s.draw(0, now=1.0)
	s.draw(0, now=1.25)
	assert s.air["screen"] == pytest.approx(.5) and s.playing
	s.draw(0, now=1.6)
	assert s.air["screen"] == 0


def test_missing_file_is_reported(renderer):
	s = scene(renderer, change=lambda f: f.screen.update(texture=["forest/none"]))
	picture(s)
	picture(s)
	assert [w["code"] for w in s.library.warnings] == ["screen_unreadable"]


def test_samples():
	"""見本で、3 種類の動きを見られる。"""
	p = Project(SAMPLE)
	assert {n: p.load(p.resolve(n)).screen["motion"] for n in ("森", "地上", "地下2階")} == {"森": "leaf", "地上": "snow", "地下2階": "spore"}
	assert len(p.parts.overlays) == 8 and all(p.parts.textures[n]["name"] and p.parts.textures[n]["memo"] for n in p.parts.overlays)
