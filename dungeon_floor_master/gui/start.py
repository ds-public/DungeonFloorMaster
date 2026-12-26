"""プロジェクトの選択と作成。起動時と「プロジェクトを開く」で使う。

手順の参考: SpriteMaster sprite_master/gui/start.py
コミット: 0e748e06387244224fe918f501c840e22a612c3c
変更点: フォルダを作るときに、置物の最大数とパーツセットを決める。説明の表示と配色は、この画面のものに合わせる。
"""

from datetime import datetime
import json
from pathlib import Path
import re
import sys
from typing import NamedTuple

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPalette
from PySide6.QtWidgets import (
	QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
	QPlainTextEdit, QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget,
)

from ..errors import ToolError
from ..files import STATE, about, lock, project as projects, work
from ..floor import fields, model
from . import menu_icons, theme, tips
from .fields import Whole
from .preferences import preferences
from .qt_dialogs import FileDialog

LIMIT, RECENT, AUTO = 10, "recentProjects", "autoOpen"
PATH, PARTS, FOUND = (Qt.ItemDataRole.UserRole + i for i in range(3))
MORE, MORE_WIDTH = "⋯", 34
MEMO_LINES = 15
FILTER = f"DungeonFloorMaster のプロジェクト (*{about.SUFFIX} {projects.INDEX})"
ERRORS = (ToolError, OSError)


def message(error):
	return getattr(error, "message", str(error))


def recent() -> list[str]:
	"""最近開いたプロジェクト。記録が壊れていても起動を妨げないよう、読めない値は無視する。"""
	store = preferences()
	if not store.contains(RECENT) and (former := store.value("project", "", str)):
		return [former]  # 以前の版は、最後の 1 つだけを覚えていた
	try:
		names = json.loads(store.value(RECENT, "[]", str))
	except ValueError:
		return []
	return [name for name in names if isinstance(name, str)][:LIMIT] if isinstance(names, list) else []


def keep(names):
	preferences().setValue(RECENT, json.dumps(names[:LIMIT], ensure_ascii=False))


def forget(root):
	"""記録から除く。フォルダとファイルには触れない。"""
	keep([name for name in recent() if name.casefold() != str(root).casefold()])


def remember(root):
	name = str(Path(root).resolve())
	keep([name, *(item for item in recent() if item.casefold() != name.casefold())])


def auto_open() -> bool:
	return preferences().value(AUTO, False, bool)


class Found(NamedTuple):
	"""管理ファイルから読んだ内容。problem は開けない理由、broken は一覧から除くべきか。"""

	name: str = ""
	memo: str = ""
	saved: datetime | None = None
	problem: str = ""
	broken: bool = False


def examine(path):
	root = Path(path)
	try:
		if not root.is_dir():
			# 外したドライブのように、置き場所ごと見えないものは、削除されたとみなさない。
			return Found(problem="見つかりません", broken=Path(root.anchor).is_dir())
		index = root / projects.FOLDER / projects.INDEX
		if not index.is_file():
			return Found(problem="プロジェクトがありません", broken=True)
		project = projects.Project(root)
		project.settings
		return Found(project.name, about.read(root).get("memo", ""), about.saved(root, index))
	except ToolError as error:
		# ファイルを読めないだけなら、内容が壊れているとはみなさない。
		return Found(problem=error.message, broken=error.code != "read_failed")
	except OSError as error:
		return Found(problem=f"読み込めません　{error}")


def existing():
	"""削除されたものと、管理ファイルを正しく読めないものを、記録から除いた一覧。"""
	names = recent()
	kept = [name for name in names if not examine(name).broken]
	if kept != names:
		keep(kept)
	return kept


def last():
	"""自動で開くプロジェクト。設定がオフか、開いたことがなければ None。"""
	return next(iter(recent()), None) if auto_open() else None


def filer():
	"""フォルダを表示する、OS のアプリの呼び名。"""
	return {"win32": "エクスプローラー", "darwin": "Finder"}.get(sys.platform, "ファイルマネージャー")


