"""ソフトウェアの情報とライセンス。"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QTabWidget, QVBoxLayout

from .. import __version__
from . import tips

ROOT = Path(__file__).resolve().parents[2]
ICON, ICON_SIZE = Path(__file__).with_name("dungeon_floor_master.png"), 96
NAME, AUTHOR, LICENSE, RIGHTS = "DungeonFloorMaster", "DS-Works", "MIT", "Copyright (c) 2026 DS-Works"
# 法的な効力を持つのは、英語の原文
FILES = (("日本語（参考訳）", "LICENSE.ja.txt"), ("English", "LICENSE.txt"))
TIPS = {"閉じる": "この画面を閉じる", "ライセンス全文": "ライセンスの全文を、日本語訳と英語の原文で表示する"}


class AboutDialog(QDialog):
	"""名称、版、制作、ライセンス。"""

	def __init__(self, parent):
		super().__init__(parent)
		self.setWindowTitle("このソフトウェアについて")
		icon, ratio = QLabel(), self.devicePixelRatioF()
		# 元の絵の画素をぼかさずに拡大する
		image = QPixmap(str(ICON)).scaled(round(ICON_SIZE * ratio), round(ICON_SIZE * ratio))
		image.setDevicePixelRatio(ratio)
		icon.setPixmap(image)
		name, version, rights = QLabel(NAME), QLabel(f"Version {__version__}"), QLabel(RIGHTS)
		name.setStyleSheet("font-size: 26px; font-weight: bold;")
		version.setStyleSheet("font-size: 14px;")
		rights.setEnabled(False)
		table = QGridLayout(horizontalSpacing=24, verticalSpacing=8)
		table.setColumnStretch(1, 1)
		for row, texts in enumerate((("制作", AUTHOR), ("ライセンス", LICENSE))):
			for column, text in enumerate(texts):
				table.addWidget(QLabel(text), row, column)
		text = QVBoxLayout(spacing=4)
		text.addWidget(name)
		text.addWidget(version)
		text.addSpacing(10)
		text.addWidget(QFrame(frameShape=QFrame.Shape.HLine, frameShadow=QFrame.Shadow.Sunken))
		text.addSpacing(10)
		text.addLayout(table)
		text.addSpacing(14)
		text.addWidget(rights)
		whole = QHBoxLayout(spacing=28)
		whole.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
		whole.addLayout(text, 1)
		buttons = QDialogButtonBox()
		buttons.addButton("閉じる", QDialogButtonBox.ButtonRole.AcceptRole).setDefault(True)
		self.full = buttons.addButton("ライセンス全文", QDialogButtonBox.ButtonRole.ActionRole)
		self.full.setAutoDefault(False)
		self.full.clicked.connect(lambda: LicenseDialog(self).exec())
		buttons.accepted.connect(self.accept)
		box = QVBoxLayout(self)
		box.setContentsMargins(28, 26, 28, 20)
		box.setSpacing(24)
		box.addLayout(whole)
		box.addWidget(buttons)
		# 大きさを変えても表示する内容は増えないため、固定する
		box.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
		tips.describe(self, TIPS)


class LicenseDialog(QDialog):
	"""ライセンスの全文を、言語ごとのタブで示す。"""

	def __init__(self, parent):
		super().__init__(parent)
		self.setWindowTitle(f"{LICENSE} ライセンス")
		self.resize(680, 520)
		self.tabs = QTabWidget()
		for label, name in FILES:
			try:
				text = (ROOT / name).read_text(encoding="utf-8")
			except (OSError, UnicodeDecodeError):
				text = f"ライセンスを読み込めません。\n{ROOT / name}"
			view = QPlainTextEdit(text, readOnly=True)
			tips.put(view, "ライセンスの全文")
			self.tabs.addTab(view, label)
		tips.describe_tabs(self.tabs.tabBar(), ("英語の原文を訳したもの。法的な効力は、英語の原文が持つ", "英語の原文"))
		buttons = QDialogButtonBox()
		buttons.addButton("閉じる", QDialogButtonBox.ButtonRole.RejectRole)
		buttons.rejected.connect(self.reject)
		box = QVBoxLayout(self)
		box.addWidget(self.tabs)
		box.addWidget(buttons)
		tips.describe(self, TIPS)
