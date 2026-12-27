"""メイン画面。"""

import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence
from PySide6.QtWidgets import QApplication, QCheckBox, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton, QSlider, QSplitter, QTabBar, QTabWidget, QToolBar, QVBoxLayout, QWidget

from ..errors import ToolError
from ..files import project as projects
from ..floor import environment, operations
from ..layout.stage import FAR, NEAR
from . import placement, start, theme, tips
from .dialogs import FACES, ControlDialog, IssueDialog, OperationDialog, PreviewDialog, FloorDialog, SettingDialog, ask_folder
from .fields import Choice
from .help import AboutDialog
from .map import MODES, NORMAL, RULER, MapFrame, MapView
from .panels import TIMES, FloorList, FloorPanel, HistoryPanel, Icons, SelectionPanel, SlotList, quiet, scroll
from .preview import PreviewView
from .placement import LEFT, MIDDLE, RIGHT
from .session import BACKUPS, SPACES
from .setting import AboutPanel, EffectPanel, SetPanel
from .stage import Flow, Stage
from .tips import Tips

STALE = 600
MANUALS = Path(__file__).resolve().parents[2]
LAYOUTS = (
	("both", "プレビューと地図", "左にプレビュー、右に地図。境目はドラッグで動かせる"), ("preview", "プレビュー", "プレビューだけを表示する"), ("map", "地図", "地図だけを表示する"),
	("float", "地図(+プレビュー)", "地図の上に、小さなプレビューを重ねる。マウスを近づけると、対角へよける"),
)
# 並べたときに縮められる最小の幅。地図は、100% で約 10 グリッドが見える幅とする
MAP_LEAST, PREVIEW_LEAST = 360, 320
DISPLAYS = "whole", "aspect"		# プレビューの全体表示と、アスペクト比維持
TOOLS = (
	("space", "空間", "部屋や通路になる空間を作る、消す、選ぶ。地図の左下のボタンで切り替える"),
	("wall", "壁", "最も近い境界に、壁、扉、アーチを置く。すでにあれば置き換え、0 番で消す。一覧からプレビューの壁へドラッグすると差し替える"),
	("floor", "床", "床を置く。すでにあれば置き換え、0 番で穴にする。T で向きを変える。一覧からプレビューの床へドラッグすると差し替える"),
	("ceiling", "天井", "天井を置く。すでにあれば置き換え、0 番で吹き抜けにする。T で向きを変える。一覧からプレビューの天井へドラッグすると差し替える"),
	("pillar", "柱", "最も近い角に柱を置く。すでにあれば置き換え、0 番で消す。一覧からプレビューの柱へドラッグすると差し替える"),
	("stairs", "階段", "階段を置き、床か天井を空ける。周りの壁は置かない。すでにあれば置き換え、「なし」で消す。T で進む向きを変える。一覧からプレビューの階段へドラッグすると差し替える"),
	("prop", "置物", "クリックした位置に置物を置く。すでにある置物の円をクリックすると選び、ドラッグで動かす。Ctrl を押しながらドラッグすると複製する。ドラッグ中のホイールで回す"),
	("zone", "環境", "クリックかドラッグで、光やフォグなどの環境を塗る。0 番は、フロアの基本の環境"),
)


