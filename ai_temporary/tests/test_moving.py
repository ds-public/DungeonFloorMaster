"""プレビューでの注目と、置物のドラッグ。"""

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import air
from test_editing import PARTS, SLOTS, do

from dungeon_floor_master.files.project import Project
from dungeon_floor_master.floor import cells, model, rules
from dungeon_floor_master.gui import moving
from dungeon_floor_master.layout.arrange import EYE_HEIGHT, NUMBERS, PROP, Layout, aim, place, placed, viewpoint

ROOT = Path(__file__).resolve().parents[2]
BARREL = 2


def make_floor():
	floor = model.Floor("a", 8, 6)
	floor.slots = {k: [s and dict(s) for s in v] for k, v in SLOTS.items()}
	do(floor, "cell", rect=[0, 0, 8, 6], use=True)
	return floor


@pytest.fixture
def made(ok):
	"""6×6 の部屋。"""
	ok("floor", "new", "f", "--set", "test_set", "--size", "7,6")
	for args in (("wall", 1, "test_set/wall"), ("floor", 1, "test_set/floor"), ("ceiling", 1, "test_set/ceiling"), ("prop", 0, "test_set/barrel")):
		ok("slot", "set", "f", *args)
	ok("cell", "f", "--rect", "0,0,6,6", "--use", "on")
	ok("ground", "f", "--rect", "0,0,6,6", "--slot", 1)
	ok("ceiling", "f", "--rect", "0,0,6,6", "--slot", 1)
	ok("wall", "f", "--around", "0,0,6,6", "--slot", 1)
	ok("work", "end")
	return "f"


@pytest.fixture
def view(ok, made, root):
	project = Project(root)
	floor = project.load(project.resolve(made))
	return lambda: rules.View(floor, project.parts)


def looks_at(x, y, heading, pitch, point):
	eye, look, *_ = viewpoint(x, y, heading, pitch)
	way = np.subtract(point, eye)
	return float(way @ look / np.linalg.norm(way) / np.linalg.norm(look))


@pytest.mark.parametrize("now", [0, 90, 200])
@pytest.mark.parametrize("off", [(2.5, 2.5, 0), (0, 2.5, -2.5), (-10, 0, 5), (2, 1, 2)])
def test_aim(now, off):
	"""視線が、注目する点をちょうど通る。"""
	px, pz = place(3, 4)
	point = (px + off[0], off[1], pz + off[2])
	heading, pitch = aim(3, 4, now, point)
	assert looks_at(3, 4, heading, pitch, point) == pytest.approx(1, abs=1e-6)


@pytest.mark.parametrize("now", [0, 37, 270])
@pytest.mark.parametrize("high", [0, 5, 500])
def test_aim_straight(now, high):
	"""真上と真下では、今の向きを保つ。"""
	px, pz = place(3, 4)
	heading, pitch = aim(3, 4, now, (px, high, pz))
	assert heading == now and (pitch > 0) == (high > EYE_HEIGHT) and abs(pitch) <= 85


def test_aim_near():
	"""すぐ近くの点では、今の向きから大きく振り返らない。"""
	px, pz = place(3, 4)
	for now in range(0, 360, 15):
		point = (px + .4, 0, pz)
		heading, pitch = aim(3, 4, now, point)
		assert abs((heading - now + 180) % 360 - 180) <= 90
		assert looks_at(3, 4, heading, pitch, point) == pytest.approx(1, abs=1e-6)


def add(view, **values):
	v = view()
	made = cells.prop_add(v.floor, v.parts, **values)
	return len(v.floor.props) - 1, made


def test_middle(view):
	"""天井は、原点のある床の高さではなく、見えている高さを答える。"""
	v = view()
	at = next((x, y) for y in range(v.floor.height) for x in range(v.floor.width) if v.floor.grid["floor"][y][x] and v.floor.grid["ceiling"][y][x])
	layout = Layout(v)
	assert layout.middle((*at, NUMBERS["ceiling"]))[1] > 4 and abs(layout.middle((*at, NUMBERS["floor"]))[1]) < .5
	assert layout.middle((99, 99, NUMBERS["floor"])) is None


def test_slide_on_floor(view):
	"""高さは変えず、刻みに揃え、隣のグリッドへも移す。使わないグリッドには置けない。"""
	i, _ = add(view, at=[1, 1], slot=0, anchor="floor", offset=[.5, .3, 0])
	values, new, real = moving.slide(view(), i, (.52, 3, -.26))
	assert values == {"offset": [1.0, .3, -.25]} and real == pytest.approx([.5, 0, -.25])
	assert moving.slide(view(), i, (.52, 0, 0), moving.FINE)[0] == {"offset": [1.02, .3, 0]}
	v = view()
	values, new, real = moving.slide(v, i, (5, 0, 0))
	assert values == {"offset": [.5, .3, 0], "to": [2, 1]} and real[0] == pytest.approx(5) and new["at"] == [2, 1]
	assert moving.slide(v, i, (-500, 0, 0)) is None


@pytest.mark.parametrize("anchor, along, fixed", [("north", 0, 2), ("south", 0, 2), ("east", 2, 0), ("west", 2, 0)])
def test_slide_on_wall(view, anchor, along, fixed):
	"""壁に垂直な向きには動かさず、壁の幅と高さの中に収める。"""
	i, up = add(view, at=[1, 1], slot=0, anchor=anchor)
	keep = up["prop"]["offset"][fixed]
	offset = moving.slide(view(), i, (.3, .2, .3))[0]["offset"]
	assert (offset[along], offset[1], offset[fixed]) == (.3, .2, keep)
	offset = moving.slide(view(), i, (99, -99, 99))[0]["offset"]
	assert (offset[along], offset[1], offset[fixed]) == (2.5, -2.5, keep)


