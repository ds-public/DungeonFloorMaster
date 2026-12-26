"""プレビューの中での移動。画面に依存しない。"""

from ..floor import model

# 扉板の正面は、境界の南か東を向く。北か西を向いて開けるときは正面からで 1、逆は裏からで -1 とする
SIDES = {"north": 1, "west": 1, "south": -1, "east": -1}
WAYS = {"forward": 0, "right": 1, "back": 2, "left": 3}


def doors(view, places):
	"""扉を開けたグリッドと向きの (x, y, 場所) の一覧から、境界 → 開けた側（1 か -1）を作る。"""
	return {view.edge(x, y, face): SIDES[face] for x, y, face in places}


def places(view, opened):
	"""doors の逆。"""
	out = []
	for (x, y, face), side in opened.items():
		to = None if SIDES[face] == side else view.floor.neighbour(x, y, face)
		out.append((*to, model.OPPOSITE[face]) if to else (x, y, face))
	return sorted(out)


def facing(view, cell, edge):
	"""cell から見て奥へ開くときの、開けた側。"""
	(x, y), (ex, ey, face) = cell, edge
	near = {"north": y <= ey, "south": y < ey, "west": x >= ex, "east": x > ex}[face]
	return 1 if near else -1


class Walker:
	"""cell は、loop で端を越えても続きの座標になる。フロアの中の座標は at で得る。

	opened は、開いた扉の境界 → 開けた側。閉じるまで変えず、通り抜けても、扉の開いた向きを保つ。
	"""

	def __init__(self, view, cell, facing="north", ghost=False, opened=()):
		self.view, self.cell, self.facing, self.ghost = view, tuple(cell), facing, ghost
		self.opened = doors(view, opened)

	@property
	def at(self):
		floor, (x, y) = self.view.floor, self.cell
		return x % floor.width if floor.loop["x"] else x, y % floor.height if floor.loop["y"] else y

	def turn(self, steps):
		"""右へ 90 度単位で向きを変える。"""
		self.facing = model.WALLS[(model.WALLS.index(self.facing) + steps) % 4]

	def go(self, way):
		"""1 グリッド動く。moved、door（扉が閉じている）、blocked のどれかを返す。"""
		face = model.WALLS[(model.WALLS.index(self.facing) + WAYS[way]) % 4]
		if self.view.move(*self.at, face, self.ghost) is None:
			return "blocked"
		if not self.ghost and self.view.door(*self.at, face) and self.view.edge(*self.at, face) not in self.opened:
			return "door"
		dx, dy = model.step(face)
		self.cell = self.cell[0] + dx, self.cell[1] + dy
		return "moved"

	def shut(self):
		"""離れた扉を閉じる。今のグリッドに面する扉は、振り返って見られるよう、開いたままにする。閉じた扉を、opened と同じ形で返す。"""
		near = {self.view.edge(*self.at, face) for face in model.WALLS}
		away = {k: v for k, v in self.opened.items() if k not in near}
		self.opened = {k: v for k, v in self.opened.items() if k in near}
		return away

	def toggle(self):
		"""正面の扉を開閉する。開くときは、奥へ開く。開いたら True、閉じたら False、扉がなければ None。"""
		if not self.view.door(*self.at, self.facing):
			return None
		edge = self.view.edge(*self.at, self.facing)
		if self.opened.pop(edge, None) is None:
			self.opened[edge] = SIDES[self.facing]
		return edge in self.opened
