"""フロアごとのパーツセット。1 つのフロアでは、1 つのセットだけを使う。

スロットのパーツは {セット名}/{名前} で指す。エフェクトは、セットに属さない。環境は、セットの中の識別名で指す。
"""

from collections import Counter

from ..errors import ToolError
from . import environment, inspect, model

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


def names(floor):
	"""使っている名前の一覧。エフェクトは除く。"""
	return [v for items in floor.slots.values() for s in items if s for v in (s["part"], s.get("door")) if v and _head(v) != model.EFFECT]


def guess(floor):
	"""セットの記録がない以前のフロアで、最も多く使っているセット。"""
	found = Counter(map(_head, names(floor))).most_common(1)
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


def replace(floor, name, parts, environments, preview):
	"""セットを name に変え、同じ識別名のものに置き換える。

	使っているものが新しいセットになければ、何も変えずに止める。どこにも置いていないスロットは、空にする。
	parts は新しいセットの {識別名: 情報}、environments は新しいセットの環境の識別名。
	基本の環境が新しいセットになければ、セットの先頭のものにする。(空にしたスロット, 入れられなかった種類) を返す。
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
	busy = environment.used(floor)
	lost += [f"環境 {e}" for i, e in enumerate(floor.environments) if i and i in busy and e not in environments]
	if not lost:
		first = floor.environments[0] if floor.environments[0] in environments else environments[0]
		kept = [first, *(e for i, e in enumerate(floor.environments) if i in busy and e != first and i)]
		table = bytes(kept.index(floor.environments[i]) if 0 < i < len(floor.environments) and floor.environments[i] in kept else 0 for i in range(256))
		new.environments, new.grid["zone"] = kept, [row.translate(table) for row in floor.grid["zone"]]
	if lost:
		lost = list(dict.fromkeys(lost))
		raise ToolError("set_lacks", f"パーツセット {name} に、フロア {floor.id} で使っている次のものがないため、変えられません: {_listed(lost)}", floor.id, [{"path": n, "message": "新しいパーツセットにありません"} for n in lost])
	missing = fill(new, parts, preview)
	floor.part_set, floor.slots, floor.environments, floor.grid["zone"] = new.part_set, new.slots, new.environments, new.grid["zone"]
	return emptied, missing


def _fits(kind, entry, found):
	"""新しいパーツを、同じ番号で使えるか。"""
	part = found["part"]
	return inspect.KINDS.get(part["kind"]) == kind and (part["kind"] == "doorWall") == ("door" in entry) and found.get("door", {"kind": "door"})["kind"] == "door"
