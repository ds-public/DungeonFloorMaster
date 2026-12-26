"""左右の領域（フロアの一覧、スロットの一覧、選択中の内容）と、フロア設定（フロア、環境）、プロジェクト設定の「履歴」の中身。"""

import os

from dungeon_kit import daytime
from dungeon_kit.render import Renderer
from PySide6.QtCore import QMimeData, QPoint, QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QDrag, QIcon, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from ..errors import ToolError
from ..files import history
from ..floor.fields import NAME_LIMIT
from ..floor import cells, environment, family, inspect, model, operations, screen
from ..preview import plan, thumbs
from ..preview.library import Library
from . import theme, tips
from .fields import Choice, Decimal, Whole
from .dialogs import FACES, KINDS, PLACES, ChangeSet, NewFloor, PartDialog, ask, buttons, loops
from .qt_dialogs import ColorDialog
from .session import CARRY, NONE, STAIRS, SWAPS

ICON = 48
ROLE = Qt.ItemDataRole.UserRole
ANCHORS = {"floor": "床", "ceiling": "天井", **{k: v + "の壁" for k, v in FACES.items()}}
AXES = {"x": "X（壁に沿った水平）", "y": "Y（上下）", "z": "Z（壁の法線）"}
SOURCES = {"ai": "AI", "human": "人間", "outside": "ツールの外"}
GROUPS = {"light": "カンテラ", "ambient": "環境光", "sun": "太陽と月（天井のない場所）", "fog": "フォグ", "sky": "空", "tone": "画面全体の色味", "screen": "画面全体の演出（内容は「フロア」）"}
ITEMS = {
	"on": "使う", "kind": "種類", "color": "色", "power": "強さ", "range": "届く距離（m）", "angle": "広がり（度）", "offset": "右、上、前へのずれ（m）", "start": "始まり（m）", "end": "終わり（m）",
	"top": "天頂の色", "horizon": "地平の色", "darkStart": "闇の始まり（m）", "darkEnd": "闇の終わり（m）",
	"yaw": "方角（北 0、右回り）", "pitch": "高さ（度）", "reach": "見える距離の倍率", "mist": "霞の濃さ", "tint": "掛ける色", "layers": "背景の絵",
	"saturation": "鮮やかさ", "brightness": "明るさ", "contrast": "明暗の差",
	"texture": "絵", "bottom": "下端の高さ", "repeat": "1 周の繰り返し", "turn": "回す角度（度）", "haze": "フォグの色の割合", "far": "山などの遠景",
}
CHOICES = {"point": "全方向", "spot": "前方", "dark": "闇", "sky": "空", "backdrop": "空と背景の絵"}
TIMES = {"morning": "朝", "day": "昼", "evening": "夕", "night": "夜"}
TIME = {"custom": "カスタム（時刻によらない）", "clock": "ゲームの時刻に従う", **{k: v + "に固定" for k, v in TIMES.items()}}


def slim(widget):
	"""狭い幅でも収まるように、中の部品を縮める。標準のボタンと選択欄は、文字の長さより広い幅を求める。"""
	for form in widget.findChildren(QFormLayout):
		form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
		form.setHorizontalSpacing(6)
	for line in widget.findChildren(QHBoxLayout):
		line.setSpacing(4)
	for group in [widget, *widget.findChildren(QGroupBox)]:
		group.layout().setContentsMargins(6, 6, 6, 6)
	for box in widget.findChildren(QComboBox):
		box.setMinimumWidth(60)
	for button in widget.findChildren(QPushButton):
		button.setMinimumWidth(button.fontMetrics().horizontalAdvance(button.text() or "#FFFFFF") + 12)


def scroll(widget):
	slim(widget)
	area = QScrollArea(widgetResizable=True)
	area.setWidget(widget)
	area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
	area.setMinimumWidth(widget.minimumSizeHint().width() + area.verticalScrollBar().sizeHint().width() + 4)
	return area


def part_name(session, part):
	"""パーツの表示用の名前。なければ識別名。"""
	return session.project.parts.about(part).get("name") or part.partition("/")[2]


def part_text(session, kind, number):
	"""スロットの番号とパーツの名前。左の一覧と、右の「表示」で、同じ文字にする。"""
	if number == NONE:
		return "なし"
	entry = session.floor.slot(kind, number)
	if entry is None:
		return f"{number}　" + ({"floor": "穴", "ceiling": "吹き抜け"}.get(kind, "なし") if number == 0 else "")
	text = " + ".join(part_name(session, n) for n in (entry["part"], entry.get("door")) if n)
	return f"{number}　{text}" + ("" if session.project.parts.find(entry["part"]) or kind == "prop" and session.view.props[number] == "effect" else "（見つかりません）")


class Section(QWidget):
	"""見出しのクリックで開閉する、縦に並ぶ設定のまとまり。"""

	def __init__(self, title):
		super().__init__()
		self.head, self.body = QPushButton(checkable=True, focusPolicy=Qt.FocusPolicy.NoFocus), QWidget()
		theme.paint(self.head, "QPushButton {{ text-align: left; padding: 4px 6px; border: 1px solid palette(mid); border-radius: 3px; background: palette(button); }}")
		box = QVBoxLayout(self)
		box.setContentsMargins(0, 0, 0, 0)
		box.setSpacing(2)
		box.addWidget(self.head)
		box.addWidget(self.body)
		def turn(on):
			self.head.setText(("▾  " if on else "▸  ") + title)
			self.body.setVisible(on)
		self.head.toggled.connect(turn)
		self.head.setChecked(True)


def number(low, high, step=1.0, decimals=2, changed=None):
	"""数値の入力。入力の途中では知らせない。"""
	box = Decimal(minimum=low, maximum=high, singleStep=step, decimals=decimals) if decimals else Whole(minimum=int(low), maximum=int(high))
	box.setKeyboardTracking(False)
	box.setMinimumWidth(58)
	if changed:
		box.valueChanged.connect(changed)
	return box


def swatch(color, size=ICON):
	out = QPixmap(size, size)
	out.fill(QColor(color))
	return QIcon(out)


def plain(value):
	"""コマンドで入力したときと同じく、端数のない値は整数にする。"""
	return int(value) if value == int(value) else value


class quiet:
	"""値を入れる間、変わったことを知らせない。"""

	def __init__(self, *widgets):
		self.widgets = widgets

	def __enter__(self):
		self.old = [w.blockSignals(True) for w in self.widgets]

	def __exit__(self, *_):
		for w, old in zip(self.widgets, self.old):
			w.blockSignals(old)


class Icons:
	"""パーツの縮小画像。描画の環境がなければ、画像を付けない。"""

	def __init__(self, session):
		self.session, self.renderer, self.library, self.known = session, None, None, {}
		self.usable = True

	def __call__(self, kind, part, door=None):
		if not self.usable:
			return QIcon()
		if self.library is None or self.library.parts is not self.session.project.parts:
			self.known = {}
			try:
				self.renderer = self.renderer or Renderer((ICON * 2, ICON * 2))
				self.library = Library(self.session.project, self.renderer)
			except Exception:
				# OpenGL が使えない環境では、原因の種類が決まっていない
				self.usable = False
				return QIcon()
		if (part, door) not in self.known:
			try:
				image = thumbs.draw(self.library, kind, part, door)
				self.known[part, door] = QIcon(QPixmap.fromImage(QImage(image.tobytes(), image.width, image.height, image.width * 3, QImage.Format.Format_RGB888)))
			except (ToolError, KeyError, ValueError):
				self.known[part, door] = QIcon()
		return self.known[part, door]

	def close(self):
		if self.renderer:
			self.renderer.close()
			self.renderer, self.usable = None, False


class FloorItems(QListWidget):
	"""フロアの名前の一覧。クリックで選び、ドラッグで並べ替える。押しただけでは選ばない。"""

	freed = Signal()				# マウスのボタンを離したか、ドラッグが終わった
	shifted = Signal(str, int)		# 動かすフロアのファイル名と、移した後の位置

	def __init__(self):
		super().__init__()
		self.held = False		# マウスのボタンを押しているか
		self.fixed = False		# 並べ替えを止めるか
		self.setDragDropMode(QListWidget.DragDropMode.InternalMove)

	def mousePressEvent(self, event):
		self.held = True
		super().mousePressEvent(event)

	def mouseReleaseEvent(self, event):
		super().mouseReleaseEvent(event)
		self._free()

	def _free(self):
		self.held = False
		self.freed.emit()

	def startDrag(self, actions):
		"""項目の移動は、並び順を変えた後の読み直しに任せる。標準の処理では、落とした後に項目が消される。"""
		item = self.currentItem()
		if item and not self.fixed:
			area = self.visualItemRect(item)
			drag = QDrag(self)
			drag.setMimeData(self.mimeData([item]))
			drag.setPixmap(self.viewport().grab(area))
			drag.setHotSpot(self.viewport().mapFromGlobal(QCursor.pos()) - area.topLeft())
			drag.exec(Qt.DropAction.MoveAction)
		self._free()

	def dropEvent(self, event):
		self.stopAutoScroll()
		self.setState(QListWidget.State.NoState)
		self.viewport().update()
		item, source = self.itemAt(event.position().toPoint()), self.currentRow()
		if not self.held or source < 0 or self.fixed:
			event.ignore()
			return
		# 項目の上半分なら前、下半分なら後ろ。項目のない所では、最後に移す
		to = self.count() if item is None else self.row(item) + (event.position().y() > self.visualItemRect(item).center().y())
		to -= to > source
		event.acceptProposedAction()
		if to != source:
			self.shifted.emit(self.item(source).data(ROLE), to)


