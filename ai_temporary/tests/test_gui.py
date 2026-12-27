"""画面。表示せずに操作し、コマンドと同じファイルになることを確かめる。"""

import json
import os
import shutil
import subprocess
import sys
import time
import types
from datetime import datetime

import pytest
from conftest import ROOT, air, enter_set, put_set, set_file

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, QRectF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QFocusEvent, QKeyEvent, QMouseEvent, QTextCursor, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QLabel, QMessageBox, QScrollBar  # noqa: E402

from dungeon_floor_master.cli.main import build, execute  # noqa: E402
from dungeon_floor_master.files import project as projects, view as views, work  # noqa: E402
from dungeon_floor_master.floor import environment, model, operations  # noqa: E402
from dungeon_floor_master.errors import ToolError  # noqa: E402
from dungeon_floor_master import __version__  # noqa: E402
from dungeon_floor_master.gui import help as helps  # noqa: E402
from dungeon_floor_master.gui import dialogs, panels, placement, setting, theme, tips, window as windows  # noqa: E402
from dungeon_floor_master.gui.__main__ import chosen  # noqa: E402
from dungeon_floor_master.gui.session import CARRY, Session  # noqa: E402
from dungeon_floor_master.layout import arrange  # noqa: E402

LEFT, MIDDLE, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton


@pytest.fixture(scope="session")
def app():
	return QApplication.instance() or QApplication([])


@pytest.fixture(scope="session")
def template(tmp_path_factory):
	"""12×10 のフロアに、6×6 の部屋と全種類のスロット。1 度だけ作り、試験ごとに複製する。"""
	base = tmp_path_factory.mktemp("template")
	folder = base / "game"
	def ok(*args, at=folder):
		_, code, _, _, errors, _ = execute([str(a) for a in args], at)
		assert code == 0, errors
	ok("project", "new", folder, at=None)
	air(put_set(base / "sets"), "altar")
	enter_set(folder, base / "sets/output/test_set")
	ok("floor", "new", "f", "--set", "test_set", "--size", "12,10")
	for args in (("wall", 1, "test_set/wall"), ("wall", 2, "test_set/frame", "--door", "test_set/door"), ("wall", 3, "test_set/arch"), ("wall", 4, "test_set/wall_b"), ("floor", 1, "test_set/floor"), ("floor", 2, "test_set/floor_b"), ("ceiling", 1, "test_set/ceiling"), ("pillar", 1, "test_set/pillar"), ("prop", 0, "test_set/barrel"), ("prop", 1, "test_set/torch"), ("prop", 2, "test_set/stairs_up")):
		ok("slot", "set", "f", *args)
	ok("cell", "f", "--rect", "1,1,6,6", "--use", "on")
	ok("work", "end")
	return base


@pytest.fixture
def parts(tmp_path, template):
	shutil.copytree(template, tmp_path, dirs_exist_ok=True)
	return tmp_path / "sets/output/test_set"


@pytest.fixture
def root(tmp_path, parts):
	return tmp_path / "game"


@pytest.fixture
def made(root):
	return root


@pytest.fixture
def gui(made, app, monkeypatch):
	errors = []
	monkeypatch.setattr("sys.excepthook", lambda *a: errors.append(a))
	session = Session(made)
	window = windows.MainWindow(session)
	window.icons.usable = False
	window.failures = []
	# 未保存の変更があっても、確認を出さずに閉じる。確認の試験では差し替える
	window._choose = lambda *a: 1
	session.failed.connect(window.failures.append)
	window.resize(1500, 900)
	window.show()
	window.preview.instant = True
	QTest.qWait(20)
	window.board.fit()
	yield window
	window.close()
	window.deleteLater()
	QTest.qWait(5)
	assert errors == []


@pytest.fixture
def twin(made, tmp_path):
	"""同じ内容の、コマンドで変えるほうのプロジェクト。"""
	folder = tmp_path / "twin"
	shutil.copytree(made, folder)
	def run(*args):
		_, code, _, _, errors, _ = execute([str(a) for a in args], folder)
		assert code == 0, errors
	run.root = folder
	return run


def files(root):
	return {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "DungeonFloors").rglob("*") if p.is_file()}


def same(window, twin):
	assert window.session.save()
	assert window.failures == []
	a, b = files(window.session.root), files(twin.root)
	assert a.keys() == b.keys()
	for name in a:
		x, y = (v[name].decode("utf-8").splitlines() for v in (a, b))
		assert [(i, p, q) for i, (p, q) in enumerate(zip(x, y)) if p != q] == [] and len(x) == len(y), name


def at(board, u, v):
	return board.screen(u, v).toPoint()


NAMES = (*windows.MODES, *(n for n, *_ in windows.TOOLS if n != "space"))		# 道具の名前。「空間」は、中の 3 つに分ける


def push_tool(gui, name):
	"""道具のボタンを押す。"""
	if name in windows.MODES:
		gui.tools["space"].trigger()
		gui.board.modes.buttons[name].click()
	else:
		gui.tools[name].trigger()


def click(board, u, v):
	QTest.mouseClick(board, LEFT, pos=at(board, u, v))


def drag(board, *spots, wheel=0):
	QTest.mousePress(board, LEFT, pos=at(board, *spots[0]))
	for a, b in zip(spots, spots[1:]):
		for i in range(1, 9):
			QTest.mouseMove(board, at(board, *(p + (q - p) * i / 8 for p, q in zip(a, b))))
	if wheel:
		p = QPointF(at(board, *spots[-1]))
		board.wheelEvent(QWheelEvent(p, p, QPoint(), QPoint(0, 120 * wheel), LEFT, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
	QTest.mouseRelease(board, LEFT, pos=at(board, *spots[-1]))


#-----------------------------------------------------------
# 画面とコマンドで、同じファイルになる

def test_map_tools(gui, twin):
	s, b = gui.session, gui.board
	s.choose("cell")
	drag(b, (8.5, 2.5), (10.5, 4.5))
	twin("cell", "f", "--rect", "8,2,3,3", "--use", "on")
	same(gui, twin)
	s.choose("wall", 2)
	click(b, 3.5, 4.1)
	twin("wall", "f", "3,4,south", "--slot", 2)
	same(gui, twin)
	s.choose("wall", 1)
	drag(b, (2.5, 2.95), (5.5, 2.95))
	twin("wall", "f", "2,2,north", "3,2,north", "4,2,north", "5,2,north", "--slot", 1)
	same(gui, twin)
	gui.one.setChecked(True)
	s.choose("wall", 4)
	click(b, 4.9, 5.5)
	twin("wall", "f", "4,5,east", "--slot", 4, "--one-side")
	s.choose("pillar", 1)
	click(b, 3.1, 3.1)
	twin("pillar", "f", "--one-side", "3,3,SW", "--slot", 1)
	gui.one.setChecked(False)
	click(b, 5.05, 5.05)
	twin("pillar", "f", "5,5", "--slot", 1)
	same(gui, twin)
	s.choose("floor", 2)
	b.rotate()
	drag(b, (1.5, 1.5), (2.5, 1.5))
	twin("ground", "f", "--rect", "1,1,2,1", "--slot", 2, "--turn", 1)
	s.choose("ceiling", 0)
	click(b, 5.5, 1.5)
	twin("ceiling", "f", "--rect", "5,1,1,1", "--slot", 0)
	s.choose("zone", 1)
	drag(b, (1.5, 5.5), (3.5, 6.5))
	twin("zone", "f", "--rect", "1,5,3,2", "--set", 1)
	same(gui, twin)
	s.choose("stairs", 2)
	s.turn = 3
	click(b, 1.5, 3.5)
	twin("stairs", "add", "f", "1,3", "--slot", 2, "--direction", "west", "--no-walls")
	same(gui, twin)


def test_props_on_map(gui, twin):
	s, b = gui.session, gui.board
	s.choose("prop", 0)
	click(b, 2.5, 2.5)
	twin("prop", "add", "f", "2,2", "--slot", 0, "--offset", ",".join(map(str, s.floor.props[-1]["offset"])))
	same(gui, twin)
	assert abs(s.floor.props[0]["offset"][0]) <= .1 and s.prop == 0
	s.anchor = "wall"
	s.choose("prop", 1)
	click(b, 1.2, 4.5)
	twin("prop", "add", "f", "1,4", "--slot", 1, "--anchor", "west")
	same(gui, twin)
	drag(b, b.where(s.floor.props[0]), (4.5, 3.5), wheel=1)
	p = s.floor.props[0]
	assert p["at"] == [4, 3] and p["rotation"] == 15 and s.rect == [4, 3, 1, 1] and s.prop == 0
	twin("prop", "set", "f", "2,2", "--to", "4,3", "--offset", ",".join(map(str, p["offset"])), "--rotation", 15)
	same(gui, twin)
	# 壁の置物は、面に沿ってだけ動く
	old = dict(s.floor.props[1])
	drag(b, b.where(old), (3.5, 4.8))
	new = s.floor.props[1]
	assert new["at"] == [1, 4] and new["offset"][0] == old["offset"][0] and new["offset"][2] > 1
	QTest.keyClick(b, Qt.Key.Key_Delete)
	assert len(s.floor.props) == 1


def test_axis(gui, twin):
	"""回す軸は、右の欄とプレビューのボタンで選べる。壁の置物だけで使え、変えると始めの向きに戻る。"""
	s, b, p, v = gui.session, gui.board, gui.selection, gui.preview
	bar = v.modes
	s.choose("prop", 0)
	assert not bar.isVisibleTo(v)
	s.edit(("prop add", {"at": [2, 2], "slot": 0}), ("prop add", {"at": [1, 4], "slot": 1, "anchor": "west", "rotation": 30}))
	twin("prop", "add", "f", "2,2", "--slot", 0)
	twin("prop", "add", "f", "1,4", "--slot", 1, "--anchor", "west", "--rotation", 30)
	s.select([2, 2, 1, 1], None, 0)
	bar.modes["turn"].click()
	assert v.mode == "turn" and [w.isEnabled() for w in bar.axes.values()] == [False, True, False] and not p.axis.isEnabled()
	s.select([1, 4, 1, 1], None, 0)
	assert all(w.isEnabled() and w.isVisibleTo(v) for w in bar.axes.values()) and bar.axes["y"].isChecked() and p.axis.isEnabled() and p.axis.currentData() == "y"
	bar.axes["z"].click()
	assert s.floor.props[1]["axis"] == "z" and s.floor.props[1]["rotation"] == 0 and p.axis.currentData() == "z" and s.prop == 0
	twin("prop", "set", "f", "1,4", "--axis", "z")
	same(gui, twin)
	# T と、地図でのドラッグ中のホイールも、選んだ軸の角度に効く
	b.rotate()
	assert s.floor.props[1]["rotation"] == 90
	drag(b, b.where(s.floor.props[1]), (1.05, 4.7), wheel=1)
	new = s.floor.props[1]
	assert new["rotation"] == 105 and new["axis"] == "z" and new["offset"][2] > .5
	twin("prop", "set", "f", "1,4", "--rotation", 105, "--offset", ",".join(map(str, new["offset"])))
	same(gui, twin)
	choose(p.axis, "x")
	assert s.floor.props[1]["axis"] == "x" and s.floor.props[1]["rotation"] == 0 and bar.axes["x"].isChecked()
	choose(p.anchor, "floor")
	assert "axis" not in s.floor.props[1] and not p.axis.isEnabled() and bar.axes["y"].isChecked()
	s.deselect()
	assert not bar.isVisibleTo(v) and v.mode == "turn"
	assert gui.failures == []


@pytest.fixture
def family(gui, parts):
	"""取り付け位置を持つ松明と、炎を使えるようにする。"""
	value = json.loads((parts / "parts.json").read_text(encoding="utf-8"))
	next(p for p in value["parts"] if p["id"] == "torch")["mounts"] = [{"name": "fire", "position": [0, 1, .3]}, {"id": "side", "name": "台座の横", "memo": "右の側面", "position": [.2, 0, 0]}]
	value["parts"].append({**next(p for p in value["parts"] if p["id"] == "wall"), "id": "moss", "kind": "decal"})
	value["particles"] = [{"id": "fire", "description": "", "file": "Models/fire.particle.json", "bounds": {"min": [-1, -1, -1], "max": [1, 1, 1]}, "materials": [], "behaviors": [{"name": "burn"}, {"name": "low"}]}]
	(parts / "parts.json").write_text(json.dumps(value), encoding="utf-8")
	s = gui.session
	s.poll()
	s.edit(("slot set", {"kind": "prop", "number": 3, "part": "test_set/fire"}))
	return gui


def choose(box, value):
	box.setCurrentIndex(box.findData(value))
	box.activated.emit(box.currentIndex())


def pull(b, start, end, key, release, during=None, wheel=0):
	"""key を押しながら start から end へドラッグし、release の状態で離す。"""
	move = lambda pos: QApplication.sendEvent(b, QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(pos), QPointF(b.mapToGlobal(pos)), Qt.MouseButton.NoButton, LEFT, key))
	QTest.mousePress(b, LEFT, key, at(b, *start))
	for i in range(1, 5):
		move(at(b, *(p + (q - p) * i / 4 for p, q in zip(start, end))))
	if wheel:
		p = QPointF(at(b, *end))
		b.wheelEvent(QWheelEvent(p, p, QPoint(), QPoint(0, 120 * wheel), LEFT, key, Qt.ScrollPhase.NoScrollPhase, False))
	seen = [b.twin, b.hint.text() if b.hint.isVisibleTo(b) else "", b.cursor().shape()]
	if during:
		during()
		seen.append(b.twin)
	QTest.mouseRelease(b, LEFT, release, at(b, *end))
	assert not b.twin and not b.hint.isVisibleTo(b) and b.cursor().shape() == Qt.CursorShape.ArrowCursor
	return seen


def test_copy_on_map(family, twin, monkeypatch):
	"""道具「置物」で、Ctrl を押しながらドラッグすると、子も合わせて複製する。"""
	s, b = family.session, family.board
	monkeypatch.setattr(family, "warn", lambda *_: None)
	twin("slot", "set", "f", "prop", 3, "test_set/fire")
	ctrl, plain, shape = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.NoModifier, Qt.CursorShape
	s.edit(("prop add", {"at": [2, 2], "slot": 1}), ("prop add", {"parent": 1, "slot": 3, "mount": "fire"}))
	twin("prop", "add", "f", "2,2", "--slot", 1)
	twin("prop", "add", "f", "--parent", 1, "--slot", 3, "--mount", "fire")
	s.choose("prop")
	ids = lambda: [q["id"] for q in s.floor.props]
	chosen = lambda: s.props_at(*s.rect[:2])[s.prop]["id"]
	s.pick(1)
	assert pull(b, (2.5, 2.5), (4.5, 3.5), ctrl, ctrl) == [True, "複製", shape.DragCopyCursor]
	twin("prop", "copy", "f", "--id", 1, "--to", "4,3", "--offset", ",".join(map(str, s.floor.props[2]["offset"])))
	assert ids() == [1, 2, 3, 4] and chosen() == 3 and s.floor.props[0]["at"] == [2, 2]
	same(family, twin)
	s.undo()
	assert ids() == [1, 2]
	# 途中で押す、離す。離したときの状態に従う
	s.pick(1)
	assert pull(b, (2.5, 2.5), (4.5, 3.5), plain, ctrl, lambda: QTest.keyPress(b, Qt.Key.Key_Control, ctrl))[::3] == [False, True] and len(ids()) == 4
	s.undo()
	s.pick(1)
	assert pull(b, (2.5, 2.5), (4.5, 3.5), ctrl, plain, lambda: QTest.keyRelease(b, Qt.Key.Key_Control))[::3] == [True, False]
	assert ids() == [1, 2] and s.floor.props[0]["at"] == [4, 3]
	s.undo()
	# 動かさなければ複製しない。やめれば、何も変えない
	s.pick(1)
	assert pull(b, (2.5, 2.5), (2.5, 2.5), ctrl, ctrl)[0] is False and ids() == [1, 2]
	s.pick(1)
	pull(b, (2.5, 2.5), (4.5, 3.5), ctrl, ctrl, b.cancel)
	assert ids() == [1, 2] and s.floor.props[0]["at"] == [2, 2]
	# 回しながらの複製。元の向きは変えない
	s.pick(1)
	pull(b, (2.5, 2.5), (4.5, 3.5), ctrl, ctrl, wheel=1)
	assert s.floor.props[0]["rotation"] == 0 and s.floor.props[2]["rotation"] == 15
	s.undo()
	# 置く先に、残り 1 個分しかなければ、1 つも複製しない
	s.edit(*[("prop add", {"at": [4, 3], "slot": 0, "offset": [-2, 0, -2]})] * (s.project.crowd - 1))
	count = len(ids())
	s.pick(1)
	seen = pull(b, (2.5, 2.5), (4.5, 3.5), ctrl, ctrl)
	assert seen[0] and "複製できない" in seen[1] and seen[2] == shape.ForbiddenCursor
	assert len(ids()) == count and s.floor.props[0]["at"] == [2, 2] and "2 個を複製すると" in family.failures.pop()
	# 元のグリッドに空きが足りなくても、置く先に空きがあれば複製する
	s.undo()
	s.edit(*[("prop add", {"at": [2, 2], "slot": 0, "offset": [-2, 0, -2]})] * (s.project.crowd - 3))
	count = len(ids())
	s.pick(1)
	assert pull(b, (2.5, 2.5), (4.5, 3.5), ctrl, ctrl)[1] == "複製" and len(ids()) == count + 2
	QTest.qWait(10)


def test_effect_names(gui):
	"""エフェクトも、一覧に表示用の名前と説明を示す。"""
	s = gui.session
	s.command("project", "effect", "add", "mist", "--name=漂う霧", "--memo=ゲーム側で表示する")
	s.edit(("slot set", {"kind": "prop", "number": 5, "part": "effect/mist"}))
	item = panels.slot_item(s, gui.icons, "prop", 5)
	assert item.text() == "5　漂う霧" and item.toolTip() == "ID: mist\nゲーム側で表示する"
	box = dialogs.PartDialog(gui, s, "prop", 5, lambda *_: None)
	assert box.list.currentItem().text() == "effect/mist\n漂う霧\nゲーム側で表示する"
	gui.open_dialog(gui.setting)
	gui.tabs.setCurrentWidget(gui.effects)
	assert gui.effects.list.item(0).text() == "mist　漂う霧　1×1×1 m\nゲーム側で表示する"


def test_project_settings(gui, ok, monkeypatch, tmp_path):
	"""プロジェクト設定で、名前と説明、パーツセットの場所、エフェクトを変える。"""
	s, about, sets, effects = gui.session, gui.about, gui.sets, gui.effects
	assert not [a for a in gui.menuBar().actions()[0].menu().actions() if "エフェクト" in a.text()]
	gui.open_dialog(gui.setting)
	# 名前と説明は、直ちに保存し、未保存の変更にも履歴にも含めない
	assert about.isVisible() and about.name.text() == s.project.name and not about.apply.isEnabled() and about.most.text().startswith(str(s.project.crowd))
	about.name.setText(" ")
	assert not about.apply.isEnabled() and about.notice.text()
	about.name.setText("森の迷宮")
	about.memo.setPlainText("体験版")
	s.projectChanged.emit()
	assert about.name.text() == "森の迷宮" and about.apply.isEnabled() and not about.notice.text()
	steps = len(s.steps)
	about.apply.click()
	assert s.project.name == "森の迷宮" and "森の迷宮" in gui.windowTitle() and not about.apply.isEnabled() and not s.dirty and len(s.steps) == steps
	# パーツセット。使っている間は解除できない
	gui.tabs.setCurrentWidget(sets)
	assert [sets.list.item(i).text().split("\n")[0] for i in range(sets.list.count())] == ["test_set"] and not any(b.isEnabled() for b in sets.buttons.values())
	sets.list.setCurrentRow(0)
	sets.buttons["登録の解除"].click()
	assert sets.error.text() and sets.list.count() == 1 and sets.current()["name"] == "test_set"
	moved = put_set(tmp_path / "moved")
	monkeypatch.setattr(dialogs.FileDialog, "getOpenFileName", lambda *_: (str(set_file(moved)), ""))
	sets.buttons["場所の変更…"].click()
	assert not sets.error.text() and "moved" in sets.current()["path"] and s.dirty
	s.undo()
	assert "moved" not in sets.current()["path"]
	# エフェクト
	gui.tabs.setCurrentWidget(effects)
	assert effects.buttons["登録…"].isEnabled() and not effects.buttons["変更…"].isEnabled()
	answers = iter(("mist", "霧", "漂う", "1,2,1", "濃い霧", "", "2,2,2"))
	monkeypatch.setattr(setting, "ask", lambda *_: next(answers))
	effects.buttons["登録…"].click()
	assert effects.list.item(0).text() == "mist　霧　1×2×1 m\n漂う"
	effects.list.setCurrentRow(0)
	effects.buttons["変更…"].click()
	assert effects.list.item(0).text() == "mist　濃い霧　2×2×2 m" and effects.current()["id"] == "mist"
	effects.buttons["登録の解除"].click()
	assert effects.list.count() == 0 and not effects.buttons["変更…"].isEnabled()
	# AI の作業中は、変えられない
	s.save()
	ok("work", "begin", "作業")
	s.poll()
	assert s.locked and not effects.buttons["登録…"].isEnabled() and not about.name.isEnabled()
	assert tips.missing(gui.setting) == []


def test_attach(family):
	"""「子を付ける」は、左に置物の一覧があれば選んでいるものを付け、なければ、付けられるものの一覧を出す。"""
	s, p = family.session, family.selection
	s.edit(*(("slot set", {"kind": "prop", "number": n, "part": f"test_set/{part}"}) for n, part in ((3, "fire"), (4, "moss"))), ("slot swap", {"kind": "prop", "a": 0, "b": 2}), ("prop add", {"at": [2, 2], "slot": 1}))
	parents = lambda: [(q["slot"], q.get("parent"), q.get("mount")) for q in s.floor.props]
	s.choose("wall")
	s.pick(1)
	# ほかの道具では、番号が階段を指したままのことがある
	assert s.numbers["prop"] == 0 and p.attach.isEnabled() and p.attach.text() == "子を付ける…" and tips.message(p.attach) == tips.ATTACH_ASK
	p.attach.click()
	box = p.popup
	numbers = [box.item(i).data(panels.ROLE) for i in range(box.count())]
	assert box.isVisible() and 3 in numbers and not {0, 4} & set(numbers) and parents() == [(1, None, None)]
	QTest.keyClick(box, Qt.Key.Key_Escape)
	assert parents() == [(1, None, None)]
	p.attach.click()
	box = p.popup
	QTest.mouseClick(box.viewport(), Qt.MouseButton.LeftButton, pos=box.visualItemRect(box.item(numbers.index(3))).center())
	assert parents() == [(1, None, None), (3, 1, "fire")] and s.prop == 1 and s.tool == "wall"
	# 炎には子を付けられない
	assert not p.attach.isEnabled() and tips.NO_PARENT in tips.message(p.attach)
	s.choose("prop", 3)
	s.pick(1)
	assert p.attach.text() == "子を付ける" and f"「{panels.part_name(s, 'test_set/fire')}」" in tips.message(p.attach)
	p.popup = None
	p.attach.click()
	assert parents()[2] == (3, 1, "side") and p.popup is None
	# 一覧で、付けられないデカールを選んでいるときも、選んでもらう
	s.pick(1)
	s.choose(None, 4)
	assert p.attach.isEnabled() and p.attach.text() == "子を付ける…"
	p.attach.click()
	p.popup.close()
	assert len(s.floor.props) == 3 and family.failures == []


def test_remove_selects_parent(family):
	"""子を消すと、親を選ぶ。親のない置物を消すと、選択を外す。"""
	s, p, b = family.session, family.selection, family.board
	button = next(w for w in p.findChildren(windows.QPushButton) if w.text() == "取り除く")
	s.edit(("prop add", {"at": [2, 2], "slot": 0}), ("prop add", {"at": [2, 2], "slot": 1}))
	held = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier, "", True)
	for way in (button.click, lambda: QTest.keyClick(b, Qt.Key.Key_Delete), lambda: QTest.keyClick(family.preview, Qt.Key.Key_Delete)):
		child = s.edit(("prop add", {"parent": 2, "slot": 3}))[0]["id"]
		s.pick(child)
		way()
		assert [q["id"] for q in s.floor.props] == [1, 2] and s.props_at(2, 2)[s.prop]["id"] == 2 and s.part() == "prop"
		# 押し続けても、親までは消さない
		for view in (b, family.preview):
			view.keyPressEvent(held)
			assert len(s.floor.props) == 2
	# 置物でなくても、押し続けている間は消さない
	s.edit(("wall", {"faces": [[2, 2, "west"]], "slot": 1}))
	s.select([2, 2, 1, 1], "west")
	for view in (b, family.preview):
		view.keyPressEvent(held)
		assert s.part() == "fixed"
	s.pick(2)
	button.click()
	assert [q["id"] for q in s.floor.props] == [1] and s.part() is None and family.failures == []