class Describe(QDialog):
	"""プロジェクトの名前と説明。"""

	title, accept_text, notes = "プロジェクトの表示名を設定", "設定する", {}

	def __init__(self, parent, name="", memo=""):
		super().__init__(parent)
		self.setWindowTitle(self.title)
		self.resize(600, 0)
		self.layout_ = layout = QFormLayout(self)
		self.name = QLineEdit(name, maxLength=fields.NAME_LIMIT, placeholderText="日本語も使えます")
		self.memo = QPlainTextEdit(memo, placeholderText="省略できます。プロジェクトのリストで、マウスを重ねると表示します",
								tabChangesFocus=True)
		self.memo.setFixedHeight(96)
		self.notice = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
		theme.paint(self.notice, "color: {bad};")
		layout.addRow("プロジェクト名", self.name)
		self.add_rows()
		layout.addRow(self.notice)
		buttons = QDialogButtonBox()
		self.accept_button = buttons.addButton(self.accept_text, QDialogButtonBox.ButtonRole.AcceptRole)
		buttons.addButton("キャンセル", QDialogButtonBox.ButtonRole.RejectRole)
		buttons.accepted.connect(self.finish)
		buttons.rejected.connect(self.reject)
		layout.addRow(buttons)
		tips.describe(self, tips.START, fields={**tips.PROJECT_FIELDS, **self.notes})
		self.name.textChanged.connect(self.check)
		self.memo.textChanged.connect(self.check)
		self.check()

	def add_rows(self):
		self.layout_.addRow("説明", self.memo)

	def problem(self):
		if not self.name.text().strip():
			return "プロジェクト名を入力してください"
		issues = []
		if not fields.name(self.name.text().strip(), "name", issues):
			return issues[0]["message"]
		length = len(self.memo.toPlainText())
		return f"説明を {about.MEMO_LIMIT} 文字以内にしてください（現在 {length} 文字）" if length > about.MEMO_LIMIT else ""

	def check(self):
		text = self.problem()
		self.notice.setText(text)
		self.accept_button.setEnabled(not text)

	def finish(self):
		self.accept()

	def values(self):
		return dict(name=self.name.text().strip(), memo=self.memo.toPlainText().strip())


class NewProject(Describe):
	"""プロジェクト名、フォルダ名、置物の最大数、パーツセットを決めて作る。"""

	title, accept_text, notes = "新規にプロジェクトを作成する", "プロジェクト作成", tips.NEW_FIELDS

	def __init__(self, parent, place):
		self.place, self.path = Path(place), None
		super().__init__(parent)

	def add_rows(self):
		self.folder = QLineEdit(maxLength=fields.NAME_LIMIT, placeholderText="半角英数字、ハイフン、アンダースコア")
		self.most = Whole(minimum=model.CROWD[0], maximum=model.CROWD[1], value=model.CROWD_DEFAULT)
		note = QLabel("作った後は変えられません")
		theme.paint(note, "color: {weak};")
		count = QHBoxLayout()
		count.addWidget(self.most)
		count.addWidget(note, 1)
		self.parts = QLineEdit(placeholderText="省略できます。parts.json のあるフォルダ")
		pick = QPushButton("選ぶ…", autoDefault=False)
		pick.clicked.connect(self.pick)
		line = QHBoxLayout()
		line.addWidget(self.parts, 1)
		line.addWidget(pick)
		self.target = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
		for label, widget in (("プロジェクトフォルダ名", self.folder), ("説明", self.memo),
							("置物の最大数（1 グリッド）", count), ("パーツセット", line), ("作成先", self.target)):
			self.layout_.addRow(label, widget)
		self.folder.textChanged.connect(self.check)
		self.parts.textChanged.connect(self.check)

	def pick(self):
		folder = FileDialog.getExistingDirectory(self, "使うパーツセット（parts.json のあるフォルダ）", self.parts.text())
		if folder:
			self.parts.setText(str(Path(folder)))

	def problem(self):
		if text := super().problem():
			return text
		folder = self.folder.text()
		if not re.fullmatch("[A-Za-z0-9_-]+", folder):
			return "プロジェクトフォルダ名を、半角英数字、ハイフン、アンダースコアで入力してください"
		if re.fullmatch("con|prn|aux|nul|(com|lpt)[0-9]", folder, re.IGNORECASE):
			return "この名前は使えません。別の名前にしてください"
		try:
			path = self.place / folder
			if path.exists() and (not path.is_dir() or any(p.name != STATE for p in path.iterdir())):
				return "同じ名前のフォルダかファイルがあります。別の名前にしてください"
			if parts := self.parts.text().strip():
				projects.read_catalog(Path(parts).resolve())
				projects.Project(path).relative(parts)
		except ERRORS as error:
			return message(error)
		return ""

	def check(self):
		self.target.setText(str(self.place / self.folder.text()))
		super().check()

	def finish(self):
		from ..cli import main as cli
		values, path, parts = self.values(), self.place / self.folder.text(), self.parts.text().strip()
		given = ["project", "new", str(path), "--name=" + values["name"], "--memo=" + values["memo"], "--max-props", str(self.most.value())]
		errors = cli.execute([*given, *(["--set", parts] if parts else [])], None, "human")[4]
		if errors:
			self.notice.setText(f"プロジェクトを作れません\n{errors[0]['message']}")
			return
		self.path = str(path)
		self.accept()


