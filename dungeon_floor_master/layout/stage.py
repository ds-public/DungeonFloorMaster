"""展開と、描画する範囲。

展開はプレイヤーのグリッドが変わったときと、表示距離を変えたときだけ行う。向きには関係しない。
"""

import math

import numpy as np

from .arrange import CELL, DEPTH, LEVELS, place

NEAR, FAR = 10.0, 60.0		# 表示距離の範囲（m）
SPREAD = 1.0				# 柱などが、グリッドからはみ出す分（m）


def reach(distance):
	"""展開する、片側のグリッドの数。"""
	return math.ceil(distance / CELL) + 1


class Stage:
	def __init__(self, layout, center, distance):
		self.layout = layout
		self.center = self.distance = None
		self.cells, self.props = {}, {}
		self.move(center, distance)

	def move(self, center, distance=None):
		"""中心のグリッドと表示距離を変える。(加えたグリッドの数, 除いたグリッドの数) を返す。"""
		distance = self.distance if distance is None else min(FAR, max(NEAR, distance))
		if (center, distance) == (self.center, self.distance):
			return 0, 0
		self.center, self.distance = center, distance
		(cx, cy), n = center, reach(distance)
		# 同じ場所を往復したときに作り直さないよう、1 グリッド余分に離れてから除く
		gone = [k for k in self.cells if max(abs(k[0] - cx), abs(k[1] - cy)) > n + 1]
		for key in gone:
			for prop in self.cells.pop(key)[1]:
				self.props[prop][0] -= 1
				if not self.props[prop][0]:
					del self.props[prop]
		added = 0
		for y in range(cy - n, cy + n + 1):
			for x in range(cx - n, cx + n + 1):
				if (x, y) not in self.cells:
					items, props = self.layout.cell(x, y), self.layout.props_at(x, y)
					if items or props:
						self.cells[x, y] = items, props, self.layout.spread(items)
						added += 1
						for prop in props:
							self.props.setdefault(prop, [0, *self.layout.prop(*prop)])[0] += 1
		self._boxes()
		return added, len(gone)

	def _boxes(self):
		"""範囲の判定をまとめて行うための、箱の一覧。"""
		self.lists = [items for items, *_ in self.cells.values()] + [[item] for _, item, _, _ in self.props.values()]
		centers = np.array([place(x, y) for x, y in self.cells], float).reshape(-1, 2)
		half = CELL / 2 + np.array([max(SPREAD, spread) for _, _, spread in self.cells.values()], float)
		low = np.column_stack([centers[:, 0] - half, np.full(len(centers), -DEPTH * CELL), centers[:, 1] - half])
		high = np.column_stack([centers[:, 0] + half, np.full(len(centers), LEVELS * CELL), centers[:, 1] + half])
		self.low = np.vstack([low, *(p[2] for p in self.props.values())])
		self.high = np.vstack([high, *(p[3] for p in self.props.values())])

	def along(self, crossed):
		"""箱が crossed(小さいほうの角, 大きいほうの角) に当てはまる所の、置いたもの。"""
		return [item for i in np.flatnonzero(crossed(self.low, self.high)) for item in self.lists[i]] if self.lists else []

	def visible(self, eye, projection):
		"""視錐台に入り、水平の距離が表示距離以内のもの。projection はカメラの行列。"""
		if not self.lists:
			return []
		gap = np.maximum(np.maximum(self.low - eye, eye - self.high), 0)
		good = gap[:, 0] ** 2 + gap[:, 2] ** 2 <= self.distance ** 2
		# 奥の面は表示距離で決まるため、左右、上下、手前だけを調べる
		for plane in (projection[3] + projection[0], projection[3] - projection[0], projection[3] + projection[1], projection[3] - projection[1], projection[3] + projection[2]):
			good &= np.where(plane[:3] > 0, self.high, self.low) @ plane[:3] + plane[3] >= 0
		return [item for i in np.flatnonzero(good) for item in self.lists[i] if item.shown(eye)]