@pytest.mark.parametrize("anchor", ["floor", "west", "ceiling"])
def test_remove_keeps_surface_unselected(family, anchor):
	"""床、壁、天井に付いた置物を消しても、付いていた面は選ばない。"""
	s, p = family.session, family.selection
	assert s.edit(("wall", {"faces": [[2, 2, "west"]], "slot": 1}), ("ceiling", {"rect": [2, 2, 1, 1], "slot": 1}))
	button = next(w for w in p.findChildren(windows.QPushButton) if w.text() == "取り除く")
	for way in (button.click, lambda: QTest.keyClick(family.board, Qt.Key.Key_Delete), lambda: QTest.keyClick(family.preview, Qt.Key.Key_Delete)):
		s.pick(s.edit(("prop add", {"at": [2, 2], "slot": 0, "anchor": anchor}))[0]["id"])
		way()
		assert s.floor.props == [] and (s.part(), s.place, s.prop) == (None, None, None)
	assert family.failures == []


def test_family_on_map(family, twin):
	"""親を動かすと子も付いてくる。重なっているときは、親を先に選び、もう 1 度押すと子を選ぶ。"""
	s, b, p = family.session, family.board, family.selection
	twin("slot", "set", "f", "prop", 3, "test_set/fire")
	s.edit(("prop add", {"at": [2, 2], "slot": 1}))
	s.choose("prop", 3)
	s.pick(1)
	p.attach.click()
	twin("prop", "add", "f", "2,2", "--slot", 1)
	twin("prop", "add", "f", "--parent", 1, "--mount", "fire", "--slot", 3)
	same(family, twin)
	assert s.prop == 1 and p.props.count() == 2 and p.mount.currentData() == "fire" and p.parent_box.currentData() == 1 and not p.attach.isEnabled()
	assert p.anchor.isHidden() and not p.mount.isHidden() and p.form.labelForField(p.offset[2]).text() == "前へ（m）"
	s.select([5, 5, 1, 1])
	before = s.view.flat[1]["offset"], s.view.flat[1]["at"]
	spot = b.where(s.view.flat[0])
	drag(b, spot, (4.5, 3.5))
	new = s.floor.props[0]
	twin("prop", "set", "f", "2,2", "--to", "4,3", "--offset", ",".join(map(str, new["offset"])))
	same(family, twin)
	assert s.prop == 0 and before == ([0, 1, .3], [2, 2]) and s.view.flat[1]["at"] == [4, 3]
	for expected in (1, 0, 1):
		click(b, *b.where(s.view.flat[0]))
		assert s.prop == expected
	# 子だけを動かし、向きを変える。親から見たずれに直す
	drag(b, b.where(s.view.flat[1]), (3.5, 3.5), wheel=1)
	child = s.floor.props[1]
	assert s.prop == 1 and child["rotation"] == 15 and child["offset"][1] == 0 and child["parent"] == 1 and abs(s.view.flat[1]["offset"][0] + 5) < .15
	twin("prop", "set", "f", "--id", 2, "--offset", ",".join(map(str, child["offset"])), "--rotation", 15)
	same(family, twin)
	QTest.keyClick(b, Qt.Key.Key_T)
	assert s.floor.props[1]["rotation"] == 105


def test_family_panel(family, twin):
	s, p, told = family.session, family.selection, []
	s.notice.connect(told.append)
	twin("slot", "set", "f", "prop", 3, "test_set/fire")
	for slot in (1, 3, 0):
		s.edit(("prop add", {"at": [2, 2], "slot": slot, "offset": [slot / 2, 0, 0]}))
		twin("prop", "add", "f", "2,2", "--slot", slot, "--offset", f"{slot / 2},0,0")
	same(family, twin)
	s.pick(2)
	assert [p.parent_box.itemData(i) for i in range(p.parent_box.count())] == [None, 1, 3] and not p.mount.isVisibleTo(p)
	choose(p.parent_box, 1)
	twin("prop", "set", "f", "--id", 2, "--parent", 1, "--keep")
	same(family, twin)
	assert s.floor.props[1]["offset"] == [1, 0, 0] and s.prop == 1
	# 表示用の名前がなければ、識別名を示す。fire は、識別名を name に持つ以前の形式
	assert [p.mount.itemText(i) for i in range(p.mount.count())] == ["親の原点", "fire", "台座の横"]
	choose(p.mount, "side")
	assert p.mount.currentText() == "台座の横" and s.floor.props[1]["mount"] == "side"
	assert tips.message(p.mount).endswith("\n台座の横: 右の側面")
	twin("prop", "set", "f", "--id", 2, "--mount", "side", "--offset", "0,0,0")
	choose(p.mount, None)
	twin("prop", "set", "f", "--id", 2, "--unset", "mount", "--offset", "0,0,0")
	choose(p.prop_animation, "low")
	twin("prop", "set", "f", "--id", 2, "--animation", "low")
	same(family, twin)
	choose(p.parent_box, None)
	twin("prop", "detach", "f", "--id", 2)
	same(family, twin)
	# 縮尺は 0.1 刻みに揃える
	p.size.setValue(.74)
	p.size.editingFinished.emit()
	twin("prop", "set", "f", "--id", 2, "--scale", .7)
	same(family, twin)
	choose(p.parent_box, 3)
	# 子孫は、親に選べない
	s.pick(3)
	assert [p.parent_box.itemData(i) for i in range(p.parent_box.count())] == [None, 1]
	# パーティクルには付けられず、階段は子にできない
	assert s.edit(("prop add", {"parent": 2, "slot": 0})) is None and s.edit(("prop add", {"parent": 1, "slot": 2})) is None
	family.failures.clear()
	s.choose("select")
	QTest.keyClick(family.board, Qt.Key.Key_Delete)
	assert len(s.floor.props) == 1 and "2 個" in told[-1]


def test_ghost(gui):
	"""これから変わる場所の印は、どの道具でも、マウスのそばの 1 グリッド以内に出る。"""
	s, b = gui.session, gui.board
	assert s.edit(("pillar", {"slot": 1, "corner": [4, 4]}), ("wall", {"faces": [[6, 6, "south"]], "slot": 1}))
	for one in (False, True):
		gui.one.setChecked(one)
		for tool in ("cell", "unused", "wall", "floor", "ceiling", "pillar", "prop", "stairs", "zone"):
			s.choose(tool)
			for u, v in ((4.05, 4.05), (3.95, 3.95), (6.45, 6.05), (5.3, 5.6)):
				b.mouse = QPointF(at(b, u, v))
				ghosts = b._ghost()
				assert len(ghosts) == 1, (tool, u, v)
				box = ghosts[0]
				assert 0 < box.width() <= b.scale * 1.4 and 0 < box.height() <= b.scale * 1.4, (tool, u, v)
				assert box.adjusted(*(b.scale * k for k in (-.6, -.6, .6, .6))).contains(b.mouse), (tool, u, v)
				if tool == "pillar":
					near = b.screen(round(u), round(v))
					assert abs(box.center().x() - near.x()) < .01 and abs(box.center().y() - near.y()) < .01


def test_prop_spot(gui):
	"""「置物」の道具では、置かれる位置に濃い青の円を出す。円の位置と、置いたものの位置は一致する。"""
	s, b = gui.session, gui.board
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 1}))
	for slot, anchor, u, v in ((0, "floor", 2.3, 2.2), (0, "ceiling", 4.7, 4.6), (1, "wall", 3.4, 3.9)):
		s.choose("prop", slot)
		s.anchor = anchor
		b.mouse = QPointF(at(b, u, v))
		spot = b._spot()
		if anchor != "wall":
			assert (b.screen(*spot) - b.mouse).manhattanLength() <= 2
		c, image = b.screen(*spot), b.grab().toImage()
		ratio = image.devicePixelRatio()
		assert image.pixelColor(round(c.x() * ratio), round(c.y() * ratio)).name() == "#0a2f9e"
		click(b, u, v)
		assert b.where(s.spots_at(*s.rect[:2])[s.prop]) == pytest.approx(spot)
		# 置いた後は、同じ所では、その置物を選ぶ
		b.mouse = b.screen(*spot)
		assert b._spot() is None
	b.mouse = QPointF(at(b, 5.5, 5.5))
	s.anchor = "floor"
	assert b._spot()
	s.numbers["prop"] = 2
	assert b._spot() is None
	s.choose("floor")
	assert b._spot() is None


def test_usual_on_map(gui, parts):
	"""地図では、始めは置き方に従い、置かれる位置を円で示す。面を選べば、これまでどおりその面に置く。"""
	s, b = gui.session, gui.board
	path = parts / "parts.json"
	value = json.loads(path.read_text(encoding="utf-8"))
	by = {p["id"]: p for p in value["parts"]}
	by["torch"].update(placement={"on": "wall", "height": 2.4, "gap": 0}, mounts=[{"id": "fire", "position": [0, 1, 0]}])
	by["barrel"]["placement"] = {"on": "prop", "parent": {"part": "torch", "mount": "fire"}}
	path.write_text(json.dumps(value), encoding="utf-8")
	s.poll()
	assert s.anchor == "usual" == gui.anchor.currentData()
	names = {e["part"].partition("/")[2]: i for i, e in enumerate(s.floor.slots["prop"]) if e}
	s.edit(("wall", {"faces": [[3, 3, "west"], [3, 3, "north"]], "slot": 1}))
	for name, u, v in (("torch", 3.2, 3.55), ("barrel", 3.7, 3.7)):
		s.choose("prop", names[name])
		b.mouse = QPointF(at(b, u, v))
		spot = b._spot()
		click(b, u, v)
		assert s.rect == [3, 3, 1, 1] and b.where(s.spots_at(3, 3)[s.prop]) == pytest.approx(spot)
	up, child = s.floor.props[-2:]
	assert (up["anchor"], up["offset"][1]) == ("west", -.1) and (child["parent"], child["mount"]) == (up["id"], "fire")
	# 中央に置くものは、面だけを置き方に従い、マウスの位置に置く
	by["torch"]["placement"] = {"on": "ceiling", "align": "center"}
	s.flush()
	path.write_text(json.dumps(value), encoding="utf-8")
	s.poll()
	s.choose("prop", names["torch"])
	click(b, 5.7, 3.3)
	assert s.floor.props[-1]["anchor"] == "ceiling" and s.floor.props[-1]["offset"] == pytest.approx([1, 0, -1], abs=.1)
	s.anchor = "floor"
	click(b, 3.7, 3.3)
	assert s.floor.props[-1]["anchor"] == "floor" and abs(s.floor.props[-1]["offset"][0] - 1) < .1


def test_delete(gui, twin):
	"""プレビューの「削除」のボタンと、地図とプレビューの Delete は、どの道具でも、選んだパーツだけを消す。"""
	s, b, p = gui.session, gui.board, gui.preview
	bar = p.modes
	def shown():
		return bar.isVisibleTo(p)
	def buttons():
		return [w.isVisibleTo(p) for w in (*bar.modes.values(), *bar.spins, bar.delete)]
	def press(widget):
		return lambda: QTest.keyClick(widget, Qt.Key.Key_Delete)
	s.edit(("ceiling", {"rect": [2, 2, 1, 1], "slot": 1}))
	twin("ceiling", "f", "--rect", "2,2,1,1", "--slot", 1)
	for tool, way in (("select", press(b)), ("wall", press(p)), ("cell", bar.delete.click)):
		s.choose(tool)
		s.edit(("pillar", {"slot": 1, "corner": [3, 3]}), ("wall", {"faces": [[2, 2, "west"]], "slot": 1}), ("prop add", {"at": [4, 4], "slot": 0}))
		for rect, place, prop in (([2, 2, 1, 1], "pillarNE", None), ([2, 2, 1, 1], "west", None), ([4, 4, 1, 1], None, 0)):
			s.select(rect, place, prop)
			assert shown() and buttons() == [prop is not None] * 3 + [False] * 2 + [True]
			way()
			assert not shown()
	same(gui, twin)
	# 床と天井は、グリッドを残して消す
	for place, command in (("floor", "ground"), ("ceiling", "ceiling")):
		s.select([2, 2, 1, 1], place)
		press(p)()
		twin(command, "f", "--rect", "2,2,1,1", "--slot", 0)
		assert s.floor.used(2, 2) and not shown()
	same(gui, twin)
	# パーツを選んでいなければ、何もしない
	count = len(s.steps)
	for rect, place in (([3, 3, 1, 1], None), ([1, 1, 3, 3], None), ([3, 3, 1, 1], "north"), ([9, 8, 1, 1], "floor")):
		s.select(rect, place)
		assert not shown()
		press(b)()
		press(p)()
	s.choose("select")
	s.walker.cell, s.walker.facing = (1, 1), "west"
	s.select([1, 1, 1, 1])
	s.followed(True)
	press(p)()
	assert s.place == "west" and len(s.steps) == count
	# 空間は「空間」の「削除」で消す
	s.choose("unused")
	drag(b, (1.5, 1.5), (2.5, 1.5))
	twin("cell", "f", "--rect", "1,1,2,1", "--use", "off")
	same(gui, twin)


def test_delete_with_props(gui, twin):
	"""床、天井、壁を消すと、付いている置物が、子も合わせて消える。ほかの面に付いたものと、隣のものは残る。"""
	s, b, told = gui.session, gui.board, []
	s.notice.connect(told.append)
	def put(at, anchor):
		assert s.edit(("prop add", {"at": at, "slot": 0 if anchor == "floor" else 1, "anchor": anchor}))
		return s.floor.props[-1]["id"]
	def left():
		return [p["id"] for p in s.floor.props]
	s.edit(("wall", {"faces": [[2, 2, "east"]], "slot": 1}), ("ceiling", {"rect": [2, 2, 1, 1], "slot": 1}))
	low, high, near, far, other = put([2, 2], "floor"), put([2, 2], "ceiling"), put([2, 2], "east"), put([3, 2], "west"), put([3, 2], "floor")
	assert s.edit(("prop add", {"parent": low, "slot": 0}))
	s.select([2, 2, 1, 1], "floor")
	b.remove()
	assert left() == [high, near, far, other] and "2 個" in told[-1] and s.floor.used(2, 2)
	s.undo()
	assert len(left()) == 6
	s.select([2, 2, 1, 1], "ceiling")
	b.remove()
	assert high not in left() and len(left()) == 5
	gui.one.setChecked(True)
	s.select([2, 2, 1, 1], "east")
	b.remove()
	assert near not in left() and far in left()
	s.undo()
	gui.one.setChecked(False)
	b.remove()
	assert near not in left() and far not in left() and other in left() and gui.failures == []


def test_unused_tool(gui, twin):
	"""「空間」の「削除」は、パーツの有無によらず、囲んだグリッドを使わないグリッドに戻す。"""
	s, b = gui.session, gui.board
	s.choose("unused")
	assert not gui.left.isVisible()
	drag(b, (1.5, 1.5), (2.5, 2.5))
	click(b, 4.5, 4.5)
	twin("cell", "f", "--rect", "1,1,2,2", "--use", "off")
	twin("cell", "f", "--rect", "4,4,1,1", "--use", "off")
	same(gui, twin)


def test_click_circle(gui):
	"""「置物」の道具でも、置いてある置物の円をクリックしたら、置かずに選ぶ。重なっていれば、押すたびに次を選ぶ。"""
	s, b = gui.session, gui.board
	s.choose("prop", 0)
	click(b, 2.5, 2.5)
	click(b, 4.5, 4.5)
	click(b, 2.5, 2.5)
	assert len(s.floor.props) == 2 and s.rect == [2, 2, 1, 1] and s.prop == 0 and gui.preview.modes.isVisibleTo(gui.preview)
	click(b, 2.8, 2.5)
	assert len(s.floor.props) == 3
	s.edit(("prop add", {"at": [4, 4], "slot": 0}))
	found = []
	for _ in range(3):
		click(b, 4.5, 4.5)
		found.append(s.prop)
	assert len(s.floor.props) == 4 and sorted(found[:2]) == [0, 1] and found[2] == found[0]


def test_map_zoom_limit(gui):
	wheel(gui.board, 40)
	gui.board.grab()
	assert gui.zoom.text() == "倍率 1600%"


def test_copy_and_turn(gui, twin):
	s, b = gui.session, gui.board
	s.edit(("wall", {"faces": [[1, 1, "north"], [2, 1, "east"]], "slot": 1}))
	twin("wall", "f", "1,1,north", "2,1,east", "--slot", 1)
	drag(b, (1.5, 1.5), (3.5, 2.5))
	assert s.rect == [1, 1, 3, 2]
	b.copy()
	QTest.keyClick(b, Qt.Key.Key_T)
	QTest.keyClick(b, Qt.Key.Key_F)
	drag(b, (1.5, 1.5), (8.5, 4.5))
	b.begin_paste()
	twin("copy", "f", "--rect", "1,1,3,2", "--to", "8,4", "--rotate", 90, "--flip", "x")
	same(gui, twin)
	assert s.rect == [1, 1, 3, 2] and b._target() == [8, 4, 2, 3]
	b.uncopy()
	s.select([1, 1, 3, 2])
	b.transform(90)
	twin("copy", "f", "--rect", "1,1,3,2", "--to", "1,1", "--rotate", 90)
	twin("cell", "f", "--rect", "3,1,1,2", "--use", "off")
	same(gui, twin)
	assert gui.session.undo() is not None and s.floor.used(3, 1)


def test_other_floor_copy(gui, twin):
	s = gui.session
	s.select([1, 1, 2, 2])
	gui.board.copy()
	s.command("floor", "new", "g", "--set", "test_set", "--size", "8,8")
	assert s.open_floor("floor_002")
	# 「空間」の「選択」のまま別のフロアを開くと、枠が出ていて、すぐに貼り付けられる
	b = gui.board
	assert b._target() == [1, 1, 2, 2] and b.paste["source"] is None
	drag(b, (1.5, 1.5), (3.5, 3.5))
	b.begin_paste()
	twin("floor", "new", "g", "--set", "test_set", "--size", "8,8")
	twin("copy", "f", "--rect", "1,1,2,2", "--to", "3,3", "--to-floor", "g")
	same(gui, twin)
	assert s.floor.used(3, 3)
	# 道具を変えても、戻れば続けられる。コピー元のフロアでは、枠を消したままにする
	s.choose("wall")
	assert b.paste is None
	s.choose("select")
	assert b.paste
	s.choose("wall")
	assert s.open_floor("floor_001")
	s.choose("select")
	assert b.paste is None and s.rect is None
	gui.board.begin_paste()
	assert b._target() == [1, 1, 2, 2] and b.paste["source"] == [1, 1, 2, 2]


def test_selection_panel(gui, twin, monkeypatch):
	s, b, p = gui.session, gui.board, gui.selection
	s.select([3, 3, 1, 1], "north")
	assert p.place.currentData() == "north"
	def pick(box, value):
		box.setCurrentIndex(box.findData(value))
		box.activated.emit(box.currentIndex())
	pick(p.slot, 3)
	twin("wall", "f", "3,3,north", "--slot", 3)
	pick(p.passable, False)
	twin("face", "set", "f", "3,3,north", "--passable", "off")
	monkeypatch.setattr(panels, "ask", lambda *_: "damage=5")
	p._add_attribute()
	twin("face", "set", "f", "3,3,north", "damage=5")
	same(gui, twin)
	p.attributes.item(0, 1).setText("7")
	twin("face", "set", "f", "3,3,north", "damage=7")
	p.attributes.item(0, 0).setText("heat")
	twin("face", "set", "f", "3,3,north", "heat=7", "--unset", "attributes.damage")
	same(gui, twin)
	pick(p.place, "floor")
	pick(p.animation, "glow")
	twin("face", "set", "f", "3,3,floor", "--animation", "glow")
	pick(p.place, "pillarNE")
	pick(p.slot, 1)
	twin("pillar", "f", "4,4", "--slot", 1)
	same(gui, twin)
	s.edit(("prop add", {"at": [3, 3], "slot": 1}))
	twin("prop", "add", "f", "3,3", "--slot", 1)
	p.props.setCurrentRow(0)
	p.offset[1].setValue(1.5)
	p.rotation.setValue(45)
	p.size.setValue(2)
	pick(p.prop_animation, "burn")
	pick(p.prop_slot, 0)
	twin("prop", "set", "f", "3,3", "--offset", "0,1.5,0", "--rotation", 45, "--scale", 2, "--animation", "burn", "--slot", 0)
	pick(p.prop_animation, None)
	twin("prop", "set", "f", "3,3", "--unset", "animation")
	same(gui, twin)


