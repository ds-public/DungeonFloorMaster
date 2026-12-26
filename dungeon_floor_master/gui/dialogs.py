"""入力の画面。操作の画面は、コマンドと同じ項目の定義から作る。"""

import argparse
import math
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget

from ..errors import ToolError
from ..files import project as projects
from ..floor import fields, inspect, model, operations, partset
from . import theme, tips
from .fields import Choice, Decimal, Whole
from .qt_dialogs import FileDialog
from .session import STAIRS

FACES = {"north": "北", "east": "東", "south": "南", "west": "西"}
PLACES = {"floor": "床", "ceiling": "天井", **{k: v + "の壁" for k, v in FACES.items()}, "pillarNE": "北東の柱", "pillarSE": "南東の柱", "pillarNW": "北西の柱", "pillarSW": "南西の柱"}
# プレビューの操作方法。まとまりの名前 → (操作, 内容)
CONTROLS = {
	"歩く": (
		("W、↑ ／ S、↓", "前進 ／ 後退"),
		("A、← ／ D、→", "左 ／ 右へ 90 度回る"),
		("Q ／ E", "向きを変えずに、左 ／ 右へ移動"),
		("閉じた扉の前で前進", "扉を開ける。もう一度前進すると通る。通った扉は、離れると閉じる"),
	),
	"見る": (
		("右ドラッグ", "見回す。拡大しているときは、左ドラッグで見回す"),
		("R", "視線を正面に戻す"),
		("ホイール", "マウスの位置を中心に拡大、縮小する。100% から下へ回すと、カメラを後ろへ下げる"),
		("ホイールのクリック", "拡大とカメラの位置を元に戻す。もう一度クリックすると、視線を正面に戻す"),
		("拡大中の右ドラッグ、中ドラッグ", "見える所を動かす"),
	),
	"選ぶ、変える": (
		("クリック", "壁、床、天井、柱、置物を選ぶ。重なっているときは、もう一度クリックすると次のものを選ぶ"),
		("一覧から左ドラッグ", "道具「壁」「床」「天井」「柱」「階段」のとき、落とした所にある、同じ種類のパーツと差し替える。向きは変えない。0 番や「なし」では消す"),
		("環境の一覧から左ドラッグ", "道具「環境」のとき、落とす位置によらず、プレイヤーのいるグリッドの環境を差し替える"),
		("右クリック、Esc", "選択を解除する。ドラッグの途中の Esc は、その操作だけをやめる"),
		("Delete", "選んだパーツを消す"),
		("T", "選んだ床、天井、階段、置物を、右へ 90 度回す"),
	),
	"置物": (
		("一覧から左ドラッグ", "道具「置物」のとき、落とした床、天井、壁に置く。丸い印へ落とすと、その置物に付ける。Alt を押している間は付けない"),
		("選んだ置物を左ドラッグ", "左上のボタンに応じて、移動、回転、拡縮する。Shift を押すと細かく動く"),
		("矢印を左ドラッグ", "その矢印の向きだけに動かす"),
		("Ctrl を押しながら移動", "動かす代わりに、付いている子も合わせて複製する。左上のボタンが「移動」のときだけ"),
	),
}
KINDS = {"wall": "壁", "floor": "床", "ceiling": "天井", "pillar": "柱", "prop": "置物"}


def buttons(dialog):
	box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
	box.button(QDialogButtonBox.StandardButton.Ok).setText("決定")
	box.button(QDialogButtonBox.StandardButton.Cancel).setText("やめる")
	box.accepted.connect(dialog.accept)
	box.rejected.connect(dialog.reject)
	tips.describe(box)
	return box


def ask(parent, title, text, value=""):
	"""1 行の文字。やめたら None。"""
	found, done = QInputDialog.getText(parent, title, text, text=value)
	return found if done else None


def ask_folder(parent, title, start=""):
	return FileDialog.getExistingDirectory(parent, title, str(start)) or None


def ask_set(parent, project):
	"""DungeonModelMaster のパーツセットのファイル。やめたら None。登録済みのものがあれば、そのプロジェクトから探し始める。"""
	near = [p for p in ((project.data / s["path"]).resolve().parents[1] / "assets" for s in project.settings["partSets"]) if p.is_dir()]
	return FileDialog.getOpenFileName(parent, "パーツセットを選ぶ", str(near[0] if near else project.root), f"パーツセット (*{projects.SET_FILE})")[0] or None


