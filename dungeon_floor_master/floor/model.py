"""1 フロアのデータ。JSON との変換と、形式の検査を行う。"""

import copy
import re

from ..errors import ToolError
from . import environment, fields, legacy

TYPE, VERSION = "dungeonFloor", 1
LOW, HIGH = 4, 128
WALLS = ("north", "east", "south", "west")
PILLARS = ("pillarNE", "pillarSE", "pillarNW", "pillarSW")
GRIDS = ("cells", "zone", "floor", "floorTurn", "ceiling", "ceilingTurn", *WALLS, *PILLARS)
ANCHORS = ("floor", "ceiling", *WALLS)
PLACES = (*ANCHORS, *PILLARS)
AXES = ("x", "y", "z")		# 壁の置物を回す軸。置物自身の、壁に沿った水平、上下、壁の法線
# スロットの種類 → 番号の上限
SLOTS = {"wall": 15, "floor": 15, "ceiling": 15, "pillar": 15, "prop": 254}
KEYS = ("type", "formatVersion", "id", "description", "size", "loop", "slots", "upperWall", "environments", *GRIDS, "props", "faces")
OPTIONAL = ("partSet", "outside")
# 縮尺は 0.1 刻みで入力する。親子を解消した値を表せるよう、データにはより細かい値も認める
# 1 グリッドに置ける置物の最大数の、選べる範囲と既定値。プロジェクトを作るときに決める
CROWD, CROWD_DEFAULT = (4, 64), 16
OFFSET, SCALE, SCALE_DIGITS, SCALE_INPUT = (-20, 20), (0.01, 3), 4, (0.1, 3)
TEXT_LIMIT = 1000
EFFECT = "effect"
ID_LIMIT = 2 ** 31 - 1
WEIGHT_LIMIT = 1000		# 外側のグリッドに混ぜる割合の上限

_DIGITS = "0123456789ABCDEF"
_PATTERNS = {"cells": "[.#]*", "turn": "[0-3]*", "number": "[0-9A-F]*"}


def slot_of(grid):
	"""グリッドの項目が指すスロットの種類。番号でない項目は None。"""
	return "wall" if grid in WALLS else "pillar" if grid in PILLARS else grid if grid in ("floor", "ceiling") else None


def step(face):
	return {"north": (0, 1), "east": (1, 0), "south": (0, -1), "west": (-1, 0)}[face]


OPPOSITE = {"north": "south", "south": "north", "east": "west", "west": "east"}


