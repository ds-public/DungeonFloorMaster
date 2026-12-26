"""部品の説明（TIPS）。"""

import json

import pytest
from test_gui import app, gui, made, parts, root, template, twin  # noqa: F401

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QHelpEvent, QHoverEvent
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QMenuBar, QPushButton

from dungeon_floor_master.floor import environment, operations
from dungeon_floor_master.gui import dialogs, panels, start, tips
from dungeon_floor_master.gui.tips import Tips


@pytest.fixture(autouse=True)
def fresh(app, monkeypatch):  # noqa: F811
	# 表示しない試験の環境では、アプリが使用中にならない
	monkeypatch.setattr(tips, "active", lambda: True)
	Tips.enabled, Tips.busy = True, False
	yield
	Tips.shared().hide()
	Tips.enabled, Tips.busy = True, False


def enter(widget, at=(2, 2)):
	p = QPointF(*at)
	QApplication.sendEvent(widget, QEnterEvent(p, p, p))


def send(widget, kind):
	QApplication.sendEvent(widget, QEvent(kind))


def shown(window):
	label = window.findChild(QLabel, "tips", Qt.FindChildOption.FindDirectChildrenOnly)
	return label.text() if label and label.isVisible() else None


def test_everything_is_described(gui):  # noqa: F811
	"""操作できるすべての部品とメニューの項目に、説明がある。"""
	s = gui.session
	s.edit(("prop add", {"at": [3, 3], "slot": 0, "anchor": "floor"}))
	s.select([3, 3, 1, 1], None, 0)
	assert tips.missing(gui) == []
	assert all(b.tabToolTip(i) for b in (gui.layouts, gui.tabs.tabBar()) for i in range(b.count()))
	for menu in (*(a.menu() for a in gui.menuBar().actions()), gui.floors._menu()):
		assert [a.text() for a in menu.actions() if not a.isSeparator() and not a.text().startswith("DungeonFloorMaster") and not tips.action_message(a)] == []
	boxes = [dialogs.PartDialog(gui, s, "wall", 2, lambda *_: None), dialogs.ProjectDialog(gui, s), dialogs.PreviewDialog(gui, s), dialogs.NewFloor(gui, s), dialogs.ChangeSet(gui, s), start.Start([str(s.root)], gui), start.NewProject(gui, s.root), panels.LayerDialog(gui, environment.full_layer({"texture": "test_set/wall"}), ["test_set/wall"]), *(dialogs.OperationDialog(gui, s, n) for n in operations.OPERATIONS)]
	for box in boxes:
		assert tips.missing(box) == [], box.windowTitle()
		box.deleteLater()


def test_shows_at_once_and_hides(gui):  # noqa: F811
	copy = next(b for b in gui.board.clips.findChildren(QPushButton) if b.text() == "東西反転")
	for kind in (QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.Leave):
		enter(copy)
		assert shown(gui) == "選んだ範囲の、東と西を入れ替える"
		send(copy, kind)
		assert shown(gui) is None
	enter(gui.toolbar.widgetForAction(gui.tools["wall"]))
	assert "境界" in shown(gui)
	flags = gui.findChild(QLabel, "tips").windowFlags()
	assert flags & Qt.WindowType.WindowTransparentForInput and flags & Qt.WindowType.WindowDoesNotAcceptFocus


def test_tabs_and_borders(gui):  # noqa: F811
	bar = gui.layouts
	enter(bar, bar.tabRect(1).center().toTuple())
	assert shown(gui) == "プレビューだけを表示する（Ctrl+2）"
	p = QPointF(bar.tabRect(2).center())
	QApplication.sendEvent(bar, QHoverEvent(QEvent.Type.HoverMove, p, p, p))
	assert shown(gui) == "地図だけを表示する（Ctrl+3）"
	enter(gui.pair.handle(1))
	assert shown(gui) == tips.BORDER
	gui.open_dialog(gui.floor_setting)
	box = gui.settings.screen
	enter(box, (20, 5))
	assert shown(gui.floor_setting) == tips.SCREEN_TITLE
	p = QPointF(20, 100)
	QApplication.sendEvent(box, QHoverEvent(QEvent.Type.HoverMove, p, p, p))
	assert shown(gui) is None


def test_list_waits(gui):  # noqa: F811
	"""一覧では、マウスが止まったときに出し、動かすと消す。"""
	gui.open_dialog(gui.choosing)
	inner = gui.floors.list.viewport()
	enter(gui.floors.list)
	enter(inner)
	assert shown(gui.choosing) is None
	p = inner.rect().center()
	QApplication.sendEvent(inner, QHelpEvent(QEvent.Type.ToolTip, p, inner.mapToGlobal(p)))
	assert shown(gui.choosing) == tips.FLOOR_LIST
	p = QPointF(p)
	QApplication.sendEvent(inner, QHoverEvent(QEvent.Type.HoverMove, p, p, p))
	assert shown(gui.choosing) is None


