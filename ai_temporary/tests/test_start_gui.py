"""プロジェクトの管理ファイルと、選択画面。"""

import datetime
import json
import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from conftest import enter_set  # noqa: E402
from test_gui import app  # noqa: E402, F401

from dungeon_floor_master.errors import ToolError  # noqa: E402
from dungeon_floor_master.files import about, history, lock, project as projects, work  # noqa: E402
from dungeon_floor_master.gui import __main__ as entry, start, tips, window as windows  # noqa: E402
from dungeon_floor_master.gui.preferences import preferences  # noqa: E402

OLD = "2026-01-02T03:04:05Z"


@pytest.fixture
def make(tmp_path, raw):
	def run(folder, *args):
		code, out = raw("project", "new", tmp_path / folder, *args)
		assert code == 0, out
		work.end(tmp_path / folder)		# コマンドで作ると、AI の作業中になる
		start.remember(tmp_path / folder)
		return tmp_path / folder
	return run


@pytest.fixture
def dialog(app):  # noqa: F811
	made = []

	def run(**options):
		made.append(start.Start(start.existing(), **options))
		return made[-1]
	yield run
	for box in made:
		box.close()


def age(root):
	"""保存した日時を古くし、次の保存で変わったことを調べられるようにする。"""
	path = about.path(root)
	path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "savedAt": OLD}), encoding="utf-8")


#-----------------------------------------------------------
# 管理ファイル


def test_name_of_the_file(make):
	root = make("Game", "--name", "森", "--memo", "説明")
	assert about.path(root) == root / "Game.dfm.json"
	assert {k: v for k, v in about.read(root).items() if k != "savedAt"} == {"name": "森", "memo": "説明"}
	assert "name" not in projects.Project(root).settings
	moved = root.rename(root.with_name("Renamed"))
	assert about.path(moved).name == "Game.dfm.json" and projects.Project(moved).name == "森"
	shutil.copy(moved / "Game.dfm.json", moved / "Other.dfm.json")
	with pytest.raises(ToolError, match="複数"):
		about.path(moved)
	(moved / "Other.dfm.json").rename(moved / "Renamed.dfm.json")
	assert about.path(moved).name == "Renamed.dfm.json"


def test_every_save_leaves_the_time(make, raw, parts):
	root = make("Game", "--name", "森")
	enter_set(root, parts)
	age(root)
	assert raw("--project", root, "floor", "new", "a", "--set", "test_set", "--size", "4,4", "--dry-run")[0] == 0 and about.read(root)["savedAt"] == OLD
	code, out = raw("--project", root, "floor", "new", "a", "--set", "test_set", "--size", "4,4")
	assert code == 0 and about.read(root)["savedAt"] > OLD and about.read(root)["name"] == "森"
	assert all(p.startswith(("DungeonFloors.json", "Floors/")) for p in history.scan(projects.Project(root)))
	# 壊れた管理ファイルは上書きせず、保存全体をやめる
	about.path(root).write_text("{", encoding="utf-8")
	before = history.scan(projects.Project(root))
	code, out = raw("--project", root, "floor", "new", "b", "--set", "test_set", "--size", "4,4")
	assert code == 1 and out["errors"][0]["code"] == "json_invalid"
	assert history.scan(projects.Project(root)) == before and about.path(root).read_text(encoding="utf-8") == "{"


def test_former_project(make, raw):
	"""以前の版の、設定に書いた名前を引き継ぐ。"""
	root = make("Game")
	about.path(root).unlink()
	index = root / projects.FOLDER / projects.INDEX
	index.write_text(json.dumps({**json.loads(index.read_text(encoding="utf-8")), "name": "以前の名前"}), encoding="utf-8")
	assert projects.Project(root).name == start.examine(root).name == "以前の名前"
	assert abs(start.examine(root).saved.timestamp() - index.stat().st_mtime) < 1
	assert raw("--project", root, "project", "preview", "--fov", "70")[0] == 0
	assert about.read(root)["name"] == projects.Project(root).name == "以前の名前"
	assert "name" not in projects.Project(root).settings


def test_commands(make, raw):
	root = make("Game", "--name", "森", "--memo", "説明")
	assert raw("--project", root, "project", "describe", "--name", "川")[1]["data"] == {"name": "川", "memo": "説明"}
	assert raw("--project", root, "project", "describe", "--memo", "")[1]["data"] == {"name": "川", "memo": ""}
	for wrong in ([], ["--name", ""], ["--name", " a"], ["--memo", "あ" * 1001]):
		assert raw("--project", root, "project", "describe", *wrong)[0] != 0, wrong
	assert raw("--project", root, "list")[1]["data"]["project"] == "川"
	code, _ = raw("project", "new", root.with_name("bad"), "--name", " a")
	assert code == 1 and not (root.with_name("bad") / projects.FOLDER).exists()


#-----------------------------------------------------------
# 一覧


