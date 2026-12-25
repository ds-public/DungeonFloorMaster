"""プレビューの中での移動。画面に依存しない。"""

from ..floor import model

WAYS = {"forward": 0, "right": 1, "back": 2, "left": 3}


class Walker:
	"""cell は、loop で端を越えても続きの座標になる。フロアの中の座標は at で得る。"""

	def __init__(self, view, cell, facing="north", ghost=False, opened=()):
		self.view, self.cell, self.facing, self.ghost = view, tuple(cell), facing, ghost
		self.opened = set(opened)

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
		"""離れた扉を閉じる。今のグリッドに面する扉は、振り返って見られるよう、開いたままにする。閉じた扉を返す。"""
		near = {self.view.edge(*self.at, face) for face in model.WALLS}
		away = self.opened - near
		self.opened &= near
		return away

	def toggle(self):
		"""正面の扉を開閉する。開いたら True、閉じたら False、扉がなければ None。"""
		if not self.view.door(*self.at, self.facing):
			return None
		edge = self.view.edge(*self.at, self.facing)
		self.opened ^= {edge}
		return edge in self.opened
