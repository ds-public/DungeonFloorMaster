"""マップを変えるコマンドと、地図の表示。引数は operations の定義から作る。"""

import argparse
import re
import sys
from pathlib import Path

from ..errors import ToolError
from ..files import STATE, jsonio, view as views
from ..floor import cells, environment, family, model, operations, partset, region, rules, textmap
from ..layout.stage import FAR, NEAR
from .manage import done, floor_change

GROUPS = {"prop": "置物", "stairs": "階段", "face": "場所ごとの指定", "slot": "スロット"}


def option(name):
	return "--" + re.sub("([A-Z])", lambda m: "-" + m[1].lower(), name)


def reader(kind):
	"""operations の型を、argparse の型にする。"""
	def read(text):
		try:
			return kind.text(text)
		except ToolError as e:
			raise argparse.ArgumentTypeError(e.message) from e
	return read


def register(b):
	for name, text in GROUPS.items():
		b.group(name, text)
	for name, operation in operations.OPERATIONS.items():
		if not operation.command:
			continue
		head = name.partition(" ")[0]
		p = b.add(name, run_operation, operation.text, True, joined=head != name and head not in GROUPS)
		p.set_defaults(operation=name)
		p.add_argument("floor")
		for param in operation.params:
			_argument(p, name, param)
		if name == "copy":
			p.add_argument("--to-floor", metavar="フロア", help="コピー先のフロア")
	p = b.add("apply", run_apply, "複数の操作をまとめて行う。1 つでも失敗したら何も変えない", True)
	p.add_argument("floor")
	p.add_argument("--file", required=True, help="操作の一覧の JSON。- で標準入力")
	p = b.add("map", run_map, "文字の地図")
	p.add_argument("floor")
	p.add_argument("--rect", type=reader(operations.RECT), metavar=operations.RECT.label)
	p.add_argument("--layer", choices=textmap.LAYERS, help="床、天井、柱、環境ゾーンの番号の地図")
	b.group("render", "画像の作成")
	p = b.add("render plan", run_plan, "2D の地図画像")
	p.add_argument("floor")
	p.add_argument("--rect", type=reader(operations.RECT), metavar=operations.RECT.label)
	p.add_argument("--size", type=int, default=0, help="1 グリッドの画素数。省略時は大きさから決める")
	p.add_argument("--out", help="保存先の PNG")
	p = b.add("render view", run_view, "プレビュー画像。--cell か --view current で視点を決める")
	p.add_argument("floor", nargs="?", help="--view current では省略できる")
	p.add_argument("--cell", type=reader(operations.CELL), metavar=operations.CELL.label)
	p.add_argument("--facing", choices=model.WALLS, help="向き。省略時は north")
	p.add_argument("--pitch", type=float, help="視線の上下。上向きが正（度）。-89～89")
	p.add_argument("--distance", type=float, help=f"表示距離（m）。{NEAR:.0f}～{FAR:.0f}。省略時はフォグの終わり")
	p.add_argument("--open", dest="opened", nargs="+", default=[], type=reader(operations.PLACE), metavar=operations.PLACE.label, help="開いておく扉。カメラから見て奥へ開く")
	p.add_argument("--time", type=float, default=0.0, metavar="秒", help="灯りや草など、続けて再生するアニメーションの時刻")
	p.add_argument("--clock", choices=environment.TIMES, help="time が clock の環境ゾーンの時間帯。省略時は day")
	p.add_argument("--no-effects", action="store_true", help="エフェクトの枠と名前を描かない")
	p.add_argument("--view", choices=["current"], help="人間と同じ視点にする")
	p.add_argument("--size", type=_size, metavar="幅x高さ", help="画像の大きさ。省略時は、プロジェクトのプレビューの縦横比で 960x540 に収まる大きさ")
	p.add_argument("--out", help="保存先の PNG")


def _size(text):
	found = re.fullmatch(r"(\d{2,4})[x×,](\d{2,4})", text)
	size = tuple(map(int, found.groups())) if found else (0, 0)
	if not all(16 <= v <= 3840 for v in size):
		raise argparse.ArgumentTypeError("幅x高さを、それぞれ 16～3840 で指定してください")
	return size


