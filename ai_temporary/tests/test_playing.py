"""プレビューの画面でのアニメーションの再生。OpenGL で実際に描くため、test_gui.py とは分ける。"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_lights import dark, parts, plain  # noqa: F401
from test_view import made  # noqa: F401

from dungeon_floor_master.gui import placement, preview, window as windows
from dungeon_floor_master.gui.session import Session


@pytest.fixture(scope="module")
def app():
	preview.surface()
	app = QApplication.instance() or QApplication([])
	if app.platformName() == "offscreen":
		pytest.skip("test_gui.py と同じプロセスでは OpenGL を使えない。このファイルだけで実行する")
	return app


def test_window(ok, dark, app, root):
	"""動くものがある間だけ描き続け、P で止まる。"""
	ok("project", "effect", "add", "mist", "--size", "1,1,1")
	ok("slot", "set", dark, "prop", 3, "effect/mist")
	ok("prop", "add", dark, "1,1", "--slot", 3)
	session = Session(root)
	window = windows.MainWindow(session)
	window.icons.usable = False
	# 画面には出さず、描画だけを行う
	window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
	window.resize(1500, 900)
	# 実際の起動と同じ手順で表示する。窓の位置を覚える処理が、画面の部品を壊さないことも確かめる
	placement.show(window, root)
	p = window.preview
	try:
		p.instant = True
		session.select([1, 2, 1, 1])
		QTest.qWait(200)
		assert p.scene.playing and p.clock.isActive() and p.time > 0
		assert p.elapsed > 0 and window.cost.text() == f"描画 {p.elapsed:.1f} ms" and window.cost.isVisibleTo(window)
		shown = []
		p.measured.connect(lambda _: shown.append(window.cost.text()))
		QTest.qWait(1500)
		assert len(shown) >= 2 and shown[-1] == f"描画 {p.elapsed:.1f} ms"
		# 描いても、次に描くまでの時間を数え直さない
		number = p.clock.timerId()
		p.grabFramebuffer()
		assert p.clock.timerId() == number
		window.halt.setChecked(True)
		QTest.qWait(700)
		stopped = p.time
		assert p.paused and not p.clock.isActive()
		p.update()
		QTest.qWait(60)
		assert p.time == stopped
		window.halt.setChecked(False)
		QTest.qWait(100)
		assert not p.paused and p.time > stopped
		for _ in range(2):
			p.turn(1)
		QTest.qWait(60)
		assert [v[0] for v in p.names.items] == ["mist"]
		p.show_effects(False)
		QTest.qWait(60)
		assert p.names.items == []
		# 隠れている間は描かない
		window.hide()
		QTest.qWait(100)
		assert not p.clock.isActive()
	finally:
		window.close()
		window.deleteLater()
		QTest.qWait(5)