def test_panels(gui, twin, monkeypatch):
	s, f = gui.session, gui.settings
	# 基本の環境は、パーツセットのものから選ぶ。中身を変える欄はない
	assert [f.air.itemData(i) for i in range(f.air.count())] == ["base", "altar"] and f.air.currentData() == "base" and f.air.itemText(0) == "基本"
	f.air.setCurrentIndex(1)
	f.air.activated.emit(1)
	twin("environment", "use", "f", 0, "altar")
	same(gui, twin)
	assert s.floor.environments == ["altar"] and f.air.currentData() == "altar"
	f.loops["x"].setChecked(True)
	f.upper.setCurrentIndex(1)
	f.upper.activated.emit(1)
	f.description.setPlainText("説明")
	f.description.editingFinished.emit()
	twin("floor", "set", "f", "loop.x=true", "upperWall=1", "description=説明")
	same(gui, twin)
	f.outside.setText("1:3")
	f.seed.setValue(7)
	f.outside.editingFinished.emit()
	twin("outside", "f", "--weights", "1:3", "--seed", 7)
	same(gui, twin)
	f.outside.setText("でたらめ")
	f.outside.editingFinished.emit()
	assert gui.failures.pop() and f.outside.text() == "1:3"
	f.outside.setText("")
	f.outside.editingFinished.emit()
	twin("outside", "f", "--clear")
	same(gui, twin)
	monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
	f.width_.setValue(5)
	f.resize_floor()
	assert "失われます" in gui.failures.pop()
	twin("floor", "resize", "f", "--size", "5,10", "--force")
	same(gui, twin)
	answers = iter(["g", "h", "8,8", "k"])
	monkeypatch.setattr(panels, "ask", lambda *_: next(answers))
	gui.floors._from("--from")
	twin("floor", "new", "g", "--from", "f")
	assert s.floor.id == "g"
	gui.floors._from("--slots-from")
	twin("floor", "new", "h", "--slots-from", "g", "--size", "8,8")
	gui.floors.rename()
	gui.floors.shift(-1)
	twin("floor", "rename", "h", "k")
	twin("floor", "move", "k", 1)
	same(gui, twin)
	gui.floors.delete()
	twin("floor", "delete", "k")
	same(gui, twin)
	assert s.floor.id == "f" and gui.floors.list.count() == 2


def test_slot_and_operation_dialogs(gui, twin):
	s = gui.session
	for kind, number in (("wall", 2), ("prop", 1)):
		s.edit(("slot clear", {"kind": kind, "number": number}))
		twin("slot", "clear", "f", kind, number)
	d = dialogs.PartDialog(gui, s, "wall", 5, panels.Icons(s))
	d.list.setCurrentRow([d.list.item(i).data(panels.ROLE) for i in range(d.list.count())].index("test_set/frame"))
	d.accept()
	twin("slot", "set", "f", "wall", 5, "test_set/frame", "--door", "test_set/door")
	same(gui, twin)
	s.edit(("slot swap", {"kind": "wall", "a": 1, "b": 5}), ("slot clear", {"kind": "floor", "number": 2}))
	twin("slot", "swap", "f", "wall", 1, 5)
	twin("slot", "clear", "f", "floor", 2)
	# 動きは、パーツの既定、再生しない、名前の順に並ぶ
	for value in ("", None):
		d = dialogs.PartDialog(gui, s, "prop", 7, panels.Icons(s))
		d.list.setCurrentRow([d.list.item(i).data(panels.ROLE) for i in range(d.list.count())].index("test_set/torch"))
		assert [d.animation.itemData(i) for i in range(d.animation.count())][:2] == [None, ""]
		d.animation.setCurrentIndex(d.animation.findData("") if value == "" else 0)
		d.accept()
		assert s.floor.slots["prop"][7] == {"part": "test_set/torch", **({} if value is None else {"animation": ""})}
		twin("slot", "set", "f", "prop", 7, "test_set/torch", *(() if value is None else ("--animation", "")))
		same(gui, twin)
	d = dialogs.OperationDialog(gui, s, "wall mix", rect=[1, 1, 6, 6])
	d.fields["from"][1].setText("5")
	d.accept()
	assert d.error.text() and gui.failures.pop()
	d.fields["to"][1].setText("4:1,3:2")
	d.fields["seed"][1].setText("7")
	d.accept()
	twin("wall", "mix", "f", "--rect", "1,1,6,6", "--from", 5, "--to", "4:1,3:2", "--seed", 7)
	same(gui, twin)


def test_everything_is_available(gui):
	"""コマンドで変えられるものは、すべて画面からも変えられる（T01）。"""
	menus = {a.data() for m in gui.menuBar().actions() for a in m.menu().actions()}
	assert set(operations.OPERATIONS) <= menus
	source = "".join((ROOT / "dungeon_floor_master/gui" / f"{n}.py").read_text(encoding="utf-8") for n in ("window", "panels", "dialogs", "setting", "map", "start"))
	for name, command in build().commands.items():
		if not command["writes"] or name in operations.OPERATIONS or name in ("apply", "environment convert"):
			# 環境の変換は、以前の形のフロアを移すときに 1 度だけ使う
			continue
		words = name.split()
		assert ", ".join(f'"{w}"' for w in words) in source or f"self.session.{name}" in source or name.startswith("project effect") and f'"{words[-1]}"' in source, name
	for name in operations.OPERATIONS:
		dialogs.OperationDialog(gui, gui.session, name).deleteLater()


#-----------------------------------------------------------
# 保存と、AI との共同作業

def test_undo_and_history(gui, ok, dfm):
	s, before = gui.session, files(gui.session.root)
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 1}))
	QTest.qWait(30)
	assert files(s.root) == before and s.dirty
	assert s.save() and files(s.root) != before and not s.dirty
	entry = ok("history", "--limit", 1)["entries"][0]
	assert entry["source"] == "human" and entry["command"].startswith("wall f") and work.read(s.root)["state"] == "idle"
	# 保存した後も、保存する前の操作まで戻せる
	assert s.undo() and s.dirty and s.floor.grid["north"][3][3] == 0
	assert s.save() and files(s.root) == before
	assert s.redo() and s.floor.grid["north"][3][3] == 1
	assert s.save() and not s.redo()
	gui.failures.clear()
	gui.open_dialog(gui.setting)
	gui.tabs.setCurrentWidget(gui.history)
	assert gui.history.list.count() > 3
	gui.history.list.setCurrentRow(2)
	gui.history.restore()
	assert s.dirty and files(s.root) != before
	assert s.save() and files(s.root) == before
	assert s.edit(("wall", {"faces": [[99, 0, "north"]], "slot": 1})) is None and gui.failures
	assert files(s.root) == before


def test_ai_work(gui, ok):
	s = gui.session
	ok("work", "begin", "廊下を作る")
	s.poll()
	assert s.locked and gui.work_bar.isVisibleTo(gui) and "廊下を作る" in gui.work_text.text()
	assert not gui.tools["wall"].isEnabled() and not gui.selection.isEnabled() and gui.floors.list.isEnabled()
	assert s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True})) is None and not s.undo()
	before = s.walker.at
	QTest.keyClick(gui.preview, Qt.Key.Key_W)
	assert s.walker.at != before
	s.select([3, 3, 2, 2])
	shone = []
	s.outsideChanged.connect(shone.append)
	ok("cell", "f", "--rect", "8,8,1,1", "--use", "on")
	s.poll()
	assert s.floor.used(8, 8) and shone == [{(8, 8)}] and gui.board.glow == {(8, 8)} and s.rect == [3, 3, 2, 2]
	s.release()
	assert not s.locked and gui.tools["wall"].isEnabled() and work.read(s.root)["state"] == "released"
	assert s.edit(("cell", {"rect": [9, 8, 1, 1], "use": True}))
	s.flush()
	assert len(gui.failures) == 2


def test_race_with_ai(gui, dfm, ok):
	"""未保存のファイルが外で変わったら、保存を止め、上書きするか読み直すかを選ばせる。"""
	s = gui.session
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	ok("cell", "f", "--rect", "9,1,1,1", "--use", "on")
	ok("work", "end")
	s.poll()
	assert s.floor.used(8, 8) and not s.floor.used(9, 1) and s.dirty
	# 読み直す
	assert not gui.save() and not s.floor.used(8, 8) and s.floor.used(9, 1) and not s.dirty
	# 上書きする
	assert s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	ok("cell", "f", "--rect", "9,2,1,1", "--use", "on")
	ok("work", "end")
	gui._choose = lambda *a: 0
	assert gui.save() and not s.dirty
	floor = projects.Project(s.root).load("floor_001")
	assert floor.used(8, 8) and floor.used(9, 1) and not floor.used(9, 2)


def test_outside_change_of_another_file(gui, ok):
	"""画面で変えていないファイルの外での変更は、未保存の変更を残したまま取り込む。"""
	s = gui.session
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	ok("floor", "new", "g", "--set", "test_set", "--size", "4,4")
	ok("work", "end")
	QTest.qWait(20)
	s.poll()
	assert gui.floors.list.count() == 2 and s.floor.used(8, 8) and s.dirty
	assert s.save() and {"f", "g"} == {projects.Project(s.root).identifier(n) for n in projects.Project(s.root).settings["floors"]}


def test_unsaved_in_memory(gui, ok):
	"""フロアの追加、設定、別のフロアへの切り替えを含めて、保存するまでファイルを変えない。"""
	s, before = gui.session, files(gui.session.root)
	assert not gui.keep.isEnabled() and "未保存" not in gui.windowTitle()
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	QTest.qWait(20)
	assert gui.keep.isEnabled() and "未保存の変更あり" in gui.windowTitle() and gui.floors.list.item(0).text() == "f *"
	made = s.command("floor", "new", "g", "--from", "f")
	assert s.open_floor(made["file"]) and s.floor.id == "g" and s.floor.used(8, 8)
	s.command("project", "effect", "add", "wind", "--memo=風", "--size=1,1,1")
	assert files(s.root) == before and s.open_floor("floor_001") and s.floor.used(8, 8)
	gui.open_dialog(gui.setting)
	gui.tabs.setCurrentWidget(gui.history)
	assert [gui.history.list.item(i).text().splitlines()[0] for i in range(4)][:3] == ["未保存"] * 3
	gui.history.list.setCurrentRow(1)
	gui.history.restore()
	assert gui.floors.list.count() == 1 and s.floor.used(8, 8)
	for _ in range(2):
		assert s.redo()
	assert gui.save() and ok("list")["floors"][1]["id"] == "g" and not s.dirty and not gui.keep.isEnabled()
	assert len(ok("history")["entries"]) and ok("history", "--limit", 1)["entries"][0]["command"].startswith("画面での編集 3 件")
	# 元の内容まで戻したら、未保存ではなくなる
	s.edit(("cell", {"rect": [9, 8, 1, 1], "use": True}))
	assert s.undo() and not s.dirty


def test_close_asks(gui, monkeypatch):
	"""未保存の変更があるときだけ、閉じる前に尋ねる。"""
	s, before, asked = gui.session, files(gui.session.root), []
	def answer(value):
		monkeypatch.setattr(gui, "_choose", lambda *a: asked.append(a) or value)
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	answer(None)
	assert not gui.close() and gui.isVisible() and s.dirty and len(asked) == 1
	# 別のプロジェクトを開くときも同じ
	gui.switch(s.root)
	assert len(asked) == 2 and s.dirty
	answer(1)
	assert gui.close() and files(s.root) == before
	gui.show()
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	answer(0)
	assert gui.close() and files(s.root) != before and len(asked) == 4
	gui.show()
	assert gui.close() and len(asked) == 4


def test_backup(gui, monkeypatch):
	"""未保存の変更を 1 つだけ残し、次に開いたときに読み込める。保存した後のものは使わない。"""
	s, before, path = gui.session, files(gui.session.root), gui.session.root / ".DungeonFloorMaster/backup.json"
	s.backup()
	assert not path.exists() and s.guarder.interval() == 600000
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	s.backup()
	s.command("floor", "new", "g", "--from", "f")
	s.backup()
	assert path.is_file() and files(s.root) == before
	# 元に戻して未保存でなくなれば、残さない
	raw = path.read_bytes()
	s.undo(), s.undo(), s.backup()
	assert not s.dirty and not path.exists()
	# 異常終了の後に開いた状態
	path.write_bytes(raw)
	s.open(s.root)
	asked = []
	def answer(value):
		monkeypatch.setattr(gui, "_choose", lambda *a, **k: asked.append(a) or value)
	answer(None)
	gui.offer()
	assert len(asked) == 1 and not s.dirty and path.is_file()
	answer(0)
	gui.offer()
	assert len(asked) == 2 and s.dirty and s.floor.used(8, 8) and gui.floors.list.count() == 2 and files(s.root) == before
	assert s.undo() and not s.floor.used(8, 8) and s.redo()
	assert s.save() and not path.exists() and files(s.root) != before
	# 保存した日時のほうが新しい
	path.write_bytes(raw)
	gui.offer()
	assert len(asked) == 2
	# 壊れていれば、尋ねない
	path.write_text("{", encoding="utf-8")
	gui.offer()
	path.unlink()
	# 読み込んだ後や残した後に破棄したら、次に開くときに尋ねない
	s.edit(("cell", {"rect": [9, 8, 1, 1], "use": True}))
	s.backup()
	assert path.is_file()
	answer(1)
	assert gui.close() and len(asked) == 3 and not path.exists()


def test_backup_interval(gui, monkeypatch):
	"""間隔は「ファイル」で選ぶ。既定は 10 分。無しなら、残さず、開いた直後にも尋ねない。"""
	s, asked, kept = gui.session, [], []
	monkeypatch.setattr(gui, "_choose", lambda *a, **k: asked.append(a))
	monkeypatch.setattr(gui, "keep_backup", kept.append)
	menu = next(a.menu() for a in gui.menuBar().actions()[0].menu().actions() if a.text() == "バックアップ間隔")
	texts = [a.text() for a in menu.actions()]
	assert texts == ["無し", "5 分", "10 分", "30 分", "60 分"]
	assert [a.text() for a in menu.actions() if a.isChecked()] == ["10 分"] and all(a.toolTip() for a in menu.actions())
	s.start() if s.presence is None else None
	assert s.guarder.isActive() and s.guarder.interval() == 600000
	for action, minutes in zip(menu.actions()[1:], (5, 10, 30, 60)):
		action.trigger()
		assert s.guarder.isActive() and s.guarder.interval() == minutes * 60000
	menu.actions()[0].trigger()
	assert not s.guarder.isActive() and [a.text() for a in menu.actions() if a.isChecked()] == ["無し"]
	assert kept == [5, 10, 30, 60, 0]
	monkeypatch.setattr(s, "found_backup", lambda: (datetime.now(), datetime.now()))
	gui.offer()
	assert not asked
	menu.actions()[2].trigger()
	gui.offer()
	assert len(asked) == 1
	# 選べない値は、既定とみなす
	s.guard(7)
	assert s.minutes == 10 and s.guarder.interval() == 600000


def test_backup_setting(tmp_path):
	settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
	assert chosen(settings) is None
	for value, expected in ((0, 0), (30, 30), ("abc", None), ("-5", None)):
		settings.setValue("backup", value)
		settings.sync()
		assert chosen(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)) == expected


def ask_ai(root, *args):
	"""AI として、別のプロセスでコマンドを実行する。"""
	env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}
	return subprocess.Popen([sys.executable, "-m", "dungeon_floor_master", "--project", str(root), *map(str, args), "--json"], env=env, stdout=subprocess.PIPE, text=True, encoding="utf-8")


def reply(run):
	"""画面を動かしながら、終わりを待つ。"""
	limit = time.monotonic() + 30
	while run.poll() is None and time.monotonic() < limit:
		QTest.qWait(20)
	return run.returncode, json.loads(run.communicate(timeout=1)[0])


def until(check):
	limit = time.monotonic() + 30
	while not check() and time.monotonic() < limit:
		QTest.qWait(20)
	assert check()


def press(gui, text):
	next(b for b in gui.handing.buttons() if b.text() == text).click()


def test_ai_waits_for_answer(gui):
	"""未保存の変更があれば、AI は人間が答えるまで始められない。"""
	s, start = gui.session, files(gui.session.root)
	s.start()
	with pytest.raises(ToolError, match="別の画面"):
		Session(s.root).start()
	# 未保存の変更がなければ、尋ねずに始める
	assert reply(ask_ai(s.root, "work", "begin", "一"))[0] == 0 and gui.handing is None and s.locked
	assert reply(ask_ai(s.root, "work", "end"))[0] == 0
	until(lambda: not s.locked)
	# 始めさせない
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	run = ask_ai(s.root, "cell", "f", "--rect", "9,1,1,1", "--use", "on")
	until(lambda: gui.handing)
	assert files(s.root) == start and run.poll() is None
	press(gui, "始めさせない")
	code, out = reply(run)
	assert code == 4 and out["errors"][0]["code"] == "work_refused" and files(s.root) == start and s.dirty and not s.locked
	# 保存して始める
	run = ask_ai(s.root, "cell", "f", "--rect", "9,1,1,1", "--use", "on")
	until(lambda: gui.handing)
	press(gui, "保存して始める")
	assert reply(run)[0] == 0 and s.locked and not s.dirty
	until(lambda: s.floor.used(9, 1))
	assert s.floor.used(8, 8)
	assert reply(ask_ai(s.root, "work", "end"))[0] == 0
	until(lambda: not s.locked)
	# 保存せずに始める。未保存の変更は画面から消えるが、元に戻すで取り戻せる
	s.edit(("cell", {"rect": [8, 7, 1, 1], "use": True}))
	run = ask_ai(s.root, "work", "begin", "二")
	until(lambda: gui.handing)
	press(gui, "保存せずに始める")
	assert reply(run)[1]["data"]["unsaved"] == "discarded" and s.locked and not s.dirty and not s.floor.used(8, 7)
	assert reply(ask_ai(s.root, "cell", "f", "--rect", "9,2,1,1", "--use", "on"))[0] == 0
	assert reply(ask_ai(s.root, "work", "end"))[0] == 0
	until(lambda: not s.locked and s.floor.used(9, 2))
	assert s.undo() and s.floor.used(8, 7) and not s.floor.used(9, 2) and s.dirty
	s.discard()


def test_ai_gives_up(gui, monkeypatch):
	"""答えがなければ要求を取り下げ、確認も閉じる。変更しないコマンドと、失敗したコマンドは、画面を止めない。"""
	s = gui.session
	s.start()
	assert reply(ask_ai(s.root, "show", "f"))[0] == 0 and work.read(s.root)["state"] == "idle"
	assert reply(ask_ai(s.root, "cell", "f", "--rect", "99,1,1,1", "--use", "on"))[0] == 1
	until(lambda: not s.locked)
	assert work.read(s.root)["state"] == "idle"
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	run = subprocess.Popen([sys.executable, "-c", f"from pathlib import Path\nfrom dungeon_floor_master.files import work\nwork.begin(Path({str(s.root)!r}), '三', wait=1.5)"], env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}, stderr=subprocess.PIPE)
	until(lambda: gui.handing)
	until(lambda: run.poll() is not None and gui.handing is None)
	assert run.returncode and "答えがありません" in run.stderr.read().decode("utf-8") and s.dirty and not s.locked
	assert work.read(s.root)["state"] == "idle"
	# 途中で消えたコマンドの要求は、期限が過ぎたら片付ける
	work._write(s.root, {**work._new("四", False, "requested"), "until": time.time() - 1})
	s.poll()
	assert work.read(s.root)["state"] == "idle" and gui.handing is None


def test_broken_and_missing_files(gui, ok):
	s, path = gui.session, gui.session.project.path("floor_001")
	good = path.read_bytes()
	path.write_text("{", encoding="utf-8")
	s.poll()
	assert gui.failures and s.floor.id == "f"
	path.write_bytes(good)
	os.utime(path, ns=(1, 1))
	s.poll()
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	s.flush()
	assert len(gui.failures) == 1
	s.command("floor", "delete", "f")
	assert s.floor is None
	for _ in range(2):
		QTest.qWait(20)
		gui.board.grab()
		gui.preview.walk("forward")
		click(gui.board, 1, 1)
	s.undo()
	assert s.floor.id == "f"


def test_props_fit(gui, ok, parts):
	value = json.loads((parts / "parts.json").read_text(encoding="utf-8"))
	next(p for p in value["parts"] if p["id"] == "wall_b")["surface"] = .5
	(parts / "parts.json").write_text(json.dumps(value), encoding="utf-8")
	s = gui.session
	s.poll()
	s.edit(("prop add", {"at": [1, 4], "slot": 1, "anchor": "west"}))
	old = s.floor.props[0]["offset"][0]
	s.edit(("wall", {"faces": [[1, 4, "west"]], "slot": 4}))
	assert gui.move_bar.isVisibleTo(gui) and s.floor.props[0]["offset"][0] == old
	s.fit()
	assert s.floor.props[0]["offset"][0] == pytest.approx(old + .25) and not gui.move_bar.isVisibleTo(gui)
	s.undo()
	assert s.floor.props[0]["offset"][0] == old and s.floor.grid["west"][4][1] == 4


def test_checks(gui):
	s = gui.session
	s.edit(("wall", {"faces": [[1, 1, "west"]], "slot": 0}))
	s.check()
	assert "警告" in gui.count.text()
	gui.show_issues()
	i = next(i for i in range(gui.dialog.list.count()) if (gui.dialog.list.item(i).data(panels.ROLE) or {}).get("code") == "outer_wall_missing")
	gui.dialog.list.setCurrentRow(i)
	assert s.rect == [1, 1, 1, 1] and s.place == "west"