class MainWindow(QMainWindow):
	def __init__(self, session):
		super().__init__()
		self.session = session
		self.board, self.preview = MapView(session), PreviewView(session)
		# 歩くキーは、どの並べ方でも、地図を操作したまま使える
		self.board.fallback = self.preview
		self.preview.rotate, self.preview.spin, self.preview.remove = self.board.turn_seen, self.board.turn_chosen, self.board.remove
		self.preview.picked.connect(self.board.reveal)
		self.preview.dragged.connect(self.board.show_moving)
		self.board.aimed.connect(self.preview.aim)
		self.icons = Icons(session)
		self.floors, self.slots = FloorList(session), SlotList(session, self.icons)
		self.selection, self.settings, self.history = SelectionPanel(session, self.board, self.icons), FloorPanel(session), HistoryPanel(session)
		self.left, self.right = self.slots, scroll(self.selection)
		self.choosing = FloorDialog(self, self.floors)
		# フロアが持つ情報は「フロア設定」に、全フロアに関わるものは「プロジェクト設定」に置く
		self.about, self.sets, self.effects = AboutPanel(session), SetPanel(session), EffectPanel(session)
		self.tabs = QTabWidget()
		for page, text in ((self.about, "基本"), (self.sets, "パーツセット"), (self.effects, "エフェクト"), (self.history, "履歴")):
			self.tabs.addTab(page, text)
		self.setting, self.floor_setting = SettingDialog(self, "プロジェクト設定", self.tabs), SettingDialog(self, "フロア設定", scroll(self.settings))
		self.split = QSplitter()
		for w in (self.left, self._middle(), self.right):
			self.split.addWidget(w)
		self.split.setStretchFactor(1, 1)
		self.split.setCollapsible(1, False)
		self.split.setSizes([LEFT, MIDDLE, RIGHT])
		self.squeezed = 0, 0		# 縮んだ後と、縮む前の、プレビューの幅
		self.sides = LEFT, RIGHT		# 左と右の領域の幅。隠している間も覚えておく
		center = QWidget()
		box = QVBoxLayout(center)
		box.setContentsMargins(0, 0, 0, 0)
		box.setSpacing(0)
		box.addWidget(self._work_bar())
		box.addWidget(self._move_bar())
		box.addWidget(self.split, 1)
		self.setCentralWidget(center)
		self._tools()
		self._menus()
		self._status()
		self._describe_parts()
		self.show_layout("both")
		self.show_display("whole")
		self.dialog = self.controls = self.handing = None
		self.second = QTimer(self, interval=1000, timeout=self._elapsed)
		session.floorOpened.connect(self._title)
		session.floorOpened.connect(self._show_side)
		session.selectionChanged.connect(self._show_side)
		self.board.freed.connect(self._show_side)
		session.projectChanged.connect(self._title)
		session.projectChanged.connect(self._name_choice)
		self.about.described.connect(self._title)
		session.projectChanged.connect(lambda: self.show_display(self.display))
		session.workChanged.connect(self._lock)
		session.asked.connect(self._asked)
		session.saved.connect(self._title)
		session.movesChanged.connect(self._moves)
		session.toolChanged.connect(self._tool)
		session.checked.connect(self._checked)
		session.failed.connect(self._failed)
		session.notice.connect(self._tell)
		for signal in (session.selectionChanged, session.moved, session.floorOpened):
			signal.connect(self._describe)
		self._title()
		self._lock()
		self._moves()
		self._tool()
		self._checked()
		self._describe()

	#-----------------------------------------------------------
	# 組み立て

	def _describe_parts(self):
		"""部品の説明（TIPS）を付ける。左右の領域の中は、それぞれの領域で付ける。"""
		tips.describe(self, tips.WINDOW)
		for w, text in ((self.zoom, tips.ZOOM), (self.closeness, tips.CLOSENESS), (self.whole, tips.WHOLE), (self.clock, tips.CLOCK), (self.distance, tips.DISTANCE), (self.anchor, tips.ANCHOR), (self.frame, tips.FRAME), (self.count, tips.ISSUES), (self.tips_box, tips.SWITCH)):
			tips.put(w, text)
		for action in self.tools.values():
			tips.watch(self.toolbar.widgetForAction(action))
		tips.describe_tabs(self.layouts, [f"{tip}（Ctrl+{i + 1}）" for i, (_, _, tip) in enumerate(LAYOUTS)])
		tips.describe_tabs(self.tabs.tabBar(), tips.PAGES)
		for split, text in ((self.split, tips.BORDER), (self.pair, tips.BORDER)):
			for i in range(1, split.count()):
				tips.put(split.handle(i), text)
		for panel in (self.floors, self.slots, self.selection, self.settings, self.history):
			panel.describe()
		bar = self.menuBar()
		for action in bar.actions():
			action.setToolTip(tips.MENUS[action.text()])
			tips.describe_menu(action.menu(), tips.MENUS)
		bar.hovered.connect(lambda action: Tips.shared().hover_bar(bar, action))
		tips.watch(bar)

	def set_theme(self, name):
		theme.apply(name)
		self.theme_actions[name].setChecked(True)
		self.board.redraw()
		self.keep_theme(name)

	def keep_theme(self, name):
		"""次の起動でも同じ配色にする。入口で差し替える。"""

	def set_backup(self, minutes):
		"""バックアップの間隔（分）を変える。0 なら、残さず、開いた直後にも尋ねない。"""
		self.session.guard(minutes)
		self.backup_actions[self.session.minutes].setChecked(True)
		self.keep_backup(self.session.minutes)

	def keep_backup(self, minutes):
		"""次の起動でも同じ間隔にする。入口で差し替える。"""

	def set_follow(self, on):
		self.session.follow = on
		self.follow_box.setChecked(on)
		self.keep_follow(on)

	def keep_follow(self, on):
		"""次の起動でも同じ設定にする。入口で差し替える。"""

	def select_all(self):
		if self.session.floor:
			self.board.uncopy() if self.board.paste else None
			self.session.choose("select")
			self.session.select([0, 0, self.session.floor.width, self.session.floor.height])

	def set_tips(self, on):
		"""メニューとチェックボックスのどちらから切り替えても、両方を揃える。"""
		Tips.set_enabled(on)
		self.tips_action.setChecked(on)
		self.tips_box.setChecked(on)
		self.keep_tips(on)

	def keep_tips(self, on):
		"""次の起動でも同じ設定にする。入口で差し替える。"""

	def _middle(self):
		"""地図とプレビュー。上のタブで、並べ方を切り替える。"""
		self.map_side, self.preview_side = self._map_side(), self._preview_side()
		# 地図の上の段の高さを、プレビューの 1 段目と 2 段目に揃える
		for label, parts in ((self.zoom, (self.whole, self.adjust, self.clock)), (self.chosen, (self.auto, self.distance.parentWidget()))):
			label.setMinimumHeight(max(w.sizeHint().height() for w in parts))
		self.stage = Stage(self.preview, self.preview_side, self.board, RULER)
		self.layout_name = self.display = None
		self.halves = [600, 500]		# 両方を並べたときの、地図とプレビューの幅。左右の領域を出しているときのもの
		self.map_side.setMinimumWidth(MAP_LEAST)
		self.preview_side.setMinimumWidth(PREVIEW_LEAST)
		self.pair = QSplitter()
		for i, w in enumerate((self.preview_side, self.map_side)):
			self.pair.addWidget(w)
			self.pair.setStretchFactor(i, 1)
			self.pair.setCollapsible(i, False)
		self.layouts = QTabBar(drawBase=False, focusPolicy=Qt.FocusPolicy.NoFocus)
		for _, text, _ in LAYOUTS:
			self.layouts.addTab(text)
		self.layouts.currentChanged.connect(lambda i: self.show_layout(LAYOUTS[i][0]))
		page = QWidget()
		box = QVBoxLayout(page)
		box.setContentsMargins(0, 0, 0, 0)
		box.setSpacing(0)
		line = QHBoxLayout()
		line.setSpacing(4)
		line.addWidget(self.layouts, 1)
		self.choose_button = QPushButton("フロア選択", clicked=lambda _: self.choose_floor(), focusPolicy=Qt.FocusPolicy.NoFocus)
		line.addWidget(self.choose_button)
		for text, dialog in (("フロア設定", self.floor_setting), ("プロジェクト設定", self.setting)):
			line.addWidget(QPushButton(text, clicked=lambda _, d=dialog: self.open_dialog(d), focusPolicy=Qt.FocusPolicy.NoFocus))
		box.addLayout(line)
		box.addWidget(self.pair, 1)
		return page

	def show_layout(self, name):
		"""地図とプレビューの並べ方を変える。"""
		if name == self.layout_name:
			return
		self._keep_halves()
		self.layout_name = name
		with quiet(self.layouts):
			self.layouts.setCurrentIndex([n for n, *_ in LAYOUTS].index(name))
		self.map_side.setVisible(name != "preview")
		self.preview_side.setVisible(name in ("both", "preview"))
		self.frame.setVisible(name != "map")
		if name == "float":
			self.stage.float()
		else:
			self.stage.dock()
		if name == "both":
			self._halve()
		(self.preview if name == "preview" else self.board).setFocus()

	def _keep_halves(self):
		sizes = self.pair.sizes()
		if self.layout_name == "both" and self.isVisible() and all(sizes):
			self.halves = [max(1, sizes[1] - self._extra()), sizes[0]]

	def _halve(self):
		self.pair.setSizes([self.halves[1], self.halves[0] + self._extra()])

	def _extra(self):
		"""左右の領域を隠して、広がった幅。"""
		return sum(width + self.split.handleWidth() for w, width in zip((self.left, self.right), self.sides) if w.isHidden())

	def show_display(self, name):
		"""プレビューの表示。全体に広げるか、プロジェクトの縦横比を保つか。"""
		self.display = name
		self.stage.keep(self.session.project.preview["size"] if name == "aspect" else None)
		with quiet(self.whole):
			self.whole.setChecked(name == "whole")
		self.whole_action.setChecked(name == "whole")

	def _show_whole(self, on):
		self.show_display("whole" if on else "aspect")

	def look(self):
		"""次の起動で戻す、表示の選択。"""
		self._keep_halves()
		return {"layout": self.layout_name, "display": self.display, "halves": self.halves}

	def restore(self, look):
		"""知らない値は、今のままにする。"""
		halves = look.get("halves")
		if isinstance(halves, list) and len(halves) == 2 and all(type(n) is int and 0 < n < 100000 for n in halves):
			self.halves = halves
			self._halve()
		if look.get("layout") in [n for n, *_ in LAYOUTS]:
			self.show_layout(look["layout"])
		if look.get("display") in DISPLAYS:
			self.show_display(look["display"])

	def set_preview(self):
		PreviewDialog(self, self.session).exec()

	def _map_side(self):
		page = QWidget()
		box = QVBoxLayout(page)
		box.setContentsMargins(0, 0, 0, 0)
		box.setSpacing(0)
		bar = QWidget()
		line = Flow(bar)
		line.setContentsMargins(8, 4, 8, 4)
		# 選ぶたびに折り返して地図が動かないよう、最も長い文字の幅を空けておく。折り返しは、地図の幅だけで決まる
		self.chosen = QLabel("選択範囲( 000, 000 ) - ( 000, 000 ) [ 000, 000 ]")
		self.chosen.setMinimumWidth(self.chosen.sizeHint().width())
		self.chosen.clear()
		self.board.chosen.connect(self.chosen.setText)
		self.guide = QLabel("", wordWrap=True, visible=False)
		self.guide.setContentsMargins(8, 0, 8, 4)
		theme.paint(self.guide, "color: {notice};")
		self.guide.setText("黄色い枠をドラッグして動かし、「貼り付け」で置く　T 回転　F 東西反転　G 北南反転　右クリック 範囲選択に戻る")
		self.board.pasting.connect(self.guide.setVisible)
		self.zoom = QLabel("倍率 1600%")
		self.zoom.setMinimumWidth(self.zoom.sizeHint().width())
		self.board.viewed.connect(self._zoom)
		self._zoom()
		for w in (QLabel("地図"), self.zoom, QPushButton("全体表示", clicked=self.board.fit), self.chosen):
			line.addWidget(w)
		box.addWidget(bar)
		box.addWidget(self.guide)
		box.addWidget(MapFrame(self.board), 1)
		return page

	def _preview_side(self):
		page = QWidget()
		box = QVBoxLayout(page)
		box.setContentsMargins(0, 0, 0, 0)
		box.setSpacing(0)
		bar = QWidget()
		line = Flow(bar)
		line.setContentsMargins(8, 4, 8, 4)
		self.whole = QCheckBox("全体表示")
		self.whole.toggled.connect(self._show_whole)
		self.adjust = QPushButton("設定…", clicked=self.set_preview)
		self.auto = QCheckBox("表示距離をフォグに合わせる")
		self.distance, self.meters = QSlider(Qt.Orientation.Horizontal, minimum=int(NEAR), maximum=int(FAR)), QLabel("")
		self.meters.setMinimumWidth(40)
		self.distance.setMinimumWidth(110)
		self.auto.toggled.connect(lambda on: self._distance(None if on else self.distance.value()))
		self.distance.valueChanged.connect(self._distance)
		instant = QCheckBox("瞬時に動く")
		instant.toggled.connect(lambda v: setattr(self.preview, "instant", v))
		effects = QCheckBox("エフェクトの枠", checked=True)
		effects.toggled.connect(self.preview.show_effects)
		self.clock = Choice()
		for k, v in TIMES.items():
			self.clock.addItem(v, k)
		self.clock.activated.connect(lambda _: self.session.set_clock(self.clock.currentData()))
		self.session.clockChanged.connect(self._show_clock)
		self._show_clock()
		reach = QWidget()
		row = QHBoxLayout(reach)
		row.setContentsMargins(0, 0, 0, 0)
		row.addWidget(self.distance)
		row.addWidget(self.meters)
		self.closeness = QLabel("倍率 1000%")
		# 桁が増えても、右の部品を動かさない
		self.closeness.setMinimumWidth(self.closeness.sizeHint().width())
		self.preview.zoomed.connect(self._closeness)
		self._closeness()
		for w in (QLabel("プレビュー"), self.closeness, self.whole, self.adjust, self.clock, self.auto, reach, effects, instant):
			line.addWidget(w)
		box.addWidget(bar)
		foot = QWidget()
		line = Flow(foot)
		line.setContentsMargins(8, 4, 8, 4)
		self.through, self.halt = QCheckBox("壁抜け"), QCheckBox("アニメーション停止")
		self.through.toggled.connect(self.preview.set_ghost)
		self.halt.toggled.connect(self.preview.set_paused)
		for w in (self.through, self.halt, QPushButton("プレビューの操作方法", clicked=self.show_controls)):
			# 押した後も、歩くキーが効くようにする
			w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
			line.addWidget(w)
		box.addWidget(foot)
		self.preview.distanceChanged.connect(self._show_distance)
		self._show_distance()
		return page

	def _zoom(self):
		self.zoom.setText(f"倍率 {round(self.board.scale / NORMAL * 100)}%")

	def _closeness(self):
		self.closeness.setText(f"後退 {self.preview.back:.1f} m" if self.preview.back else f"倍率 {round(self.preview.zoom * 100)}%")

	def _show_clock(self):
		with quiet(self.clock):
			self.clock.setCurrentIndex(self.clock.findData(self.session.clock))

	def _distance(self, value):
		self.preview.set_distance(None if value is None else float(value))
		self._show_distance()

	def _show_distance(self):
		wanted, scene = self.session.distance, self.preview.scene
		value = wanted if wanted is not None else scene.stage.distance if scene else NEAR
		with quiet(self.auto, self.distance):
			self.auto.setChecked(wanted is None)
			self.distance.setValue(round(value))
		self.distance.setEnabled(wanted is not None)
		self.meters.setText(f"{round(value)} m" if wanted is not None or scene else "")

	def _bar(self, color):
		bar = QWidget()
		bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
		bar.setStyleSheet(f"background: {color}; color: white;")
		line = QHBoxLayout(bar)
		line.setContentsMargins(12, 6, 12, 6)
		text = QLabel("", wordWrap=True)
		text.setStyleSheet("font-size: 14px;")
		line.addWidget(text, 1)
		return bar, line, text

	def _work_bar(self):
		"""AI の作業中の表示。"""
		self.work_bar, line, self.work_text = self._bar("#8A4B12")
		self.release = QPushButton("強制解除", clicked=self._ask_release)
		line.addWidget(self.release)
		return self.work_bar

	def _move_bar(self):
		"""壁の変更で、置物の位置が合わなくなったときの案内。"""
		self.move_bar, line, self.move_text = self._bar("#2C4C70")
		line.addWidget(QPushButton("位置を合わせる", clicked=self.session.fit))
		line.addWidget(QPushButton("そのままにする", clicked=lambda: self.session._set_moves(None)))
		return self.move_bar

	def _tools(self):
		self.toolbar = QToolBar("道具", movable=False)
		self.addToolBar(Qt.ToolBarArea.BottomToolBarArea, self.toolbar)
		self.tools, group = {}, QActionGroup(self)
		for name, text, tip in TOOLS:
			action = QAction(text, self, checkable=True, toolTip=tip)
			action.triggered.connect(lambda _=False, name=name: self._pick_tool(name))
			group.addAction(action)
			self.toolbar.addAction(action)
			self.tools[name] = action
		self.toolbar.addSeparator()
		self.one = QCheckBox("片側だけ")
		self.one.toggled.connect(self._one)
		self.toolbar.addWidget(self.one)
		self.follow_box = QCheckBox("プレイヤーを追従", checked=self.session.follow)
		self.follow_box.toggled.connect(self.set_follow)
		self.follow_action = self.toolbar.addWidget(self.follow_box)
		self.anchor = Choice()
		for text, value in (("パーツの置き方", "usual"), ("床に置く", "floor"), ("天井から下げる", "ceiling"), ("近い壁に付ける", "wall")):
			self.anchor.addItem(text, value)
		self.anchor.activated.connect(lambda _: setattr(self.session, "anchor", self.anchor.currentData()))
		self.anchor_action = self.toolbar.addWidget(self.anchor)
		self.tip = QLabel("")
		theme.paint(self.tip, "color: {weak}; padding-left: 12px;")
		self.toolbar.addWidget(self.tip)

	def _pick_tool(self, name):
		"""道具を選ぶ。「空間」では、「作成」「削除」「選択」のうち、最後に選んだものにする。"""
		if name != "space":
			self.session.choose(name)
		elif self.session.tool not in SPACES:
			self.session.choose(self.session.space)

	def _one(self, on):
		self.session.one_side = on
		self.board.update()
		# 隣のグリッドの側だけにある壁を、選んだパーツとして扱うかが変わる
		self.preview._show_modes()

	def _menus(self):
		def add(menu, text, run, key=None, edits=True):
			action = menu.addAction(text, run)
			if key:
				action.setShortcut(QKeySequence(key))
			if edits:
				self.edits.append(action)
			return action
		self.edits = []
		menu = self.menuBar().addMenu("ファイル")
		add(menu, "プロジェクトを開く…", self.open_project, edits=False)
		menu.addSeparator()
		self.keep = add(menu, "プロジェクトを保存", self.save, "Ctrl+S")
		shared = [self.keep]
		menu.addSeparator()
		sub, group = menu.addMenu("バックアップ間隔"), QActionGroup(self)
		self.backup_actions = {}
		for minutes in BACKUPS:
			action = self.backup_actions[minutes] = add(sub, f"{minutes} 分" if minutes else "無し", lambda minutes=minutes: self.set_backup(minutes), edits=False)
			action.setCheckable(True)
			action.setChecked(minutes == self.session.minutes)
			group.addAction(action)
		menu.addSeparator()
		add(menu, "ゲーム用に書き出す…", self.deploy, edits=False)
		menu.addSeparator()
		add(menu, "閉じる", self.close, edits=False)
		menu = self.menuBar().addMenu("編集")
		shared += [add(menu, "元に戻す", self.session.undo, "Ctrl+Z"), add(menu, "やり直す", self.session.redo, "Ctrl+Y")]
		# 「フロア設定」「プロジェクト設定」「フロア選択」を操作している間も、同じキーが効くようにする
		for box in (self.floor_setting, self.setting, self.choosing):
			box.addActions(shared)
		menu.addSeparator()
		add(menu, "コピー", self.board.copy, "Ctrl+C", False)
		add(menu, "貼り付け", self.board.begin_paste, "Ctrl+V")
		menu.addSeparator()
		add(menu, "すべてのグリッドを選ぶ", self.select_all, "Ctrl+A", False)
		menu = self.menuBar().addMenu("表示")
		self.choose_action = add(menu, "フロア選択…", self.choose_floor, edits=False)
		menu.addSeparator()
		for i, (name, text, tip) in enumerate(LAYOUTS):
			add(menu, text, lambda name=name: self.show_layout(name), f"Ctrl+{i + 1}", False).setToolTip(tip)
		menu.addSeparator()
		self.whole_action = add(menu, "プレビューの全体表示", lambda: self._show_whole(self.whole_action.isChecked()), edits=False)
		self.whole_action.setCheckable(True)
		add(menu, "プレビューの設定…", self.set_preview)
		menu.addSeparator()
		add(menu, "地図の全体を表示", self.board.fit, edits=False)
		menu.addSeparator()
		self.theme_actions, group = {}, QActionGroup(self)
		for name, text in (("light", "ライトモード"), ("dark", "ダークモード")):
			action = self.theme_actions[name] = add(menu, text, lambda name=name: self.set_theme(name), edits=False)
			action.setCheckable(True)
			action.setChecked(name == theme.current())
			group.addAction(action)
		menu.addSeparator()
		self.tips_action = add(menu, "TIPS を表示", lambda: self.set_tips(self.tips_action.isChecked()), edits=False)
		self.tips_action.setCheckable(True)
		self.tips_action.setChecked(Tips.enabled)
		menu = self.menuBar().addMenu("操作")
		for name, operation in operations.OPERATIONS.items():
			action = add(menu, operation.text.partition("。")[0] + "…", lambda name=name: self.operate(name))
			action.setToolTip(f"{operation.text}\nコマンド: {name}")
			action.setData(name)
		menu = self.menuBar().addMenu("ヘルプ")
		add(menu, "このソフトウェアについて", lambda: AboutDialog(self).exec(), edits=False)
		menu.addSeparator()
		add(menu, "マニュアル", lambda: self._page("Manual"), "F1", False)
		add(menu, "リリースノート", lambda: self._page("ReleaseNote"), edits=False)
		menu.addSeparator()
		add(menu, "プレビューの操作方法…", self.show_controls, edits=False)

	def _page(self, folder):
		"""説明書を、既定のブラウザで開く。"""
		page = MANUALS / folder / "index.html"
		if not (page.is_file() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(page)))):
			self._tell(f"開けません: {page}", True)

	def _status(self):
		self.info, self.news = QLabel(""), QLabel("")
		self.count = QPushButton("", flat=True, clicked=self.show_issues)
		self.statusBar().addWidget(self.info)
		self.statusBar().addWidget(self.news, 1)
		self.frame = QLabel("", alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
		# 桁数が変わっても、隣の表示を動かさない
		self.frame.setMinimumWidth(self.frame.fontMetrics().horizontalAdvance("描画 000.0 ms"))
		self.preview.measured.connect(lambda ms: self.frame.setText(f"描画 {ms:.1f} ms"))
		self.statusBar().addPermanentWidget(self.frame)
		self.statusBar().addPermanentWidget(self.count)
		# 押した後も、キーを地図やプレビューで使えるようにする
		self.tips_box = QCheckBox("TIPS", checked=Tips.enabled, focusPolicy=Qt.FocusPolicy.NoFocus)
		self.tips_box.clicked.connect(self.set_tips)
		self.statusBar().addPermanentWidget(self.tips_box)
		self.calm = QTimer(self, singleShot=True, interval=12000, timeout=self.news.clear)

	#-----------------------------------------------------------
	# 表示

	def _title(self):
		floor = self.session.floor
		dirty = self.session.dirty
		try:
			name = self.session.project.name
		except ToolError:
			name = self.session.root.name		# 管理ファイルが壊れていても、編集は続けられる
		self.setWindowTitle(" - ".join([*([floor.id] if floor else []), name + ("（未保存の変更あり）" if dirty else ""), "DungeonFloorMaster"]))
		self.floor_setting.setWindowTitle(" - ".join([*([floor.id] if floor else []), "フロア設定"]))
		self.keep.setEnabled(dirty and not self.session.locked)
		self.about.load()

	def _describe(self):
		session = self.session
		if session.floor is None:
			self.info.setText("")
			return
		x, y = session.walker.at
		zone = environment.about(session.floor, session.project.parts, session.floor.environments[session.floor.grid["zone"][y][x]])["name"]
		self.info.setText(f"現在地 {x},{y}　{FACES[session.walker.facing]}向き　環境 {zone}")

	def _tell(self, text, bad=False):
		theme.paint(self.news, "color: {bad};" if bad else "color: {notice};")
		self.news.setText(text)
		self.calm.start()

	def _failed(self, text):
		self._tell(f"エラー: {text}", True)
		error = self.session.error
		# 置けなかったことを見落とさないよう、ダイアログでも知らせる。入力の画面が開いていれば、そちらに表示される
		if error and error.code == "props_full" and error.message == text and QApplication.activeModalWidget() is None:
			QTimer.singleShot(0, lambda: self.warn("置物の追加", text))

	def warn(self, title, text):
		QMessageBox.warning(self, title, text)

	def _tool(self):
		tool = self.session.tool
		self.tools["space" if tool in SPACES else tool].setChecked(True)
		self.anchor_action.setVisible(tool == "prop")
		self.follow_action.setVisible(tool not in ("unused", "select"))
		self.tip.setText(MODES[tool][1] if tool in MODES else self.tools[tool].toolTip())
		self._show_side()

	def _show_side(self):
		"""左の領域を、使わない道具では隠す。右の領域は、道具によらず、パーツを選んでいる間だけ出す。"""
		if self.board.start is not None:
			# 地図のドラッグの途中で動かすと、位置がずれる。離した後に、もう 1 度呼ばれる
			return
		left, right = self.session.tool not in SPACES, self.session.detailed()
		if (left, right) == (not self.left.isHidden(), not self.right.isHidden()):
			return
		if not self.isVisible():
			# 表示するまで、実際の幅は決まらない
			self.left.setVisible(left)
			self.right.setVisible(right)
			self.set_widths([self.sides[0], MIDDLE, self.sides[1]])
			self._halve()
			return
		board, whole, spot = self.board, self.board.whole, self.board.mapTo(self, QPoint(0, 0))
		widths, pair, place = self.widths(), self.pair.sizes(), (board.size(), board.scale, QPointF(board.origin))
		self.sides = widths[0], widths[2]
		self.left.setVisible(left)
		self.right.setVisible(right)
		self.split.refresh()		# 境目の数を、先に合わせる
		self.set_widths(widths)
		if self.layout_name == "both" and all(pair):
			# 広がった分は、地図だけに使う
			keep = self.squeezed[1] if pair[0] == self.squeezed[0] else pair[0]
			self.pair.setSizes([keep, sum(self.pair.sizes()) - keep])
			# 狭くてプレビューも縮んだときは、次に広がったときに戻す
			self.squeezed = self.pair.sizes()[0], keep
		if not whole:
			# 地図の中身を、画面の同じ位置に残す。幅が変わると、上の段が折り返して、縦にも動く
			moved, (x, y) = board.mapTo(self, QPoint(0, 0)) - spot, board.offset()
			board.scroll_to(x + moved.x(), y + moved.y())
		board.slid = place != (board.size(), board.scale, board.origin)

	def widths(self):
		"""左右の領域を出しているときの、区切りの位置。"""
		sizes = self.split.sizes()
		return [self.sides[0] if self.left.isHidden() else sizes[0], max(0, sizes[1] - self._extra()), self.sides[1] if self.right.isHidden() else sizes[2]]

	def set_widths(self, widths):
		self.sides = widths[0], widths[2]
		self.split.setSizes([widths[0], widths[1] + self._extra(), widths[2]])

	def _checked(self):
		count = {k: sum(i["level"] == k for i in self.session.issues) for k in ("error", "warning", "info")}
		self.count.setText(f"検査: エラー {count['error']}　警告 {count['warning']}　情報 {count['info']}")
		theme.paint(self.count, "color: {bad};" if count["error"] else "color: {notice};" if count["warning"] else "color: {good};")

	def show_issues(self):
		if self.dialog is None:
			self.dialog = IssueDialog(self, self.session, self._go)
		self.dialog.show()
		self.dialog.raise_()

	def choose_floor(self):
		"""フロアの一覧を開く。フロアがなければ、代わりに作成の画面を開く。"""
		if self.session.project.settings["floors"]:
			self.open_dialog(self.choosing)
		elif not self.session.locked:
			self.floors.create()

	def _name_choice(self):
		"""フロアがない間は、ボタンとメニューを「フロア作成」にする。"""
		empty = not self.session.project.settings["floors"]
		text = "フロア作成" if empty else "フロア選択"
		self.choose_button.setText(text)
		self.choose_action.setText(text + "…")
		tips.put(self.choose_button, tips.WINDOW[text])
		self.choose_action.setToolTip(tips.WINDOW["フロア作成"][0] if empty else tips.WINDOW[text])
		for w in (self.choose_button, self.choose_action):
			w.setEnabled(not empty or not self.session.locked)

	def open_dialog(self, dialog):
		"""フロア選択、フロア設定、プロジェクト設定のどれか。出したまま、地図とプレビューを操作できる。"""
		dialog.show()
		dialog.raise_()
		dialog.activateWindow()

	def show_controls(self):
		"""プレビューの操作方法。出したまま操作できる。"""
		if self.controls is None:
			self.controls = ControlDialog(self)
		self.controls.show()
		self.controls.raise_()

	def _go(self, issue):
		"""検査の項目の場所へ移る。"""
		if not issue or "at" not in issue:
			return
		x, y, floor = *issue["at"], self.session.floor
		if issue["code"] == "pillar_missing":
			x, y = min(x, floor.width - 1), min(y, floor.height - 1)
		if floor.inside(x, y):
			if not issue.get("place"):
				self.session.choose("select")
			self.session.select([x, y, 1, 1], issue.get("place"))
			self.board.reveal(x, y)

	def _moves(self):
		moves = self.session.moves
		self.move_bar.setVisible(bool(moves))
		if moves:
			self.move_text.setText(f"壁の表面の深さが変わり、壁に付いた置物 {len(moves)} 個の位置が合わなくなりました")

	#-----------------------------------------------------------
	# AI の作業中

	def _lock(self):
		"""編集だけを止める。表示の切り替えと移動はできる。"""
		locked = Tips.busy = self.session.locked
		if self.handing and self.session.work["state"] != "requested":
			# AI が待つのをやめた
			self.handing.done(0)
		self.work_bar.setVisible(locked)
		self._show_side()
		if locked:
			self.board.cancel()
			# 選んであるものは、AI への指示で使うため残す
			self.session.choose("select", keep=True)
			self.second.start()
			self._elapsed()
		else:
			self.second.stop()
		for action in (*(a for n, a in self.tools.items() if n != "space"), *self.edits):
			action.setEnabled(not locked)
		self._title()
		self.floors.add.setEnabled(not locked)
		self.floors.list.fixed = locked
		self.floors.gone.setEnabled(not locked and self.session.floor is not None)
		self._name_choice()
		self.adjust.setEnabled(not locked)
		self.history.back.setEnabled(not locked)
		self.slots.load()
		for panel in (self.selection, self.settings):
			panel.load()

	def _asked(self):
		"""AI が作業を始めようとしている。未保存の変更があれば、扱いを尋ねる。"""
		if QApplication.activeModalWidget() or QApplication.activePopupWidget() or QApplication.mouseButtons() != Qt.MouseButton.NoButton:
			# 操作の途中なら、終わってから次の確認で答える
			return
		self._settle_input()
		session = self.session
		if not session.dirty:
			session.answer(True)
			return
		box = QMessageBox(QMessageBox.Icon.Question, "AI の作業の開始", "AI が作業を始めようとしていますが、保存していない変更があります。\n保存しますか？", parent=self)
		box.setInformativeText(f"AI の作業: {session.work.get('text', '')}\n\n「保存せずに始める」を選ぶと、保存していない変更は画面から消え、AI は最後に保存した内容から作業します。")
		box.setTextFormat(Qt.TextFormat.PlainText)
		keep = box.addButton("保存して始める", QMessageBox.ButtonRole.AcceptRole)
		drop = box.addButton("保存せずに始める", QMessageBox.ButtonRole.DestructiveRole)
		box.setEscapeButton(box.addButton("始めさせない", QMessageBox.ButtonRole.RejectRole))
		box.setDefaultButton(keep)
		box.setWindowModality(Qt.WindowModality.ApplicationModal)
		box.finished.connect(lambda _: self._handed(box.clickedButton(), keep, drop))
		self.handing = box
		self._show_box(box)
		QApplication.alert(self)

	def _show_box(self, box):
		"""答えを待つ間も AI の様子を調べられるよう、開いたまま戻る。"""
		box.open()

	def _handed(self, clicked, keep, drop):
		self.handing.deleteLater()
		self.handing = None
		if self.session.work["state"] != "requested":
			self._tell("AI が待つのをやめたため、作業は始まっていません")
		elif clicked is keep:
			self.session.answer(self.save())
		else:
			self.session.answer(clicked is drop, clicked is drop)

	def _settle_input(self):
		"""入力の途中の値を、先に確定する。"""
		focus = QApplication.focusWidget()
		if focus and focus.window() in (self, self.floor_setting, self.setting) and focus not in (self.board, self.preview):
			focus.clearFocus()
		self.session.flush()

	def _elapsed(self):
		work, now = self.session.work, datetime.datetime.now().astimezone()
		def since(key):
			try:
				return max(0, int((now - datetime.datetime.fromisoformat(work[key])).total_seconds()))
			except (KeyError, ValueError, TypeError):
				return 0
		spent, quiet_time = since("started"), since("updated")
		text = f"AI が作業中です（編集はできません）: {work.get('text', '')}　経過 {spent // 60} 分 {spent % 60:02d} 秒"
		if quiet_time >= STALE:
			text += f"　最後の変更から {quiet_time // 60} 分が過ぎています。AI が止まっている場合は、強制解除してください"
		self.work_text.setText(text)

	def _ask_release(self):
		if QMessageBox.question(self, "強制解除", "AI の作業がまだ続いている場合、解除すると、AI は次の変更で止まります。\n解除しますか？") == QMessageBox.StandardButton.Yes:
			self.session.release()

	#-----------------------------------------------------------
	# メニュー

	def operate(self, name):
		session = self.session
		if session.floor is None:
			return
		x, y, place = *session.area()[:2], session.place or "floor"
		known = {p.name for p in operations.OPERATIONS[name].params}
		values = {"rect": session.area(), "at": [x, y], "to": [x, y] if name == "copy" else None, "places": [[x, y, place]], "index": session.prop, "size": [session.floor.width, session.floor.height] if name == "floor resize" else None}
		if name == "draw":
			values["at"] = None
		if name == "face set":
			# 両方を渡すと、壁への指定が範囲の床にも及ぶ
			values["rect" if session.place else "places"] = None
		OperationDialog(self, session, name, **{k: v for k, v in values.items() if k in known and v is not None}).exec()

	def open_project(self):
		"""一覧から選ぶか、新しく作る。"""
		folder = start.choose(self, opened=self.session.root)
		# 開いているプロジェクトの名前も、一覧で変えられる
		self._title()
		if folder and projects.Path(folder) != self.session.root:
			self.switch(folder)

	def save(self):
		"""保存する。外でも変わっていれば、どちらを残すかを尋ねる。保存できたら True。"""
		self._settle_input()
		session = self.session
		if not session.dirty:
			return True
		if session.save():
			self._tell("保存しました")
			return True
		if session.error.code != "file_changed":
			return False
		choice = self._choose("保存", f"画面で変えたファイルが、画面の外でも変わっています。\n{session.error.target or ''}", "どちらを残しますか？", "画面の内容で上書き", "外の内容を読み直す")
		if choice == 0 and session.save(True):
			self._tell("画面の内容で上書きしました")
			return True
		if choice == 1:
			session.reread()
		return False

	def _choose(self, title, text, more, *names, cancel="キャンセル"):
		"""選んだボタンの番号を返す。やめたら None。"""
		box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
		box.setInformativeText(more)
		roles = (QMessageBox.ButtonRole.AcceptRole, QMessageBox.ButtonRole.DestructiveRole)
		buttons = [box.addButton(n, r) for n, r in zip(names, roles)]
		box.setEscapeButton(box.addButton(cancel, QMessageBox.ButtonRole.RejectRole))
		box.setDefaultButton(buttons[0])
		box.exec()
		return next((i for i, b in enumerate(buttons) if b is box.clickedButton()), None)

	def settle(self):
		"""未保存の変更があれば、保存、破棄、キャンセルを尋ねる。続けてよければ True。"""
		self._settle_input()
		if not self.session.dirty:
			return True
		choice = self._choose("未保存の変更", "変更があります。保存しますか？", "破棄すると、最後に保存した後の変更は失われます。", "保存", "破棄")
		if choice == 0:
			return self.save()
		if choice == 1:
			self.session.discard()
		return choice == 1

	def switch(self, folder):
		try:
			projects.Project(projects.find(folder)).settings
			if not self.settle():
				return
			self.session.remember()
			self.session.open(folder)
		except ToolError as e:
			self.session.fail(e)
			return
		self.recent(self.session.root)
		self.offer()

	def offer(self):
		"""最後に保存した後のバックアップがあれば、読み込むかを尋ねる。プロジェクトを開いた直後に呼ぶ。間隔が「無し」なら尋ねない。"""
		found = None if self.session.locked or not self.session.minutes else self.session.found_backup()
		if not found:
			return
		more = f"バックアップの日時: {found[0]:%Y/%m/%d %H:%M}\n最後に保存した日時: {found[1]:%Y/%m/%d %H:%M}\n\n読み込んでも、保存するまでファイルは変わりません。"
		if self._choose("バックアップ", "保存していない変更のバックアップがあります。読み込みますか？", more, "読み込む", cancel="読み込まない") == 0 and self.session.load_backup():
			self._tell("バックアップを読み込みました。残すときは、保存してください")

	def recent(self, root):
		"""次の起動で開くフォルダを残す。入口で差し替える。"""

	def deploy(self):
		self._settle_input()
		if self.session.dirty and (self._choose("書き出し", "保存していない変更があります。", "ゲーム用のファイルは、保存した内容から作ります。", "保存して書き出す") is None or not self.save()):
			return
		folder = ask_folder(self, "書き出し先のフォルダ", self.session.root)
		data = folder and self.session.command("deploy", "--to", folder)
		if data:
			self._tell(f"{len(data['floors'])} フロアを書き出しました（変わったファイル {len(data['written'])}）: {data['folder']}")
		elif self.session.error and self.session.error.issues:
			QMessageBox.warning(self, "書き出し", self.session.error.message + "\n\n" + "\n".join(f"{i['path']}: {i['message']}" for i in self.session.error.issues[:20]))

	def closeEvent(self, event):
		if not self.settle():
			event.ignore()
			return
		try:
			placement.remember(self, self.session.root)
		except ToolError as e:
			# 大きさを残せなくても、閉じられるようにする
			self.session.fail(e)
		self.session.close()
		self.icons.close()
		super().closeEvent(event)