class Row(QStyledItemDelegate):
	"""名前と保存した日時を 1 行目、パスを 2 行目に描く。右端は、メニューのボタンのために空ける。"""

	def sizeHint(self, option, index):
		return QSize(0, option.fontMetrics.height() * 2 + 18)

	def paint(self, painter, option, index):
		option = QStyleOptionViewItem(option)
		self.initStyleOption(option, index)
		option.text = ""
		option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
		title, date, path = index.data(PARTS)
		selected = option.state & QStyle.StateFlag.State_Selected
		enabled = option.state & QStyle.StateFlag.State_Enabled
		colors = option.palette
		if selected:
			# Windows 11 の標準の表示は選択の色が薄く、文字の色と合わない。
			painter.fillRect(option.rect, colors.color(QPalette.ColorRole.Highlight))
		text = colors.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
		weak = text if selected else colors.color(QPalette.ColorRole.PlaceholderText)
		area = option.rect.adjusted(10, 7, -MORE_WIDTH - 20, -7)
		metrics, line = option.fontMetrics, option.fontMetrics.height() + 4
		top, left = Qt.AlignmentFlag.AlignTop, Qt.AlignmentFlag.AlignLeft
		painter.save()
		painter.setPen(weak)
		painter.drawText(area, Qt.AlignmentFlag.AlignRight | top, date)
		painter.drawText(area.adjusted(0, line, 0, 0), left | top,
						metrics.elidedText(path, Qt.TextElideMode.ElideMiddle, area.width()))
		painter.setPen(text if enabled else weak)
		painter.drawText(area, left | top, metrics.elidedText(
			title, Qt.TextElideMode.ElideRight, area.width() - metrics.horizontalAdvance(date) - 16))
		painter.restore()