def _fitted(size, area=(960, 540)):
	"""縦横比を保って area に収めた大きさ。"""
	rate = min(b / a for a, b in zip(size, area))
	return tuple(max(16, round(v * rate)) for v in size)


def _argument(p, name, param):
	kind, help = param.type, param.help or None
	if (name, param.name) == ("draw", "map"):
		p.add_argument("--file", dest="map", required=True, type=read_text, help="文字の地図。- で標準入力")
	elif (name, param.name) == ("face set", "places"):
		p.add_argument("places", nargs="*", type=_place_or_attribute, metavar="X,Y,場所|名前=値", help="場所と、付ける属性")
	elif (name, param.name) == ("face set", "attributes"):
		return
	elif kind is operations.FLAG:
		p.add_argument(option(param.name), dest=param.name, action="store_true", default=None, help=help)
	elif param.positional:
		p.add_argument(param.name, nargs="*" if param.many else None if param.required else "?", type=reader(kind), metavar=param.name if param.name == "kind" else kind.label if param.type is not operations.TEXT and param.type is not operations.INTEGER else param.name, help=help)
	elif param.many:
		p.add_argument(option(param.name), dest=param.name, action="append", type=reader(kind), metavar=kind.label, help=help)
	else:
		p.add_argument(option(param.name), dest=param.name, required=param.required, type=reader(kind), metavar=kind.label, help=help)


def _place_or_attribute(text):
	return reader(operations.OBJECT if "=" in text else operations.PLACES)(text)


def read_text(path):
	try:
		data = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
		return data.decode("utf-8-sig")
	except (OSError, UnicodeDecodeError) as e:
		raise argparse.ArgumentTypeError(f"ファイルを読めません: {path}") from e


def _values(args):
	operation = operations.OPERATIONS[args.operation]
	out = {}
	for p in operation.params:
		value = getattr(args, p.name, None)
		if value is not None and value != []:
			out[p.name] = value
	if args.operation == "face set":
		items = out.pop("places", [])
		places, attributes = [i for i in items if isinstance(i, list)], {k: v for i in items if isinstance(i, dict) for k, v in i.items()}
		out.update({"places": places} if places else {}, **({"attributes": attributes} if attributes else {}))
	return out


def run_operation(args, project):
	values = _values(args)
	if getattr(args, "to_floor", None):
		return _copy_between(args, project, values)
	floor, (result, warnings) = floor_change(args, project, lambda f: operations.run(f, project.parts, args.operation, values))
	return done(f"{floor.id}: {operations.OPERATIONS[args.operation].text.partition('。')[0]}" + _summary(result), warnings, **result)


def _copy_between(args, project, values):
	source, name = project.load(project.resolve(args.floor)), project.resolve(args.to_floor)
	target = project.load(name)
	before, old = family.crowds(target), target.copy()
	result = region.copy_region(source, target, project.parts, **values)
	cells.check_crowd(target, before, project.parts)
	partset.guard(old, target)
	project.save(name, target)
	return done(f"{source.id} から {target.id} へコピーしました" + _summary(result), **result)


LABELS = {"cells": "グリッド", "faces": "面", "places": "か所", "changed": "変更", "corners": "角", "removed": "削除", "uses": "使用", "index": "グリッドの中の番号", "id": "id", "lostProps": "消えた置物", "lostFaces": "消えた指定", "seed": "seed", "fitted": "位置を合わせた置物"}


def _summary(result):
	texts = [f"{LABELS[k]} {v}" for k, v in result.items() if k in LABELS and not (k.startswith("lost") and not v)]
	return f"（{'、'.join(texts)}）" if texts else ""


def run_apply(args, project):
	value = jsonio.parse(read_text(args.file), args.file)
	floor, (results, warnings) = floor_change(args, project, lambda f: operations.run_all(f, project.parts, value))
	return done(f"{floor.id}: {len(results)} 個の操作を行いました", warnings, results=results)


