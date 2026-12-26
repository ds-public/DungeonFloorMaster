"""環境と画面の演出をフロアに保存していた以前の形から、パーツセットへ移すための変換。"""

import copy
import re

from ..errors import ToolError
from . import environment, fields


def outdated(value):
	"""フロアの JSON が、以前の形か。"""
	return isinstance(value, dict) and ("screen" in value or isinstance(value.get("environments"), list) and any(isinstance(z, dict) for z in value["environments"]))


def convert(value, ids=None):
	"""(DungeonModelMaster に加える環境の一覧, 新しい形のフロアの JSON)。ids は、番号の順の新しい識別名。省けば、今のものを使う。"""
	if not outdated(value):
		raise ToolError("not_needed", "このフロアの環境は、すでにパーツセットのものを使っています")
	try:
		zones, taken = value["environments"], []
		for i, zone in enumerate(zones):
			# 識別名のない古いデータでは、名前を使う。DungeonModelMaster の識別名に使えない文字は、番号で置き換える
			taken.append(ids[i] if ids and i < len(ids) else _free(zone.get("id", zone["name"]), taken))
		if ids and len(ids) != len(zones):
			raise ToolError("arguments", f"識別名は、環境の数と同じ {len(zones)} 個にしてください")
		if len(set(taken)) != len(taken):
			raise ToolError("arguments", "同じ識別名を、2 つの環境に付けられません")
		out = [_whole(zones, i, id, value.get("screen")) for i, id in enumerate(taken)]
	except (KeyError, TypeError, AttributeError) as e:
		raise ToolError("format_invalid", "フロアの環境のデータに誤りがあるため、移せません") from e
	return out, {**{k: v for k, v in value.items() if k != "screen"}, "environments": taken}


def _free(text, taken):
	text = text if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", text) else f"environment_{len(taken)}"
	found, n = text, 2
	while found in taken:
		found, n = f"{text[:fields.NAME_LIMIT - 4]}_{n}", n + 1
	return found


def _whole(zones, index, id, screen):
	"""0 番から引き継いだ項目を加え、それだけで決まる環境にする。既定値と同じ項目は書かない。"""
	full, on = environment.base(), True
	for zone in zones[:1] if index == 0 else (zones[0], zones[index]):
		full["time"], on = zone.get("time", full["time"]), zone.get("screen", {}).get("on", on)
		for group in environment.VALUES:
			full[group].update(copy.deepcopy(zone.get(group, {})))
		for time, own in zone.get("times", {}).items():
			for group, items in own.items():
				if group in environment.VALUES:
					full["times"].setdefault(time, {}).setdefault(group, {}).update(copy.deepcopy(items))
	zone = zones[index]
	out = {"id": id, "name": zone["name"], **({"memo": zone["memo"]} if zone.get("memo") else {}), **({"time": full["time"]} if full["time"] != "custom" else {})}
	for group, base in environment.VALUES.items():
		found = {k: v for k, v in full[group].items() if v != base.get(k)}
		if found:
			out[group] = found
	if full["times"]:
		out["times"] = full["times"]
	if screen and on:
		out["screen"] = copy.deepcopy(screen)
	for own in (out, *out.get("times", {}).values()):
		for layer in own.get("sky", {}).get("layers", ()):
			layer["texture"] = layer["texture"].partition("/")[2]
	if "screen" in out:
		out["screen"]["texture"] = [t.partition("/")[2] for t in out["screen"]["texture"]]
	return out
