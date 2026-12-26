"""2 つのフロアの違いを、人が読める形にまとめる。"""

from collections import Counter

from . import family, model

SAMPLES = 20


def floors(old, new):
	"""変わった項目の一覧。{path, before, after} か、グリッドの項目では {path, count, cells}。"""
	out = []
	for key in ("id", "description", "size", "loop", "upperWall"):
		_add(out, key, old[key], new[key])
	_add(out, "partSet", old.get("partSet"), new.get("partSet"))
	_add(out, "outside", old.get("outside"), new.get("outside"))
	_add(out, "screen", old.get("screen"), new.get("screen"))
	for kind in model.SLOTS:
		_items(out, f"slots.{kind}", old["slots"][kind], new["slots"][kind])
	_items(out, "environments", old["environments"], new["environments"])
	for key in model.GRIDS:
		cells = []
		for y in range(max(len(old[key]), len(new[key]))):
			a, b = (rows[y] if y < len(rows) else "" for rows in (old[key], new[key]))
			cells += [[x, y] for x in range(max(len(a), len(b))) if a[x:x + 1] != b[x:x + 1]]
		if cells:
			out.append({"path": key, "count": len(cells), "cells": cells[:SAMPLES]})
	_items(out, "props", old["props"], new["props"])
	a, b = ({(*f["at"], f["face"]): f for f in value["faces"]} for value in (old, new))
	for key in sorted({*a, *b}):
		_add(out, "faces." + ",".join(map(str, key)), a.get(key), b.get(key))
	return out


def _add(out, path, old, new):
	if old != new:
		out.append({"path": path, "before": old, "after": new})


def _items(out, path, old, new):
	for i in range(max(len(old), len(new))):
		_add(out, f"{path}[{i}]", old[i] if i < len(old) else None, new[i] if i < len(new) else None)


def cells(old, new):
	"""中身の違うグリッド。大きさが違えば None。"""
	if (old.width, old.height) != (new.width, new.height):
		return None
	out = set()
	for grid in model.GRIDS:
		for y, (a, b) in enumerate(zip(old.grid[grid], new.grid[grid])):
			if a != b:
				out |= {(x, y) for x, (i, j) in enumerate(zip(a, b)) if i != j}
	if old.faces != new.faces:
		out |= {k[:2] for k in {*old.faces, *new.faces} if old.faces.get(k) != new.faces.get(k)}
	if old.props != new.props:
		a, b = (Counter((*root["at"], repr(p)) for p, root in zip(f.props, family.roots(f))) for f in (old, new))
		out |= {k[:2] for k in ((a - b) + (b - a))}
	return out
