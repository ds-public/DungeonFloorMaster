"""パーツの縮小画像。"""

import numpy as np
from dungeon_kit.render import PLAIN, Camera, Lighting

from ..layout.arrange import Item, bounds

BACK = (.13, .14, .16)
# パーツの種類 → 見る方向。天井は下から、床は上から見る
SIDES = {"floor": (.35, 1, .8), "bridge": (.35, 1, .8), "ceiling": (.35, -1, .8), "wall": (.3, .12, 1), "doorWall": (.3, .12, 1), "openingArch": (.3, .12, 1), "decal": (.2, .15, 1)}


def draw(library, kind, part, door=None):
	"""パーツを 1 つ描いた画像。扉は、枠と重ねて描く。"""
	if kind == "particle":
		return _particle(library, part)
	items = [Item(kind, part, np.eye(4)), *([Item("door", door, np.eye(4))] if door else [])]
	low, high = bounds(kind, library.parts.find(part), np.eye(4))
	side = np.array(SIDES.get(kind, (.6, .5, 1)), float)
	side /= np.linalg.norm(side)
	size = max(.3, np.linalg.norm(high - low))
	eye = (low + high) / 2 + side * size * 1.25
	light = Lighting(eye + np.array([-.3, .4, 0]) * size, (1.5, 1.45, 1.35), size * 6, -side, 0.0, (.55, .55, .55), (.45, .45, .45))
	pieces = [p for item in items for p in library.pieces(item)]
	fields = [(data, row[None], textures, PLAIN) for item in items for data, textures, row in (library.rows(item) if library.special(item.part) and library.model(item.part) else ())]
	return library.renderer.draw(pieces, Camera(eye, -side, 45.0), light, BACK, fields=fields)


def _particle(library, part):
	"""先頭の挙動の、粒子が出そろった様子。小さい粒子も見えるよう、大きさを補う。"""
	item = Item("particle", part, np.eye(4), action=library.parts.find(part)["behaviors"][0]["name"])
	found = library.sprites([(item, (1.0, 1.0, 1.0), 0)], 0.0)
	if found is None or not len(found[1]):
		raise ValueError(f"{part} の粒子がない")
	sheet, rows = found
	center = np.median(rows[:, :3], 0).astype(float)
	size = float(np.quantile(np.linalg.norm(rows[:, :3] - center, axis=1) + rows[:, 7] / 2, .7)) * 2
	rows[:, 6:8] *= max(1.0, size * .06 / float(np.median(rows[:, 7])))
	rows[:, 13] = np.minimum(1, rows[:, 13] * max(1.0, .4 / float(np.quantile(rows[:, 13], .8) + 1e-6)))
	ahead = np.array([0, -.15, -1]) / np.hypot(.15, 1)
	return library.renderer.draw([], Camera(center - ahead * size * 1.3, ahead, 45.0), Lighting(center, (1, 1, 1), 1.0, ahead, 0.0), BACK, sprites=(sheet, rows))
