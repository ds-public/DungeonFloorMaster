"""地図の表示と、マウスでの編集。北が上。"""

import copy
import math
import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollBar, QWidget

from ..errors import ToolError
from ..floor import cells, family, model, operations, rules
from ..layout.arrange import CELL, HEADING
from ..preview import plan
from . import theme, tips
from .dialogs import OperationDialog
from .session import NONE, STAIRS
from .stage import Flow

RULER, LOW, HIGH = 26, 4.0, 512.0
NORMAL, PAD, SLIP = 32.0, 8, 4		# 倍率 100% の 1 グリッドの大きさ、地図の周りの余白、クリックとみなす動き（画素）
FOOT = 40				# 地図の下の余白。重ねたボタンの下に、グリッドが隠れたままにならないようにする
GLOW = 3.0				# 外で変わった場所を目立たせる時間（秒）
STEP, ANGLE = .05, 15		# 置物をドラッグするときの、位置（m）と向き（度）の刻み
DIFFER, GHOST, LOSE = "#E67E22", QColor(60, 140, 230, 90), QColor(220, 60, 50, 110)
# 選択の色。プレビューのアウトラインに合わせ、明るい地図で見えるよう、紫は濃くする
FIXED, LOOSE = QColor("#8A4FE0"), QColor("#FFA000")
SPOT = QColor("#0A2F9E")		# これから置く置物の位置
HELD, PUT = QColor("#0B5F85"), QColor("#FFD400")		# コピーした範囲と、貼り付ける場所
EMPTY = QColor("#00A8F0")		# グリッドか範囲だけを選び、中のパーツを選んでいないとき
RECTS = ("cell", "unused", "floor", "ceiling", "zone")
WALL_COLORS = ("#6A3D7C", "#2F5D62", "#7A4B2A")


def wall_color(number):
	return plan.INK if number == 1 else WALL_COLORS[number % 3]


def tidy(value, step):
	return round(round(value / step) * step, 2)


# 「空間」の中の道具 → (呼び名, 使い方)
MODES = {
	"cell": ("作成", "クリックかドラッグで、部屋や通路になる空間を作る。周りの壁は自動で置く"),
	"unused": ("削除", "クリックかドラッグで、空間を消して使わないグリッドに戻す。中の床、壁、置物なども消える"),
	"select": ("選択", "クリックかドラッグで空間を選び、「コピー」を押す。黄色い枠をドラッグして、「貼り付け」を押す。右クリックか Esc で、1 つ前に戻る"),
}


class Modes(QWidget):
	"""「空間」の「作成」「削除」「選択」の切り替え。「空間」を選んでいる間だけ、地図の左下に重ねる。"""

	def __init__(self, board):
		super().__init__(board)
		self.board, self.session, self.buttons = board, board.session, {}
		self.setCursor(Qt.CursorShape.ArrowCursor)
		line, group = QHBoxLayout(self), QButtonGroup(self)
		line.setContentsMargins(0, 0, 0, 0)
		line.setSpacing(0)
		for name, (text, tip) in MODES.items():
			button = self.buttons[name] = QPushButton(text, checkable=True, focusPolicy=Qt.FocusPolicy.NoFocus, clicked=lambda _=False, name=name: self.session.choose(name))
			button.setStyleSheet(theme.OVERLAY.format("#3C6EA5", "white"))
			group.addButton(button)
			line.addWidget(button)
			tips.put(button, (tip, tips.BUSY))
		for signal in (self.session.toolChanged, self.session.workChanged, self.session.floorOpened):
			signal.connect(self.load)

	def load(self, *_):
		session = self.session
		was, on = self.isHidden(), session.tool in MODES and session.floor is not None
		self.setVisible(on)
		if session.tool in MODES:
			self.buttons[session.tool].setChecked(True)
		for name, button in self.buttons.items():
			button.setEnabled(name == "select" or not session.locked)
		if was == on:
			self.board.resettle()


class Clips(QWidget):
	"""選んだ範囲のコピーと貼り付け、まとめて変える操作のボタン。「空間」の「選択」の間だけ、地図の下に重ねる。コピーと貼り付けは、常にどちらか一方だけを使える。"""

	def __init__(self, board):
		super().__init__(board)
		self.board, self.session = board, board.session
		session = self.session
		self.setCursor(Qt.CursorShape.ArrowCursor)
		self.line = Flow(self, 0)
		self.line.setContentsMargins(0, 0, 0, 0)
		def button(text, run):
			out = QPushButton(text, focusPolicy=Qt.FocusPolicy.NoFocus, clicked=lambda _=False: run())
			out.setStyleSheet(theme.OVERLAY.format("#3C6EA5", "white"))
			self.line.addWidget(out)
			return out
		self.copy, self.paste = button("コピー", board.copy), button("貼り付け", board.begin_paste)
		space = QWidget()
		space.setFixedSize(16, 1)
		self.line.addWidget(space)
		self.area = [button(text, run) for text, run in (
			("左へ90度", lambda: board.transform(270)), ("右へ90度", lambda: board.transform(90)), ("東西反転", lambda: board.transform(flip="x")), ("北南反転", lambda: board.transform(flip="y")),
			("周りを壁で囲む", self._around), ("柱を自動で置く…", lambda: self.operate("pillar auto", slot=session.numbers["pillar"] or 1)),
			("壁を混ぜる…", lambda: self.operate("wall mix")), ("床を混ぜる…", lambda: self.operate("ground mix")), ("天井を混ぜる…", lambda: self.operate("ceiling mix")), ("床の属性と動き…", self._floors),
		)]
		tips.describe(self, tips.AREA)
		for signal in (session.selectionChanged, session.toolChanged, session.workChanged, session.floorOpened, board.pasting):
			signal.connect(self.load)

	def load(self, *_):
		session, pasting = self.session, self.board.paste is not None
		chosen, free = session.floor is not None and session.rect is not None, not session.locked
		was, on = self.isHidden(), session.tool == "select" and session.floor is not None
		self.setVisible(on)
		self.copy.setEnabled(chosen and not pasting)
		self.paste.setEnabled(pasting and free)
		for button in self.area:
			button.setEnabled(chosen and free and not pasting)
		if was == on:
			self.board.resettle()

	def _around(self):
		self.session.edit(("wall", {"around": self.session.rect, "slot": self.session.numbers["wall"]}))

	def _floors(self):
		"""通行は壁だけに指定できるため、床をまとめて変えるときは出さない。"""
		self.operate("face set", hidden=("places", "passable"), texts={"": "範囲の床の、アニメーションと属性の指定", "rect": "範囲", "unset": "animation、attributes、attributes.名前 を取り除く"})

	def operate(self, name, **values):
		if "rect" in [p.name for p in operations.OPERATIONS[name].params]:
			values["rect"] = self.session.rect
		OperationDialog(self.board, self.session, name, **values).exec()

	def place(self):
		"""地図の左下に置く。幅が足りなければ折り返す。"""
		area = self.parentWidget()
		width = max(1, area.width() - RULER - 2 * PAD)
		height = self.line.heightForWidth(width)
		self.setGeometry(RULER + PAD, area.height() - RULER - PAD - height, width, height)
		self.line.setGeometry(self.rect())
		# ボタンのない所は、地図として操作できるようにする
		self.setMask(self.childrenRegion())
		# 切り替えのボタンは、押した瞬間に動かないよう、このボタン群を隠している間も、その上に置く
		modes = self.board.modes
		modes.setGeometry(QRect(QPoint(RULER + PAD, self.y() - PAD - modes.sizeHint().height()), modes.sizeHint()))


