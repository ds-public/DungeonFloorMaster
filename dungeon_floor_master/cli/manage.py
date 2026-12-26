"""プロジェクト、フロア、環境ゾーン、作業状態、履歴を変えるコマンド。"""

import argparse
import json
import re
from pathlib import Path

from ..errors import ToolError
from ..files import STATE, about, history, lock, project as projects, work
from ..floor import edit, fields, model, partset


def register(b):
	b.group("project", "プロジェクトとパーツセット")
	p = b.add("project new", run_project_new, "プロジェクトの作成", True)
	p.set_defaults(open=False, make=make_project)
	p.add_argument("folder")
	p.add_argument("--name", help="省略時はフォルダの名前")
	p.add_argument("--memo", default="", help="プロジェクトの説明")
	p.add_argument("--max-props", type=int, default=model.CROWD_DEFAULT, metavar="個数", help="1 グリッドに置ける置物の最大数。{}～{}。作った後は変えられない".format(*model.CROWD))
	p = b.add("project describe", run_describe, "プロジェクトの名前と説明の変更。履歴には残らない")
	p.add_argument("--name")
	p.add_argument("--memo", help="空の文字で消す")
	p = b.add("project remove-set", run_remove_set, "パーツセットの解除", True)
	p.add_argument("name")
	p = b.add("project set-path", run_set_path, "パーツセットの場所の変更", True)
	p.add_argument("name")
	p.add_argument("path", metavar="ファイル", help="移した先の {セット名}.set.json")
	p = b.add("project preview", run_preview, "プレビューの解像度（縦横比）と、カメラの縦の画角", True)
	p.add_argument("--size", type=resolution, metavar="幅x高さ", help="想定する画面の解像度")
	p.add_argument("--fov", type=float, metavar="度", help=f"縦の画角。{projects.ANGLES[0]}～{projects.ANGLES[1]}")
	b.groups[("project", "effect")] = b.groups[("project",)].add_parser("effect", help="エフェクトの登録").add_subparsers(dest="_2", required=True, parser_class=type(b.parser))
	for word, run, text in (("add", run_effect_add, "エフェクトの登録"), ("set", run_effect_set, "エフェクトの表示する名前、説明、大きさの変更"), ("remove", run_effect_remove, "エフェクトの登録の解除")):
		p = b.add(f"project effect {word}", run, text, True)
		p.add_argument("id", help="識別子。スロットには effect/{識別子} で登録する")
		if word != "remove":
			p.add_argument("--name", help="表示する名前。省くと、識別子と同じになる" if word == "add" else "表示する名前")
			p.add_argument("--memo", help="説明")
			p.add_argument("--size", type=numbers(3), metavar="幅,高さ,奥行き", help="目印の大きさ（m）")

	b.group("floor", "フロアの作成と設定")
	p = b.add("floor new", run_floor_new, "フロアの作成", True)
	p.add_argument("id")
	p.add_argument("--set", metavar="パーツセット", help="使うパーツセット。{セット名}.set.json のパスか、登録済みの名前。壁、床、天井、柱の 1 番を自動で埋める")
	p.add_argument("--size", type=integers(2), metavar="X,Y")
	group = p.add_mutually_exclusive_group()
	group.add_argument("--from", dest="source", metavar="フロア", help="中身も含めて複製する。パーツセットも引き継ぐ")
	group.add_argument("--slots-from", metavar="フロア", help="スロットだけを写す。パーツセットも引き継ぐ")
	p = b.add("floor part-set", run_floor_part_set, "パーツセットの変更。同じ識別名のパーツに置き換える。使っているものが新しいセットになければ止める", True)
	p.add_argument("floor")
	p.add_argument("set", metavar="パーツセット", help="{セット名}.set.json のパスか、登録済みの名前")
	p = b.add("floor rename", run_floor_rename, "識別名の変更", True)
	p.add_argument("floor")
	p.add_argument("id")
	p = b.add("floor delete", run_floor_delete, "フロアの削除", True)
	p.add_argument("floor")
	p = b.add("floor move", run_floor_move, "一覧の中での移動", True)
	p.add_argument("floor")
	p.add_argument("position", type=int, help="移動先。先頭が 0")
	p = b.add("floor resize", run_floor_resize, "東と北の端を広げる、縮める", True)
	p.add_argument("floor")
	p.add_argument("--size", type=integers(2), required=True, metavar="X,Y")
	p.add_argument("--force", action="store_true", help="内容が失われても縮める")
	p = b.add("floor set", run_floor_set, "loop.x、loop.y、upperWall、description の変更", True)
	p.add_argument("floor")
	p.add_argument("items", nargs="+", metavar="項目=値")

	b.group("environment", "環境ゾーンの設定")
	p = b.add("environment set", run_environment_set, "項目の変更", True)
	p.add_argument("floor")
	p.add_argument("index", type=int)
	p.add_argument("items", nargs="*", metavar="項目=値")
	p.add_argument("--unset", action="append", default=[], metavar="項目", help="0 番と同じに戻す。0 番では既定値に戻す")
	p = b.add("environment add", run_environment_add, "環境ゾーンの追加", True)
	p.add_argument("floor")
	p.add_argument("id", help="識別子。表示する名前と説明は、name=… と memo=… で付ける")
	p.add_argument("items", nargs="*", metavar="項目=値")
	p = b.add("environment swap", run_environment_swap, "環境ゾーンの番号の入れ替え。見た目は変わらない。0 番も入れ替えられる", True)
	p.add_argument("floor")
	p.add_argument("a", type=int)
	p.add_argument("b", type=int)
	p = b.add("environment remove", run_environment_remove, "使っていない環境ゾーンの削除", True)
	p.add_argument("floor")
	p.add_argument("index", type=int)

	b.add("undo", run_undo, "最後の変更を元に戻す", True)
	b.add("redo", run_redo, "元に戻した変更をやり直す", True)
	p = b.add("restore", run_restore, "その番号の変更を行う前の状態に戻す", True)
	p.add_argument("number", type=int)

	b.group("work", "AI の作業状態")
	p = b.add("work begin", lambda a, p: worked(work.begin(p.root, a.text)), "作業の開始")
	p.add_argument("text")
	p = b.add("work note", lambda a, p: worked(work.note(p.root, a.text)), "作業の内容の更新")
	p.add_argument("text")
	b.add("work end", lambda a, p: ended(work.end(p.root)), "作業の終了")
	b.add("work show", lambda a, p: worked(work.read(p.root)), "今の作業状態")


