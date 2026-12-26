"""環境ゾーン。項目、範囲、既定値は DungeonModelMaster の表示設定と揃える。

time で時間帯を選ぶと、描画のときに、設定へ dungeon_kit.daytime の値を重ね、その上に times の値を重ねる。
"""

import copy
import re

from . import fields

LIMIT = 16
MEMO_LIMIT = 1000
TIMES = ("morning", "day", "evening", "night")
TIME = ("custom", "clock", *TIMES)

# (種類, 既定値, 範囲か選択肢)
SPEC = {
	"light": {
		"on": ("flag", True, None),
		"kind": ("choice", "point", ("point", "spot")),
		"color": ("color", "#FFDEA9", None),
		"power": ("number", 1.6, (0, 20)),
		"range": ("number", 14, (0.5, 50)),
		"angle": ("number", 38, (5, 80)),
		"offset": ("vector", [0.8, 0.9, 0.6], (-5, 5)),
	},
	"ambient": {
		"color": ("color", "#C8E0E0", None),
		"power": ("number", 0.38, (0, 5)),
	},
	"sun": {
		"on": ("flag", False, None),
		"color": ("color", "#FFF4DC", None),
		"power": ("number", 1, (0, 20)),
		"yaw": ("number", 135, (-360, 360)),
		"pitch": ("number", 50, (0, 90)),
	},
	"fog": {
		"on": ("flag", True, None),
		"color": ("color", "#000000", None),
		"start": ("number", 5, (0, 200)),
		"end": ("number", 27, (0.1, 500)),
		"reach": ("number", 1, (0.1, 3)),
	},
	"sky": {
		"kind": ("choice", "dark", ("dark", "sky", "backdrop")),
		"top": ("color", "#0B1230", None),
		"horizon": ("color", "#232B42", None),
		"darkStart": ("number", 3.5, (0, 50)),
		"darkEnd": ("number", 10, (0.1, 100)),
		"mist": ("number", 0.4, (0, 1)),
		"tint": ("color", "#FFFFFF", None),
		"layers": ("layers", [], None),
	},
	"tone": {
		"saturation": ("number", 1, (0, 3)),
		"brightness": ("number", 1, (0, 3)),
		"contrast": ("number", 1, (0, 3)),
		"tint": ("color", "#FFFFFF", None),
	},
	# フロアの設定（screen）で決めた、画面全体の演出を見せるか
	"screen": {
		"on": ("flag", True, None),
	},
}
# 背景の絵の 1 枚。texture のほかは省略できる
LAYERS = 4
LAYER = {
	"texture": ("texture", "", None),
	"bottom": ("number", 0, (-90, 200)),
	"top": ("number", 8, (-90, 200)),
	"repeat": ("integer", 0, (0, 64)),
	"turn": ("number", 0, (-360, 360)),
	"color": ("color", "#FFFFFF", None),
	"haze": ("number", 0, (0, 1)),
	"far": ("flag", False, None),
}
# 後から加えた項目。0 番になくても、既定値で補って読む
ADDED = {"sun": tuple(SPEC["sun"]), "tone": tuple(SPEC["tone"]), "fog": ("reach",), "sky": ("mist", "tint", "layers"), "screen": tuple(SPEC["screen"])}
# 0 番でも省ける組
EXTRA = ("sun", "tone", "screen")


def base(id="base", name="基本"):
	return {"id": id, "name": name, "time": "custom", **{g: {k: copy.copy(d) for k, (_, d, _) in items.items()} for g, items in SPEC.items()}}


def fill(values):
	"""識別子（id）のない古いデータでは、名前を識別子とする。重なるときは、番号を付ける。"""
	if not isinstance(values, list) or not all(isinstance(z, dict) for z in values):
		return values
	out, used = [], [z["id"] for z in values if "id" in z]
	for zone in values:
		if "id" not in zone and isinstance(zone.get("name"), str):
			zone = {"id": free_id(used, zone["name"]), **zone}
			used.append(zone["id"])
		out.append(zone)
	return out


def free_id(used, text):
	"""used と重ならない識別子。"""
	found, n = text, 2
	while found in used:
		found, n = f"{text[:fields.NAME_LIMIT - 4]}_{n}", n + 1
	return found


