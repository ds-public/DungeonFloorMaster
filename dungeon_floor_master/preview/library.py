"""パーツのモデルとテクスチャ。フロアを開いたときに読み、GPU に 1 度だけ載せる。"""

import json

import numpy as np
from dungeon_kit import animation, boards, catalog, fbx, model as models, particle
from dungeon_kit.mesh import Mesh
from dungeon_kit.render import Finish, flowing
from PIL import Image

from ..floor import rules
from ..layout.arrange import BOXES, Item
from . import picking

# 見つからないパーツの箱と、床のないグリッドの目印の色
MISSING, HOLE = "#FF00C8", "#2A6BFF"
FLAT = (128, 128, 255)


def box(low, high):
	"""直方体のモデル。"""
	position, normal, uv = [], [], []
	for axis in range(3):
		u, v = (axis + 1) % 3, (axis + 2) % 3
		for sign, side in ((-1, low), (1, high)):
			for a, b in ((0, 0), (1, 0), (1, 1), (0, 0), (1, 1), (0, 1))[::sign]:
				point = [0.0] * 3
				point[axis], point[u], point[v] = side[axis], (low, high)[a][u], (low, high)[b][v]
				position.append(point)
				normal.append([sign * (i == axis) for i in range(3)])
				uv.append([a, b])
	return Mesh("box", ["box"], np.array(position, float), np.array(normal, float), np.array(uv, float), np.ones(36), np.zeros(12, int))