#-----------------------------------------------------------
# 視点と移動

def test_walk(gui):
	s, p = gui.session, gui.preview
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 2}))
	click(gui.board, 3.5, 3.5)
	assert s.walker.at == (3, 3) and s.place is None
	QTest.keyClick(p, Qt.Key.Key_W)
	# 1 度目の前進で扉が開き、2 度目で通る
	assert s.walker.at == (3, 3) and s.walker.opened == {(3, 3, "north"): 1}
	QTest.keyClick(p, Qt.Key.Key_W)
	assert s.walker.at == (3, 4) and s.rect == [3, 4, 1, 1] and s.place == "north"
	QTest.keyClick(p, Qt.Key.Key_Right)
	assert s.walker.facing == "east" and s.place == "east"
	QTest.keyClick(p, Qt.Key.Key_E)
	assert s.walker.at == (3, 3) and s.walker.facing == "east"
	QTest.keyClick(p, Qt.Key.Key_Q)
	assert s.walker.at == (3, 4) and s.walker.facing == "east"
	QTest.keyClick(p, Qt.Key.Key_E)
	for key, facing in ((Qt.Key.Key_A, "north"), (Qt.Key.Key_D, "east")):
		QTest.keyClick(p, key)
		assert s.walker.at == (3, 3) and s.walker.facing == facing
	s.edit(("wall", {"faces": [[3, 3, "east"]], "slot": 1}))
	QTest.keyClick(p, Qt.Key.Key_W)
	assert s.walker.at == (3, 3)
	gui.through.setChecked(True)
	QTest.keyClick(p, Qt.Key.Key_W)
	assert s.walker.at == (4, 3) and p.ghost.isVisibleTo(p)
	# 途中の時間も、始めと終わりの間に入る
	p.instant = False
	QTest.keyClick(p, Qt.Key.Key_W)
	cell, *_ = p._where()
	assert 4 <= cell[0] <= 5 and p.travel
	QTest.qWait(350)
	assert not p.travel and p._where()[0] == (5, 3)


def test_view_is_kept(gui, ok, app):
	s = gui.session
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 2}))
	s.select([3, 3, 1, 1])
	QTest.keyClick(gui.preview, Qt.Key.Key_W)
	gui.preview.turn(1)
	gui.preview.set_distance(33.0)
	s.pitch = -10.0
	s.remember()
	data = ok("view")
	assert (data["cell"], data["facing"], data["pitch"], data["distance"], data["openDoors"], data["selected"]) == ([3, 3], "east", -10, 33, [[3, 3, "north"]], [3, 3, 1, 1])
	again = Session(s.root)
	assert (again.walker.at, again.walker.facing, again.distance, again.pitch, again.walker.opened) == ((3, 3), "east", 33, -10, {(3, 3, "north"): 1})
	views.path(s.root).write_text("{", encoding="utf-8")
	assert Session(s.root).walker.at == (1, 1)


def test_zoom_and_place(gui, made):
	b = gui.board
	wheel(b, 8)
	p = QPointF(200, 200)
	u, v = b.spot(p)
	wheel(b, 1)
	assert b.spot(p) == pytest.approx((u, v))
	old = QPointF(b.origin)
	QTest.mousePress(b, MIDDLE, pos=QPoint(100, 100))
	QTest.mouseMove(b, QPoint(130, 90))
	QTest.mouseRelease(b, MIDDLE, pos=QPoint(130, 90))
	assert b.origin == old + QPointF(30, -10)
	placement.save(made, gui.geometry(), False, gui.widths())
	assert placement.load(made)[0] == gui.geometry()
	placement.path(made).write_text("[]", encoding="utf-8")
	assert placement.load(made) is None


def test_narrow_side(gui, made):
	"""右の領域は、狭い幅に収まる。前の版で広いまま覚えていた幅は、1 度だけ縮めて、地図に回す。"""
	gui.session.choose("select")
	gui.session.select([2, 2, 1, 1], "floor")
	assert 0 < gui.split.sizes()[2] <= 290
	for area in (gui.right, gui.floor_setting.findChild(panels.QScrollArea)):
		assert area.widget().minimumSizeHint().width() <= area.minimumWidth() <= 285
	old = {"type": "dungeonFloorWindow", "formatVersion": 1, "x": 0, "y": 0, "width": 1600, "height": 900, "maximized": False, "split": [230, 900, 462], "look": {"halves": [450, 450]}}
	placement.path(made).write_text(json.dumps(old), encoding="utf-8")
	rect, maximized, split, look = placement.load(made)
	assert split == [230, 1092, 270] and look == {"halves": [642, 450]}
	placement.save(made, rect, maximized, [230, 900, 462], look)
	assert placement.load(made)[2:] == ([230, 900, 462], look)
	placement.path(made).write_text(json.dumps({**old, "split": [230, 900, 200], "look": {"halves": "x"}}), encoding="utf-8")
	assert placement.load(made)[2:] == ([230, 900, 200], {"halves": "x"})


def wheel(board, steps, p=QPointF(200, 200)):
	board.wheelEvent(QWheelEvent(p, p, QPoint(), QPoint(0, 120 * steps), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))


def test_scroll(gui):
	"""右ドラッグとスクロールバーは、地図が収まらないときだけ、地図の端まで動かす。"""
	b = gui.board
	bars = gui.map_side.findChildren(QScrollBar)
	across, down = (next(x for x in bars if x.orientation() == o) for o in (Qt.Orientation.Horizontal, Qt.Orientation.Vertical))
	def pull(x, y):
		QTest.mousePress(b, RIGHT, pos=QPoint(100, 100))
		QTest.mouseMove(b, QPoint(100 + x, 100 + y))
		QTest.mouseRelease(b, RIGHT, pos=QPoint(100 + x, 100 + y))
	assert b.room() == (0, 0) and not across.isEnabled() and not down.isEnabled()
	old = QPointF(b.origin)
	pull(30, -10)
	assert b.origin == old
	wheel(b, 8)
	b.scroll_to(*(v / 2 for v in b.room()))
	assert gui.zoom.text() == f"倍率 {round(b.scale / 32 * 100)}%" and across.isEnabled() and down.isEnabled()
	old = QPointF(b.origin)
	pull(-30, 10)
	assert b.origin == old + QPointF(-30, 10)
	pull(5000, 5000)
	assert b.offset() == pytest.approx((0, 0)) and (across.value(), down.value()) == (0, 0)
	for bar in (across, down):
		bar.setValue(bar.maximum())
	assert b.offset() == pytest.approx(b.room())
	assert b.screen(12, 0).toTuple() == pytest.approx((b.width() - 8, b.height() - 26 - b.foot()), abs=1)
	b.fit()
	assert b.room() == (0, 0) and not across.isEnabled()


def test_map_follows_player(gui):
	"""歩いて表示範囲から出たら、いるグリッドと周りの 1 グリッドが収まるまで地図を動かす。"""
	b, s, p = gui.board, gui.session, gui.preview
	s.edit(("cell", {"rect": [0, 0, 12, 10], "use": True}))
	def inside(margin=0):
		x, y = s.walker.at
		(a, c), (d, e) = b.screen(max(0, x - margin), min(10, y + 1 + margin)).toTuple(), b.screen(min(12, x + 1 + margin), max(0, y - margin)).toTuple()
		return a >= 26 - .01 and c >= -.01 and d <= b.width() + .01 and e <= b.height() - 26 + .01
	s.select([1, 1, 1, 1])
	wheel(b, 40)
	b.scroll_to(0, b.room()[1])
	jumps = 0
	for facing, steps in (("east", 9), ("north", 7), ("west", 9)):
		s.walker.facing = facing
		for _ in range(steps):
			before = QPointF(b.origin)
			QTest.keyClick(b, Qt.Key.Key_W)
			assert inside(), s.walker.at
			if b.origin != before:
				jumps += 1
				assert inside(min(1, (min(b.width(), b.height()) - 26 - b.scale) / 2 / b.scale))
	assert s.walker.at == (1, 8) and jumps
	# 見えている間と、その場で向きを変えただけのときは動かさない
	b.scroll_to(*b.room())
	old = b.offset()
	QTest.keyClick(b, Qt.Key.Key_D)
	assert b.offset() == old and not inside()
	QTest.keyClick(b, Qt.Key.Key_W)
	assert inside()
	b.fit()
	old = b.offset()
	QTest.keyClick(b, Qt.Key.Key_S)
	assert b.offset() == old and b.whole


def test_right_button(gui):
	"""右クリックは貼り付けをやめ、右ドラッグは貼り付けを続けたまま動かす。"""
	b, s = gui.board, gui.session
	s.select([1, 1, 2, 2])
	b.copy()
	wheel(b, 8)
	QTest.mousePress(b, RIGHT, pos=QPoint(100, 100))
	QTest.mouseMove(b, QPoint(140, 100))
	QTest.mouseRelease(b, RIGHT, pos=QPoint(140, 100))
	assert b.paste
	QTest.mouseClick(b, RIGHT, pos=QPoint(100, 100))
	assert b.paste is None


def test_border(gui):
	"""地図とプレビューの境目を、決めた最小の幅まで動かせる。"""
	handle, both = gui.pair.handle(1), sum(gui.pair.sizes())
	def pull(x):
		c = handle.rect().center()
		QTest.mousePress(handle, LEFT, pos=c)
		QTest.mouseMove(handle, c + QPoint(x, 0))
		QTest.mouseRelease(handle, LEFT, pos=c + QPoint(x, 0))
	pull(-2000)
	assert gui.pair.sizes() == [windows.PREVIEW_LEAST, both - windows.PREVIEW_LEAST]
	pull(2000)
	assert gui.pair.sizes() == [both - windows.MAP_LEAST, windows.MAP_LEAST] and windows.PREVIEW_LEAST < both - windows.MAP_LEAST


def test_layouts(gui, made):
	"""並べ方を切り替え、次の起動で戻す。"""
	b, stage = gui.board, gui.stage
	seen = {}
	assert gui.preview.mapTo(gui, QPoint(0, 0)).x() < b.mapTo(gui, QPoint(0, 0)).x()
	gui.through.setChecked(True)
	gui.session.select([1, 1, 1, 1], "floor")
	for i, (name, *_) in enumerate(windows.LAYOUTS):
		gui.layouts.setCurrentIndex(i)
		seen[name] = b.isVisible(), gui.preview.isVisible()
		# 小窓では、3D の上に何も重ねない
		assert gui.preview.modes.isVisibleTo(gui.preview) == gui.preview.ghost.isVisibleTo(gui.preview) == (name != "float")
	assert seen == {"both": (True, True), "map": (True, False), "preview": (False, True), "float": (True, True)}
	QTest.qWait(10)
	# 小窓は左上に出て、マウスが重なるたびに対角へ移る
	def corner():
		c = stage.geometry().center()
		return c.x() > b.width() / 2, c.y() < b.height() / 2
	assert corner() == (False, True) and stage.width() <= max(240, b.width() / 4 + 1)
	for expected in ((True, False), (False, True)):
		assert gui.childAt(b.mapTo(gui, stage.geometry().center())) is b
		QTest.mouseMove(b, stage.geometry().center())
		assert corner() == expected
	# 小窓のときも、地図にいたまま、歩くキーと、向きを変える T が効く
	facing, heading = gui.session.walker.facing, gui.session.turn
	QTest.keyClick(b, Qt.Key.Key_D)
	assert gui.session.walker.facing != facing
	gui.session.choose("floor")
	QTest.keyClick(b, Qt.Key.Key_T)
	assert gui.session.turn == heading + 1
	gui.show_display("aspect")
	placement.save(made, gui.geometry(), False, gui.widths(), gui.look())
	look = placement.load(made)[3]
	gui.show_layout("both")
	gui.restore({"halves": [600, 400]})
	assert gui.look()["halves"] == [gui.pair.sizes()[1] - gui._extra(), gui.pair.sizes()[0]] and gui.map_side.width() > gui.preview_side.width()
	gui.show_display("whole")
	gui.session.select([1, 1, 1, 1], "floor")
	assert stage.parent() is gui.preview_side and gui.preview.modes.isVisible()
	gui.restore(look)
	assert (gui.layout_name, gui.display, gui.layouts.currentIndex()) == ("float", "aspect", 3)
	gui.restore({"layout": "?", "display": 3, "halves": "x"})
	assert (gui.layout_name, gui.display) == ("float", "aspect")


def test_door_swing(gui):
	"""扉が開ききるまでは進まない。後ろ向きと横向きでは開かず、壁抜けでは開けずに通る。"""
	s, p = gui.session, gui.preview
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 2}))
	s.select([3, 3, 1, 1])
	s.walker.facing = "south"
	p.walk("back")
	s.walker.facing = "east"
	p.walk("left")
	assert s.walker.at == (3, 3) and s.walker.opened == {}
	s.walker.facing, p.instant = "north", False
	p.walk("forward")
	QTest.qWait(50)
	assert p.swing and 0 < p._openness()[(3, 3, "north")] < 1
	p.walk("forward")
	assert s.walker.at == (3, 3) and s.walker.opened == {(3, 3, "north"): 1}
	QTest.qWait(1000)
	p.walk("forward")
	assert s.walker.at == (3, 4) and s.walker.opened == {(3, 3, "north"): 1}
	QTest.qWait(400)
	p.walk("forward")
	assert s.walker.at == (3, 5) and s.walker.opened == {} and p.swing[(3, 3, "north")][0] is False
	p.instant = True
	p.stop()
	s.select([3, 3, 1, 1])
	gui.through.setChecked(True)
	p.walk("forward")
	assert s.walker.at == (3, 4) and s.walker.opened == {}


def test_door_swings_away(gui):
	"""裏の側から開けた扉は、逆向きに開き、通り抜けて閉じるまで、その向きを保つ。次に開いたときにも残る。"""
	s, p, edge = gui.session, gui.preview, (3, 3, "north")
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 2}))
	s.save()
	s.select([3, 4, 1, 1])
	s.walker.facing, p.instant = "south", False
	p.walk("forward")
	QTest.qWait(50)
	assert s.walker.opened == {edge: -1} and -1 < p._openness()[edge] < 0
	QTest.qWait(1000)
	p.walk("forward")
	assert s.walker.at == (3, 3) and p._openness() == {edge: -1}
	s.remember()
	assert views.read(s.project)["openDoors"] == [(3, 4, "south")]
	assert Session(s.root).walker.opened == {edge: -1}
	QTest.qWait(400)
	p.walk("forward")
	assert s.walker.opened == {} and -1 < p._openness()[edge] < 0


def test_controls(gui):
	"""操作方法は、スクロールできる画面に出し、出したまま歩ける。壁抜けは、フロアを開き直しても続く。"""
	button = next(w for w in gui.preview_side.findChildren(windows.QPushButton) if w.text() == "プレビューの操作方法")
	assert {w.focusPolicy() for w in (button, gui.through, gui.halt)} == {Qt.FocusPolicy.NoFocus}
	button.click()
	box = gui.controls
	assert box.isVisible() and not box.isModal()
	button.click()
	assert gui.controls is box
	box.resize(620, 300)
	QTest.qWait(20)
	assert box.area.verticalScrollBar().maximum() > 0 and box.area.widget().width() <= box.area.viewport().width()
	box.close()
	gui.through.setChecked(True)
	gui.session.open_floor(gui.session.name)
	assert gui.session.walker.ghost and gui.preview.ghost.isVisibleTo(gui.preview)
	gui.through.setChecked(False)
	assert not gui.session.walker.ghost


def test_walking_keys_on_map(gui):
	"""地図でグリッドを選んでいても、どの並べ方でも、歩くキーがすべて効く。"""
	s, b, p = gui.session, gui.board, gui.preview
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 2}))
	turns = [row[:] for row in s.floor.grid["floorTurn"]]
	for name in ("both", "map", "float"):
		gui.show_layout(name)
		click(b, 3.5, 3.5)
		assert b.hasFocus() and s.place is None and s.walker.at == (3, 3)
		s.walker.facing = "north"
		for key, at, facing in (("Left", (3, 3), "west"), ("Right", (3, 3), "north"), ("Down", (3, 2), "north"), ("Up", (3, 3), "north"), ("A", (3, 3), "west"), ("D", (3, 3), "north"),
			("S", (3, 2), "north"), ("W", (3, 3), "north"), ("Q", (2, 3), "north"), ("E", (3, 3), "north")):
			QTest.keyClick(b, getattr(Qt.Key, "Key_" + key))
			assert (s.walker.at, s.walker.facing) == (at, facing), (name, key)
		QTest.keyClick(b, Qt.Key.Key_W)
		assert s.walker.opened == {(3, 3, "north"): 1} and s.walker.at == (3, 3)
		# 離れると閉じる。地図のクリックで移ったときも同じ
		(QTest.keyClick(b, Qt.Key.Key_S) if name != "map" else click(b, 1.5, 1.5))
		assert s.walker.opened == {}
		# やめたキーは、何もしない
		for key in (Qt.Key.Key_Space, Qt.Key.Key_N, Qt.Key.Key_P):
			QTest.keyClick(b, key)
		assert not s.walker.ghost and not p.paused and s.walker.opened == {}
		p.look, s.pitch = 30.0, 20.0
		QTest.keyClick(b, Qt.Key.Key_R)
		assert (p.look, s.pitch) == (0, 0)
	assert s.floor.grid["floorTurn"] == turns
	s.select([3, 3, 1, 1], "floor")
	QTest.keyClick(b, Qt.Key.Key_T)
	assert s.floor.grid["floorTurn"][3][3] == (turns[3][3] + 1) % 4
	# プレビューで選んだ直後でも効く
	QTest.keyClick(p, Qt.Key.Key_T)
	assert s.floor.grid["floorTurn"][3][3] == (turns[3][3] + 2) % 4


def test_magnify(gui):
	"""プレビューを、マウスの位置を中心に 10 倍まで拡大する。"""
	p, stage = gui.preview, gui.stage
	bars = stage.across, stage.down
	size, spot = p.size(), QPointF(150, 120)
	def seen():
		return [(o + q) / e for o, q, e in zip(p.offset(), spot.toTuple(), p.extent())]
	assert p.part() is None and not any(x.isVisible() for x in bars) and gui.closeness.text() == "倍率 100%"
	old = seen()
	for _ in range(3):
		wheel(p, 1, spot)
		assert seen() == pytest.approx(old)
	assert p.zoom == pytest.approx(1.2 ** 3) and gui.closeness.text() == "倍率 173%" and all(x.isVisible() for x in bars)
	# バーは、プレビューと重ならない
	assert not any(x.geometry().intersects(p.geometry()) for x in bars) and p.canvas == size and p.pos() == QPoint(0, 0)
	wheel(p, 40, spot)
	assert p.zoom == 10 and seen() == pytest.approx(old)
	left, top, w, h = p.part()
	assert w / h == pytest.approx(p.width() / p.height() * size.height() / size.width())
	stage.down.setValue(stage.down.maximum())
	stage.across.setValue(0)
	assert p.offset() == pytest.approx((0, p.room()[1]), abs=1) and p.part()[1] + p.part()[3] == pytest.approx(1)
	gui.show_display("aspect")
	assert p.zoom == 10 and p.canvas.width() / p.canvas.height() == pytest.approx(16 / 9, abs=.02)
	wheel(p, -40, spot)
	assert p.zoom == 1 and p.part() is None and p.offset() == (0, 0) and p.size() == p.canvas and not any(x.isVisible() for x in bars)
	# 小窓では、拡大を操作できないため、全体に戻す
	wheel(p, 3, spot)
	gui.show_layout("float")
	assert p.zoom == 1 and not any(x.isVisible() for x in bars)


def test_retreat(gui):
	"""100% からホイールを下へ回すと、カメラを 5m まで下げる。上へ回すと、戻ってから拡大する。ホイールのクリックでは、向きを変えずに戻す。"""
	p, s, spot = gui.preview, gui.session, QPointF(150, 120)
	p.look, s.pitch = 12.0, -20.0
	wheel(p, -1, spot)
	assert (p.back, p.zoom) == (.5, 1) and gui.closeness.text() == "後退 0.5 m"
	wheel(p, -40, spot)
	assert (p.back, p.zoom) == (5, 1)
	wheel(p, 9, spot)
	assert (p.back, p.zoom) == (.5, 1)
	wheel(p, 1, spot)
	assert (p.back, p.zoom) == (0, 1) and gui.closeness.text() == "倍率 100%"
	wheel(p, 1, spot)
	assert (p.back, p.zoom) == (0, 1.2)
	# 拡大から縮小して 100% に着いた回では、下げない
	wheel(p, -5, spot)
	assert (p.back, p.zoom) == (0, 1)
	wheel(p, -3, spot)
	def twice(button):
		# QTest のダブルクリックは、最後のボタンを離す操作を含まない
		QTest.mouseDClick(p, button, pos=QPoint(100, 100))
		QTest.mouseRelease(p, button, pos=QPoint(100, 100))
	def middle(x=0):
		QTest.mousePress(p, MIDDLE, pos=QPoint(100, 100))
		QTest.mouseMove(p, QPoint(100 + x, 100))
		QTest.mouseRelease(p, MIDDLE, pos=QPoint(100 + x, 100))
	twice(LEFT)
	twice(RIGHT)
	middle(30)
	assert p.back == 1.5
	middle()
	assert p.back == 0 and (p.look, s.pitch) == (12, -20) and p.grip is None
	wheel(p, 6, spot)
	twice(LEFT)
	twice(RIGHT)
	middle(30)
	assert p.zoom > 2
	middle()
	assert (p.back, p.zoom, p.offset()) == (0, 1, (0, 0)) and (p.look, s.pitch) == (12, -20) and gui.closeness.text() == "倍率 100%"
	# 元の位置にあるときは、水平にして、地図の向きに合わせる
	middle(30)
	assert (p.look, s.pitch) == (12, -20)
	facing = s.walker.facing
	middle()
	assert (p.look, s.pitch, s.walker.facing) == (0, 0, facing)
	wheel(p, -3, spot)
	gui.show_layout("float")
	assert p.back == 0


