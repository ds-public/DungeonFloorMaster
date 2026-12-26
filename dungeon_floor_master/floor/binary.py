"""ゲームに組み込むバイナリ形式。並びは documents/09-Deploy.md の第 2 章に示す。"""

import json
import struct
import zlib

from ..errors import ToolError
from . import family, model

MAGIC, VERSION = b"DFLB", 5
HEADER = struct.Struct("<4s5H2B3I")
OUTSIDE = struct.Struct("<BH")
PROP, POSTURE, ATTRIBUTE, ANIMATION = struct.Struct("<4B3h3H"), struct.Struct("<I4h"), struct.Struct("<4BHd"), struct.Struct("<4BH")
INHERIT = 0xFFFF	# アニメーションの指定なし。置物はスロットに、スロットはパーツの既定の動きに従う
LIMIT = 0xFFFF
SCALE, FINE = 10 ** model.SCALE_DIGITS, 10 ** family.POSTURE_DIGITS

# グリッドの 64 ビット整数での、(項目, 位置, 幅)
BITS = (
	("floor", 0, 4), ("floorTurn", 4, 2), ("ceiling", 6, 4), ("ceilingTurn", 10, 2),
	*((w, 12 + 4 * i, 4) for i, w in enumerate(model.WALLS)), *((p, 28 + 4 * i, 4) for i, p in enumerate(model.PILLARS)),
	("cells", 44, 1), ("zone", 53, 4),
)
PASSABLE = 45


class Strings:
	"""文字列の表。0 番は空の文字列とする。"""

	def __init__(self):
		self.index = {"": 0}

	def __call__(self, text):
		number = self.index.setdefault(text, len(self.index))
		if number >= LIMIT:
			raise ToolError("limit", f"フロアで使う文字列の種類が、{LIMIT} 個を超えています")
		return number

	def pack(self):
		out = [struct.pack("<H", len(self.index))]
		for text in self.index:
			data = text.encode("utf-8")
			if len(data) > LIMIT:
				raise ToolError("limit", f"文字列が {LIMIT} バイトを超えています")
			out += [struct.pack("<H", len(data)), data]
		return b"".join(out)


