"""フロアの 3D 表示。コマンドと画面で共有する。"""

import math
from dataclasses import dataclass, replace

import numpy as np
from dungeon_kit import air as airs, animation, boards, daytime, overlay, particle
from dungeon_kit.dungeon import DEEP
from dungeon_kit.render import LAMPS, Camera, Lamp, Lighting, Look, Sky, Tone

from ..floor import environment, family, rules
from ..layout.arrange import CELL, NUMBERS, PROP, Item, Layout, cell_at, effect_box, viewpoint
from ..layout.stage import FAR, NEAR, Stage
from . import arrows, outline, picking
from .library import Library



def _rgb(text, power=1.0):
	return tuple(int(text[i:i + 2], 16) / 255 * power for i in (1, 3, 5))


def default_distance(zone):
	"""フォグの終わりまで。フォグがなければ、見える限り遠くまで。"""
	return min(FAR, max(NEAR, zone["fog"]["end"])) if zone["fog"]["on"] else FAR


# 光源、フォグ、空の切り替えと、点光源の入れ替えにかける時間（秒）。入れ替えでは、消える方と点く方に半分ずつ使う
ZONE_TIME, LAMP_TIME = .5, .3
OFF = 1e6
MARK = (1.0, .72, .2)		# エフェクトの枠の色
OUTLINE = 4.0		# 選んだものを囲む線の太さ（画素。画面の表示倍率が 100% のとき）
TINY = .1			# これより小さい粒（m）は、1 つずつ囲んでも見えないため、通る範囲の箱で示す
TOUCH = 6		# エフェクトの枠の線を選べる、線からの距離（画素）
EDGES = [(a, a | bit) for a in range(8) for bit in (1, 2, 4) if not a & bit]


def atmosphere(zone, distance, picture=lambda name: None):
	"""ゾーンの光源、フォグ、空、色味を、途中の値を求められる数値にする。フォグは表示距離で完全に色が付くようにする。

	zone は時間帯を重ねた設定。picture は、背景の絵の名前 → (テクスチャ, 絵の大きさ)。
	"""
	light, fog, sky = (zone[k] for k in ("light", "fog", "sky"))
	out = {
		"distance": distance, "color": _rgb(light["color"], light["power"] if light["on"] else 0), "range": light["range"], "offset": tuple(light["offset"]),
		"angle": light["angle"] if light["kind"] == "spot" else 0.0, "fog": (OFF, 2 * OFF), "fogColor": (0, 0, 0), "dark": (OFF, 2 * OFF), "sky": None, "tone": airs.tone(zone["tone"]), "screen": float(zone["screen"]["on"]),
	}
	if fog["on"]:
		out["fog"], out["fogColor"] = (fog["start"] * distance / fog["end"], distance), _rgb(fog["color"])
	if sky["kind"] == "sky":
		# 遠くの壁が空に溶けるよう、フォグの色を地平に合わせる
		out["fogColor"] = _rgb(sky["horizon"])
		out["sky"] = _rgb(sky["top"]), out["fogColor"]
	elif sky["kind"] == "backdrop":
		out["sky"] = airs.sky(sky, out["fogColor"], distance, picture)
	else:
		# 闇は画面全体に効くため、天井のあるグリッドが暗くならないよう、天井より上から始める
		out["dark"] = max(CELL, sky["darkStart"]), max(CELL * 2, sky["darkEnd"])
	return out


def _whole(air):
	"""背景の絵のない空も、絵のある空と混ぜられる形にする。"""
	sky = air["sky"]
	if isinstance(sky, Sky):
		return sky
	top, horizon = sky or (air["fogColor"],) * 2
	return Sky(top, horizon, horizon, (), air["distance"], 0.0, 0.0)


def _between(a, b, t, mix):
	"""2 つの空の間。同じ絵は色を混ぜ、違う絵は重ねて入れ替える。"""
	def shape(v):
		return v.picture, v.low, v.high, v.turns, v.turn, v.far
	if [shape(v) for v in a.layers] == [shape(v) for v in b.layers]:
		layers = tuple(replace(v, color=mix(v.color, w.color), haze=mix(v.haze, w.haze)) for v, w in zip(a.layers, b.layers))
	else:
		layers = tuple(replace(v, opacity=v.opacity * (1 - t)) for v in a.layers) + tuple(replace(v, opacity=v.opacity * t) for v in b.layers)
	return Sky(*(mix(getattr(a, k), getattr(b, k)) for k in ("top", "horizon", "ground")), layers, *(mix(getattr(a, k), getattr(b, k)) for k in ("radius", "mist", "veil")))


