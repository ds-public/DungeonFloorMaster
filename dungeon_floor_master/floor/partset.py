"""フロアごとのパーツセット。1 つのフロアでは、1 つのセットだけを使う。

スロット、背景の絵、画面に降らせる絵は、どれも {セット名}/{名前} で指す。エフェクトは、セットに属さない。
"""

from collections import Counter

from ..errors import ToolError
from . import inspect, model

# 空間作成で使う番号に、始めから入れておく種類 → (呼び名, 欠けると困ること)。ないと困らないものは None
FIRST = {
	"wall": ("壁", "空間を作れません"),
	"floor": ("床", "作った空間に床を敷けません"),
	"ceiling": ("天井", None),
	"pillar": ("柱", None),
}
SHOWN = 10		# エラーに並べる名前の数


def _head(name):
	return name.partition("/")[0]


def _pictures(value):
	"""texture の値を、置き換えられるよう、持ち主と一緒に返す。"""
	if isinstance(value, dict):
		for key, item in value.items():
			if key == "texture":
				yield value
			else:
				yield from _pictures(item)
	elif isinstance(value, list):
		for item in value:
			yield from _pictures(item)


def names(floor):
	"""使っている名前の一覧。エフェクトは除く。"""
	out = [v for items in floor.slots.values() for s in items if s for v in (s["part"], s.get("door")) if v]
	for owner in _pictures([floor.environments, floor.screen]):
		out += owner["texture"] if isinstance(owner["texture"], list) else [owner["texture"]]
	return [n for n in out if n and _head(n) != model.EFFECT]


def guess(floor):
	"""セットの記録がない以前のフロアで、最も多く使っているセット。スロットになければ、絵から決める。"""
	slots = [v for items in floor.slots.values() for s in items if s for v in (s["part"], s.get("door")) if v and _head(v) != model.EFFECT]
	found = Counter(map(_head, slots or names(floor))).most_common(1)
	return found[0][0] if found else None


def foreign(floor):
	"""フロアのセットではない名前。"""
	return [n for n in dict.fromkeys(names(floor)) if _head(n) != floor.part_set] if floor.part_set else []


def guard(before, after):
	"""変更で、ほかのセットのものが加わっていれば止める。以前から混ざっているものは、直せるように残す。"""
	if not after.part_set:
		after.part_set = guess(after)
	known = foreign(before)
	added = [n for n in foreign(after) if n not in known]
	if added:
		raise ToolError("set_mixed", f"フロア {after.id} で使えるのは、パーツセット {after.part_set} だけです: {_listed(added)}", after.id)


def _listed(items):
	return "、".join(items[:SHOWN]) + (f" ほか {len(items) - SHOWN} 個" if len(items) > SHOWN else "")


def _choices(kind, parts, preview):
	"""その種類の 1 番に入れるパーツの候補。DungeonModelMaster で決めた初期の割り当てを優先する。"""
	given = preview.get("walls" if kind == "wall" else kind)
	given = [v.get("part") if isinstance(v, dict) else v for v in (given if isinstance(given, list) else [given])]
	return [*(n for n in given if isinstance(n, str) and parts.get(n, {}).get("kind") == kind), *(n for n, p in parts.items() if p["kind"] == kind)]


def fill(floor, parts, preview):
	"""空間作成に使う 1 番が空なら、セットのパーツを入れる。parts は {識別名: 情報}。入れられなかった種類を返す。"""
	missing = []
	for kind in FIRST:
		if floor.slot(kind, 1) is not None:
			continue
		found = _choices(kind, parts, preview)
		if found:
			items = floor.slots[kind]
			items += [None] * (2 - len(items))
			# ほかの番号に登録していないものを優先する。すべて登録済みでも、1 番は空間作成に使うため、空けておかない
			used = {e["part"] for e in items if e}
			items[1] = {"part": next((n for n in (f"{floor.part_set}/{f}" for f in found) if n not in used), f"{floor.part_set}/{found[0]}")}
		else:
			missing.append(kind)
	return missing


def lack(kinds):
	"""欠けた種類のうち、知らせるものの文。"""
	return [f"{FIRST[k][0]}のパーツがないため、{FIRST[k][1]}" for k in kinds if FIRST[k][1]]


def lacking(parts):
	"""セットに 1 つもない種類。"""
	return [k for k in FIRST if not any(p["kind"] == k for p in parts.values())]


def replace(floor, name, parts, textures, preview):
	"""セットを name に変え、同じ識別名のものに置き換える。

	使っているものが新しいセットになければ、何も変えずに止める。どこにも置いていないスロットは、空にする。
	parts は新しいセットの {識別名: 情報}、textures は新しいセットの絵の識別名。(空にしたスロット, 入れられなかった種類) を返す。
	"""
	new, lost, emptied = floor.copy(), [], []
	new.part_set = name
	for kind, items in new.slots.items():
		for number, entry in enumerate(items):
			if entry is None or _head(entry["part"]) == model.EFFECT:
				continue
			ids = {k: entry[k].partition("/")[2] for k in ("part", "door") if k in entry}
			fresh = {**entry, **{k: f"{name}/{v}" for k, v in ids.items()}}
			if not all(v in parts for v in ids.values()) or not _fits(kind, fresh, {k: parts[v] for k, v in ids.items()}):
				if new.uses(kind, number):
					lost += ids.values()
				else:
					items[number] = None
					emptied.append(f"{kind} {number}")
				continue
			items[number] = fresh
		new.slots[kind] = model.trimmed(items, kind)
	for owner in _pictures([new.environments, new.screen]):
		many = isinstance(owner["texture"], list)
		found = [t.partition("/")[2] for t in (owner["texture"] if many else [owner["texture"]]) if t]
		lost += [t for t in found if t not in textures]
		if found:
			owner["texture"] = [f"{name}/{t}" for t in found] if many else f"{name}/{found[0]}"
	if lost:
		lost = list(dict.fromkeys(lost))
		raise ToolError("set_lacks", f"パーツセット {name} に、フロア {floor.id} で使っている次のものがないため、変えられません: {_listed(lost)}", floor.id, [{"path": n, "message": "新しいパーツセットにありません"} for n in lost])
	missing = fill(new, parts, preview)
	floor.part_set, floor.slots, floor.environments, floor.screen = new.part_set, new.slots, new.environments, new.screen
	return emptied, missing


def _fits(kind, entry, found):
	"""新しいパーツを、同じ番号で使えるか。"""
	part = found["part"]
	return inspect.KINDS.get(part["kind"]) == kind and (part["kind"] == "doorWall") == ("door" in entry) and found.get("door", {"kind": "door"})["kind"] == "door"
