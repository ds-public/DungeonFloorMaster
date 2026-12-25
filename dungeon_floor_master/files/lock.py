"""変更するコマンドを 1 つずつ実行するための、OS のファイルロック。"""

import contextlib
import time

from ..errors import ToolError
from . import STATE

try:
	import msvcrt
except ImportError:
	msvcrt = None
	import fcntl

SCREEN = "gui.lock"


def _acquire(handle):
	if msvcrt:
		handle.seek(0)
		msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
	else:
		fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release(handle):
	if msvcrt:
		handle.seek(0)
		msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
	else:
		fcntl.flock(handle, fcntl.LOCK_UN)


class Presence:
	"""画面を開いている間だけ持つ印。異常終了しても、OS が印を外す。"""

	def __init__(self, root):
		folder = root / STATE
		folder.mkdir(parents=True, exist_ok=True)
		self.handle = open(folder / SCREEN, "a+b")
		for i in range(10):
			try:
				_acquire(self.handle)
				return
			except OSError:
				# 印を調べているだけのコマンドとぶつかることがある
				time.sleep(.02)
		self.handle.close()
		raise ToolError("screen_open", "このプロジェクトは、別の画面で開いています。先に開いた画面を使ってください", str(root))

	def close(self):
		_release(self.handle)
		self.handle.close()


def screen(root):
	"""このプロジェクトを、画面で開いているか。"""
	path = root / STATE / SCREEN
	if not path.is_file():
		return False
	with open(path, "a+b") as handle:
		for i in range(3):
			try:
				_acquire(handle)
			except OSError:
				time.sleep(.02)
				continue
			_release(handle)
			return False
	return True


@contextlib.contextmanager
def exclusive(root, timeout=10.0):
	"""プロセスが異常終了しても、OS がロックを解放する。"""
	folder = root / STATE
	folder.mkdir(parents=True, exist_ok=True)
	with open(folder / "lock", "a+b") as handle:
		limit = time.monotonic() + timeout
		while True:
			try:
				_acquire(handle)
				break
			except OSError as e:
				if time.monotonic() >= limit:
					raise ToolError("busy", "別のコマンドが書き込み中です。終わってからやり直してください") from e
				time.sleep(0.05)
		try:
			yield
		finally:
			_release(handle)