def check_value(kind, limit, value, path, issues):
	if kind == "flag" and not isinstance(value, bool):
		fields.problem(issues, path, "true か false にしてください")
	elif kind == "choice" and value not in limit:
		fields.problem(issues, path, f"{'、'.join(limit)} のどれかにしてください")
	elif kind == "color" and not (isinstance(value, str) and fields.COLOR.fullmatch(value)):
		fields.problem(issues, path, "色は #RRGGBB で指定してください")
	elif kind == "number":
		fields.number(value, path, *limit, issues)
	elif kind == "integer" and not (fields.is_integer(value) and limit[0] <= value <= limit[1]):
		fields.problem(issues, path, f"{limit[0]}～{limit[1]} の整数にしてください")
	elif kind == "texture" and not (isinstance(value, str) and re.fullmatch(r"[^/\\\s]{1,64}/[^/\\\s]{1,64}", value)):
		fields.problem(issues, path, "セット名/テクスチャ名 の形で指定してください")
	elif kind == "vector":
		if not isinstance(value, list) or len(value) != 3:
			fields.problem(issues, path, "3 つの数値にしてください")
		else:
			for i, v in enumerate(value):
				fields.number(v, f"{path}[{i}]", *limit, issues)
	elif kind == "layers":
		_layers(value, path, issues)


def _layers(value, path, issues):
	if not isinstance(value, list) or len(value) > LAYERS:
		return fields.problem(issues, path, f"{LAYERS} 枚までの配列にしてください")
	for i, layer in enumerate(value):
		at, start = f"{path}[{i}]", len(issues)
		if fields.keys(layer, at, ("texture",), LAYER, issues):
			for k, v in layer.items():
				if k in LAYER:
					check_value(LAYER[k][0], LAYER[k][2], v, f"{at}.{k}", issues)
			if len(issues) == start and full_layer(layer)["bottom"] >= full_layer(layer)["top"]:
				fields.problem(issues, f"{at}.top", "bottom より大きくしてください")
	return None


def full_layer(layer):
	return {k: layer.get(k, d) for k, (_, d, _) in LAYER.items()}


def _groups(value, path, issues, whole=False):
	"""{組: {項目: 値}} を調べる。whole なら、項目が揃っていることも確かめる。"""
	for group, items in SPEC.items():
		if group not in value:
			continue
		added = ADDED.get(group, ())
		need = [k for k in items if k not in added] if whole else ()
		if fields.keys(value[group], f"{path}.{group}", need, added if whole else items, issues):
			for k, (kind, _, limit) in items.items():
				if k in value[group]:
					check_value(kind, limit, value[group][k], f"{path}.{group}.{k}", issues)


def check(values, issues):
	"""一覧全体を調べる。"""
	if not isinstance(values, list) or not 1 <= len(values) <= LIMIT:
		return fields.problem(issues, "environments", f"1～{LIMIT} 件にしてください")
	start, values, used = len(issues), fill(values), []
	for i, zone in enumerate(values):
		path, old = f"environments[{i}]", [g for g in SPEC if g not in EXTRA]
		if not fields.keys(zone, path, ("id", "name", *old) if i == 0 else ("id", "name"), ("memo", "time", "times", *EXTRA) if i == 0 else ("memo", "time", "times", *SPEC), issues):
			continue
		if fields.name(zone["id"], f"{path}.id", issues) and zone["id"] in used:
			fields.problem(issues, f"{path}.id", "ほかの環境と同じ識別子は使えません")
		used.append(zone["id"])
		fields.name(zone["name"], f"{path}.name", issues)
		if not isinstance(zone.get("memo", ""), str) or len(zone.get("memo", "")) > MEMO_LIMIT:
			fields.problem(issues, f"{path}.memo", f"{MEMO_LIMIT} 文字までの文字列にしてください")
		if "time" in zone:
			check_value("choice", TIME, zone["time"], f"{path}.time", issues)
		_groups(zone, path, issues, i == 0)
		if "times" in zone and fields.keys(zone["times"], f"{path}.times", (), TIMES, issues):
			for name, own in zone["times"].items():
				if name in TIMES and fields.keys(own, f"{path}.times.{name}", (), SPEC, issues):
					_groups(own, f"{path}.times.{name}", issues)
	if len(issues) > start:
		return None
	for i in range(len(values)):
		full = resolve(values, i)
		for at, own in (("", {}), *((f".times.{t}", v) for t, v in full["times"].items())):
			for group, low, high in (("fog", "start", "end"), ("sky", "darkStart", "darkEnd")):
				merged = {**full[group], **own.get(group, {})}
				if merged[low] >= merged[high]:
					fields.problem(issues, f"environments[{i}]{at}.{group}.{high}", f"{low} より大きくしてください")
	return None