def test_list_keeps_only_usable_projects(make):
	good, gone, empty, broken = (make(n) for n in ("good", "gone", "empty", "broken"))
	shutil.rmtree(gone)
	shutil.rmtree(empty / projects.FOLDER)
	about.path(broken).write_text("{", encoding="utf-8")
	away = next(f"{c}:\\Game" for c in "QRSTUVWXYZ" if not Path(f"{c}:\\").exists())
	start.keep([away, *start.recent()])
	assert start.existing() == start.recent() == [away, str(good)]
	preferences().setValue(start.RECENT, "{")
	assert start.recent() == []
	# 以前の版が覚えた、最後のプロジェクトを引き継ぐ
	preferences().remove(start.RECENT)
	preferences().setValue("project", str(good))
	assert start.recent() == [str(good)]


def test_rows_and_rename(make, dialog, monkeypatch):
	one, two = make("one", "--name", "一", "--memo", "最初の行\n<b>次</b>"), make("two", "--name", "二", "--memo", "\n".join(map(str, range(20))))
	box = dialog()
	assert not any(action.icon().isNull() for action in box.menu(box.rows.item(0)).actions())
	rows = [box.rows.item(i) for i in range(2)]
	assert [r.data(start.PARTS)[0] for r in rows] == ["二", "一"] and box.path == str(two)
	assert rows[1].toolTip() == "最初の行\n<b>次</b>" and rows[0].toolTip().count("\n") == start.MEMO_LINES

	def fill(opened):
		assert tips.missing(opened) == []
		for wrong in (" ", "a/b"):
			opened.name.setText(wrong)
			assert not opened.accept_button.isEnabled()
		opened.name.setText("新しい名前")
		opened.memo.setPlainText("新しい説明")
		assert opened.accept_button.isEnabled()
		return True
	monkeypatch.setattr(start.Describe, "exec", fill)
	box.rename(str(one))
	assert (about.read(one)["name"], about.read(one)["memo"], box.path) == ("新しい名前", "新しい説明", str(one))
	# AI の作業中は変えられない
	work.begin(one, "作業")
	box.rename(str(one))
	assert "AI が作業中" in box.notice.text()
	box.remove(str(one))
	assert start.recent() == [str(two)] and one.is_dir()


def test_create_and_browse(make, dialog, tmp_path, monkeypatch):
	make("one")
	box = dialog()

	def fill(opened):
		opened.name.setText("-新作")
		for folder in ("日本語", "con", "one", ""):
			opened.folder.setText(folder)
			assert not opened.accept_button.isEnabled()
		opened.folder.setText("New_1")
		opened.memo.setPlainText("--説明")
		assert opened.accept_button.isEnabled() and not hasattr(opened, "parts") and not (tmp_path / "New_1").exists()
		opened.most.setValue(8)
		opened.finish()
		return opened.result()
	monkeypatch.setattr(start.NewProject, "exec", fill)
	monkeypatch.setattr(start.FileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
	box.create()
	made = tmp_path / "New_1"
	project = projects.Project(made)
	assert (box.path, project.crowd, project.name, about.read(made)["memo"], len(project.settings["partSets"])) == (str(made), 8, "-新作", "--説明", 0)
	for file in ("New_1.dfm.json", "DungeonFloors/DungeonFloors.json"):
		box.path = None
		monkeypatch.setattr(start.FileDialog, "getOpenFileName", lambda *a, file=file: (str(made / file), ""))
		box.browse()
		assert box.path == str(made)
	shutil.rmtree(made / projects.FOLDER)
	box.path = None
	box.browse()
	assert box.path is None and "開けません" in box.notice.text()


#-----------------------------------------------------------
# 起動と切り替え


def test_begin(app, make, monkeypatch):  # noqa: F811
	one, two = make("one"), make("two")
	asked, answers = [], []

	def choose(parent=None, notice="", opened=None):
		asked.append(notice)
		return answers.pop(0)
	monkeypatch.setattr(start, "choose", choose)
	answers[:] = [None]
	assert entry.begin(None, None) is None and asked == [""]
	preferences().setValue(start.AUTO, True)
	session = entry.begin(None, 5)
	assert session.root == two and session.minutes == 5 and len(asked) == 1
	# 自動で開けなければ、理由を添えて選び直す
	answers[:] = [str(one)]
	other = entry.begin(None, None)
	assert other.root == one and "別の画面で開いています" in asked[-1]
	session.close()
	other.close()
	with pytest.raises(ToolError):
		entry.begin(str(one.with_name("none")), None)


def test_open_project(app, make, monkeypatch):  # noqa: F811
	one, two = make("one", "--name", "一"), make("two", "--name", "二")
	session = entry.begin(str(one), None)
	gui = windows.MainWindow(session)
	remembered = []
	gui.recent = remembered.append
	try:
		def act(box):
			assert "開いています" in box.rows.item(1).data(start.PARTS)[0]
			with monkeypatch.context() as patch:
				patch.setattr(start.Describe, "exec", lambda self: self.name.setText("改名") or True)
				box.rename(str(one))
			assert not session.dirty
			box.path = str(two)
			return True
		monkeypatch.setattr(start.Start, "exec", act)
		monkeypatch.setattr(gui, "settle", lambda: False)
		gui.open_project()
		assert session.root == one and "改名" in gui.windowTitle() and remembered == []
		monkeypatch.undo()
		monkeypatch.setattr(start, "choose", lambda *a, **k: str(two))
		gui.open_project()
		assert session.root == two and "二" in gui.windowTitle() and remembered == [two]
		assert not lock.screen(one) and lock.screen(two)
	finally:
		gui.close()