#-----------------------------------------------------------
# 引数の読み取り

def _list(count, convert, label):
	def read(text):
		try:
			values = [convert(v) for v in text.split(",")]
		except ValueError as e:
			raise argparse.ArgumentTypeError(f"{label}をコンマで区切ってください: {text}") from e
		if len(values) != count:
			raise argparse.ArgumentTypeError(f"{count} 個の{label}をコンマで区切ってください: {text}")
		return values
	return read


def integers(count):
	return _list(count, int, "整数")


def numbers(count):
	return _list(count, float, "数値")


def assignments(texts):
	"""項目=値 を読む。値は JSON として読み、読めなければ文字列とする。文章の項目は、常に文字列とする。"""
	out = {}
	for text in texts:
		key, sign, value = text.partition("=")
		if not sign or not key:
			raise ToolError("arguments", f"項目=値 の形で指定してください: {text}")
		if key in ("description", "id", "name", "memo"):
			out[key] = value
			continue
		try:
			out[key] = json.loads(value)
		except ValueError:
			out[key] = value
	return out


def done(text, warnings=(), **data):
	return 0, data, [text], list(warnings)


def floor_change(args, project, action):
	"""フロアを読み、変えて、下書きにする。action の戻り値を返す。"""
	name = project.resolve(args.floor)
	floor = project.load(name)
	before = floor.copy()
	result = action(floor)
	partset.guard(before, floor)
	project.save(name, floor)
	return floor, result


#-----------------------------------------------------------
# プロジェクト