class FloorList(QWidget):
	"""フロアの一覧、追加、名前の変更など。「フロア選択」の中身。"""

	def __init__(self, session):
		super().__init__()
		self.session = session
		self.list = FloorItems()
		# 上下のキーでは、動かすたびに切り替える。マウスでは、離したときに切り替える
		self.list.currentItemChanged.connect(lambda item: None if self.list.held else self._pick(item))
		self.list.itemClicked.connect(self._pick)
		self.list.freed.connect(self._mark)
		self.list.shifted.connect(lambda name, to: session.command("floor", "move", name, to))
		self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
		self.list.customContextMenuRequested.connect(self._context)
		self.add = QPushButton("作成…", clicked=self.create)
		self.more = QPushButton("操作", clicked=lambda: self._menu().exec(self.more.mapToGlobal(self.more.rect().bottomLeft())))
		self.gone = QPushButton("削除…", clicked=self.delete)
		line = QHBoxLayout()
		for w in (self.add, self.more, self.gone):
			line.addWidget(w)
		box = QVBoxLayout(self)
		box.setContentsMargins(6, 6, 6, 6)
		box.addWidget(self.list, 1)
		box.addLayout(line)
		for signal in (session.projectChanged, session.floorOpened, session.floorChanged, session.saved):
			signal.connect(self.load)
		self.load()

	def load(self, *_):
		session = self.session
		self.gone.setEnabled(session.floor is not None and not session.locked)
		names = session.project.settings["floors"]
		with quiet(self.list):
			# 並びが同じなら項目を作り直さない。作り直すと、ダブルクリックの 2 回目が別の項目とみなされる
			if [self.list.item(i).data(ROLE) for i in range(self.list.count())] != names:
				self.list.clear()
				for name in names:
					item = QListWidgetItem()
					item.setData(ROLE, name)
					# 項目の上には落とせないようにし、差し込む位置だけを線で示す
					item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
					self.list.addItem(item)
			for i, name in enumerate(names):
				try:
					text = session.floor.id if name == session.name else session.project.identifier(name) or name
				except ToolError:
					text = f"{name}（読めません）"
				# 保存していない変更があるフロアには、印を付ける
				self.list.item(i).setText(text + (" *" if session.project.path(name) in session.project.pending else ""))
		self._mark()

	def _mark(self):
		"""今のフロアを示す。押したまま外で離したときや、並べ替えた後に、元へ戻す。"""
		if self.list.held:
			return
		with quiet(self.list):
			for i in range(self.list.count()):
				if self.list.item(i).data(ROLE) == self.session.name:
					self.list.setCurrentRow(i)

	def _pick(self, item):
		if item and item.data(ROLE) != self.session.name:
			self.session.open_floor(item.data(ROLE))

	def _context(self, pos):
		"""右クリックしたフロアを開いてから、そのフロアに対するメニューを出す。"""
		self._pick(self.list.itemAt(pos))
		self._menu().exec(self.list.mapToGlobal(pos))

	def describe(self):
		tips.describe(self, tips.FLOORS)
		tips.put(self.list, tips.FLOOR_LIST)

	def _menu(self):
		menu, there = QMenu(self), self.session.floor is not None and not self.session.locked
		for text, run in (("名前の変更…", self.rename), ("中身も含めて複製…", lambda: self._from("--from")), ("スロットだけを写して作成…", lambda: self._from("--slots-from")), ("上へ", lambda: self.shift(-1)), ("下へ", lambda: self.shift(1))):
			menu.addAction(text, run).setEnabled(there)
		tips.describe_menu(menu, tips.FLOOR_MENU)
		return menu

	def _size(self):
		text = ask(self, "フロアの追加", f"フロアサイズ（X,Y。{model.LOW}～{model.HIGH}）", "20,20")
		return text and text.replace("×", ",").replace("x", ",").replace(" ", "")

	def _open(self, data):
		if data:
			self.session.open_floor(data["file"])

	def create(self):
		"""一覧を開かずに呼ぶこともあるため、親は、見えている画面にする。"""
		dialog = NewFloor(self if self.isVisible() else self.window().parent(), self.session)
		if dialog.exec():
			self._open(dialog.made)

	def _from(self, option):
		name = ask(self, "フロアの追加", "新しいフロアの名前")
		size = ("--size", self._size()) if name and option == "--slots-from" else ()
		if name and None not in size:
			self._open(self.session.command("floor", "new", name, option, self.session.name, *size))

	def rename(self):
		name = ask(self, "名前の変更", "新しい名前", self.session.floor.id, ("変更する", "キャンセル"))
		if name and name != self.session.floor.id:
			self.session.command("floor", "rename", "--", self.session.name, name)

	def shift(self, step):
		names = self.session.project.settings["floors"]
		to = names.index(self.session.name) + step
		if 0 <= to < len(names):
			self.session.command("floor", "move", self.session.name, to)

	def delete(self):
		if QMessageBox.question(self, "フロアの削除", f"{self.session.floor.id} を削除しますか？\n元に戻す（Ctrl+Z）で戻せます。") == QMessageBox.StandardButton.Yes:
			self.session.command("floor", "delete", self.session.name)


def swap_image(ratio):
	"""ドラッグ先のパーツと差し替えることを示すマウスポインター。差す位置が分かるよう、矢印の右下に、左右へ向かい合う 2 本の矢印を描く。"""
	size = 40
	image = QPixmap(round(size * ratio), round(size * ratio))
	image.setDevicePixelRatio(ratio)
	image.fill(Qt.GlobalColor.transparent)
	painter = QPainter(image)
	painter.setRenderHint(QPainter.RenderHint.Antialiasing)
	painter.setBrush(QColor("white"))
	painter.setPen(QPen(QColor("black"), 1.4))
	# ドラッグ中の絵は、左上の端が、差す位置になる
	pointer = [(1, 1), (1, 17), (5, 13.5), (7.5, 19), (10, 18), (7.6, 12.6), (12.5, 12.5)]
	right = [(14, 19), (27, 19), (27, 15), (38, 21), (27, 27), (27, 23), (14, 23)]
	for shape in (pointer, right, [(52 - x, 54 - y) for x, y in right]):
		painter.drawPolygon(QPolygonF([QPointF(*p) for p in shape]))
	painter.end()
	return image


class PartList(QListWidget):
	"""パーツの一覧。プレビューへドラッグして、置物は置き、ほかは同じ種類のパーツと差し替える。一覧の中でドラッグすると、番号を入れ替える。"""

	exchanged = Signal(int, int)		# ドラッグした番号と、落とした所の番号

	tool = ""		# 今の道具

	def __init__(self, **options):
		super().__init__(**options)
		self.over = None		# 落とすと番号が入れ替わる項目
		self.setAcceptDrops(True)
		self.viewport().setAcceptDrops(True)

	def mimeData(self, items):
		"""別に起動した画面へは落とせないよう、このプログラムの番号も入れる。途中で道具が変わったときのため、道具も入れる。"""
		data = QMimeData()
		data.setData(CARRY, f"{os.getpid()} {self.tool} {items[0].data(ROLE)}".encode())
		return data

	def startDrag(self, actions):
		item = self.currentItem()
		if item is None:
			return
		drag = QDrag(self)
		drag.setMimeData(self.mimeData([item]))
		if not item.icon().isNull():
			# 落とす位置が隠れないよう、絵はマウスポインターの右下に出す
			drag.setPixmap(item.icon().pixmap(ICON, ICON))
			drag.setHotSpot(QPoint(-42, -30) if self.tool in SWAPS else QPoint(-18, -18))
		if self.tool in SWAPS:
			drag.setDragCursor(swap_image(self.devicePixelRatioF()), Qt.DropAction.CopyAction)
		# 一覧の中では「移動」とし、プレビューに「置く」置物でも、入れ替えのマウスポインターを出す
		drag.setDragCursor(swap_image(self.devicePixelRatioF()), Qt.DropAction.MoveAction)
		drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.CopyAction)

	def _movable(self, number):
		"""番号を入れ替えられるか。「なし」を表す項目は入れ替えない。"""
		return number != NONE and (number > 0 or self.tool in ("prop", "stairs", "zone"))

	def _carried(self, event):
		"""この一覧からドラッグしてきた、入れ替えられるパーツの番号。なければ None。"""
		data = bytes(event.mimeData().data(CARRY)).decode().split()
		if len(data) != 3 or data[:2] != [str(os.getpid()), self.tool] or not self.dragEnabled() or not self._movable(int(data[2])):
			return None
		return int(data[2])

	def _exchange(self, event):
		"""(ドラッグしている番号, 落とす所の項目)。入れ替えられない所では None。"""
		number, item = self._carried(event), self.itemAt(event.position().toPoint())
		return None if number is None or item is None or item.data(ROLE) == number or not self._movable(item.data(ROLE)) else (number, item)

	def _point(self, item):
		if item is not self.over:
			self.over = item
			self.viewport().update()

	def _answer(self, event, taken):
		event.setDropAction(Qt.DropAction.MoveAction)
		event.setAccepted(taken)

	def dragEnterEvent(self, event):
		# 入れ替えられない項目の上から始まっても、続きの動きを受け取る
		self._answer(event, self._carried(event) is not None)

	def dragMoveEvent(self, event):
		super().dragMoveEvent(event)		# 端に近づけたときの自動スクロール
		found = self._exchange(event)
		self._point(found and found[1])
		self._answer(event, found is not None)

	def dragLeaveEvent(self, event):
		super().dragLeaveEvent(event)
		self._point(None)

	def dropEvent(self, event):
		self.stopAutoScroll()
		found = self._exchange(event)
		self._point(None)
		self._answer(event, found is not None)
		if found:
			self.exchanged.emit(found[0], found[1].data(ROLE))

	def paintEvent(self, event):
		super().paintEvent(event)
		if self.over is not None:
			painter = QPainter(self.viewport())
			painter.setPen(QPen(QColor("#FFB000"), 2))
			painter.drawRect(self.visualItemRect(self.over).adjusted(1, 1, -1, -1))
			painter.end()

	def clear(self):
		self.over = None
		super().clear()


