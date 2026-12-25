"""未保存の変更のバックアップ。異常終了に備えて、画面が一定の間隔で 1 つだけ残す。

最後に保存した後の変更（変わったファイルの全文。消したファイルは null）だけを残す。その後に保存されていたら、使わない。
"""

import datetime
import time

from ..errors import ToolError
from . import STATE, jsonio, project as projects

NAME = "backup.json"
KIND = {"type": "dungeonFloorBackup", "formatVersion": 1}


def path(root):
	return root / STATE / NAME


def write(root, pending):
	files = {p.relative_to(root).as_posix(): None if data is None else data.decode("utf-8") for p, data in pending.items()}
	jsonio.commit({path(root): jsonio.dumps({**KIND, "time": time.time(), "files": files}).encode("utf-8")})


def drop(root):
	path(root).unlink(missing_ok=True)


def read(root):
	"""(日時, {パス: バイト列})。ないか、壊れていれば None。"""
	if not path(root).is_file():
		return None
	try:
		value = jsonio.load(path(root))
		if not isinstance(value, dict) or {k: value.get(k) for k in KIND} != KIND:
			return None
		at, files = datetime.datetime.fromtimestamp(value["time"]), {}
		for name, text in value["files"].items():
			place = root / name
			# 書き換えられたバックアップから、制作データのほかに触れない
			known = place.name == projects.INDEX or place.parent.name == projects.FLOORS and place.name.endswith(projects.SUFFIX)
			if not known or ".." in place.parts or not place.is_relative_to(root):
				return None
			files[place] = None if text is None else text.encode("utf-8")
		return at, files
	except (ToolError, KeyError, TypeError, ValueError, AttributeError, OSError, OverflowError):
		return None


def newer(root, paths):
	"""paths を最後に保存した後のバックアップを、(日時, 最後に保存した日時, 内容) で返す。なければ None。"""
	found = read(root)
	if not found:
		return None
	last = max((p.stat().st_mtime for p in paths if p.is_file()), default=0)
	return (found[0], datetime.datetime.fromtimestamp(last), found[1]) if last < found[0].timestamp() and found[1] else None
