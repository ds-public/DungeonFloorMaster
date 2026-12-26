"""調べるコマンド。ファイルを変えない。"""

import json

from ..errors import ToolError
from ..files import about, history, jsonio, view as views
from ..files.project import FLOORS, SUFFIX
from ..floor import cells, compare, environment, inspect, model, rules


def register(b):
	b.add("list", run_list, "フロアとパーツセットの一覧")
	p = b.add("parts", run_parts, "使えるパーツ、寸法、アニメーションの名前")
	p.add_argument("--kind", help="種類で絞る")
	p = b.add("show", run_show, "フロアの設定、または 1 グリッドの全内容")
	p.add_argument("floor")
	p.add_argument("cell", nargs="?", help="X,Y")
	b.group("environment", "環境（光、フォグ、空、演出など）。中身は DungeonModelMaster で作り、パーツセットに保存する")
	p = b.add("environment list", run_environments, "フロアで選べる環境の番号、識別名、名前と、塗ってあるグリッドの数")
	p.add_argument("floor")
	p = b.add("check", run_check, "検査")
	p.add_argument("floor", nargs="?")
	p.add_argument("--all", action="store_true", help="場所を省略せずに返す")
	b.add("view", run_view, "人間が見ているフロア、選択中の場所、視点")
	p = b.add("history", run_history, "変更の履歴。新しい順")
	p.add_argument("--limit", type=int, default=20)
	p = b.add("diff", run_diff, "変更の前後の差")
	p.add_argument("number", nargs="?", type=int, help="履歴の番号。省略時は最後の変更")


def where(issue):
	"""問題の場所を表す文字列。"""
	out = [issue["target"]] if issue.get("target") else []
	if "slot" in issue:
		out.append(f"スロット {issue['slot']}")
	if "places" in issue:
		out.append(" ".join(",".join(map(str, p)) for p in issue["places"]) + (f" など {issue['count']} か所" if issue["count"] > len(issue["places"]) else ""))
	return " ".join(out) + ": " if out else ""


def inspect_floor(project, floor, info=True):
	return inspect.everything(floor, project.parts, info)


def cell(text, floor=None):
	"""X,Y を読む。"""
	try:
		x, y = (int(v) for v in text.split(","))
	except ValueError as e:
		raise ToolError("arguments", f"グリッドは X,Y で指定してください: {text}") from e
	if floor and not floor.inside(x, y):
		raise ToolError("value_invalid", f"{x},{y} はフロアの外です。大きさは {floor.width},{floor.height} です", floor.id)
	return x, y


def run_list(args, project):
	settings, floors, sets, warnings = project.settings, [], [], []
	for name in settings["floors"]:
		try:
			f = project.load(name)
			floors.append({"id": f.id, "file": name, "size": [f.width, f.height], "partSet": f.part_set, "description": f.description})
		except ToolError as e:
			floors.append({"id": None, "file": name, "error": e.code})
			warnings.append({"level": "warning", **e.to_json()})
	for item in settings["partSets"]:
		found = project.parts.sets[item["name"]]
		sets.append({"name": item["name"], "path": item["path"], "parts": None if found is None else len(found)})
		if found is None:
			warnings.append({"level": "warning", "code": "set_missing", "message": f"パーツセットを読めません: {item['path']}", "target": item["name"]})
	name, memo = project.name, about.read(project.root).get("memo", "")
	data = {"project": name, "memo": memo, "folder": str(project.root), "floors": floors, "partSets": sets, "effects": settings["effects"], "maxPropsPerCell": project.crowd, "preview": project.preview}
	lines = [f"プロジェクト: {name}", *(f"　{line}" for line in memo.splitlines())]
	lines += [f"フロア\t{f['id'] or '（読めません）'}\t{f['file']}" + (f"\t{f['size'][0]}×{f['size'][1]}\t{f['partSet'] or 'パーツセットなし'}" if f["id"] else "") for f in floors]
	lines += [f"パーツセット\t{s['name']}\t{'読めません' if s['parts'] is None else str(s['parts']) + ' パーツ'}\t{s['path']}" for s in sets]
	lines += [f"エフェクト\t{e['id']}\t{e['name']}\t{e.get('memo', '')}" for e in settings["effects"]]
	lines.append(f"1 グリッドの置物の最大数\t{project.crowd}")
	lines.append("プレビュー\t{0[0]}×{0[1]}\t縦の画角 {1} 度".format(*(project.preview[k] for k in ("size", "fov"))))
	return 0, data, lines, warnings


