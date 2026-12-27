"""3D プレビュー。画像を読み戻さず、画面へ直接描く。"""

import os
import time

import moderngl
import numpy as np
from dungeon_kit.render import Renderer
from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton, QWidget

from ..errors import ToolError
from ..floor import cells, environment, family
from ..layout.arrange import HEADING, NUMBERS, PROP, Layout, aim
from ..preview.scene import Scene
from . import moving, theme
from .session import CARRY, NONE, STAIRS, SWAPS

MOVE_TIME, DOOR_TIME = .25, 1.0
CLOSEST, ZOOM_STEP = 10.0, 1.2		# 拡大の上限と、ホイールの 1 目盛りの倍率
FARTHEST, BACK_STEP = 5.0, .5		# カメラを後ろへ下げる上限と、ホイールの 1 目盛りの長さ（m）
CATCH = 18				# 取り付け位置の印に吸い付く距離（画素）
SAMPLE = .5				# 処理時間を測る間隔（秒）。これより短いと、数字が読み取れない
SLIP = 4					# この距離（画素）を超えて動かすまでは、クリックとみなす
WALK = {Qt.Key.Key_W: "forward", Qt.Key.Key_Up: "forward", Qt.Key.Key_S: "back", Qt.Key.Key_Down: "back", Qt.Key.Key_Q: "left", Qt.Key.Key_E: "right"}
TURN = {Qt.Key.Key_A: -1, Qt.Key.Key_Left: -1, Qt.Key.Key_D: 1, Qt.Key.Key_Right: 1}


def surface():
	"""画面に描くための設定。QApplication を作る前に呼ぶ。"""
	form = QSurfaceFormat()
	form.setVersion(3, 3)
	form.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
	QSurfaceFormat.setDefaultFormat(form)


class Marks(QWidget):
	"""エフェクトの名前。描画に重ねて表示する。"""

	def __init__(self, parent):
		super().__init__(parent)
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
		self.items = []

	def show_items(self, items):
		if items != self.items:
			self.items = items
			self.update()

	def paintEvent(self, event):
		painter = QPainter(self)
		for text, x, y in self.items:
			box = painter.fontMetrics().boundingRect(text).adjusted(-5, -2, 5, 2)
			box.moveCenter(QPointF(x * self.width(), y * self.height() - box.height() / 2 - 3).toPoint())
			painter.fillRect(box, QColor(0, 0, 0, 160))
			painter.setPen(QColor(255, 200, 90))
			painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


class Dots(QWidget):
	"""取り付け位置の印。一覧から置物をドラッグしている間だけ、描画に重ねて表示する。"""

	def __init__(self, parent):
		super().__init__(parent)
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
		self.points, self.chosen = [], None

	def show_points(self, points, chosen=None):
		"""points は画素での位置、chosen は付ける所の番号。"""
		if (points, chosen) != (self.points, self.chosen):
			self.points, self.chosen = points, chosen
			self.update()

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing)
		for i, p in enumerate(self.points):
			if p is not None:
				on = i == self.chosen
				painter.setBrush(QColor(255, 160, 0) if on else QColor(20, 21, 24, 130))
				size = 9 if on else 7
				# 明るい所でも暗い所でも見えるよう、黒い縁の内側に白い輪を描く
				for color, width in (((0, 0, 0, 200), 5), ((255, 255, 255), 2)):
					painter.setPen(QPen(QColor(*color), width))
					painter.drawEllipse(p, size, size)


class Modes(QWidget):
	"""選んだパーツを変えるボタン。置物では、マウスでどう変えるかを選び、回転では、回す軸のボタンも出す。階段では、その場で回す。"""

	picked, turned, spun, removed = Signal(str), Signal(str), Signal(int), Signal()

	def __init__(self, parent):
		super().__init__(parent)
		self.setCursor(Qt.CursorShape.ArrowCursor)
		line = QHBoxLayout(self)
		line.setContentsMargins(0, 0, 0, 0)
		line.setSpacing(0)
		self.modes = self._row(line, {"move": "移動", "turn": "回転", "size": "拡縮"}, self.picked, dict.fromkeys(("move", "turn", "size"), ("#3C6EA5", "white")))
		line.addSpacing(8)
		self.axes = self._row(line, {"x": "X", "y": "Y", "z": "Z"}, self.turned, {"x": ("#C8372D", "white"), "y": ("#2E9E3E", "white"), "z": ("#3A68E0", "white")})
		self.modes["move"].setChecked(True)
		self.spins = [self._button(line, text, lambda _=False, n=steps: self.spun.emit(n)) for text, steps in (("左90度回転", -1), ("右90度回転", 1))]
		line.addSpacing(8)
		self.delete = self._button(line, "削除", lambda _=False: self.removed.emit())

	def _button(self, line, text, run):
		button = QPushButton(text, focusPolicy=Qt.FocusPolicy.NoFocus, clicked=run)
		button.setStyleSheet(theme.OVERLAY.format("#3C6EA5", "white"))
		line.addWidget(button)
		return button

	def _row(self, line, texts, signal, colors):
		group, out = QButtonGroup(self), {}
		for name, text in texts.items():
			out[name] = QPushButton(text, checkable=True, focusPolicy=Qt.FocusPolicy.NoFocus)
			out[name].setStyleSheet(theme.OVERLAY.format(*colors[name]))
			out[name].clicked.connect(lambda _, n=name: signal.emit(n))
			group.addButton(out[name])
			line.addWidget(out[name])
		return out

	def show_state(self, kind, able, mode, letter, free):
		"""kind は選んだものの扱い（Session.part）、able は編集できるか、letter は回す軸、free は軸を選べるか。"""
		for name, button in self.modes.items():
			button.setChecked(name == mode)
			button.setVisible(kind == "prop")
			button.setEnabled(able)
		for button in self.spins:
			button.setVisible(kind == "stairs")
			button.setEnabled(able)
		self.delete.setEnabled(able)
		for name, button in self.axes.items():
			button.setVisible(able and kind == "prop" and mode == "turn")
			button.setEnabled(free or name == letter)
			button.setChecked(name == letter)
		self.adjustSize()