def test_preview_mouse(gui):
	"""右ドラッグで見回す。拡大しているときは、右ドラッグで画像を動かし、左ドラッグで見回す。"""
	p, s = gui.preview, gui.session
	def pull(button, x, y):
		QTest.mousePress(p, button, pos=QPoint(100, 100))
		QTest.mouseMove(p, QPoint(100 + x, 100 + y))
		shape = p.cursor().shape()
		QTest.mouseRelease(p, button, pos=QPoint(100 + x, 100 + y))
		assert p.cursor().shape() == Qt.CursorShape.ArrowCursor
		return shape == Qt.CursorShape.ClosedHandCursor
	for button in (LEFT, MIDDLE):
		assert not pull(button, 40, 20) and (p.look, s.pitch, p.offset()) == (0, 0, (0, 0))
	assert not pull(RIGHT, 40, 20) and (p.look, s.pitch) == (10, -5)
	# カメラを下げている間も、100% と同じ
	p.retreat(2)
	assert not pull(RIGHT, -40, -20) and (p.look, s.pitch) == (0, 0) and p.back == 2
	p.retreat(0)
	pull(RIGHT, 40, 20)
	p.magnify(4)
	p.scroll_to(200, 200)
	assert pull(RIGHT, 40, 20) and p.offset() == pytest.approx((160, 180)) and (p.look, s.pitch) == (10, -5)
	assert pull(RIGHT, 5000, 5000) and p.offset() == (0, 0)
	assert not pull(LEFT, 40, 20) and (p.look, s.pitch) == (12.5, -6.25)


def test_click_preview(gui, monkeypatch):
	"""動かさずに離したときだけ選ぶ。少しでも見回したときは選ばない。"""
	p, s = gui.preview, gui.session
	spots = []
	monkeypatch.setattr(p, "pick", lambda pos: spots.append(pos.toTuple()))
	def pull(button, x):
		QTest.mousePress(p, button, pos=QPoint(100, 100))
		QTest.mouseMove(p, QPoint(100 + x, 100))
		QTest.mouseRelease(p, button, pos=QPoint(100 + x, 100))
	pull(LEFT, 2)
	assert spots == [(102, 100)] and p.look == 0
	pull(LEFT, 30)
	assert len(spots) == 1 and p.look == 0
	# 右クリックは選択の解除、右ドラッグは見回すだけ
	s.select([3, 3, 1, 1], "floor")
	pull(RIGHT, 30)
	assert s.place == "floor" and p.look == 7.5
	pull(RIGHT, 2)
	assert s.rect is None and len(spots) == 1 and p.look == 7.5


def test_facing_follows(gui):
	"""見回すと、プレイヤーの向きが、カメラに最も近い方角になる。カメラの方向は変えない。"""
	p, s = gui.preview, gui.session
	assert s.walker.facing == "north"
	p.look = 40.0
	turned = []
	s.moved.connect(lambda: turned.append(s.walker.facing))
	for x in (16, 24):
		QTest.mousePress(p, RIGHT, pos=QPoint(100, 100))
		QTest.mouseMove(p, QPoint(100 + x, 100))
		QTest.mouseRelease(p, RIGHT, pos=QPoint(100 + x, 100))
	assert turned == ["east"] and p.look == -40 and p._aim()[1] % 360 == 50


def test_full_cell(gui, monkeypatch):
	"""置物の数と最大数を示し、いっぱいなら赤くし、追加を断って警告する。"""
	s, panel, told = gui.session, gui.selection, []
	monkeypatch.setattr(gui, "warn", lambda title, text: told.append(text))
	most = s.project.crowd
	s.edit(*[("prop add", {"at": [2, 2], "slot": 0, "anchor": "floor"})] * (most - 1))
	s.select([2, 2, 1, 1], "floor")
	assert (panel.count.text(), panel.most.text()) == (str(most - 1), f"/ {most}") and not panel.count.styleSheet()
	assert s.edit(("prop add", {"at": [2, 2], "slot": 0, "anchor": "floor"}))
	assert panel.count.text() == str(most) and theme.color("full") in panel.count.styleSheet()
	assert s.edit(("prop add", {"at": [2, 2], "slot": 0, "anchor": "floor"})) is None
	QTest.qWait(10)
	assert len(told) == 1 and "最大数" in told[0] and len(s.props_at(2, 2)) == most


def test_take(gui):
	"""プレビューで選んだものを、現在地を変えずに地図でも選び、見える所まで地図を動かす。"""
	p, s, b = gui.preview, gui.session, gui.board
	s.edit(("prop add", {"at": [5, 5], "slot": 0}), ("prop add", {"at": [5, 5], "slot": 1}))
	p.scene = types.SimpleNamespace(layout=arrange.Layout(s.view), stage=types.SimpleNamespace(distance=10), move=lambda cell: None, playing=False, changing=False)
	s.select([1, 1, 1, 1])
	wheel(b, 40)
	b.scroll_to(0, b.room()[1])
	p.take((6, 6, arrange.NUMBERS["ceiling"]))
	assert (s.rect, s.place, s.prop, s.walker.at) == ([6, 6, 1, 1], "ceiling", None, (1, 1))
	assert QRectF(b.rect()).contains(b.screen(6.5, 6.5)) and p._spot() == (6, 6, arrange.NUMBERS["ceiling"])
	p.take((5, 5, arrange.PROP + 1))
	assert (s.rect, s.prop, s.walker.at) == ([5, 5, 1, 1], 1, (1, 1)) and p._spot() == (5, 5, arrange.PROP + 1)
	# 向きを変えても手放さず、歩くと目の前の面へ移る。付いてきただけのものは囲まない
	QTest.keyClick(p, Qt.Key.Key_D)
	assert s.prop == 1 and s.marked
	QTest.keyClick(p, Qt.Key.Key_W)
	assert (s.rect, s.place, s.prop) == ([2, 1, 1, 1], "east", None) and p._spot() is None
	# 使わないグリッドの地面と、何もない所では解除する
	for spot in ((9, 9, 0), (-3, 2, 0), None):
		s.select([1, 1, 1, 1], "floor")
		p.take(spot)
		assert s.rect is None
	p.scene = None


def test_placing_does_not_select(gui, twin):
	"""壁から環境までの道具は、上書きするだけで、選んであるものを変えない。0 番では消し、付いている置物も消す。"""
	s, b = gui.session, gui.board
	s.edit(("prop add", {"at": [2, 2], "slot": 0}), ("wall", {"faces": [[2, 2, "north"]], "slot": 1}), ("prop add", {"at": [2, 2], "slot": 1, "anchor": "north"}), ("prop add", {"at": [2, 3], "slot": 1, "anchor": "south"}))
	for tool, numbers, spot, read in (
		("wall", (4, 2, 0), (2.5, 2.95), lambda: s.floor.grid["north"][2][2]), ("floor", (2, 1, 0), (2.5, 2.5), lambda: s.floor.grid["floor"][2][2]),
		("ceiling", (1, 0), (2.5, 2.5), lambda: s.floor.grid["ceiling"][2][2]), ("pillar", (1, 0), (2.05, 2.05), lambda: s.floor.grid["pillarSW"][2][2]), ("zone", (1, 0), (2.5, 2.5), lambda: s.floor.grid["zone"][2][2])):
		s.choose(tool)
		s.select([5, 5, 1, 1], "floor")
		for n in numbers:
			s.choose(tool, n)
			click(b, *spot)
			assert read() == n and (s.rect, s.place, s.prop) == ([5, 5, 1, 1], "floor", None), (tool, n)
		if tool == "wall":
			assert [p["anchor"] for p in s.floor.props] == ["floor"]
	assert s.floor.props == [] and gui.failures == []


def test_stairs_tool(gui, twin):
	"""階段は、クリックで置き換え、「なし」で消す。プレビューのボタンでは、その場で回す。置物の一覧には出ない。"""
	s, b, bar = gui.session, gui.board, gui.preview.modes
	s.edit(("ceiling", {"rect": [1, 1, 6, 6], "slot": 1}))
	twin("ceiling", "f", "--rect", "1,1,6,6", "--slot", 1)
	def listed():
		return [gui.slots.list.item(i).data(windows_role) for i in range(gui.slots.list.count())]
	from dungeon_floor_master.gui.panels import ROLE as windows_role
	s.choose("prop")
	assert 2 not in listed() and 0 in listed()
	s.choose("stairs", 2)
	assert listed() == [-1, 2]
	s.select([5, 5, 1, 1], "floor")
	for turn, way in ((0, "north"), (1, "east")):
		s.turn = turn
		click(b, 3.5, 3.5)
		twin("stairs", "add", "f", "3,3", "--slot", 2, "--direction", way, "--no-walls")
		assert len(s.floor.props) == 1 and s.rect == [5, 5, 1, 1]
	same(gui, twin)
	s.pick(s.floor.props[0]["id"])
	assert [w.isVisibleTo(gui.preview) for w in (*bar.modes.values(), *bar.spins, bar.delete)] == [False] * 3 + [True] * 3
	bar.spins[1].click()
	twin("stairs", "turn", "f", "3,3", "--no-walls")
	assert s.floor.props[0]["rotation"] == 180
	bar.spins[0].click()
	bar.spins[0].click()
	twin("stairs", "turn", "f", "3,3", "--steps", -2, "--no-walls")
	same(gui, twin)
	assert s.floor.props[0]["rotation"] == 0
	# 消した後に、同じグリッドの別の置物へ選択が移らない
	s.edit(("prop add", {"at": [3, 3], "slot": 0}))
	twin("prop", "add", "f", "3,3", "--slot", 0)
	bar.delete.click()
	twin("stairs", "remove", "f", "3,3")
	assert s.prop is None and not bar.isVisibleTo(gui.preview) and len(s.floor.props) == 1
	same(gui, twin)
	s.undo()
	s.choose("stairs", -1)
	click(b, 3.5, 3.5)
	click(b, 4.5, 3.5)
	same(gui, twin)


def test_selection_colors(gui):
	"""パーツを選んでいないグリッドと範囲は水色、動かせないものは紫、動かせる置物はオレンジで囲む。"""
	s, b = gui.session, gui.board
	s.edit(("prop add", {"at": [5, 5], "slot": 0, "anchor": "floor"}))
	def edge():
		b.mouse = None
		b.repaint()
		box = b._box(s.rect)
		ratio = b.devicePixelRatioF()
		# 線の縁は背景と混ざるため、前後の画素も集める
		image, x, y = b.grab().toImage(), round((box.left() + 5) * ratio), round(box.top() * ratio)
		return {image.pixelColor(x, y + d).name() for d in (-1, 0, 1)}
	for given, color in ((([3, 3, 1, 1],), "#00a8f0"), (([3, 3, 2, 2],), "#00a8f0"), (([3, 3, 1, 1], "floor"), "#8a4fe0"), (([5, 5, 1, 1], None, 0), "#ffa000")):
		s.select(*given)
		assert color in edge(), given


def test_aim_from_map(gui):
	"""地図のクリックで空間か置物を選んだときだけ、そちらへ視線を向ける。範囲と、置物の移動では向けない。"""
	s, b, p = gui.session, gui.board, gui.preview
	s.edit(("prop add", {"at": [5, 5], "slot": 0, "anchor": "floor", "offset": [1, 0, 1]}))
	# 空間では、視線を水平にし、左右も地図の向きに合わせる
	s.pitch, p.look = -30.0, 20.0
	click(b, 3.5, 3.5)
	assert s.place is None and s.walker.at == (3, 3) and (s.pitch, p.look, s.walker.facing) == (0, 0, "north")
	drag(b, (1.5, 1.5), (3.5, 3.5))
	assert s.rect == [1, 1, 3, 3] and (s.pitch, p.look) == (0, 0)
	s.choose("prop", 0)
	click(b, 5.7, 5.7)
	assert s.prop == 0 and s.pitch < 0 and abs(p.look) == 45
	s.pitch = p.look = 0
	drag(b, (5.7, 5.7), (5.4, 5.6))
	assert s.floor.props[0]["offset"] != [1, 0, 1] and (s.pitch, p.look) == (0, 0)
	p.scene = None


def test_exchange(gui):
	"""一覧の中でドラッグすると、同じ種類のパーツの番号を入れ替える。"""
	s, box = gui.session, gui.slots.list
	s.choose("wall", 1)

	def row(number):
		return next(box.item(i) for i in range(box.count()) if box.item(i).data(panels.ROLE) == number)

	def carry(a, b, tool=None, drop=True):
		"""a を b へドラッグする。落とせるかを返す。"""
		data = box.mimeData([row(a)])
		if tool:
			data.setData(CARRY, f"{os.getpid()} {tool} {a}".encode())
		box.scrollToItem(row(b))
		at = QPointF(box.visualItemRect(row(b)).center())
		both, keys = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, (Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
		QApplication.sendEvent(box.viewport(), QDragEnterEvent(at.toPoint(), both, data, *keys))
		move = QDragMoveEvent(at.toPoint(), both, data, *keys)
		QApplication.sendEvent(box.viewport(), move)
		assert (box.over is row(b)) == move.isAccepted()
		box.viewport().grab()
		if not drop:
			QApplication.sendEvent(box.viewport(), QDragLeaveEvent())
		elif move.isAccepted():
			assert move.dropAction() == Qt.DropAction.MoveAction
			QApplication.sendEvent(box.viewport(), QDropEvent(at, both, data, *keys))
		assert box.over is None or not move.isAccepted()
		return move.isAccepted()

	numbers = [box.item(i).data(panels.ROLE) for i in range(box.count())]
	a, b = numbers[1], numbers[2]
	before, faces, steps = [dict(e) if e else e for e in s.floor.slots["wall"]], [bytes(r) for r in s.floor.grid["north"]], len(s.steps)
	assert carry(a, b)
	s.flush()
	assert s.floor.slot("wall", b) == before[a] and s.floor.slot("wall", a) == before[b] and len(s.steps) == steps + 1
	# マップの番号も直り、選択は、ドラッグしたパーツに付いていく
	assert [bytes(r) for r in s.floor.grid["north"]] == [r.translate(bytes({a: b, b: a}.get(i, i) for i in range(256))) for r in faces]
	assert s.numbers["wall"] == b and box.currentItem().data(panels.ROLE) == b
	s.undo()
	assert s.floor.slot("wall", a) == before[a]
	# 自分自身、0 番、途中で変わった道具では、入れ替えない。外へ出ると、印を消す
	steps = s.at
	assert not carry(a, a) and not carry(a, 0) and not carry(0, a) and not carry(a, b, "floor") and carry(a, b, drop=False)
	assert s.at == steps and box.over is None
	s.choose("zone", 0)
	# 環境は、基本の 0 番も入れ替えられる
	ids, last = ["base", "altar"], 1
	cells = [(x, y) for y in range(s.floor.height) for x in range(s.floor.width) if s.floor.used(x, y) and s.floor.grid["zone"][y][x] == 0]
	assert carry(0, last) and s.floor.environments == ids[::-1]
	assert cells and all(s.floor.grid["zone"][y][x] == last for x, y in cells) and s.numbers["zone"] == last
	# 置物は 0 番も入れ替えられる
	s.choose("prop")
	numbers = [box.item(i).data(panels.ROLE) for i in range(box.count())]
	a, b = numbers[:2]
	entries = s.floor.slot("prop", a), s.floor.slot("prop", b)
	assert carry(a, b) and (s.floor.slot("prop", b), s.floor.slot("prop", a)) == entries


def test_swap(gui, twin):
	"""一覧からのドラッグでは、道具と同じ種類のパーツだけを交換できる。向きは変えない。0 番と「なし」では消す。"""
	s = gui.session
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 1}), ("ground", {"rect": [3, 3, 1, 1], "slot": 1, "turn": 3}), ("ceiling", {"rect": [3, 3, 1, 1], "slot": 1}), ("pillar", {"corner": [4, 4], "slot": 1}),
		("stairs add", {"at": [5, 5], "slot": 2, "direction": "west", "noWalls": True}), ("prop add", {"at": [2, 2], "slot": 0}))
	stairs = next(i for i, p in enumerate(s.floor.props) if p["at"] == [5, 5])
	spots = {"wall": (3, 3, "north"), "floor": (3, 3, "floor"), "ceiling": (3, 3, "ceiling"), "pillar": (3, 3, "pillarNE"), "stairs": (5, 5, None, stairs), "prop": (2, 2, None, 1 - stairs)}
	for tool in NAMES:
		s.choose(tool)
		assert [k for k, v in spots.items() if s.swappable(*v)] == ([tool] if tool in ("wall", "floor", "ceiling", "pillar", "stairs") else []), tool
	s.choose("wall")
	assert not s.swappable(3, 3, "south") and not s.swappable(9, 9, "north") and not s.swappable(20, 3, "north")
	def swap(tool, number):
		s.choose(tool)
		s.swap(number, *spots[tool])
	count = len(s.steps)
	for tool in ("wall", "floor", "ceiling", "pillar"):
		if tool != "pillar":
			swap(tool, 1)
	assert len(s.steps) == count
	swap("wall", 4)
	assert s.floor.grid["north"][3][3] == s.floor.grid["south"][4][3] == 4
	s.one_side = True
	swap("wall", 1)
	assert (s.floor.grid["north"][3][3], s.floor.grid["south"][4][3]) == (1, 4)
	s.one_side = False
	swap("floor", 2)
	assert (s.floor.grid["floor"][3][3], s.floor.grid["floorTurn"][3][3]) == (2, 3)
	swap("ceiling", 0)
	swap("pillar", 0)
	assert s.floor.grid["ceiling"][3][3] == 0 and all(s.floor.grid[p][y][x] == 0 for p, x, y in (("pillarNE", 3, 3), ("pillarSW", 4, 4)))
	assert s.command("slot", "set", "f", "prop", 3, "test_set/stairs_up_b") is not None
	turned = s.floor.props[stairs]["rotation"]
	swap("stairs", 3)
	found = next((i, p) for i, p in enumerate(s.floor.props) if p["at"] == [5, 5])
	assert found[1]["slot"] == 3 and found[1]["rotation"] == turned and s.floor.grid["north"][5][5] == 0
	s.choose("stairs")
	s.swap(-1, 5, 5, None, found[0])
	assert (5, 5) not in s.view.stairs() and s.floor.grid["ceiling"][5][5] == 1


def test_work_keeps_choice(gui, ok):
	"""AI の作業が始まっても、AI への指示で使う「選んでいるもの」は残す。"""
	s = gui.session
	s.choose("wall")
	s.select([2, 2, 1, 1], "floor")
	ok("work", "begin", "直す")
	s.poll()
	assert s.tool == "select" and (s.rect, s.place) == ([2, 2, 1, 1], "floor")
	ok("work", "end")
	s.poll()


def test_area_buttons(gui, twin):
	"""範囲をまとめて変えるボタンは、「空間」の「選択」の間、地図の下に出す。範囲を選んでいるときだけ使える。"""
	s, b = gui.session, gui.board
	bar = b.clips
	buttons = {w.text(): w for w in bar.area}
	assert list(buttons) == ["左へ90度", "右へ90度", "東西反転", "北南反転", "周りを壁で囲む", "柱を自動で置く…", "壁を混ぜる…", "床を混ぜる…", "天井を混ぜる…", "床の属性と動き…"]
	assert not {*buttons} & {w.text() for w in gui.selection.findChildren(windows.QPushButton)}
	def able():
		found = {w.isEnabled() for w in bar.area}
		assert len(found) == 1
		return bar.isVisible() and found.pop()
	s.choose("select")
	s.deselect()
	assert bar.isVisible() and not able() and not gui.right.isVisible()
	s.select([1, 1, 3, 2])
	assert able() and not gui.right.isVisible()
	b.copy()
	assert not able()
	b.uncopy()
	assert able()
	buttons["左へ90度"].click()
	twin("copy", "f", "--rect", "1,1,3,2", "--to", "1,1", "--rotate", 270)
	twin("cell", "f", "--rect", "3,1,1,2", "--use", "off")
	same(gui, twin)
	assert s.rect == [1, 1, 2, 3]
	for text, flip in (("東西反転", "x"), ("北南反転", "y")):
		buttons[text].click()
		twin("copy", "f", "--rect", "1,1,2,3", "--to", "1,1", "--flip", flip)
	same(gui, twin)
	s.select([1, 1, 1, 1], "floor")
	assert able() and gui.right.isVisible() and gui.selection.face.isVisible()
	s.choose("wall")
	assert s.rect == [1, 1, 1, 1] and not bar.isVisible() and gui.right.isVisible()


def test_area_buttons_wrap(gui):
	"""地図が狭いと、ボタンを折り返す。すき間は地図として押せ、最も下のグリッドも隠れない。"""
	b = gui.board
	bar = b.clips
	gui.session.choose("select")
	def rows():
		return len({w.y() for w in (bar.copy, bar.paste, *bar.area)})
	wide = rows()
	b.resize(400, 600)
	assert rows() > wide and all(bar.rect().contains(w.geometry()) for w in (bar.copy, bar.paste, *bar.area))
	assert b.screen(0, 0).y() <= bar.y() and b.foot() > bar.height()
	last = bar.area[-1].geometry()
	assert bar.width() - last.right() > 20 and b.childAt(bar.pos() + last.topRight() + QPoint(15, 5)) is None and b.childAt(bar.pos() + last.center()) is bar.area[-1]
	gui.session.choose("wall")
	assert b.foot() < bar.height()


def test_chosen_text(gui):
	"""地図の上に、選んでいる位置を示す。範囲は、ドラッグを始めたグリッドから、今のグリッドの順に示す。"""
	s, b, label = gui.session, gui.board, gui.chosen
	s.choose("select")
	click(b, 3.5, 2.5)
	assert label.text() == "選択位置( 3, 2 )"
	QTest.mousePress(b, LEFT, pos=at(b, 5.5, 4.5))
	assert label.text() == "選択位置( 5, 4 )"
	QTest.mouseMove(b, at(b, 4.5, 2.5))
	assert label.text() == "選択範囲( 5, 4 ) - ( 4, 2 ) [ 2, 3 ]"
	QTest.mouseMove(b, at(b, 2.5, 6.5))
	QTest.mouseRelease(b, LEFT, pos=at(b, 2.5, 6.5))
	assert s.rect == [2, 4, 4, 3] and label.text() == "選択範囲( 5, 4 ) - ( 2, 6 ) [ 4, 3 ]"
	b.copy()
	b.uncopy()
	assert label.text() == "選択範囲( 5, 4 ) - ( 2, 6 ) [ 4, 3 ]"
	b.transform(90)
	assert label.text() == "選択範囲( 2, 4 ) - ( 4, 7 ) [ 3, 4 ]"
	# 途中でやめると、前に選んだものに戻す
	QTest.mousePress(b, LEFT, pos=at(b, 1.5, 1.5))
	QTest.mouseMove(b, at(b, 2.5, 2.5))
	QTest.keyClick(b, Qt.Key.Key_Escape)
	assert label.text() == "選択範囲( 2, 4 ) - ( 4, 7 ) [ 3, 4 ]"
	QTest.mouseRelease(b, LEFT, pos=at(b, 2.5, 2.5))
	s.choose("wall")
	assert label.text() == ""