def list_item(number, text, icon, memo=""):
	"""スロットの一覧の項目。memo は、名前にマウスを重ねたときの説明。"""
	item = QListWidgetItem(icon, text)
	item.setToolTip(memo)
	item.setData(ROLE, number)
	item.setSizeHint(QSize(0, ICON + 6))
	return item


def slot_item(session, icons, kind, number):
	"""登録済みのスロットの項目。縮小画像、番号、名前を示す。"""
	entry, type = session.floor.slot(kind, number), session.view.props[number] if kind == "prop" else None
	found = session.project.parts.find(entry["part"])
	icon = QIcon() if type == "effect" else icons(found["kind"] if found else type or kind, entry["part"], entry.get("door"))
	used = [session.project.parts.about(n) for n in (entry["part"], entry.get("door")) if n]
	return list_item(number, part_text(session, kind, number), icon, "\n".join(p["memo"] for p in used if p.get("memo")))


class SlotPopup(QListWidget):
	"""ボタンのそばに出す、置物の一覧。1 つ選ぶと閉じる。外側のクリックか Esc では、何もせずに閉じる。"""

	ROWS = 8		# スクロールせずに見せる数

	def __init__(self, button, items, done):
		super().__init__(button, iconSize=QSize(ICON, ICON))
		self.setWindowFlags(Qt.WindowType.Popup)
		self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
		self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
		self.done = done
		# 下の画面と見分けられるよう、枠を付ける
		self.setStyleSheet("SlotPopup { border: 1px solid #FFB000; }")
		for item in items:
			self.addItem(item)
		self.itemClicked.connect(self._choose)
		self.itemActivated.connect(self._choose)
		tips.put(self, tips.ATTACH_LIST)
		self.resize(max(button.width(), 260), min(len(items), self.ROWS) * (ICON + 6) + 4)
		area, at = button.screen().availableGeometry(), button.mapToGlobal(QPoint(0, 0))
		y = at.y() + button.height()
		if y + self.height() > area.bottom():
			y = max(area.top(), at.y() - self.height())
		self.move(max(area.left(), min(at.x(), area.right() - self.width())), y)

	def _choose(self, item):
		# 押し方によっては、2 つの知らせが続けて届く
		done, self.done = self.done, None
		if done:
			number = item.data(ROLE)
			self.close()
			done(number)


class SlotList(QWidget):
	"""今の道具で置けるものの番号と縮小画像。"""

	def __init__(self, session, icons):
		super().__init__()
		self.session, self.icons = session, icons
		self.title, self.list = QLabel(""), PartList(iconSize=QSize(ICON, ICON))
		self.list.currentItemChanged.connect(self._chosen)
		self.list.itemDoubleClicked.connect(lambda item: self.kind() != "zone" and item.data(ROLE) not in (None, NONE) and self.assign(item.data(ROLE)))
		self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
		self.list.customContextMenuRequested.connect(self._menu)
		self.list.exchanged.connect(self.exchange)
		self.add = QPushButton("登録…", clicked=self.assign_next)
		self.hint = QLabel("", wordWrap=True)
		theme.paint(self.hint, "color: {weak};")
		box = QVBoxLayout(self)
		box.setContentsMargins(6, 6, 6, 6)
		box.addWidget(self.title)
		box.addWidget(self.list, 1)
		box.addWidget(self.hint)
		box.addWidget(self.add)
		self.shown = None
		session.floorOpened.connect(lambda: self.load(True))
		session.projectChanged.connect(lambda: self.load(True))
		session.floorChanged.connect(lambda _: self.load())
		session.toolChanged.connect(self.load)
		self.load()

	def describe(self):
		tips.describe(self, tips.SLOTS)
		tips.put(self.list, tips.SLOT_LIST)

	def kind(self):
		return {"stairs": "prop", "select": self.shown or "wall", "cell": self.shown or "wall", "unused": self.shown or "wall"}.get(self.session.tool, self.session.tool)

	def load(self, force=False):
		session, kind = self.session, self.kind()
		self.title.setText("環境" if kind == "zone" else f"{'階段' if session.tool == 'stairs' else KINDS[kind]}のスロット")
		self.add.setVisible(kind != "zone")
		self.add.setEnabled(session.floor is not None and not session.locked)
		self.list.tool = session.tool
		self.list.setDragEnabled(session.tool in ("prop", *SWAPS) and not session.locked)
		turn = {"floor": f"向き {session.turn * 90} 度（T で回す）", "ceiling": f"向き {session.turn * 90} 度（T で回す）", "stairs": f"進む向き {FACES[model.WALLS[session.turn]]}（T で回す）", "prop": "プレビューの床、天井、壁へドラッグすると、その場所に置く。丸い印へドラッグすると、その置物に付ける", "zone": "プレビューへドラッグすると、プレイヤーのいるグリッドの環境を差し替える"}
		self.hint.setText(turn.get(session.tool, ""))
		self.hint.setVisible(session.tool in turn)
		state = None if session.floor is None else (kind, session.tool == "stairs", repr(session.floor.environments if kind == "zone" else session.floor.slots[kind]))
		if force or state != getattr(self, "state", 0):
			self.state, self.shown = state, kind
			self._fill(kind)
		number = session.numbers.get(session.tool)
		with quiet(self.list):
			rows = [i for i in range(self.list.count()) if self.list.item(i).data(ROLE) == number]
			self.list.setCurrentRow(rows[0] if rows and session.tool in session.numbers else -1)
		if session.tool in ("stairs", "prop") and not rows and self.list.count():
			# 番号は、置物と階段で共通のため、もう一方のものを指していることがある
			self.list.setCurrentRow(min(int(session.tool == "stairs"), self.list.count() - 1))

	def _fill(self, kind):
		session = self.session
		with quiet(self.list):
			self.list.clear()
			if session.floor is None:
				return
			if kind == "zone":
				for i, zone in enumerate(session.floor.environments):
					self._item(i, f"{i}　{zone['name']}", swatch(plan.ZONES[(i - 1) % len(plan.ZONES)] if i else plan.GROUND), zone.get("memo", ""))
				return
			if kind != "prop":
				self._item(0, part_text(session, kind, 0), QIcon())
			elif session.tool == "stairs":
				self._item(NONE, part_text(session, kind, NONE), QIcon())
			for i, entry in enumerate(session.floor.slots[kind]):
				if entry is None:
					continue
				type = session.view.props[i] if kind == "prop" else None
				if kind == "prop" and (type in STAIRS) != (session.tool == "stairs"):
					continue
				self.list.addItem(slot_item(session, self.icons, kind, i))

	def _item(self, number, text, icon, memo=""):
		self.list.addItem(list_item(number, text, icon, memo))

	def _chosen(self, item):
		if item:
			session = self.session
			session.choose(None if session.tool in session.numbers else self.kind(), item.data(ROLE))

	def _menu(self, pos):
		item, kind = self.list.itemAt(pos), self.kind()
		if item is None or kind == "zone" or item.data(ROLE) == NONE or item.data(ROLE) == 0 and kind != "prop" or self.session.locked:
			return
		i, menu = item.data(ROLE), QMenu(self)
		menu.addAction("パーツの差し替え…", lambda: self.assign(i))
		menu.addAction("番号の入れ替え…", lambda: self.swap(i))
		menu.addAction("空にする", lambda: self.session.edit(("slot clear", {"kind": kind, "number": i})))
		tips.describe_menu(menu, tips.SLOT_MENU)
		menu.exec(self.list.mapToGlobal(pos))

	def assign(self, number):
		if self.session.floor and not self.session.locked and (number or self.kind() == "prop"):
			PartDialog(self, self.session, self.kind(), number, self.icons).exec()

	def assign_next(self):
		"""空いている最初の番号に登録する。"""
		kind = self.kind()
		free = next((i for i in range(0 if kind == "prop" else 1, model.SLOTS[kind] + 1) if self.session.floor.slot(kind, i) is None), None)
		if free is None:
			self.session.failed.emit("空いた番号がありません")
		else:
			self.assign(free)

	def swap(self, number):
		text = ask(self, "番号の入れ替え", f"{number} 番と入れ替える番号")
		if text and text.isdigit():
			self.session.edit(("slot swap", {"kind": self.kind(), "a": number, "b": int(text)}))

	def exchange(self, number, to):
		"""一覧の中でのドラッグで、番号を入れ替える。選択は、ドラッグしたパーツに付いていく。"""
		kind = self.kind()
		if self.session.edit(("environment swap", {"a": number, "b": to}) if kind == "zone" else ("slot swap", {"kind": kind, "a": number, "b": to})) is not None:
			self.session.choose(None, to)


