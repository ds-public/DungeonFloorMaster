"""AI の応答の終了時に、フックから画面の操作を戻す処理を確かめる。"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from dungeon_floor_master.files import work, working

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="バッチファイルを使う")


def hooks(name):
	"""設定にある {イベント: (コマンド, 制限時間)} を返す。"""
	found = {}
	for event, groups in json.loads((ROOT / name).read_text(encoding="utf-8"))["hooks"].items():
		(hook,) = [hook for group in groups for hook in group["hooks"]]
		found[event] = hook["command"], hook["timeout"]
	return found


CLAUDE = hooks(".claude/settings.json")


def bash():
	git = shutil.which("git")
	for folder in Path(git).resolve().parents if git else ():
		if (folder / "bin" / "bash.exe").is_file():
			return str(folder / "bin" / "bash.exe")
	pytest.skip("Git Bash がない")


@pytest.fixture
def system(tmp_path, monkeypatch):
	"""控えと記録を、利用者が使っているものと分ける。"""
	folder = tmp_path / "system"
	monkeypatch.setenv("DFM_SYSTEM", str(folder))
	monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
	return folder


@pytest.fixture
def projects(tmp_path, system):
	"""AI が作業を始めたままの、2 つのプロジェクト。"""
	roots = [tmp_path / "一つ目 #1", tmp_path / "二つ目"]
	for root in roots:
		root.mkdir()
		work.begin(root, "作業中")
	return roots


def state(root):
	return work.read(root)["state"]


def check(result, system, roots, caller):
	assert result.returncode == 0, result.stderr
	# AI のアプリが、結果として読むことがある
	assert result.stdout == b""
	assert [state(root) for root in roots] == ["idle", "idle"]
	assert working.roots() == []
	lines = (system / "end_work.log").read_text(encoding="utf-8").splitlines()
	assert len(lines) == 2 and all(f" {caller} " in line and line.endswith(" OK") for line in lines)


@pytest.mark.parametrize("event", CLAUDE)
def test_claude_hooks(system, projects, monkeypatch, tmp_path, event):
	monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(ROOT))
	command, timeout = CLAUDE[event]
	result = subprocess.run([bash(), "-c", command], cwd=tmp_path, input=b"{}", capture_output=True, timeout=timeout)
	check(result, system, projects, f"claude {event}")


def test_events():
	"""応答の終了、API のエラーによる中断、セッションの終了を扱う。"""
	assert set(CLAUDE) == {"Stop", "StopFailure", "SessionEnd"}


def test_working_projects(projects):
	"""終えたプロジェクトと、なくなったプロジェクトは、控えに残さない。"""
	first, second = projects
	assert set(working.roots()) == {first.resolve(), second.resolve()}
	root = first
	work.end(root)
	assert working.roots() == [second.resolve()]
	shutil.rmtree(second)
	assert working.roots() == [] and not list(working.folder().iterdir())


def test_failure_is_reported(system, projects):
	"""1 つで失敗しても、ほかは戻す。AI に続けさせる意味になる 2 は返さない。"""
	broken, other = projects
	path = work.path(broken)
	# 書き換えられないファイルにする
	path.chmod(0o444)
	result = subprocess.run([str(ROOT / "tools" / "end_work.bat"), "claude", "Stop"], capture_output=True)
	path.chmod(0o644)
	assert result.returncode == 1 and result.stdout == b"" and result.stderr
	assert state(other) == "idle"
	lines = (system / "end_work.log").read_text(encoding="utf-8").splitlines()
	assert sorted(line.endswith(" OK") for line in lines) == [False, True]
