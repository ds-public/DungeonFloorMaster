"""画面の演出。粒の動き、描画、環境ごとの表示。"""

import copy
from pathlib import Path

import numpy as np
import pytest
from dungeon_kit.overlay import Overlay
from dungeon_kit.render import Renderer

from dungeon_floor_master.files.project import Project
from dungeon_floor_master.floor import environment
from dungeon_floor_master.preview.scene import Scene

SAMPLE = Path(__file__).resolve().parents[2] / "Samples/DungeonFloor"
MOTIONS = {
	"leaf": {"density": 30, "size": [0.025, 0.1], "speed": 1, "wind": 0.15, "color": "#FFFFFF", "glow": 0},
	"snow": {"density": 180, "size": [0.01, 0.055], "speed": 1, "wind": 0.1, "color": "#FFFFFF", "glow": 0},
	"spore": {"density": 50, "size": [0.03, 0.12], "speed": 1, "wind": 0.05, "color": "#FFFFFF", "glow": 1.2},
}


@pytest.fixture(scope="module")
def renderer():
	with_ = Renderer((320, 180))
	yield with_
	with_.close()


#-----------------------------------------------------------
# 粒の動き

ASPECT = 16 / 9


def value(motion, **more):
	return {**MOTIONS[motion], "motion": motion, "color": (1, 1, 1), **more}


def inside(rows):
	return rows[(np.abs(rows[:, 0]) < ASPECT) & (np.abs(rows[:, 1]) < 1)]


@pytest.mark.parametrize("motion", MOTIONS)
@pytest.mark.parametrize("aspect", [0.5, ASPECT, 3])
def test_count(motion, aspect):
	"""画面の形によらず、指定した数が見える。"""
	o, found = Overlay(), []
	for i in range(60):
		r = o.rows(value(motion, density=300, size=[.02, .12]), i * .7, aspect)
		found.append(((np.abs(r[:, 0]) < aspect) & (np.abs(r[:, 1]) < 1)).sum())
	assert np.mean(found) == pytest.approx(300, rel=.1)


@pytest.mark.parametrize("motion", MOTIONS)
@pytest.mark.parametrize("step", [.1, -.1, 0])
def test_spread(motion, step):
	"""歩き続けても、旋回し続けても、散らばりが偏らない。"""
	o, n = Overlay(), np.zeros((3, 3))
	for i in range(900):
		r = inside(o.rows(value(motion, density=300), i * .016, ASPECT, 0 if step else i * 2, 0, (0, i * step)))
		if i > 300:
			n += np.histogram2d(r[:, 1], r[:, 0], bins=3, range=[[-1, 1], [-ASPECT, ASPECT]], weights=r[:, 9])[0]
	assert .7 < n.min() / n.mean() and n.max() / n.mean() < 1.35


@pytest.mark.parametrize("motion", MOTIONS)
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
	"""change は、フロアと、番号の順の環境を変える。2 番目の環境として、演出のないものを加えておく。"""
	p = Project(SAMPLE)
	f = p.load(p.resolve(name))
	airs = p.parts.airs[f.part_set]
	airs.append({**copy.deepcopy(airs[0]), "id": "plain"})
	del airs[-1]["screen"]
	f.environments = [airs[0]["id"], "plain"]
	if change:
		change(f, airs)
	return Scene(p, f, renderer, cell, None, clock)


def picture(s, **options):
	return np.asarray(s.draw(0, 0, tuple(s.stage.center), **options).convert("RGB")).astype(int)


def hide(f, airs):
	del airs[0]["screen"]


def test_drawn_over_everything(renderer):
	plain = picture(scene(renderer, change=hide), time=2)
	s = scene(renderer)
	assert s.playing
	fallen = picture(s, time=2)
	assert 0 < (np.abs(fallen - plain).max(-1) > 20).mean() < .3
	assert not np.array_equal(fallen, picture(s, time=2.3))
	assert not s.library.warnings


def walk(s, *times):
	"""隣のグリッドへ移り、時刻ごとの (演出の動かし方, 濃さ) を返す。"""
	s.draw(0, now=0.0)
	s.move((3, 15))
	s.draw(0, now=1.0)
	out = []
	for t in times:
		s.draw(0, now=1.0 + t)
		out.append((s.air["fall"] and s.air["fall"]["motion"], round(s.air["screen"], 3)))
	return out


def test_fades_between_zones(renderer):
	def change(f, airs):
		f.grid["zone"][15][3] = 1
	s = scene(renderer, change=change)
	assert walk(s, .25) == [("leaf", .5)] and s.playing
	s.draw(0, now=1.6)
	assert s.air["screen"] == 0


def test_changes_between_zones(renderer):
	"""違う演出の環境へ移ると、前のものを消してから、次のものを出す。"""
	def change(f, airs):
		airs[-1]["screen"] = {"texture": ["forest/leaf_yellow"], "motion": "snow", **MOTIONS["snow"]}
		f.grid["zone"][15][3] = 1
	s = scene(renderer, change=change)
	assert walk(s, .125, .25, .375, .6) == [("leaf", .5), ("snow", 0), ("snow", .5), ("snow", 1)]


def test_missing_file_is_reported(renderer):
	s = scene(renderer, change=lambda f, airs: airs[0]["screen"].update(texture=["forest/none"]))
	picture(s)
	picture(s)
	assert [w["code"] for w in s.library.warnings] == ["screen_unreadable"]


def test_samples():
	"""見本で、3 種類の動きを見られる。"""
	p = Project(SAMPLE)
	assert {n: environment.values(p.load(p.resolve(n)), p.parts)[0]["screen"]["motion"] for n in ("森", "地上", "地下2階")} == {"森": "leaf", "地上": "snow", "地下2階": "spore"}
	assert all(e["name"] and e["memo"] for items in p.parts.airs.values() for e in items)