def run_parts(args, project):
	out = []
	for name, parts in project.parts.sets.items():
		for p in (parts or {}).values():
			slot = inspect.KINDS.get(p["kind"], "door" if p["kind"] == "door" else None)
			if args.kind in (None, p["kind"], slot):
				size = [round(b - a, 3) for a, b in zip(p["bounds"]["min"], p["bounds"]["max"])]
				out.append({"part": f"{name}/{p['id']}", "kind": p["kind"], "slot": slot, "description": p.get("description", ""), **{k: p[k] for k in ("name", "memo") if p.get(k)}, "size": size, "bounds": p["bounds"], "animations": [a["name"] for a in p.get("animations", [])], "idle": p.get("idle"), "mounts": p.get("mounts", []), "placement": p.get("placement")})
	lines = [f"{p['part']}\t{p['kind']}\t{'×'.join(map(str, p['size']))}\t{p['description']}" + (f"\t名前: {p['name']}" if "name" in p else "") + (f"\t{'、'.join(a + '（既定）' * (a == p['idle']) for a in p['animations'])}" if p["animations"] else "") for p in out]
	return 0, {"parts": out}, lines, []


def run_show(args, project):
	name = project.resolve(args.floor)
	floor = project.load(name)
	if args.cell:
		x, y = cell(args.cell, floor)
		data = {"at": [x, y], "used": floor.used(x, y)}
		for grid in model.GRIDS[1:]:
			number, kind = floor.grid[grid][y][x], model.slot_of(grid)
			data[grid] = number if kind is None else {"slot": number, **((floor.slot(kind, number) or {}) if number else {})}
		view = rules.View(floor, project.parts)
		data["passable"] = {f: view.move(x, y, f) is not None for f in model.WALLS} if floor.used(x, y) else {}
		data["props"] = [{"index": i, **p, "part": floor.slot("prop", p["slot"])["part"]} for i, p in enumerate(floor.props[j] for j in cells.at_cell(floor, [x, y]))]
		data["maxProps"] = project.crowd
		data["faces"] = {place: v for (fx, fy, place), v in floor.faces.items() if (fx, fy) == (x, y)}
	else:
		value = floor.to_json()
		data = {k: value[k] for k in ("id", "description", "size", "loop", "slots", "upperWall", "environments")}
		data["partSet"] = floor.part_set
		data["outside"] = value.get("outside")
		data["file"] = name
		data["counts"] = {"cells": sum(map(sum, floor.grid["cells"])), "props": len(floor.props), "faces": len(floor.faces)}
		data["uses"] = {kind: {str(i): floor.uses(kind, i) for i, s in enumerate(items) if s} for kind, items in floor.slots.items()}
	return 0, data, jsonio.dumps(data).splitlines(), []


def run_environments(args, project):
	"""フロアで選べる環境。"""
	floor, out = project.load(project.resolve(args.floor)), []
	for i, name in enumerate(environment.listing(floor, project.parts)):
		found = environment.about(floor, project.parts, name)
		out.append({"index": i, "id": name, "name": found["name"], "memo": found.get("memo", ""), "time": found["time"], "used": sum(v == i and u for row, cells_ in zip(floor.grid["zone"], floor.grid["cells"]) for v, u in zip(row, cells_)) if i < len(floor.environments) else 0, "known": name in environment.known(floor, project.parts)})
	return 0, {"partSet": floor.part_set, "environments": out}, [f"{e['index']}\t{e['id']}\t{e['name']}\t{e['used']} グリッド" + (f"\t{e['memo']}" if e["memo"] else "") + ("" if e["known"] else "\t（パーツセットにありません）") for e in out], []