class MapView(QWidget):
	aimed = Signal()			# クリックで 1 つを選んだ
	chosen = Signal(str)			# 選んでいる位置か範囲の説明
	pasting = Signal(bool)			# 貼り付ける場所の枠を出したか、消した
	pointed = Signal(QPointF)		# マウスの位置
	freed = Signal()				# ボタンを離したか、途中の操作をやめた
	viewed = Signal()				# 倍率か表示範囲

	def __init__(self, session):
		super().__init__()
		self.session = session
		self.scale, self.origin = NORMAL, QPointF(60, 400)
		self.layer = None
		self.slid = False		# クリックの後に、右の領域の出し入れで動いたか
		self.whole = True		# 全体を表示したまま、拡大も移動もしていないか
		self.pressed = None		# 右ボタンを押した位置。動かしたら None
		self.fallback = None	# 地図で使わないキー（歩くキーなど）を渡す相手
		self.mouse = self.start = self.grip = self.drag = None
		self.paste = None		# 貼り付ける場所の枠。at は南西のグリッド、source は同じフロアのコピーした範囲
		self.ends = None		# 範囲を選んだドラッグの、始めと終わりのグリッド
		self.tug = None			# 枠をドラッグしている間の、枠の中でつかんだグリッド
		self.moving = None		# プレビューでドラッグしている置物
		self.path, self.glow, self.glow_until = [], set(), 0
		self.spun = 0			# ドラッグの間に、ホイールで回した角度（度）
		self.twin = False		# 置物を動かす代わりに、複製するか。Ctrl を押している間
		self.again = False		# 選んである置物を、もう 1 度押したか
		self.setMouseTracking(True)
		self.setMinimumSize(240, 200)
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.fade = QTimer(self, interval=60, timeout=self._fade)
		session.floorOpened.connect(self.fit)
		session.floorChanged.connect(lambda _: self.redraw())
		session.projectChanged.connect(self.redraw)
		session.outsideChanged.connect(self.shine)
		session.floorOpened.connect(self._reopened)
		session.toolChanged.connect(self._tooled)
		session.walked.connect(self.follow)
		for signal in (session.selectionChanged, session.moved, session.doorsChanged):
			signal.connect(self.update)
		for signal in (session.selectionChanged, session.toolChanged, session.floorOpened, session.moved):
			signal.connect(self._tell)
		# マウスのあるグリッドの座標。右上に重ね、マウスの操作は下の地図に通す
		self.place = QLabel("", self, visible=False)
		self.place.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
		self.place.setStyleSheet("background: rgba(38, 40, 44, 215); color: #DCDCDC; border: 1px solid #5A5E66; padding: 4px 9px;")
		self.hint = QLabel("", self, visible=False)		# 複製の案内
		self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
		self.hint.setStyleSheet("background: rgba(20, 21, 24, 215); color: white; padding: 3px 8px; font-weight: bold;")
		self.modes, self.clips = Modes(self), Clips(self)		# 地図の左下に重ねるボタン
		self.modes.load()
		self.clips.load()

	#-----------------------------------------------------------
	# 座標

	def screen(self, x, y):
		return QPointF(self.origin.x() + x * self.scale, self.origin.y() - y * self.scale)

	def spot(self, pos):
		"""画面の位置 → フロアの座標（小数）。"""
		return (pos.x() - self.origin.x()) / self.scale, (self.origin.y() - pos.y()) / self.scale

	def cell(self, pos, clamp=False):
		"""グリッド。フロアの外なら None。clamp なら端のグリッドにする。"""
		floor, (u, v) = self.session.floor, self.spot(pos)
		x, y = math.floor(u), math.floor(v)
		if clamp:
			return min(max(x, 0), floor.width - 1), min(max(y, 0), floor.height - 1)
		return (x, y) if floor.inside(x, y) else None

	def edge(self, pos):
		"""最も近い境界の (x, y, 面, グリッドの幅に対する距離)。マウスが使わないグリッドにあれば、隣のグリッドの面にする。"""
		floor, (u, v) = self.session.floor, self.spot(pos)
		x, y = math.floor(u), math.floor(v)
		gaps = {"north": y + 1 - v, "south": v - y, "east": x + 1 - u, "west": u - x}
		for face, gap in sorted(gaps.items(), key=lambda i: i[1]):
			if floor.used(x, y) if floor.inside(x, y) else False:
				return x, y, face, gap
			dx, dy = model.step(face)
			if floor.inside(x + dx, y + dy) and floor.used(x + dx, y + dy):
				return x + dx, y + dy, model.OPPOSITE[face], gap
		return None

	def corner(self, pos):
		"""最も近い角の (x, y, 角の中でマウスのあるグリッドの場所, 距離)。"""
		floor, (u, v) = self.session.floor, self.spot(pos)
		x, y = min(max(round(u), 0), floor.width), min(max(round(v), 0), floor.height)
		inner = (math.floor(u), math.floor(v), "pillar" + ("N" if v < y else "S") + ("E" if u < x else "W"))
		return x, y, inner, math.hypot(u - x, v - y)

	def hits(self, pos, near=.14, least=7):
		"""近くの置物の (x, y, グリッドの中で何番目か)。重なるときは、親を子より先に、近いものを遠いものより先にする。near（グリッドの幅に対する割合）と least（画素）の、大きいほうまでを近いとする。"""
		(u, v), floor, count, found = self.spot(pos), self.session.floor, {}, {}
		for order, (p, flat, root) in enumerate(zip(floor.props, self.session.view.flat, family.roots(floor))):
			at = tuple(root["at"])
			index = count[at] = count.get(at, -1) + 1
			a, b = self.where(flat)
			gap = math.hypot(a - u, b - v)
			if gap < max(near, least / self.scale):
				found[p["id"]] = gap, -order, (*at, index)
		if not found:
			return []
		parents = {p["id"]: p.get("parent") for p in floor.props}
		def depth(number):
			out = 0
			while number is not None:
				number = parents[number]
				out += number in found
			return out
		return [found[k][2] for k in sorted(found, key=lambda k: (depth(k), *found[k][:2]))]

	def circles(self, pos):
		"""「置物」の道具で、置かずに選ぶ対象。円の中だけとし、すぐ隣には置けるようにする。階段には円がない。"""
		kinds = self.session.view.props
		return [h for h in self.hits(pos, .12, 4) if kinds[self.session.spots_at(*h[:2])[h[2]]["slot"]] not in STAIRS]

	@staticmethod
	def where(prop):
		"""面を親とする形に直した置物の、フロアの座標での位置。"""
		dx, dy = model.step(prop["anchor"]) if prop["anchor"] in model.WALLS else (0, 0)
		return prop["at"][0] + .5 + dx / 2 + prop["offset"][0] / CELL, prop["at"][1] + .5 + dy / 2 + prop["offset"][2] / CELL

	def fit(self):
		"""全体が見える大きさにする。"""
		self.cancel()
		self.whole = True
		self._fill()
		self.redraw()

	def _fill(self):
		floor = self.session.floor
		if floor:
			w, h = self.width() - RULER - 2 * PAD, self.height() - RULER - PAD - self.foot()
			self.scale = min(64.0, max(LOW, min(w / floor.width, h / floor.height)))

	def foot(self):
		"""地図の下の余白。重ねたボタンの分だけ広げる。「作成」「削除」「選択」を切り替えても変えず、地図を動かさない。"""
		return FOOT if self.modes.isHidden() else max(FOOT, self.modes.height() + self.clips.height() + 3 * PAD)

	def resettle(self):
		"""下のボタンを出すか、隠したときに、地図の位置を合わせる。"""
		self.clips.place()
		if self.whole:
			self._fill()
		self.redraw()

	def extent(self):
		"""余白と目盛りを含む、地図全体の (幅, 高さ)。"""
		floor = self.session.floor
		return (floor.width * self.scale + 2 * PAD + RULER, floor.height * self.scale + PAD + self.foot() + RULER) if floor else (0, 0)

	def room(self):
		"""スクロールできる (横, 縦) の長さ。収まっていれば 0。"""
		w, h = self.extent()
		return max(0.0, w - self.width()), max(0.0, h - self.height())

	def offset(self):
		"""地図の左上から見た、表示範囲の位置。"""
		floor = self.session.floor
		return (RULER + PAD - self.origin.x(), PAD - self.origin.y() + floor.height * self.scale) if floor else (0.0, 0.0)

	def scroll_to(self, x=None, y=None):
		"""表示範囲を動かす。地図の端で止め、収まっている向きは中央に置く。"""
		floor = self.session.floor
		if floor is None:
			return
		old, room, extent, size = self.offset(), self.room(), self.extent(), (self.width(), self.height())
		a, b = (min(max(o if v is None else v, 0.0), r) if r else (e - s) / 2 for v, o, r, e, s in zip((x, y), old, room, extent, size))
		self.origin = QPointF(RULER + PAD - a, PAD - b + floor.height * self.scale)
		self.layer = None
		self.update()
		self.viewed.emit()

	def reveal(self, x, y):
		"""グリッドが見える位置まで動かす。"""
		p = self.screen(x + .5, y + .5)
		if not QRectF(RULER, 0, self.width() - RULER, self.height() - RULER).contains(p):
			self.whole = False
			self.origin += QPointF(self.width() / 2, self.height() / 2) - p
			self.redraw()

	def show_moving(self, prop):
		self.moving = prop
		self.update()

	def follow(self):
		"""歩いて表示範囲から出たら、いるグリッドが収まる所まで動かす。行き先も見えるよう、周りの 1 グリッドも入れる。"""
		area = QRectF(RULER, 0, self.width() - RULER, self.height() - RULER)
		x, y = self.session.walker.at
		here = QRectF(self.screen(x, y + 1), self.screen(x + 1, y))
		# ドラッグの途中で動かすと、囲んだ範囲がずれる
		if area.contains(here) or self.start is not None:
			return
		def shift(low, high, start, end):
			room = max(0.0, min(self.scale, (end - start - self.scale) / 2))
			return min(0.0, low - room - start) or max(0.0, high + room - end)
		self.whole = False
		a, b = self.offset()
		self.scroll_to(a + shift(here.left(), here.right(), area.left(), area.right()), b + shift(here.top(), here.bottom(), area.top(), area.bottom()))

	#-----------------------------------------------------------
	# 表示

	def redraw(self):
		self.layer = None
		self.update()
		self.scroll_to()

	def resizeEvent(self, event):
		super().resizeEvent(event)
		self._put_place()
		self.resettle()

	def _show_place(self, cell):
		"""マウスのあるグリッドの座標を示す。グリッドの外では隠す。"""
		if cell:
			self.place.setText(f"座標( {cell[0]}, {cell[1]} )")
			self._put_place()
		self.place.setVisible(bool(cell))

	def _put_place(self):
		self.place.adjustSize()
		self.place.move(self.width() - self.place.width() - PAD, PAD)

	def shine(self, changed):
		"""外で変わった場所を、しばらく目立たせる。"""
		self.glow, self.glow_until = changed, time.monotonic() + GLOW
		self.fade.start()

	def _fade(self):
		if time.monotonic() >= self.glow_until:
			self.glow = set()
			self.fade.stop()
		self.update()

	def paintEvent(self, event):
		painter = QPainter(self)
		if self.session.floor is None:
			painter.fillRect(self.rect(), QColor(theme.color("ruler")))
			painter.setPen(QColor(theme.color("scale")))
			painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "フロアがありません。右上の「フロア作成」から作れます")
			return
		if self.layer is None:
			self.layer = self._layer()
		painter.drawPixmap(0, 0, self.layer)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing)
		self._marks(painter)
		self._player(painter)
		self._ruler(painter)

	def _layer(self):
		"""フロアの中身。見えるグリッドだけを、色ごとにまとめて描く。"""
		ratio = self.devicePixelRatioF()
		out = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
		out.setDevicePixelRatio(ratio)
		out.fill(QColor("#A79F8D"))
		floor, view, s = self.session.floor, self.session.view, self.scale
		(u0, v1), (u1, v0) = self.spot(QPointF(0, 0)), self.spot(QPointF(self.width(), self.height()))
		xs = range(max(0, math.floor(u0)), min(floor.width, math.ceil(u1)))
		ys = range(max(0, math.floor(v0)), min(floor.height, math.ceil(v1)))
		layers = [{} for _ in range(5)]		# 下から順に、色 → 四角の一覧
		texts, stairs = [], view.stairs()
		grid, thick = floor.grid, max(1.5, s / 12)
		def add(level, color, x, y, w, h):
			layers[level].setdefault(color, []).append(QRectF(x, y, w, h))
		for y in ys:
			for x in xs:
				px, py = self.origin.x() + x * s, self.origin.y() - (y + 1) * s
				if not floor.used(x, y):
					add(0, plan.ROCK, px, py, s, s)
					continue
				ground = grid["floor"][y][x]
				add(0, plan.GROUND if ground else plan.PIT, px, py, s, s)
				if ground and view.bridge[ground]:
					add(0, plan.PIT, px, py, s, s)
					turned = grid["floorTurn"][y][x] % 2
					add(1, plan.BRIDGE, *((px, py + s / 4, s, s / 2) if turned else (px + s / 4, py, s / 2, s)))
				elif ground > 1 and s >= 14:
					texts.append((QRectF(px, py, s, s), str(ground), "#A8996F"))
				zone = grid["zone"][y][x]
				if zone:
					add(2, plan.ZONES[(zone - 1) % len(plan.ZONES)] + "|56", px, py, s, s)
				if not grid["ceiling"][y][x]:
					gap, line = s * .08, max(1, s / 18)
					for box in ((gap, gap, s - 2 * gap, line), (gap, s - gap - line, s - 2 * gap, line), (gap, gap, line, s - 2 * gap), (s - gap - line, gap, line, s - 2 * gap)):
						add(2, plan.OPEN, px + box[0], py + box[1], box[2], box[3])
				for face in model.WALLS:
					self._wall(add, x, y, face, px, py, s, thick)
				for pillar in model.PILLARS:
					if grid[pillar][y][x]:
						r = max(2, s / 9)
						add(4, plan.PILLAR, px + (s - r if pillar[7] == "E" else 0), py + (0 if pillar[6] == "N" else s - r), r, r)
		painter = QPainter(out)
		painter.setPen(Qt.PenStyle.NoPen)
		for level, colors in enumerate(layers):
			for color, boxes in colors.items():
				text, _, alpha = color.partition("|")
				shade = QColor(text)
				if alpha:
					shade.setAlpha(int(alpha))
				painter.setBrush(shade)
				painter.drawRects(boxes)
			if level == 1 and s >= 8:
				painter.setPen(QPen(QColor(plan.GRID), 1))
				for x in range(xs.start, xs.stop + 1):
					painter.drawLine(self.screen(x, ys.start), self.screen(x, ys.stop))
				for y in range(ys.start, ys.stop + 1):
					painter.drawLine(self.screen(xs.start, y), self.screen(xs.stop, y))
				painter.setPen(Qt.PenStyle.NoPen)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing)
		for (x, y), kind in stairs.items():
			self._stairs(painter, x, y, kind)
		painter.setFont(QFont(self.font().family(), max(6, min(11, int(s / 4)))))
		for box, text, color in texts:
			painter.setPen(QColor(color))
			painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
		for p in view.flat:
			if p["at"][0] in xs and p["at"][1] in ys and view.props[p["slot"]] not in STAIRS:
				self._prop(painter, p, plan.PARTICLE if view.props[p["slot"]] == "particle" else plan.PROP)
		painter.end()
		return out

	def _wall(self, add, x, y, face, px, py, s, thick):
		"""グリッドの内側に寄せて描き、片側だけの壁も見分けられるようにする。"""
		floor, view = self.session.floor, self.session.view
		number = floor.grid[face][y][x]
		def bar(level, a, b, depth, color, skip=0.0):
			at = {"north": (a * s, skip, (b - a) * s, depth), "south": (a * s, s - depth - skip, (b - a) * s, depth), "west": (skip, a * s, depth, (b - a) * s), "east": (s - depth - skip, a * s, depth, (b - a) * s)}[face]
			add(level, color, px + at[0], py + at[1], at[2], at[3])
		if number:
			if view.solid[number]:
				bar(3, 0, 1, thick, wall_color(number))
			else:
				bar(3, 0, .25, thick, plan.INK)
				bar(3, .75, 1, thick, plan.INK)
				bar(3, .25, .75, thick * 1.6 if view.doors[number] else thick, plan.DOOR if view.doors[number] else plan.ARCH)
		to = floor.neighbour(x, y, face)
		if to and floor.used(*to) and floor.grid[model.OPPOSITE[face]][to[1]][to[0]] != number:
			bar(3, .1, .9, max(1.5, thick / 2), DIFFER, thick)
		passable = floor.faces.get((x, y, face), {}).get("passable")
		if passable is not None:
			bar(4, .4, .6, thick * 2, "#2E9E4F" if passable else plan.MARK)

	def _stairs(self, painter, x, y, kind):
		"""進む向きに細くなる段で示す。"""
		angle = next(p["rotation"] for p in self.session.floor.props if p.get("at") == [x, y] and self.session.view.props[p["slot"]] == kind)
		dx, dy, s, c = math.sin(math.radians(angle)), -math.cos(math.radians(angle)), self.scale, self.screen(x + .5, y + .5)
		painter.setPen(QPen(QColor("#E0B040" if kind == "stairsDown" else "#C77B30"), max(2, s / 12)))
		for i in range(5):
			t, half = (i - 2) * s * .16, s * (.34 - .05 * i)
			m = c + QPointF(dx * t, dy * t)
			painter.drawLine(m + QPointF(-dy * half, dx * half), m + QPointF(dy * half, -dx * half))

	def _prop(self, painter, prop, color=plan.PROP):
		c, r, a = self.screen(*self.where(prop)), max(2.5, self.scale / 9), family.heading(prop)
		painter.setPen(QPen(QColor(color), max(1, r / 3)))
		painter.setBrush(QColor(color))
		painter.drawEllipse(c, r, r)
		if a is not None:
			a = math.radians(a)
			painter.drawLine(c, c + QPointF(math.sin(a), -math.cos(a)) * r * 1.9)
		if self.scale >= 24:
			# 台座に付けた炎の番号が、台座の番号と重ならないようにする
			painter.drawText(c + QPointF(r + 2, -r * 1.2 if color == plan.PARTICLE else r), str(prop["slot"]))

	def _box(self, rect):
		"""範囲の、画面での四角。"""
		x, y, w, h = rect
		return QRectF(self.screen(x, y + h), self.screen(x + w, y))

	def _bar(self, x, y, face, both=True):
		"""境界を示す帯。"""
		p, s, d = self.screen(x, y + 1), self.scale, max(4, self.scale / 6)
		out = d if both else 0
		return {
			"north": QRectF(p.x(), p.y() - out, s, d + out), "south": QRectF(p.x(), p.y() + s - d, s, d + out),
			"west": QRectF(p.x() - out, p.y(), d + out, s), "east": QRectF(p.x() + s - d, p.y(), d + out, s),
		}[face]

	def _marks(self, painter):
		painter.setPen(Qt.PenStyle.NoPen)
		if self.glow:
			painter.setBrush(QColor(255, 210, 40, int(150 * max(0, min(1, (self.glow_until - time.monotonic()) / GLOW)))))
			painter.drawRects([self._box([*c, 1, 1]) for c in self.glow])
		if self.paste:
			self._frames(painter)
		if self.session.rect and not (self.paste and self.session.place is None and self.session.prop is None):
			self._selection(painter)
		self._pointer(painter)

	def _frames(self, painter):
		"""コピーした範囲と、その上に、貼り付ける場所の枠。"""
		painter.setBrush(Qt.BrushStyle.NoBrush)
		if self.paste["source"]:
			painter.setPen(QPen(HELD, 3))
			painter.drawRect(self._box(self.paste["source"]))
		box = self._box(self._target())
		# 明るい地図でも見えるよう、濃い線で縁取る
		painter.setPen(QPen(QColor(40, 30, 0, 200), 5))
		painter.drawRect(box)
		painter.setPen(QPen(PUT, 3))
		painter.setBrush(QColor(255, 212, 0, 60))
		painter.drawRect(box)

	def _loose(self):
		"""プレビューで動かせる置物（階段を除く）を選んでいるか。"""
		session = self.session
		if session.prop is None:
			return False
		return session.view.props[session.props_at(*session.rect[:2])[session.prop]["slot"]] not in STAIRS

	def _selection(self, painter):
		session = self.session
		if session.place in model.PILLARS:
			x, y = session.rect[:2]
			painter.setBrush(FIXED)
			painter.drawEllipse(self.screen(x + (.88 if session.place[7] == "E" else .12), y + (.88 if session.place[6] == "N" else .12)), self.scale / 7, self.scale / 7)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.setPen(QPen(LOOSE if self._loose() else FIXED if session.place or session.prop is not None else EMPTY, 2))
		painter.drawRect(self._box(session.rect))
		if session.place in ("floor", "ceiling") and session.marked:
			# 床は塗り、天井は破線の四角で見分ける
			inner = self._box(session.rect).adjusted(*(v * self.scale * .2 for v in (1, 1, -1, -1)))
			if session.place == "floor":
				painter.fillRect(inner, QColor(138, 79, 224, 110))
			else:
				painter.setPen(QPen(FIXED, 2, Qt.PenStyle.DashLine))
				painter.drawRect(inner)
		if session.place in model.WALLS:
			dx, dy = model.step(session.place)
			x, y = session.rect[0] + .5 + dx * .4, session.rect[1] + .5 + dy * .4
			painter.setPen(QPen(FIXED, max(3, self.scale / 9)))
			painter.drawLine(self.screen(x - abs(dy) * .4, y - abs(dx) * .4), self.screen(x + abs(dy) * .4, y + abs(dx) * .4))
			painter.setBrush(Qt.BrushStyle.NoBrush)
		if self._loose():
			p = self.drag or self.moving or session.spots_at(*session.rect[:2])[session.prop]
			parent = session.props_at(*session.rect[:2])[session.prop].get("parent")
			if parent is not None:
				# 親との間を線で結ぶ
				up = next(f for q, f in zip(session.floor.props, session.view.flat) if q["id"] == parent)
				painter.setPen(QPen(QColor("#FFB000"), 1.5, Qt.PenStyle.DashLine))
				painter.drawLine(self.screen(*self.where(up)), self.screen(*self.where(p)))
			self._prop(painter, p, "#D05A00")
			painter.setPen(QPen(QColor("#FFB000"), 2))
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.drawEllipse(self.screen(*self.where(p)), self.scale / 5, self.scale / 5)

	def _pointer(self, painter):
		"""マウスの下の、これから変わる場所。"""
		painter.setPen(Qt.PenStyle.NoPen)
		if self.mouse is None or self.session.locked or self.paste:
			return
		painter.setBrush(LOSE if self.session.tool == "unused" else GHOST)
		for box in self._ghost():
			painter.drawRect(box)
		spot = self._spot()
		if spot:
			c, r = self.screen(*spot), max(3, self.scale / 9)
			painter.setPen(QPen(QColor("white"), 1.5))
			painter.setBrush(SPOT)
			painter.drawEllipse(c, r, r)

	def _spot(self):
		"""「置物」の道具でクリックしたときに置かれる位置（フロアの座標）。置けないときと、すでにある置物を選ぶときは None。"""
		if self.session.tool != "prop" or self.drag is not None or not self.cell(self.mouse) or self.circles(self.mouse):
			return None
		values = self._new_prop()
		if not values:
			return None
		if "offset" not in values:
			# 試しに置いて、決まった位置を調べる。置物の並びのほかは、変わらない
			floor = copy.copy(self.session.floor)
			try:
				cells.prop_add(floor, self.session.project.parts, **values)
			except ToolError:
				return None
			return self.where(rules.View(floor, self.session.project.parts).flat[-1])
		return self.where(values)

	def _ghost(self):
		"""クリックしたら変わる場所の四角。「置物」の道具で円の上にあるときは、選ぶ置物を囲む。"""
		tool, one = self.session.tool, self.session.one_side
		if tool in RECTS or tool == "select" and self.start:
			if self.start or self.cell(self.mouse):
				return [self._box(self._rect())]
		elif tool == "wall":
			hit = self.edge(self.mouse)
			return [self._bar(*e, not one) for e in (self.path or ([hit[:3]] if hit else []))]
		elif tool == "pillar":
			r, spots = self.scale / 6, self.path or [self._pillar(self.mouse)]
			corners = [self.screen(*(s if len(s) == 2 else (s[0] + (s[2][7] == "E"), s[1] + (s[2][6] == "N")))) for s in spots if s]
			return [QRectF(c.x() - r, c.y() - r, r * 2, r * 2) for c in corners]
		elif tool in ("prop", "stairs") and self.cell(self.mouse):
			if self.drag is not None:
				return []
			found = self.circles(self.mouse) if tool == "prop" else []
			if found:
				at, r = self.screen(*self.where(self.session.spots_at(*found[0][:2])[found[0][2]])), max(8, self.scale / 5)
				return [QRectF(at.x() - r, at.y() - r, r * 2, r * 2)]
			return [self._box([*self.cell(self.mouse), 1, 1])]
		return []

	def _player(self, painter):
		"""現在地と向き。"""
		x, y = self.session.walker.at
		c, r = self.screen(x + .5, y + .5), max(5, self.scale * .28)
		painter.save()
		painter.translate(c)
		painter.rotate(HEADING[self.session.walker.facing])
		painter.setPen(QPen(QColor("white"), 1.5))
		painter.setBrush(QColor("#D0342C"))
		painter.drawPolygon(QPolygonF([QPointF(0, -r), QPointF(r * .7, r * .75), QPointF(0, r * .35), QPointF(-r * .7, r * .75)]))
		painter.restore()

	def _ruler(self, painter):
		floor = self.session.floor
		painter.setPen(Qt.PenStyle.NoPen)
		ground = QColor(theme.color("ruler"))
		ground.setAlpha(225)
		painter.setBrush(ground)
		painter.drawRect(QRectF(0, 0, RULER, self.height()))
		painter.drawRect(QRectF(RULER, self.height() - RULER, self.width(), RULER))
		painter.setPen(QColor(theme.color("scale")))
		every = next(n for n in (1, 2, 5, 10, 20) if n * self.scale >= 22 or n == 20)
		for x in range(0, floor.width, every):
			px = self.screen(x + .5, 0).x()
			if px > RULER:
				painter.drawText(QRectF(px - 20, self.height() - RULER, 40, RULER), Qt.AlignmentFlag.AlignCenter, str(x))
		for y in range(0, floor.height, every):
			py = self.screen(0, y + .5).y()
			if py < self.height() - RULER:
				painter.drawText(QRectF(0, py - 10, RULER, 20), Qt.AlignmentFlag.AlignCenter, str(y))

	#-----------------------------------------------------------
	# マウス

	def _rect(self):
		"""ドラッグ中の範囲。始めていなければ、マウスの下の 1 グリッド。"""
		a, b = self.cell(self.start or self.mouse, True), self.cell(self.mouse, True)
		x, y = min(a[0], b[0]), min(a[1], b[1])
		return [x, y, abs(a[0] - b[0]) + 1, abs(a[1] - b[1]) + 1]

	def _span(self):
		"""ドラッグの、始めと終わりのグリッド。"""
		return self.cell(self.start, True), self.cell(self.mouse, True)

	def _tell(self, *_):
		"""選んでいる位置か範囲と、選んだパーツの種類を知らせる。範囲は、ドラッグを始めたグリッドから、終えたグリッド（途中なら今のグリッド）の順に示す。"""
		session, text = self.session, ""
		if session.floor is None:
			rect = None
		elif self.start is not None and session.tool == "select":
			rect, ends = self._rect(), self._span()
		else:
			rect, ends = session.rect if session.tool == "select" or session.marked else None, self.ends
		if rect:
			x, y, w, h = rect
			if not ends or [min(ends[0][0], ends[1][0]), min(ends[0][1], ends[1][1]), abs(ends[0][0] - ends[1][0]) + 1, abs(ends[0][1] - ends[1][1]) + 1] != list(rect):
				ends = (x, y), (x + w - 1, y + h - 1)
			(a, b), (c, d) = ends
			text = f"選択範囲( {a}, {b} ) - ( {c}, {d} ) [ {w}, {h} ]"
			if [w, h] == [1, 1]:
				kind = session.part() if rect == session.rect else None
				text = f"選択位置( {x}, {y} )" + {None: "", "prop": " 置物パーツ"}.get(kind, " 基本パーツ")
		self.chosen.emit(text)

	def _pillar(self, pos):
		"""柱を置く角。片側だけなら、マウスのあるグリッドの場所。"""
		x, y, inner, _ = self.corner(pos)
		if not self.session.one_side:
			return x, y
		return inner if self.session.floor.inside(*inner[:2]) and self.session.floor.used(*inner[:2]) else None

	def mouseDoubleClickEvent(self, event):
		# 1 度目のクリックで右の領域が出て、地図が動いた後は、2 度目が別の所に効かないようにする
		if self.slid:
			self.slid = False
			event.accept()
		else:
			self.mousePressEvent(event)

	def mousePressEvent(self, event):
		self.slid = False
		self.setFocus()
		if self.session.floor is None:
			return
		self.mouse = event.position()
		if event.button() == Qt.MouseButton.MiddleButton:
			self.grip = self.mouse
		elif event.button() == Qt.MouseButton.RightButton:
			if self.start is not None or self.tug is not None:
				self.cancel()
			else:
				self.grip = self.pressed = self.mouse
		elif event.button() == Qt.MouseButton.LeftButton:
			if self.paste:
				if self._on_frame():
					(x, y), at = self.cell(self.mouse), self.paste["at"]
					self.tug = x - at[0], y - at[1]
					self.setCursor(Qt.CursorShape.ClosedHandCursor)
				return
			self.start = self.mouse
			self._press(self.session.tool)
			self._tell()
		self.update()

	def _press(self, tool):
		self.path = []
		if tool == "prop":
			hits, session = self.circles(self.start), self.session
			chosen = (*session.area()[:2], session.prop)
			self.again = chosen in hits
			if hits:
				# 選んである置物の上なら、重なっていてもそれを動かす
				found = chosen if self.again else hits[0]
				session.select([*found[:2], 1, 1], None, found[2], session.follow)
				if not session.locked:
					self.spun = 0
					self.drag = dict(session.spots_at(*found[:2])[found[2]])
		elif tool in ("wall", "pillar"):
			self._collect()

	def _collect(self):
		"""ドラッグで通った壁か柱を集める。"""
		if self.session.tool == "wall":
			hit = self.edge(self.mouse)
			# 角の近くでは、直交する壁を拾わないようにする
			found = hit[:3] if hit and (not self.path or hit[3] < .3 and self.corner(self.mouse)[3] > .3) else None
		else:
			found = self._pillar(self.mouse) if not self.path or self.corner(self.mouse)[3] < .3 else None
		if found and found not in self.path:
			self.path.append(found)

	def mouseMoveEvent(self, event):
		if self.session.floor is None:
			return
		self.mouse = event.position()
		if self.grip is not None:
			self._drag_view()
		elif self.start is not None and self.session.tool in ("wall", "pillar"):
			self._collect()
		elif self.drag is not None:
			self._move_prop()
			self._double(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
		elif self.tug is not None:
			(x, y), (a, b) = self.cell(self.mouse, True), self.tug
			self._frame_to(x - a, y - b)
		elif self.paste:
			self._point()
		cell = self.cell(self.mouse)
		self._show_place(cell)
		self.pointed.emit(self.mouse)
		if self.start is not None:
			self._tell()
		self.update()

	def _drag_view(self):
		"""右か中ボタンのドラッグで、表示範囲を動かす。"""
		if self.pressed is not None:
			if (self.mouse - self.pressed).manhattanLength() < SLIP:
				return
			self.pressed = None
		if any(self.room()):
			self.setCursor(Qt.CursorShape.ClosedHandCursor)
			self.whole = False
			moved, (x, y) = self.mouse - self.grip, self.offset()
			self.scroll_to(x - moved.x(), y - moved.y())
		self.grip = self.mouse

	def _move_prop(self):
		"""床と天井の置物はグリッドをまたいで、壁の置物は面に沿って動かす。"""
		if (self.mouse - self.start).manhattanLength() < 4:
			return
		u, v = self.spot(self.mouse)
		x, y = self.session.rect[:2]
		p, old = self.drag, self.session.spots_at(x, y)[self.session.prop]
		if "parent" in self.session.props_at(x, y)[self.session.prop]:
			# 子は、親のアンカーにかかわらず、上から見て自由に動かす
			a, b = self.where({**p, "offset": [0, 0, 0]})
			self.drag = {**p, "offset": [tidy((u - a) * CELL, STEP), old["offset"][1], tidy((v - b) * CELL, STEP)]}
			return
		if p["anchor"] in model.WALLS:
			axis, value = (0, u - x - .5) if p["anchor"] in ("north", "south") else (2, v - y - .5)
			offset = list(old["offset"])
			offset[axis] = tidy(min(.5, max(-.5, value)) * CELL, STEP)
			self.drag = {**p, "offset": offset}
			return
		cell = self.cell(self.mouse)
		if cell and self.session.floor.used(*cell):
			self.drag = {**p, "at": list(cell), "offset": [tidy((u - cell[0] - .5) * CELL, STEP), old["offset"][1], tidy((v - cell[1] - .5) * CELL, STEP)]}

	def _shifted(self, drag):
		"""ドラッグしている置物を、元の場所から動かしたか。"""
		old = self.session.spots_at(*self.session.rect[:2])[self.session.prop]
		return any(drag[k] != old[k] for k in ("at", "offset"))

	def _double(self, on):
		"""動かしている置物を複製するかを変え、マウスのそばに示す。動かしていなければ、複製しない。"""
		on = bool(on) and self.drag is not None and self._shifted(self.drag)
		if on:
			session = self.session
			full, text = session.copying(cells.at_cell(session.floor, session.rect[:2])[session.prop], self.drag["at"])
			self.hint.setText(text)
			self.hint.adjustSize()
			at = self.mouse.toPoint()
			self.hint.move(max(0, min(at.x() + 18, self.width() - self.hint.width())), max(0, at.y() - 30))
			self.setCursor(Qt.CursorShape.ForbiddenCursor if full else Qt.CursorShape.DragCopyCursor)
		elif self.twin:
			self.unsetCursor()
		self.twin = on
		self.hint.setVisible(on)

	def mouseReleaseEvent(self, event):
		if event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
			if self.pressed is not None:
				# 動かさなければ、右クリックとして、途中の操作をやめるか、マウスの位置のパーツを一覧で選び、選択を解除する
				if self.paste:
					self.uncopy()
				else:
					# 解除で右の領域が隠れると地図が動くため、先に調べる
					number = self._sample()
					self.session.deselect()
					if number is not None:
						self.session.choose(None, number)
			self.grip = self.pressed = None
			self._point()
		elif event.button() == Qt.MouseButton.LeftButton and self.tug is not None:
			self.tug = None
			self._point()
		elif event.button() == Qt.MouseButton.LeftButton and self.start is not None:
			self.mouse = event.position()
			start, path, drag = self.start, self.path, self.drag
			rect, self.ends = self._rect(), self._span()
			self.start, self.path, self.drag = None, [], None
			self._double(False)
			self._release(start, rect, path, drag, bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
			if self.session.tool not in ("select", "unused", "prop"):
				hit = self.edge(self.mouse) if self.session.tool in ("wall", "pillar") else None
				self._visit(self.cell(self.mouse), hit and hit[:2])
			self._tell()
			self.freed.emit()
		self.update()

	def _release(self, start, rect, path, drag, twin=False):
		"""ドラッグを、1 回の操作として行う。twin なら、置物を動かす代わりに複製する。"""
		session = self.session
		tool, number = session.tool, session.numbers.get(session.tool)
		if tool == "select":
			if rect[2:] != [1, 1]:
				session.select(rect)
			else:
				self._pick(start, rect)
		elif tool == "cell":
			session.edit(("cell", {"rect": rect, "use": True}))
		elif tool == "unused":
			session.edit(("cell", {"rect": rect, "use": False}))
		elif tool in ("floor", "ceiling"):
			session.put_surface(tool, rect, {"slot": number, **({"turn": session.turn} if number else {})})
		elif tool == "zone":
			session.edit(("zone", {"rect": rect, "set": number}))
		elif tool == "wall" and path:
			session.put_wall(path, number)
		elif tool == "pillar" and path:
			session.edit(*(("pillar", {"slot": number, **({"oneSide": list(p)} if len(p) == 3 else {"corner": list(p)})}) for p in path))
		elif tool == "prop" and drag is not None:
			self._drop(start, drag, twin)
		elif tool == "prop":
			self._add_prop()
		elif tool == "stairs" and self.cell(self.mouse):
			at = list(self.cell(self.mouse))
			if number != NONE:
				session.edit(("stairs add", {"at": at, "slot": number, "direction": model.WALLS[session.turn], "noWalls": True}))
			elif tuple(at) in session.view.stairs():
				session.edit(("stairs remove", {"at": at}))

	def _pick(self, pos, rect):
		"""空間を 1 つ選ぶ。何もないグリッドでは、選択を解除する。"""
		if self.cell(pos) is None or not self.session.floor.used(*rect[:2]):
			self.session.deselect()
		else:
			self.session.select(rect)
			self.aimed.emit()

	def _sample(self):
		"""マウスの位置にある、道具と同じ種類のパーツの番号。何もなければ「なし」の番号とし、対象がない所と、空間を扱う道具では None。

		左クリックで変わる場所と同じ所を見る。
		"""
		session, tool, at = self.session, self.session.tool, self.cell(self.mouse)
		floor = session.floor
		if tool == "wall":
			hit = self.edge(self.mouse)
			return session.numbered(*hit[:3]) or 0 if hit else None
		if tool == "pillar":
			x, y, inner, _ = self.corner(self.mouse)
			# マウスのあるグリッドの柱を優先し、なければ同じ角のほかの柱を見る
			places = sorted(rules.around(floor, x, y), key=lambda p: p != inner)
			if session.one_side:
				places = [p for p in places if p == inner]
			return next((n for n in (floor.grid[place][j][i] for i, j, place in places) if n), 0) if places else None
		if at is None or not floor.used(*at):
			return None
		if tool == "prop":
			hits = self.circles(self.mouse)
			# 重なっているときは、左クリックと同じものにする
			chosen = (*session.area()[:2], session.prop)
			found = chosen if chosen in hits else hits[0] if hits else None
			return found and session.spots_at(*found[:2])[found[2]]["slot"]
		if tool == "stairs":
			return next((p["slot"] for p in session.props_at(*at) if session.view.props[p["slot"]] in STAIRS), NONE)
		return floor.grid[tool][at[1]][at[0]] if tool in ("floor", "ceiling", "zone") else None

	def _drop(self, start, drag, twin):
		session, (x, y) = self.session, self.session.rect[:2]
		old, prop = session.spots_at(x, y)[session.prop], session.props_at(x, y)[session.prop]
		if drag == old:
			# 動かさずにもう 1 度押したら、重なっている次の置物を選ぶ
			hits = self.circles(start)
			if self.again and len(hits) > 1:
				found = hits[(hits.index((x, y, session.prop)) + 1) % len(hits)]
				session.select([*found[:2], 1, 1], None, found[2], session.follow)
			if session.follow:
				self.aimed.emit()
			return
		values = {"offset": drag["offset"]} if drag["offset"] != old["offset"] else {}
		if "parent" in prop:
			up = next(i for i, p in enumerate(session.floor.props) if p["id"] == prop["parent"])
			near = family.attached(session.view, drag, family.exact(session.view)[up], prop.get("mount"))
			near["offset"][1] = prop["offset"][1]
			values = {k: near[k] for k in values}
		elif drag["at"] != old["at"]:
			values["to"] = drag["at"]
		if self.spun % 360:
			values["rotation"] = self._spun(prop)
		twin = twin and self._shifted(drag)
		done = session.edit(("prop copy" if twin else "prop set", {"id": prop["id"], **values}))
		if done:
			session.pick(done[0]["id"] if twin else prop["id"], session.follow)

	def _new_prop(self):
		"""マウスの位置に置くときの、prop add の値。置くものを選んでいないか、面がなければ None。"""
		session, x, y, (u, v) = self.session, *self.cell(self.mouse), self.spot(self.mouse)
		values = {"at": [x, y], "slot": session.numbers["prop"], "anchor": session.anchor}
		if session.floor.slot("prop", values["slot"]) is None or session.view.props[values["slot"]] in STAIRS:
			return None
		if session.anchor == "usual":
			usual = cells.standard(session.floor, session.project.parts, values["slot"], [x, y], point=((u - x - .5) * CELL, (v - y - .5) * CELL)) if session.floor.used(x, y) else None
			# 中央に置くものは、続けて置いても重ならないよう、面だけを置き方に従い、マウスの位置に置く
			if usual and usual.get("offset", [1])[::2] != [0, 0]:
				return {"slot": values["slot"], **({} if "parent" in usual else {"at": [x, y]}), **usual}
			values["anchor"] = (usual or {}).get("anchor", "floor")
		if session.anchor == "wall":
			hit = self.edge(self.mouse)
			if not hit:
				return None
			values.update(at=list(hit[:2]), anchor=hit[2])
		else:
			kinds = session.view.props
			# デカールは、面から少し離す既定の位置に任せる
			if kinds[values["slot"]:values["slot"] + 1] != ["decal"]:
				values["offset"] = [tidy((u - x - .5) * CELL, STEP), 0, tidy((v - y - .5) * CELL, STEP)]
		return values

	def _add_prop(self):
		session = self.session
		if not self.cell(self.mouse):
			return
		slot = session.numbers["prop"]
		if session.floor.slot("prop", slot) is None or session.view.props[slot] in STAIRS:
			session.notice.emit("左の「置物のスロット」で、置くものを選んでください")
			return
		values = self._new_prop()
		if values and session.edit(("prop add", values)):
			# 親に付けたものは、マウスのあるグリッドの置物になる
			at = values.get("at", self.cell(self.mouse))
			session.select([*at, 1, 1], None, len(session.props_at(*at)) - 1, session.follow)

	def leaveEvent(self, event):
		self.mouse = None
		self._show_place(None)
		self.update()

	def _spun(self, prop):
		return round((prop["rotation"] + self.spun) % 360, 1)

	def wheelEvent(self, event):
		if self.session.floor is None:
			return
		steps = event.angleDelta().y() / 120
		if self.drag is not None:
			step = 1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else ANGLE
			self.spun += (1 if steps > 0 else -1) * step
			session = self.session
			index = cells.at_cell(session.floor, session.rect[:2])[session.prop]
			new = family.changed(session.view, index, {"rotation": self._spun(session.floor.props[index])})[index]
			self.drag = {**new, "at": self.drag["at"], "offset": self.drag["offset"]}
			self.update()
			return
		pos = event.position()
		u, v = self.spot(pos)
		self.whole = False
		self.scale = min(HIGH, max(LOW, self.scale * 1.2 ** steps))
		self.origin = QPointF(pos.x() - u * self.scale, pos.y() + v * self.scale)
		self.redraw()

	#-----------------------------------------------------------
	# コピーと回転

	def cancel(self):
		"""途中の操作をやめる。貼り付ける場所の枠をドラッグしていれば、そこで止める。"""
		self.start = self.drag = self.tug = None
		self._double(False)
		self.path = []
		self._point()
		self._tell()
		self.update()
		self.freed.emit()

	def _close(self):
		"""貼り付ける場所の枠を消す。覚えた中身は残す。"""
		self.cancel()
		if self.paste:
			self.paste = None
			self.pasting.emit(False)

	def _tooled(self):
		"""道具を変えたら、貼り付けをやめる。別のフロアでコピーしていれば、「空間」の「選択」に戻ったときに続ける。"""
		if self.session.tool != "select":
			self._close()
		elif not self.paste:
			self.cancel()
			self._resume()

	def _reopened(self):
		self._close()
		self._resume()

	def _resume(self):
		session = self.session
		if session.tool == "select" and session.floor and session.clip and session.clip[0] != session.name:
			self._show_frame()

	def _show_frame(self):
		"""貼り付ける場所の枠を、コピーした場所と同じ所に出す。"""
		name, rect, _ = self.session.clip
		self.paste = {"rotate": 0, "flip": None, "at": rect[:2], "source": rect if name == self.session.name else None}
		self._frame_to(*rect[:2])
		self.reveal(*self.paste["at"])
		self.pasting.emit(True)
		self.setFocus()

	def copy(self):
		"""選んだ範囲を覚え、同じ所に、貼り付ける場所の枠を出す。"""
		session = self.session
		if session.floor is None or self.paste:
			return
		if session.rect is None:
			session.notice.emit("コピーする範囲を選んでください")
			return
		rect = list(session.rect)
		session.hold(rect)
		if session.tool != "select":
			session.choose("select")
		session.select(rect, go=False)
		self._show_frame()
		session.notice.emit(f"{session.floor.id} の {','.join(map(str, rect))} を覚えました")

	def uncopy(self):
		"""コピーをやめ、範囲を選んだ状態に戻す。"""
		source = self.paste["source"]
		self._close()
		self.session.hold(None)
		if source and self._inside(source):
			self.session.select(source, go=False)
		else:
			self.session.deselect()

	def _inside(self, rect):
		x, y, w, h = rect
		return x + w <= self.session.floor.width and y + h <= self.session.floor.height

	def begin_paste(self):
		"""枠の場所に貼り付ける。続けて貼り付けられるよう、枠は残す。枠が出ていなければ、先に枠を出す。"""
		session = self.session
		if session.floor is None:
			return
		if self.paste:
			if session.put(**{k: self.paste[k] for k in ("rotate", "flip")}, to=self.paste["at"]) is not None:
				session.notice.emit(f"{','.join(map(str, self.paste['at']))} に貼り付けました")
		elif session.clip:
			if session.tool != "select":
				session.choose("select")
			if not self.paste:
				self._show_frame()
		else:
			session.notice.emit("先に、範囲をコピーしてください")

	def _target(self):
		"""貼り付ける範囲。"""
		w, h = self.session.clip[1][2:]
		return [*self.paste["at"], *((h, w) if self.paste["rotate"] % 180 else (w, h))]

	def _frame_to(self, x, y):
		"""枠を、フロアからはみ出さないように動かす。"""
		floor, (w, h) = self.session.floor, self._target()[2:]
		self.paste["at"] = [max(0, min(x, floor.width - w)), max(0, min(y, floor.height - h))]
		self.update()

	def _on_frame(self):
		cell = self.mouse and self.cell(self.mouse)
		x, y, w, h = self._target()
		return bool(cell) and x <= cell[0] < x + w and y <= cell[1] < y + h

	def _point(self):
		"""枠の上では、マウスポインターを開いた手にする。"""
		if self.paste and self.session.floor and self._on_frame():
			self.setCursor(Qt.CursorShape.OpenHandCursor)
		else:
			self.unsetCursor()

	def _visit(self, *cells):
		"""「プレイヤーを追従」なら、cells のうち、最初の使うグリッドへプレイヤーを移す。"""
		floor = self.session.floor
		found = next((c for c in cells if c and floor.inside(*c) and floor.used(*c)), None)
		if self.session.follow and found and not self.session.locked and self.session.error is None:
			self.session.go(found)

	def transform(self, rotate=0, flip=None):
		"""選んだ範囲を、その場で回転か反転する。南西の角を動かさず、はみ出して残る所は使わないグリッドにする。"""
		session = self.session
		if session.floor is None or session.rect is None:
			return
		x, y, w, h = session.rect
		size = (h, w) if rotate % 180 else (w, h)
		steps = [("copy", {"rect": [x, y, w, h], "to": [x, y], "rotate": rotate, **({"flip": flip} if flip else {})})]
		if size[0] < w:
			steps.append(("cell", {"rect": [x + size[0], y, w - size[0], h], "use": False}))
		if size[1] < h:
			steps.append(("cell", {"rect": [x, y + size[1], w, h - size[1]], "use": False}))
		if session.edit(*steps):
			session.select([x, y, *size])

	def rotate(self):
		"""T。貼り付けるもの、次に置く床、天井、階段、または選んだものの向きを、右へ 90 度回す。"""
		session = self.session
		if self.paste:
			self.paste["rotate"] = (self.paste["rotate"] + 90) % 360
			self._frame_to(*self.paste["at"])
		elif session.tool in ("floor", "ceiling", "stairs"):
			session.turn = (session.turn + 1) % 4
			session.toolChanged.emit()
		else:
			self.turn_chosen()
		self.update()

	def turn_chosen(self, steps=1):
		"""選んだ範囲、床、天井、階段、置物を、右へ 90 度ずつ回す。"""
		session = self.session
		if session.rect is None:
			return
		(x, y, w, h), kind = session.rect, session.part()
		if [w, h] != [1, 1]:
			if session.tool == "select":
				self.transform(90)
		elif kind == "stairs":
			session.edit(("stairs turn", {"at": [x, y], "steps": steps, "noWalls": True}))
		elif kind == "prop":
			angle = (session.props_at(x, y)[session.prop]["rotation"] + 90 * steps) % 360
			session.edit(("prop set", {"at": [x, y], "index": session.prop, "rotation": angle}))
		elif kind and session.place in ("floor", "ceiling"):
			session.put_surface(session.place, [x, y, 1, 1], {"turn": (session.floor.grid[session.place + "Turn"][y][x] + steps) % 4})

	def turn_seen(self):
		"""プレビューの T。パーツを選んでいれば、道具によらずそれを回す。"""
		if self.session.part() and not self.paste:
			self.turn_chosen()
		else:
			self.rotate()

	def keyReleaseEvent(self, event):
		# マウスを止めたまま Ctrl を離しても、移動に戻す
		if event.key() == Qt.Key.Key_Control and self.twin:
			self._double(False)
		else:
			super().keyReleaseEvent(event)

	def keyPressEvent(self, event):
		key = event.key()
		if self.session.floor is None:
			return
		if key == Qt.Key.Key_Control and self.drag is not None:
			self._double(True)
		elif key == Qt.Key.Key_Escape:
			# 途中の操作があれば、それだけをやめる
			if self.start is not None or self.tug is not None:
				self.cancel()
			elif self.paste:
				self.uncopy()
			else:
				self.session.deselect()
		elif key == Qt.Key.Key_T and not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
			self.rotate()
		elif self.paste and key in (Qt.Key.Key_F, Qt.Key.Key_G):
			flip = "x" if key == Qt.Key.Key_F else "y"
			self.paste["flip"] = None if self.paste["flip"] == flip else flip
			self.update()
		elif key == Qt.Key.Key_Delete:
			# 子を消すと親が選ばれるため、押し続けても、続けては消さない
			if not event.isAutoRepeat():
				self.remove()
		elif self.fallback:
			self.fallback.keyPressEvent(event)
		else:
			super().keyPressEvent(event)

	def remove(self):
		"""選んだパーツを、付いている置物と一緒に消す。床は穴に、天井は吹き抜けになる。"""
		session, kind = self.session, self.session.part()
		if self.start is not None or kind is None:
			return
		x, y = session.rect[:2]
		place = session.place
		if kind == "stairs":
			session.edit(("stairs remove", {"at": [x, y]}))
		elif kind == "prop":
			session.remove_prop(x, y, session.prop)
		elif place in model.WALLS:
			session.put_wall([(x, y, place)], 0)
		elif place in model.PILLARS:
			session.put_pillar(x, y, place, 0)
		else:
			session.put_surface(place, [x, y, 1, 1], {"slot": 0})


class MapFrame(QWidget):
	"""地図とスクロールバー。バーは常に出し、表示範囲の大きさが変わり続けないようにする。"""

	def __init__(self, board):
		super().__init__()
		self.board = board
		self.across, self.down = QScrollBar(Qt.Orientation.Horizontal), QScrollBar(Qt.Orientation.Vertical)
		box = QGridLayout(self)
		box.setContentsMargins(0, 0, 0, 0)
		box.setSpacing(0)
		box.addWidget(board, 0, 0)
		box.addWidget(self.down, 0, 1)
		box.addWidget(self.across, 1, 0)
		self.across.valueChanged.connect(lambda v: self._scroll(x=v))
		self.down.valueChanged.connect(lambda v: self._scroll(y=v))
		board.viewed.connect(self.load)
		self.load()

	def _scroll(self, **values):
		self.board.whole = False
		self.board.scroll_to(**values)

	def load(self):
		"""地図の表示範囲をバーに写す。"""
		board = self.board
		for bar, room, at, page in zip((self.across, self.down), board.room(), board.offset(), (board.width(), board.height())):
			bar.blockSignals(True)
			bar.setRange(0, math.ceil(room))
			bar.setPageStep(page)
			bar.setSingleStep(max(1, round(board.scale)))
			bar.setValue(round(at) if room else 0)
			bar.setEnabled(room > 0)
			bar.blockSignals(False)