def test_floor_faces(gui, monkeypatch):
	"""範囲の床には、属性と動きだけを指定できる。メニューの同じ操作は、選んだ壁だけに効く。"""
	s, seen = gui.session, []
	monkeypatch.setattr(dialogs.OperationDialog, "exec", lambda box: seen.append(box))
	s.choose("select")
	s.select([1, 1, 2, 2])
	next(w for w in gui.board.clips.area if w.text() == "床の属性と動き…").click()
	box = seen.pop()
	assert list(box.fields) == ["rect", "animation", "attributes", "unset"] and "通行" not in box.windowTitle()
	box.fields["attributes"][1].setText("damage=3")
	box.accept()
	assert s.floor.faces == {(x, y, "floor"): {"attributes": {"damage": 3}} for x in (1, 2) for y in (1, 2)}
	s.undo()
	s.edit(("wall", {"faces": [[1, 1, "north"]], "slot": 1}))
	s.select([1, 1, 1, 1], "north")
	gui.operate("face set")
	box = seen.pop()
	box.fields["passable"][1].setChecked(True)
	box.accept()
	assert s.floor.faces == {(1, 1, "north"): {"passable": True}}


def test_deselect(gui, ok, monkeypatch):
	"""何もないグリッドのクリックと Escape で、選択を解除する。解除した後も、ほかの操作は落ちない。"""
	s, b, p = gui.session, gui.board, gui.preview
	for spot in ((9.5, 9.5), (13, 5), (-.3, 3.5)):
		click(b, 3.5, 3.5)
		assert s.rect == [3, 3, 1, 1]
		click(b, *spot)
		assert (s.rect, s.place, s.prop) == (None, None, None) and s.walker.at == (3, 3)
	assert not gui.right.isVisible()
	for w in (b, p):
		click(b, 3.5, 3.5)
		QTest.keyClick(w, Qt.Key.Key_Escape)
		assert s.rect is None
	# 途中の操作があれば、それだけをやめる
	click(b, 3.5, 3.5)
	b.copy()
	QTest.keyClick(b, Qt.Key.Key_Escape)
	assert b.paste is None and s.rect == [3, 3, 1, 1]
	QTest.keyClick(b, Qt.Key.Key_Escape)
	before = s.floor.to_json()
	for key in (Qt.Key.Key_W, Qt.Key.Key_D, Qt.Key.Key_R, Qt.Key.Key_T, Qt.Key.Key_Delete):
		QTest.keyClick(b, key)
	b.copy()
	b.transform(90)
	b.grab()
	assert s.rect is None and s.floor.to_json() == before
	shown = []
	monkeypatch.setattr(windows, "OperationDialog", lambda *a, **v: shown.append(v) or types.SimpleNamespace(exec=lambda: None))
	gui.operate("ground mix")
	assert shown[0]["rect"] == [*s.walker.at, 1, 1]
	s.edit(("cell", {"rect": [8, 8, 1, 1], "use": True}))
	assert s.rect is None
	s.remember()
	assert ok("view")["selected"] is None
	# ドラッグでは、使わないグリッドだけの範囲も選べる
	drag(b, (8.5, 1.5), (10.5, 3.5))
	assert s.rect == [8, 1, 3, 3]


def test_aspect(gui, twin):
	"""アスペクト比維持では、プロジェクトの縦横比で中央に置く。設定はコマンドと同じファイルになる。"""
	view, stage = gui.preview, gui.stage
	assert view.geometry() == stage.rect()
	assert gui.whole.isChecked() and gui.whole_action.isChecked()
	gui.whole.click()
	assert gui.display == "aspect" and not gui.whole_action.isChecked()
	assert view.width() / view.height() == pytest.approx(16 / 9, abs=.02)
	# メニューとチェックボックスは、同じ状態を示す
	gui.whole_action.trigger()
	assert gui.display == "whole" and gui.whole.isChecked() and view.geometry() == stage.rect()
	gui.whole_action.trigger()
	assert gui.display == "aspect" and not gui.whole.isChecked()
	dialog = dialogs.PreviewDialog(gui, gui.session)
	dialog.width_box.setValue(600)
	dialog.height_box.setValue(1200)
	dialog.angle.setValue(72.5)
	assert dialog.ratio.text().startswith("1:2")
	dialog.accept()
	assert view.width() / view.height() == pytest.approx(.5, abs=.01)
	assert abs(view.geometry().center().x() - stage.rect().center().x()) <= 1
	twin("project", "preview", "--size", "600x1200", "--fov", 72.5)
	same(gui, twin)


def test_large_floor_speed(gui, ok):
	"""上限の大きさでも、1 回の編集の計算と地図の描き直しが 0.2 秒に収まる。"""
	s = gui.session
	s.command("floor", "new", "big", "--size", "128,128", "--slots-from", "f")
	s.open_floor("floor_002")
	s.edit(("cell", {"rect": [0, 0, 128, 128], "use": True}))
	s.edit(("wall", {"around": [0, 0, 128, 128], "slot": 1}))
	s.flush()
	gui.board.fit()
	times = []
	for i in range(3):
		began = time.perf_counter()
		s.edit(("wall", {"faces": [[9, 9 + i, "north"]], "slot": 1}))
		gui.board._layer()
		times.append(time.perf_counter() - began)
		s.flush()
	assert min(times) < .2, times


SCREEN = """
import json, sys, time
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from dungeon_floor_master.gui.preview import surface
from dungeon_floor_master.gui.session import Session
from dungeon_floor_master.gui.window import MainWindow
surface()
app = QApplication([])
session = Session(sys.argv[1])
failed = []
session.failed.connect(failed.append)
window = MainWindow(session)
window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
window.resize(1200, 700)
window._choose = lambda *a: 1
window.show()
QTest.qWait(100)
view = window.preview
if view.renderer is None:
	print(json.dumps(None)); sys.exit()
def shot():
	image = view.grabFramebuffer().convertToFormat(QImage.Format.Format_RGB888)
	return np.frombuffer(image.constBits(), "u1").reshape(image.height(), image.bytesPerLine())[:, :image.width() * 3].copy()
view.instant = True
session.select([3, 3, 1, 1])
a = shot()
session.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 1}))
b = shot()
session.undo()
c = shot()
session.flush()
view.scene = None
d = shot()
# クリックした所の壁を選び、地図の選択と線に反映する
QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=view.rect().center())
chosen = [session.rect, session.place]
e = shot()
session.deselect()
f = shot()
window.close()
print(json.dumps([int((a != b).sum()), int((a != c).sum()), int((a != d).sum()), len(np.unique(a)), failed, chosen, int((d != e).sum()), int((d != f).sum())]))
"""


def test_screen(made):
	"""編集がプレビューに反映され、部分的な展開し直しが、全体を作り直した画像と一致する。"""
	env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
	env.update(PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8")
	run = subprocess.run([sys.executable, "-c", SCREEN, str(made)], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
	assert run.returncode == 0, run.stderr
	found = json.loads(run.stdout.splitlines()[-1])
	if found is None:
		pytest.skip("画面側の OpenGL を使えない")
	changed, back, rebuilt, colors, failed, chosen, outlined, cleared = found
	assert chosen == [[3, 6, 1, 1], "north"] and outlined > 1000 and cleared == 0
	assert changed > 1000 and back == rebuilt == 0 and colors > 10 and failed == []


def test_help(gui, monkeypatch):
	"""説明書を開く。場所は、ツールのフォルダから求める。"""
	opened = []
	monkeypatch.setattr("dungeon_floor_master.gui.window.QDesktopServices.openUrl", lambda url: opened.append(url.toLocalFile()) or True)
	shown = []
	monkeypatch.setattr(helps.AboutDialog, "exec", lambda dialog: shown.append(dialog))
	menu = next(a.menu() for a in gui.menuBar().actions() if a.text() == "ヘルプ")
	assert [a.text() for a in menu.actions()] == ["このソフトウェアについて", "", "マニュアル", "リリースノート", "", "プレビューの操作方法…"]
	for action in menu.actions():
		if action.isEnabled() and not action.isSeparator():
			action.trigger()
	assert [p.rsplit("/", 2)[-2] for p in opened] == ["Manual", "ReleaseNote"]
	texts = [w.text() for w in shown[0].findChildren(QLabel)]
	assert len(shown) == 1 and {"DungeonFloorMaster", f"Version {__version__}", "DS-Works", "MIT", "Copyright (c) 2026 DS-Works"} <= {*texts} and not tips.missing(shown[0])


def test_license(gui, monkeypatch, tmp_path):
	"""ライセンスの全文を、日本語訳と英語の原文で示す。"""
	opened = []
	monkeypatch.setattr(helps.LicenseDialog, "exec", lambda dialog: opened.append(dialog))
	helps.AboutDialog(gui).full.click()
	tabs = opened[0].tabs
	assert [tabs.tabText(i) for i in range(tabs.count())] == ["日本語（参考訳）", "English"] and not tips.missing(opened[0])
	japanese, english = (tabs.widget(i).toPlainText() for i in range(2))
	assert "無償で許可" in japanese and "Permission is hereby granted" in english and all(helps.RIGHTS in t for t in (japanese, english))
	# ファイルがなくても、画面は開ける
	monkeypatch.setattr(helps, "ROOT", tmp_path)
	assert "読み込めません" in helps.LicenseDialog(gui).tabs.widget(0).toPlainText()


def test_open_given_folder(gui, monkeypatch):
	"""dfm-gui.bat へドラッグしたフォルダを開く。"""
	from dungeon_floor_master.gui import __main__ as entry
	asked = []

	def begin(given, minutes):
		asked.append(given)
	monkeypatch.setattr(entry, "begin", begin)
	monkeypatch.setattr(entry, "QApplication", lambda args: QApplication.instance())
	monkeypatch.setattr(entry, "prepare", lambda *_: None)
	for args in (["here"], ["--project", "there"], []):
		assert entry.main(args) == 0
	assert asked == ["here", "there", None]


def test_daytime(gui, made):
	"""ゲームの時刻に従う環境は、プレビューの時間帯で切り替わる。DungeonModelMaster で環境を変えて書き出すと、すぐに反映する。"""
	s = gui.session
	parts = made.parent / "sets/output/test_set"
	air(parts, "base", "name=庭", "time=clock", "fog.end=20")
	s.poll()
	assert gui.settings.air.itemText(0) == "庭" and environment.values(s.floor, s.project.parts)[0]["fog"]["end"] == 20
	gui.clock.setCurrentIndex(gui.clock.findData("night"))
	gui.clock.activated.emit(gui.clock.currentIndex())
	assert s.clock == "night"


#-----------------------------------------------------------
# 空間の道具

def test_clips(gui, twin):
	"""コピーすると、同じ所に黄色い枠を出し、枠をドラッグして、続けて貼り付けられる。使えるボタンは、常にどちらか一方。"""
	s, b = gui.session, gui.board
	bar = b.clips
	def able():
		return [w.isEnabled() for w in (bar.copy, bar.paste)]
	def right():
		QTest.mouseClick(b, RIGHT, pos=at(b, 10.5, 7.5))
	def color(u, v):
		"""枠の上の辺の色。線の縁は背景と混ざるため、前後の画素も集める。"""
		p, ratio, image = b.screen(u, v), b.devicePixelRatioF(), b.grab().toImage()
		return {image.pixelColor(round(p.x() * ratio), round(p.y() * ratio) + d).name() for d in range(-2, 5)}
	s.deselect()
	assert bar.isVisible() and able() == [False, False] and "範囲を選んでいない" in tips.message(bar.copy)
	drag(b, (1.5, 1.5), (2.5, 2.5))
	assert able() == [True, False] and "まだコピーしていない" in tips.message(bar.paste) and "#00a8f0" in color(1.5, 3)
	right()
	assert s.rect is None and able() == [False, False]
	drag(b, (1.5, 1.5), (2.5, 2.5))
	bar.copy.click()
	assert able() == [False, True] and b._target() == [1, 1, 2, 2] and "#ffd400" in color(1.5, 3)
	# 右クリックで、範囲を選んだ状態に戻る
	right()
	assert b.paste is None and s.rect == [1, 1, 2, 2] and able() == [True, False]
	bar.copy.click()
	# 枠の外のドラッグでは動かず、フロアの外へは出ない
	drag(b, (6.5, 6.5), (8.5, 6.5))
	assert b._target() == [1, 1, 2, 2]
	drag(b, (2.5, 2.5), (9.5, 5.5))
	assert b._target() == [8, 4, 2, 2] and "#0b5f85" in color(1.5, 3) and not s.floor.used(8, 4)
	bar.paste.click()
	twin("copy", "f", "--rect", "1,1,2,2", "--to", "8,4")
	same(gui, twin)
	drag(b, (8.5, 4.5), (8.5, 7.5))
	drag(b, (8.5, 7.5), (30, 30))
	assert b._target() == [s.floor.width - 2, s.floor.height - 2, 2, 2] and able() == [False, True]
	b._frame_to(8, 6)
	QTest.keyClick(gui, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
	twin("copy", "f", "--rect", "1,1,2,2", "--to", "8,6")
	same(gui, twin)
	right()
	assert s.rect == [1, 1, 2, 2] and able() == [True, False]
	# 切り取りのキーは効かない
	count = len(s.steps)
	QTest.keyClick(gui, Qt.Key.Key_X, Qt.KeyboardModifier.ControlModifier)
	assert len(s.steps) == count and "切り取り" not in [a.text() for a in gui.edits]
	for name in NAMES:
		s.choose(name)
		assert bar.isVisible() == (name == "select")


def test_range_only_in_select(gui):
	"""空間だけの選択は、ほかの道具を選ぶと、すぐに消える。選んだパーツは、空間を扱う道具に変えたときだけ解除し、パーツを置く道具では残す。"""
	s, b = gui.session, gui.board
	for name in NAMES:
		for copied in (False, True):
			s.choose("select")
			s.select([1, 1, 3, 2])
			if copied:
				b.copy()
			push_tool(gui, name)
			assert (s.rect is None and b.paste is None) == (name != "select"), (name, copied)
			if b.paste:
				b.uncopy()
	stairs = next(i for i, k in enumerate(s.view.props) if k in ("stairsUp", "stairsDown"))
	s.edit(("wall", {"faces": [[2, 2, "north"]], "slot": 1}), ("prop add", {"at": [3, 3], "slot": 0}), ("stairs add", {"at": [5, 5], "slot": stairs, "direction": "north", "noWalls": True}))
	parts = [(([2, 2, 1, 1], "north", None), "fixed"), (([2, 2, 1, 1], "floor", None), "fixed"), (([3, 3, 1, 1], None, 0), "prop"), (([5, 5, 1, 1], None, 0), "stairs")]
	for before in NAMES:
		for name in NAMES:
			for chosen, kind in parts:
				s.choose(before)
				s.select(*chosen, False)
				place = gui.selection.place.currentData()
				push_tool(gui, name)
				if name == before or name not in ("cell", "unused", "select"):
					assert (s.rect, s.place, s.prop, s.part()) == (*chosen, kind) and gui.right.isVisible() and gui.selection.place.currentData() == place, (before, name)
				else:
					assert (s.rect, s.place, s.prop, s.marked) == (None, None, None, False) and not gui.right.isVisible(), (before, name)
	# 歩いて付いてきただけの場所は、残さない
	s.choose("select")
	s.select([2, 2, 1, 1], "floor")
	s.followed()
	s.choose("wall")
	assert s.rect is None
	s.edit(("prop remove", {"at": [3, 3], "index": 0}))
	s.select([2, 2, 1, 1], "floor")
	s.choose(None, 2)
	s.choose("wall")
	assert (s.rect, s.place) == ([2, 2, 1, 1], "floor")
	# 選んだ置物が消えたときも、グリッドの枠を残さない
	s.edit(("prop add", {"at": [2, 2], "slot": 0}))
	s.pick(s.floor.props[0]["id"])
	b.remove()
	assert s.rect is None
	gui.select_all()
	assert s.tool == "select" and s.rect == [0, 0, s.floor.width, s.floor.height]


def test_player_follows(gui):
	"""空間を作るか、パーツを置くか、すでにあるものをクリックしたグリッドへ、プレイヤーが移る。チェックを外すと動かない。"""
	s, b, kept = gui.session, gui.board, []
	gui.keep_follow = kept.append
	s.edit(("prop add", {"at": [6, 6], "slot": 0}))
	number = s.floor.props[0]["id"]
	jobs = (("cell", None, (9.5, 6.5), (9, 6)), ("cell", None, (3.5, 4.5), (3, 4)), ("wall", 1, (4.5, 4.95), (4, 4)), ("wall", 1, (4.5, 4.95), (4, 4)), ("floor", 2, (5.5, 5.5), (5, 5)), ("ceiling", 1, (2.5, 3.5), (2, 3)),
		("pillar", 1, (3.1, 3.1), (3, 3)), ("zone", 1, (1.5, 5.5), (1, 5)), ("stairs", 2, (4.5, 2.5), (4, 2)), ("prop", 0, (2.5, 5.5), (2, 5)), ("prop", 0, b.where(s.floor.props[0]), (6, 6)))
	for on in (True, False):
		gui.follow_box.setChecked(on)
		for tool, slot, spot, cell in jobs:
			s.walker.cell = (1, 1)
			s.choose(tool, slot)
			assert gui.follow_action.isVisible()
			click(b, *spot)
			assert s.walker.at == (cell if on else (1, 1)), (tool, spot, on)
	assert kept == [False] and number in [p["id"] for p in s.floor.props]
	for tool in ("select", "unused"):
		s.choose(tool)
		assert not gui.follow_action.isVisible()
	# 範囲を塗ったときは、離したグリッドへ移る。何も置けなかったときは、動かない
	gui.follow_box.setChecked(True)
	s.choose("floor", 1)
	drag(b, (1.5, 1.5), (3.5, 2.5))
	assert s.walker.at == (3, 2)
	click(b, 11.5, 8.5)
	assert s.walker.at == (3, 2)


def test_right_click_deselects(gui):
	"""どの道具でも、右クリックで選択を解除する。動かしたときと、貼り付けの途中では、解除しない。"""
	s, b = gui.session, gui.board
	s.select([1, 1, 2, 2])
	b.copy()
	QTest.mousePress(b, RIGHT, pos=QPoint(100, 100))
	QTest.mouseMove(b, QPoint(140, 100))
	QTest.mouseRelease(b, RIGHT, pos=QPoint(140, 100))
	assert s.rect == [1, 1, 2, 2] and b.paste
	QTest.mouseClick(b, RIGHT, pos=QPoint(100, 100))
	assert b.paste is None and s.rect == [1, 1, 2, 2]
	for name in ("wall", "select"):
		s.choose(name)
		s.select(*(([1, 1, 2, 2],) if name == "select" else ([1, 1, 1, 1], "floor")))
		QTest.mouseClick(b, RIGHT, pos=QPoint(100, 100))
		assert s.rect is None


def test_side_hides(gui, ok):
	"""左の領域は使わない道具で、右の領域はパーツを選んでいない間、隠して地図を広げる。プレビューの幅と、地図の中身の画面での位置は変えない。"""
	s, b = gui.session, gui.board
	def spot():
		return b.mapTo(gui, b.screen(6, 5).toPoint())
	def end():
		return gui.map_side.mapTo(gui, QPoint(gui.map_side.width(), 0)).x()
	assert s.tool == "select" and not gui.right.isVisible()
	s.choose("cell")
	assert not gui.left.isVisible() and not gui.right.isVisible() and end() == gui.width() and gui.preview_side.mapTo(gui, QPoint(0, 0)).x() == 0
	s.choose("wall")
	wide, preview, place = gui.widths(), gui.pair.sizes()[0], b.width()
	assert gui.left.isVisible() and wide[0] == gui.left.width() == 230
	wheel(b, 10)
	b.scroll_to(300, 300)
	old = spot()
	for name in ("cell", "floor", "select", "prop", "unused", "stairs"):
		s.choose(name)
		for chosen in (False, True, False):
			s.select([5, 5, 1, 1], "floor", None, False) if chosen else s.deselect()
			assert gui.left.isVisible() == (name in ("floor", "prop", "stairs")) and gui.right.isVisible() == chosen and gui.widths() == wide and gui.pair.sizes()[0] == preview
			assert (spot() - old).manhattanLength() <= 1 and (end() < gui.width()) == chosen
	assert b.width() == place
	s.choose("select")
	ok("work", "begin", "壁を直す")
	s.poll()
	assert not gui.left.isVisible() and s.tool == "select" and not b.clips.paste.isEnabled()
	ok("work", "end")
	s.poll()
	assert not gui.left.isVisible()


def test_properties(gui):
	"""選んだパーツの設定は、道具によらず右に出し、そこで変えられる。選んでいなければ隠す。"""
	s, p = gui.session, gui.selection
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 1}))
	for tool in NAMES:
		s.choose(tool)
		assert not gui.right.isVisible()
		s.select([3, 3, 1, 1], "north", None, False)
		assert gui.right.isVisible() and p.place.currentData() == "north" and not p.detail.isVisible()
		# 歩いて離れると、選んだものではなくなる
		s.followed()
		assert not gui.right.isVisible()
	s.choose("select")
	for rect in ([3, 3, 1, 1], [1, 1, 3, 2]):
		s.select(rect)
		assert s.rect == rect and not gui.right.isVisible()
	s.choose("wall")
	s.select([3, 3, 1, 1], "north", None, False)
	choose(p.passable, True)
	assert s.floor.faces[(3, 3, "north")] == {"passable": True} and gui.right.isVisible()
	# 何もない面に切り替えても、そこに置けるよう、出したままにする
	choose(p.place, "south")
	assert gui.right.isVisible() and s.part() is None
	choose(p.slot, 1)
	assert s.floor.grid["south"][3][3] == 1 and s.part() == "fixed"


