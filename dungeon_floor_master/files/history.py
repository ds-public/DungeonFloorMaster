"""変更の履歴。変更のたびに、フロアと設定の状態を番号付きで残す。

内容は objects に、照合値の名前で圧縮して 1 つずつ置く。元に戻す操作とやり直す操作も履歴に加え、
undo と redo に対象の番号を書く。
"""

import re
import zlib

from ..errors import ToolError
from . import STATE, jsonio
from .project import FLOORS, INDEX, SUFFIX, digest

LIMIT = 200


def folder(project):
	return project.root / STATE / "history"


def _object(project, key):
	return folder(project) / "objects" / key


def scan(project):
	"""今の状態。{DungeonFloors からの相対パス: 内容}。"""
	paths = [project.data / INDEX, *sorted((project.data / FLOORS).glob("*" + SUFFIX))]
	return {p.relative_to(project.data).as_posix(): p.read_bytes() for p in paths if p.is_file()}


def numbers(project):
	return sorted(int(p.stem) for p in folder(project).glob("*.json") if re.fullmatch(r"\d{6}", p.stem))


def load(project, number):
	path = folder(project) / f"{number:06d}.json"
	if not path.is_file():
		raise ToolError("not_found", f"履歴 {number} はありません")
	value = jsonio.load(path, f"履歴 {number}")
	if not isinstance(value, dict) or not isinstance(value.get("files"), dict) or not isinstance(value.get("changes"), list):
		raise ToolError("history_invalid", f"履歴 {number} を読めません")
	return value


def content(project, key):
	"""照合値から内容を取り出す。"""
	try:
		data = zlib.decompress(_object(project, key).read_bytes())
	except (OSError, zlib.error) as e:
		raise ToolError("history_invalid", "履歴の内容を読めません", key) from e
	if digest(data) != key:
		raise ToolError("history_invalid", "履歴の内容が壊れています", key)
	return data


def record(project, before, after, command, source, work, time, **marks):
	"""変更があれば履歴に加え、番号を返す。"""
	old, new = ({k: digest(v) for k, v in files.items()} for files in (before, after))
	changes = [{"path": p, "before": old.get(p), "after": new.get(p)} for p in sorted({*old, *new}) if old.get(p) != new.get(p)]
	if not changes:
		return None
	known = numbers(project)
	number = (known or [0])[-1] + 1
	contents = {key: files[p] for files, keys in ((before, old), (after, new)) for p, key in keys.items()}
	out = {_object(project, k): zlib.compress(v) for k, v in contents.items() if not _object(project, k).is_file()}
	entry = {"type": "dungeonFloorHistory", "formatVersion": 1, "number": number, "time": time, "command": command, "source": source, "work": work, **marks, "changes": changes, "files": new}
	out[folder(project) / f"{number:06d}.json"] = jsonio.dumps(entry).encode("utf-8")
	jsonio.commit(out)
	if len(known) + 1 > LIMIT:
		_prune(project)
	return number


def _prune(project):
	"""古い履歴と、どこからも使われなくなった内容を消す。"""
	known = numbers(project)
	kept = set()
	for number in known[-LIMIT:]:
		value = load(project, number)
		kept |= {*value["files"].values(), *(c["before"] for c in value["changes"])}
	for number in known[:-LIMIT]:
		(folder(project) / f"{number:06d}.json").unlink()
	for path in (folder(project) / "objects").iterdir():
		if re.fullmatch(r"[0-9a-f]{64}", path.name) and path.name not in kept:
			path.unlink()


def catch_up(project, current, time):
	"""本ツールの外で変わっていたら、その変更も 1 つの履歴として残す。"""
	last = numbers(project)[-1:]
	if not last:
		return None
	old = load(project, last[0])["files"]
	if old == {k: digest(v) for k, v in current.items()}:
		return None
	return record(project, {k: content(project, v) for k, v in old.items()}, current, None, "outside", None, time)


def stacks(project):
	"""元に戻せる番号と、やり直せる番号。どちらも、最後のものが次の対象になる。"""
	undo, redo = [], []
	for number in numbers(project):
		value = load(project, number)
		if "undo" in value:
			if undo and undo[-1] == value["undo"]:
				undo.pop()
			redo.append(value["undo"])
		elif "redo" in value:
			if redo and redo[-1] == value["redo"]:
				redo.pop()
			undo.append(value["redo"])
		else:
			undo.append(number)
			redo = []
	return undo, redo


def draft(project, files):
	"""{相対パス: 照合値か None} を、変更の下書きにする。"""
	if files.get(INDEX, "") is None:
		raise ToolError("history_empty", "プロジェクトを作る前の状態には戻せません")
	for name, key in files.items():
		path = project.data / name
		if path.is_file():
			project.read(path)
		project.pending[path] = None if key is None else content(project, key)


def before(project, number):
	"""その変更の直前の状態にするための、{相対パス: 照合値か None}。今あって、その時なかったものは None。"""
	entry = load(project, number)
	files = {**entry["files"], **{c["path"]: c["before"] for c in entry["changes"]}}
	return {**{k: None for k in scan(project)}, **files}