def run_view(args, project):
	value = views.read(project)
	data = {"floor": project.identifier(value["floor"]), "file": value["floor"], **{k: value[k] for k in ("cell", "facing", "pitch", "distance", "openDoors", "selected", "clock")}}
	lines = [f"フロア: {data['floor']}", f"グリッド: {data['cell'][0]},{data['cell'][1]}", f"向き: {data['facing']}"]
	return 0, data, lines + ([f"選択中: {','.join(map(str, data['selected']))}"] if data["selected"] else []), []


def run_check(args, project):
	names = [project.resolve(args.floor)] if args.floor else project.settings["floors"]
	issues, seen = [], {}
	for name in names:
		try:
			floor = project.load(name)
		except ToolError as e:
			issues.append({"level": "error", **e.to_json()})
			continue
		issues += inspect_floor(project, floor)
	for name in project.settings["floors"]:
		try:
			seen.setdefault(str(project.identifier(name)).casefold(), []).append(name)
		except ToolError:
			continue
	for same in seen.values():
		if len(same) > 1 and set(same) & set(names):
			issues.append({"level": "error", "code": "floor_id_duplicate", "message": f"識別名が重複しています: {'、'.join(same)}", "target": project.identifier(same[0])})
	listed = set(project.settings["floors"])
	if not args.floor:
		for path in sorted((project.data / FLOORS).glob("*" + SUFFIX)):
			if path.name[:-len(SUFFIX)] not in listed:
				issues.append({"level": "info", "code": "floor_unlisted", "message": "一覧にないフロアのファイルがあります", "target": project.label(path)})
	count = {k: sum(i["level"] == k for i in issues) for k in ("error", "warning", "info")}
	issues = inspect.grouped(issues, 1000 if args.all else 10)
	labels = {"error": "エラー", "warning": "警告", "info": "情報"}
	lines = [f"{labels[i['level']]}: {where(i)}{i['message']}" for i in issues]
	lines += [f"  {j['path']}: {j['message']}" for i in issues for j in i.get("issues", [])]
	lines.append(f"エラー {count['error']}、警告 {count['warning']}、情報 {count['info']}")
	return 3 if count["error"] or count["warning"] else 0, {"count": count, "issues": issues}, lines, []


CHANGES = {"added": "追加", "removed": "削除", "changed": "変更"}
SOURCES = {"ai": "AI", "human": "人間", "outside": "ツールの外"}


def run_history(args, project):
	out = []
	for number in reversed(history.numbers(project)[-args.limit:] if args.limit > 0 else []):
		value = history.load(project, number)
		out.append({k: value[k] for k in ("number", "time", "source", "command", "work", "undo", "redo") if k in value} | {"files": [c["path"] for c in value["changes"]]})
	undo, redo = history.stacks(project)
	lines = [f"{e['number']}\t{e['time']}\t{SOURCES[e['source']]}\t{e['command'] or '（ツールの外で変更）'}" for e in out]
	return 0, {"entries": out, "nextUndo": undo[-1] if undo else None, "nextRedo": redo[-1] if redo else None}, lines, []


def run_diff(args, project):
	known = history.numbers(project)
	if not known:
		return 0, {"files": []}, ["履歴はありません"], []
	entry = history.load(project, args.number if args.number is not None else known[-1])
	files, lines = [], [f"履歴 {entry['number']}: {entry['command'] or '（ツールの外で変更）'}"]
	for change in entry["changes"]:
		old, new = (json.loads(history.content(project, change[k])) if change[k] else None for k in ("before", "after"))
		item = {"path": change["path"], "change": "added" if old is None else "removed" if new is None else "changed"}
		lines.append(f"{CHANGES[item['change']]}\t{change['path']}")
		if old and new:
			if change["path"].endswith(SUFFIX):
				item["changes"] = compare.floors(old, new)
			else:
				item["changes"] = [{"path": k, "before": old.get(k), "after": new.get(k)} for k in new if old.get(k) != new[k]]
			for c in item["changes"]:
				lines.append(f"  {c['path']}: {c['count']} グリッド" if "count" in c else f"  {c['path']}: {json.dumps(c['before'], ensure_ascii=False)} → {json.dumps(c['after'], ensure_ascii=False)}")
		files.append(item)
	return 0, {"number": entry["number"], "files": files}, lines, []
