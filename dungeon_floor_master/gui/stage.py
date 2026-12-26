"""プレビューを載せる黒い台と、折り返す操作列。"""

import math

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QScrollBar, QWidget

SHARE, SMALL, GAP = .25, 240, 8		# 小窓の、地図に対する大きさ、最小の幅、端との間隔


def inside(area, size):
	"""area の中央に、size の縦横比で最も大きく収めた四角。"""
	w, h = size
	rate = min(area.width() / w, area.height() / h)
	fit = QSize(max(1, round(w * rate)), max(1, round(h * rate)))
	return QRect(area.x() + (area.width() - fit.width()) // 2, area.y() + (area.height() - fit.height()) // 2, fit.width(), fit.height())


class Stage(QWidget):
	"""プレビューの表示範囲。縦横比を保つときは、余った所が黒く残る。拡大している間は、スクロールバーを出す。

	小窓のときは地図の上に重ね、マウスを通して、下の地図を編集できるようにする。
	"""

	def __init__(self, view, page, board, ruler):
		super().__init__(page)
		self.view, self.page, self.board, self.ruler = view, page, board, ruler
		self.size_kept, self.floating, self.low = None, False, False
		self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
		self.setObjectName("stage")
		self.setStyleSheet("#stage { background: black; }")
		view.setParent(self)
		view.show()
		self.across, self.down = QScrollBar(Qt.Orientation.Horizontal, self), QScrollBar(Qt.Orientation.Vertical, self)
		self.across.valueChanged.connect(lambda v: view.scroll_to(x=v))
		self.down.valueChanged.connect(lambda v: view.scroll_to(y=v))
		view.zoomed.connect(self.arrange)
		view.scrolled.connect(self.load)
		board.viewed.connect(self.arrange)
		board.pointed.connect(self.dodge)

	def keep(self, size):
		"""縦横比を保つ解像度。None なら全体に表示する。"""
		self.size_kept = size
		self.arrange()

	def dock(self):
		"""プレビューの欄に置く。"""
		self._move(False)
		self.setMinimumSize(240, 200)
		self.page.layout().insertWidget(1, self, 1)
		self.show()
		self.arrange()

	def float(self):
		"""地図の左上に重ねる。マウスで拡大も移動もできないため、全体の表示に戻す。"""
		self.view.magnify(1.0)
		self.view.retreat(0.0)
		self.page.layout().removeWidget(self)
		self.setMinimumSize(0, 0)
		self.low = False
		self._move(True)
		self.setParent(self.board)
		self.arrange()
		self.show()
		self.raise_()
		# 小窓が右下へよけても、ボタンを隠さない
		self.board.modes.raise_()
		self.board.clips.raise_()

	def _move(self, floating):
		self.floating = floating
		self.view.show_overlays(not floating)
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, floating)

	def dodge(self, pos):
		"""マウスが小窓に重なったら、対角へ移す。"""
		if self.floating and self.geometry().contains(pos.toPoint()):
			self.low = not self.low
			self.arrange()

	def arrange(self):
		if self.floating:
			w, h = self.board.width(), self.board.height()
			small = min(max(w * SHARE, SMALL), w * .45)
			box = QRect(0, 0, round(small), round(min(max(h * SHARE, SMALL * .6), h * .45)))
			if self.size_kept:
				box = inside(box, self.size_kept)
			spot = QPoint(w - GAP - box.width(), h - self.ruler - GAP - box.height()) if self.low else QPoint(self.ruler + GAP, GAP)
			self.setGeometry(QRect(spot, box.size()))
		box, area, zoomed = inside(self.rect(), self.size_kept) if self.size_kept else self.rect(), self.rect(), self.view.zoom > 1
		if zoomed:
			w, h = self.down.sizeHint().width(), self.across.sizeHint().height()
			area = area.adjusted(0, 0, -w, -h)
			self.across.setGeometry(0, area.height(), area.width(), h)
			self.down.setGeometry(area.width(), 0, w, area.height())
		for bar in (self.across, self.down):
			bar.setVisible(zoomed)
		# 100% の大きさは、バーの有無で変えない。変えると、拡大した瞬間に絵がずれる
		self.view.canvas = box.size()
		self.view.setGeometry(box & area)
		self.view.scroll_to()

	def load(self):
		"""プレビューの表示する部分をバーに写す。"""
		for bar, room, at, page in zip((self.across, self.down), self.view.room(), self.view.offset(), (self.view.width(), self.view.height())):
			bar.blockSignals(True)
			bar.setRange(0, math.ceil(room))
			bar.setPageStep(page)
			bar.setSingleStep(max(1, page // 20))
			bar.setValue(round(at))
			bar.blockSignals(False)

	def resizeEvent(self, event):
		super().resizeEvent(event)
		self.arrange()


class Flow(QLayout):
	"""左から並べ、幅が足りなければ折り返す。"""

	def __init__(self, parent=None, gap=8):
		super().__init__(parent)
		self.items, self.gap = [], gap

	def addItem(self, item):
		self.items.append(item)

	def count(self):
		return len(self.items)

	def itemAt(self, i):
		return self.items[i] if 0 <= i < len(self.items) else None

	def takeAt(self, i):
		return self.items.pop(i) if 0 <= i < len(self.items) else None

	def expandingDirections(self):
		return Qt.Orientation(0)

	def hasHeightForWidth(self):
		return True

	def heightForWidth(self, width):
		return self._place(QRect(0, 0, width, 0), False)

	def sizeHint(self):
		return self.minimumSize()

	def minimumSize(self):
		m, sizes = self.contentsMargins(), [i.minimumSize() for i in self.items]
		return QSize(max((s.width() for s in sizes), default=0) + m.left() + m.right(), max((s.height() for s in sizes), default=0) + m.top() + m.bottom())

	def setGeometry(self, rect):
		super().setGeometry(rect)
		self._place(rect, True)

	def _place(self, rect, really):
		"""並べて、必要な高さを返す。行の中では上下の中央に揃える。"""
		m = self.contentsMargins()
		area = rect.marginsRemoved(m)
		rows, x = [[]], 0
		for item in self.items:
			size = item.sizeHint().expandedTo(item.minimumSize())
			if rows[-1] and x + size.width() > area.width():
				rows.append([])
				x = 0
			rows[-1].append((item, x, size))
			x += size.width() + self.gap
		y = area.y()
		for row in rows:
			high = max((s.height() for _, _, s in row), default=0)
			if really:
				for item, x, size in row:
					item.setGeometry(QRect(QPoint(area.x() + x, y + (high - size.height()) // 2), size))
			y += high + 4
		return y - 4 - rect.y() + m.bottom()
