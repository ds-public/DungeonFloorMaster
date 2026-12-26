"""AI が作業しているプロジェクトの控え。AI の応答が終わったときに、作業を終える対象を知るために使う。

作業状態はプロジェクトごとに置くため、ツールのフォルダからは、どこで作業しているか分からない。
1 つのプロジェクトにつき 1 つのファイルとし、同時に動くコマンドが互いの控えを消さないようにする。
"""

import contextlib
import hashlib
from pathlib import Path

from ..system_folder import system_folder


def folder():
	return system_folder() / "working"


def _path(root):
	return folder() / hashlib.sha256(str(root).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def mark(root):
	"""作業を始めたことを残す。残せなくても、作業は続ける。"""
	root = Path(root).resolve()
	with contextlib.suppress(OSError):
		path = _path(root)
		if not path.exists():
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_text(str(root), encoding="utf-8", errors="surrogatepass")


def unmark(root):
	with contextlib.suppress(OSError):
		_path(Path(root).resolve()).unlink(missing_ok=True)


def roots():
	"""控えのあるプロジェクトを返す。なくなったフォルダの控えは片付ける。"""
	found = []
	for path in sorted(folder().glob("*")):
		with contextlib.suppress(OSError, ValueError):
			root = Path(path.read_text(encoding="utf-8", errors="surrogatepass"))
			if root.is_dir():
				found.append(root)
			else:
				path.unlink()
	return found