class Floor:
	"""グリッドの値は grid[ 項目 ][ y ][ x ] に数値で持つ。cells は 1 が使うグリッド。

	part_set は、このフロアで使うパーツセットの名前。まだ決まっていなければ None とする。
	slots は種類ごとの一覧で、空の番号は None、それ以外は {part, door?, animation?} とする。
	outside は、使わないグリッドと、フロアの端の外に並べる床の {weights: {番号の文字列: 割合}, seed}。なければ None とする。
	environments は、使う環境の識別名を番号の順に並べたもの。中身は、パーツセットが持つ。
	animation がなければパーツの既定の動きを再生し、空の文字列なら再生しない。
	faces は (x, y, 場所) → {passable?, animation?, attributes?} とする。
	"""

	def __init__(self, name, width, height):
		self.id, self.description = name, ""
		self.width, self.height = width, height
		self.loop = {"x": False, "y": False}
		self.slots = {k: [] if k == "prop" else [None] for k in SLOTS}
		self.upper_wall, self.part_set = 0, None
		self.outside = None
		self.environments = ["base"]
		self.grid = {k: [bytearray(width) for _ in range(height)] for k in GRIDS}
		self.props, self.faces = [], {}

	def copy(self):
		return copy.deepcopy(self)

	def inside(self, x, y):
		return 0 <= x < self.width and 0 <= y < self.height

	def used(self, x, y):
		return self.inside(x, y) and self.grid["cells"][y][x] == 1

	def neighbour(self, x, y, face):
		"""隣のグリッド。loop の方向では反対側へつながる。フロアの外なら None。"""
		dx, dy = step(face)
		x, y = x + dx, y + dy
		if self.loop["x"]:
			x %= self.width
		if self.loop["y"]:
			y %= self.height
		return (x, y) if self.inside(x, y) else None

	def slot(self, kind, number):
		"""登録された内容。なければ None。"""
		items = self.slots[kind]
		return items[number] if 0 <= number < len(items) else None

	def uses(self, kind, number):
		"""番号を使っている場所の数。"""
		if kind == "prop":
			return sum(p["slot"] == number for p in self.props)
		if number == 0:
			return 0
		count = sum(row.count(number) for g in GRIDS if slot_of(g) == kind for row in self.grid[g])
		return count + (kind == "wall" and self.upper_wall == number) + (kind == "floor" and bool(self.outside) and str(number) in self.outside["weights"])

	#-----------------------------------------------------------
	# JSON との変換

	def to_json(self):
		out = {"type": TYPE, "formatVersion": VERSION, "id": self.id, "description": self.description, "size": [self.width, self.height], "loop": dict(self.loop)}
		if self.part_set:
			out["partSet"] = self.part_set
		out["slots"] = {k: _write_slots(k, v) for k, v in self.slots.items()}
		out["upperWall"] = self.upper_wall
		if self.outside:
			out["outside"] = {"weights": dict(sorted(self.outside["weights"].items(), key=lambda i: int(i[0]))), "seed": self.outside["seed"]}
		out["environments"] = list(self.environments)
		for k in GRIDS:
			out[k] = ["".join("#."[v] if k == "cells" else _DIGITS[v] for v in row) for row in self.grid[k]]
		out["props"] = [tidy_prop(p) for p in self.props]
		faces = []
		for (x, y, place), value in sorted(self.faces.items(), key=lambda i: (i[0][1], i[0][0], PLACES.index(i[0][2]))):
			found = {k: value[k] for k in ("passable", "animation", "attributes") if k in value and value[k] != {}}
			if found:
				faces.append({"at": [x, y], "face": place, **found})
		out["faces"] = faces
		return out

	@classmethod
	def from_json(cls, value, label=None):
		issues = []
		if isinstance(value, dict) and value.get("type") == TYPE and fields.is_integer(value.get("formatVersion")) and value["formatVersion"] > VERSION:
			raise ToolError("version_newer", "新しい版の本ツールで作られたフロアです。本ツールを更新してください", label)
		if legacy.outdated(value):
			raise ToolError("environment_old", "環境の設定をフロアに保存していた、以前の形のフロアです。環境は、パーツセットに保存する形に変わりました。dfm environment convert で、環境をパーツセットへ移してください", label)
		floor = _read(cls, value, issues)
		if issues:
			raise ToolError("format_invalid", "フロアのデータに誤りがあります", label, issues[:100])
		return floor


def trimmed(items, kind):
	"""後ろの空の番号を除いた一覧。prop 以外は、先頭の「なし」を残す。"""
	items = list(items)
	while items and items[-1] is None and (kind == "prop" or len(items) > 1):
		items.pop()
	return items


def _write_slots(kind, items):
	out = []
	for item in trimmed(items, kind):
		if item is None:
			out.append("")
		elif set(item) == {"part"}:
			out.append(item["part"])
		else:
			out.append({k: item[k] for k in ("part", "door", "animation") if k in item})
	return out


def tidy_prop(prop):
	out = {k: prop[k] for k in ("id", "slot", "at", "anchor", "parent", "mount", "offset", "axis", "rotation", "scale") if k in prop}
	if out.get("axis") == "y":
		del out["axis"]
	out["offset"] = [fields.tidy(v, 2) for v in prop["offset"]]
	out["rotation"] = fields.tidy(prop["rotation"] % 360, 1) % 360
	out["scale"] = fields.tidy(prop["scale"], SCALE_DIGITS)
	for k in ("posture", "animation"):
		if k in prop:
			out[k] = prop[k]
	return out