class PreviewView(QOpenGLWidget):
	"""歩く操作は、描画の環境がなくても動く。

	拡大では、キャンバス（100% で表示する画像）を大きくし、その一部を表示する。画像を引き伸ばさず、見える部分だけを描き直す。
	"""

	distanceChanged = Signal()
	zoomed = Signal()			# 倍率
	scrolled = Signal()			# キャンバスの中の、表示する位置
	picked = Signal(int, int)	# クリックで選んだもののあるグリッド
	measured = Signal(float)	# 1 フレームの処理時間（ミリ秒）
	dragged = Signal(object)	# ドラッグで動かしている置物（面を親とする形）。終わったら None

	def __init__(self, session):
		super().__init__()
		self.session = session
		self.renderer = self.scene = self.travel = self.grip = self.pressed = None
		self.held = None		# つかんだ置物。(番号, 動かすもの, 動かない軸, 視線, つかんだ点, つかんだ矢印の軸)
		self.slid = None		# つかんだ置物を動かした結果。(prop set に渡す値, 置物, 動き)
		self.at = None			# 置物を動かしているマウスの位置
		self.twin = False		# 動かす代わりに、複製するか。Ctrl を押している間
		self.axis = None		# 選んだ軸の番号
		self.mode = "move"		# 選んだ置物の変え方。move、turn、size
		self.ring = self.began = None		# 選んだ置物を回す輪と、つかんだときのマウスの位置
		self.swing, self.instant, self.look, self.elapsed = {}, False, 0.0, 0.0
		self.sampled = 0.0		# 処理時間を最後に測った時刻
		self.canvas, self.zoom, self.corner = QSize(1, 1), 1.0, (0.0, 0.0)		# 100% の大きさ、倍率、表示する部分の左上（全体を 1 とする）
		self.back = 0.0			# カメラを後ろへ下げた長さ（m）。拡大していないときだけ、0 より大きくなる
		self.stale, self.warned = True, 0
		# time は続けて再生するアニメーションの時刻、last はそれを進めた時刻
		self.paused, self.time, self.last, self.effects = False, 0.0, None, True
		self.overlays = True		# 3D の上に、アウトラインや矢印、枠、ボタンなどを重ねるか
		self.names, self.dots = Marks(self), Dots(self)
		self.joints = []		# 一覧からドラッグしている置物を付けられる位置
		self.target = None		# 一覧からのドラッグで、落とすと差し替わるもの (X, Y, 場所の番号)
		self.rotate = None		# T で、選んだものの向きを変える処理
		self.spin = None		# 選んだ階段を、右へ 90 度ずつ回す処理
		self.remove = None		# Delete で、選んだパーツを消す処理
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.setMouseTracking(True)
		self.setAcceptDrops(True)
		self.ghost = QLabel("壁抜け中", self)
		self.ghost.setStyleSheet("background: rgba(160, 60, 30, 210); color: white; padding: 4px 10px; font-weight: bold;")
		self.ghost.hide()
		self.modes = Modes(self)
		self.modes.picked.connect(self.set_mode)
		self.modes.turned.connect(self.set_axis)
		self.modes.spun.connect(lambda steps: self.spin(steps))
		self.modes.removed.connect(lambda: self.remove() if self.held is None else None)
		self.modes.move(10, 10)
		self.ghost.move(10, 14 + self.modes.sizeHint().height())
		self.value = QLabel("", self)		# 回している角度か、変えている縮尺か、複製の案内
		self.value.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
		self.value.setStyleSheet("background: rgba(20, 21, 24, 215); color: white; padding: 3px 8px; font-weight: bold;")
		self.value.hide()
		self.message = QLabel("", self, alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
		self.message.setStyleSheet("background: rgba(20, 21, 24, 235); color: #BEBEBE;")
		self.message.hide()
		self.clock = QTimer(self, interval=8, timeout=self._tick)
		self.clock.setTimerType(Qt.TimerType.PreciseTimer)
		session.floorOpened.connect(self.reload)
		session.projectChanged.connect(self._renew)
		session.floorChanged.connect(self._edited)
		session.moved.connect(self._moved)
		session.clockChanged.connect(self._clock)
		session.selectionChanged.connect(self._selected)
		session.workChanged.connect(self._locked)
		self._show_modes()

	#-----------------------------------------------------------
	# 描画

	def initializeGL(self):
		self._close()
		self.renderer = Renderer((64, 64), context=moderngl.create_context(require=330))
		self.context().aboutToBeDestroyed.connect(self._lost)
		self.stale = True

	def _lost(self):
		self.makeCurrent()
		self._close()
		self.doneCurrent()

	def _close(self):
		self.scene = None
		if self.renderer:
			self.renderer.close()
			self.renderer = None

	def paintGL(self):
		ratio = self.devicePixelRatioF()
		size = max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio))
		began, output = time.perf_counter(), self.defaultFramebufferObject()
		session = self.session
		if self.renderer is None or session.floor is None:
			self._say("" if session.floor else "フロアがありません")
			return
		try:
			if self.renderer.size != size:
				self.renderer.resize(size)
			if self.stale or self.scene is None:
				self.scene = Scene(session.project, session.floor, self.renderer, session.walker.cell, session.distance, session.clock)
				self.stale, self.warned = False, 0
				# フォグに合わせた表示距離が決まったので、描き終えてから上の欄に示す
				QTimer.singleShot(0, self, self.distanceChanged.emit)
			position, heading, pitch = self._where()
			self._advance()
			self.scene.effects = self.effects and self.overlays
			self.scene.choose((self.target or self._spot()) if self.overlays else None)
			self.scene.axis = self.axis
			self._mark()
			self.scene.back = self.back
			self.scene.draw(heading, pitch, position, self._openness(), output, self.time, time.monotonic(), self.part(), ratio)
			self.names.show_items([(self.session.project.parts.about(f"effect/{n}").get("name") or n, x, y) for n, x, y in self.scene.marks] if self.scene.effects else [])
			self._say("")
			if self._running() and not self.clock.isActive():
				# 動いているときに始め直すと、間隔が、描く時間の分だけ延びる
				self.clock.start()
		except (ToolError, OSError, ValueError, KeyError) as e:
			self._say(f"表示できません: {e}")
			return
		for w in self.scene.library.warnings[self.warned:]:
			session.notice.emit(f"{w['target']}: {w['message']}")
		self.warned = len(self.scene.library.warnings)
		now = time.perf_counter()
		if now - self.sampled >= SAMPLE:
			# GPU の描画が終わるまでを測る。待つと動きが遅くなり得るため、表示を変えるときだけ行う
			self.renderer.ctx.finish()
			now = self.sampled = time.perf_counter()
			self.elapsed = (now - began) * 1000
			self.measured.emit(self.elapsed)

	def _advance(self):
		"""アニメーションの時刻を進める。画面が長く止まった後に、動きが飛ばないようにする。"""
		now = time.monotonic()
		if self.scene.playing and not self.paused:
			self.time += min(now - (self.last or now), .2)
		self.last = now

	def _running(self):
		"""操作がなくても、描き直しを続けるか。"""
		return self.isVisible() and self.scene is not None and (self.scene.changing or self.scene.playing and not self.paused)

	def set_paused(self, on):
		self.paused = on
		self.update()

	def show_effects(self, on):
		self.effects = on
		self.update()

	def _say(self, text):
		if self.message.text() != text or self.message.isVisible() != bool(text):
			self.message.setText(text)
			self.message.setVisible(bool(text))

	def resizeEvent(self, event):
		super().resizeEvent(event)
		self.message.setGeometry(self.rect())
		self.names.setGeometry(self.rect())
		self.dots.setGeometry(self.rect())

	def reload(self):
		"""フロアを開き直す。"""
		self.release()
		self.stop()
		self.look = 0.0
		self.stale = True
		self.distanceChanged.emit()
		self.update()

	def _renew(self):
		"""画角を合わせる。すべて読み直すのは、パーツが変わったときだけにする。"""
		if self.scene:
			self.scene.fov = float(self.session.project.preview["fov"])
			self.update()
		if self.scene and self.scene.view.parts is not self.session.project.parts:
			self.stale = True
			self.update()

	def _edited(self, changed):
		self.release()
		if self.scene and not self.stale:
			# 新しいパーツを GPU に載せるため、画面の環境を選ぶ
			self.makeCurrent()
			self.scene.replace(self.session.floor, self.session.project.parts)
			self.scene.move(self.session.walker.cell)
			self.doneCurrent()
		self._show_modes()
		self.distanceChanged.emit()
		self.update()

	def _moved(self):
		self._swing(self.session.walker.shut(), False)
		if self.scene and not self.stale:
			self.scene.move(self.session.walker.cell)
		self.distanceChanged.emit()
		self.update()

	#-----------------------------------------------------------
	# 拡大

	def extent(self):
		"""拡大したキャンバスの (幅, 高さ)。"""
		return self.canvas.width() * self.zoom, self.canvas.height() * self.zoom

	def room(self):
		"""スクロールできる (横, 縦) の長さ。"""
		w, h = self.extent()
		return max(0.0, w - self.width()), max(0.0, h - self.height())

	def offset(self):
		"""キャンバスの左上から見た、表示する部分の位置。"""
		return tuple(c * e for c, e in zip(self.corner, self.extent()))

	def part(self):
		"""表示する部分の (左, 上, 幅, 高さ)。キャンバスの全体を 1 とする。全体を表示していれば None。"""
		if self.zoom == 1:
			return None
		w, h = self.extent()
		return *self.corner, self.width() / w, self.height() / h

	def scroll_to(self, x=None, y=None):
		"""表示する部分を動かす。キャンバスの端で止める。"""
		at = (min(max(o if v is None else v, 0.0), r) for v, o, r in zip((x, y), self.offset(), self.room()))
		self.corner = tuple(a / e for a, e in zip(at, self.extent()))
		self.update()
		self.scrolled.emit()

	def magnify(self, zoom, pos=QPointF(0, 0)):
		"""pos にあるものを動かさずに、倍率を変える。"""
		zoom = min(CLOSEST, max(1.0, zoom))
		if zoom == self.zoom:
			return
		at = [o + p for o, p in zip(self.offset(), pos.toTuple())]
		rate, self.zoom = zoom / self.zoom, zoom
		# スクロールバーの出し入れで表示範囲の大きさが変わるため、その後で位置を決める
		self.zoomed.emit()
		self.scroll_to(*(a * rate - p for a, p in zip(at, pos.toTuple())))

	def retreat(self, back):
		"""カメラを、視線の反対へ back（m）だけ下げる。向きは変えない。"""
		back = min(FARTHEST, max(0.0, round(back, 3)))
		if back != self.back:
			self.back = back
			self.zoomed.emit()
			self.update()

	#-----------------------------------------------------------
	# 視点

	def _aim(self):
		walker = self.session.walker
		return tuple(walker.cell), HEADING[walker.facing] + self.look, self.session.pitch

	def _where(self):
		"""描く位置と、左右と上下の向き。移動の途中では、その間の値。"""
		if not self.travel:
			return self._aim()
		(p0, h0, v0), (p1, h1, v1), began = self.travel
		t = min(1.0, (time.monotonic() - began) / MOVE_TIME)
		t = t * t * (3 - 2 * t)
		return tuple(a + (b - a) * t for a, b in zip(p0, p1)), h0 + (h1 - h0) * t, v0 + (v1 - v0) * t

	def _openness(self):
		out = {k: float(v) for k, v in self.session.walker.opened.items()}
		for door, (opening, began, side) in self.swing.items():
			t = min(1.0, (time.monotonic() - began) / DOOR_TIME)
			out[door] = side * (t if opening else 1 - t)
		return out

	def _tick(self):
		now = time.monotonic()
		if self.travel and now - self.travel[2] >= MOVE_TIME:
			self.travel = None
		self.swing = {d: v for d, v in self.swing.items() if now - v[1] < DOOR_TIME}
		if not self.travel and not self.swing and not self._running():
			self.clock.stop()
		# 立ち止まって灯りの揺らぎを見ているだけの間は、描く回数を抑える
		self.clock.setInterval(8 if self.travel or self.swing else 16)
		self.update()

	def stop(self):
		self.travel, self.swing = None, {}
		self.clock.stop()

	def _go(self, start):
		"""start から、今の現在地と向きまで動かす。近い方へ回る。"""
		cell, heading, pitch = self._aim()
		if not self.instant:
			heading = start[1] + (heading - start[1] + 180) % 360 - 180
			self.travel = (start, (cell, heading, pitch), time.monotonic())
			self.clock.start()
		self.session.followed(start[0] != cell)

	def walk(self, way):
		"""歩く。見回していた視線は、正面に戻す。閉じた扉へ前進すると扉を開け、開ききるまでは進まない。"""
		if self.travel or self.slid or self.session.floor is None:
			return
		walker, view = self.session.walker, self.session.view
		edge = view.edge(*walker.at, walker.facing) if way == "forward" and not walker.ghost and view.door(*walker.at, walker.facing) else None
		if edge and edge in self.swing:
			return
		start = self._aim()
		self.look = self.session.pitch = 0.0
		if edge and edge not in walker.opened:
			walker.toggle()
			self._swing({edge: walker.opened[edge]}, True)
			result = "opened"
		else:
			result = walker.go(way)
		if result == "moved" or start != self._aim():
			self._go(start)
		if result == "door":
			self.session.notice.emit("扉が閉じています。扉の方を向いて前進すると、開きます")

	def turn(self, steps):
		if not self.travel and not self.slid and self.session.floor:
			start, self.look = self._aim(), 0.0
			self.session.walker.turn(steps)
			self._go(start)

	def face(self):
		"""視線を正面に戻す。"""
		if self.session.floor and not self.slid:
			start, self.look, self.session.pitch = self._aim(), 0.0, 0.0
			self._go(start)

	def aim(self):
		"""選んだものの中心へ、視線を向ける。プレイヤーの向きも、それに近い方角にする。グリッドだけを選んだときは、視線をプレイヤーの向きの正面に戻す。"""
		spot, walker = self._spot(), self.session.walker
		if spot is None and self.session.marked:
			self.face()
			return
		point = spot and self._layout().middle(spot)
		if point is None:
			return
		_, *start = self._where()
		heading, self.session.pitch = aim(*walker.at, start[0], point)
		self._head(heading)
		self._go((tuple(walker.cell), *start))

	def _head(self, heading):
		"""カメラを heading へ向け、プレイヤーの向きを、最も近い方角にする。方角が変わったら True。"""
		walker = self.session.walker
		facing = min(HEADING, key=lambda k: abs((heading - HEADING[k] + 180) % 360 - 180))
		changed, walker.facing = facing != walker.facing, facing
		self.look = (heading - HEADING[facing] + 180) % 360 - 180
		return changed

	def _swing(self, doors, opening):
		"""扉が開くか閉じる動きを始める。doors は、境界 → 開けた側。"""
		if not doors:
			return
		if not self.instant:
			self.swing.update((edge, (opening, time.monotonic(), side)) for edge, side in doors.items())
			self.clock.start()
		self.session.doorsChanged.emit()
		self.session.keeper.start()
		self.update()

	def set_ghost(self, on):
		if self.session.walker:
			self.session.walker.ghost = on
			self._show_ghost()
			self.session.doorsChanged.emit()

	def _clock(self):
		if self.scene:
			self.scene.set_clock(self.session.clock)
			self.distanceChanged.emit()
		self.update()

	def set_distance(self, value):
		"""表示距離。None なら、環境のフォグに合わせる。"""
		self.session.distance = value
		if self.scene:
			self.scene.wanted = value
			self.scene.move(self.session.walker.cell, True)
		self.session.keeper.start()
		self.update()

	#-----------------------------------------------------------
	# 選択

	def _selected(self):
		self.axis = None
		if self.grip is None:
			self.unsetCursor()
		self._show_modes()
		self.update()

	def _locked(self):
		if self.session.locked:
			self.release()
		self._show_modes()

	def _chosen(self):
		"""選んである、動かせる置物の番号。なければ None。"""
		session = self.session
		if session.floor is None or not session.marked or session.prop is None or session.rect[2:] != [1, 1]:
			return None
		there = cells.at_cell(session.floor, session.rect[:2])
		index = there[session.prop] if session.prop < len(there) else None
		return None if index is None or session.view.props[session.floor.props[index]["slot"]] in STAIRS else index

	def _show_modes(self):
		"""ボタンと輪を、選んであるパーツに合わせる。何も選んでいなければ、ボタンを隠す。"""
		index, view = self._chosen(), self.session.view
		self.ring = None if index is None else moving.ring(view, index)
		kind = self.session.part()
		self.modes.setVisible(self.overlays and kind is not None)
		self.modes.show_state(kind, not self.session.locked, self.mode, self.ring and self.ring.letter, index is not None and family.choosable(view, view.floor.props[index]))

	def show_overlays(self, on):
		"""3D の上に重ねるものを出すか。マウスで操作できない小窓では、すべて隠す。"""
		self.release()
		self.overlays = on
		self._show_modes()
		self._show_ghost()
		self.update()

	def _show_ghost(self):
		walker = self.session.walker
		self.ghost.setVisible(self.overlays and walker is not None and walker.ghost)

	def set_mode(self, mode):
		self.release()
		self.mode, self.axis = mode, None
		self._show_modes()
		self.update()

	def set_axis(self, axis):
		"""回す軸を変える。向きは、始めの姿勢に戻す。"""
		index = self._chosen()
		if index is not None and axis != self.ring.letter:
			number = self.session.floor.props[index]["id"]
			if self.session.edit(("prop set", {"id": number, "axis": axis})):
				self.session.pick(number, False)
		self._show_modes()

	def _mark(self):
		"""選んだ置物に描く印を、今の動作と角度に合わせる。"""
		scene, values = self.scene, self.slid[0] if self.slid else {}
		scene.mode = self.mode
		scene.ring = self.ring and (self.ring.pose(values.get("rotation")), "xyz".index(self.ring.letter))
		scene.gripped = self.mode != "move" and self.held is not None and self.held[5] is not None
		if not self.slid:
			scene.reach_up = 0.0

	def _layout(self):
		"""置いたものの配置。まだ描いていなければ、ここで求める。"""
		return self.scene.layout if self.scene and not self.stale else Layout(self.session.view)

	def _spot(self):
		"""選んだものの (X, Y, 場所の番号)。範囲の選択と、歩いて付いてきただけの選択では None。"""
		session = self.session
		if not session.marked or session.rect[2:] != [1, 1]:
			return None
		x, y = session.rect[:2]
		if session.prop is not None:
			return self._layout().spots[cells.at_cell(session.floor, [x, y])[session.prop]]
		return (x, y, NUMBERS[session.place]) if session.place else None

	def _ray(self, pos):
		position, heading, pitch = self._where()
		self.scene.back = self.back
		return self.scene.ray((pos.x() / self.width(), pos.y() / self.height()), heading, pitch, position, self.part())

	def _hit(self, ray, search):
		"""search は、Scene の hit、grasp、land など。ray には、joints では視点だけを渡す。"""
		# 絵の透明な所を GPU から読むため、画面の環境を選ぶ
		self.makeCurrent()
		self.scene.effects = self.effects
		found = search(ray, self._openness(), self.time)
		self.doneCurrent()
		return found

	def _ready(self):
		return self.scene is not None and not self.stale and not self.travel

	def pick(self, pos):
		"""pos に見えている、最も手前のものを選ぶ。軸の矢印があれば、その軸を選ぶ。何もなければ選択を解除する。"""
		if not self._ready():
			return
		self._mark()
		ray = self._ray(pos)
		axis = self.scene.axis_at(ray)
		if axis is not None:
			if self.mode == "move":
				self.axis = axis
				self.update()
			return
		found = self._hit(ray, self.scene.hit)
		self.axis = None
		self.take(found and found[0])

	#-----------------------------------------------------------
	# 置物のドラッグ

	def _over(self, ray):
		"""選んである、動かせる置物の上なら、当たった点。"""
		return None if self.session.locked else self._hit(ray, self.scene.grasp)

	def hold(self, pos):
		"""選んである置物か、その印（矢印、輪、つまみ）の上で押したら、つかむ。動かし始めるまでは、クリックかもしれない。"""
		if not self._ready() or self.session.locked:
			return
		self._mark()
		self.began = pos
		ray = self._ray(pos)
		arrow = self.scene.axis_at(ray)
		if arrow is not None:
			self.held = self._holding(ray, self.scene.loose(ray.eye).matrix[:3, 3].copy(), arrow)
			return
		point = self._over(ray)
		if point is not None:
			self.held = self._holding(ray, point)

	def _holding(self, ray, point, arrow=None):
		floor, spots = self.session.floor, self.scene.layout.spots
		index = spots.index(self._spot())
		family_ids = family.descendants(floor, floor.props[index]["id"])
		return index, {s for s, p in zip(spots, floor.props) if p["id"] in family_ids}, moving.normal(family.roots(floor)[index]["anchor"]), ray, point, arrow

	def slide(self, ray, fine=False, twin=False):
		"""つかんだ置物を、マウスの位置へ動かして見せる。twin なら、複製して見せる。保存は、離したときに 1 度だけ行う。"""
		index, _, axis, start, point, arrow = self.held
		way = moving.follow(start, ray, point, axis) if arrow is None else moving.along(start, ray, point, arrow)
		found = way is not None and moving.slide(self.session.view, index, (way[0], way[1], -way[2]), moving.FINE if fine else moving.STEP, self.scene.layout.wrap, arrow)
		if found:
			if arrow is not None:
				self.axis = arrow
			self.slid = found
			self.dragged.emit(found[1])
		if self.slid:
			self._show_slid(twin)

	def _show_slid(self, twin):
		"""動かした置物を描く。twin なら元の場所にも残し、複製できるかをマウスのそばに示す。"""
		(index, spots, *_), (values, _, (east, high, north)) = self.held, self.slid
		self.twin = twin
		self.scene.drag(spots, (east, high, -north), twin)
		self.value.setVisible(twin)
		if twin:
			full, text = self.session.copying(index, values.get("to"))
			self._tell(text, self.at)
			self.setCursor(Qt.CursorShape.ForbiddenCursor if full else Qt.CursorShape.DragCopyCursor)
		else:
			self.setCursor(Qt.CursorShape.ClosedHandCursor)
		self.update()

	def _tell(self, text, at):
		"""ドラッグしているマウスのそばに、文を出す。"""
		self.value.setText(text)
		self.value.adjustSize()
		self.value.move(max(0, min(at.x() + 18, self.width() - self.value.width())), max(0, at.y() - 30))
		self.value.show()

	def adjust(self, ray, pos, fine=False):
		"""つかんだ置物を、マウスに合わせて回すか、大きさを変えて見せる。"""
		index, _, _, start, point, grip = self.held
		view, moved = self.session.view, pos - self.began
		prop = view.floor.props[index]
		if self.mode == "turn":
			angle = moving.twist(self.ring, start, ray, point) if grip is not None and moving.faces(self.ring, start) else moving.sway(self.ring, start, moved.x(), moved.y())
			if angle is None:
				return
			values = {"rotation": moving.turned(prop["rotation"] + angle, fine)}
			text = f"{'XYZ'['xyz'.index(self.ring.letter)]}　{values['rotation']}°"
		else:
			if grip is None:
				high = -moved.y() / moving.GROW
			else:
				way = moving.along(start, ray, point, 1)
				if way is None:
					return
				high = way[1]
			values = {"scale": moving.sized(prop["scale"] + high)}
			text = f"{values['scale']} 倍"
			self.scene.reach_up = max(-.4, float(high))
		found, spots = moving.posed(view, index, values), self.scene.layout.spots
		self.slid = values, found[index][0], [any(prop[k] != v for k, v in values.items())]
		self.scene.repose({spots[i]: matrix for i, (_, matrix) in found.items()})
		self._tell(text, pos.toPoint())
		self.dragged.emit(found[index][0])
		self.update()

	def drop(self, twin=False):
		"""動かした結果を、1 回の変更として保存する。twin なら、元の置物は動かさずに複製し、複製したほうを選ぶ。"""
		(index, *_), slid, axis = self.held, self.slid, self.axis
		number = self.session.floor.props[index]["id"]
		self.release()
		done = slid and any(slid[2]) and self.session.edit(("prop copy" if twin else "prop set", {"id": number, **slid[0]}))
		if done:
			self.session.pick(done[0]["id"] if twin else number, False)
			self.axis = axis

	def release(self):
		"""つかんだ置物を離し、元の位置に戻す。"""
		if self.held:
			self.held = self.slid = self.grip = self.pressed = None
			self.twin = False
			self.value.hide()
			if self.scene:
				self.scene.drag((), (0, 0, 0))
			self.dragged.emit(None)
			self.unsetCursor()
			self.update()

	#-----------------------------------------------------------
	# 一覧からのドラッグ

	def _carried(self, event):
		"""一覧からドラッグしてきたパーツの番号。ここでは使えないときは None。"""
		session, data = self.session, bytes(event.mimeData().data(CARRY)).decode().split()
		if len(data) != 3 or data[:2] != [str(os.getpid()), session.tool] or session.locked or session.floor is None or session.tool not in ("prop", *SWAPS) or not self.overlays or not self._ready():
			return None
		slot = int(data[2])
		if session.tool == "zone":
			return slot if slot < len(environment.listing(session.floor, session.project.parts)) else None
		if session.tool in SWAPS:
			kind = "prop" if session.tool == "stairs" else session.tool
			return slot if slot == NONE or slot == 0 and kind != "prop" or session.floor.slot(kind, slot) else None
		return None if session.floor.slot("prop", slot) is None or session.view.props[slot] in STAIRS else slot

	def _gather(self, slot):
		"""置物を付けられる位置を調べ、印を出す。ドラッグの間はカメラも置物も動かないため、始めに 1 度だけ行う。"""
		self.joints = []
		if self.session.view.props[slot] not in family.ALONE:
			eye = self._ray(QPointF(0, 0)).eye
			self.joints = self._hit(eye, self.scene.joints)
		position, heading, pitch = self._where()
		points = [j.seen and self.scene.project(j.at, heading, pitch, position, self.part()) or None for j in self.joints]
		self.dots.show_points([p and QPointF(p[0] * self.width(), p[1] * self.height()) for p in points])
		self.dots.raise_()

	def _joint(self, pos):
		"""印の近くなら、その取り付け位置の番号。"""
		near = [((pos - p).manhattanLength(), i) for i, p in enumerate(self.dots.points) if p is not None]
		return min((n for n in near if n[0] <= CATCH), default=(0, None))[1]

	def _landing(self, event):
		"""マウスの先に置くときの (prop add の値, 置いたときの Item, 取り付け位置の番号)。置けない所なら None。

		取り付け位置の印の近くか、空いた取り付け位置を持つ置物の上では、その置物に付ける。Alt を押している間は、付けずに奥の面に置く。
		"""
		slot = self._carried(event)
		if slot is None:
			return None
		view, joints = self.session.view, [] if event.modifiers() & Qt.KeyboardModifier.AltModifier else self.joints
		index = self._joint(event.position()) if joints else None
		if index is None:
			stops = {id(j.item) for j in joints}
			found = self._hit(self._ray(event.position()), lambda *a: self.scene.land(*a, stops))
			if found is None:
				return None
			mine = [i for i, j in enumerate(joints) if j.item is found[0]]
			if not mine:
				values = moving.landing(view, *found, slot)
				return values and (values, moving.planned(view, values, found[0]), None)
			index = min(mine, key=lambda i: np.linalg.norm(joints[i].at - found[1]))
		return *moving.joined(view, joints[index], slot), index

	def _swappable(self, event):
		"""マウスの先が、今の道具で交換できるパーツなら、(Session.swap に渡す場所, 囲むもの)。環境は、マウスの先によらず、いつもプレイヤーのいるグリッドのものを交換する。"""
		if self.session.tool == "zone":
			return None if self._carried(event) is None else (tuple(self.session.walker.at), None)
		found = self._carried(event) is not None and self._hit(self._ray(event.position()), self.scene.hit)
		if not found:
			return None
		x, y, number = found[0]
		part = (x, y, None, self.scene.layout.spots.index(found[0])) if number >= PROP else (x, y, list(NUMBERS)[number])
		return (part, found[0]) if self.session.swappable(*part) else None

	def _target(self, spot):
		"""落とすと交換するパーツを、線で囲む。None なら、選んであるものの表示に戻す。"""
		if spot != self.target:
			self.target = spot
			self.update()

	def _plan(self, found):
		"""置く所に、置いたときの見た目を出す。None なら消す。"""
		self.dots.show_points(self.dots.points, found and found[2])
		if self.scene and (found or self.scene.planned):
			self.scene.plan(found and found[1])
			self.update()

	def _uncarry(self):
		"""ドラッグの終わり。仮の表示と印を消す。"""
		self._target(None)
		self._plan(None)
		self.joints = []
		self.dots.show_points([])

	def dragEnterEvent(self, event):
		slot = self._carried(event)
		event.setAccepted(slot is not None)
		if slot is not None and self.session.tool == "prop":
			self._gather(slot)

	def dragMoveEvent(self, event):
		if self.session.tool in SWAPS:
			found = self._swappable(event)
			self._target(found and found[1])
			event.setAccepted(found is not None)
			return
		found = self._landing(event)
		self._plan(found)
		event.setAccepted(found is not None)

	def dragLeaveEvent(self, event):
		self._uncarry()

	def dropEvent(self, event):
		if self.session.tool in SWAPS:
			found = self._swappable(event)
			self._uncarry()
			event.setAccepted(found is not None)
			if found:
				self.setFocus()
				if self.session.tool != "zone":
					self.session.deselect()
				self.session.swap(self._carried(event), *found[0])
			return
		found = self._landing(event)
		self._uncarry()
		event.setAccepted(found is not None)
		done = found and self.session.edit(("prop add", found[0]))
		if done:
			self.setFocus()
			self.session.pick(done[0]["id"], False)
			self.picked.emit(*self.session.rect[:2])

	def _point_at(self, pos):
		"""つかめるものの上では、マウスポインターを開いた手にする。"""
		shape = None
		if self.session.floor and self._ready() and self.scene.loose(self.scene.ray((.5, .5), 0).eye) is not None:
			self._mark()
			ray = self._ray(pos)
			shape = Qt.CursorShape.PointingHandCursor if self.scene.axis_at(ray) is not None else Qt.CursorShape.OpenHandCursor if self._over(ray) is not None else None
		if shape is None:
			self.unsetCursor()
		else:
			self.setCursor(shape)

	def take(self, spot):
		"""(X, Y, 場所の番号) で指したものを、現在地を変えずに選ぶ。"""
		session = self.session
		if spot is None or spot[2] < PROP and not (session.floor.inside(*spot[:2]) and session.floor.used(*spot[:2])):
			session.deselect()
			return
		if spot[2] >= PROP:
			session.pick(session.floor.props[self.scene.layout.spots.index(spot)]["id"], False)
		else:
			session.select([*spot[:2], 1, 1], list(NUMBERS)[spot[2]], None, False)
		self.picked.emit(*session.rect[:2])

	#-----------------------------------------------------------
	# 入力

	def keyPressEvent(self, event):
		key = event.key()
		if key == Qt.Key.Key_Control and self.slid and self.mode == "move":
			self._show_slid(True)
		elif event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
			super().keyPressEvent(event)
		elif key in WALK:
			self.walk(WALK[key])
		elif key in TURN:
			self.turn(TURN[key])
		elif event.isAutoRepeat():
			return
		elif key == Qt.Key.Key_Escape:
			# 途中の操作や軸の選択があれば、それだけをやめる
			if self.slid:
				self.release()
			elif self.axis is not None:
				self._selected()
			else:
				self.session.deselect()
		elif key == Qt.Key.Key_R:
			self.face()
		elif key == Qt.Key.Key_T and self.rotate:
			self.rotate()
		elif key == Qt.Key.Key_Delete and self.remove:
			# 置物をつかんでいる間は、消さない
			if self.held is None:
				self.remove()
		else:
			super().keyPressEvent(event)

	def keyReleaseEvent(self, event):
		# マウスを止めたまま Ctrl を離しても、移動に戻す
		if event.key() == Qt.Key.Key_Control and self.slid and self.twin:
			self._show_slid(False)
		else:
			super().keyReleaseEvent(event)

	def mousePressEvent(self, event):
		self.setFocus()
		if self.grip is None:
			self.grip, self.pressed = (event.button(), event.position()), event.position()
			if event.button() == Qt.MouseButton.LeftButton and self.session.floor:
				self.hold(event.position())

	def mouseReleaseEvent(self, event):
		if self.grip and event.button() == self.grip[0]:
			clicked, self.grip, self.pressed = self.pressed is not None, None, None
			self.unsetCursor()
			if clicked and self.session.floor:
				self._click(event.button(), event.position())
			elif self.held:
				self.drop(self.mode == "move" and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
			self._point_at(event.position())

	def _click(self, button, pos):
		"""左は選択、右は選択の解除。中は、拡大を 100% に、下げたカメラを元の位置に戻し、どちらもしていなければ、視線を正面に戻す。"""
		if button == Qt.MouseButton.LeftButton:
			self.held = None
			self.pick(pos)
		elif button == Qt.MouseButton.RightButton:
			self.session.deselect()
		elif button == Qt.MouseButton.MiddleButton:
			if self.zoom == 1 and not self.back:
				self.face()
			else:
				self.magnify(1.0)
				self.retreat(0.0)

	def wheelEvent(self, event):
		"""拡大、縮小する。100% より小さくする代わりに、カメラを後ろへ下げる。"""
		steps = event.angleDelta().y() / 120
		if self.session.floor is None:
			return
		if self.back or self.zoom == 1 and steps < 0:
			self.retreat(self.back - steps * BACK_STEP)
		else:
			self.magnify(self.zoom * ZOOM_STEP ** steps, event.position())

	def mouseMoveEvent(self, event):
		"""右ドラッグで、動かした方へ向く。拡大している間は、右と中のドラッグでキャンバスを動かすため、左ドラッグで向く。

		選んである置物の上から左ドラッグを始めたら置物を、矢印の上から始めたらその軸に沿って動かす。Ctrl を押している間は、動かす代わりに複製する。回転と拡縮では、置物を回すか、大きさを変える。
		"""
		if self.grip is None or self.session.floor is None:
			if self.grip is None and not event.buttons():
				self._point_at(event.position())
			return
		if self.pressed is not None:
			if (event.position() - self.pressed).manhattanLength() < SLIP:
				return
			self.pressed = None
		button, last = self.grip
		moved, self.grip = event.position() - last, (button, event.position())
		if self.held:
			self.setCursor(Qt.CursorShape.ClosedHandCursor)
			ray, fine = self._ray(event.position()), bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
			if self.mode == "move":
				self.at = event.position().toPoint()
				self.slide(ray, fine, bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
			else:
				self.adjust(ray, event.position(), fine)
		elif button != (Qt.MouseButton.LeftButton if self.zoom > 1 else Qt.MouseButton.RightButton):
			if button != Qt.MouseButton.LeftButton and any(self.room()):
				self.setCursor(Qt.CursorShape.ClosedHandCursor)
				x, y = self.offset()
				self.scroll_to(x - moved.x(), y - moved.y())
		elif not self.travel:
			# 拡大していても、見えているものの動く速さを変えない
			step = .25 / self.zoom
			self.session.pitch = min(85.0, max(-85.0, self.session.pitch - moved.y() * step))
			if self._head(self._aim()[1] + moved.x() * step):
				self.session.followed(False)
			self.session.keeper.start()
			self.update()
