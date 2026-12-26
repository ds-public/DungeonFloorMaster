"""フロアを変える操作。どれも Floor をその場で変え、結果の要点を返す。"""

import copy

from ..errors import ToolError
from . import environment, family, fields, model, screen


def _checked(issues, message):
	if issues:
		raise ToolError("value_invalid", f"{message}: {issues[0]['message']}", issues[0]["path"], issues)


def set_values(floor, items):
	"""loop.x、upperWall、description を変える。"""
	for key, value in items.items():
		if key in ("loop.x", "loop.y"):
			if not isinstance(value, bool):
				raise ToolError("value_invalid", f"{key} は true か false にしてください")
			floor.loop[key[-1]] = value
		elif key == "upperWall":
			if not fields.is_integer(value) or not 0 <= value <= model.SLOTS["wall"] or (value and floor.slot("wall", value) is None):
				raise ToolError("value_invalid", "upperWall は 0 か、登録済みの壁の番号にしてください")
			floor.upper_wall = value
		elif key == "description":
			if not isinstance(value, str) or len(value) > model.TEXT_LIMIT:
				raise ToolError("value_invalid", f"description は {model.TEXT_LIMIT} 文字までの文字列にしてください")
			floor.description = value
		else:
			raise ToolError("arguments", f"変えられない項目です: {key}。loop.x、loop.y、upperWall、description を指定できます")


def set_outside(floor, weights=None, seed=None, clear=False):
	"""使わないグリッドと、フロアの端の外に並べる床。weights は 番号 → 割合。seed だけを変えることもできる。"""
	if clear:
		if weights is not None or seed is not None:
			raise ToolError("arguments", "clear は、ほかの指定と一緒に使えません")
		floor.outside = None
		return
	if weights is None and not floor.outside:
		raise ToolError("arguments", "weights を指定してください。例: 2:3,3:1")
	old = floor.outside or {"seed": 1}
	value = {"weights": {str(k): int(v) if v == int(v) else v for k, v in weights.items()} if weights is not None else old["weights"], "seed": old["seed"] if seed is None else seed}
	issues = []
	model.check_outside(floor, value, issues)
	_checked(issues, "外側のグリッドを変えられません")
	floor.outside = value


def set_screen(floor, clear=False, **given):
	"""画面全体の演出。given は変える項目。"""
	if clear:
		if given:
			raise ToolError("arguments", "clear は、ほかの指定と一緒に使えません")
		floor.screen = None
		return
	missing = [k for k in screen.NEED if k not in given and not floor.screen]
	if missing:
		raise ToolError("arguments", f"{'と'.join(missing)} を指定してください。例: --texture forest/leaf_green --motion leaf")
	value, issues = screen.changed(floor.screen, given), []
	screen.check(value, issues)
	_checked(issues, "画面全体の演出を変えられません")
	floor.screen = screen.full(value)


def resize(floor, width, height, force=False):
	"""東と北の端を動かす。縮めて失われるものがあれば、force がない限り止める。"""
	if not all(model.LOW <= v <= model.HIGH for v in (width, height)):
		raise ToolError("value_invalid", f"大きさは {model.LOW}～{model.HIGH} にしてください")
	def lost(x, y):
		return x >= width or y >= height
	cells = [[x, y] for y in range(floor.height) for x in range(floor.width) if lost(x, y) and floor.used(x, y)]
	props = {i for i, root in enumerate(family.roots(floor)) if lost(*root["at"])}
	faces = [k for k in floor.faces if lost(k[0], k[1])]
	out = {"cells": len(cells), "props": len(props), "faces": len(faces)}
	if any(out.values()) and not force:
		raise ToolError("content_lost", f"縮めると、グリッド {len(cells)}、置物 {len(props)}、場所ごとの指定 {len(faces)} が失われます。よければ --force を付けてください", floor.id,
			[{"path": f"{x},{y}", "message": "使っているグリッド"} for x, y in cells[:20]])
	for k in model.GRIDS:
		rows = [row[:width] + bytearray(max(0, width - floor.width)) for row in floor.grid[k][:height]]
		floor.grid[k] = rows + [bytearray(width) for _ in range(height - len(rows))]
	floor.width, floor.height = width, height
	floor.props = [p for i, p in enumerate(floor.props) if i not in props]
	floor.faces = {k: v for k, v in floor.faces.items() if not lost(k[0], k[1])}
	return out


#-----------------------------------------------------------
# スロット

def _number(kind, number):
	low = 0 if kind == "prop" else 1
	if not low <= number <= model.SLOTS[kind]:
		raise ToolError("value_invalid", f"{kind} の番号は {low}～{model.SLOTS[kind]} です")


def set_slot(floor, kind, number, entry):
	_number(kind, number)
	issues = []
	model.check_slot(kind, entry, f"slots.{kind}[{number}]", issues)
	_checked(issues, "登録できません")
	other = model.taken(floor, kind, number).get(model.same_part(entry))
	if other is not None:
		raise ToolError("slot_duplicate", f"{' と '.join(filter(None, model.same_part(entry)))} は、{kind} の {other} 番に登録済みです", floor.id)
	items = floor.slots[kind]
	items += [None] * (number + 1 - len(items))
	items[number] = dict(entry)
	return {"uses": floor.uses(kind, number)}