#-----------------------------------------------------------
# 形式の検査

def _read(cls, value, issues):
	if not fields.keys(value, "", KEYS, OPTIONAL, issues):
		return None
	if value["type"] != TYPE or value["formatVersion"] != VERSION:
		fields.problem(issues, "type", f"type は {TYPE}、formatVersion は {VERSION} にしてください")
	size = value["size"]
	if not isinstance(size, list) or len(size) != 2 or not all(fields.is_integer(v) and LOW <= v <= HIGH for v in size):
		fields.problem(issues, "size", f"[ X, Y ] を、それぞれ {LOW}～{HIGH} の整数にしてください")
		return None
	floor = cls(value["id"], *size)
	fields.name(value["id"], "id", issues)
	floor.description = value["description"]
	if not isinstance(floor.description, str) or len(floor.description) > TEXT_LIMIT:
		fields.problem(issues, "description", f"{TEXT_LIMIT} 文字までの文字列にしてください")
	if fields.keys(value["loop"], "loop", ("x", "y"), (), issues):
		for k in ("x", "y"):
			if not isinstance(value["loop"][k], bool):
				fields.problem(issues, f"loop.{k}", "true か false にしてください")
		floor.loop = {k: value["loop"][k] for k in ("x", "y")}
	if fields.keys(value["slots"], "slots", SLOTS, (), issues):
		for kind in SLOTS:
			_read_slots(floor, kind, value["slots"][kind], issues)
	found = value["environments"]
	if not isinstance(found, list) or not 1 <= len(found) <= environment.LIMIT or len({str(v) for v in found}) != len(found):
		fields.problem(issues, "environments", f"環境の識別名を、重複なしで 1～{environment.LIMIT} 個並べてください")
	else:
		for i, name in enumerate(found):
			fields.name(name, f"environments[{i}]", issues)
		floor.environments = list(found)
	_read_grids(floor, value, issues)
	_read_props(floor, value["props"], issues)
	_read_faces(floor, value["faces"], issues)
	floor.upper_wall = value["upperWall"]
	if not fields.is_integer(floor.upper_wall) or not 0 <= floor.upper_wall <= SLOTS["wall"]:
		fields.problem(issues, "upperWall", f"0～{SLOTS['wall']} の整数にしてください")
	elif floor.upper_wall and floor.slot("wall", floor.upper_wall) is None:
		fields.problem(issues, "upperWall", f"wall の {floor.upper_wall} 番は登録されていません")
	if "outside" in value:
		check_outside(floor, value["outside"], issues)
		floor.outside = copy.deepcopy(value["outside"])
	if "partSet" not in value:
		# 以前の版のフロアには、記録がない
		from . import partset
		floor.part_set = None if issues else partset.guess(floor)
	elif not isinstance(value["partSet"], str) or not re.fullmatch(r"[^/\\\s]{1,64}", value["partSet"]) or value["partSet"] == EFFECT:
		fields.problem(issues, "partSet", "パーツセットの名前にしてください")
	else:
		floor.part_set = value["partSet"]
	return floor


def check_outside(floor, value, issues):
	"""外側のグリッドの指定を調べる。"""
	if not fields.keys(value, "outside", ("weights", "seed"), (), issues):
		return
	if not fields.is_integer(value["seed"]) or not 0 <= value["seed"] <= ID_LIMIT:
		fields.problem(issues, "outside.seed", f"0～{ID_LIMIT} の整数にしてください")
	if not isinstance(value["weights"], dict) or not value["weights"]:
		fields.problem(issues, "outside.weights", "番号 → 割合 を 1 つ以上書いてください")
		return
	for k, v in value["weights"].items():
		number = int(k) if isinstance(k, str) and re.fullmatch(r"[1-9][0-9]?", k) else 0
		if floor.slot("floor", number) is None or not number:
			fields.problem(issues, f"outside.weights.{k}", f"floor の {k} 番は登録されていません")
		if not fields.is_integer(v) or not 1 <= v <= WEIGHT_LIMIT:
			fields.problem(issues, f"outside.weights.{k}", f"割合は 1～{WEIGHT_LIMIT} の整数にしてください")