class SelectionPanel(QWidget):
	"""選んだパーツの、場所と置物の内容。選んでいる間だけ、右の領域に出す。"""

	def __init__(self, session, board, icons):
		super().__init__()
		self.session, self.board, self.icons, self.popup = session, board, icons, None
		box = QVBoxLayout(self)
		for part in (self._place(), self._props()):
			box.addWidget(part)
		box.addStretch()
		session.selectionChanged.connect(self.load)
		session.floorOpened.connect(self.load)
		session.toolChanged.connect(self._load_attach)
		self.load()

	def describe(self):
		tips.describe(self, tips.SELECTION, fields=tips.SELECTION_FIELDS)
		tips.put(self.face.head, tips.FOLD)
		tips.watch(self.attach)
		for field, text in zip(self.offset, tips.OFFSET):
			tips.put(field, text)

	def _place(self):
		self.face = Section("基本パーツ")
		form = self.base = QFormLayout(self.face.body)
		form.setContentsMargins(6, 4, 6, 6)
		self.place, self.slot, self.turn = Choice(), Choice(), Choice()
		for k, v in PLACES.items():
			self.place.addItem(v, k)
		self.place.activated.connect(lambda _: self._set_place(self.place.currentData()))
		self.slot.activated.connect(lambda _: self._set_slot(self.slot.currentData()))
		self.turn.addItems([""] * 4)
		self.turn.activated.connect(self._set_turn)
		self.passable = Choice()
		for text, value in (("種類に従う", None), ("通れる", True), ("通れない", False)):
			self.passable.addItem(text, value)
		self.passable.activated.connect(lambda _: self._face({"passable": self.passable.currentData()} if self.passable.currentData() is not None else {"unset": ["passable"]}))
		self.animation = Choice()
		self.animation.activated.connect(lambda _: (self._prop if self._stairs() else self._face)({"animation": self.animation.currentData()} if self.animation.currentData() is not None else {"unset": ["animation"]}))
		self.attributes = QTableWidget(0, 2)
		self.attributes.setHorizontalHeaderLabels(["属性", "値"])
		self.attributes.horizontalHeader().setStretchLastSection(True)
		self.attributes.verticalHeader().hide()
		self.attributes.setMinimumHeight(120)
		self.attributes.cellChanged.connect(self._attribute)
		line = self.attribute_line = QHBoxLayout()
		line.addWidget(QPushButton("属性の追加…", clicked=self._add_attribute))
		line.addWidget(QPushButton("属性の削除", clicked=self._remove_attribute))
		for text, w in (("場所", self.place), ("表示", self.slot), ("向き", self.turn), ("通行", self.passable), ("アニメーション", self.animation)):
			form.addRow(text, w)
		form.addRow(self.attributes)
		form.addRow(line)
		return self.face

	def at(self):
		return self.session.rect[:2]

	def _where(self):
		return self.session.place or "floor"

	def _stairs(self):
		return self.session.part() == "stairs"

	def _set_place(self, place):
		session = self.session
		if place == "stairs":
			session.pick(session.floor.props[cells.stairs_at(session.floor, session.view, self.at())[0]]["id"])
		else:
			session.select(session.rect, place)

	def _set_turn(self, i):
		if self._stairs():
			now = model.WALLS.index(cells.stairs_at(self.session.floor, self.session.view, self.at())[1])
			self.session.edit(("stairs turn", {"at": self.at(), "steps": (i - now) % 4, "noWalls": True}))
		else:
			self._surface({"turn": i})

	def _set_slot(self, slot):
		(x, y), place = self.at(), self._where()
		if self._stairs():
			session = self.session
			session.swap(slot, x, y, index=cells.stairs_at(session.floor, session.view, [x, y])[0])
			if (x, y) in session.view.stairs():
				session.pick(session.floor.props[cells.stairs_at(session.floor, session.view, [x, y])[0]]["id"], False)
		elif place in ("floor", "ceiling"):
			self._surface({"slot": slot})
		elif place in model.WALLS:
			self.session.put_wall([(x, y, place)], slot)
		else:
			corner = [x + (place[7] == "E"), y + (place[6] == "N")]
			self.session.edit(("pillar", {"slot": slot, **({"oneSide": [x, y, place]} if self.session.one_side else {"corner": corner})}))

	def _surface(self, values):
		self.session.put_surface(self._where(), [*self.at(), 1, 1], values)

	def _face(self, values):
		self.session.edit(("face set", {"places": [[*self.at(), self._where()]], **values}))
		if self.session.error:
			self.load()

	def _attribute(self, row, column):
		"""名前を変えたら、元の名前を取り除く。"""
		name, value, old = self.attributes.item(row, 0).text().strip(), self.attributes.item(row, 1).text(), self.attributes.item(row, 0).data(ROLE)
		if not name:
			self.load()
			return
		self._face({"attributes": operations.OBJECT.text(f"{name}={value}"), **({"unset": [f"attributes.{old}"]} if old != name else {})})

	def _add_attribute(self):
		text = ask(self, "属性の追加", "名前=値")
		if text:
			try:
				self._face({"attributes": operations.OBJECT.text(text)})
			except ToolError as e:
				self.session.failed.emit(e.message)

	def _remove_attribute(self):
		row = self.attributes.currentRow()
		if row >= 0:
			self._face({"unset": [f"attributes.{self.attributes.item(row, 0).data(ROLE)}"]})

	def _props(self):
		self.things = QGroupBox("置物パーツ")
		self.things.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)		# 中身の間が、縦に空かないようにする
		box = QVBoxLayout(self.things)
		self.count, self.most = QLabel(), QLabel()
		line = QHBoxLayout()
		for w in (QLabel("置物パーツの数"), self.count, self.most):
			line.addWidget(w)
		line.addStretch()
		box.addLayout(line)
		self.props = QListWidget()
		self.props.setItemDelegate(theme.Dimmer(self.props))
		self.props.setMaximumHeight(90)
		self.props.currentRowChanged.connect(lambda i: i >= 0 and self.session.select(self.session.rect, None, i))
		box.addWidget(self.props)
		self.detail = QWidget()
		form = QFormLayout(self.detail)
		form.setContentsMargins(0, 0, 0, 0)
		self.prop_slot, self.anchor, self.prop_animation, self.parent_box, self.mount = (Choice() for _ in range(5))
		for k, v in ANCHORS.items():
			self.anchor.addItem(v, k)
		self.prop_slot.activated.connect(lambda _: self._prop({"slot": self.prop_slot.currentData()}))
		self.anchor.activated.connect(lambda _: self._prop({"anchor": self.anchor.currentData()}))
		self.prop_animation.activated.connect(lambda _: self._prop({"animation": self.prop_animation.currentData()} if self.prop_animation.currentData() is not None else {"unset": ["animation"]}))
		self.offset = [number(*model.OFFSET, .05, 2, lambda _: self._prop({"offset": [w.value() for w in self.offset]})) for _ in range(3)]
		self.rotation = number(0, 359.9, 15, 1, lambda v: self._prop({"rotation": v}))
		self.rotation.setWrapping(True)
		self.axis = Choice()
		for k, v in AXES.items():
			self.axis.addItem(v, k)
		self.axis.activated.connect(lambda _: self._prop({"axis": self.axis.currentData()}))
		self.size = number(*model.SCALE, .1, 2, lambda v: self._prop({"scale": max(model.SCALE_INPUT[0], round(v, 1))}))
		self.parent_box.activated.connect(lambda _: self._parent(self.parent_box.currentData()))
		self.mount.activated.connect(lambda _: self._prop({"offset": [0, 0, 0], **({"mount": self.mount.currentData()} if self.mount.currentData() else {"unset": ["mount"]})}))
		for text, w in (("表示", self.prop_slot), ("親", self.parent_box), ("取り付け位置", self.mount), ("基準", self.anchor), ("東へ（m）", self.offset[0]), ("上へ（m）", self.offset[1]), ("北へ（m）", self.offset[2]), ("回す軸", self.axis), ("向き（度）", self.rotation), ("縮尺", self.size), ("アニメーション", self.prop_animation)):
			form.addRow(text, w)
		self.form = form
		line = QHBoxLayout()
		self.attach = QPushButton("子を付ける", clicked=self._ask_child)
		line.addWidget(self.attach)
		line.addWidget(QPushButton("取り除く", clicked=self.board.remove))
		form.addRow(line)
		box.addWidget(self.detail)
		return self.things

	def _prop(self, values):
		self.session.edit(("prop set", {"at": self.at(), "index": self.session.prop, **values}))
		if self.session.error:
			self.load()

	def _parent(self, number):
		"""今の位置のまま、親を変えるか、切り離す。"""
		session = self.session
		me = session.props_at(*self.at())[session.prop]
		if number == me.get("parent"):
			return
		done = session.edit(("prop detach", {"id": me["id"]}) if number is None else ("prop set", {"id": me["id"], "parent": number, "keep": True}))
		if done:
			session.pick(me["id"])
		else:
			self.load()

	def _children(self):
		"""ほかの置物に付けられるスロットの番号。"""
		kinds = self.session.view.props
		return [i for i, entry in enumerate(self.session.floor.slots["prop"]) if entry and kinds[i] not in inspect.ALONE]

	def _picked(self):
		"""左に出ている置物の一覧で選んでいる、付けられるものの番号。なければ None。"""
		number = self.session.numbers["prop"]
		# ほかの道具では、番号が、左の一覧にない階段などを指していることがある
		return number if self.session.tool == "prop" and number in self._children() else None

	def _load_attach(self):
		session = self.session
		if session.floor is None or session.prop is None or self._stairs():
			return
		kind, number = session.view.props[session.props_at(*self.at())[session.prop]["slot"]], self._picked()
		reason = tips.NO_PARENT if kind in inspect.ALONE + inspect.LEAVES else "" if self._children() else tips.NO_CHILD
		self.attach.setEnabled(not reason)
		self.attach.setText("子を付ける…" if number is None else "子を付ける")
		self.attach.setToolTip(tips.ATTACH_ASK if number is None else tips.ATTACH.format(part_name(session, session.floor.slot("prop", number)["part"])))
		self.attach.setProperty("tipsReason", reason)

	def _ask_child(self):
		"""左の一覧で選んでいるものを付ける。一覧が出ていなければ、付けられるものの一覧を出して選んでもらう。"""
		session = self.session
		parent, number = session.props_at(*self.at())[session.prop]["id"], self._picked()
		if number is not None:
			self._attach(parent, number)
			return
		self.popup = SlotPopup(self.attach, [slot_item(session, self.icons, "prop", i) for i in self._children()], lambda chosen: self._attach(parent, chosen))
		self.popup.show()

	def _attach(self, parent, number):
		"""取り付け位置があれば、まだ使っていないものに付ける。"""
		session = self.session
		index = next((i for i, p in enumerate(session.floor.props) if p["id"] == parent), None)
		if index is None:
			return
		free = family.free(session.view, index)
		done = session.edit(("prop add", {"parent": parent, "slot": number, **({"mount": free[0]} if free else {})}))
		if done:
			session.pick(done[0]["id"])

	def _mounts(self, prop):
		"""パーツの取り付け位置の、識別名 → (表示用の名前, 説明)。"""
		part = self.session.project.parts.find(self.session.floor.slot("prop", prop["slot"])["part"]) or {}
		return {m["id"]: (m.get("name") or m["id"], m.get("memo", "")) for m in part.get("mounts", ())}

	def _part(self, prop):
		return part_name(self.session, self.session.floor.slot("prop", prop["slot"])["part"])

	def _name(self, prop):
		return f"id {prop['id']}　{self._part(prop)}"

	def load(self):
		session = self.session
		self.setEnabled(session.floor is not None and not session.locked)
		if session.floor is None:
			return
		if session.detailed():
			x, y = session.rect[:2]
			base = session.place is not None or self._stairs()
			self.face.setVisible(base)
			if base:
				self._load_place(x, y, session.floor.used(x, y))
			self._load_props(x, y)

	def _numbers(self, box, kind, value):
		"""「表示」の選択肢。左の一覧と同じ文字で示す。置物では、空にする選択肢を出さない。"""
		session, kinds = self.session, self.session.view.props
		with quiet(box):
			box.clear()
			if box is self.slot:
				first = NONE if kind == "prop" else 0
				box.addItem(part_text(session, kind, first), first)
			for i, entry in enumerate(session.floor.slots[kind]):
				if entry and (kind != "prop" or (kinds[i] in STAIRS) == (kinds[value] in STAIRS)):
					box.addItem(part_text(session, kind, i), i)
			box.setCurrentIndex(box.findData(value))
		# 欄の幅に収まらない長い名前も、開いた一覧では読めるようにする
		box.view().setMinimumWidth(box.view().sizeHintForColumn(0) + 24)

	def _animations(self, box, part, value, there):
		with quiet(box):
			box.clear()
			box.addItem("スロットのデフォルト", None)
			box.addItem("再生しない", "")
			names = loops(self.session.project.parts.find(part)) if part else []
			for name in names + ([value] if there and value and value not in names else []):
				box.addItem(name, name)
			box.setCurrentIndex(box.findData(value) if there else 0)

	def _load_place(self, x, y, used):
		session, place, stairs = self.session, self._where(), self._stairs()
		with quiet(self.place):
			at, there = self.place.findData("stairs"), (x, y) in session.view.stairs()
			if there and at < 0:
				self.place.addItem("階段", "stairs")
			elif at >= 0 and not there:
				self.place.removeItem(at)
			self.place.setCurrentIndex(self.place.findData("stairs" if stairs else place))
		for i, wall in enumerate(model.WALLS):
			self.turn.setItemText(i, f"{FACES[wall]}へ進む" if stairs else f"{i * 90} 度")
		self.base.setRowVisible(self.attributes, not stairs)
		self.base.setRowVisible(self.attribute_line, not stairs)
		if stairs:
			p = session.props_at(x, y)[session.prop]
			self._numbers(self.slot, "prop", p["slot"])
			self.slot.setEnabled(True)
			self.turn.setEnabled(True)
			self.turn.setCurrentIndex(model.WALLS.index(cells.stairs_at(session.floor, session.view, [x, y])[1]))
			self.passable.setEnabled(False)
			self.passable.setCurrentIndex(0)
			self._animations(self.animation, session.floor.slot("prop", p["slot"])["part"], p.get("animation"), "animation" in p)
			return
		kind = model.slot_of(place)
		slot, entry = session.floor.grid[place][y][x], session.floor.faces.get((x, y, place), {})
		self._numbers(self.slot, kind, slot)
		self.slot.setEnabled(used or place in ("floor", "ceiling"))
		surface = place in ("floor", "ceiling")
		self.turn.setEnabled(surface and slot > 0)
		self.turn.setCurrentIndex(session.floor.grid[place + "Turn"][y][x] if surface else 0)
		self.passable.setEnabled(place == "floor" or place in model.WALLS)
		self.passable.setCurrentIndex({None: 0, True: 1, False: 2}[entry.get("passable")])
		part = (session.floor.slot(kind, slot) or {}).get("part") if slot else None
		self._animations(self.animation, part, entry.get("animation"), "animation" in entry)
		with quiet(self.attributes):
			values = entry.get("attributes", {})
			self.attributes.setRowCount(len(values))
			for row, (name, value) in enumerate(values.items()):
				first = QTableWidgetItem(name)
				first.setData(ROLE, name)
				self.attributes.setItem(row, 0, first)
				self.attributes.setItem(row, 1, QTableWidgetItem(value if isinstance(value, str) else str(value).lower() if isinstance(value, bool) else str(value)))

	def _load_props(self, x, y):
		session, found = self.session, self.session.props_at(x, y)
		with quiet(self.props):
			self.props.clear()
			names, tops = {p["id"]: self._part(p) for p in found}, dict(zip((p["id"] for p in session.floor.props), family.roots(session.floor)))
			for i, p in enumerate(found):
				item = QListWidgetItem(f"{self._name(p)} / {names[p['parent']] if 'parent' in p else ANCHORS[p['anchor']]}")
				# 基本パーツを選んでいるときは、それに付いているものを除いて、灰色にする。子は、最も上の親の面で決める
				if i != session.prop if self._stairs() else session.place is not None and tops[p["id"]]["anchor"] != session.place:
					item.setData(theme.PLAIN, 0)
				self.props.addItem(item)
			self.props.setCurrentRow(-1 if session.prop is None else session.prop)
		self.props.setVisible(bool(found))
		self.things.setTitle("置物パーツ" if found else "置物パーツ（なし）")
		most = session.project.parts.crowd
		self.count.setText(str(len(found)))
		self.most.setText(f"/ {most}")
		theme.paint(self.count, "color: {full}; font-weight: bold;" if len(found) >= most else "")
		# 階段の設定は、「基本パーツ」に出す
		editable = session.prop is not None and not self._stairs()
		self.detail.setVisible(editable)
		if not editable:
			return
		p = found[session.prop]
		self._numbers(self.prop_slot, "prop", p["slot"])
		self._load_parent(p, found)
		self._animations(self.prop_animation, session.floor.slot("prop", p["slot"])["part"], p.get("animation"), "animation" in p)
		self.axis.setCurrentIndex(self.axis.findData(family.axis_of(session.view, p)))
		self.axis.setEnabled(family.choosable(session.view, p))
		with quiet(*self.offset, self.rotation, self.size):
			for w, v in zip([*self.offset, self.rotation, self.size], [*p["offset"], p["rotation"], p["scale"]]):
				w.setValue(v)


	def _load_parent(self, p, found):
		"""親と取り付け位置。親には、同じグリッドの置物を選べる。"""
		session, child = self.session, "parent" in p
		kinds, mine = session.view.props, family.descendants(session.floor, p["id"])
		alone = kinds[p["slot"]] in inspect.ALONE
		others = [q for q in found if q["id"] not in mine and kinds[q["slot"]] not in inspect.ALONE + inspect.LEAVES]
		with quiet(self.parent_box, self.mount):
			self.parent_box.clear()
			self.parent_box.addItem("なし（面に付ける）", None)
			for q in others:
				self.parent_box.addItem(self._name(q), q["id"])
			self.parent_box.setCurrentIndex(max(0, self.parent_box.findData(p["parent"])) if child else 0)
			self.mount.clear()
			self.mount.addItem("親の原点", None)
			mounts = self._mounts(next(q for q in found if q["id"] == p["parent"])) if child else {}
			# パーツからなくなった取り付け位置は、識別名のまま示す
			for name, (text, memo) in {**({p["mount"]: (p["mount"], "")} if "mount" in p else {}), **mounts}.items():
				self.mount.addItem(text, name)
				self.mount.setItemData(self.mount.count() - 1, memo and f"{text}: {memo}", Qt.ItemDataRole.ToolTipRole)
			self.mount.setCurrentIndex(self.mount.findData(p.get("mount")))
		self.parent_box.setEnabled(not alone and self.parent_box.count() > 1)
		self.form.setRowVisible(self.mount, child)
		self.form.setRowVisible(self.anchor, not child)
		self._load_attach()
		if not child:
			self.anchor.setCurrentIndex(self.anchor.findData(p["anchor"]))
		for w, text in zip(self.offset, ("右へ（m）", "上へ（m）", "前へ（m）") if child else ("東へ（m）", "上へ（m）", "北へ（m）")):
			self.form.labelForField(w).setText(text)