@pytest.mark.parametrize("rotation", [0, 90, 30])
@pytest.mark.parametrize("anchor, moved", [("floor", (.4, 9, .2)), ("north", (.4, .2, 9)), ("east", (9, .2, -.4))])
def test_slide_child(view, rotation, anchor, moved):
	"""子は、いちばん上の親が付いている面に沿って動く。保存した値は、見せた位置と同じになる。"""
	_, up = add(view, at=[1, 1], slot=0, anchor=anchor, rotation=rotation)
	i, _ = add(view, parent=up["prop"]["id"], slot=0, offset=[.1, .5, .2])
	v = view()
	before = v.flat[i]["offset"]
	values, new, real = moving.slide(v, i, moved)
	assert set(values) == {"offset"} and real[moving.normal(anchor)] == 0
	cells.prop_set(v.floor, v.parts, id=v.floor.props[i]["id"], **values)
	after = view().flat[i]["offset"]
	assert after == pytest.approx(new["offset"], abs=.011) and after == pytest.approx([a + b for a, b in zip(before, real)], abs=.011)


class Ray:
	def __init__(self, heading, pitch, x, y):
		self.eye, self.look, _, self.right = (np.array(v, float) for v in viewpoint(0, 0, heading, pitch))
		up = np.cross(self.right, self.look)
		way = self.look + self.right * x + up * y
		self.way = way / np.linalg.norm(way)


def test_follow():
	"""つかんだ点が、マウスの下に付いてくる。動かない軸には動かさない。"""
	start, now = Ray(20, -30, .1, 0), Ray(20, -30, .3, .1)
	grab = start.eye + start.way * 3
	for axis in (0, 1, 2):
		moved = moving.follow(start, now, grab, axis)
		assert moved[axis] == 0
		way = grab + moved - now.eye
		assert way @ now.way / np.linalg.norm(way) == pytest.approx(1)


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_along(axis):
	"""矢印の上の点が、マウスに付いてくる。ほかの軸へは動かない。"""
	origin, way = np.array([.5, 1, -4.0]), np.eye(3)[axis]
	eye = Ray(20, -15, 0, 0)
	def toward(point):
		out = Ray(20, -15, 0, 0)
		out.way = (point - eye.eye) / np.linalg.norm(point - eye.eye)
		return out
	for far in (-.7, .3, 1.2):
		assert moving.along(toward(origin + way * .5), toward(origin + way * (.5 + far)), origin, axis) == pytest.approx(way * far, abs=1e-6)


def test_along_end_on():
	"""軸を正面から見ているときは、上へ動かすほど奥へ動かす。"""
	start, now = Ray(0, 0, 0, 0), Ray(0, 0, 0, .1)
	moved = moving.along(start, now, start.eye + start.look * 5, 2)
	assert moved[2] < 0 and tuple(moved[:2]) == (0, 0) and np.linalg.norm(moved) < 1.5


@pytest.mark.parametrize("anchor", ["floor", "north", "east"])
def test_slide_on_axis(view, anchor):
	"""矢印では、面から離れる向きにも、その軸だけに動かす。"""
	i, _ = add(view, at=[1, 1], slot=0, anchor=anchor)
	v = view()
	base = v.flat[i]["offset"]
	for axis in range(3):
		values, _, real = moving.slide(v, i, (.3, .3, .3), axis=axis)
		assert real == pytest.approx([.3 if k == axis else 0 for k in range(3)], abs=.051)
		assert [k for k in range(3) if values["offset"][k] != base[k]] == [axis]


@pytest.mark.parametrize("heading, pitch, axis", [(0, 0, 1), (0, 0, 0), (90, 0, 2), (180, 5, 1)])
def test_follow_grazing(heading, pitch, axis):
	"""面とほぼ平行に見ているときも、遠くへ飛ばさない。右へ動かすと、奥か手前へ動く。"""
	start = Ray(heading, pitch, .05, 0)
	grab = start.eye + start.way * 4
	for x, y in ((.1, .02), (.0, -.02), (.05, .05)):
		moved = moving.follow(start, Ray(heading, pitch, x, y), grab, axis)
		assert moved[axis] == 0 and np.linalg.norm(moved) < 1.5


#-----------------------------------------------------------
# 回転と拡縮

@pytest.mark.parametrize("anchor, axis", [("floor", None), ("ceiling", None), ("north", "x"), ("north", "y"), ("east", "z"), ("west", "x"), ("south", "z")])
def test_ring(anchor, axis):
	"""輪の目印は、置いた行列の向きと合い、輪をなぞった分だけ回る。"""
	floor = make_floor()
	do(floor, "prop add", at=[2, 2], slot=BARREL, anchor=anchor, **({"axis": axis} if axis else {}))
	do(floor, "prop set", at=[2, 2], rotation=30)
	view = rules.View(floor, PARTS)
	ring = moving.ring(view, 0)
	assert ring.letter == (axis or "y") and ring.angle == 30
	pose, there = ring.pose(), placed(view, view.flat[0])[:3, :3]
	assert np.allclose(pose[:, 0], there[:, 2 if ring.letter == "y" else 1], atol=1e-3)
	assert np.linalg.det(pose) == pytest.approx(1, abs=1e-6)
	# 輪の正面から見て、目印から 50 度先までなぞる
	origin = np.zeros(3)
	side = np.cross(ring.way, ring.start)
	def look(angle):
		at, eye = ring.pose(angle)[:, 0] * .8, ring.way * 3
		return SimpleNamespace(eye=eye, way=(at - eye) / np.linalg.norm(at - eye), look=-ring.way, right=side)
	assert moving.faces(ring, look(30)) and moving.twist(ring, look(30), look(80), origin) == pytest.approx(50)
	assert moving.twist(ring, look(170), look(200), origin) == pytest.approx(30)