class Start(QDialog):
	"""最近開いたプロジェクトから選ぶか、作るか、一覧にないものを探す。結果は path。

	opened は、開いているプロジェクトのフォルダ。
	"""

	def __init__(self, names, parent=None, notice="", opened=None):
		super().__init__(parent)
		self.setWindowTitle("DungeonFloorMaster - プロジェクトを開く")
		self.resize(720, 500)
		self.path, self.opened = None, opened
		layout = QVBoxLayout(self)
		layout.addWidget(QLabel("プロジェクトを選んでください。プロジェクトは、1 つのゲームのフロアをまとめるフォルダです。", wordWrap=True))
		self.rows = QListWidget()
		self.rows.setItemDelegate(Row(self.rows))
		self.rows.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
		self.rows.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
		layout.addWidget(self.rows, 1)
		self.notice = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
		theme.paint(self.notice, "color: {bad};")
		layout.addWidget(self.notice)
		for text, action in (("新規にプロジェクトを作成する", self.create), ("リストに無い既存のプロジェクトフォルダを選ぶ", self.browse)):
			button = QPushButton(text, autoDefault=False)
			button.clicked.connect(action)
			layout.addWidget(button)
		self.auto = QCheckBox("最後に開いたプロジェクトを自動で開く", checked=auto_open())
		self.auto.toggled.connect(lambda on: preferences().setValue(AUTO, on))
		layout.addWidget(self.auto)
		buttons = QDialogButtonBox()
		self.open_button = buttons.addButton("開く", QDialogButtonBox.ButtonRole.AcceptRole)
		buttons.addButton("キャンセル", QDialogButtonBox.ButtonRole.RejectRole)
		buttons.accepted.connect(self.accept)
		buttons.rejected.connect(self.reject)
		layout.addWidget(buttons)
		tips.describe(self, tips.START, fields={"rows": tips.START_LIST})
		self.rows.itemActivated.connect(lambda _: self.path and self.accept())
		self.rows.currentItemChanged.connect(lambda *_: self.sync())
		self.rows.customContextMenuRequested.connect(self.context_menu)
		self.fill(names)
		self.show_notice(notice)

	def fill(self, names, selected=None):
		"""一覧を作り直す。selected がなければ、開ける最初のものを選ぶ。"""
		self.rows.clear()
		for name in names:
			self.add_row(name)
		usable = [row for row in map(self.rows.item, range(self.rows.count())) if row.flags()]
		chosen = [row for row in usable if row.data(PATH) == selected] or usable
		if chosen:
			self.rows.setCurrentItem(chosen[0])
		self.sync()

	def add_row(self, name):
		found = examine(name)
		title = found.name or Path(name).name or name
		is_open = self.opened is not None and Path(name) == Path(self.opened)
		mark = f"　（{found.problem}）" if found.problem else "　（開いています）" if is_open else ""
		date = f"保存 {found.saved:%Y/%m/%d %H:%M}" if found.saved else ""
		row = QListWidgetItem("\n".join((title + mark, date, name)))
		for role, value in ((PATH, name), (PARTS, (title + mark, date, name)), (FOUND, found._replace(name=title))):
			row.setData(role, value)
		lines = found.memo.splitlines()
		if lines:
			shown = lines[:MEMO_LINES] + ["…"] * (len(lines) > MEMO_LINES)
			row.setToolTip("\n".join(shown))
		if found.problem:
			row.setFlags(Qt.ItemFlag.NoItemFlags)
		self.rows.addItem(row)
		box = QWidget(objectName="more")
		box.setStyleSheet("QWidget#more { background:transparent; }")
		side = QHBoxLayout(box)
		side.setContentsMargins(0, 0, 6, 0)
		side.addStretch()
		button = QPushButton(MORE, autoDefault=False)
		tips.put(button, tips.START_MORE)
		button.setFixedSize(MORE_WIDTH, 28)
		button.setStyleSheet("font-size:18px; font-weight:bold; padding:0;")
		button.clicked.connect(lambda: self.open_menu(row, button.mapToGlobal(button.rect().bottomLeft())))
		side.addWidget(button)
		self.rows.setItemWidget(row, box)

	def context_menu(self, point):
		row = self.rows.itemAt(point)
		if row:
			self.open_menu(row, self.rows.viewport().mapToGlobal(point))

	def open_menu(self, row, point):
		self.rows.setCurrentItem(row)
		self.menu(row).exec(point)

	def menu(self, row):
		menu = QMenu(self)
		menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
		name, usable = row.data(PATH), bool(row.flags())
		for draw, text, action, enabled in (
				(menu_icons.folder, f"{filer()}で表示", self.reveal, usable),
				(menu_icons.pen, "プロジェクトの表示名を設定", self.rename, usable),
				(menu_icons.trash, "リストからプロジェクトを削除", self.remove, True)):
			entry = menu.addAction(menu_icons.menu_icon(draw, menu.palette().text().color(), menu.palette().highlightedText().color()), text)
			entry.setEnabled(enabled)
			# メニューを閉じてから動かす。一覧を作り直すと、押したボタンも消えるため。
			entry.triggered.connect(lambda _, run=action: QTimer.singleShot(0, self, lambda: run(name)))
		return menu

	def reveal(self, name):
		if not QDesktopServices.openUrl(QUrl.fromLocalFile(name)):
			self.show_notice(f"フォルダを表示できません\n{name}")

	def names(self):
		return [self.rows.item(i).data(PATH) for i in range(self.rows.count())]

	def remove(self, name):
		forget(name)
		self.fill([item for item in self.names() if item != name])

	def rename(self, name):
		found = self.rows.item(self.names().index(name)).data(FOUND)
		dialog = Describe(self, found.name, found.memo)
		if not dialog.exec():
			return
		notice = ""
		try:
			project = projects.Project(name)
			with lock.exclusive(project.root):
				work.idle(project.root)
				project.describe(**dialog.values())
		except ERRORS as error:
			notice = f"名前と説明を設定できません\n{message(error)}"
		self.fill(self.names(), name)
		self.show_notice(notice)

	def sync(self):
		"""選んだ行に合わせる。"""
		row = self.rows.currentItem()
		self.path = row.data(PATH) if row and row.flags() else None
		self.show_notice("")
		self.open_button.setEnabled(self.path is not None)

	def show_notice(self, text):
		self.notice.setText(text)
		self.notice.setVisible(bool(text))

	def create(self):
		place = FileDialog.getExistingDirectory(self, "プロジェクトフォルダを作る場所を選ぶ", self.place())
		if not place:
			return
		dialog = NewProject(self, place)
		if dialog.exec():
			self.path = dialog.path
			self.accept()

	def browse(self):
		picked, _ = FileDialog.getOpenFileName(self, "既存のプロジェクトを開く", self.place(), FILTER)
		if not picked:
			return
		path = Path(picked)
		# 以前の版で作ったプロジェクトには、管理ファイルがないため、設定のファイルも選べる。
		root = path.parent.parent if path.name.casefold() == projects.INDEX.casefold() else path.parent
		problem = examine(root).problem
		if not problem and path.parent == root and about.path(root) != path:
			problem = f"このフォルダでは {about.path(root).name} を使います"
		if problem:
			self.show_notice(f"プロジェクトを開けません\n{path}\n{problem}")
			return
		self.path = str(root)
		self.accept()

	def place(self):
		"""フォルダとファイルの選択を始める場所。並べて置くことが多いため、選択中のプロジェクトの隣とする。"""
		row = self.rows.currentItem() or self.rows.item(0)
		return str(Path(row.data(PATH)).parent) if row else ""


def choose(parent=None, **options):
	"""選んだプロジェクトのフォルダ。やめたら None。"""
	dialog = Start(existing(), parent, **options)
	path = dialog.path if dialog.exec() else None
	dialog.deleteLater()
	return path