def blend(a, b, t):
	"""2 つの空気の間。"""
	def near(value, limit):
		# 「なし」を表す極端な値のままでは、切り替えのほとんどの間、変化が見えない
		return limit if value[0] >= OFF else value

	def mix(x, y):
		return tuple(mix(i, j) for i, j in zip(x, y)) if isinstance(x, tuple) else x + (y - x) * t
	out = {k: mix(a[k], b[k]) for k in ("distance", "color", "range", "offset", "angle", "fogColor", "screen")}
	out["fog"] = mix(near(a["fog"], (200.0, 400.0)), near(b["fog"], (200.0, 400.0)))
	out["dark"] = mix(near(a["dark"], (20.0, 40.0)), near(b["dark"], (20.0, 40.0)))
	out["tone"] = Tone(*(mix(getattr(a["tone"], k), getattr(b["tone"], k)) for k in ("saturation", "brightness", "contrast", "tint")))
	if isinstance(a["sky"], Sky) or isinstance(b["sky"], Sky):
		out["sky"] = _between(_whole(a), _whole(b), t, mix)
	else:
		out["sky"] = mix(*(v["sky"] or (v["fogColor"],) * 2 for v in (a, b))) if a["sky"] or b["sky"] else None
	if bool(a["angle"]) != bool(b["angle"]):
		# 全方向の光とスポットライトの間は、いったん消して替える
		side = a if t < .5 else b
		out["angle"], out["color"] = side["angle"], tuple(v * abs(1 - 2 * t) for v in side["color"])
	return out


@dataclass
class Lens(Camera):
	"""画像の一部だけを、描く大きさいっぱいに写すカメラ。構図を変えずに、細部まで描くために使う。

	fov は写す部分の画角、shift は全体の中央から見た写す部分の中央（視線の長さを 1 としたときの、右と上へのずれ）。
	"""

	shift: tuple = (0.0, 0.0)

	@classmethod
	def of(cls, camera, part, aspect):
		"""part は写す部分の (左, 上, 幅, 高さ)。画像の全体を 1 とする。aspect は全体の縦横比。"""
		left, top, w, h = part
		tall = math.tan(math.radians(camera.fov) / 2)
		return cls(camera.eye, camera.look, math.degrees(2 * math.atan(tall * h)), ((2 * left + w - 1) * tall * aspect, (1 - 2 * top - h) * tall))

	def axes(self):
		"""空は、この視線を画面の中央として描かれる。"""
		right, up, look = super().axes()
		return right, up, look + right * self.shift[0] + up * self.shift[1]

	def matrix(self, aspect, *planes):
		out, tall = Camera(self.eye, self.look, self.fov).matrix(aspect, *planes), math.tan(math.radians(self.fov) / 2)
		out[0] -= out[3] * self.shift[0] / (tall * aspect)
		out[1] -= out[3] * self.shift[1] / tall
		return out


def lighting(air, eye, look, ahead, right):
	"""(光の設定, 空の色)。環境光は、置いたものごとに決める。"""
	offset = air["offset"]
	out = Lighting(eye + right * offset[0] + np.array([0, offset[1], 0]) + ahead * offset[2], air["color"], air["range"], look, air["angle"], fog=air["fog"], fog_color=air["fogColor"], dark=air["dark"], deep=DEEP)
	return out, air["sky"]


@dataclass
class Ray:
	"""画面の点を通る視線。look は画面の全体の中央の向き、right は水平な右、pixel は 1m 先での 1 画素の大きさ（m）。"""

	eye: np.ndarray
	way: np.ndarray
	look: np.ndarray
	right: np.ndarray
	pixel: float


@dataclass
class Source:
	"""展開した範囲にある、パーツの点光源。"""

	item: Item
	light: dict
	position: np.ndarray
	cell: tuple


@dataclass
class Joint:
	"""置物の、まだ子の付いていない取り付け位置。index は置物の番号、at は描画の座標、seen は壁などに隠れていないか。"""

	item: Item
	index: int
	name: str
	at: np.ndarray
	seen: bool