def part_name(text):
	"""{セット名}/{パーツ名} の形か。"""
	return isinstance(text, str) and re.fullmatch(r"[^/\\\s]{1,64}/[^/\\\s]{1,64}", text) is not None


def animation_name(value, path, issues):
	if not isinstance(value, str) or len(value) > fields.NAME_LIMIT:
		fields.problem(issues, path, "アニメーションの名前は文字列にしてください")


def _read_slots(floor, kind, items, issues):
	path = f"slots.{kind}"
	first = 0 if kind == "prop" else 1
	if not isinstance(items, list) or not first <= len(items) <= SLOTS[kind] + 1:
		return fields.problem(issues, path, f"{first}～{SLOTS[kind] + 1} 件の配列にしてください")
	if first and items[0] != "":
		fields.problem(issues, f"{path}[0]", "先頭は空の文字列にしてください")
	out = []
	for i, item in enumerate(items):
		at = f"{path}[{i}]"
		if item == "":
			out.append(None)
			continue
		entry = {"part": item} if isinstance(item, str) else item
		check_slot(kind, entry, at, issues)
		out.append(dict(entry) if isinstance(entry, dict) else None)
	floor.slots[kind] = out
	return None


def same_part(entry):
	"""同じパーツの登録かを比べる値。同じ枠でも、扉が違えば別のものとする。アニメーションは、配置した場所ごとに変えられるため、比べない。"""
	return entry and (entry["part"], entry.get("door"))


def taken(floor, kind, number):
	"""number 番に登録できないもの。ほかの番号に登録済みの same_part → 番号。今の登録と同じものは、以前から重なっていても選べる。"""
	out = {}
	for i, entry in enumerate(floor.slots[kind]):
		if entry and i != number:
			out.setdefault(same_part(entry), i)
	out.pop(same_part(floor.slot(kind, number)), None)
	return out


def check_slot(kind, entry, path, issues):
	"""1 件の登録の形を調べる。パーツの有無や種類は調べない。"""
	if not fields.keys(entry, path, ("part",), ("door", "animation"), issues):
		return
	if not part_name(entry["part"]):
		fields.problem(issues, f"{path}.part", "{セット名}/{パーツ名} の形にしてください")
	elif entry["part"].startswith(EFFECT + "/"):
		if kind != "prop":
			fields.problem(issues, f"{path}.part", "エフェクトは prop にだけ登録できます")
		if "animation" in entry:
			fields.problem(issues, f"{path}.animation", "エフェクトにはアニメーションを指定できません")
	if "door" in entry:
		if kind != "wall":
			fields.problem(issues, f"{path}.door", "扉は wall にだけ登録できます")
		if not part_name(entry["door"]):
			fields.problem(issues, f"{path}.door", "{セット名}/{パーツ名} の形にしてください")
		if "animation" in entry:
			fields.problem(issues, f"{path}.animation", "扉にはアニメーションを指定できません")
	if "animation" in entry:
		animation_name(entry["animation"], f"{path}.animation", issues)


