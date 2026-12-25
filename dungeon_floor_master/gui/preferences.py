"""画面の設定。すべてのプロジェクトに共通で、ツールのフォルダの .system に保存する。"""

from pathlib import Path

from PySide6.QtCore import QSettings

from ..system_folder import redirected, system_folder

NAME = "DungeonFloorMaster"


def former() -> QSettings:
	"""以前の保存先（利用者の設定フォルダ）。"""
	store = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, NAME, NAME)
	store.setFallbacksEnabled(False)
	return store


def preferences() -> QSettings:
	store = QSettings(str(system_folder() / "Settings.ini"), QSettings.Format.IniFormat)
	if not redirected():
		move(store, former())
	return store


def move(store: QSettings, old: QSettings) -> None:
	"""以前の設定を移し、書けたことを確かめてから元を消す。新しい側にある値を優先する。"""
	keys = old.allKeys()
	if keys:
		for key in keys:
			if not store.contains(key):
				store.setValue(key, old.value(key))
		store.sync()
		if store.status() != QSettings.Status.NoError or not Path(store.fileName()).is_file():
			return  # 書けなければ残し、次の起動でやり直す
		file = Path(old.fileName())
		old.clear()
		old.sync()
		try:
			file.unlink(missing_ok=True)
			file.parent.rmdir()
		except OSError:
			pass  # ほかのファイルがあれば、フォルダは残す