def test_chosen_kind(gui):
	"""地図の上に、選んだものの位置と、基本パーツか置物パーツかを示す。空間だけなら、位置だけにする。"""
	s, b, label = gui.session, gui.board, gui.chosen
	stairs = next(i for i, k in enumerate(s.view.props) if k in ("stairsUp", "stairsDown"))
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 1}), ("pillar", {"corner": [3, 3], "slot": 1}), ("prop add", {"at": [3, 3], "slot": 0}), ("stairs add", {"at": [5, 5], "slot": stairs, "direction": "north", "noWalls": True}))
	click(b, 3.5, 3.2)
	assert s.tool == "select" and label.text() == "選択位置( 3, 3 )"
	for tool in ("select", "wall"):
		s.choose(tool)
		for place in ("north", "floor", "ceiling", "pillarSW"):
			s.select([3, 3, 1, 1], place, None, False)
			assert label.text() == "選択位置( 3, 3 ) 基本パーツ"
		s.select([5, 5, 1, 1], None, 0, False)
		assert label.text() == "選択位置( 5, 5 ) 基本パーツ"
		s.select([3, 3, 1, 1], None, 0, False)
		assert label.text() == "選択位置( 3, 3 ) 置物パーツ"
	# 消した後は、種類を示さない
	s.select([3, 3, 1, 1], "north", None, False)
	b.remove()
	assert label.text() == "選択位置( 3, 3 )"
	s.deselect()
	assert label.text() == ""


def test_map_header(gui):
	"""地図の上は、幅が足りないときだけ 2 段にする。選んでも段の数は変わらない。座標は、グリッドの上でだけ、地図の右上に出す。"""
	s, b, label = gui.session, gui.board, gui.chosen
	gui.resize(1600, 900)
	middle = lambda w: w.mapTo(gui, w.rect().center()).y()
	for sizes, wrapped in (([600, 700], False), ([1200, 360], True), ([600, 700], False)):
		gui.pair.setSizes(sizes)
		QTest.qWait(10)
		s.choose("select")
		s.deselect()
		size = b.height()
		for rect in ([1, 1, 4, 4], [3, 3, 1, 1]):
			s.select(rect)
			QTest.qWait(10)
			assert b.height() == size and label.width() >= label.fontMetrics().horizontalAdvance(label.text())
			assert (label.y() > gui.zoom.geometry().bottom()) == wrapped and (wrapped or middle(label) == middle(gui.zoom))
	assert abs(middle(gui.zoom) - middle(gui.closeness)) <= 1
	b.fit()
	assert not b.place.isVisible()
	for spot in ((4.5, 2.5), (.5, .5)):
		QTest.mouseMove(b, at(b, *spot))
		assert b.place.isVisible() and b.place.text() == f"座標( {int(spot[0])}, {int(spot[1])} )"
		assert b.place.geometry().right() == b.width() - 9 and b.place.y() == 8
	QTest.mouseMove(b, at(b, -.4, 2.5))
	assert not b.place.isVisible()
	QTest.mouseMove(b, at(b, 4.5, 2.5))
	b.leaveEvent(None)
	assert not b.place.isVisible()
	s.select([1, 1, 2, 2])
	b.copy()
	assert gui.guide.isVisible()
	b.uncopy()
	assert not gui.guide.isVisible()


def test_base_parts(gui, twin, parts):
	"""「基本パーツ」は、壁、床、天井、柱、階段を選んだときだけ出し、クリックで開閉する。パーツの名前は、左の一覧と揃える。"""
	path = parts / "parts.json"
	value = json.loads(path.read_text(encoding="utf-8"))
	next(p for p in value["parts"] if p["id"] == "wall")["name"] = "レンガの壁"
	path.write_text(json.dumps(value), encoding="utf-8")
	s, p = gui.session, gui.selection
	s.poll()
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 1}), ("pillar", {"corner": [3, 3], "slot": 1}), ("prop add", {"at": [3, 3], "slot": 0}))
	twin("wall", "f", "3,3,north", "--slot", 1)
	twin("pillar", "f", "3,3", "--slot", 1)
	twin("prop", "add", "f", "3,3", "--slot", 0)
	first = next(i for i, k in enumerate(s.view.props) if k in ("stairsUp", "stairsDown"))
	s.edit(("slot set", {"kind": "prop", "number": 9, "part": "test_set/stairs_up_b"}))
	twin("slot", "set", "f", "prop", 9, "test_set/stairs_up_b")
	stairs = [first, 9]
	s.edit(("stairs add", {"at": [5, 5], "slot": stairs[0], "direction": "north", "noWalls": True}))
	twin("stairs", "add", "f", "5,5", "--slot", stairs[0], "--direction", "north", "--no-walls")
	def texts(box):
		return [box.itemText(i) for i in range(box.count())]
	for tool, place in (("wall", "north"), ("floor", "floor"), ("ceiling", "ceiling"), ("pillar", "pillarSW")):
		s.choose(tool)
		s.select([3, 3, 1, 1], place, None, False)
		assert p.face.isVisible() and p.things.isVisible() and p.place.findData("stairs") < 0
		assert texts(p.slot) == [gui.slots.list.item(i).text() for i in range(gui.slots.list.count())]
	s.choose("wall")
	s.select([3, 3, 1, 1], "north", None, False)
	assert p.slot.currentText() == "1　レンガの壁"
	# 閉じたままなら、選び直しても閉じている
	head, body = p.face.head, p.face.body
	assert head.text() == "▾  基本パーツ" and body.isVisible()
	head.click()
	s.select([3, 3, 1, 1], "floor", None, False)
	assert head.text() == "▸  基本パーツ" and not body.isVisible() and head.isVisible() and p.things.isVisible()
	head.click()
	assert body.isVisible()
	s.choose("prop")
	s.select([3, 3, 1, 1], None, 0, False)
	assert not p.face.isVisible() and p.things.isVisible() and p.detail.isVisible()
	# 置物の「表示」も、左の一覧と揃える
	assert p.things.title() == "置物パーツ" and p.form.labelForField(p.prop_slot).text() == "表示"
	assert texts(p.prop_slot) == [gui.slots.list.item(i).text() for i in range(gui.slots.list.count())] and p.prop_slot.currentData() == 0
	s.select([4, 4, 1, 1], "floor", None, False)
	assert p.things.title() == "置物パーツ（なし）"
	# 階段は、置物ではなく、基本パーツとして扱う
	s.choose("stairs")
	s.select([5, 5, 1, 1], None, 0, False)
	assert p.face.isVisible() and not p.detail.isVisible() and not p.attributes.isVisible()
	assert p.place.currentText() == "階段" and p.turn.currentText() == "北へ進む"
	assert texts(p.slot) == [gui.slots.list.item(i).text() for i in range(gui.slots.list.count())]
	p.turn.activated.emit(1)
	twin("stairs", "turn", "f", "5,5", "--no-walls")
	same(gui, twin)
	assert s.part() == "stairs" and p.turn.currentText() == "東へ進む"
	choose(p.slot, stairs[1])
	twin("stairs", "add", "f", "5,5", "--slot", stairs[1], "--direction", "east", "--no-walls")
	same(gui, twin)
	assert s.part() == "stairs" and p.slot.currentData() == stairs[1]
	choose(p.place, "floor")
	assert s.place == "floor" and p.attributes.isVisible() and p.turn.itemText(1) == "90 度"
	choose(p.place, "stairs")
	assert s.part() == "stairs"
	choose(p.slot, panels.NONE)
	twin("stairs", "remove", "f", "5,5")
	same(gui, twin)
	assert (5, 5) not in s.view.stairs() and gui.failures == []


def test_part_names(gui, parts):
	"""置物の一覧と「親」、パーツを選ぶ画面に、表示用の名前を出す。名前のないものは識別名、メモのないものは説明文にする。"""
	path = parts / "parts.json"
	value = json.loads(path.read_text(encoding="utf-8"))
	found = {p["id"]: p for p in value["parts"]}
	found["wall"].update(name="レンガの壁", memo="基本の壁。\n通路に使う。")
	found["door"].pop("name", None)
	s, p = gui.session, gui.selection
	name = s.floor.slot("prop", 0)["part"].partition("/")[2]
	found[name]["name"] = "木の樽"
	path.write_text(json.dumps(value), encoding="utf-8")
	s.poll()
	s.edit(("prop add", {"at": [3, 3], "slot": 0}), ("prop add", {"at": [3, 3], "slot": 0}))
	s.select([3, 3, 1, 1], None, 0, False)
	first, second = (q["id"] for q in s.props_at(3, 3))
	assert p.props.item(0).text() == f"id {first}　木の樽 / 床"
	assert p.parent_box.itemText(1) == f"id {second}　木の樽"
	# 選んでいる基本パーツに付いていないものは、灰色にする。子は、最も上の親に従う
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 1}), ("prop add", {"at": [3, 3], "slot": 0, "anchor": "north"}))
	third = s.props_at(3, 3)[2]["id"]
	s.edit(("prop add", {"parent": third, "slot": 0}))
	assert p.props.item(3).text().endswith("　木の樽 / 木の樽")
	def dim():
		return [p.props.item(i).data(theme.PLAIN) == 0 for i in range(p.props.count())]
	assert dim() == [False] * 4
	for place, wanted in (("floor", [False, False, True, True]), ("north", [True, True, False, False]), ("pillarNE", [True] * 4)):
		s.select([3, 3, 1, 1], place, None, False)
		assert dim() == wanted
	s.choose("wall")
	d = dialogs.PartDialog(gui, s, "wall", 1, panels.Icons(s))
	assert next(d.list.item(i) for i in range(d.list.count()) if d.list.item(i).data(panels.ROLE) == "test_set/wall").data(theme.PLAIN) == len("test_set/wall\nレンガの壁")
	d.show()
	item = next(d.list.item(i) for i in range(d.list.count()) if d.list.item(i).data(panels.ROLE) == "test_set/wall")
	for i in range(d.list.count()):
		d.list.item(i).setHidden(d.list.item(i) is not item)
	d.list.blockSignals(True)
	d.list.setCurrentItem(None)
	d.list.blockSignals(False)
	def look(plain):
		"""文字の描かれた行と、その最も明るい値。"""
		item.setData(theme.PLAIN, plain)
		image = d.list.viewport().grab().toImage()
		back = image.pixelColor(image.width() - 2, image.height() - 2)
		rows = {y: max(abs(image.pixelColor(x, y).lightness() - back.lightness()) for x in range(70, image.width())) for y in range(d.list.visualItemRect(item).bottom() + 1)}
		return {y: v for y, v in rows.items() if v > 20}
	# 標準の描き方と同じ位置に、すべての行を描き、説明だけを薄くする
	usual, mixed = look(None), look(len("test_set/wall\nレンガの壁"))
	assert abs(min(usual) - min(mixed)) <= 1 and abs(max(usual) - max(mixed)) <= 1
	middle = (min(mixed) + max(mixed)) / 2
	assert max(v for y, v in mixed.items() if y < middle - 2) > max(v for y, v in mixed.items() if y > middle + 2) + 40
	texts = {d.list.item(i).data(panels.ROLE): d.list.item(i).text().replace("（2 番に登録済み）", "") for i in range(d.list.count())}
	assert texts["test_set/wall"] == "test_set/wall\nレンガの壁\n基本の壁。\n通路に使う。"
	plain = found["frame"]
	assert texts["test_set/frame"] == "\n".join(filter(None, ("test_set/frame", plain.get("name"), plain.get("memo") or plain.get("description"))))


def test_properties_steady(gui):
	"""右の領域が出入りしても、地図のドラッグとダブルクリックは、別の所に効かない。狭くて縮んだプレビューは元に戻る。"""
	s, b = gui.session, gui.board
	s.choose("prop", 0)
	s.anchor = "floor"
	b.fit()
	click(b, 4.5, 4.5)
	assert gui.right.isVisible() and len(s.floor.props) == 1
	s.deselect()
	# 押している間は出さず、離してから出す
	size, start = b.size(), at(b, 4.5, 4.5)
	QTest.mousePress(b, LEFT, pos=start)
	assert s.prop == 0 and b.size() == size and not gui.right.isVisible()
	QTest.mouseMove(b, at(b, 5.5, 4.5))
	QTest.mouseRelease(b, LEFT, pos=at(b, 5.5, 4.5))
	assert gui.right.isVisible() and b.size() != size and s.floor.props[0]["at"] == [5, 4]
	assert s.floor.props[0]["offset"] == pytest.approx([0, 0, 0], abs=.15)
	# 途中でやめたときも、隠したままにしない
	s.deselect()
	QTest.mousePress(b, LEFT, pos=at(b, 5.5, 4.5))
	b.cancel()
	assert gui.right.isVisible()
	s.deselect()
	pos = at(b, 5.5, 4.5)
	QTest.mouseClick(b, LEFT, pos=pos)
	QTest.mouseDClick(b, LEFT, pos=pos)
	assert len(s.floor.props) == 1 and gui.right.isVisible()
	s.deselect()
	gui.resize(1000, 700)
	QTest.qWait(10)
	gui.pair.setSizes([400, 360])
	wide = gui.pair.sizes()[0]
	for _ in range(3):
		s.select([3, 3, 1, 1], "floor", None, False)
		s.deselect()
		assert gui.pair.sizes()[0] == wide


def fill_floor(monkeypatch, name, source, size=None):
	"""フロア作成の画面の代わりに、入力して決める。"""
	def fill(box):
		ready = box.accept_button.isEnabled
		assert box.windowTitle() == "フロア作成" and not ready() and {b.text() for b in box.findChildren(windows.QPushButton)} == {"選ぶ…", "作成する", "キャンセル"}
		assert (box.width_.value(), box.height_.value()) == (20, 20)
		box.name.setText(name)
		assert not ready() and "パーツセット" in box.notice.text()
		if box.set.list.findData(source) < 0:
			monkeypatch.setattr(dialogs.FileDialog, "getOpenFileName", lambda *_: (source, ""))
			box.set.pick.click()
		else:
			box.set.list.setCurrentIndex(box.set.list.findData(source))
		assert ready() and not box.notice.text()
		box.name.setText(" ")
		assert not ready()
		box.name.setText(name)
		if size:
			box.width_.setValue(size[0])
			box.height_.setValue(size[1])
		box.accept()
		return box.result()
	monkeypatch.setattr(dialogs.NewFloor, "exec", fill)


def test_first_floor(gui, monkeypatch, tmp_path):
	"""フロアがない間は「フロア作成」とし、一覧を出さずに作成の画面を開く。作ると、すぐに空間を作れる。"""
	s, button = gui.session, gui.choose_button
	monkeypatch.setattr(panels.QMessageBox, "question", lambda *_: panels.QMessageBox.StandardButton.No)
	gui.floors.gone.click()
	assert s.floor.id == "f" and button.text() == "フロア選択"
	monkeypatch.setattr(panels.QMessageBox, "question", lambda *_: panels.QMessageBox.StandardButton.Yes)
	gui.floors.gone.click()
	assert s.floor is None and button.text() == "フロア作成" and gui.choose_action.text() == "フロア作成…" and not gui.floors.gone.isEnabled() and "最初のフロア" in button.toolTip()
	s.undo()
	assert s.floor.id == "f" and button.text() == "フロア選択"
	s.redo()
	fill_floor(monkeypatch, "-新しい階", str(set_file(put_set(tmp_path / "more", "more", {"walls": [{"part": "wall_b"}]}))))
	button.click()
	assert not gui.choosing.isVisible() and s.floor.id == "-新しい階" and s.floor.part_set == "more" and button.text() == "フロア選択"
	assert s.floor.slot("wall", 1) == {"part": "more/wall_b"} and s.edit(("cell", {"rect": [2, 2, 3, 3], "use": True})) is not None


def test_floor_part_set(gui, ok, monkeypatch, tmp_path):
	"""フロア設定で、パーツセットを変える。候補は、フロアのパーツセットだけにする。"""
	s, more = gui.session, put_set(tmp_path / "more", "more")
	ok("floor", "new", "g", "--set", set_file(more), "--size", "4,4")
	ok("work", "end")
	s.poll()
	assert gui.settings.part_set.text() == "test_set"
	box = dialogs.PartDialog(gui, s, "wall", 1, lambda *_: None)
	assert box.parts and all(n.startswith("test_set/") for n in box.parts) and all(box.door.itemData(i).startswith("test_set/") for i in range(box.door.count()))
	# 使っている階段が、新しいセットにない
	s.edit(("prop add", {"at": [3, 3], "slot": 0, "anchor": "floor"}))
	value = json.loads((more / "parts.json").read_text(encoding="utf-8"))
	(more / "parts.json").write_text(json.dumps({**value, "parts": [p for p in value["parts"] if p["id"] != "barrel"]}), encoding="utf-8")
	def fill(box):
		box.set.list.setCurrentIndex(box.set.list.findData("more"))
		box.accept()
		texts.append(box.notice.text())
	texts = []
	monkeypatch.setattr(dialogs.ChangeSet, "exec", fill)
	gui.settings.change.click()
	assert "barrel" in texts[0] and s.floor.part_set == "test_set"
	(more / "parts.json").write_text(json.dumps(value), encoding="utf-8")
	gui.settings.change.click()
	assert not texts[1] and s.floor.part_set == gui.settings.part_set.text() == "more" and s.floor.slot("wall", 1) == {"part": "more/wall"}
	s.undo()
	assert s.floor.part_set == "test_set"


def test_sample_on_map(gui):
	"""地図の右クリックで、道具と同じ種類のパーツを一覧で選ぶ。何もない所では「なし」を選び、続けて左クリックで消せる。"""
	s, b, rows = gui.session, gui.board, gui.slots.list
	stairs = next(i for i, k in enumerate(s.view.props) if k == "stairsUp")
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 4}), ("wall", {"faces": [[4, 3, "north"]], "slot": 3, "oneSide": True}), ("ground", {"rect": [3, 3, 1, 1], "slot": 2}), ("ceiling", {"rect": [4, 3, 1, 1], "slot": 0}),
		("pillar", {"oneSide": [3, 3, "pillarNE"], "slot": 1}), ("zone", {"rect": [3, 3, 1, 1], "set": 1}), ("prop add", {"at": [3, 3], "slot": 1, "anchor": "floor", "offset": [0, 0, 0]}), ("stairs add", {"at": [5, 5], "slot": stairs, "direction": "north", "noWalls": True}))
	count = len(s.steps)
	def pick(tool, u, v, start):
		s.choose(tool, start)
		QTest.mouseClick(b, RIGHT, pos=at(b, u, v))
		assert rows.currentItem().data(panels.ROLE) == s.numbers[tool] and s.tool == tool
		return s.numbers[tool]
	none = panels.NONE
	for tool, u, v, start, wanted in (
		("wall", 3.5, 3.9, 1, 4), ("wall", 3.5, 4.1, 1, 4), ("wall", 3.1, 3.5, 1, 0), ("wall", 4.5, 4.1, 1, 3), ("wall", 10.5, 8.5, 2, 2),
		("floor", 3.5, 3.5, 1, 2), ("floor", 4.5, 3.5, 2, 1), ("floor", 10.5, 8.5, 2, 2), ("ceiling", 4.5, 3.5, 1, 0), ("ceiling", 3.5, 3.5, 0, 1),
		("pillar", 3.9, 3.9, 0, 1), ("pillar", 4.1, 4.1, 0, 1), ("pillar", 3.1, 3.1, 1, 0), ("zone", 3.5, 3.5, 0, 1), ("zone", 4.5, 3.5, 1, 0),
		("prop", 3.5, 3.5, 0, 1), ("prop", 4.5, 3.5, 0, 0), ("stairs", 5.5, 5.5, none, stairs), ("stairs", 4.5, 3.5, stairs, none),
	):
		assert pick(tool, u, v, start) == wanted, (tool, u, v)
	# 「片側だけ」では、マウスのある側だけを見る
	s.one_side = True
	assert pick("wall", 4.5, 4.1, 1) == 0 and pick("wall", 4.5, 3.9, 1) == 3 and pick("pillar", 4.1, 4.1, 1) == 0
	s.one_side = False
	assert len(s.steps) == count
	# 何もない所の右クリックと、左クリックで消す
	pick("wall", 3.1, 3.5, 1)
	click(b, 3.5, 3.9)
	assert s.floor.grid["north"][3][3] == s.floor.grid["south"][4][3] == 0
	# 選択も解除する。空間を扱う道具では、一覧を変えない
	s.select([3, 3, 1, 1], "floor", None, False)
	pick("floor", 3.5, 3.5, 1)
	assert s.rect is None
	# 右ドラッグになったら、元の位置に戻して離しても、選択も一覧も変えない
	s.choose("wall", 1)
	s.edit(("wall", {"faces": [[3, 3, "north"]], "slot": 4}))
	s.select([3, 3, 1, 1], "north", None, False)
	start = at(b, 3.5, 3.9)
	QTest.mousePress(b, RIGHT, pos=start)
	for spot in (start + QPoint(40, 20), start):
		QApplication.sendEvent(b, QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(spot), b.mapToGlobal(QPointF(spot)), Qt.MouseButton.NoButton, RIGHT, Qt.KeyboardModifier.NoModifier))
	QTest.mouseRelease(b, RIGHT, pos=start)
	assert s.numbers["wall"] == 1 and s.rect == [3, 3, 1, 1] and s.place == "north"
	s.choose("select")
	before = dict(s.numbers)
	QTest.mouseClick(b, RIGHT, pos=at(b, 3.5, 3.5))
	assert s.numbers == before and s.tool == "select"


def test_registered_parts(gui):
	"""ほかの番号に登録済みのパーツは、番号を添えて灰色にし、選べない。扉の枠は、別の扉との組なら選べる。"""
	s, file = gui.session, gui.session.project.place("test_set") / "parts.json"
	def opened(number, kind="wall"):
		box = dialogs.PartDialog(gui, s, kind, number, lambda *_: None)
		return box, {box.list.item(i).data(panels.ROLE): box.list.item(i) for i in range(box.list.count())}
	def usable(item):
		return bool(item.flags() & Qt.ItemFlag.ItemIsEnabled)
	number = next(i for i, e in enumerate(s.floor.slots["wall"]) if e and "door" in e)
	box, items = opened(9)
	for name in ("wall", "frame"):
		item = items[f"test_set/{name}"]
		assert not usable(item) and "番に登録済み）" in item.text().split("\n")[0] and item.data(theme.PLAIN) == 0
	assert f"（{number} 番に登録済み）" in items["test_set/frame"].text()
	# 今の番号のものは選べ、アニメーションなどを変えられる
	box, items = opened(1)
	assert box.list.currentItem() is items["test_set/wall"] and usable(items["test_set/wall"])
	# 別の扉があれば、残りの組だけを選べる
	value = json.loads(file.read_text(encoding="utf-8"))
	file.write_text(json.dumps({**value, "parts": [*value["parts"], {**next(p for p in value["parts"] if p["id"] == "door"), "id": "other"}]}), encoding="utf-8")
	s.project._parts = None
	s.projectChanged.emit()
	box, items = opened(9)
	box.list.setCurrentItem(items["test_set/frame"])
	assert usable(items["test_set/frame"]) and box.door.currentData() == "test_set/other"
	assert [box.door.model().item(i).isEnabled() for i in range(box.door.count())] == [box.door.itemData(i) != "test_set/door" for i in range(box.door.count())]
	box.accept()
	assert s.floor.slot("wall", 9) == {"part": "test_set/frame", "door": "test_set/other"}
	# 残りがなければ、決められない
	for i in range(1, 16):
		box, items = opened(i, "pillar")
		if not any(map(usable, items.values())):
			break
		box.accept()
	assert box.error.text() and not box.buttons.button(dialogs.QDialogButtonBox.StandardButton.Ok).isEnabled()