def make_project(args):
	folder = Path(args.folder).resolve()
	return projects.create(folder, args.name or folder.name, args.max_props, args.memo)


def run_project_new(args, project):
	warnings = []
	if not projects.ignored_by_git(project.root):
		warnings.append({"level": "warning", "code": "state_not_ignored", "message": f"{STATE}/ を .gitignore に加えてください。個人用の作業状態と履歴が入ります", "target": str(project.root)})
	return done(f"プロジェクトを作りました: {project.root}", warnings, folder=str(project.root), name=project.name)


def run_describe(args, project):
	values = {k: getattr(args, k) for k in ("name", "memo") if getattr(args, k) is not None}
	if not values:
		raise ToolError("arguments", "--name か --memo を指定してください")
	if values.get("name") == "":
		raise ToolError("value_invalid", "名前は空にできません")
	with lock.exclusive(project.root):
		work.ensure(project.root)
		project.describe(**values)
	return done("名前と説明を保存しました", name=project.name, memo=about.read(project.root).get("memo", ""))


def _named(items, name, label, key="name"):
	for item in items:
		if item[key] == name:
			return item
	raise ToolError("not_found", f"{label} {name} は登録されていません")


def _users(project, head):
	"""使っているフロアの識別名。head は、エフェクトの名前か、セット名と /。"""
	out = []
	for name in project.settings["floors"]:
		floor = project.load(name)
		used = [*(s["part"] for items in floor.slots.values() for s in items if s), *partset.names(floor), f"{floor.part_set}/"]
		if any(v == head or (head.endswith("/") and v.startswith(head)) for v in used):
			out.append(floor.id)
	return out


def run_remove_set(args, project):
	settings = project.settings
	item = _named(settings["partSets"], args.name, "パーツセット")
	users = _users(project, args.name + "/")
	if users:
		raise ToolError("set_used", f"パーツセット {args.name} は、{'、'.join(users)} で使っています")
	settings["partSets"].remove(item)
	project.save_settings(settings)
	return done(f"パーツセット {args.name} の登録を解除しました")


def run_set_path(args, project):
	settings = project.settings
	item = _named(settings["partSets"], args.name, "パーツセット")
	found = projects.find_set(args.path)
	if found.name != args.name:
		raise ToolError("value_invalid", f"指定したパーツセットは {found.name} です", args.name)
	item["path"] = project.relative(found.folder)
	project.save_settings(settings)
	return done(f"パーツセット {args.name} の場所を変えました", path=item["path"])


def resolution(text):
	found = re.fullmatch(r"(\d{1,5})[x×,](\d{1,5})", text)
	low, high = projects.SIZES
	size = [int(v) for v in found.groups()] if found else []
	if not size or not all(low <= v <= high for v in size):
		raise argparse.ArgumentTypeError(f"幅x高さを、それぞれ {low}～{high} で指定してください")
	return size


def run_preview(args, project):
	low, high = projects.ANGLES
	if args.size is None and args.fov is None:
		raise ToolError("arguments", "--size か --fov を指定してください")
	if args.fov is not None and not low <= args.fov <= high:
		raise ToolError("value_invalid", f"--fov は {low}～{high} で指定してください")
	settings, value = project.settings, project.preview
	if args.size is not None:
		value["size"] = args.size
	if args.fov is not None:
		value["fov"] = fields.tidy(args.fov, 2)
	settings["preview"] = value
	project.save_settings(settings)
	return done(f"プレビューを {value['size'][0]}×{value['size'][1]}、縦の画角 {value['fov']} 度にしました", **value)


def run_effect_add(args, project):
	settings = project.settings
	if any(e["id"] == args.id for e in settings["effects"]):
		raise ToolError("exists", f"エフェクト {args.id} は、すでに登録されています")
	settings["effects"].append({"id": args.id, "name": args.name or args.id, **({"memo": args.memo} if args.memo else {}), "size": args.size or [1, 1, 1]})
	project.save_settings(settings)
	return done(f"エフェクト {args.id} を登録しました")