class SetBox(QWidget):
	"""パーツセットの選択。登録済みのものは一覧から、ほかのものはファイルで選ぶ。"""

	changed = Signal()

	def __init__(self, session, current=None):
		super().__init__()
		self.session, self.error, self.note = session, "", ""
		self.list = Choice(placeholderText="選んでください")
		for item in session.project.settings["partSets"]:
			self.list.addItem(item["name"], item["name"])
		self.list.setCurrentIndex(self.list.findData(current))
		self.pick = QPushButton("選ぶ…", clicked=self.browse, autoDefault=False)
		box = QHBoxLayout(self)
		box.setContentsMargins(0, 0, 0, 0)
		box.addWidget(self.list, 1)
		box.addWidget(self.pick)
		self.list.currentIndexChanged.connect(self._check)
		self._check()

	def value(self):
		"""登録済みの名前か、ファイルのパス。選んでいなければ None。"""
		return self.list.currentData()

	def browse(self):
		path = ask_set(self, self.session.project)
		if path is None:
			return
		index = self.list.findData(path)
		if index < 0:
			self.list.addItem(f"{Path(path).name.removesuffix(projects.SET_FILE)}　{path}", path)
			index = self.list.count() - 1
		self.list.setCurrentIndex(index)

	def _check(self):
		"""選んだものを読み、使えない理由（error）と、足りないパーツ（note）を調べる。登録は、決めたときに行う。"""
		self.error, self.note = "", ""
		if self.value():
			try:
				trial = projects.Project(self.session.root)
				trial.pending = dict(self.session.project.pending)
				found = trial.choose_set(self.value())
				self.note = "\n".join(partset.lack(partset.lacking(projects.parts_of(found.catalog))))
			except ToolError as e:
				self.error = e.message
		self.changed.emit()


class NewFloor(QDialog):
	"""フロア作成。名前とパーツセットが決まるまで、作成できない。結果は made。"""

	SIZE = 20		# 始めの大きさ

	def __init__(self, parent, session):
		super().__init__(parent)
		self.session, self.made = session, None
		self.setWindowTitle("フロア作成")
		self.resize(520, 0)
		self.name = QLineEdit(maxLength=fields.NAME_LIMIT)
		self.set = SetBox(session)
		self.width_, self.height_ = (Whole(minimum=model.LOW, maximum=model.HIGH, value=self.SIZE) for _ in range(2))
		size = QHBoxLayout()
		for w, stretch in ((self.width_, 0), (QLabel("×"), 0), (self.height_, 0), (QLabel(""), 1)):
			size.addWidget(w, stretch)
		self.notice, self.note = (QLabel("", wordWrap=True, textFormat=Qt.TextFormat.PlainText) for _ in range(2))
		theme.paint(self.notice, "color: {bad};")
		theme.paint(self.note, "color: {notice};")
		form = QFormLayout(self)
		for label, field in (("名前", self.name), ("パーツセット", self.set), ("フロアサイズ（東西×南北）", size)):
			form.addRow(label, field)
		form.addRow(self.note)
		form.addRow(self.notice)
		box = QDialogButtonBox()
		self.accept_button = box.addButton("作成する", QDialogButtonBox.ButtonRole.AcceptRole)
		box.addButton("キャンセル", QDialogButtonBox.ButtonRole.RejectRole)
		box.accepted.connect(self.accept)
		box.rejected.connect(self.reject)
		form.addRow(box)
		tips.describe(self, tips.NEW_FLOOR, fields=tips.NEW_FLOOR_FIELDS)
		tips.put(self.set.list, tips.SET_LIST)
		self.name.textChanged.connect(self.check)
		self.set.changed.connect(self.check)
		self.check()

	def problem(self):
		name = self.name.text().strip()
		if not name:
			return "名前を入力してください"
		try:
			self.session.project.free_identifier(name)
		except ToolError as e:
			return e.message
		return self.set.error or ("" if self.set.value() else "パーツセットを選んでください")

	def check(self):
		text = self.problem()
		self.notice.setText(text)
		self.note.setText(self.set.note)
		self.note.setVisible(bool(self.set.note))
		self.accept_button.setEnabled(not text)

	def accept(self):
		self.made = self.session.command("floor", "new", f"--set={self.set.value()}", f"--size={self.width_.value()},{self.height_.value()}", "--", self.name.text().strip())
		if self.made is None:
			self.notice.setText(self.session.error.message)
			return
		super().accept()