def test_sway():
	"""手前の側がマウスに付いてくる。壁を正面から見た Z では、右へ動かすと右に回る。"""
	floor = make_floor()
	do(floor, "prop add", at=[2, 2], slot=BARREL, anchor="north", axis="z")
	do(floor, "prop add", at=[2, 2], slot=BARREL, anchor="north", axis="x")
	do(floor, "prop add", at=[2, 2], slot=BARREL)
	view = rules.View(floor, PARTS)
	ahead = SimpleNamespace(way=np.array((0, 0, -1.0)), look=np.array((0, 0, -1.0)), right=np.array((1.0, 0, 0)))
	z, x, y = (moving.ring(view, i) for i in range(3))
	assert moving.sway(z, ahead, 60, 0) == 30 and moving.sway(z, ahead, 0, 60) == 0
	# 上側が手前へ倒れるとき、手前の側は下へ動く
	assert moving.sway(x, ahead, 0, 60) == pytest.approx(30) and moving.sway(x, ahead, 60, 0) == 30
	# 上から見て右回りのとき、手前の側は左へ動く
	assert moving.sway(y, ahead, -60, 0) == pytest.approx(30) and not moving.faces(y, ahead)
	assert [moving.turned(v) for v in (7, 8, -8, 359)] == [0, 15, 345, 0] and moving.turned(-1.2, True) == 359
	assert [moving.sized(v) for v in (-1, .04, 1.26, 9)] == [.1, .1, 1.3, 3]


def test_posed():
	"""親を回すか大きさを変えると、子も付いてくる。結果は、編集した後の配置と同じになる。"""
	floor = make_floor()
	up = do(floor, "prop add", at=[2, 2], slot=BARREL, anchor="east", axis="x")["id"]
	do(floor, "prop add", at=[3, 2], slot=BARREL)
	do(floor, "prop add", parent=up, slot=BARREL, offset=[.3, .2, .1], rotation=40)
	view, before = rules.View(floor, PARTS), copy.deepcopy(floor.props)
	for values in ({"rotation": 60}, {"scale": 2}):
		found = moving.posed(view, 0, values)
		assert set(found) == {0, 2} and floor.props == before
		new = floor.copy()
		do(new, "prop set", id=up, **values)
		after = rules.View(new, PARTS)
		for i, (flat, matrix) in found.items():
			assert flat == after.flat[i] and np.allclose(matrix, placed(after, after.flat[i]))