class ColorButton(QPushButton):
	def __init__(self, changed):
		super().__init__()
		self.changed = changed
		self.clicked.connect(self._ask)

	def set(self, color):
		self.color = color
		self.setText(color)
		self.setStyleSheet(f"background: {color}; color: {'black' if QColor(color).lightness() > 130 else 'white'};")

	def _ask(self):
		found = ColorDialog.getColor(QColor(self.color), self, "色")
		if found.isValid():
			self.changed(found.name().upper())


class LayerDialog(QDialog):
	"""背景の絵の 1 枚の設定。"""

	def __init__(self, parent, layer, names):
		super().__init__(parent)
		self.setWindowTitle("背景の絵")
		self.values = environment.full_layer(layer)
		form = QFormLayout(self)
		self.texture = Choice()
		self.texture.addItems(names if self.values["texture"] in names or not self.values["texture"] else [self.values["texture"], *names])
		self.texture.setCurrentIndex(max(0, self.texture.findText(self.values["texture"])))
		tips.put(self.texture, tips.LAYER["texture"])
		form.addRow(ITEMS["texture"], self.texture)
		self.values["texture"] = self.texture.currentText()
		self.texture.textActivated.connect(lambda v: self._put("texture", v))
		for key, (kind, _, limit) in environment.LAYER.items():
			if kind == "flag":
				field = QCheckBox("高さを、地平からの角度（度）で決める", checked=self.values[key])
				field.toggled.connect(lambda v, k=key: self._put(k, v))
			elif kind == "color":
				field = ColorButton(lambda v, k=key: (self._put(k, v), self.color.set(v)))
				field.set(self.values[key])
				self.color = field
			elif kind in ("number", "integer"):
				field = number(*limit, .05 if limit[1] <= 1 else 1, 0 if kind == "integer" else 2)
				field.setValue(self.values[key])
				field.valueChanged.connect(lambda v, k=key: self._put(k, plain(round(v, 2))))
			else:
				continue
			tips.put(field, tips.LAYER[key])
			form.addRow({"top": "上端の高さ", "repeat": "1 周の繰り返し（0 は自動）"}.get(key, ITEMS[key]), field)
		form.addRow(buttons(self))
		tips.describe(self)

	def _put(self, key, value):
		self.values[key] = value