def test_menu(gui):  # noqa: F811
	bar = gui.findChild(QMenuBar)
	edit = next(a for a in bar.actions() if a.text() == "編集")
	bar.hovered.emit(edit)
	assert shown(gui) == "元に戻す、コピーする、貼り付ける"
	Tips.shared().hide()
	menu = edit.menu()
	assert isinstance(menu, QMenu)
	menu.popup(gui.mapToGlobal(gui.rect().center()))
	menu.hovered.emit(menu.actions()[0])
	assert shown(menu) == "直前の変更を取り消す（Ctrl+Z）"
	menu.hide()
	assert shown(menu) is None


def test_reasons_and_range(gui, ok):  # noqa: F811
	assert not gui.distance.isEnabled() and "今は使えません: 「表示距離" in tips.message(gui.distance)
	gui.auto.setChecked(False)
	assert "今は使えません" not in tips.message(gui.distance)
	assert "入力できる範囲: 0～20" in tips.message(gui.zones.fields["light.power"][1][0])
	ok("work", "begin", "壁を直す")
	gui.session.poll()
	assert "AI が作業中" in tips.message(gui.floors.add) and "AI が作業中" in tips.message(gui.selection.place)
	ok("work", "end")
	gui.session.poll()
	assert "AI が作業中" not in tips.message(gui.floors.add)


def test_switch(gui):  # noqa: F811
	"""メニューと右下のチェックボックスを連動させ、設定を残す。"""
	kept = []
	gui.keep_tips = kept.append
	assert gui.tips_action.isChecked() and gui.tips_box.isChecked() and gui.tips_box.parent() is gui.statusBar()
	enter(gui.adjust)
	assert shown(gui)
	gui.tips_box.click()
	assert shown(gui) is None and not gui.tips_action.isChecked()
	enter(gui.adjust)
	assert shown(gui) is None
	gui.tips_action.trigger()
	assert gui.tips_box.isChecked() and Tips.enabled and kept == [False, True]
	enter(gui.adjust)
	assert shown(gui)


def test_other_application(gui, monkeypatch):  # noqa: F811
	"""ほかのアプリの使用中に出すと、主画面がダイアログの手前に回り込む。"""
	enter(gui.adjust)
	QApplication.instance().applicationStateChanged.emit(Qt.ApplicationState.ApplicationInactive)
	assert shown(gui) is None
	monkeypatch.setattr(tips, "active", lambda: False)
	enter(gui.adjust)
	assert shown(gui) is None


def test_slot_names_and_memos(gui, parts):  # noqa: F811
	"""スロットの一覧に表示用の名前を出し、名前に重ねるとメモ、縮小画像に重ねると一覧の説明を出す。"""
	path, s, slots = parts / "parts.json", gui.session, gui.slots
	value = json.loads(path.read_text(encoding="utf-8"))
	for p in value["parts"]:
		p.update({"wall": {"name": "レンガの壁", "memo": "通路に使う\n基本の壁"}, "frame": {"name": "入口"}, "door": {"memo": "木の扉"}}.get(p["id"], {}))
	path.write_text(json.dumps(value), encoding="utf-8")
	s.poll()
	s.edit(("slot set", {"kind": "wall", "number": 7, "part": "test_set/frame", "door": "test_set/door"}), ("slot set", {"kind": "wall", "number": 8, "part": "test_set/wall"}), ("slot set", {"kind": "wall", "number": 9, "part": "test_set/wall_b"}))
	s.choose("wall", 8)
	rows = {i.data(panels.ROLE): i for i in map(slots.list.item, range(slots.list.count()))}
	assert [rows[n].text() for n in (7, 8, 9)] == ["7　入口 + door", "8　レンガの壁", "9　wall_b"]
	inner = slots.list.viewport()
	def rest(number, x):
		slots.list.scrollToItem(rows[number])
		at = slots.list.visualItemRect(rows[number]).topLeft() + QPoint(x, 10)
		QApplication.sendEvent(inner, QHelpEvent(QEvent.Type.ToolTip, at, inner.mapToGlobal(at)))
		return shown(gui)
	name, icon = panels.ICON + 12, panels.ICON // 2
	assert [rest(8, name), rest(7, name)] == ["通路に使う\n基本の壁", "木の扉"]
	assert [rest(8, icon), rest(7, icon), rest(9, name), rest(0, name)] == [tips.SLOT_LIST] * 4