SCREEN = """
import json, sys
import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from dungeon_floor_master.gui import preview, window as windows
from dungeon_floor_master.gui.session import Session
preview.surface()
app = QApplication([])
session = Session(sys.argv[1])
window = windows.MainWindow(session)
window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
window.show()
window._choose = lambda *a: 1
QTest.qWait(500)
view = window.preview
if view.renderer is None:
	print(json.dumps(None)); sys.exit()
view.instant = True
def send(kind, at, button, buttons):
	p = QPointF(at)
	app.sendEvent(view, QMouseEvent(kind, p, QPointF(view.mapToGlobal(at)), button, buttons, Qt.KeyboardModifier.NoModifier))
L, N = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
def spot(q):
	pos, h, v = view._where()
	cam, *_ = view.scene._camera(h, v, pos, view.part())
	x, y, _, w = cam.matrix(view.scene.renderer.size[0] / view.scene.renderer.size[1]) @ [*q, 1]
	return QPoint(round((x / w + 1) / 2 * view.width()), round((1 - y / w) / 2 * view.height()))
meters = window.meters.text()
session.edit(("prop add", {"at": [3, 3], "slot": 0, "anchor": "floor"}))
session.select([3, 3, 1, 1], None, 0)
window.board.aimed.emit()
QTest.qWait(100)
out = {"meters": meters, "look": [view.look, session.pitch]}
a = spot(view.scene.layout.middle(view._spot()))
send(QEvent.Type.MouseMove, a + QPoint(12, 0), N, N)
out["hover"] = view.cursor().shape().name
def pull(to, stop=None):
	send(QEvent.Type.MouseButtonPress, a, L, L)
	send(QEvent.Type.MouseMove, to, N, L)
	QTest.qWait(50)
	found = [view.cursor().shape().name, bool(view.slid), session.floor.props[0]["offset"]]
	if stop:
		stop()
	send(QEvent.Type.MouseButtonRelease, to, L, N)
	QTest.qWait(50)
	return found
look = view.look
b = a + QPoint(50, 12)
out["escape"] = pull(b, lambda: QTest.keyClick(view, Qt.Key.Key_Escape)) + [session.floor.props[0]["offset"], session.prop]
out["drag"] = pull(b) + [session.floor.props[0]["offset"], session.prop, view.look == look]
session.undo()
out["undo"] = session.floor.props[0]["offset"]
session.select([3, 3, 1, 1], None, 0)
# 矢印が画面で重ならないよう、斜めから見る
session.walker.cell = [2, 2]
view.scene.move([2, 2])
view.aim()
QTest.qWait(50)
a = spot(view.scene.layout.middle(view._spot()))
o = view.scene.loose(view._ray(QPointF(a)).eye).matrix[:3, 3]
out["axes"] = []
for way in ((1, 0, 0), (0, 1, 0), (0, 0, -1)):
	p = spot(o + np.array(way) * .8)
	send(QEvent.Type.MouseButtonPress, p, L, L)
	send(QEvent.Type.MouseButtonRelease, p, L, N)
	out["axes"].append(view.axis)
def tug(way, stop=None):
	p = spot(view.scene.loose(view._ray(QPointF(a)).eye).matrix[:3, 3] + np.array(way) * .8)
	send(QEvent.Type.MouseButtonPress, p, L, L)
	q = spot(view.scene.loose(view._ray(QPointF(a)).eye).matrix[:3, 3] + np.array(way) * 1.3)
	send(QEvent.Type.MouseMove, q, N, L)
	QTest.qWait(50)
	if stop:
		stop()
	send(QEvent.Type.MouseButtonRelease, q, L, N)
	QTest.qWait(50)
	found = [session.floor.props[0]["offset"], view.axis]
	session.undo() if not stop else None
	session.select([3, 3, 1, 1], None, 0)
	QTest.qWait(50)
	return found
out["tugs"] = [tug(w) for w in ((1, 0, 0), (0, 1, 0), (0, 0, -1))]
out["tug_escape"] = tug((1, 0, 0), lambda: QTest.keyClick(view, Qt.Key.Key_Escape))[0]
p = spot(o + np.array((0, 1, 0)) * .8)
send(QEvent.Type.MouseButtonPress, p, L, L)
send(QEvent.Type.MouseButtonRelease, p, L, N)
QTest.keyClick(view, Qt.Key.Key_Escape)
out["escaped"] = [view.axis, session.prop]
session.select([3, 3, 1, 1], "floor")
QTest.qWait(50)
out["fixed"] = view.scene.loose(o) is None
def tool(p, q, stop=None):
	send(QEvent.Type.MouseButtonPress, p, L, L)
	send(QEvent.Type.MouseMove, q, N, L)
	QTest.qWait(50)
	shown = [view.value.isVisibleTo(view), view.value.text(), bool(view.scene.shifted)]
	if stop:
		stop()
	send(QEvent.Type.MouseButtonRelease, q, L, N)
	QTest.qWait(50)
	p = session.floor.props[0]
	return [*shown, p["rotation"], p["scale"], session.prop, view.value.isVisibleTo(view), bool(view.scene.shifted)]
session.select([3, 3, 1, 1], None, 0)
view.modes.modes["turn"].click()
QTest.qWait(50)
o, ring = view.scene.loose(o).matrix[:3, 3], view.ring
begin, end = spot(o + ring.start * .8), spot(o + ring.quarter * .8)
out["turn_escape"] = tool(begin, end, lambda: QTest.keyClick(view, Qt.Key.Key_Escape))
out["turn"] = tool(begin, end)
send(QEvent.Type.MouseButtonPress, end, L, L)
send(QEvent.Type.MouseButtonRelease, end, L, N)
out["kept"] = [session.prop, view.mode]
session.undo()
session.select([3, 3, 1, 1], None, 0)
view.modes.modes["size"].click()
QTest.qWait(50)
out["size"] = tool(spot(o + np.array((0, .94, 0))), spot(o + np.array((0, 1.44, 0))))
session.undo()
session.select([3, 3, 1, 1], None, 0)
view.set_mode("move")
near = view._ray(QPointF(view.width() / 2, view.height() / 2))
view.retreat(3)
QTest.qWait(50)
far = view._ray(QPointF(view.width() / 2, view.height() / 2))
view.pick(QPointF(spot(view.scene.layout.middle(view._spot()))))
out["back"] = [*np.round(near.eye - near.look * 3 - far.eye, 6).tolist(), session.prop]
view.retreat(0)
window.show_layout("float")
QTest.qWait(100)
session.select([3, 3, 1, 1], None, 0)
QTest.qWait(100)
out["float"] = [len(view.scene.chosen), view.scene.effects, view.names.items]
window.show_layout("both")
QTest.qWait(100)
out["float"] += [len(view.scene.chosen), view.scene.effects]
# 手前にほかの置物があっても、選んであるものをつかめる。動かさなければ、手前のものを選ぶ
session.select([3, 3, 1, 1], None, 0)
view.aim()
QTest.qWait(100)
eye, goal = view._ray(QPointF(a)).eye, view.scene.layout.middle(view._spot())
way = (goal - eye) * (1, 0, 1)
way = way / np.linalg.norm(way) * .4
session.edit(("prop add", {"at": [3, 3], "slot": 0, "anchor": "floor", "scale": 1.2, "offset": [round(float(-way[0]), 2), 0, round(float(way[2]), 2)]}))
session.select([3, 3, 1, 1], None, 0)
QTest.qWait(100)
ray = view._ray(QPointF(spot(view.scene.layout.middle(view._spot()))))
mine = view.scene.target_spot
out["behind"] = [view._hit(ray, view.scene.hit)[0] != mine, view._over(ray) is not None]
def press(kind, high):
	# 道具を選び、画面の中央で押す
	session.choose(kind, 1)
	session.walker.cell, session.walker.facing, view.look, session.pitch = (1, 1), "north", 0.0, high
	view.scene.move((1, 1), True)
	view.stop()
	QTest.qWait(50)
	p = QPointF(view.width() / 2, view.height() / 2).toPoint()
	send(QEvent.Type.MouseMove, p, N, N)
	shape = view.cursor().shape().name
	send(QEvent.Type.MouseButtonPress, p, L, L)
	send(QEvent.Type.MouseButtonRelease, p, L, N)
	QTest.qWait(50)
	return [shape, session.rect and session.place]
view.retreat(0)
out["press"] = [press("wall", 0), press("floor", -60), press("ceiling", 60)]
out["last"] = [session.floor.props[0]["rotation"], session.floor.props[0]["scale"]]
window.close()
print(json.dumps(out))
"""