class LayerList(QWidget):
	"""背景の絵の一覧。奥から順に並べる。"""

	def __init__(self, names, changed):
		super().__init__()
		self.names, self.changed, self.layers = names, changed, []
		self.items = QListWidget()
		self.items.setFixedHeight(84)
		self.items.itemDoubleClicked.connect(self.edit)
		line = QHBoxLayout()
		for text, run in (("追加", self.add), ("設定…", self.edit), ("奥へ", self.back), ("削除", self.remove)):
			line.addWidget(QPushButton(text, clicked=lambda _=False, run=run: run()))
		box = QVBoxLayout(self)
		box.setContentsMargins(0, 0, 0, 0)
		box.addWidget(self.items)
		box.addLayout(line)
		tips.describe(self, tips.LAYERS)
		tips.put(self.items, tips.LAYER_LIST)

	def show_layers(self, layers):
		row, self.layers = self.items.currentRow(), [environment.full_layer(v) for v in layers]
		self.items.clear()
		self.items.addItems([f"{v['texture'].partition('/')[2]}　{v['bottom']}～{v['top']} {'度' if v['far'] else 'm'}" for v in self.layers])
		self.items.setCurrentRow(min(max(0, row), len(self.layers) - 1))

	def _ask(self, layer):
		dialog = LayerDialog(self, layer, self.names())
		return dialog.values if dialog.exec() and dialog.values["texture"] else None

	def add(self):
		if len(self.layers) < environment.LAYERS:
			found = self._ask({})
			if found:
				self.changed([*self.layers, found])

	def edit(self, *_):
		row = self.items.currentRow()
		if row >= 0:
			found = self._ask(self.layers[row])
			if found:
				self.changed([*self.layers[:row], found, *self.layers[row + 1:]])

	def back(self):
		row = self.items.currentRow()
		if row > 0:
			layers = list(self.layers)
			layers[row - 1:row + 1] = layers[row], layers[row - 1]
			self.items.setCurrentRow(row - 1)
			self.changed(layers)

	def remove(self):
		row = self.items.currentRow()
		if row >= 0:
			self.changed(self.layers[:row] + self.layers[row + 1:])