def encode(floor, zones, screen):
	"""置物の親子は、先に解消しておく。zones と screen は、environment.packed の値。"""
	strings = Strings()
	name = strings(floor.id)
	slots = []
	for kind in model.SLOTS:
		items = model.trimmed(floor.slots[kind], kind)
		slots.append(struct.pack("<B", len(items)))
		for item in items:
			item = item or {}
			slots.append(struct.pack("<H", strings(item.get("part", ""))))
			if kind == "wall":
				slots.append(struct.pack("<H", strings(item.get("door", ""))))
			slots.append(struct.pack("<H", strings(item["animation"]) if "animation" in item else INHERIT))
	passable = {}
	for (x, y, place), value in floor.faces.items():
		if "passable" in value:
			passable[x, y] = passable.get((x, y), 0) | (1 if value["passable"] else 2) << PASSABLE + 2 * model.WALLS.index(place)
	cells = bytearray()
	for y in range(floor.height):
		rows = [(floor.grid[g][y], shift) for g, shift, _ in BITS]
		for x in range(floor.width):
			value = passable.get((x, y), 0)
			for row, shift in rows:
				value |= row[x] << shift
			cells += value.to_bytes(8, "little")
	props = []
	for p in floor.props:
		offset = [round(v * 100) for v in p["offset"]]
		animation = strings(p["animation"]) if "animation" in p else INHERIT
		props.append(PROP.pack(p["at"][0], p["at"][1], p["slot"], model.ANCHORS.index(p["anchor"]), *offset, round(p["rotation"] * 10) % 3600, round(p["scale"] * SCALE), animation))
	postures = [POSTURE.pack(i, *(round(v * FINE) for v in p["posture"])) for i, p in enumerate(floor.props) if "posture" in p]
	attributes, animations = [], []
	for (x, y, place), value in sorted(floor.faces.items(), key=lambda i: (i[0][1], i[0][0], model.PLACES.index(i[0][2]))):
		where = model.PLACES.index(place)
		for k, v in value.get("attributes", {}).items():
			kind, number = (0, float(v)) if isinstance(v, bool) else (2, float(strings(v))) if isinstance(v, str) else (1, float(v))
			attributes.append(ATTRIBUTE.pack(x, y, where, kind, strings(k), number))
		if "animation" in value:
			animations.append(ANIMATION.pack(x, y, where, 0, strings(value["animation"])))
	around = sorted((int(k), v) for k, v in floor.outside["weights"].items()) if floor.outside else []
	outside = [struct.pack("<I", floor.outside["seed"]), *(OUTSIDE.pack(*i) for i in around)] if around else []
	header = HEADER.pack(MAGIC, VERSION, floor.loop["x"] | floor.loop["y"] << 1, floor.width, floor.height, name, floor.upper_wall, len(around), len(props), len(attributes), len(animations))
	zones = json.dumps(zones, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
	screen = json.dumps(screen, ensure_ascii=False, separators=(",", ":")).encode("utf-8") if screen else b""
	body = b"".join([header, strings.pack(), *slots, *outside, bytes(cells), *props, struct.pack("<I", len(postures)), *postures, *attributes, *animations, struct.pack("<I", len(zones)), zones, struct.pack("<I", len(screen)), screen])
	return body + struct.pack("<I", zlib.crc32(body))


def decode(data):
	"""(Floor, 環境の一覧, 画面の演出) を返す。description は含まれないため、空になる。"""
	if len(data) < HEADER.size + 4 or data[:4] != MAGIC:
		raise ToolError("binary_invalid", "フロアのバイナリではありません")
	body, (check,) = data[:-4], struct.unpack("<I", data[-4:])
	if zlib.crc32(body) != check:
		raise ToolError("binary_invalid", "フロアのバイナリが壊れています")
	_, version, loop, width, height, name, upper, around, props, attributes, animations = HEADER.unpack_from(body)
	if version != VERSION:
		raise ToolError("binary_invalid", f"対応していない版です: {version}")
	at = HEADER.size

	def read(layout):
		nonlocal at
		out = struct.unpack_from("<" + layout, body, at)
		at += struct.calcsize("<" + layout)
		return out
	strings = []
	for _ in range(read("H")[0]):
		size, = read("H")
		strings.append(body[at:at + size].decode("utf-8"))
		at += size
	floor = model.Floor(strings[name], width, height)
	floor.loop, floor.upper_wall = {"x": bool(loop & 1), "y": bool(loop & 2)}, upper
	for kind in model.SLOTS:
		items = []
		for _ in range(read("B")[0]):
			*names, animation = read("HHH" if kind == "wall" else "HH")
			part, *door = (strings[i] for i in names)
			items.append({"part": part, **({"door": door[0]} if door and door[0] else {}), **({} if animation == INHERIT else {"animation": strings[animation]})} if part else None)
		floor.slots[kind] = items
	if around:
		seed, = read("I")
		floor.outside = {"weights": {str(k): v for k, v in (read("BH") for _ in range(around))}, "seed": seed}
	for y in range(height):
		for x in range(width):
			value, = read("Q")
			for g, shift, size in BITS:
				floor.grid[g][y][x] = value >> shift & (1 << size) - 1
			for i, wall in enumerate(model.WALLS):
				found = value >> PASSABLE + 2 * i & 3
				if found:
					floor.faces[x, y, wall] = {"passable": found == 1}
	for _ in range(props):
		x, y, slot, anchor, a, b, c, rotation, scale, animation = read(PROP.format[1:])
		prop = {"slot": slot, "at": [x, y], "anchor": model.ANCHORS[anchor], "offset": [a / 100, b / 100, c / 100], "rotation": rotation / 10, "scale": scale / SCALE}
		if animation != INHERIT:
			prop["animation"] = strings[animation]
		floor.props.append(model.tidy_prop(prop))
	for _ in range(read("I")[0]):
		i, *posture = read(POSTURE.format[1:])
		floor.props[i]["posture"] = [model.fields.tidy(v / FINE, family.POSTURE_DIGITS) for v in posture]
		floor.props[i] = model.tidy_prop(floor.props[i])
	for _ in range(attributes):
		x, y, where, kind, key, value = read(ATTRIBUTE.format[1:])
		value = bool(value) if kind == 0 else strings[int(value)] if kind == 2 else int(value) if value == int(value) else value
		floor.faces.setdefault((x, y, model.PLACES[where]), {}).setdefault("attributes", {})[strings[key]] = value
	for _ in range(animations):
		x, y, where, _, name = read(ANIMATION.format[1:])
		floor.faces.setdefault((x, y, model.PLACES[where]), {})["animation"] = strings[name]
	size, = read("I")
	zones, screen = json.loads(body[at:at + size].decode("utf-8")), None
	floor.environments = [z["id"] for z in zones]
	at += size
	size, = read("I")
	if size:
		screen = json.loads(body[at:at + size].decode("utf-8"))
	if at + size != len(body):
		raise ToolError("binary_invalid", "フロアのバイナリの長さが合いません")
	return floor, zones, screen