def _read_grids(floor, value, issues):
	good = True
	for k in GRIDS:
		rows, pattern = value[k], re.compile(_PATTERNS["cells" if k == "cells" else "turn" if k.endswith("Turn") else "number"])
		if not isinstance(rows, list) or len(rows) != floor.height:
			fields.problem(issues, k, f"{floor.height} 行にしてください")
			good = False
			continue
		for y, row in enumerate(rows):
			if not isinstance(row, str) or len(row) != floor.width or not pattern.fullmatch(row):
				fields.problem(issues, f"{k}[{y}]", f"{floor.width} 文字にし、使える文字だけで書いてください")
				good = False
			else:
				floor.grid[k][y] = bytearray(c == "." for c in row) if k == "cells" else bytearray(int(c, 16) for c in row)
	if not good:
		return
	for k in GRIDS:
		kind = slot_of(k)
		known = set(range(len(found) if isinstance(found := value["environments"], list) else 0)) if k == "zone" else {0} | {i for i, s in enumerate(floor.slots[kind]) if s} if kind else None
		for y, row in enumerate(floor.grid[k]):
			if known is not None and not set(row) <= known:
				x = next(i for i, v in enumerate(row) if v not in known)
				fields.problem(issues, f"{k}[{y}]", f"X = {x} の {row[x]} 番は登録されていません")
			if kind in ("wall", "pillar") and any(v and not u for v, u in zip(row, floor.grid["cells"][y])):
				fields.problem(issues, f"{k}[{y}]", "使わないグリッドの壁と柱は 0 にしてください")
			if k.endswith("Turn") and any(t and not n for t, n in zip(row, floor.grid[k[:-4]][y])):
				fields.problem(issues, f"{k}[{y}]", "番号が 0 の場所の回転は 0 にしてください")


def _cell(floor, value, path, issues):
	if not isinstance(value, list) or len(value) != 2 or not all(fields.is_integer(v) for v in value) or not floor.inside(*value):
		fields.problem(issues, path, "フロアの中のグリッドを [ X, Y ] で指定してください")
		return False
	return True


def check_prop(floor, prop, path, issues):
	"""置物 1 個を調べる。親子のつながりは、check_family で調べる。"""
	child = isinstance(prop, dict) and "parent" in prop
	if not fields.keys(prop, path, ("slot", *(("parent",) if child else ("at", "anchor")), "offset", "rotation", "scale"), ("id", "animation", "mount" if child else "axis"), issues):
		return
	for k in ("id", "parent"):
		if k in prop and (not fields.is_integer(prop[k]) or not 1 <= prop[k] <= ID_LIMIT):
			fields.problem(issues, f"{path}.{k}", f"1～{ID_LIMIT} の整数にしてください")
	if "mount" in prop and (not isinstance(prop["mount"], str) or not 1 <= len(prop["mount"]) <= fields.NAME_LIMIT):
		fields.problem(issues, f"{path}.mount", f"取り付け位置の名前は、1～{fields.NAME_LIMIT} 文字の文字列にしてください")
	if not child:
		_cell(floor, prop["at"], f"{path}.at", issues)
	item = floor.slot("prop", prop["slot"]) if fields.is_integer(prop["slot"]) else None
	if item is None:
		fields.problem(issues, f"{path}.slot", f"prop の {prop['slot']} 番は登録されていません")
	if not child and prop["anchor"] not in ANCHORS:
		fields.problem(issues, f"{path}.anchor", f"{'、'.join(ANCHORS)} のどれかにしてください")
	if not isinstance(prop["offset"], list) or len(prop["offset"]) != 3:
		fields.problem(issues, f"{path}.offset", "[ X, Y, Z ] で指定してください")
	else:
		for i, v in enumerate(prop["offset"]):
			fields.number(v, f"{path}.offset[{i}]", *OFFSET, issues, 2)
	if "axis" in prop:
		if prop["axis"] not in AXES:
			fields.problem(issues, f"{path}.axis", f"{'、'.join(AXES)} のどれかにしてください")
		elif prop["axis"] != "y" and prop["anchor"] not in WALLS:
			fields.problem(issues, f"{path}.axis", "床と天井の置物は、y 軸だけで回せます")
	fields.number(prop["rotation"], f"{path}.rotation", -180, 360, issues, 1)
	fields.number(prop["scale"], f"{path}.scale", *SCALE, issues, SCALE_DIGITS)
	if "animation" in prop:
		animation_name(prop["animation"], f"{path}.animation", issues)
		if item and str(item.get("part")).startswith(EFFECT + "/"):
			fields.problem(issues, f"{path}.animation", "エフェクトにはアニメーションを指定できません")


