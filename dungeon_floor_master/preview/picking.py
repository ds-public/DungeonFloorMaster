"""視線の先にあるものを調べる。描いた形そのものと比べるため、当たり判定用の形は持たない。"""

import numpy as np
from dungeon_kit import boards

# 半透明の絵と粒子を、見えているとみなす不透明度
SEEN = .1
# クリックで選べる粒子の不透明度。薄い煙が、奥の壁を選ぶ邪魔をしないようにする
THICK = .28


def box(eye, way, low, high):
	"""視線が通る箱か。low と high は、箱を行に並べたものでもよい。"""
	with np.errstate(divide="ignore", invalid="ignore"):
		a, b = (low - eye) / way, (high - eye) / way
	# 面に沿って進むときの 0 / 0 は、その軸では制限しない
	near, far = np.fmin(a, b), np.fmax(a, b)
	near, far = np.where(np.isnan(near), -np.inf, near).max(-1), np.where(np.isnan(far), np.inf, far).min(-1)
	return (far >= near) & (far >= 0)


def segment(eye, way, a, b):
	"""線分に最も近づくときの (視点からの距離, 線分との間隔)。"""
	line, to = b - a, a - eye
	along = way @ line
	size = line @ line - along * along
	t = np.clip((along * (way @ to) - line @ to) / size, 0, 1) if size > 1e-9 else 0.0
	point = to + line * t
	far = float(way @ point)
	return far, float(np.linalg.norm(point - way * far))


def facing(matrix, node, eye):
	"""カメラを向く板の行列。dungeon_kit の描画と同じ向きにする。"""
	way = (node or {}).get("facing")
	if not way:
		return matrix
	to = eye - matrix[:3, 3]
	if boards.FACING[way] < 1.5:
		to[1] = 0
	def unit(v, other):
		size = np.linalg.norm(v)
		return v / size if size > 1e-4 else np.array(other, float)
	right, to = unit(np.cross((0, 1, 0), to), (1, 0, 0)), unit(to, (0, 0, 1))
	out = matrix.copy()
	out[:3, :3] = np.column_stack([right, np.cross(to, right), to]) * np.linalg.norm(matrix[:3, 1])
	return out


def mesh(shape, matrix, textures, eye, way, time, alpha):
	"""最も手前の、こちらを向いた面までの距離。なければ None。alpha は テクスチャ → 不透明度の配列。"""
	inner = np.linalg.inv(matrix)
	eye, way = inner[:3, :3] @ eye + inner[:3, 3], inner[:3, :3] @ way
	if not box(eye, way, *shape.bounds()):
		return None
	points = shape.position.reshape(-1, 3, 3)
	a, b = points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]
	across, to = np.cross(way, b), eye - points[:, 0]
	size = (a * across).sum(1)
	with np.errstate(divide="ignore", invalid="ignore"):
		u = (to * across).sum(1) / size
		turned = np.cross(to, a)
		v, far = turned @ way / size, (b * turned).sum(1) / size
		good = np.flatnonzero((size > 1e-12) & (u >= 0) & (v >= 0) & (u + v <= 1) & (far > 0))
	for i in good[np.argsort(far[good])]:
		color, _, *rest = textures[shape.materials[shape.slot[i]]]
		if color.components < 4 or not rest or rest[0].alpha not in ("clip", "blend"):
			return float(far[i])
		# 切り抜いた所は、奥へ通す
		uv = np.array([1 - u[i] - v[i], u[i], v[i]]) @ shape.uv[i * 3:i * 3 + 3] - np.multiply(rest[0].flow, time)
		image = alpha(color)
		x, y = (int(np.floor(k * n)) for k, n in zip(uv, image.shape[::-1]))
		x, y = (k % n if repeat else min(max(k, 0), n - 1) for k, n, repeat in ((x, image.shape[1], color.repeat_x), (y, image.shape[0], color.repeat_y)))
		if image[y, x] > (.5 if rest[0].alpha == "clip" else SEEN):
			return float(far[i])
	return None


def grains(rows, eye, way):
	"""見えている粒子に当たる、最も手前の距離。なければ None。rows は particle.sprites の行。"""
	to = rows[:, :3] - eye
	far = to @ way
	gap = np.linalg.norm(to - far[:, None] * way, axis=1)
	# 絵の端は透明に近いため、板の大きさより内側だけに当てる
	good = (far > .3) & (rows[:, 13] > THICK) & (gap < rows[:, 6:8].min(1) * .35)
	return float(far[good].min()) if good.any() else None