class ChangeSet(QDialog):
	"""今のフロアのパーツセットの変更。"""

	def __init__(self, parent, session):
		super().__init__(parent)
		self.session = session
		self.setWindowTitle("パーツセットの変更")
		self.resize(520, 0)
		self.set = SetBox(session, session.floor.part_set)
		self.notice = QLabel("", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
		theme.paint(self.notice, "color: {bad};")
		note = QLabel("同じ識別名のパーツに置き換えます。\nフロアで使っているものが、新しいパーツセットにすべてあるときだけ変えられます。", wordWrap=True)
		theme.paint(note, "color: {weak};")
		form = QFormLayout(self)
		form.addRow("パーツセット", self.set)
		form.addRow(note)
		form.addRow(self.notice)
		self.choice = buttons(self)
		form.addRow(self.choice)
		tips.describe(self, tips.NEW_FLOOR)
		tips.put(self.set.list, tips.SET_LIST)
		self.set.changed.connect(self.check)
		self.check()

	def check(self):
		self.notice.setText(self.set.error)
		self.choice.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.set.value()) and not self.set.error)

	def accept(self):
		if self.session.command("floor", "part-set", self.session.name, self.set.value()) is None:
			self.notice.setText(self.session.error.message)
			return
		super().accept()


class OperationDialog(QDialog):
	"""操作の項目を入力して実行する。空欄の項目は指定しない。

	hidden は出さない項目、texts は言い換える説明（項目の名前 → 文。操作の説明は空の名前）。
	"""

	def __init__(self, parent, session, name, hidden=(), texts={}, **values):
		super().__init__(parent)
		self.session, self.name, self.fields = session, name, {}
		operation = operations.OPERATIONS[name]
		text = texts.get("", operation.text)
		self.setWindowTitle(text.partition("。")[0])
		self.setMinimumWidth(520)
		form = QFormLayout()
		for p in operation.params:
			if p.name in hidden:
				continue
			title = texts.get(p.name) or p.help or p.name
			value = values.get(p.name, p.default)
			if p.type in (operations.FLAG, operations.SWITCH):
				field = QCheckBox(checked=bool(value))
			elif p.name == "map":
				field = QPlainTextEdit(value or "")
				field.setStyleSheet("font-family: Consolas, monospace;")
				field.setMinimumHeight(300)
			else:
				field = QLineEdit("" if value in (None, {}) else self._text(p, value))
				field.setPlaceholderText(p.type.label)
			tips.put(field, title + (f"\n書き方: {p.type.label}" if isinstance(field, QLineEdit) else ""))
			self.fields[p.name] = p, field
			form.addRow(title + ("（必須）" if p.required and not isinstance(field, QCheckBox) else ""), field)
		self.error = QLabel("", wordWrap=True)
		theme.paint(self.error, "color: {bad};")
		box = QVBoxLayout(self)
		box.addWidget(QLabel(text, wordWrap=True))
		box.addLayout(form)
		box.addWidget(self.error)
		box.addWidget(buttons(self))

	@staticmethod
	def _text(param, value):
		if param.type is operations.OBJECT:
			return " ".join(f"{k}={v}" for k, v in value.items())
		if param.many:
			return " ".join(",".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v) for v in value)
		return ",".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)

	def values(self):
		out = {}
		for name, (p, field) in self.fields.items():
			if isinstance(field, QCheckBox):
				if field.isChecked() or p.required:
					out[name] = field.isChecked()
				continue
			text = field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text().strip()
			if not text:
				continue
			if p.type is operations.OBJECT:
				out[name] = {k: v for item in text.split() for k, v in p.type.text(item).items()}
			else:
				out[name] = [p.type.text(item) for item in text.split()] if p.many else p.type.text(text)
		return out

	def accept(self):
		try:
			values = self.values()
		except (ToolError, ValueError, argparse.ArgumentTypeError) as e:
			self.error.setText(getattr(e, "message", str(e)))
			return
		if self.session.edit((self.name, values)) is None:
			self.error.setText(self.session.error.message if self.session.error else "実行できません")
			return
		super().accept()