def resolve(values, index):
	"""0 番の設定と既定値で補った、すべての項目。times は、時間帯ごとに変えた項目だけを持つ。"""
	out = {**base(), "times": {}}
	for zone in values[:1] if index == 0 else (values[0], values[index]):
		out["time"] = zone.get("time", out["time"])
		for group in SPEC:
			out[group].update(copy.deepcopy(zone.get(group, {})))
		for time, own in zone.get("times", {}).items():
			for group, items in own.items():
				out["times"].setdefault(time, {}).setdefault(group, {}).update(copy.deepcopy(items))
	return out


def _tidy(kind, value):
	return [full_layer(v) for v in value] if kind == "layers" else value


def _own(source, against):
	"""組ごとに、against と異なる項目だけを、決まった順番で残す。against が None なら、あるものをすべて残す。"""
	out = {}
	for group, items in SPEC.items():
		given = {k: _tidy(items[k][0], source[group][k]) for k in items if k in source.get(group, {})}
		found = {k: v for k, v in given.items() if against is None or k not in against.get(group, {}) or v != against[group][k]}
		if found:
			out[group] = found
	return out


def compact(values):
	"""1 番以降から、0 番と同じ項目を除き、項目の順番を揃える。"""
	first, out = resolve(values, 0), []
	for i, zone in enumerate(fill(values)):
		new = {k: zone[k] for k in ("id", "name", "memo") if zone.get(k)}
		time = first["time"] if i == 0 else zone.get("time", first["time"])
		if i == 0 or time != first["time"]:
			new["time"] = time
		new.update(_own(first, None) if i == 0 else _own(zone, first))
		if i == 0 and new["screen"]["on"]:
			# 使わないフロアに、項目を増やさない
			del new["screen"]
		times = {t: _own(zone["times"][t], first["times"].get(t, {}) if i else None) for t in TIMES if t in zone.get("times", {})}
		times = {t: v for t, v in times.items() if v}
		if times:
			new["times"] = times
		out.append(new)
	return out


def exchange(values, a, b, presets):
	"""a 番と b 番を入れ替えた一覧。0 番はほかの番号の元になるため、0 番が替わるときは、どの環境の見た目も変わらないように書き直す。presets は、時間帯ごとの決まった値。"""
	if 0 not in (a, b):
		values = list(values)
		values[a], values[b] = values[b], values[a]
		return values
	full = [{**resolve(values, i), **{k: zone[k] for k in ("id", "name", "memo") if zone.get(k)}} for i, zone in enumerate(fill(values))]
	full[a], full[b] = full[b], full[a]
	for zone in full[1:]:
		# 新しい 0 番が時間帯ごとに変えている項目は、書かなければ引き継いでしまう。変えていない環境には、今の値を書く
		for time, groups in full[0]["times"].items():
			for group, items in groups.items():
				own = zone["times"].setdefault(time, {}).setdefault(group, {})
				for k in items:
					own.setdefault(k, _shown(zone, presets[time], group, k))
	return compact(full)


def _shown(zone, preset, group, key):
	"""時間帯ごとの値を変えていない項目が、その時間帯に示す値。zone は resolve の値。"""
	value = preset.get(group, {}).get(key, zone[group][key])
	return "backdrop" if (group, key, value) == ("sky", "kind", "dark") else copy.deepcopy(value)


def textures(zone):
	"""背景に使う絵の名前。zone は resolve の値。"""
	found = [v["texture"] for own in (zone, *zone["times"].values()) for v in own.get("sky", {}).get("layers", ())]
	return list(dict.fromkeys(found))