def test_drag_on_screen(made, root):
	"""実際の画面で、つかむ、動かす、取り消す、元に戻す、軸を選ぶ。"""
	found = on_screen(SCREEN, root)
	assert found["meters"].endswith(" m")
	assert found["look"][1] < -20 and found["hover"] == "OpenHandCursor"
	assert found["escape"] == ["ClosedHandCursor", True, [0, 0, 0], [0, 0, 0], 0]
	shape, slid, during, after, prop, kept = found["drag"]
	assert (shape, slid, during, prop, kept) == ("ClosedHandCursor", True, [0, 0, 0], 0, True)
	assert after[1] == 0 and after != [0, 0, 0] and found["undo"] == [0, 0, 0]
	for i, (offset, axis) in enumerate(found["tugs"]):
		assert axis == i and .3 <= offset[i] <= .7 and [v for k, v in enumerate(offset) if k != i] == [0, 0], found["tugs"]
	assert found["tug_escape"] == [0, 0, 0]
	assert found["axes"] == [0, 1, 2] and found["escaped"] == [None, 0] and found["fixed"]
	assert found["turn_escape"] == [True, "Y　90°", True, 0, 1, 0, False, False]
	assert found["turn"] == [True, "Y　90°", True, 90, 1, 0, False, False] and found["kept"] == [0, "turn"]
	assert found["behind"] == [True, True]
	assert found["back"] == [0, 0, 0, 0]
	# 同じ種類の道具でも、押したときは選ぶだけにする
	assert found["press"] == [["ArrowCursor", "north"], ["ArrowCursor", "floor"], ["ArrowCursor", "ceiling"]]
	assert found["float"] == [0, False, [], 1, True]
	assert found["size"] == [True, "1.5 倍", True, 0, 1.5, 0, False, False] and found["last"] == [0, 1]


#-----------------------------------------------------------
# 一覧からの配置

TORCH, MOSS, SPARKS = 3, 4, 5


def found(view, x, y, name, kind=None):
	"""グリッドにあるもののうち、name の場所のもの。"""
	return next(i for i in Layout(view).cell(x, y) if i.owner == (x, y, NUMBERS[name]) and i.kind == (kind or i.kind))


def inside(x, y, east, high, north):
	"""グリッドの床の中心から見た点の、描画の座標。"""
	px, pz = place(x, y)
	return np.array([px + east, high, pz - north])


@pytest.mark.parametrize(("name", "at", "way"), [
	("floor", (1.234, .1, -2), None), ("ceiling", (-1, 4.7, 2.2), None),
	("north", (1, 3, 2.2), (0, 0, 1)), ("south", (1, 3, -2.2), (0, 0, -1)), ("east", (2.2, 1, .5), (-1, 0, 0)), ("west", (-2.2, 1, .5), (1, 0, 0)),
])
@pytest.mark.parametrize("slot", [BARREL, TORCH, MOSS, SPARKS])
def test_landing(name, at, way, slot):
	"""当たった点が原点になり、壁では正面（Z＋）が法線を向く。デカールだけは、面から 0.01 m 離れる。"""
	f = make_floor()
	do(f, "ground", rect=[0, 0, 8, 6], slot=1)
	do(f, "ceiling", rect=[0, 0, 8, 6], slot=1)
	do(f, "wall", around=[2, 2, 1, 1], slot=1)
	view = rules.View(f, PARTS)
	item, point = found(view, 2, 2, name), inside(2, 2, *at)
	values = moving.landing(view, item, point, slot)
	before = moving.planned(view, values, item)
	do(f, "prop add", **values)
	after = rules.View(f, PARTS)
	assert f.props[-1]["anchor"] == name and f.props[-1]["at"] == [2, 2]
	made = Layout(after).props[-1][0]
	assert np.allclose(made.matrix, before.matrix) and made.action == before.action and made.part == before.part
	gap = made.matrix[:3, 3] - point
	if slot == SPARKS and name == "ceiling":
		gap = gap + (0, 1, 0)		# 天井のエフェクトは、箱の上面の中央が原点になる
	if slot == MOSS:
		inward = {"floor": (0, 1, 0), "ceiling": (0, -1, 0)}.get(name) or (way[0], 0, way[2])
		assert np.abs(gap - np.multiply(inward, .01)).max() < .0051
	else:
		assert np.abs(gap).max() < .0051
		if way:
			assert np.allclose(made.matrix[:3, 2], way)


def test_landing_refused():
	"""柱、扉板、階段、穴、使わないグリッド、壁の上の段には置けない。"""
	f = make_floor()
	do(f, "ground", rect=[0, 0, 8, 6], slot=1)
	do(f, "ground", rect=[5, 5, 1, 1], slot=0)
	do(f, "ceiling", rect=[2, 2, 1, 1], slot=0)
	do(f, "wall", around=[2, 2, 1, 1], slot=1)
	do(f, "wall", faces=[[2, 2, "north"]], slot=2)
	do(f, "pillar", oneSide=[2, 2, "pillarNE"], slot=1)
	f.upper_wall = 1
	do(f, "prop add", at=[4, 4], slot=1)
	view = rules.View(f, PARTS)
	def tried(item, high=1.0):
		return moving.landing(view, item, inside(*item.cells[0], 0, high, 0), BARREL)
	cell = Layout(view).cell(2, 2)
	assert tried(next(i for i in cell if i.kind == "doorWall"))
	assert tried(next(i for i in cell if i.kind == "door")) is None
	assert tried(next(i for i in cell if i.kind == "pillar")) is None
	walls = [i for i in cell if i.kind == "wall" and i.owner[2] == NUMBERS["south"]]
	assert [tried(i) is None for i in walls] == [False, True, True, True] and tried(walls[0], 5.1) is None
	# 境界より奥へ張り出した葉などでは、当たった点のままにする
	assert moving.landing(view, walls[0], inside(2, 2, 2.6, 1, -3), BARREL)["offset"] == [2.5, -1.5, -.5]
	hole = [tried(i) for i in Layout(view).cell(5, 5) if i.owner[2] == NUMBERS["floor"]]
	assert hole and not any(hole)
	assert tried(Layout(view).props[-1][0]) is None
	floor = found(view, 1, 1, "floor")
	assert tried(floor)
	do(f, "cell", rect=[1, 1, 1, 1], use=False)
	assert moving.landing(rules.View(f, PARTS), floor, inside(1, 1, 0, 0, 0), BARREL) is None