def run_effect_set(args, project):
	settings = project.settings
	item = _named(settings["effects"], args.id, "エフェクト", "id")
	new = {**item, **{k: v for k, v in (("name", args.name), ("memo", args.memo), ("size", args.size)) if v is not None}}
	item.clear()
	item.update({k: new[k] for k in ("id", "name", "memo", "size") if k != "memo" or new.get(k)})
	project.save_settings(settings)
	return done(f"エフェクト {args.id} を変えました")


def run_effect_remove(args, project):
	settings = project.settings
	item = _named(settings["effects"], args.id, "エフェクト", "id")
	users = _users(project, f"{model.EFFECT}/{args.id}")
	if users:
		raise ToolError("effect_used", f"エフェクト {args.id} は、{'、'.join(users)} で使っています")
	settings["effects"].remove(item)
	project.save_settings(settings)
	return done(f"エフェクト {args.id} の登録を解除しました")


#-----------------------------------------------------------
# フロア

def run_floor_new(args, project):
	project.free_identifier(args.id)
	missing = []
	if args.set and (args.source or args.slots_from):
		raise ToolError("arguments", "--from と --slots-from では、元のフロアのパーツセットを引き継ぎます。--set は指定できません")
	if args.source:
		if args.size:
			raise ToolError("arguments", "--from では大きさも複製します。--size は指定できません")
		floor = project.load(project.resolve(args.source))
		floor.id = args.id
	else:
		if not args.set and not args.slots_from:
			raise ToolError("arguments", "--set で、使うパーツセットを指定してください")
		if not args.size:
			raise ToolError("arguments", "--size X,Y を指定してください")
		if not all(model.LOW <= v <= model.HIGH for v in args.size):
			raise ToolError("value_invalid", f"大きさは {model.LOW}～{model.HIGH} にしてください")
		floor = model.Floor(args.id, *args.size)
		if args.slots_from:
			old = project.load(project.resolve(args.slots_from)).copy()
			floor.slots, floor.part_set = old.slots, old.part_set
		else:
			found = project.choose_set(args.set)
			floor.part_set = found.name
			missing = partset.fill(floor, projects.parts_of(found.catalog), projects.assignment(found.folder))
	name, settings = project.new_name(), project.settings
	project.save(name, floor)
	settings["floors"].append(name)
	project.save_settings(settings)
	return done(f"フロア {args.id} を作りました（{floor.width}×{floor.height}、{name}）", _lacks(floor, missing), id=args.id, file=name, size=[floor.width, floor.height], partSet=floor.part_set, missing=missing)


def _lacks(floor, missing):
	return [{"level": "warning", "code": "set_incomplete", "message": f"パーツセット {floor.part_set} に{text}", "target": floor.id} for text in partset.lack(missing)]


def run_floor_part_set(args, project):
	name = project.resolve(args.floor)
	floor, found = project.load(name), project.choose_set(args.set)
	emptied, missing = partset.replace(floor, found.name, projects.parts_of(found.catalog), {m["id"] for m in found.catalog["materials"]}, projects.assignment(found.folder))
	project.save(name, floor)
	return done(f"{floor.id} のパーツセットを {found.name} に変えました" + (f"。使っていないスロット {'、'.join(emptied)} は、同じ識別名のパーツがないため、空にしました" if emptied else ""), _lacks(floor, missing), partSet=found.name, emptied=emptied, missing=missing)


def run_floor_rename(args, project):
	name = project.resolve(args.floor)
	project.free_identifier(args.id, name)
	floor = project.load(name)
	old, floor.id = floor.id, args.id
	project.save(name, floor)
	warning = {"level": "warning", "code": "floor_id_changed", "message": f"エンティティなどが {old} を指していれば、{args.id} に直してください", "target": args.id}
	return done(f"{old} を {args.id} に変えました", [warning] if old != args.id else [], id=args.id, file=name)


def run_floor_delete(args, project):
	name, settings = project.resolve(args.floor), project.settings
	path = project.path(name)
	if path.is_file():
		project.read(path)
	project.pending[path] = None
	settings["floors"].remove(name)
	project.save_settings(settings)
	return done(f"フロア {args.floor} を削除しました。dfm undo で戻せます", file=name)


