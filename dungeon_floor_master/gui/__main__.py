"""画面の入口。"""

import argparse
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ..errors import ToolError
from ..files import STATE, project as projects
from . import placement, theme
from .preview import surface
from .session import Session
from .tips import Tips
from .window import MainWindow, ask_folder, create_project

ICON = Path(__file__).with_name("dungeon_floor_master.png")


def separate():
	"""タスクバーで Python と別のアプリとして扱わせ、窓のアイコンを表示させる。窓を作る前に呼ぶ。"""
	if sys.platform == "win32":
		import ctypes
		# 失敗しても Python のアイコンになるだけなので、結果は確かめない
		ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p("DungeonFloorMaster.Gui"))


def prepare(app, name=theme.DEFAULT):
	"""アイコンと配色を設定する。"""
	app.setStyle(theme.Style())
	# ダイアログにも同じアイコンが付くよう、アプリ全体に設定する
	app.setWindowIcon(QIcon(str(ICON)))
	theme.apply(name)


def find(given, recent):
	"""開くプロジェクト。指定、今のフォルダ、前回の順に探し、なければ人間に尋ねる。"""
	if given:
		return projects.find(given)
	for folder in (".", recent):
		try:
			if folder:
				return projects.find(folder)
		except ToolError:
			continue
	box = QMessageBox(QMessageBox.Icon.Question, "DungeonFloorMaster", "プロジェクトを開くか、新しく作ってください。")
	choose, make = box.addButton("開く…", QMessageBox.ButtonRole.AcceptRole), box.addButton("作る…", QMessageBox.ButtonRole.AcceptRole)
	box.addButton("やめる", QMessageBox.ButtonRole.RejectRole)
	box.exec()
	folder = ask_folder(None, "プロジェクトのフォルダ") if box.clickedButton() is choose else create_project(None) if box.clickedButton() is make else None
	return projects.find(folder) if folder else None


def chosen(settings):
	"""覚えているバックアップの間隔（分）。書き換えられて読めない値は None で、既定になる。"""
	text = settings.value("backup", "", str)
	return int(text) if text.isdecimal() else None


def main(argv=None):
	parser = argparse.ArgumentParser(prog="dfm-gui")
	parser.add_argument("folder", nargs="?", help="プロジェクトのフォルダ。dfm-gui.bat へドラッグしても渡せる")
	parser.add_argument("--project", help="プロジェクトのフォルダ")
	args = parser.parse_args(argv)
	surface()
	separate()
	app = QApplication(sys.argv[:1])
	settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "DungeonFloorMaster", "DungeonFloorMaster")
	prepare(app, settings.value("theme", theme.DEFAULT, str))
	Tips.enabled = settings.value("tips", True, bool)
	place = {}

	def report(kind, value, trace):
		"""コンソールのない起動でも、原因を残す。"""
		text = "".join(traceback.format_exception(kind, value, trace))
		if "root" in place:
			log = place["root"] / STATE / "gui.log"
			log.parent.mkdir(exist_ok=True)
			with open(log, "a", encoding="utf-8") as f:
				f.write(text + "\n")
		if sys.stderr:
			sys.stderr.write(text)
	sys.excepthook = report
	try:
		root = find(args.project or args.folder, settings.value("project"))
		if root is None:
			return 0
		place["root"] = Path(root)
		session = Session(root)
		session.guard(chosen(settings))
		session.start()
		session.follow = settings.value("follow", True, bool)
		window = MainWindow(session)
	except Exception as e:
		report(type(e), e, e.__traceback__)
		QMessageBox.critical(None, "DungeonFloorMaster", f"起動できません。\n{e.message if isinstance(e, ToolError) else e}" + (f"\n\n詳細は {STATE}/gui.log にあります。" if "root" in place else ""))
		return 1

	def recent(folder):
		place["root"] = Path(folder)
		settings.setValue("project", str(folder))
	window.recent = recent
	window.keep_theme = lambda name: settings.setValue("theme", name)
	window.keep_backup = lambda minutes: settings.setValue("backup", minutes)
	window.keep_follow = lambda on: settings.setValue("follow", on)
	window.keep_tips = lambda on: settings.setValue("tips", on)
	recent(session.root)
	placement.show(window, session.root)
	window.board.fit()
	# 窓を描いてから尋ねる
	QTimer.singleShot(0, window.offer)
	return app.exec()


if __name__ == "__main__":
	sys.exit(main())
