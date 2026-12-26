"""「プロジェクト設定」の中身のうち、名前と説明、パーツセット、エフェクト。どれも、すべてのフロアに関わる。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from ..files import about, lock, project as projects, work
from ..floor import fields
from . import start, theme, tips
from .dialogs import ask, ask_set


def _notice(color):
	label = QLabel("", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
	theme.paint(label, f"color: {{{color}}};")
	return label


class AboutPanel(QWidget):
	"""プロジェクトの名前と説明、置物の最大数。名前と説明は管理ファイルにあり、変更の履歴に含まれないため、決めたときに直ちに保存する。"""

	described = Signal()

	def __init__(self, session):
		super().__init__()
		self.session, self.known, self.broken = session, None, ""
		self.name = QLineEdit(maxLength=fields.NAME_LIMIT)
		self.memo = QPlainTextEdit(placeholderText="省略できます", tabChangesFocus=True)
		self.memo.setFixedHeight(140)
		self.most, self.notice, note = QLabel(""), _notice("bad"), _notice("weak")
		note.setText("名前と説明は、「設定する」を押すと、直ちに保存します。元に戻す（Ctrl+Z）と「履歴」では戻せません。")
		self.apply = QPushButton("設定する", clicked=self.describe)
		line = QHBoxLayout()
		line.addStretch()
		line.addWidget(self.apply)
		box, form = QVBoxLayout(self), QFormLayout()
		box.addLayout(form)
		box.addStretch()
		form.addRow("プロジェクト名", self.name)
		form.addRow("説明", self.memo)
		form.addRow(note)
		form.addRow(self.notice)
		form.addRow(line)
		form.addRow("置物の最大数（1 グリッド）", self.most)
		tips.describe(self, tips.ABOUT, fields=tips.PROJECT_FIELDS)
		self.name.textChanged.connect(self._check)
		self.memo.textChanged.connect(self._check)
		session.projectChanged.connect(self.load)
		session.workChanged.connect(self._check)

	def showEvent(self, event):
		super().showEvent(event)
		self.load()

	def load(self):
		"""保存されている内容を示す。前に読んだときから変わっていなければ、入力の途中の文字を残す。"""
		if not self.isVisible():
			return
		project = self.session.project
		self.most.setText(f"{project.crowd}　（作った後は変えられません）")
		try:
			found, self.broken = (project.root, project.name, about.read(project.root).get("memo", "")), ""
		except start.ERRORS as e:
			found, self.broken = (project.root, "", ""), start.message(e)
		if found != self.known:
			self.known = found
			self.name.setText(found[1])
			self.memo.setPlainText(found[2])
		self._check()

	def _values(self):
		return self.name.text().strip(), self.memo.toPlainText().strip()

	def _check(self):
		text = self.broken or (start.problem(self.name.text(), self.memo.toPlainText()) if self.known else "")
		self.notice.setText(text)
		usable = not self.session.locked and not self.broken
		self.name.setEnabled(usable)
		self.memo.setEnabled(usable)
		self.apply.setEnabled(usable and not text and self.known is not None and self._values() != self.known[1:])

	def describe(self):
		name, memo = self._values()
		try:
			project = projects.Project(self.session.root)
			with lock.exclusive(project.root):
				work.idle(project.root)
				project.describe(name=name, memo=memo)
		except start.ERRORS as e:
			self.notice.setText(f"名前と説明を設定できません\n{start.message(e)}")
			return
		self.load()
		self.described.emit()


class _ListPanel(QWidget):
	"""登録の一覧と、選んでいるものへの操作。変更は、保存するまで未保存とし、元に戻せる。"""

	key, name, texts, note = "", "", {}, ""

	def __init__(self, session):
		super().__init__()
		self.session, self.root = session, None
		self.list, self.error, note = QListWidget(wordWrap=True), _notice("bad"), _notice("weak")
		note.setText(self.note)
		self.buttons = {text: QPushButton(text, clicked=lambda _=False, run=run: self._run(run)) for text, run in self.actions()}
		line = QHBoxLayout()
		for button in self.buttons.values():
			line.addWidget(button)
		line.addStretch()
		box = QVBoxLayout(self)
		box.addWidget(note)
		box.addWidget(self.list, 1)
		box.addWidget(self.error)
		box.addLayout(line)
		tips.describe(self, self.texts)
		self.list.currentRowChanged.connect(self._check)
		session.projectChanged.connect(self.load)
		session.workChanged.connect(self._check)
		self._check()

	def showEvent(self, event):
		super().showEvent(event)
		self.load()

	def load(self):
		"""一覧を作り直す。選んでいるものは、残っていれば選び直す。"""
		if not self.isVisible():
			return
		if self.root != self.session.root:
			self.root = self.session.root
			self.error.clear()
		chosen = (self.current() or {}).get(self.name)
		self.list.clear()
		for value in self.session.project.settings[self.key]:
			item = QListWidgetItem(self.text(value))
			item.setData(Qt.ItemDataRole.UserRole, value)
			self.list.addItem(item)
			if value[self.name] == chosen:
				self.list.setCurrentItem(item)
		self._check()

	def current(self):
		return self.list.currentItem().data(Qt.ItemDataRole.UserRole) if self.list.currentItem() else None

	def _check(self, *_):
		for text, button in self.buttons.items():
			button.setEnabled(not self.session.locked and (text == "登録…" or self.current() is not None))

	def _run(self, action):
		self.error.clear()
		self.session.error = None
		action()
		if self.session.error:
			self.error.setText(self.session.error.message)


class SetPanel(_ListPanel):
	"""登録済みのパーツセットの場所。登録は、フロアを作るときに行う。"""

	key, name, texts = "partSets", "name", tips.SETS
	note = "フロアで使うパーツセットの一覧です。フロアを作るときに登録されます。フロアで使うものを変えるときは、「フロア設定」を使います。"

	def actions(self):
		return ("場所の変更…", self._move), ("登録の解除", self._remove)

	def text(self, value):
		return f"{value['name']}" + ("" if self.session.project.parts.sets[value["name"]] is not None else "　（読めません）") + f"\n{value['path']}"

	def _move(self):
		name, path = self.current()["name"], ask_set(self, self.session.project)
		if path:
			self.session.command("project", "set-path", name, path)

	def _remove(self):
		self.session.command("project", "remove-set", self.current()["name"])


class EffectPanel(_ListPanel):
	"""ゲーム側で表示するエフェクトの登録。"""

	key, name, texts = "effects", "id", tips.EFFECTS
	note = "ゲーム側で表示するエフェクトの一覧です。プレビューには、大きさの枠と名前だけを示します。"

	def actions(self):
		return ("登録…", self._add), ("変更…", self._set), ("登録の解除", self._remove)

	def text(self, value):
		return f"{value['id']}　{value['name']}　{'×'.join(f'{v:g}' for v in value['size'])} m" + (f"\n{value['memo']}" if value.get("memo") else "")

	def _ask(self, word, id, old):
		name = ask(self, "エフェクト", "表示する名前", old["name"])
		memo = None if name is None else ask(self, "エフェクト", "説明", old.get("memo", ""))
		size = None if memo is None else ask(self, "エフェクト", "目印の大きさ（幅,高さ,奥行き。m）", ",".join(map(str, old["size"])))
		if size is not None:
			self.session.command("project", "effect", word, id, f"--name={name or id}", f"--memo={memo}", f"--size={size}")

	def _add(self):
		id = ask(self, "エフェクト", "識別名")
		if id:
			self._ask("add", id, {"name": id, "size": [1, 1, 1]})

	def _set(self):
		self._ask("set", self.current()["id"], self.current())

	def _remove(self):
		self.session.command("project", "effect", "remove", self.current()["id"])