def _read_props(floor, items, issues):
	if not isinstance(items, list):
		return fields.problem(issues, "props", "配列にしてください")
	start = len(issues)
	for i, prop in enumerate(items):
		check_prop(floor, prop, f"props[{i}]", issues)
	if len(issues) > start:
		return None
	floor.props = [tidy_prop(copy.deepcopy(p)) for p in items]
	# 番号のない置物には、空いている番号を付ける
	number = max((p.get("id", 0) for p in floor.props), default=0)
	for i, p in enumerate(floor.props):
		if "id" not in p:
			number += 1
			floor.props[i] = {"id": number, **p}
	check_family(floor.props, "props", issues)
	return None


def check_family(props, path, issues):
	"""番号の重複、存在しない親、ループする参照を調べる。"""
	index, start = {}, len(issues)
	for i, p in enumerate(props):
		if p["id"] in index:
			fields.problem(issues, f"{path}[{i}].id", f"置物の番号 {p['id']} が重複しています")
		index[p["id"]] = i
	for i, p in enumerate(props):
		if "parent" in p and p["parent"] not in index:
			fields.problem(issues, f"{path}[{i}].parent", f"親の置物 {p['parent']} がありません")
	if len(issues) > start:
		return
	done = set()
	for i in range(len(props)):
		seen, j = set(), i
		while j is not None and j not in done:
			if j in seen:
				fields.problem(issues, f"{path}[{i}].parent", f"置物 {props[i]['id']} の親をたどると、元の置物に戻ります")
				break
			seen.add(j)
			j = index[props[j]["parent"]] if "parent" in props[j] else None
		done |= seen


def check_face(place, value, path, issues):
	"""場所ごとの指定の中身を調べる。"""
	if "passable" in value:
		if place not in WALLS:
			fields.problem(issues, f"{path}.passable", "四方の壁だけに指定できます")
		if not isinstance(value["passable"], bool):
			fields.problem(issues, f"{path}.passable", "true か false にしてください")
	if "animation" in value:
		animation_name(value["animation"], f"{path}.animation", issues)
	if "attributes" in value:
		if place not in ("floor", *WALLS):
			fields.problem(issues, f"{path}.attributes", "属性は床と四方の壁だけに付けられます")
		if not isinstance(value["attributes"], dict):
			fields.problem(issues, f"{path}.attributes", "オブジェクトで書いてください")
			return
		for k, v in value["attributes"].items():
			fields.name(k, f"{path}.attributes.{k}", issues)
			if isinstance(v, str):
				if len(v) > TEXT_LIMIT:
					fields.problem(issues, f"{path}.attributes.{k}", f"{TEXT_LIMIT} 文字までにしてください")
			elif not isinstance(v, bool) and (not fields.is_number(v) or abs(v) > 2 ** 53):
				fields.problem(issues, f"{path}.attributes.{k}", "文字列、数値、true、false のどれかにしてください")


def _read_faces(floor, items, issues):
	if not isinstance(items, list):
		return fields.problem(issues, "faces", "配列にしてください")
	for i, item in enumerate(items):
		path = f"faces[{i}]"
		if not fields.keys(item, path, ("at", "face"), ("passable", "animation", "attributes"), issues):
			continue
		if item["face"] not in PLACES:
			fields.problem(issues, f"{path}.face", f"{'、'.join(PLACES)} のどれかにしてください")
			continue
		if not _cell(floor, item["at"], f"{path}.at", issues):
			continue
		check_face(item["face"], item, path, issues)
		key = (*item["at"], item["face"])
		if key in floor.faces:
			fields.problem(issues, path, "同じ場所の指定が 2 件あります。1 件にまとめてください")
		floor.faces[key] = copy.deepcopy({k: v for k, v in item.items() if k not in ("at", "face")})
	return None
