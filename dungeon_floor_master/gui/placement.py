"""ウィンドウの位置と大きさ。画面の外に出さず、次の起動で復元する。DungeonModelMaster と同じ決まりとする。"""

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from ..errors import ToolError
from ..files import STATE, jsonio

LEFT, MIDDLE, RIGHT = 230, 1100, 270		# 左、中央、右の領域の、始めの幅
# 既定の大きさ（枠を含む実際の画素数）
DEFAULT = (1600, 900)
VERSION = 2		# 1 は、右の領域を 460 画素より縮められなかったときの記録


def path(root):
	return root / STATE / "window.json"


def fit(rect, area):
	"""rect を area に収める。大きすぎる場合は縮める。"""
	w, h = min(rect.width(), area.width()), min(rect.height(), area.height())
	x = min(max(rect.x(), area.x()), area.x() + area.width() - w)
	y = min(max(rect.y(), area.y()), area.y() + area.height() - h)
	return QRect(x, y, w, h)


def initial(area, ratio):
	"""既定の大きさで、画面の中央に置く。Qt の座標は拡大率で割った値になる。"""
	w, h = round(DEFAULT[0] / ratio), round(DEFAULT[1] / ratio)
	return fit(QRect(area.x() + (area.width() - w) // 2, area.y() + (area.height() - h) // 2, w, h), area)


def load(root):
	"""(枠を含む位置と大きさ, 最大化, 区切りの位置, 表示の選択)。記録がないか壊れていれば None。"""
	try:
		value = jsonio.load(path(root))
		numbers = [value[k] for k in ("x", "y", "width", "height")]
		split, look = value.get("split", []), value.get("look", {})
		if all(type(n) is int and abs(n) < 100000 for n in numbers) and min(numbers[2:]) > 0 and all(type(n) is int and n >= 0 for n in split):
			look = look if isinstance(look, dict) else {}
			if value.get("formatVersion") == 1:
				_narrow(split, look)
			return QRect(*numbers), value.get("maximized") is True, split, look
	except (ToolError, KeyError, TypeError, AttributeError):
		pass
	return None


def _narrow(split, look):
	"""前の版の、広すぎる右の領域を、今の始めの幅に縮める。空いた分は、地図に使う。"""
	spare = split[2] - RIGHT if len(split) == 3 else 0
	if spare > 0:
		split[1:] = split[1] + spare, RIGHT
		halves = look.get("halves")
		if isinstance(halves, list) and len(halves) == 2 and all(type(n) is int for n in halves):
			halves[0] += spare


def save(root, rect, maximized, split, look=None):
	value = {"type": "dungeonFloorWindow", "formatVersion": VERSION, "x": rect.x(), "y": rect.y(), "width": rect.width(), "height": rect.height(), "maximized": maximized, "split": split, "look": look or {}}
	jsonio.commit({path(root): jsonio.dumps(value).encode("utf-8")})


def screen_of(rect):
	"""最も広く重なる画面。外した画面の位置が残っている場合は、主画面とする。"""
	def overlap(screen):
		part = screen.availableGeometry().intersected(rect)
		return max(0, part.width()) * max(0, part.height())
	best = max(QApplication.screens(), key=overlap)
	return best if overlap(best) else QApplication.primaryScreen()


def _margins(window):
	outer, inner = window.frameGeometry(), window.geometry()
	return inner.x() - outer.x(), inner.y() - outer.y(), outer.right() - inner.right(), outer.bottom() - inner.bottom()


def _apply(window, rect):
	left, top, right, bottom = _margins(window)
	window.setGeometry(rect.adjusted(left, top, -right, -bottom))


def show(window, root):
	"""記録した位置と大きさで表示する。"""
	found = load(root)
	if found:
		rect, maximized, split, look = found
		rect = fit(rect, screen_of(rect).availableGeometry())
		if len(split) == window.split.count():
			window.set_widths(split)
		window.restore(look)
	else:
		screen = QApplication.primaryScreen()
		rect, maximized = initial(screen.availableGeometry(), screen.devicePixelRatio()), False
	window.winId()
	_apply(window, rect)
	window.show()
	# 枠の太さは表示するまで確定しないことがある
	_apply(window, rect)
	window.frame = _margins(window)
	if maximized:
		window.showMaximized()


def remember(window, root):
	"""閉じるときに呼ぶ。最大化や最小化の間は、元の大きさを残す。"""
	if not hasattr(window, "frame"):
		return
	special = window.isMaximized() or window.isMinimized()
	# 最大化中は枠の太さが変わるため、表示したときのものを使う
	left, top, right, bottom = window.frame if special else _margins(window)
	inner = window.normalGeometry() if special else window.geometry()
	save(root, inner.adjusted(-left, -top, right, bottom), window.isMaximized(), window.widths(), window.look())