class Scene:
	"""distance を省くと、カメラのあるグリッドのフォグに合わせる。clock は、ゲームの時刻に従うゾーンの時間帯。"""

	def __init__(self, project, floor, renderer, cell, distance=None, clock=None):
		self.floor, self.renderer = floor, renderer
		self.view = rules.View(floor, project.parts)
		self.library = Library(project, renderer)
		self.library.load(floor)
		self.layout = Layout(self.view)
		self.wanted, self.effects, self.fov = distance, True, float(project.preview["fov"])
		self.clock, self.dawn = clock or daytime.DEFAULT, None
		# まとめて描くもの。形の一覧と、置いたものごとの行
		self.planted, self.kinds, self.known_kinds, self.numbers = {}, [], {}, {}
		self.levels, self.last, self.marks, self.fading = {}, None, [], False
		self._environments()
		self.source, self.began = None, None
		self.overlay = overlay.Overlay()
		self.target_spot, self.chosen, self.outline, self.arrows = None, [], None, None
		self.back = 0.0			# カメラを、視線の反対へ下げる長さ（m）。光の位置と、灯りの選び方は変えない
		self.axis = None		# 選んだ軸の番号（X、Y、Z の順）
		self.shifted = {}		# ドラッグで動かしているもの（id → 動かした Item）
		self.doubled = False		# 動かしているものの、元の姿も残して描くか
		self.planned = None		# 一覧からドラッグしている、まだ置いていない置物
		self.mode = "move"		# 選んだ置物に描く印。move、turn、size
		self.ring, self.reach_up, self.gripped = None, 0.0, False		# 輪の (向き, 色の番号)、つまみを延ばす長さ（m）、輪かつまみをつかんでいるか
		self.air = self.target = self._air(cell)
		self.stage = Stage(self.layout, tuple(cell), self.air["distance"])
		self._collect()

	def _environments(self):
		found = [environment.resolve(self.floor.environments, i) for i in range(len(self.floor.environments))]
		self.zones = []
		for z in found:
			time = daytime.chosen(z["time"], self.clock)
			# 画面の演出は本ツールだけの項目のため、時間帯の値をここで重ねる
			times = {t: {g: v for g, v in own.items() if g != "screen"} for t, own in z["times"].items()}
			self.zones.append({**daytime.settings(z, time, times), "screen": {**z["screen"], **z["times"].get(time, {}).get("screen", {})}})
		# ゾーンごとの (上からの環境光, 下からの環境光, 太陽の向き, 太陽の色)
		self.glows = [(*airs.ambient(z["ambient"]), *airs.sun(z["sun"])) for z in self.zones]

	def _number(self, cell):
		x, y = self.layout.wrap(*cell)
		if self.floor.outside:
			# フロアの端の外は、最も近いグリッドに合わせる
			x, y = min(max(x, 0), self.floor.width - 1), min(max(y, 0), self.floor.height - 1)
		return self.floor.grid["zone"][y][x] if self.floor.inside(x, y) else 0

	def zone(self, cell):
		return self.zones[self._number(cell)]

	def _air(self, cell):
		zone = self.zone(cell)
		return atmosphere(zone, default_distance(zone) if self.wanted is None else min(FAR, max(NEAR, self.wanted)), self.library.picture)

	def set_clock(self, clock):
		"""時間帯を変える。次の描画から、少しずつ切り替える。"""
		if clock != self.clock:
			self.clock, before = clock, self.glows
			self._environments()
			self.dawn = before, self.glows
			self.move(self.stage.center)
			if self.source is None:
				self.source, self.began = self.air, None

	def move(self, cell, instant=False):
		"""プレイヤーのグリッドを変える。ゾーンが変われば、instant でない限り、光源とフォグを次の描画から少しずつ切り替える。"""
		target = self._air(cell)
		if instant or self.last is None:
			self.source, self.air = None, target
		elif target != self.target:
			self.source, self.began = self.air, None
		self.target = target
		# 切り替えの間は遠い方に合わせ、展開の境目を見せない
		result = self.stage.move(tuple(cell), max(target["distance"], self.source["distance"] if self.source else 0))
		if any(result):
			self._collect()
		return result

	def replace(self, floor, parts):
		"""編集後のフロアに差し替える。変わったグリッドと、その隣だけを求め直す。"""
		self.floor, self.view, self.library.parts = floor, rules.View(floor, parts), parts
		self.library.load(floor)
		self.planted = {}
		self.layout = Layout(self.view, self.layout)
		self._environments()
		self.dawn = None
		self.source, self.air = None, self._air(self.stage.center)
		self.target = self.air
		self.stage = Stage(self.layout, self.stage.center, self.air["distance"])
		self._collect()

	#-----------------------------------------------------------
	# 点光源

	def _collect(self):
		"""展開した範囲の、点光源と、動き続けるものの有無を調べる。"""
		find, self.sources, self.moving = self.view.parts.find, {}, False
		bright, flowing = {}, {}
		for items in self.stage.lists:
			for item in items:
				if item.part not in bright:
					found = item.part and find(item.part) or {}
					bright[item.part] = bool(found.get("lights") or item.kind == "particle" and any(b.get("lights") for b in found["behaviors"]))
					flowing[item.part] = bool(item.part) and self.library.flows(item.part)
				self.moving = self.moving or flowing[item.part]
				if item.action and not self.moving:
					self.moving = item.kind == "particle" or self.library.loop(item) is not None
				if not bright[item.part]:
					continue
				for light in self.library.lights(item):
					self.moving = self.moving or bool(light.get("flicker"))
					at = (item.matrix @ [*light["position"], 1.0])[:3]
					cell = cell_at(at[0], at[2])
					# 重なる柱のように、同じ場所に同じ光があるものは、見えるものを 1 つ選ぶ
					self.sources.setdefault((item.part, light["name"], *np.round(at, 3)), []).append(Source(item, light, at, cell if self.floor.used(*self.layout.wrap(*cell)) else item.cells[0]))
		self.reach, self.known, self.looks = {}, None, {}
		self.shifted = {}
		self._plant()
		self._choose()

	def _plant(self):
		"""まとめて描くものの行を、先に求めておく。前から見えているものは使い回す。姿勢が変わるものは、描くたびに求める。"""
		old, self.planted, self.turning, self.spans, rows, keys, start = self.planted, {}, set(), {}, [], [], 0
		for items in self.stage.lists:
			for item in items:
				# 範囲にある間は item を持ち続けるため、番号が別のものと重なることはない
				found = old.get(id(item)) or (item, *self._still(item))
				self.planted[id(item)] = found
				_, turning, key, row = found
				if turning:
					self.turning.add(id(item))
				elif row is not None:
					self.spans[id(item)] = np.arange(start, start := start + len(row))
					rows.append(row)
					keys.append(key)
		self.rows, self.keys = (np.concatenate(v) if v else np.zeros(empty) for v, empty in ((rows, (0, boards.WIDTH)), (keys, 0)))

	def _still(self, item):
		"""(姿勢が変わるか, 形の番号, 行)。1 つずつ描くものでは、行を None とする。"""
		none = False, None, None
		if not item.part or item.kind in ("effect", "particle") or not self.view.parts.find(item.part):
			return none
		far = item.cells and not self.floor.used(*self.layout.wrap(*item.cells[0]))
		if not self.library.special(item.part) and not far or self.library.model(item.part) is None:
			return none
		if item.door or self.library.loop(item) is not None:
			return True, None, None
		kinds, rows = self.library.still(item)
		if item.part not in self.numbers:
			for data, textures in kinds:
				key = id(data), *map(id, textures.values())
				if key not in self.known_kinds:
					self.known_kinds[key] = len(self.kinds)
					self.kinds.append((data, textures))
			self.numbers[item.part] = np.array([self.known_kinds[id(d), *map(id, t.values())] for d, t in kinds], int)
		return False, self.numbers[item.part], rows

	def _fields(self, chosen):
		"""見えているものを、形と、当たる光ごとにまとめる。chosen は (行の番号, Look) の一覧。"""
		if not chosen:
			return []
		looks, numbers = {}, []
		for _, look in chosen:
			numbers.append(looks.setdefault(id(look), (len(looks), look))[0])
		index = np.concatenate([v for v, _ in chosen])
		group = self.keys[index] * len(looks) + np.repeat(numbers, [len(v) for v, _ in chosen])
		order = np.argsort(group, kind="stable")
		index, group = index[order], group[order]
		starts, table = np.flatnonzero(np.r_[True, group[1:] != group[:-1]]), [look for _, look in looks.values()]
		return [(*self.kinds[g // len(looks)], look, rows) for g, look, rows in ((group[a], table[group[a] % len(looks)], self.rows[index[a:b]]) for a, b in zip(starts, [*starts[1:], len(index)]))]

	def _lamps(self, eye, opened, now):
		"""計算する点光源を選び、[(Source, 明るさ)] を返す。近い順に LAMPS 個までとし、入れ替わるときは少しずつ変える。"""
		here = {}
		for key, group in self.sources.items():
			found = next((s for s in group if s.item.shown(eye)), None)
			if found:
				here[key] = found
		wanted = sorted(here, key=lambda k: (np.linalg.norm(here[k].position - eye), k))[:LAMPS]
		if now is None or self.last is None:
			self.levels = dict.fromkeys(wanted, 1.0)
		else:
			step, chosen = max(0.0, now - self.last) / (LAMP_TIME / 2), set(wanted)
			self.levels = {k: v for k, v in ((k, v if k in chosen else v - step) for k, v in self.levels.items()) if v > 0 and k in here}
			for key in wanted:
				if key in self.levels or len(self.levels) < LAMPS:
					self.levels[key] = min(1.0, self.levels.get(key, 0.0) + step)
		self.fading = set(self.levels) != set(wanted) or any(v < 1 for v in self.levels.values())
		# 届くグリッドは、選ぶ光か扉の開閉が変わったときだけ求める
		known = tuple(self.levels), opened
		if known != self.known:
			self.known, self.looks, self.masks = known, {}, {}
			for i, key in enumerate(self.levels):
				source = here[key]
				at = self.layout.wrap(*source.cell), math.ceil(source.light["range"] * self._size(source.item) / CELL), opened
				if at not in self.reach:
					self.reach[at] = rules.lit(self.view, *at[0], *at[1:])
				for dx, dy in self.reach[at]:
					cell = source.cell[0] + dx, source.cell[1] + dy
					self.masks[cell] = self.masks.get(cell, 0) | 1 << i
		return [(here[k], v) for k, v in self.levels.items()]

	def _size(self, item):
		return float(np.linalg.norm(item.matrix[:3, 1]))

	def _look(self, cells):
		"""置いたものに当たる光。同じグリッドのものは、同じ設定を使い回す。"""
		if cells not in self.looks:
			mask = 0
			for cell in cells:
				mask |= self.masks.get(cell, 0)
			# 太陽の光は、上の開いたグリッドにだけ当てる。影を求めないため、屋根の下まで明るくなるのを防ぐ
			key = self._number(cells[0]) if cells else 0, mask, any(self.layout.open(*self.layout.wrap(*c)) for c in cells)
			up, down, way, color = self.glows[key[0]]
			self.looks[cells] = self.looks.setdefault(key, Look(up, down, mask, (way, color if key[2] else (0.0, 0.0, 0.0))))
		return self.looks[cells]

	#-----------------------------------------------------------
	# 選択

	def choose(self, spot):
		"""線で囲むものを、(X, Y, 場所の番号) で指す。None なら囲まない。"""
		if spot != self.target_spot:
			self.target_spot = spot
			self._choose()

	def _choose(self):
		found = [i for items in self.stage.lists for i in items if (*self.layout.wrap(*i.owner[:2]), i.owner[2]) == self.target_spot] if self.target_spot else []
		# 橋を選んだときは、下の穴までは囲まない
		self.chosen = [i for i in found if i.kind == "bridge"] or found

	def loose(self, eye):
		"""選んだものが動かせる置物なら、それを返す。loop で続きがあるときは、最も近いもの。"""
		if not self.chosen or self.target_spot[2] < PROP or self.chosen[0].kind in ("stairsUp", "stairsDown"):
			return None
		return min((self.shifted.get(id(i), i) for i in self.chosen), key=lambda i: np.linalg.norm(i.matrix[:3, 3] - eye))

	def drag(self, spots, shift, doubled=False):
		"""spots にあるものを、shift（描画の座標、m）だけ動かして描く。編集はしない。spots が空なら元に戻す。

		doubled なら、複製するときのために、元の場所にも描く。
		"""
		move = np.eye(4)
		move[:3, 3] = shift
		self._shift(spots, lambda item, _: move @ item.matrix)
		self.doubled = doubled

	def repose(self, matrices):
		"""matrices（場所 → 置く行列）のとおりに、姿勢と大きさを変えて描く。編集はしない。"""
		def change(item, spot):
			# loop での続きは、離れた分だけずらす
			out, home = matrices[spot].copy(), self.layout.props[self.layout.spots.index(spot)][0].matrix
			out[:3, 3] += item.matrix[:3, 3] - home[:3, 3]
			return out
		self._shift(matrices, change)

	def plan(self, item=None):
		"""まだ置いていない置物を、置いたときの見た目で描く。編集はしない。None なら消す。"""
		self.planned = item

	def _shift(self, spots, change):
		self.shifted, self.doubled = {}, False
		if spots:
			for item in (i for items in self.stage.lists for i in items):
				spot = (*self.layout.wrap(*item.owner[:2]), item.owner[2])
				if spot in spots:
					self.shifted[id(item)] = replace(item, matrix=change(item, spot))

	def _surround(self, camera, output, opened, time, width):
		"""選んだものを線で囲む。手前のものに隠れていても、形の全体を示す。"""
		items, fields, clouds, lines = [], [], [], []
		for item in (self.shifted.get(id(i), i) for i in self.chosen):
			if item.kind == "effect":
				lines += self._edges(item, *effect_box(self.view.parts, item.part))
			elif item.kind == "particle":
				value = self.library.particle(item.part)
				action = value and (particle.behavior(value, item.action) if item.action else value["behaviors"][0])
				if action and (not item.action or max(e["size"][1] for e in action["emitters"]) < TINY):
					lines += self._edges(item, *particle.bounds(action))
				elif action:
					clouds.append((item, (0, 0, 0), 0))
			else:
				amount = opened.get(item.door, 0.0) if item.door else 0.0
				items += self.library.pieces(item, amount, time)
				fields += [(data, row[None], textures, Look()) for data, textures, row in self.library.rows(item, False, amount, time)]
		sprites = self.library.sprites(clouds, time)
		if sprites:
			# 光を足す粒も、重ねる粒として形を塗る
			sprites[1][:, 13], sprites[1][:, 14] = np.where(sprites[1][:, 13] > picking.SEEN, 1.0, 0.0), 0.0
		loose = self.loose(camera.eye)
		self.outline = self.outline or outline.Outline(self.renderer)
		self.outline.draw(camera, output, width, outline.LOOSE if loose else outline.FIXED, items=items, fields=fields, sprites=sprites, lines=np.array([(*p, 1.0, 1.0, 1.0) for edge in lines for p in edge], "f4") if lines else None, time=time)
		if loose:
			self.arrows = self.arrows or arrows.Arrows(self.renderer)
			self.arrows.draw(camera, output, loose.matrix[:3, 3], self._marks_of(), self.axis if self.mode == "move" else 0 if self.gripped else None, self.outline, width * .75, outline.AXIS)

	def _marks_of(self):
		"""動かすための印の、形、色、向き。"""
		if self.mode == "size":
			return [(4, 3, np.eye(3), self.reach_up)]
		if self.mode == "turn" and self.ring:
			return [(3, self.ring[1], self.ring[0], 0)]
		return [(i, i, np.eye(3), 0) for i in range(3)]

	def _edges(self, item, low, high):
		"""置いたものを囲む箱の、線の両端。"""
		corners = self._corners(item, low, high)
		return [(corners[a], corners[b]) for a, b in EDGES]

	def _corners(self, item, low, high):
		return np.array([[(low, high)[i >> axis & 1][axis] for axis in range(3)] for i in range(8)]) @ item.matrix[:3, :3].T + item.matrix[:3, 3]

	def ray(self, point, heading, pitch=0.0, position=None, part=None):
		"""point を通る視線。point は、画面の左上から見た (横, 縦) で、表示している画像の全体を 1 とする。ほかの引数は draw と同じ。"""
		camera, aspect, _, eye, look, _, level = self._camera(heading, pitch, position, part)
		right, up, middle = camera.axes()
		tall = math.tan(math.radians(camera.fov) / 2)
		way = middle + right * (2 * point[0] - 1) * tall * aspect + up * (1 - 2 * point[1]) * tall
		return Ray(eye, way / np.linalg.norm(way), look, level, 2 * tall / self.renderer.size[1])

	def project(self, at, heading, pitch=0.0, position=None, part=None):
		"""描画の座標が写る、画面の左上から見た (横, 縦)。表示している画像の全体を 1 とする。カメラの後ろなら None。ray の逆。"""
		camera, aspect, *_ = self._camera(heading, pitch, position, part)
		x, y, _, w = camera.matrix(aspect) @ [*at, 1.0]
		return ((x / w + 1) / 2, (1 - y / w) / 2) if w > .3 else None

	def axis_at(self, ray):
		"""視線の先にある、軸の番号。なければ None。印は最も手前に描くため、ほかのものに隠れることはない。回転の輪では 0、拡縮のつまみでは 1 とする。"""
		item, best = self.loose(ray.eye), None
		if item is None:
			return None
		origin = item.matrix[:3, 3]
		lines = [(i, 0 * way, way * arrows.LENGTH) for i, way in enumerate(arrows.WAYS)]
		if self.mode == "size":
			lines = lines[1:2]
		elif self.mode == "turn" and self.ring:
			points = [self.ring[0] @ (math.cos(a) * arrows.RADIUS, math.sin(a) * arrows.RADIUS, 0) for a in np.linspace(0, 2 * math.pi, 49)]
			lines = [(0, a, b) for a, b in zip(points, points[1:])]
		for i, a, b in lines:
			far, gap = picking.segment(ray.eye, ray.way, origin + a, origin + b)
			if far > 0 and gap < max(arrows.CATCH, far * ray.pixel * TOUCH) and (best is None or gap < best[0]):
				best = gap, i
		return best and best[1]

	def pick(self, point, heading, pitch=0.0, position=None, opened=None, time=0.0, part=None):
		"""point にある、最も手前のものの (X, Y, 場所の番号)。なければ None。"""
		found = self.hit(self.ray(point, heading, pitch, position, part), opened, time)
		return found and found[0]

	def _reach(self, item, ray, opened, time, firm=False):
		"""視線が item に当たる所までの距離。当たらなければ None。"""
		if item.kind != "effect":
			return self.library.hit(item, ray.eye, ray.way, opened.get(item.door, 0.0) if item.door else 0.0, time, firm)
		edges = self._edges(item, *effect_box(self.view.parts, item.part)) if self.effects else []
		return min((far for far, gap in (picking.segment(ray.eye, ray.way, *e) for e in edges) if far > 0 and gap < far * TOUCH * ray.pixel), default=None)

	def grasp(self, ray, opened=None, time=0.0):
		"""選んである、動かせる置物に当たる点。壁などに隠れているか、当たらなければ None。ほかの置物に隠れていても、選んであるものを優先する。

		粒は形が揺れるため、少し前後の時刻の形にも当てる。
		"""
		item = self.loose(ray.eye)
		if item is None:
			return None
		reach = [self._reach(item, ray, opened or {}, time + t) for t in ((0, -.15, .15, -.3, .3) if item.kind == "particle" else (0,))]
		far = min((v for v in reach if v is not None), default=None)
		if far is None:
			return None
		found = self.hit(ray, opened, time, False)
		if found and np.linalg.norm(found[1] - ray.eye) < far:
			return None
		return ray.eye + ray.way * far

	def hit(self, ray, opened=None, time=0.0, props=True):
		"""視線が最初に当たるものの ((X, Y, 場所の番号), 当たった点)。なければ None。props が False なら、置物を通り抜ける。"""
		found = self._first(ray, opened, time, lambda item: not props and item.owner[2] >= PROP)
		return found and ((*self.layout.wrap(*found[0].owner[:2]), found[0].owner[2]), found[1])

	def land(self, ray, opened=None, time=0.0, stops=()):
		"""置物を置く所を探す。視線が最初に当たる (Item, 当たった点)。なければ None。階段でない置物と、床に生えた草は通り抜ける。

		stops は、通り抜けずに当てる置物（Item）の id。
		"""
		return self._first(ray, opened, time, lambda item: item.owner[2] >= PROP and item.kind not in ("stairsUp", "stairsDown") and id(item) not in stops, True)

	def joints(self, eye, opened=None, time=0.0):
		"""見えている範囲の置物が持つ、空いている取り付け位置。"""
		out = []
		for item in (i for items in self.stage.lists for i in items if i.owner[2] >= PROP):
			index = self.layout.spots.index((*self.layout.wrap(*item.owner[:2]), item.owner[2]))
			names = family.free(self.view, index)
			for m in self.view.parts.find(item.part)["mounts"] if names else ():
				if m["id"] in names:
					at = (item.matrix @ [*m["position"], 1.0])[:3]
					far = float(np.linalg.norm(at - eye))
					wall = self.hit(Ray(eye, (at - eye) / far, None, None, 0.0), opened, time, False)
					out.append(Joint(item, index, m["id"], at, wall is None or bool(np.linalg.norm(wall[1] - eye) > far - .05)))
		return out

	def _first(self, ray, opened, time, passing, land=False):
		"""視線が最初に当たる (Item, 当たった点)。passing が True を返すものは通り抜ける。"""
		eye, way, best, found = ray.eye, ray.way, np.inf, None
		def crossed(low, high):
			# 枠の線の少し外側と、箱からはみ出す粒にも当てる
			return picking.box(eye, way, low - .5, high + .5)
		for item in self.stage.along(crossed):
			if not item.shown(eye) or passing(item):
				continue
			far = self._reach(item, ray, opened or {}, time, land and item.owner[2] == NUMBERS["floor"])
			if far is not None and far < best and math.hypot(way[0], way[2]) * far <= self.stage.distance + CELL:
				best, found = far, item
		return (found, eye + way * best) if found else None

	#-----------------------------------------------------------
	# 描画

	def _camera(self, heading, pitch, position, part):
		"""(カメラ, 描く大きさの縦横比, 画像の全体の縦横比, 視点, 向き, 前, 右)。"""
		eye, look, ahead, right = viewpoint(*(position or self.stage.center), heading, pitch)
		eye = eye - look * self.back
		camera, aspect = Camera(eye, look, self.fov), self.renderer.size[0] / self.renderer.size[1]
		whole = aspect * part[3] / part[2] if part else aspect
		return Lens.of(camera, part, whole) if part else camera, aspect, whole, eye, look, ahead, right

	@property
	def playing(self):
		"""アニメーションを再生し続けるものがあるか。"""
		return self.moving or bool(self.floor.screen and (self.air["screen"] or self.target["screen"]))

	@property
	def changing(self):
		"""光源やフォグの切り替えの途中か。"""
		return self.source is not None or self.fading

	def _pass(self, now):
		"""ゾーンの切り替えを進める。"""
		if self.source is None:
			return
		self.began = now if self.began is None else self.began
		t = 1.0 if now is None else (now - self.began) / ZONE_TIME
		if t < 1:
			self.air = blend(self.source, self.target, t)
			if self.dawn:
				self.glows, self.looks = [tuple(tuple(p + (q - p) * t for p, q in zip(v, w)) for v, w in zip(a, b)) for a, b in zip(*self.dawn)], {}
			return
		self.source, self.air = None, self.target
		if self.dawn:
			self.glows, self.looks, self.dawn = self.dawn[1], {}, None
		if any(self.stage.move(self.stage.center, self.air["distance"])):
			self._collect()

	def draw(self, heading, pitch=0.0, position=None, opened=None, output=None, time=0.0, now=None, part=None, ratio=1.0):
		"""heading は 0 が北で右回り（度）。position は移動の途中の座標、opened は 境界の名前 → 扉の開き具合（0～1。裏から開けた扉は負）。

		time はアニメーションの時刻（秒）。now は光源やフォグの切り替えに使う時刻（秒）で、省くと切り替えを終えた状態で描く。
		part は、画像の一部を拡大して描くときの (左, 上, 幅, 高さ)。画像の全体を 1 とする。
		choose で選んだものは、output があるときだけ、線で囲む。ratio は、線の太さに掛ける画面の表示倍率。
		"""
		camera, aspect, whole, eye, look, ahead, right = self._camera(heading, pitch, position, part)
		opened = opened or {}
		home = eye + look * self.back
		self._pass(now)
		step = None if now is None or self.last is None else now - self.last
		light, sky = lighting(self.air, home, look, ahead, right)
		# 少しでも開いた扉は、光を通す
		ajar = frozenset(k for k, v in opened.items() if v)
		for source, level in self._lamps(home, ajar, now):
			color, distance = particle.lamp(source.light, time, animation.place(*source.item.where), self.library.pose(source.item, time).get(source.light["name"]))
			# 複製するときの光は、置いてから足す
			item = None if self.doubled else self.shifted.get(id(source.item))
			at = source.position if item is None else (item.matrix @ [*source.light["position"], 1.0])[:3]
			light.lamps.append(Lamp(at, tuple(color * level), distance * self._size(item or source.item)))
		self.last = now
		projection = camera.matrix(aspect)
		items, effects, clouds, chosen, fields = [], [], [], [], []
		seen = self.stage.visible(eye, projection)
		if self.shifted:
			seen = [i for i in seen if self.doubled or id(i) not in self.shifted] + [*self.shifted.values()]
			changing = {*self.turning, *map(id, self.shifted.values())}
		else:
			changing = self.turning
		if self.planned:
			seen, changing = [*seen, self.planned], {*changing, id(self.planned)}
		for item in seen:
			if item.kind == "effect":
				effects.append(item)
				continue
			shade = self._look(item.cells)
			if item.kind == "particle":
				clouds.append((item, np.add(shade.ambient_up, shade.ambient_down) / 2 + np.multiply(shade.sun[1], .6), shade.lamps))
				continue
			if id(item) in self.spans:
				chosen.append((self.spans[id(item)], shade))
				continue
			amount = opened.get(item.door, 0.0) if item.door else 0.0
			items += [(*p, shade) for p in self.library.pieces(item, amount, time)]
			if id(item) in changing:
				fields += [(data, textures, shade, row[None]) for data, textures, row in self.library.rows(item, False, amount, time)]
		screen = self._screen(light, position or self.stage.center, heading, pitch, time, step, whole)
		if screen and part:
			# 位置と大きさは、画面の高さの半分を 1 とする
			rows = screen[1]
			rows[:, 0] -= (2 * part[0] + part[2] - 1) * whole
			rows[:, 1] -= 1 - 2 * part[1] - part[3]
			rows[:, :4] /= part[3]
		fields = [(data, rows, textures, look) for data, textures, look, rows in (*self._fields(chosen), *fields)]
		lines = self._marks(effects, home, projection, ajar) if self.effects else None
		image = self.renderer.draw(items, camera, light, light.fog_color, sky=sky, lines=lines, output=output, sprites=self.library.sprites(clouds, time), tone=self.air["tone"], time=time, fields=fields, overlay=screen)
		if self.chosen and output is not None:
			self._surround(camera, output, opened, time, OUTLINE * ratio)
		return image

	def _screen(self, light, position, heading, pitch, time, step, aspect):
		"""画面の最も手前に重ねる粒。明るさは、いるグリッドに合わせる。"""
		value, level = self.floor.screen, self.air["screen"]
		sheet = self.library.overlay(value["texture"]) if value and level > 0 else None
		if sheet is None:
			return None
		shade = self._look((tuple(self.stage.center),))
		around = np.add(shade.ambient_up, shade.ambient_down) / 2 + np.multiply(shade.sun[1], .7) + np.multiply(light.color, .4)
		for i, lamp in enumerate(light.lamps):
			if shade.lamps >> i & 1:
				part = np.linalg.norm(np.subtract(lamp.position, light.position)) / lamp.range
				around = around + np.multiply(lamp.color, .3 * max(0.0, 1 - part ** 4) ** 2 / (1 + 10 * part * part))
		rows = self.overlay.rows({**value, "color": _rgb(value["color"])}, time, aspect, heading, pitch, tuple(v * CELL for v in position), around, level, sheet[1], step)
		return sheet[0], rows, self.overlay.light

	def _marks(self, effects, eye, projection, opened):
		"""エフェクトの枠の線。marks に、枠の上に出す識別名と、画面での位置（0～1）を入れる。壁に隠れた名前は出さない。"""
		self.marks, lines = [], []
		for item in effects:
			corners = self._corners(item, *effect_box(self.view.parts, item.part))
			lines += [(*corners[i], *MARK) for edge in EDGES for i in edge]
			top = corners.mean(0)
			top[1] = corners[:, 1].max()
			x, y, _, w = projection @ [*top, 1.0]
			if w > .3 and abs(x) < w and abs(y) < w and rules.sees(self.view, (eye[0] / CELL, -eye[2] / CELL), (top[0] / CELL, -top[2] / CELL), opened):
				self.marks.append((item.part.partition("/")[2], (x / w + 1) / 2, (1 - y / w) / 2))
		return np.array(lines, "f4") if lines else None