def test_landing_on_loop():
	"""loop の続きに置くと、フロアの中のグリッドに置き、続きの位置に見せる。"""
	f = make_floor()
	f.loop["x"] = True
	do(f, "ground", rect=[0, 0, 8, 6], slot=1)
	view = rules.View(f, PARTS)
	item = next(i for i in Layout(view).cell(9, 3) if i.owner[2] == NUMBERS["floor"])
	point = inside(9, 3, 1, 0, 2)
	values = moving.landing(view, item, point, BARREL)
	assert values == {"at": [1, 3], "slot": BARREL, "anchor": "floor", "offset": [1, 0, 2]}
	assert np.allclose(moving.planned(view, values, item).matrix[:3, 3], point)


CARRIED = SCREEN.split("meters = ")[0] + """
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QDrag, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from dungeon_floor_master.gui import panels
from dungeon_floor_master.gui.session import CARRY
slots = window.slots.list
C, K = Qt.DropAction.CopyAction, Qt.KeyboardModifier.NoModifier
def shown():
	QTest.qWait(50)
	return bytes(view.grabFramebuffer().constBits())
def carry(cls, at, data, key=K):
	e = cls(QPointF(at) if cls is QDropEvent else at, C, data, L, key)
	app.sendEvent(view, e)
	return e.isAccepted()
def prop():
	return session.floor.props[-1] if session.floor.props else None
session.choose("wall", 1)
out = {"drag": [slots.dragEnabled()]}
session.command("slot", "set", "f", "floor", 2, "test_set/floor_b")
session.walker.cell = [2, 2]
session.moved.emit()
view.stop()
view.look, session.pitch = 0.0, 0.0
QTest.qWait(50)
points = {"wall": spot((10.7, 3, -27.2)), "floor": spot((10.7, 0, -14)), "ceiling": spot((10.7, 5, -14))}
def swap(kind, row, at):
	# 一覧の row 番目を、at のパーツの上で、動かしてから落とす
	session.choose(kind)
	data, count = slots.mimeData([slots.item(row)]), len(session.steps)
	session.select([4, 4, 1, 1], "floor", None, False)
	shown()
	chosen = view.scene.target_spot
	enter = carry(QDragEnterEvent, points[at], data)
	move = carry(QDragMoveEvent, points[at], data)
	shown()
	marked = [view.target is not None, view.scene.target_spot != chosen]
	app.sendEvent(view, QDragLeaveEvent())
	shown()
	marked += [view.target is None, view.scene.target_spot == chosen]
	carry(QDragEnterEvent, points[at], data)
	dropped = carry(QDropEvent, points[at], data)
	session.flush()
	return [enter, move, *marked, dropped, len(session.steps) - count, session.place]
out["swap"] = [swap("floor", 2, "floor"), swap("floor", 2, "wall"), swap("wall", 1, "floor"), swap("ceiling", 0, "ceiling"), swap("wall", 0, "wall"), sum(r.count(2) for r in session.floor.grid["floor"]), sum(r[:6].count(0) for r in session.floor.grid["ceiling"][:6]), list(session.walker.at)]
# 環境は、マウスの先によらず、プレイヤーのいるグリッドのものを差し替える。選んだパーツは、そのまま残す
session.choose("zone")
session.select([4, 4, 1, 1], "floor", None, False)
out["zone"], x, y = [[slots.item(i).text() for i in range(2)], slots.item(1).toolTip()], *session.walker.at
hit, view._hit = view._hit, None
session.flush()
for row, at in ((1, "floor"), (1, "wall"), (0, "ceiling")):
	data, count = slots.mimeData([slots.item(row)]), len(session.steps)
	moves = [carry(k, points[at], data) for k in (QDragEnterEvent, QDragMoveEvent)] + [carry(QDragMoveEvent, QPointF(1, 1), data)]
	moves += [view.target is None, carry(QDropEvent, points[at], data)]
	session.flush()
	out["zone"].append([all(moves), len(session.steps) - count, session.floor.grid["zone"][y][x], sum(map(sum, session.floor.grid["zone"])), session.place])
view._hit = hit
session.undo(), session.undo()
drags = []
class Drag(QDrag):
	def exec(self, *actions):
		drags.append(not self.dragCursor(C).isNull())
real, panels.QDrag = panels.QDrag, Drag
for kind in ("wall", "prop", "zone"):
	session.choose(kind)
	slots.setCurrentRow(0)
	slots.startDrag(C)
panels.QDrag = real
out["cursors"] = drags
for _ in range(3):
	session.undo()
session.choose("zone")
out["drag"].append(slots.dragEnabled())
session.choose("prop", 0)
out["drag"].append(slots.dragEnabled())
data = slots.mimeData([slots.item(0)])
session.walker.cell = [2, 2]
session.moved.emit()
view.aim()
QTest.qWait(100)
view.look, session.pitch = 0.0, 0.0
floor, wall, roof = spot((10.7, 0, -14)), spot((10.7, 3, -27.2)), spot((10.7, 5, -14))
# 負荷が高いと、始めの描画が落ち着くまで遅れるため、続けて同じ絵になるのを待つ
bare = shown()
for _ in range(20):
	last, bare = bare, shown()
	if last == bare:
		break
out["enter"] = carry(QDragEnterEvent, floor, data)
out["move"] = [carry(QDragMoveEvent, floor, data), prop(), shown() != bare, view.scene.planned is not None]
app.sendEvent(view, QDragLeaveEvent())
# 負荷が高いと描き直しが遅れるため、最大 1 秒待つ
out["leave"] = [view.scene.planned is None, any(shown() == bare for _ in range(20)), prop()]
def put(at):
	carry(QDragEnterEvent, at, data)
	carry(QDragMoveEvent, at, data)
	x, y = view.scene.planned.matrix[:3, 3], view._hit(view._ray(QPointF(at)), view.scene.land)[1]
	done = carry(QDropEvent, at, data)
	p = prop()
	made = view.scene.layout.props[-1][0].matrix
	return [done, p["anchor"], p["at"], p["rotation"], float(np.abs(made[:3, 3] - y).max()), float(np.abs(x - y).max()), session.prop, view.scene.planned is None, list(session.walker.at)]
out["put"] = [put(at) for at in (floor, wall, roof)]
out["again"] = put(floor)
out["undone"] = []
for _ in range(4):
	session.undo()
	out["undone"].append(len(session.floor.props))
other = QMimeData()
other.setData(CARRY, b"0 prop 0")
text = QMimeData()
text.setText("0")
out["refused"] = [carry(QDragEnterEvent, floor, d) for d in (other, text)]
session.choose("wall", 1)
out["refused"].append(carry(QDragEnterEvent, floor, data))
session.choose("prop", 0)
window.show_layout("float")
QTest.qWait(100)
out["refused"].append(carry(QDragEnterEvent, floor, data))
window.close()
print(json.dumps(out))
"""