def run_floor_move(args, project):
	name, settings = project.resolve(args.floor), project.settings
	if not 0 <= args.position < len(settings["floors"]):
		raise ToolError("value_invalid", f"移動先は 0～{len(settings['floors']) - 1} にしてください")
	settings["floors"].remove(name)
	settings["floors"].insert(args.position, name)
	project.save_settings(settings)
	return done(f"{args.floor} を {args.position} 番目に移しました", floors=settings["floors"])


def run_floor_resize(args, project):
	floor, lost = floor_change(args, project, lambda f: edit.resize(f, *args.size, args.force))
	return done(f"{floor.id} を {floor.width}×{floor.height} にしました", size=[floor.width, floor.height], lost=lost)


def run_floor_set(args, project):
	items = assignments(args.items)
	floor, _ = floor_change(args, project, lambda f: edit.set_values(f, items))
	return done(f"{floor.id} の設定を変えました", changed=list(items))


#-----------------------------------------------------------
# 環境ゾーン

def run_environment_set(args, project):
	items = {**assignments(args.items), **{k: None for k in args.unset}}
	if not items:
		raise ToolError("arguments", "変える項目を指定してください")
	floor, _ = floor_change(args, project, lambda f: edit.set_environment(f, args.index, items))
	return done(f"{floor.id} の環境ゾーン {args.index} を変えました", changed=list(items))


def run_environment_add(args, project):
	floor, index = floor_change(args, project, lambda f: edit.add_environment(f, args.id, assignments(args.items)))
	return done(f"{floor.id} に環境ゾーン {index}（{floor.environments[index]['name']}）を加えました", index=index)


def run_environment_swap(args, project):
	floor, _ = floor_change(args, project, lambda f: edit.swap_environment(f, args.a, args.b, project.parts.presets))
	return done(f"{floor.id} の環境ゾーン {args.a} と {args.b} を入れ替えました")


def run_environment_remove(args, project):
	floor, _ = floor_change(args, project, lambda f: edit.remove_environment(f, args.index))
	return done(f"{floor.id} の環境ゾーン {args.index} を消しました")


#-----------------------------------------------------------
# 履歴と作業状態

def _step(project, side, key, text):
	stack = history.stacks(project)[0 if key == "before" else 1]
	if not stack:
		raise ToolError("history_empty", f"{text}変更はありません")
	number = stack[-1]
	entry = history.load(project, number)
	now = {k: projects.digest(v) for k, v in history.scan(project).items()}
	other = "after" if key == "before" else "before"
	if any(now.get(c["path"]) != c[other] for c in entry["changes"]):
		raise ToolError("file_changed", "本ツールの外でファイルが変わっているため、続けられません。dfm restore で時点を指定してください")
	history.draft(project, {c["path"]: c[key] for c in entry["changes"]})
	return done(f"履歴 {number}（{entry['command'] or 'ツールの外での変更'}）を{side}", number=number, marks={"undo" if key == "before" else "redo": number})


def run_undo(args, project):
	return _step(project, "元に戻しました", "before", "元に戻せる")


def run_redo(args, project):
	return _step(project, "やり直しました", "after", "やり直せる")


def run_restore(args, project):
	history.draft(project, history.before(project, args.number))
	files = [project.label(p) for p in project.changes()]
	return done(f"履歴 {args.number} の前の状態に戻しました（{len(files)} ファイル）", number=args.number, restored=files)


def ended(value):
	if value is None:
		return worked(None)
	return 0, {**value, "state": "idle"}, [f"作業を終えました: {value.get('text', '')}"], []


def worked(value):
	if value is None:
		return 0, {"state": "idle"}, ["作業中ではありません"], []
	names = {"idle": "作業なし", "requested": "画面の答えを待っています", "active": "作業中", "refused": "画面で断られました", "released": "強制解除"}
	return 0, value, [f"{names[value['state']]}: {value.get('text', '')}"], []