def test_door_pieces(gui):
	"""扉を組み立てる部品は、扉の候補に出さない。登録してあるものは示し、検査で知らせる。"""
	s, file = gui.session, gui.session.project.place("test_set") / "parts.json"
	value = json.loads(file.read_text(encoding="utf-8"))
	# 部品のほうが、一覧で先に並ぶ
	double = {**next(p for p in value["parts"] if p["id"] == "door"), "id": "double", "name": "両開きの扉", "assembly": [{"node": "L", "part": "door", "position": [0, 0, 0], "rotation": [0, 0, 0]}]}
	del double["mesh"]
	file.write_text(json.dumps({**value, "parts": [*value["parts"], double]}), encoding="utf-8")
	s.project._parts = None
	s.projectChanged.emit()

	def choices(number):
		box = dialogs.PartDialog(gui, s, "wall", number, lambda *_: None)
		return box, [(box.door.itemText(i), box.door.itemData(i)) for i in range(box.door.count())]
	number = next(i for i, e in enumerate(s.floor.slots["wall"]) if e and "door" in e)
	assert s.floor.slot("wall", number)["door"] == "test_set/door"
	s.check()
	assert [i["code"] for i in s.issues].count("door_piece") == 1
	box, found = choices(number)
	assert found == [("door（部品）", "test_set/door"), ("両開きの扉", "test_set/double")] and box.door.currentData() == "test_set/door"
	box.door.setCurrentIndex(1)
	box.accept()
	assert s.floor.slot("wall", number)["door"] == "test_set/double"
	s.check()
	assert "door_piece" not in [i["code"] for i in s.issues]
	# 新しく登録するときの始めの値は、開閉する扉になる
	box, found = choices(9)
	assert found == [("両開きの扉", "test_set/double")] and box.door.currentData() == "test_set/double"


def test_set_names(gui, monkeypatch, tmp_path):
	"""パーツセットは、表示用の名前で示す。名前がないか空なら、識別子で示す。"""
	s, label = gui.session, gui.settings.part_set
	file = s.project.place("test_set") / "parts.json"
	value = json.loads(file.read_text(encoding="utf-8"))
	for name, text in (("石の遺跡", "石の遺跡"), ("", "test_set"), ("  ", "test_set"), (None, "test_set")):
		file.write_text(json.dumps({**value, **({} if name is None else {"name": name})}), encoding="utf-8")
		s.poll()
		s.project._parts = None
		s.projectChanged.emit()
		gui.settings.load()
		assert label.text() == text
		box = dialogs.ChangeSet(gui, s).set
		assert box.list.currentText() == text and box.value() == "test_set" and box.list.itemData(0, Qt.ItemDataRole.ToolTipRole).startswith("test_set\n")
	# ファイルで選んだものも、名前で示す
	more = put_set(tmp_path / "more", "more")
	found = json.loads((more / "parts.json").read_text(encoding="utf-8"))
	(more / "parts.json").write_text(json.dumps({**found, "name": "森"}), encoding="utf-8")
	path = str(set_file(more))
	monkeypatch.setattr(dialogs.FileDialog, "getOpenFileName", lambda *_: (path, ""))
	box.browse()
	assert box.list.currentText() == f"森　{path}" and box.value() == path and not box.error


def test_floor_dialog(gui, ok, monkeypatch):
	"""フロアは、出したまま選べる画面で切り替える。左の領域には、パーツの一覧だけを出す。"""
	s, box, names = gui.session, gui.choosing, gui.floors.list
	s.choose("wall")
	assert gui.left is gui.slots and gui.floors.window() is box and not box.isVisible()
	next(w for w in gui.findChildren(windows.QPushButton) if w.text() == "フロア選択").click()
	assert box.isVisible() and not box.isModal() and {a.text() for a in box.actions()} == {"プロジェクトを保存", "元に戻す", "やり直す"}
	fill_floor(monkeypatch, "g", "test_set", (9, 7))
	gui.floors.add.click()
	assert s.floor.id == "g" and (s.floor.width, s.floor.height, s.floor.part_set) == (9, 7, "test_set") and names.count() == 2 and names.currentItem().text() == "g *" and box.isVisible()
	names.setCurrentRow(0)
	assert s.floor.id == "f" and box.isVisible()
	s.save()
	# AI の作業中は、切り替えだけができる
	ok("work", "begin", "直す")
	s.poll()
	assert names.isEnabled() and not gui.floors.add.isEnabled() and not gui.floors.gone.isEnabled() and not any(a.isEnabled() for a in gui.floors._menu().actions() if a.text())
	names.setCurrentRow(1)
	assert s.floor.id == "g"
	ok("work", "end")
	s.poll()
	QTest.keyClick(names, Qt.Key.Key_Return)
	assert not box.isVisible() and s.floor.id == "g"
	# ボタンは、プレビューを出さない並べ方でも使える
	gui.show_layout("map")
	assert next(w for w in gui.findChildren(windows.QPushButton) if w.text() == "フロア選択").isVisible()
	next(a for m in gui.menuBar().actions() for a in m.menu().actions() if a.text() == "フロア選択…").trigger()
	assert box.isVisible()


def test_floor_list_mouse(gui, ok, monkeypatch):
	"""フロアは、押したときでなく、クリックで切り替える。ドラッグすると、開いているフロアを変えずに並べ替える。"""
	s, box, names = gui.session, gui.choosing, gui.floors.list
	for name in "gh":
		ok("floor", "new", name, "--set", "test_set", "--size", "5,5")
	ok("work", "end")
	s.poll()
	gui.open_dialog(box)
	view, files_ = names.viewport(), list(s.project.settings["floors"])
	def spot(row, low=False):
		area = names.visualItemRect(names.item(row))
		return QPoint(area.center().x(), area.bottom() - 1 if low else area.top() + 1)
	assert names.count() == 3 and s.floor.id == "f"
	QTest.mousePress(view, LEFT, pos=spot(1))
	assert s.floor.id == "f"
	QTest.mouseRelease(view, LEFT, pos=spot(1))
	assert s.floor.id == "g" and names.currentRow() == 1
	# 押したまま別の項目の上で離すと、切り替えず、表示も戻す
	QTest.mousePress(view, LEFT, pos=spot(0))
	QTest.mouseRelease(view, LEFT, pos=spot(2))
	assert s.floor.id == "g" and names.currentRow() == 1
	# 右クリックでは、そのフロアを開いて、メニューを出す
	shown = []
	monkeypatch.setattr(gui.floors, "_menu", lambda: type("Menu", (), {"exec": lambda self, _: shown.append(s.floor.id)})())
	names.customContextMenuRequested.emit(spot(2))
	assert shown == ["h"]
	def carry(source, to, low=False):
		def drop(drag, *_):
			names.dropEvent(QDropEvent(QPointF(to if isinstance(to, QPoint) else spot(to, low)), Qt.DropAction.MoveAction, drag.mimeData(), LEFT, Qt.KeyboardModifier.NoModifier))
			return Qt.DropAction.MoveAction
		monkeypatch.setattr(panels.QDrag, "exec", drop)
		QTest.mousePress(view, LEFT, pos=spot(source))
		names.startDrag(Qt.DropAction.MoveAction)
		assert not names.held and s.name == files_[2] and names.currentItem().data(panels.ROLE) == s.name
		return [files_.index(n) for n in s.project.settings["floors"]]
	steps = s.at
	assert carry(0, 0, True) == carry(0, 1) == carry(2, 1, True) == [0, 1, 2] and s.at == steps
	assert carry(0, 1, True) == [1, 0, 2] and s.at == steps + 1
	assert carry(2, 0) == [2, 1, 0]
	assert carry(0, QPoint(20, view.height() - 3)) == [1, 0, 2]
	s.undo()
	assert [names.item(i).data(panels.ROLE) for i in range(3)] == [files_[i] for i in (2, 1, 0)]
	ok("work", "begin", "直す")
	s.poll()
	assert carry(0, 2, True) == [2, 1, 0]
	ok("work", "end")
	s.poll()
	# ダブルクリックでは、開いてから閉じる
	QTest.mouseClick(view, LEFT, pos=spot(1))
	QTest.mouseDClick(view, LEFT, pos=spot(1))
	assert s.name == files_[1] and not box.isVisible()


def test_floor_name_and_size(gui, ok, monkeypatch):
	"""フロア設定の先頭で名前を変える。ボタンは、今と違う、使える値を入れたときだけ使える。題名には、今のフロアの名前を出す。"""
	s, p, box = gui.session, gui.settings, gui.floor_setting
	ok("floor", "new", "g", "--set", "test_set", "--size", "5,5")
	ok("work", "end")
	s.poll()
	gui.open_dialog(box)
	labels = [p.form.itemAt(i, p.form.ItemRole.LabelRole).widget().text() for i in range(p.form.rowCount()) if p.form.itemAt(i, p.form.ItemRole.LabelRole)]
	assert labels[:4] == ["フロア名", "パーツセット", "基本の環境", "フロアサイズ"] and {w.text() for w in (p.name_button, p.change, p.size_button)} == {"変更"}
	assert box.windowTitle() == "f - フロア設定" and p.name.text() == "f" and not p.name_button.isEnabled() and not p.size_button.isEnabled() and p.change.isEnabled()
	for text, able, bad in (("", False, False), (" f ", False, False), ("G", False, True), ("a/b", False, True), ("-地下1階", True, False)):
		p.name.setText(text)
		assert (p.name_button.isEnabled(), p.notice.isVisible()) == (able, bad), text
	# ほかの項目を変えても、入力の途中の名前と大きさは残る
	width = s.floor.width
	p.width_.setValue(width + 1)
	p.loops["x"].click()
	assert p.name.text() == "-地下1階" and p.width_.value() == width + 1 and p.size_button.isEnabled()
	p.name_button.click()
	assert s.floor.id == "-地下1階" and box.windowTitle() == "-地下1階 - フロア設定" and not p.name_button.isEnabled() and gui.floors.list.item(0).text() == "-地下1階 *"
	p.size_button.click()
	assert s.floor.width == width + 1 and not p.size_button.isEnabled()
	s.undo()
	assert p.width_.value() == width and not p.size_button.isEnabled()
	s.undo()
	assert p.name.text() == "f" and box.windowTitle() == "f - フロア設定"
	# 入力の途中で別のフロアに切り替えると、そのフロアの値にする
	p.name.setText("x")
	gui.floors.list.setCurrentRow(1)
	assert p.name.text() == "g" and box.windowTitle() == "g - フロア設定" and p.width_.value() == 5 and not p.name_button.isEnabled()
	p.name.setText("h")
	QTest.keyClick(p.name, Qt.Key.Key_Return)
	assert s.floor.id == "h"
	# 一覧のメニューからの変更
	assert "削除" not in [a.text() for a in gui.floors._menu().actions()]
	seen = []
	def answer(dialog):
		seen.append((dialog.windowTitle(), dialog.textValue(), dialog.okButtonText(), dialog.cancelButtonText()))
		dialog.setTextValue("k")
		return True
	monkeypatch.setattr(QInputDialog, "exec", answer)
	gui.floors.rename()
	assert seen == [("名前の変更", "h", "変更する", "キャンセル")] and s.floor.id == p.name.text() == "k"


def test_zone_names(gui, twin, made):
	"""環境の一覧には、パーツセットの環境が、フロアにないものも含めて並ぶ。使うとフロアに加わり、右クリックで差し替えられる。"""
	s, items = gui.session, gui.slots.list
	parts = made.parent / "sets/output/test_set"
	air(parts, "altar", "name=祭壇の間", "memo=冷たい光")
	air(parts, "mist", "name=霧の間")
	s.poll()
	s.choose("zone")
	assert [items.item(i).text() for i in range(items.count())] == ["0　基本", "1　祭壇の間", "2　霧の間"] and items.item(1).toolTip() == "ID: altar\n冷たい光"
	assert s.floor.environments == ["base"] and gui.slots.zone_menu(1) is None
	s.edit(("zone", {"rect": [*s.walker.at, 1, 1], "set": 1}))
	twin("zone", "f", "--rect", ",".join(map(str, (*s.walker.at, 1, 1))), "--set", 1)
	same(gui, twin)
	assert "環境 祭壇の間" in gui.info.text() and s.floor.environments == ["base", "altar"]
	inner = gui.slots.zone_menu(1).actions()[0].menu()
	assert [a.text() for a in inner.actions()] == ["基本", "霧の間"]
	inner.actions()[1].trigger()
	twin("environment", "use", "f", 1, "mist")
	same(gui, twin)
	assert "環境 霧の間" in gui.info.text()
	# パーツセットからなくなった環境は、見つからないと示す
	path = parts / "parts.json"
	value = json.loads(path.read_text(encoding="utf-8"))
	path.write_text(json.dumps({**value, "environments": value["environments"][:1]}), encoding="utf-8")
	s.poll()
	s.check()
	assert items.item(1).text() == "1　mist（見つかりません）" and any(i["code"] == "environment_missing" for i in s.issues)

def test_settings_dialog(gui, monkeypatch):
	"""フロア設定とプロジェクト設定（基本、パーツセット、エフェクト、履歴）は、出したまま編集できる画面に出す。入力欄の Enter でボタンは押されず、Ctrl+Z も効く。"""
	s, box = gui.session, gui.floor_setting
	buttons = [next(w for w in gui.findChildren(windows.QPushButton) if w.text() == text) for text in ("フロア選択", "フロア設定", "プロジェクト設定")]
	assert all(a.geometry().right() < b.geometry().left() and a.y() == b.y() for a, b in zip(buttons, buttons[1:]))
	for button, dialog in zip(buttons, (gui.choosing, box, gui.setting)):
		assert not dialog.isVisible()
		button.click()
		assert dialog.isVisible() and not dialog.isModal() and dialog.windowTitle() == ("f - " if dialog is box else "") + button.text()
		assert {a.text() for a in dialog.actions()} == {"プロジェクトを保存", "元に戻す", "やり直す"}
	tabs, names = gui.tabs, ["基本", "パーツセット", "エフェクト", "履歴"]
	assert not box.findChildren(windows.QTabWidget) and gui.setting.findChildren(windows.QTabWidget) == [tabs] and [tabs.tabText(i) for i in range(tabs.count())] == names and len(tips.PAGES) == len(names)
	assert all(text in tabs.tabBar().tabToolTip(i) for i, text in enumerate(tips.PAGES))
	# 上の段の壁は、左の一覧と同じ番号と名前で示す
	upper = gui.settings.upper
	assert upper.itemText(0) == "0　なし" and all(upper.itemText(i) == panels.part_text(s, "wall", upper.itemData(i)) for i in range(1, upper.count())) and upper.count() > 1
	field = gui.settings.description
	field.setPlainText("説明")
	field.moveCursor(QTextCursor.MoveOperation.End)
	QTest.keyClick(field, Qt.Key.Key_Return)
	QTest.keyClicks(field, "next")
	# Enter は改行とし、ほかへ移ったときに 1 度だけ決める
	assert s.floor.description == "" and box.isVisible()
	steps = len(s.steps)
	for reason in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.TabFocusReason, Qt.FocusReason.TabFocusReason):
		QApplication.sendEvent(field, QFocusEvent(QFocusEvent.Type.FocusOut, reason))
		assert s.floor.description == ("" if reason == Qt.FocusReason.PopupFocusReason else "説明\nnext")
	s.flush()
	assert len(s.steps) == steps + 1
	# 長さの上限を超える分は入らない
	field.setPlainText("あ" * field.limit)
	field.moveCursor(QTextCursor.MoveOperation.End)
	QTest.keyClicks(field, "bc")
	assert field.toPlainText() == "あ" * field.limit
	s.undo()
	assert field.toPlainText() == ""
	# 閉じる前と保存の前に、入力の途中の値を確定する
	monkeypatch.setattr(windows.QApplication, "focusWidget", lambda: field)
	cleared = []
	monkeypatch.setattr(field, "clearFocus", lambda: cleared.append(1))
	gui._settle_input()
	assert cleared
	box.close()
	assert gui.isVisible() and not box.isVisible()


def test_wheel_needs_focus(gui):
	"""入力欄は、フォーカスがある間だけホイールで変わる。なければ、外側の領域がスクロールする。"""
	box = gui.floor_setting
	gui.open_dialog(box)
	box.resize(box.width(), 160)
	QTest.qWait(20)
	area = box.findChild(panels.QScrollArea)
	bar = area.verticalScrollBar()
	fields = [w for kind in (panels.Decimal, panels.Whole, panels.Choice) for w in gui.findChildren(kind)]
	assert fields and all(w.focusPolicy() == Qt.FocusPolicy.StrongFocus for w in fields)
	# 標準の入力欄が残っていない
	assert not [w for w in gui.findChildren(windows.QWidget) if type(w).__name__ in ("QSpinBox", "QDoubleSpinBox", "QComboBox")]
	number = next(w for w in area.findChildren(panels.Whole) if w.isVisible() and w.isEnabled())
	choice = next(w for w in area.findChildren(panels.Choice) if w.isVisible() and w.isEnabled() and w.count() > 1)
	number.setFocus()
	assert number.hasFocus()

	def turn(field):
		# 外側の領域へ回るのは、ウィンドウから届いたイベントだけ
		area.ensureWidgetVisible(field)
		QTest.wheelEvent(box.windowHandle(), QPointF(field.mapTo(box, field.rect().center())), QPoint(0, -120))
		QTest.qWait(10)
	before = number.value()
	turn(number)
	assert number.value() < before
	for field, value in ((number, number.value), (choice, choice.currentIndex)):
		area.setFocus()
		assert not field.hasFocus()
		bar.setValue(0)
		area.ensureWidgetVisible(field)
		before, top = value(), bar.value()
		turn(field)
		assert value() == before and bar.value() > top and not field.hasFocus()


def test_space_modes(gui, ok):
	"""「空間」の間だけ、地図の左下に「作成」「削除」「選択」を出し、選び直すと、最後に選んだものに戻す。切り替えても、ボタンと地図を動かさない。"""
	s, b = gui.session, gui.board
	modes, clips = b.modes, b.clips
	assert "space" in gui.tools and not {"cell", "unused", "select"} & {*gui.tools}
	assert [w.text() for w in modes.buttons.values()] == ["作成", "削除", "選択"]
	def state():
		found = [n for n, w in modes.buttons.items() if w.isChecked()]
		return found, modes.isVisible(), clips.isVisible(), gui.tools["space"].isChecked()
	push_tool(gui, "select")
	assert state() == (["select"], True, True, True)
	place = modes.geometry(), b.scale, b.origin
	assert modes.geometry().bottom() < clips.y() and b.screen(0, 0).y() <= modes.y()
	for name in ("cell", "unused", "select", "cell"):
		QTest.mouseClick(modes.buttons[name], LEFT)
		assert s.tool == name and state() == ([name], True, name == "select", True) and (modes.geometry(), b.scale, b.origin) == place
		assert gui.tip.text() == windows.MODES[name][1]
	for name in ("wall", "prop"):
		gui.tools[name].trigger()
		assert not modes.isVisible() and not clips.isVisible() and not gui.tools["space"].isChecked()
		gui.tools["space"].trigger()
		assert s.tool == "cell" and state() == (["cell"], True, False, True)
	# 「空間」をもう一度押しても変わらない
	gui.tools["space"].trigger()
	assert s.tool == "cell"
	# AI の作業中は「選択」だけにし、最後に選んだものは変えない
	ok("work", "begin", "直す")
	s.poll()
	assert s.tool == "select" and [w.isEnabled() for w in modes.buttons.values()] == [False, False, True] and gui.tools["space"].isEnabled()
	ok("work", "end")
	s.poll()
	assert all(w.isEnabled() for w in modes.buttons.values())
	push_tool(gui, "wall")
	gui.tools["space"].trigger()
	assert s.tool == "cell"


def test_space_tools_only_spaces(gui, twin):
	"""「空間」の「作成」は空間を作ってプレイヤーを移すだけ、「空間」の「選択」は空間を選ぶだけで、どこを何度押しても、パーツは選ばない。"""
	s, b = gui.session, gui.board
	s.edit(("prop add", {"at": [3, 3], "slot": 0}))
	twin("prop", "add", "f", "3,3", "--slot", 0)
	s.choose("cell")
	click(b, 9.5, 6.5)
	twin("cell", "f", "--rect", "9,6,1,1", "--use", "on")
	assert s.floor.used(9, 6)
	click(b, 3.5, 4.5)
	assert s.walker.at == (3, 4) and s.rect is None
	same(gui, twin)
	before = s.floor.to_json()
	s.choose("select")
	for u, v in ((3.5, 3.5), (3.5, 3.5), (3.5, 3.95), (3.05, 3.05), (3.5, 3.5)):
		click(b, u, v)
		assert (s.rect, s.place, s.prop) == ([3, 3, 1, 1], None, None)
	drag(b, (3.5, 3.5), (4.5, 5.5))
	assert s.rect == [3, 3, 2, 3] and s.floor.props[0]["at"] == [3, 3]
	click(b, 11.5, 8.5)
	assert s.rect is None and s.floor.to_json() == before


def test_last_row_is_reachable(gui):
	"""地図の端まで動かせば、最も下のグリッドが、重ねたボタンに隠れない。"""
	b = gui.board
	for steps in (0, 8):
		wheel(b, steps)
		b.scroll_to(0, 1e6)
		assert b.screen(0, 0).y() <= b.modes.y()