def run_map(args, project):
	floor = project.load(project.resolve(args.floor))
	lines, notes = textmap.draw(floor, project.parts, args.rect, args.layer)
	return 0, {"id": floor.id, "size": [floor.width, floor.height], "map": "\n".join(lines), "notes": notes}, [*lines, *([""] if notes else []), *notes], []


def run_plan(args, project):
	from ..preview import plan
	name = project.resolve(args.floor)
	floor = project.load(name)
	image = plan.draw(rules.View(floor, project.parts), args.rect, args.size)
	path = _save(project, image, args.out, f"{name}_plan.png")
	return 0, {"file": str(path), "size": list(image.size)}, [str(path)], []


def _save(project, image, out, name):
	path = Path(out).resolve() if out else project.root / STATE / "renders" / name
	path.parent.mkdir(parents=True, exist_ok=True)
	image.save(path)
	return path


def _eye(args, project):
	"""(フロアのファイル名, グリッド, 向き, 視線の上下, 表示距離, 開いている扉, 時間帯)。"""
	if args.view:
		if args.cell or args.facing:
			raise ToolError("arguments", "--view current と、--cell や --facing は同時に指定できません")
		value = views.read(project)
		if args.floor and project.resolve(args.floor) != value["floor"]:
			raise ToolError("view_missing", f"人間が見ているのは、別のフロア（{project.identifier(value['floor'])}）です", args.floor)
		return value["floor"], value["cell"], value["facing"], value["pitch"], value["distance"], value["openDoors"], value["clock"]
	if not args.floor or not args.cell:
		raise ToolError("arguments", "フロアと --cell を指定するか、--view current を指定してください")
	return project.resolve(args.floor), args.cell, args.facing or "north", 0, None, [], None


def run_view(args, project):
	from dungeon_kit.render import Renderer

	from ..layout import walk
	from ..layout.arrange import HEADING
	from ..preview import plan
	from ..preview.scene import Scene
	name, cell, facing, pitch, distance, opened, clock = _eye(args, project)
	pitch, distance = pitch if args.pitch is None else args.pitch, distance if args.distance is None else args.distance
	if not -89 <= pitch <= 89 or distance is not None and not NEAR <= distance <= FAR:
		raise ToolError("value_invalid", f"--pitch は -89～89、--distance は {NEAR:.0f}～{FAR:.0f} で指定してください")
	if not 0 <= args.time < 1e6:
		raise ToolError("value_invalid", "--time は 0 以上の秒数で指定してください")
	floor = project.load(name)
	if not floor.inside(*cell):
		raise ToolError("value_invalid", f"{cell[0]},{cell[1]} はフロアの外です。大きさは {floor.width},{floor.height} です", floor.id)
	view = rules.View(floor, project.parts)
	doors = walk.doors(view, opened)
	for x, y, face in args.opened:
		if not floor.inside(x, y) or face not in model.WALLS or not view.door(x, y, face):
			raise ToolError("value_invalid", f"{x},{y},{face} に扉はありません", floor.id)
		edge = view.edge(x, y, face)
		doors.setdefault(edge, walk.facing(view, cell, edge))
	try:
		renderer = Renderer(args.size or _fitted(project.preview["size"]))
	except Exception as e:
		raise ToolError("render_unavailable", f"3D の描画を始められません: {e}") from e
	with renderer:
		scene = Scene(project, floor, renderer, cell, distance, args.clock or clock)
		scene.effects = not args.no_effects
		image = scene.draw(HEADING[facing], pitch, opened=doors, time=args.time)
		plan.label(image, scene.marks)
		used, warnings = scene.stage.distance, scene.library.warnings
	path = _save(project, image, args.out, f"{name}_view.png")
	return 0, {"file": str(path), "size": list(image.size), "floor": floor.id, "cell": list(cell), "facing": facing, "pitch": pitch, "distance": used, "openDoors": [list(d) for d in sorted(doors)]}, [str(path)], warnings