def on_screen(code, root):
	"""実際の画面で code を動かした結果。"""
	env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
	env.update(PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8")
	run = subprocess.run([sys.executable, "-W", "ignore", "-c", code, str(root)], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
	assert run.returncode == 0, run.stderr
	found = json.loads(run.stdout.splitlines()[-1])
	if found is None:
		pytest.skip("画面側の OpenGL を使えない")
	return found


DOUBLE = SCREEN.split("look = view.look")[0].replace('session.select([3, 3, 1, 1], None, 0)', 'session.edit(("prop add", {"parent": 1, "slot": 0, "offset": [0, 1, 0], "scale": .5}))\nsession.select([3, 3, 1, 1], None, 0)', 1) + """
C, K = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.NoModifier
def mouse(kind, at, button, buttons, key):
	app.sendEvent(view, QMouseEvent(kind, QPointF(at), QPointF(view.mapToGlobal(at)), button, buttons, key))
	QTest.qWait(30)
def state():
	return [view.twin, view.scene.doubled, view.value.isVisibleTo(view), view.value.text() if view.value.isVisibleTo(view) else "", view.cursor().shape().name]
def drag(p, q, moving, end, during=None):
	mouse(QEvent.Type.MouseButtonPress, p, L, L, moving)
	mouse(QEvent.Type.MouseMove, q, N, L, moving)
	found = [state()]
	if during:
		during()
		found.append(state())
	mouse(QEvent.Type.MouseButtonRelease, q, L, N, end)
	chosen = view._chosen()
	return [*found, [(q["id"], q.get("parent"), q["scale"]) for q in session.floor.props], None if chosen is None else session.floor.props[chosen]["id"], state()]
def again():
	while len(session.floor.props) > 2 or session.floor.props[0]["offset"] != [0, 0, 0]:
		session.undo()
	session.select([3, 3, 1, 1], None, 0)
	QTest.qWait(50)
b = a + QPoint(50, 12)
view.grabFramebuffer()
out = {"copy": drag(a, b, C, C)}
out["same"] = session.floor.props[0]["offset"] == [0, 0, 0] and session.floor.props[2]["offset"] != [0, 0, 0]
session.undo()
out["undo"] = len(session.floor.props)
again()
# 途中で押す、離す。離したときの状態に従う
out["press"] = drag(a, b, K, C, lambda: QTest.keyPress(view, Qt.Key.Key_Control, C))
again()
out["release"] = drag(a, b, C, K, lambda: QTest.keyRelease(view, Qt.Key.Key_Control))
again()
out["escape"] = drag(a, b, C, C, lambda: QTest.keyClick(view, Qt.Key.Key_Escape))[2:4]
again()
# 動かさなければ、複製しない
out["click"] = drag(a, a, C, C)[1]
again()
# 上下の矢印
o = view.scene.loose(view._ray(QPointF(a)).eye).matrix[:3, 3]
out["arrow"] = drag(spot(o + np.array((0, .9, 0))), spot(o + np.array((0, 1.4, 0))), C, C)
out["high"] = [q["offset"] for q in session.floor.props if "at" in q]
again()
# 回転では、複製しない
view.set_mode("turn")
out["turn"] = drag(a, b, C, C)[1]
view.set_mode("move")
again()
# 残り 1 個の所へ、2 個は複製できない
session.edit(*[("prop add", {"at": [3, 3], "slot": 0, "offset": [-2, 0, 2], "scale": .1})] * (session.project.crowd - 3))
session.select([3, 3, 1, 1], None, 0)
QTest.qWait(50)
told = []
session.failed.connect(told.append)
from PySide6.QtWidgets import QMessageBox
QMessageBox.exec = lambda self: 0
QMessageBox.warning = QMessageBox.information = staticmethod(lambda *a, **k: 0)
found = drag(a, b, C, C)
out["full"] = [found[0], len(found[1]), session.floor.props[0]["offset"], told]
window.close()
print(json.dumps(out))
"""


def test_copy_on_screen(made, root):
	"""Ctrl を押しながら動かすと、元の置物を残し、子も合わせて複製する。"""
	found = on_screen(DOUBLE, root)
	old, new = [[1, None, 1], [2, 1, .5]], [[1, None, 1], [2, 1, .5], [3, None, 1], [4, 3, .5]]
	twin, plain = [True, True, True, "複製", "DragCopyCursor"], [False, False, False, "", "ClosedHandCursor"]
	assert found["copy"][:3] == [twin, new, 3] and found["copy"][3][:4] == plain[:4] and found["same"] and found["undo"] == 2
	assert found["press"][:4] == [plain, twin, new, 3]
	assert found["release"][:4] == [twin, plain, old, 1]
	assert found["escape"] == [old, 1] and found["click"] == old and found["turn"] == old
	assert found["arrow"][:3] == [twin, new, 3]
	low, high = found["high"]
	assert low == [0, 0, 0] and high[1] > .2 and high[::2] == [0, 0]
	state, count, offset, told = found["full"]
	assert state[:3] == [True] * 3 and "複製できない" in state[3] and state[4] == "ForbiddenCursor"
	assert count == 15 and offset == [0, 0, 0] and len(told) == 1 and "2 個を複製すると" in told[0]


def test_carry_on_screen(made, root):
	"""一覧からプレビューへドラッグして、床、壁、天井に置く。"""
	air(root.parent / "sets/output/test_set", "altar", "name=赤い部屋", "memo=赤く照らす")
	found = on_screen(CARRIED, root)
	assert found["drag"] == [True] * 3 and found["enter"]
	# 同じ種類のパーツの上でだけ、線で囲んで差し替える。プレイヤーは移さず、選択は解除する
	done, other = [True, True, True, True, True, True, True, 1, None], [True, False, False, False, True, True, False, 0, "floor"]
	assert found["swap"] == [done, other, other, done, done, 1, 1, [2, 2]] and found["cursors"] == [True, False, True]
	assert found["zone"] == [["0　基本", "1　赤い部屋"], "ID: altar\n赤く照らす", [True, 1, 1, 1, "floor"], [True, 0, 1, 1, "floor"], [True, 1, 0, 0, "floor"]]
	assert found["move"] == [True, None, True, True] and found["leave"] == [True, True, None]
	for (done, anchor, at, turn, gap, planned, prop, clear, player), wanted in zip([*found["put"], found["again"]], [("floor", [2, 3], 0), ("north", [2, 5], 180), ("ceiling", [2, 3], 0), ("floor", [2, 3], 0)]):
		assert done and clear and (anchor, at, turn) == wanted and gap < .0051 and planned < .0051 and player == [2, 2]
	assert [p[6] for p in found["put"]] == [0, 0, 1] and found["again"][6] == 2 and found["undone"] == [3, 2, 1, 0]
	assert found["refused"] == [False] * 4


JOINED = CARRIED.split('session.choose("wall", 1)')[0] + """
out = {}
session.choose("prop", 0)
data = slots.mimeData([slots.item(0)])
near, far = (10.7, 0, -14), (12.6, 0, -40)
for at, offset in (([2, 3], [.7, 0, -1]), ([2, 5], [0, 0, 0])):
	session.edit(("prop add", {"at": at, "slot": 0, "offset": offset}))
# 奥の壁の向こうにある置物の印は出さない
session.edit(("wall", {"faces": [[2, 4, "north"]], "slot": 1}))
session.walker.cell = [2, 2]
session.moved.emit()
session.deselect()
view.look, session.pitch = 0.0, 0.0
shown()
barrel, top = spot((10.7, .4, -14)), spot((10.7, 1, -14))
carry(QDragEnterEvent, barrel, data)
out["points"] = [p is not None for p in view.dots.points]
p = view.dots.points[0]
out["place"] = [abs(p.x() - top.x()), abs(p.y() - top.y())]
image, rate = view.dots.grab().toImage(), view.devicePixelRatioF()
out["ring"] = max(image.pixelColor(round((p.x() + x) * rate), round(p.y() * rate)).lightness() for x in range(5, 10))
def put(at, key=K):
	carry(QDragEnterEvent, at, data)
	accepted = carry(QDragMoveEvent, at, data, key)
	ghost, chosen = view.scene.planned.matrix.tolist(), view.dots.chosen
	carry(QDropEvent, at, data, key)
	made = view.scene.layout.props[-1][0].matrix.tolist()
	p = prop()
	return [accepted, chosen, p.get("parent"), p.get("mount"), p.get("anchor"), bool(np.allclose(ghost, made)), view.dots.points, session.floor.props[view._chosen()]["id"] == p["id"]]
out["alt"] = put(barrel, Qt.KeyboardModifier.AltModifier)
session.undo()
out["body"] = put(barrel)
session.undo()
out["mark"] = put(top + QPoint(9, 5))
# 付けた置物にも、次の置物を付けられる
carry(QDragEnterEvent, barrel, data)
out["next"] = [(session.floor.props[j.index].get("parent"), j.name) for j in view.joints if j.seen]
app.sendEvent(view, QDragLeaveEvent())
out["left"] = [view.joints, view.dots.points, view.scene.planned is None]
window.close()
print(json.dumps(out))
"""


def test_joint_on_screen(made, root, parts):
	"""取り付け位置に印を出し、印の近くか、その置物の上に落とすと、子として付ける。Alt では奥の面に置く。"""
	value = json.loads((parts / "parts.json").read_text(encoding="utf-8"))
	next(p for p in value["parts"] if p["id"] == "barrel")["mounts"] = [{"id": "top", "position": [0, 1, 0]}]
	(parts / "parts.json").write_text(json.dumps(value), encoding="utf-8")
	found = on_screen(JOINED, root)
	assert found["points"] == [True, False] and max(found["place"]) <= 1 and found["ring"] > 200
	assert found["alt"] == [True, None, None, None, "floor", True, [], True]
	for name in ("body", "mark"):
		assert found[name] == [True, 0, 1, "top", None, True, [], True]
	assert found["next"] == [[1, "top"]] and found["left"] == [[], [], True]