class PartDialog(QDialog):
	"""番号に登録するパーツを選ぶ。"""

	def __init__(self, parent, session, kind, number, icon):
		super().__init__(parent)
		self.session, self.kind, self.number = session, kind, number
		entry = session.floor.slot(kind, number) or {}
		self.setWindowTitle(f"{KINDS[kind]} {number} 番のパーツ")
		self.resize(460, 560)
		self.list = QListWidget(iconSize=QSize(56, 56), spacing=3, wordWrap=True, horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
		self.list.setItemDelegate(theme.Dimmer(self.list))
		self.parts = {}
		sets = {k: v for k, v in session.project.parts.sets.items() if session.usable(k + "/")}
		for head, items in sets.items():
			for p in (items or {}).values():
				if inspect.KINDS.get(p["kind"]) == kind and (session.tool not in ("prop", "stairs") or (p["kind"] in STAIRS) == (session.tool == "stairs")):
					self._add(f"{head}/{p['id']}", p, p.get("memo") or p.get("description", ""), icon(p["kind"], f"{head}/{p['id']}"))
		if kind == "prop" and session.tool != "stairs":
			for name, e in session.project.parts.effects.items():
				self._add(f"{model.EFFECT}/{name}", {"kind": "effect", "name": e["name"]}, e.get("memo"), None)
		self.door, self.animation = Choice(), Choice()
		for head, items in sets.items():
			for p in (items or {}).values():
				if p["kind"] == "door":
					self.door.addItem(f"{head}/{p['id']}")
		self.list.currentItemChanged.connect(self._chosen)
		self.list.itemDoubleClicked.connect(self.accept)
		form = QFormLayout()
		form.addRow("組にする扉", self.door)
		form.addRow("アニメーション", self.animation)
		self.error = QLabel("", wordWrap=True)
		theme.paint(self.error, "color: {bad};")
		box = QVBoxLayout(self)
		for item in (self.list,):
			box.addWidget(item, 1)
		box.addLayout(form)
		box.addWidget(self.error)
		box.addWidget(buttons(self))
		tips.describe(self, fields=tips.PART)
		if entry.get("door"):
			self.door.setCurrentText(entry["door"])
		names = [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]
		if names:
			self.list.setCurrentRow(names.index(entry["part"]) if entry.get("part") in names else 0)
		if "animation" in entry and self.animation.findData(entry["animation"]) >= 0:
			self.animation.setCurrentIndex(self.animation.findData(entry["animation"]))

	def _add(self, name, part, memo, icon):
		"""パーツの場所、表示用の名前、説明を、上から順に並べ、説明は灰色にする。ないものは省く。"""
		self.parts[name] = part
		head = "\n".join(filter(None, (name, part.get("name"))))
		item = QListWidgetItem(head + (f"\n{memo}" if memo else ""))
		item.setData(theme.PLAIN, len(head))
		item.setData(Qt.ItemDataRole.UserRole, name)
		if icon:
			item.setIcon(icon)
		self.list.addItem(item)

	def _chosen(self):
		part = self.parts[self.list.currentItem().data(Qt.ItemDataRole.UserRole)]
		self.door.setEnabled(part["kind"] == "doorWall")
		self.animation.clear()
		self.animation.addItem(f"パーツのデフォルト(選択:{part.get('idle') or 'なし'})", None)
		if loops(part):
			self.animation.addItem("再生しない", "")
		for name in loops(part):
			self.animation.addItem(name, name)

	def accept(self):
		if self.list.currentItem() is None:
			return
		name = self.list.currentItem().data(Qt.ItemDataRole.UserRole)
		values = {"kind": self.kind, "number": self.number, "part": name}
		if self.parts[name]["kind"] == "doorWall" and self.door.currentText():
			values["door"] = self.door.currentText()
		if self.animation.currentData() is not None:
			values["animation"] = self.animation.currentData()
		if self.session.edit(("slot set", values)) is None:
			self.error.setText(self.session.error.message)
			return
		super().accept()


def loops(part):
	"""静的データで再生できる、ループするアニメーションの名前。"""
	return [a["name"] for a in (part or {}).get("animations", ()) if a.get("loop")]


class ProjectDialog(QDialog):
	"""パーツセットの場所と、エフェクトの登録。パーツセットは、フロアを作るときに登録される。"""

	def __init__(self, parent, session):
		super().__init__(parent)
		self.session = session
		self.setWindowTitle("パーツセットとエフェクト")
		self.resize(640, 460)
		self.sets, self.effects = QListWidget(), QListWidget()
		box = QVBoxLayout(self)
		for title, widget, items in (("パーツセット", self.sets, (("場所の変更…", self._move_set), ("登録の解除", self._remove_set))), ("エフェクト", self.effects, (("登録…", self._add_effect), ("変更…", self._set_effect), ("登録の解除", self._remove_effect)))):
			box.addWidget(QLabel(title))
			box.addWidget(widget)
			line = QHBoxLayout()
			for text, run in items:
				line.addWidget(QPushButton(text, clicked=lambda _=False, run=run: self._run(run)))
				tips.put(line.itemAt(line.count() - 1).widget(), (tips.SETS if widget is self.sets else tips.EFFECTS)[text])
			line.addStretch()
			box.addLayout(line)
		self.error = QLabel("", wordWrap=True)
		theme.paint(self.error, "color: {bad};")
		box.addWidget(self.error)
		self.load()

	def load(self):
		settings = self.session.project.settings
		for widget, items, text in ((self.sets, settings["partSets"], lambda s: f"{s['name']}　{s['path']}" + ("" if self.session.project.parts.sets[s["name"]] is not None else "　（読めません）")), (self.effects, settings["effects"], lambda e: "　".join(filter(None, (e["id"], e["name"], "×".join(map(str, e["size"])) + " m", e.get("memo")))))):
			widget.clear()
			for value in items:
				item = QListWidgetItem(text(value))
				item.setData(Qt.ItemDataRole.UserRole, value)
				widget.addItem(item)

	def _run(self, action):
		self.error.clear()
		self.session.error = None
		action()
		if self.session.error:
			self.error.setText(self.session.error.message)
		self.load()

	@staticmethod
	def _current(widget):
		return widget.currentItem().data(Qt.ItemDataRole.UserRole) if widget.currentItem() else None

	def _move_set(self):
		item = self._current(self.sets)
		path = item and ask_set(self, self.session.project)
		if path:
			self.session.command("project", "set-path", item["name"], path)

	def _remove_set(self):
		if self._current(self.sets):
			self.session.command("project", "remove-set", self._current(self.sets)["name"])

	def _effect(self, word, id, old):
		name = ask(self, "エフェクト", "表示する名前", old["name"])
		memo = None if name is None else ask(self, "エフェクト", "説明", old.get("memo", ""))
		size = None if memo is None else ask(self, "エフェクト", "目印の大きさ（幅,高さ,奥行き。m）", ",".join(map(str, old["size"])))
		if size is not None:
			self.session.command("project", "effect", word, id, f"--name={name or id}", f"--memo={memo}", f"--size={size}")

	def _add_effect(self):
		id = ask(self, "エフェクト", "識別名")
		if id:
			self._effect("add", id, {"name": id, "size": [1, 1, 1]})

	def _set_effect(self):
		item = self._current(self.effects)
		if item:
			self._effect("set", item["id"], item)

	def _remove_effect(self):
		if self._current(self.effects):
			self.session.command("project", "effect", "remove", self._current(self.effects)["id"])


class PreviewDialog(QDialog):
	"""プレビューの解像度（縦横比）と、カメラの縦の画角。"""

	def __init__(self, parent, session):
		super().__init__(parent)
		self.session = session
		self.setWindowTitle("プレビューの設定")
		low, high = projects.SIZES
		self.width_box, self.height_box = (Whole(minimum=low, maximum=high, suffix=" px") for _ in range(2))
		self.angle = Decimal(minimum=projects.ANGLES[0], maximum=projects.ANGLES[1], decimals=1, suffix=" 度")
		self.ratio, self.error = QLabel(""), QLabel("", wordWrap=True)
		theme.paint(self.error, "color: {bad};")
		form = QFormLayout(self)
		form.addRow("幅", self.width_box)
		form.addRow("高さ", self.height_box)
		form.addRow("縦横比", self.ratio)
		form.addRow("カメラの縦の画角", self.angle)
		note = QLabel("プロジェクトに保存します。解像度は、「全体表示」を外したときの縦横比に使います。画角は、どちらの表示にも効きます。", wordWrap=True)
		theme.paint(note, "color: {weak};")
		form.addRow(note)
		form.addRow(self.error)
		choice = buttons(self)
		self.reset = choice.addButton("既定の値", QDialogButtonBox.ButtonRole.ResetRole)
		self.reset.clicked.connect(lambda: self.show_value(projects.PREVIEW))
		form.addRow(choice)
		tips.describe(self, fields=tips.PREVIEW)
		for box in (self.width_box, self.height_box):
			box.valueChanged.connect(self._ratio)
		self.show_value(session.project.preview)
		self._ratio()

	def show_value(self, value):
		self.width_box.setValue(value["size"][0])
		self.height_box.setValue(value["size"][1])
		self.angle.setValue(value["fov"])

	def _ratio(self):
		w, h = self.width_box.value(), self.height_box.value()
		part = math.gcd(w, h)
		self.ratio.setText(f"{w // part}:{h // part}（{w / h:.3f}）")

	def accept(self):
		if self.session.command("project", "preview", "--size", f"{self.width_box.value()}x{self.height_box.value()}", "--fov", self.angle.value()) is None:
			self.error.setText(self.session.error.message)
			return
		super().accept()


class SettingDialog(QDialog):
	"""フロア設定とプロジェクト設定。page は中身。"""

	def __init__(self, parent, title, page):
		super().__init__(parent)
		self.setWindowTitle(title)
		self.resize(440, 720)
		box = QVBoxLayout(self)
		box.addWidget(page)
		# 入力欄の Enter で、ボタンが押されないようにする
		for button in self.findChildren(QPushButton):
			button.setAutoDefault(False)


class FloorDialog(QDialog):
	"""フロア選択。選ぶとすぐに切り替わる。続けて切り替えられるよう、出したままにし、ダブルクリックか Enter で閉じる。"""

	def __init__(self, parent, panel):
		super().__init__(parent)
		self.setWindowTitle("フロア選択")
		self.resize(320, 420)
		box = QVBoxLayout(self)
		box.setContentsMargins(4, 4, 4, 4)
		box.addWidget(panel)
		panel.list.itemActivated.connect(lambda _: self.accept())
		for button in self.findChildren(QPushButton):
			button.setAutoDefault(False)


class ControlDialog(QDialog):
	"""プレビューの操作方法。収まらないときは、縦にスクロールする。"""

	def __init__(self, parent):
		super().__init__(parent)
		self.setWindowTitle("プレビューの操作方法")
		self.resize(620, 560)
		page = QWidget()
		grid = QGridLayout(page)
		grid.setHorizontalSpacing(20)
		grid.setVerticalSpacing(8)
		grid.setColumnStretch(1, 1)
		for title, rows in CONTROLS.items():
			head = QLabel(title)
			theme.paint(head, "color: {notice}; font-weight: bold; padding-top: 8px;")
			grid.addWidget(head, grid.rowCount(), 0, 1, 2)
			for keys, text in rows:
				row = grid.rowCount()
				grid.addWidget(QLabel(keys), row, 0, Qt.AlignmentFlag.AlignTop)
				grid.addWidget(QLabel(text, wordWrap=True), row, 1, Qt.AlignmentFlag.AlignTop)
		grid.setRowStretch(grid.rowCount(), 1)
		self.area = QScrollArea(widgetResizable=True)
		self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
		self.area.setWidget(page)
		box = QVBoxLayout(self)
		box.addWidget(self.area)


class IssueDialog(QDialog):
	"""検査の結果。選ぶと、その場所へ移る。"""

	LEVELS = {"error": "エラー", "warning": "警告", "info": "情報"}
	LIMIT = 500

	def __init__(self, parent, session, go):
		super().__init__(parent)
		self.session, self.go = session, go
		self.setWindowTitle("検査の結果")
		self.resize(620, 420)
		self.list = QListWidget()
		self.list.currentItemChanged.connect(lambda item: item and go(item.data(Qt.ItemDataRole.UserRole)))
		box = QVBoxLayout(self)
		box.addWidget(self.list)
		tips.put(self.list, "選ぶと、地図のその場所へ移る")
		session.checked.connect(self.load)
		self.load()

	def load(self):
		self.list.blockSignals(True)
		self.list.clear()
		order = list(self.LEVELS)
		for issue in sorted(self.session.issues, key=lambda i: order.index(i["level"]))[:self.LIMIT]:
			at = ",".join(map(str, issue["at"])) + (" " + PLACES.get(issue["place"], "") if "place" in issue else "") if "at" in issue else f"スロット {issue['slot']}" if "slot" in issue else ""
			item = QListWidgetItem(f"{self.LEVELS[issue['level']]}　{at}　{issue['message']}")
			item.setData(Qt.ItemDataRole.UserRole, issue)
			self.list.addItem(item)
		if len(self.session.issues) > self.LIMIT:
			self.list.addItem(QListWidgetItem(f"ほか {len(self.session.issues) - self.LIMIT} 件"))
		if not self.session.issues:
			self.list.addItem(QListWidgetItem("問題はありません"))
		self.list.blockSignals(False)
