"""環境（光、フォグ、空、色味、画面の演出）。中身は、DungeonModelMaster がパーツセットに保存する。本ツールは、選んで使うだけとする。

フロアには、使う環境の識別名を並べ、グリッドの zone に、その番号を書く。0 番が、フロアの基本の環境になる。
"""

import copy

from ..errors import ToolError

LIMIT = 16
TIMES = ("morning", "day", "evening", "night")
# セットが環境を持たないときと、見つからない環境の値。項目は DungeonModelMaster と揃える
VALUES = {
	"light": {"on": True, "kind": "point", "color": "#FFDEA9", "power": 1.6, "range": 14, "angle": 38, "offset": [0.8, 0.9, 0.6]},
	"ambient": {"color": "#C8E0E0", "power": 0.38},
	"sun": {"on": False, "color": "#FFF4DC", "power": 1, "yaw": 135, "pitch": 50},
	"fog": {"on": True, "color": "#000000", "start": 5, "end": 27, "reach": 1},
	"sky": {"kind": "dark", "top": "#0B1230", "horizon": "#232B42", "darkStart": 3.5, "darkEnd": 10, "mist": 0.4, "tint": "#FFFFFF", "layers": []},
	"tone": {"saturation": 1, "brightness": 1, "contrast": 1, "tint": "#FFFFFF"},
}


def base(id="base", name="基本"):
	return {"id": id, "name": name, "time": "custom", **copy.deepcopy(VALUES), "times": {}}


def of_set(name, values):
	"""書き出されたパーツセットの環境の一覧。値がそろうよう補い、絵の名前を {セット名}/{絵} にする。環境のないセットでは、既定のもの 1 つとする。"""
	out = []
	for value in values or [{"id": "base", "name": "基本"}]:
		new = base(value["id"], value.get("name") or value["id"])
		new.update({k: value[k] for k in ("memo", "time", "times", "screen") if value.get(k)})
		for group in VALUES:
			new[group].update(value.get(group, {}))
		new = copy.deepcopy(new)
		for own in (new, *new["times"].values()):
			for layer in own.get("sky", {}).get("layers", ()):
				layer["texture"] = f"{name}/{layer['texture']}"
		if "screen" in new:
			new["screen"]["texture"] = [f"{name}/{t}" for t in new["screen"]["texture"]]
		out.append(new)
	return out[:LIMIT]


#-----------------------------------------------------------
# フロアの番号との対応

def known(floor, parts):
	"""フロアのパーツセットの環境（{識別名: 内容}）。セットが決まっていなければ既定のもの、読めなければ空。"""
	return {e["id"]: e for e in (parts.environments(floor.part_set) if floor.part_set else of_set("", None))}


def used(floor):
	"""グリッドに塗ってある番号。0 番は、いつも使っているものとする。"""
	return {0}.union(*map(set, floor.grid["zone"]))


def listing(floor, parts):
	"""選べる環境の識別名を、番号の順に並べたもの。フロアにあるものに続けて、セットのほかの環境を並べる。続きの番号は、使うとフロアに加わる。

	使っておらず、セットにもなくなったものの番号は、ほかの環境に譲る。
	"""
	out, found = list(floor.environments), known(floor, parts)
	rest, busy = [i for i in found if i not in out], used(floor)
	for n in range(1, len(out)):
		if rest and out[n] not in found and n not in busy:
			out[n] = rest.pop(0)
	return (out + rest)[:LIMIT]


def enlist(floor, parts, number):
	"""番号の環境を、フロアに加えておく。"""
	items = listing(floor, parts)
	if not 0 <= number < len(items):
		raise ToolError("not_found", f"環境 {number} はありません。0～{len(items) - 1} から選んでください", floor.id)
	floor.environments = items[:max(len(floor.environments), number + 1)]


def about(floor, parts, id):
	"""識別名の環境の内容。セットになければ、既定の値で示す。"""
	return known(floor, parts).get(id) or base(id, id)


def values(floor, parts):
	"""フロアの番号の順に並べた、環境の内容。"""
	found = known(floor, parts)
	return [found.get(i) or base(i, i) for i in floor.environments]


#-----------------------------------------------------------
# ゲームに組み込む形

def packed(items, presets):
	"""ゲームに組み込む (環境の一覧, 画面の演出)。演出がなければ None。

	ゲームでは、1 番以降に書いていない項目を 0 番から引き継ぐため、0 番と同じ項目を省く。演出は、最初に見つかったものを
	フロアのものとし、降らせない環境に screen.on を、違う演出の環境に、その演出の項目を書く。
	"""
	screens = [e.get("screen") for e in items]
	screen = next(filter(None, screens), None)
	full = [{**copy.deepcopy(e), "screen": {"on": e.get("screen") is not None or screen is None}} for e in items]
	first, out = full[0], []
	for i, (zone, own) in enumerate(zip(full, screens)):
		if i:
			# 0 番が時間帯ごとに変えている項目は、書かなければ引き継いでしまうため、変えていない環境には、今の値を書く
			for time, groups in first["times"].items():
				for group, keys in groups.items():
					for k in keys:
						zone["times"].setdefault(time, {}).setdefault(group, {}).setdefault(k, _shown(zone, presets[time], group, k))
		new = {k: zone[k] for k in ("id", "name", "memo") if zone.get(k)}
		if i == 0 or zone["time"] != first["time"]:
			new["time"] = zone["time"]
		new.update(_own(zone, first if i else {}))
		if i == 0 and first["screen"]["on"]:
			del new["screen"]
		times = {t: _own(zone["times"][t], first["times"].get(t, {}) if i else {}) for t in TIMES if t in zone["times"]}
		times = {t: v for t, v in times.items() if v}
		if own and own != screen:
			new["screen"] = {**new.get("screen", {}), **own}
		out.append({**new, **({"times": times} if times else {})})
	return out, screen


def _shown(zone, preset, group, key):
	"""時間帯ごとの値を変えていない項目が、その時間帯に示す値。"""
	value = preset.get(group, {}).get(key, zone[group][key])
	return "backdrop" if (group, key, value) == ("sky", "kind", "dark") else copy.deepcopy(value)


def _own(source, against):
	"""組ごとに、against と異なる項目だけを残す。"""
	out = {}
	for group in (*VALUES, "screen"):
		found = {k: v for k, v in source.get(group, {}).items() if k not in against.get(group, {}) or v != against[group][k]}
		if found:
			out[group] = found
	return out