class ZonePanel(QWidget):
	"""環境の設定。項目は environment.SPEC から作る。

	「変える設定」で時間帯を選ぶと、同じ入力欄で、その時間帯だけの値を変えられる。
	"""

	def __init__(self, session):
		super().__init__()
		self.session, self.fields, self.waiting, self.seen = session, {}, {}, None
		self.index = Choice()
		self.index.activated.connect(self.load)
		self.name = QLineEdit(maxLength=64)
		self.id, self.memo = QLineEdit(maxLength=64), QLineEdit(maxLength=environment.MEMO_LIMIT)
		self.texts = {"id": self.id, "name": self.name, "memo": self.memo}
		for key, field in self.texts.items():
			field.editingFinished.connect(lambda k=key, w=field: self._set(k, w.text()) if w.text() != self._zone().get(k, "") else None)
		# 値を続けて変えたときは、1 件の変更にまとめる
		self.timer = QTimer(self, singleShot=True, interval=150, timeout=self.apply)
		line = QHBoxLayout()
		line.addWidget(self.index, 1)
		self.more = QPushButton("追加…", clicked=self.add)
		line.addWidget(self.more)
		self.delete = QPushButton("削除", clicked=self.remove)
		line.addWidget(self.delete)
		box = QVBoxLayout(self)
		box.addLayout(line)
		form = QFormLayout()
		form.addRow("識別子", self.id)
		form.addRow("名前", self.name)
		form.addRow("説明", self.memo)
		self.time, self.part = Choice(), Choice()
		for k, v in TIME.items():
			self.time.addItem(v, k)
		self.time.activated.connect(lambda _: self._set("time", self.time.currentData(), True))
		self.part.addItem("カスタム（全時間帯の元）", "")
		for k, v in TIMES.items():
			self.part.addItem(v, k)
		self.part.activated.connect(self._turn)
		form.addRow("時間帯", self.time)
		form.addRow("変える設定", self.part)
		box.addLayout(form)
		for group, items in environment.SPEC.items():
			frame = QGroupBox(GROUPS[group])
			form = QFormLayout(frame, rowWrapPolicy=QFormLayout.RowWrapPolicy.WrapLongRows)
			for key, (kind, _, limit) in items.items():
				form.addRow(ITEMS[key], self._field(f"{group}.{key}", kind, limit))
			box.addWidget(frame)
		box.addStretch()
		session.floorOpened.connect(self.load)
		session.floorChanged.connect(self.load)
		session.selectionChanged.connect(self._follow)
		self.load()
		self._follow()

	def describe(self):
		tips.describe(self, fields=tips.ZONE_FIELDS)
		for path, (_, parts, back) in self.fields.items():
			tips.put(back, tips.RESTORE)
			for part in parts:
				tips.put(part, tips.ZONE[path])

	def _field(self, path, kind, limit):
		"""値の入力と、0 番と同じに戻すボタン。"""
		if kind == "flag":
			field = QCheckBox()
			field.toggled.connect(lambda v: self._set(path, v))
			show, parts = field.setChecked, [field]
		elif kind == "choice":
			field = Choice()
			for v in limit:
				field.addItem(CHOICES[v], v)
			field.activated.connect(lambda _: self._set(path, field.currentData()))
			show, parts = lambda v: field.setCurrentIndex(field.findData(v)), [field]
		elif kind == "color":
			field = ColorButton(lambda v: self._set(path, v))
			show, parts = field.set, [field]
		elif kind == "number":
			field = number(*limit, .1 if limit[1] <= 20 else 1, 2, lambda v: self._set(path, plain(v)))
			show, parts = field.setValue, [field]
		elif kind == "layers":
			field = LayerList(lambda: [n for n in self.session.project.parts.textures or () if self.session.usable(n)], lambda v: self._set(path, v))
			show, parts = field.show_layers, [field]
		else:
			parts = [number(*limit, .1, 2, lambda _: self._set(path, [plain(w.value()) for w in parts])) for _ in range(3)]
			show = lambda v: [w.setValue(i) for w, i in zip(parts, v)]
		back = QPushButton("戻す", clicked=lambda: self._set(path, None))
		back.setMaximumWidth(48)
		self.fields[path] = show, parts, back
		out = QWidget()
		line = QHBoxLayout(out)
		line.setContentsMargins(0, 0, 0, 0)
		for w in parts:
			line.addWidget(w, 1)
		line.addWidget(back)
		return out

	def _zone(self):
		return self.session.floor.environments[max(0, self.index.currentIndex())]

	def _follow(self):
		"""グリッドを選び直したら、そのグリッドの環境を表示する。編集しただけでは切り替えない。"""
		session = self.session
		if session.floor and session.rect and self.seen != (session.name, session.rect):
			self.seen = session.name, list(session.rect)
			self.show_zone(session.floor.grid["zone"][session.rect[1]][session.rect[0]])

	def show_zone(self, index):
		if self.index.currentIndex() != index:
			self.apply()
			self.index.setCurrentIndex(index)
			self.load()

	def _turn(self, *_):
		"""変える時間帯を選び直す。"""
		self.apply()
		if self.part.currentData():
			self.session.set_clock(self.part.currentData())
		self.load()

	def load(self, *_):
		floor = self.session.floor
		self.setEnabled(floor is not None and not self.session.locked)
		if floor is None or self.waiting:
			return
		index = min(max(0, self.index.currentIndex()), len(floor.environments) - 1)
		with quiet(self.index):
			self.index.clear()
			self.index.addItems([f"{i}　{z['name']}" for i, z in enumerate(floor.environments)])
			self.index.setCurrentIndex(index)
		self.delete.setEnabled(index > 0)
		for key, field in self.texts.items():
			field.setText(floor.environments[index].get(key, ""))
			# 長い文は、先頭から見せる
			field.setCursorPosition(0)
		full, own = environment.resolve(floor.environments, index), floor.environments[index]
		with quiet(self.time):
			self.time.setCurrentIndex(self.time.findData(full["time"]))
		time = self.part.currentData()
		if time:
			# その時間帯の、実際に使う値を見せる。変えた項目だけ、戻せるようにする
			own = own.get("times", {}).get(time, {})
			values = [daytime.PRESETS[time], full["times"].get(time, {})]
			for source in values:
				for group, items in source.items():
					full[group].update(items)
		for path, (show, parts, back) in self.fields.items():
			group, _, key = path.partition(".")
			with quiet(*parts):
				show(full[group][key])
			back.setEnabled(key in own.get(group, {}) if index or time else full[group][key] != environment.SPEC[group][key][1])

	def _set(self, path, value, whole=False):
		time = "" if whole or path in self.texts else self.part.currentData()
		self.waiting[f"times.{time}.{path}" if time else path] = value
		self.timer.start()

	def apply(self):
		self.timer.stop()
		items, self.waiting = self.waiting, {}
		if items and self.session.edit(("environment set", {"index": self.index.currentIndex(), "items": items})) is None:
			self.load()

	def add(self):
		name = ask(self, "環境の追加", "名前")
		# 識別子は仮に付け、後から変えられるようにする
		used = [z["id"] for z in self.session.floor.environments]
		if name and self.session.edit(("environment add", {"id": environment.free_id(used, f"environment_{len(used)}"), "items": {"name": name}})):
			self.show_zone(len(self.session.floor.environments) - 1)

	def remove(self):
		self.session.edit(("environment remove", {"index": self.index.currentIndex()}))


class ScreenBox(QGroupBox):
	"""画面全体の演出。値を続けて変えたときは、1 件の変更にまとめる。"""

	MOTIONS = {"leaf": "葉（揺れながら落ちる）", "snow": "雪（まっすぐ落ちる）", "spore": "胞子（漂って明滅する）"}
	ITEMS = {"density": "見える数", "size": "大きさ（奥、手前）", "speed": "速さ", "wind": "横へ流す（負で左）", "color": "掛ける色", "glow": "光らせる強さ"}

	def __init__(self, session):
		super().__init__("画面全体の演出", checkable=True)
		self.session, self.fields, self.waiting = session, {}, {}
		self.timer = QTimer(self, singleShot=True, interval=150, timeout=self.apply)
		self.toggled.connect(self._switch)
		self.pictures = QListWidget()
		self.pictures.setFixedHeight(112)
		self.pictures.itemChanged.connect(self._pick)
		self.motion = Choice()
		for k, v in self.MOTIONS.items():
			self.motion.addItem(v, k)
		self.motion.activated.connect(self._move)
		form = QFormLayout(self, rowWrapPolicy=QFormLayout.RowWrapPolicy.WrapLongRows)
		form.addRow("絵", self.pictures)
		form.addRow("動かし方", self.motion)
		for key, (kind, limit) in screen.SPEC.items():
			if kind == "color":
				field = ColorButton(lambda v, k=key: self._set(k, v))
				self.fields[key] = field.set, [field]
			elif kind == "pair":
				pair = [number(*limit, .005, 3, lambda _, k=key: self._set(k, [plain(round(w.value(), 3)) for w in self.fields[k][1]])) for _ in range(2)]
				self.fields[key] = lambda v, pair=pair: [w.setValue(i) for w, i in zip(pair, v)], pair
			else:
				field = number(*limit, .1, 0 if kind == "integer" else 2, lambda v, k=key: self._set(k, plain(round(v, 2))))
				self.fields[key] = field.setValue, [field]
			row = QHBoxLayout()
			for w in self.fields[key][1]:
				row.addWidget(w)
			form.addRow(self.ITEMS[key], row)

	def describe(self):
		tips.put(self, tips.SCREEN_TITLE)
		tips.put(self.pictures, tips.SCREEN["pictures"])
		tips.put(self.motion, tips.SCREEN["motion"])
		for key, (_, parts) in self.fields.items():
			for part in parts:
				tips.put(part, tips.SCREEN[key])

	def _names(self):
		"""選べる絵。使っているものは、見つからなくても並べる。"""
		value = self.session.floor.screen
		return list(dict.fromkeys([*(value["texture"] if value else ()), *filter(self.session.usable, self.session.project.parts.overlays)]))

	def _switch(self, on):
		self.timer.stop()
		self.waiting = {}
		if not on:
			self.session.edit(("screen", {"clear": True}))
		elif self._names():
			self.session.edit(("screen", {"texture": self._names()[:1], "motion": "leaf"}))
		else:
			self.session.notice.emit("画面に降らせる絵が、このフロアのパーツセットにありません")
		self.load()

	def _pick(self, _):
		rows = [self.pictures.item(i) for i in range(self.pictures.count())]
		self._set("texture", [r.data(ROLE) for r in rows if r.checkState() == Qt.CheckState.Checked])

	def _move(self, _):
		"""ほかの入力欄も合う値に変わるため、すぐに反映する。"""
		self._set("motion", self.motion.currentData())
		self.apply()

	def _set(self, key, value):
		self.waiting[key] = value
		self.timer.start()

	def apply(self):
		self.timer.stop()
		items, self.waiting = self.waiting, {}
		if items and self.session.floor.screen:
			self.session.edit(("screen", items))
			self.load()

	def load(self):
		if self.waiting:
			return
		value, names = self.session.floor.screen, self._names()
		with quiet(self, self.pictures, self.motion, *(w for _, parts in self.fields.values() for w in parts)):
			self.setChecked(bool(value))
			# 並びが変わらなければ作り直さず、選んでいる行を保つ
			if [self.pictures.item(i).data(ROLE) for i in range(self.pictures.count())] != sorted(names):
				self.pictures.clear()
				for name in sorted(names):
					item = QListWidgetItem()
					item.setData(ROLE, name)
					self.pictures.addItem(item)
			for i in range(self.pictures.count()):
				item = self.pictures.item(i)
				path = item.data(ROLE)
				found = (self.session.project.parts.textures or {}).get(path) or {}
				item.setText(found.get("name") or path)
				item.setToolTip("\n".join(filter(None, (path, found.get("name"), found.get("memo")))))
				item.setCheckState(Qt.CheckState.Checked if value and item.data(ROLE) in value["texture"] else Qt.CheckState.Unchecked)
			full = value or screen.full({"texture": [], "motion": "leaf"})
			self.motion.setCurrentIndex(self.motion.findData(full["motion"]))
			for key, (show, _) in self.fields.items():
				show(full[key])