def clear_slot(floor, kind, number):
	_number(kind, number)
	if floor.slot(kind, number) is None:
		raise ToolError("not_found", f"{kind} の {number} 番は登録されていません")
	uses = floor.uses(kind, number)
	if uses:
		raise ToolError("slot_used", f"{kind} の {number} 番は {uses} か所で使っているため、空にできません")
	floor.slots[kind][number] = None
	floor.slots[kind] = model.trimmed(floor.slots[kind], kind)


def swap_slot(floor, kind, a, b):
	"""番号を入れ替える。マップの番号も直し、見た目を変えない。"""
	_number(kind, a)
	_number(kind, b)
	if floor.slot(kind, a) is None and floor.slot(kind, b) is None:
		raise ToolError("not_found", f"{kind} の {a} 番と {b} 番は、どちらも登録されていません")
	items = floor.slots[kind]
	items += [None] * (max(a, b) + 1 - len(items))
	items[a], items[b] = items[b], items[a]
	floor.slots[kind] = model.trimmed(floor.slots[kind], kind)
	change = {a: b, b: a}
	if kind == "prop":
		for p in floor.props:
			p["slot"] = change.get(p["slot"], p["slot"])
		return
	table = bytes(change.get(i, i) for i in range(256))
	for g in model.GRIDS:
		if model.slot_of(g) == kind:
			floor.grid[g] = [row.translate(table) for row in floor.grid[g]]
	if kind == "wall":
		floor.upper_wall = change.get(floor.upper_wall, floor.upper_wall)
	if kind == "floor" and floor.outside:
		floor.outside["weights"] = {str(change.get(int(k), int(k))): v for k, v in floor.outside["weights"].items()}


#-----------------------------------------------------------
# 環境ゾーン

def _zone(floor, index):
	if not 0 <= index < len(floor.environments):
		raise ToolError("not_found", f"環境ゾーン {index} はありません")


def set_environment(floor, index, items):
	"""items は fog.end や times.night.fog.color のような項目名 → 値。値が None なら、0 番と同じに戻す。"""
	_zone(floor, index)
	values = copy.deepcopy(floor.environments)
	for key, value in items.items():
		group, _, k = key.partition(".")
		if key in ("id", "name", "memo", "time"):
			if value is None:
				if key in ("id", "name"):
					raise ToolError("arguments", f"{key} は省けません")
				values[index].pop(key, None)
			else:
				values[index][key] = value
		elif group == "times":
			_set_time(values[index], key, value)
		elif group not in environment.SPEC or k not in environment.SPEC[group]:
			raise ToolError("arguments", f"知らない項目です: {key}")
		elif value is None:
			if index == 0:
				values[0].setdefault(group, {})[k] = copy.copy(environment.SPEC[group][k][1])
			else:
				values[index].get(group, {}).pop(k, None)
		else:
			values[index].setdefault(group, {})[k] = value
	issues = []
	environment.check(values, issues)
	_checked(issues, "環境ゾーンを変えられません")
	floor.environments = environment.compact(values)


def _set_time(zone, key, value):
	"""時間帯ごとの値。None なら、その時間帯のはじめの値に戻す。"""
	_, time, group, k = [*key.split("."), "", "", ""][:4]
	if key.count(".") != 3 or time not in environment.TIMES or k not in environment.SPEC.get(group, {}):
		raise ToolError("arguments", f"知らない項目です: {key}")
	own = zone.setdefault("times", {}).setdefault(time, {}).setdefault(group, {})
	if value is None:
		own.pop(k, None)
	else:
		own[k] = value


def add_environment(floor, id, items):
	"""id は識別子。名前と説明は、items の name と memo で決める。名前を省くと、識別子と同じになる。"""
	if len(floor.environments) >= environment.LIMIT:
		raise ToolError("limit", f"環境ゾーンは {environment.LIMIT} 件までです")
	floor.environments.append({"id": id, "name": id})
	try:
		set_environment(floor, len(floor.environments) - 1, items)
	except ToolError:
		floor.environments.pop()
		raise
	return len(floor.environments) - 1


def swap_environment(floor, a, b, presets):
	"""番号を入れ替える。グリッドの番号も直し、見た目を変えない。

	0 番を入れ替えるとき、使わないグリッドの番号は変えない。これから作る空間は、新しい 0 番になる。
	"""
	_zone(floor, a)
	_zone(floor, b)
	if a == b:
		return
	floor.environments = environment.exchange(floor.environments, a, b, presets)
	change, keep = {a: b, b: a}, 0 in (a, b)
	for row, used in zip(floor.grid["zone"], floor.grid["cells"]):
		row[:] = bytes(v if keep and not u else change.get(v, v) for v, u in zip(row, used))


def remove_environment(floor, index):
	"""後ろの番号を詰め、グリッドの番号も直す。"""
	_zone(floor, index)
	if index == 0:
		raise ToolError("value_invalid", "0 番は基本の設定なので、消せません")
	uses = sum(row.count(index) for row in floor.grid["zone"])
	if uses:
		raise ToolError("environment_used", f"環境ゾーン {index} は {uses} グリッドで使っているため、消せません")
	del floor.environments[index]
	table = bytes(i - 1 if index < i else i for i in range(256))
	floor.grid["zone"] = [row.translate(table) for row in floor.grid["zone"]]