class Library:
	"""warnings には、読めなかったものを 1 件ずつ加える。"""

	def __init__(self, project, renderer):
		self.renderer, self.parts, self.warnings = renderer, project.parts, []
		self.folders, self.materials, self.tiled = {}, {}, set()
		for item in project.settings["partSets"]:
			if self.parts.sets[item["name"]] is not None:
				self.folders[item["name"]] = project.data / item["path"]
				self.materials[item["name"]] = {m["id"]: m for m in project.catalog(item)["materials"]}
				# 流れる絵は、切り抜いたものも並べて使う
				self.tiled.update((item["name"], p["slots"][slot]) for p in self.parts.sets[item["name"]].values() for slot in p.get("flow", ()))
		self.models, self.textures, self.clips, self.boxes = {}, {}, {}, {}
		# パーツの名前 → 形、まとめて描くための (データ, 高さ)
		self.meshes, self.plants, self.stills = {}, {}, {}
		self.time, self.poses = None, {}
		# パーティクルの名前 → 定義と、絵をまとめたもの
		self.particles, self.sheets, self.sheet = {}, {}, None
		self.backdrops, self.overlays = {}, {}
		self.alphas = {}	# テクスチャ → 不透明度の配列

	def load(self, floor):
		"""スロットに登録されたパーツをすべて読む。"""
		for slots in floor.slots.values():
			for entry in slots:
				for name in (entry.get("part"), entry.get("door")) if entry else ():
					if name and self.parts.find(name):
						if self.parts.find(name)["kind"] == "particle":
							self.particle(name)
							continue
						self.model(name)
						for item in self.parts.find(name).get("animations", ()):
							if item["loop"]:
								self.clip(name, item["name"])
						side = rules.side_of(self.parts, name)
						if side and self.parts.find(side):
							self.model(side)

	def _warn(self, code, target, message):
		self.warnings.append({"level": "warning", "code": code, "target": target, "message": message})

	def model(self, name):
		"""[(描画用のデータ, テクスチャ, 組み立ての部品, 材質の枠 → 材質)]。使えなければ None。"""
		if name not in self.models:
			self.models[name] = None
			try:
				self.models[name] = self._model(name)
			except (OSError, ValueError, KeyError, fbx.FbxError, models.ModelError) as e:
				self._warn("model_unreadable", name, f"モデルを読めないため、箱で表示します: {e}")
		return self.models[name]

	def _model(self, name):
		head = name.partition("/")[0]
		found = self.parts.find(name)
		if "assembly" in found:
			out = []
			for item in found["assembly"]:
				piece = self.model(f"{head}/{item['part']}")
				if piece is None:
					return None
				slots = self.parts.find(f"{head}/{item['part']}").get("slots", {})
				out += [(data, textures, item, slots) for data, textures, *_ in piece]
			return out
		mesh = models.load(self.folders[head] / found["mesh"])
		self.meshes[name] = mesh
		textures = flowing({m: self._texture(head, m) for m in mesh.materials}, self._flow(name))
		return [(self.renderer.upload(mesh), textures, None, {})]

	def _flow(self, name):
		"""パーツの流れる絵。材質名 → 1 秒に絵の何枚分だけ動くか。"""
		found, head = self.parts.find(name), name.partition("/")[0]
		return catalog.flow(found, {m: self.materials[head][m]["size"] for m in found["materials"]}) if found.get("flow") else {}

	def flows(self, name):
		"""流れる絵か、風に揺れる部品を持つパーツか。"""
		found, head = self.parts.find(name) or {}, name.partition("/")[0]
		return bool(found.get("flow") or any("sway" in i for i in found.get("assembly", ())) or any((self.parts.find(f"{head}/{i['part']}") or {}).get("flow") for i in found.get("assembly", ())))

	def _texture(self, head, name):
		if (head, name) not in self.textures:
			item = self.materials[head][name]
			pair = []
			for key in ("color", "normal"):
				with Image.open(self.folders[head] / item[key]) as image:
					pair.append(self.renderer.texture(image, tile=(head, name) in self.tiled))
			if item.get("alpha") or item.get("glow"):
				pair.append(Finish(item.get("alpha", ""), item.get("glow", 0.0)))
			self.textures[head, name] = tuple(pair)
		return self.textures[head, name]

	def picture(self, name):
		"""背景の絵の (テクスチャ, 絵の大きさ)。使えなければ None。"""
		if name not in self.backdrops:
			self.backdrops[name] = None
			head, _, tail = name.partition("/")
			try:
				item = self.materials[head][tail]
				with Image.open(self.folders[head] / item["color"]) as image:
					self.backdrops[name] = self.renderer.texture(image, around=True), item["size"]
			except (OSError, ValueError, KeyError) as e:
				self._warn("backdrop_unreadable", name, f"背景の絵を読めないため、表示しません: {e}")
		return self.backdrops[name]

	def overlay(self, names):
		"""画面に降らせる絵をまとめたものと、その枚数。使えるものがなければ None。"""
		names = tuple(names)
		if names not in self.overlays:
			images = []
			for name in names:
				head, _, tail = name.partition("/")
				try:
					with Image.open(self.folders[head] / self.materials[head][tail]["color"]) as image:
						images.append(image.convert("RGBA"))
				except (OSError, ValueError, KeyError) as e:
					self._warn("screen_unreadable", name, f"画面に降らせる絵を読めないため、表示しません: {e}")
			self.overlays[names] = (self.renderer.sheet(images), len(images)) if images else None
		return self.overlays[names]

	def box(self, kind):
		if kind not in self.boxes:
			color = HOLE if kind == "hole" else MISSING
			textures = tuple(self.renderer.texture(Image.new("RGB", (4, 4), c)) for c in (color, FLAT))
			self.meshes[kind] = box(*BOXES[kind])
			self.boxes[kind] = self.renderer.upload(self.meshes[kind]), {"box": textures}
		return self.boxes[kind]

	def clip(self, name, action):
		"""アニメーションの内容。なければ None。"""
		if (name, action) not in self.clips:
			self.clips[name, action] = None
			item = next((a for a in self.parts.find(name).get("animations", ()) if a["name"] == action), None)
			if item:
				try:
					value = json.loads((self.folders[name.partition("/")[0]] / item["file"]).read_text(encoding="utf-8"))
					animation.pose(value, 0)
					# 動いている間にファイルを読まないよう、切り替える絵を先に載せる
					for track in value["tracks"]:
						if track["property"] == "material":
							for key in track["keys"]:
								self._texture(name.partition("/")[0], key["value"])
					value["stagger"] = bool(item.get("stagger"))
					self.clips[name, action] = value
				except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
					self._warn("animation_unreadable", name, f"アニメーション {action} を読めません: {e}")
		return self.clips[name, action]

	def particle(self, name):
		"""パーティクルの定義。使えなければ None。"""
		if name not in self.particles:
			self.particles[name] = None
			try:
				folder = self.folders[name.partition("/")[0]]
				value = json.loads((folder / self.parts.find(name)["file"]).read_text(encoding="utf-8"))
				for action in value["behaviors"]:
					self._sheet(name, action)
					particle.bounds(action)
				self.particles[name] = value
			except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
				self._warn("particle_unreadable", name, f"パーティクルを読めないため、表示しません: {e}")
		return self.particles[name]

	def _sheet(self, name, action):
		"""挙動が使う絵を、これまでの絵に加える。"""
		head = name.partition("/")[0]
		for texture in (t for emitter in action["emitters"] for t in emitter["textures"]):
			if (head, texture) not in self.sheets:
				with Image.open(self.folders[head] / self.materials[head][texture]["color"]) as image:
					self.sheets[head, texture] = image.convert("RGBA")
				self.sheet = None

	def sprites(self, items, time):
		"""描画に渡す、粒子の (絵, 行)。items は (Item, 環境光の色, 当たる点光源のビット)。同じ挙動のものを、まとめて計算する。"""
		groups = {}
		for item, ambient, lamps in items:
			value = self.particle(item.part) if item.action else None
			action = value and particle.behavior(value, item.action)
			if action:
				groups.setdefault((item.part, item.action), (action, []))[1].append((item.matrix, animation.place(*item.where), ambient, lamps))
		if not groups:
			return None
		if self.sheet is None:
			self.sheet = self.renderer.sheet(list(self.sheets.values()))
		rows = []
		for (name, _), (action, members) in groups.items():
			head = name.partition("/")[0]
			layers = {t: i for i, (h, t) in enumerate(self.sheets) if h == head}
			matrices, places, ambient, lamps = zip(*members)
			rows.append(particle.sprites(action, time, matrices, places, layers, ambient, lamps))
		return self.sheet, np.concatenate(rows)

	def loop(self, item):
		"""置いたものが再生し続けるアニメーション。指定がないか、パーツにループするものがなければ None。"""
		if not item.action or item.kind == "particle" or not item.part or not self.parts.find(item.part):
			return None
		clip = self.clip(item.part, item.action)
		return clip if clip and clip.get("loop") else None

	def pose(self, item, time):
		"""ループするアニメーションの、ある時刻の姿勢。同じ動きのものは、1 枚の描画の中で使い回す。"""
		clip = self.loop(item)
		if clip is None:
			return {}
		if time != self.time:
			self.time, self.poses = time, {}
		phase = animation.stagger(*item.where) if clip["stagger"] else 0.0
		key = item.part, item.action, phase
		if key not in self.poses:
			self.poses[key] = animation.pose(clip, time + phase * clip["duration"])
		return self.poses[key]

	def lights(self, item):
		"""置いたものが持つ点光源。ずっと消えているものは除く。"""
		if item.kind == "particle":
			action = next((b for b in self.parts.find(item.part)["behaviors"] if b["name"] == item.action), {})
			return [v for v in action.get("lights", ()) if v["power"] > 0]
		clip = self.loop(item)
		def power(light):
			keys = next((t["keys"] for t in clip["tracks"] if t["node"] == light["name"] and t["property"] == "power"), None) if clip else None
			return max(k["value"] for k in keys) if keys else light["power"]
		return [v for v in self.parts.find(item.part).get("lights", ()) if power(v) > 0]

	def special(self, name):
		"""カメラを向く板か、揺れる部品を持つパーツか。"""
		return any(boards.special(i) for i in (self.parts.find(name) or {}).get("assembly", ())) if name else False

	def _plant(self, name):
		if name not in self.plants:
			mesh = self.meshes[name]
			self.plants[name] = self.renderer.plant(mesh), boards.tall(mesh.position)
		return self.plants[name]

	def still(self, item):
		"""動きを再生しないパーツの、(すべての部品の (データ, テクスチャ), 行の配列)。組み立ては、パーツごとに 1 度だけ求める。"""
		if item.part not in self.stills:
			found = [(data, textures, node) for data, _, textures, node in self._posed(Item(item.kind, item.part, np.eye(4)), 0.0, 0.0)]
			rows = np.array([row for *_, row in self.rows(Item(item.kind, item.part, np.eye(4)), True)], "f4")
			placed = np.zeros((len(rows), 4, 4))
			placed[:, :3], placed[:, 3, 3] = rows[:, :12].reshape(-1, 3, 4), 1
			head = item.part.partition("/")[0]
			self.stills[item.part] = [(self._plant(f"{head}/{node['part']}" if node else item.part)[0], textures) for _, textures, node in found], placed, rows[:, 12:]
		kinds, placed, stands = self.stills[item.part]
		return kinds, np.hstack([(item.matrix @ placed)[:, :3].reshape(-1, 12), stands]).astype("f4")

	def rows(self, item, whole=False, amount=0.0, time=0.0):
		"""まとめて描く部品の (データ, テクスチャ, 行) の一覧。whole なら、動かない部品も含める。"""
		out, head = [], item.part.partition("/")[0]
		for _, matrix, textures, node in self._posed(item, amount, time):
			if whole or boards.special(node):
				data, top = self._plant(f"{head}/{node['part']}" if node else item.part)
				out.append((data, textures, boards.row(matrix, node, top)))
		return out

	def pieces(self, item, amount=0.0, time=0.0):
		"""1 つずつ描く (データ, 行列, テクスチャ) の一覧。まとめて描く部品は含めない。amount は扉の開き具合（0～1。裏から開けた扉は負）、time は再生の時刻（秒）。"""
		return [p[:3] for p in self._posed(item, amount, time) if not boards.special(p[3])]

	def alpha(self, texture):
		if texture not in self.alphas:
			with self.renderer.ctx:
				self.alphas[texture] = np.frombuffer(texture.read(alignment=1), "u1").reshape(*texture.size[::-1], 4)[:, :, 3] / 255
		return self.alphas[texture]

	def hit(self, item, eye, way, amount, time, firm=False):
		"""視線が最初に当たる所までの距離。当たらなければ None。風の揺れは含めない。firm なら、草などの、カメラを向く板と揺れる部品を通り抜ける。"""
		if item.kind == "particle":
			found = self.sprites([(item, (0, 0, 0), 0)], time)
			return picking.grains(found[1], eye, way) if found else None
		head, best = (item.part or "").partition("/")[0], None
		for data, matrix, textures, node in self._posed(item, amount, time):
			if firm and boards.special(node):
				continue
			name = f"{head}/{node['part']}" if node else item.part if item.part in self.meshes else item.kind
			far = picking.mesh(self.meshes[name], picking.facing(matrix, node, eye), textures, eye, way, time, self.alpha)
			if far is not None and (best is None or far < best):
				best = far
		return best

	def _posed(self, item, amount, time):
		"""(データ, 行列, テクスチャ, 組み立ての部品) の一覧。"""
		found = self.model(item.part) if item.part and self.parts.find(item.part) else None
		if found is None:
			data, textures = self.box(item.kind)
			return [(data, item.matrix, textures, None)]
		if amount:
			# 逆向きの動きを持たない扉（格子戸など）は、どちらからも同じ動きで開く
			clip = amount < 0 and self.clip(item.part, "open_back") or self.clip(item.part, "open")
			pose = animation.pose({**clip, "loop": False}, clip["duration"] * abs(amount)) if clip else {}
		else:
			pose = self.pose(item, time) if item.action else {}
		out = []
		for data, textures, node, slots in found:
			if node is None:
				out.append((data, item.matrix, textures, None))
				continue
			change = pose.get(node["node"]) or {}
			if not change.get("visible", True):
				continue
			if "material" in change:
				head = item.part.partition("/")[0]
				textures = flowing({**textures, **{slots[k]: self._texture(head, v) for k, v in change["material"].items()}}, self._flow(f"{head}/{node['part']}"))
			out.append((data, item.matrix @ animation.node_matrix(node, change), textures, node))
		return out