class FloorPanel(QWidget):
	"""フロアの名前、パーツセット、大きさ、つながり、上の段の壁、説明。"""

	def __init__(self, session):
		super().__init__()
		self.session = session
		self.known = None		# 入力欄に写した、フロアのファイル名、名前、大きさ
		self.name = QLineEdit(maxLength=NAME_LIMIT)
		self.name_button = QPushButton("変更", clicked=self.rename)
		self.name.textChanged.connect(self._check)
		self.name.returnPressed.connect(self.rename)
		self.notice = QLabel("", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
		theme.paint(self.notice, "color: {bad};")
		named = QHBoxLayout()
		named.addWidget(self.name, 1)
		named.addWidget(self.name_button)
		self.width_, self.height_ = (number(model.LOW, model.HIGH, 1, 0) for _ in range(2))
		self.size_button = QPushButton("変更", clicked=self.resize_floor)
		for box in (self.width_, self.height_):
			# 入力の途中でも、ボタンを使えるようにする
			box.setKeyboardTracking(True)
			box.valueChanged.connect(self._check)
		self.loops = {k: QCheckBox(text) for k, text in (("x", "東と西の端をつなぐ"), ("y", "北と南の端をつなぐ"))}
		for k, box in self.loops.items():
			box.toggled.connect(lambda v, k=k: self._set({f"loop.{k}": v}))
		self.upper = Choice()
		self.upper.activated.connect(lambda _: self._set({"upperWall": self.upper.currentData()}))
		self.outside = QLineEdit(placeholderText="例: 2:3,3:1")
		self.outside.setMinimumWidth(90)
		self.outside.editingFinished.connect(self._outside)
		self.seed = number(0, model.ID_LIMIT, 1, 0)
		self.seed.editingFinished.connect(self._outside)
		self.description = QLineEdit(maxLength=model.TEXT_LIMIT)
		self.description.editingFinished.connect(lambda: self._set({"description": self.description.text()}))
		size = QHBoxLayout()
		for w, stretch in ((self.width_, 1), (QLabel("×"), 0), (self.height_, 1), (self.size_button, 0)):
			size.addWidget(w, stretch)
		self.part_set, self.change = QLabel(""), QPushButton("変更", clicked=lambda: ChangeSet(self, self.session).exec())
		used = QHBoxLayout()
		used.addWidget(self.part_set, 1)
		used.addWidget(self.change)
		form = self.form = QFormLayout(self)
		form.addRow("フロア名", named)
		form.addRow(self.notice)
		form.addRow("パーツセット", used)
		form.addRow("フロアサイズ", size)
		for box in self.loops.values():
			form.addRow(box)
		form.addRow("天井のない所の上の壁", self.upper)
		around = QHBoxLayout()
		for w, stretch in ((self.outside, 1), (QLabel("並び"), 0), (self.seed, 0)):
			around.addWidget(w, stretch)
		form.addRow("外側に並べる床", around)
		form.addRow("説明", self.description)
		self.screen = ScreenBox(session)
		self.screen.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
		form.addRow(self.screen)
		session.floorOpened.connect(self.load)
		session.floorChanged.connect(self.load)
		self.load()

	def describe(self):
		tips.describe(self, tips.FLOOR, fields=tips.FLOOR_FIELDS)
		self.screen.describe()

	def _set(self, items):
		self.session.edit(("floor set", {"items": items}))

	def _outside(self):
		floor, text = self.session.floor, self.outside.text().strip()
		if floor is None or self.session.locked:
			return
		if not text:
			if floor.outside:
				self.session.edit(("outside", {"clear": True}))
			return
		try:
			weights = operations.WEIGHTS.text(text)
		except (ToolError, ValueError):
			weights = {}
		if {k: int(v) for k, v in weights.items()} == (floor.outside or {}).get("weights") and int(self.seed.value()) == floor.outside["seed"]:
			return
		if self.session.edit(("outside", {"weights": weights, "seed": int(self.seed.value())})) is None:
			self.load()

	def _check(self, *_):
		"""今のフロアと違う値を入力したときだけ、ボタンを使えるようにする。使えない名前なら、理由を示す。"""
		floor, name, text = self.session.floor, self.name.text().strip(), ""
		if floor is None:
			return
		if name and name != floor.id:
			try:
				self.session.project.free_identifier(name, self.session.name)
			except ToolError as e:
				text = e.message
		self.notice.setText(text)
		self.form.setRowVisible(self.notice, bool(text))
		self.name_button.setEnabled(bool(name) and name != floor.id and not text)
		self.size_button.setEnabled((self.width_.value(), self.height_.value()) != (floor.width, floor.height))

	def rename(self):
		if self.name_button.isEnabled():
			self.session.command("floor", "rename", "--", self.session.name, self.name.text().strip())

	def resize_floor(self):
		size = [self.width_.value(), self.height_.value()]
		if self.session.edit(("floor resize", {"size": size})) is None and self.session.error and self.session.error.code == "content_lost":
			if QMessageBox.question(self, "フロアサイズの変更", self.session.error.message.partition("よければ")[0] + "\n続けますか？") == QMessageBox.StandardButton.Yes:
				self.session.edit(("floor resize", {"size": size, "force": True}))

	def load(self, *_):
		floor = self.session.floor
		self.setEnabled(floor is not None and not self.session.locked)
		if floor is None:
			return
		with quiet(self.name, self.width_, self.height_, *self.loops.values(), self.upper, self.outside, self.seed, self.description):
			self.part_set.setText(self.session.project.parts.set_label(floor.part_set) if floor.part_set else "（なし）")
			# ほかの項目を変えたときに、入力の途中の名前と大きさを消さない
			known = (self.session.name, floor.id), (self.session.name, floor.width, floor.height)
			if self.known is None or self.known[0] != known[0]:
				self.name.setText(floor.id)
			if self.known is None or self.known[1] != known[1]:
				self.width_.setValue(floor.width)
				self.height_.setValue(floor.height)
			self.known = known
			for k, box in self.loops.items():
				box.setChecked(floor.loop[k])
			self.upper.clear()
			self.upper.addItem("0　なし", 0)
			for i, entry in enumerate(floor.slots["wall"]):
				if entry:
					self.upper.addItem(part_text(self.session, "wall", i), i)
			self.upper.setCurrentIndex(self.upper.findData(floor.upper_wall))
			self.outside.setText(",".join(f"{k}:{v}" for k, v in floor.outside["weights"].items()) if floor.outside else "")
			self.seed.setValue(floor.outside["seed"] if floor.outside else 1)
			self.description.setText(floor.description)
		self._check()
		self.screen.load()


class HistoryPanel(QWidget):
	"""未保存の操作と、保存した変更の履歴。選んだ変更の前の状態に戻せる。"""

	LIMIT = 50

	def __init__(self, session):
		super().__init__()
		self.session = session
		self.list = QListWidget(wordWrap=True)
		self.back = QPushButton("選んだ変更の前に戻す", clicked=self.restore)
		box = QVBoxLayout(self)
		box.addWidget(self.list, 1)
		box.addWidget(self.back)
		self.known = None
		session.saved.connect(self.load)
		session.projectChanged.connect(self.load)
		self.load()

	def describe(self):
		tips.describe(self, tips.HISTORY)
		tips.put(self.list, tips.HISTORY_LIST)

	def showEvent(self, event):
		super().showEvent(event)
		self.load()

	def load(self):
		if not self.isVisible():
			return
		numbers = history.numbers(self.session.project)[-self.LIMIT:]
		session = self.session
		now = [(i, session.steps[i].text) for i in session.unsaved()]
		if (session.root, numbers, now) == self.known:
			return
		self.known = session.root, numbers, now
		self.list.clear()
		for i, text in reversed(now):
			item = QListWidgetItem(f"未保存\n{text}")
			item.setData(ROLE, ("step", i))
			self.list.addItem(item)
		for i in reversed(numbers):
			try:
				value = history.load(self.session.project, i)
			except ToolError:
				continue
			item = QListWidgetItem(f"{i}　{value['time'][11:19]}　{SOURCES.get(value['source'], '')}\n{value['command'] or '（ツールの外で変更）'}")
			item.setData(ROLE, i)
			self.list.addItem(item)

	def restore(self):
		"""戻した内容は、保存するまで未保存の変更とする。"""
		if self.list.currentItem():
			target = self.list.currentItem().data(ROLE)
			if isinstance(target, int):
				self.session.command("restore", target)
			else:
				self.session.back(target[1])
