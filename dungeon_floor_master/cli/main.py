"""コマンドの入口。終了コードは 0 成功、1 失敗、2 引数の誤り、3 検査の不合格、4 作業状態による拒否。"""

import argparse
import json
import sys
from pathlib import Path

from .. import __version__
from ..errors import ToolError
from ..files import changes, lock, project as projects, work
from ..floor import environment, inspect, model, operations
from . import editing, manage, release, study


class Arguments(argparse.ArgumentParser):
	def error(self, message):
		raise ToolError("arguments", f"引数が正しくありません: {message}")


JOINED = {(head, tail) for head, _, tail in (name.partition(" ") for name in operations.OPERATIONS) if tail and head in operations.OPERATIONS}


class Builder:
	"""コマンドの登録。名前は「floor new」のように空白で区切る。"""

	def __init__(self):
		self.parser = Arguments(prog="dfm", description="グリッド型ダンジョンの静的なマップデータを作る", epilog="全コマンドで --json と --project <フォルダ> を使える", allow_abbrev=False)
		self.groups = {(): self.parser.add_subparsers(dest="_0", required=True, parser_class=Arguments)}
		self.commands = {}

	def group(self, name, text):
		p = self.groups[()].add_parser(name, help=text, description=text, allow_abbrev=False)
		self.groups[(name,)] = p.add_subparsers(dest="_1", required=True, parser_class=Arguments)

	def add(self, name, run, text, writes=False, joined=False):
		"""writes が真なら、run が作った下書きを保存する。joined は「wall mix」のように、上位も単独で使うコマンド。"""
		*head, last = [name.replace(" ", "-")] if joined else name.split()
		p = self.groups[tuple(head)].add_parser(last, help=text, description=text, allow_abbrev=False)
		p.set_defaults(run=run, writes=writes, command=name, open=True)
		self.commands[name] = {"description": text, "writes": bool(writes)}
		if writes:
			p.add_argument("--dry-run", action="store_true", help="保存せず、変わる内容だけを返す")
		return p


def build():
	b = Builder()
	study.register(b)
	manage.register(b)
	editing.register(b)
	release.register(b)
	p = b.add("capabilities", run_capabilities, "コマンド、項目の範囲と既定値")
	p.set_defaults(open=False)
	return b


def run_capabilities(args, project):
	data = {
		"version": __version__,
		"commands": build().commands,
		"floor": {
			"size": [model.LOW, model.HIGH],
			"slots": {k: [0 if k == "prop" else 1, v] for k, v in model.SLOTS.items()},
			"places": list(model.PLACES),
			"anchors": list(model.ANCHORS),
			"propsPerCell": {"range": list(model.CROWD), "default": model.CROWD_DEFAULT},
			"offset": {"range": list(model.OFFSET), "step": 0.01},
			"axes": list(model.AXES),
			"rotation": {"range": [-180, 360], "step": 0.1},
			"scale": {"range": list(model.SCALE_INPUT), "step": 0.1},
		},
		"operations": operations.describe(),
		"environment": {g: {k: {"type": t, "default": d, **({"range" if t in ("number", "vector") else "choices": list(r)} if r else {})} for k, (t, d, r) in items.items()} for g, items in environment.SPEC.items()},
		"environmentTime": {"time": list(environment.TIME), "times": "times.{時間帯}.{組}.{項目} で、時間帯ごとに変える", "layer": {k: {"type": t, "default": d, **({"range": list(r)} if r else {})} for k, (t, d, r) in environment.LAYER.items()}},
	}
	return 0, data, [f"{k}\t{v['description']}" for k, v in data["commands"].items()], []


def _issues(project, names):
	"""フロアごとの検査の結果。読めないフロアは除く。"""
	out = {}
	for name in names:
		try:
			out[name] = study.inspect_floor(project, project.load(name), False)
		except ToolError:
			continue
	return out


def draft(args, project):
	"""画面の未保存の内容を、保存せずに変える。変えた内容は project.pending に残る。"""
	before = dict(project.pending)
	code, data, lines, warnings = args.run(args, project)
	old = projects.Project(project.root)
	old.pending = before
	paths = [p for p in {*before, *project.pending} if before.get(p, 0) != project.pending.get(p, 0)]
	warnings = _new_issues(project, old, paths, warnings)
	data.pop("marks", None)
	return code, data, lines, warnings


def _new_issues(project, old, paths, warnings):
	"""変更で新しく出た問題を調べる。エラーがあれば止め、なければ警告の一覧を返す。"""
	names = [p.name[:-len(projects.SUFFIX)] for p in paths if p.name.endswith(projects.SUFFIX)]
	new, old = _issues(project, names), _issues(old, names)
	known = {name: {json.dumps(i, sort_keys=True) for i in old.get(name, [])} for name in names}
	found = [i for name in names for i in new.get(name, []) if json.dumps(i, sort_keys=True) not in known[name]]
	errors = [i for i in found if i["level"] == "error"]
	if errors:
		raise ToolError(errors[0]["code"], errors[0]["message"], errors[0]["target"], [{"path": e.get("slot", ""), "message": e["message"]} for e in errors])
	return inspect.grouped(warnings + [i for i in found if i["level"] == "warning"])


def write(args, project, text, source):
	"""下書きを作り、新しく出た問題を調べてから保存する。source は ai か human。"""
	began = False
	if source == "ai":
		work.ensure(project.root)
		began = not args.dry_run and work.enter(project.root, text)
	number = None
	try:
		code, data, lines, warnings, number = _write(args, project, text, source)
	finally:
		# 何も変えなかったときは、画面を止めたままにしない
		if began and not number:
			work.end(project.root)
	return code, data, lines, warnings


def _write(args, project, text, source):
	with lock.exclusive(project.root):
		if source == "human":
			work.idle(project.root)
		code, data, lines, warnings = args.run(args, project)
		warnings = _new_issues(project, projects.Project(project.root), project.changes(), warnings)
		if args.dry_run:
			data = {**data, "dryRun": True, "files": [project.label(p) for p in project.changes()]}
			return code, data, lines, warnings, None
		number = changes.save(project, text, source, **data.pop("marks", {}))
		if number:
			data["history"] = number
		return code, data, lines, warnings, number


def execute(argv, folder, source="ai", project=None):
	"""画面からは、source を human にして、未保存の内容を持つ project を渡す。(コマンド名, 終了コード, 結果, 表示する行, エラー, 警告) を返す。"""
	command = None
	try:
		words = argv
		if tuple(argv[:2]) in JOINED:
			words = ["-".join(argv[:2]), *argv[2:]]
		args = build().parser.parse_args(words)
		command = args.command
		if project is not None:
			code, data, lines, warnings = (draft if args.writes else args.run)(args, project)
			return command, code, data, lines, [], warnings
		project = projects.Project(projects.find(".") if folder is None else _given(folder)) if args.open else None
		if args.writes:
			if project is None:
				project = args.make(args)
			code, data, lines, warnings = write(args, project, " ".join(map(str, argv))[:200], source)
		else:
			code, data, lines, warnings = args.run(args, project)
		return command, code, data, lines, [], warnings
	except ToolError as e:
		return command, {"arguments": 2, "check_failed": 3, "work_released": 4, "work_refused": 4, "work_waiting": 4}.get(e.code, 1), {}, [], [e.to_json()], []
	except OSError as e:
		return command, 1, {}, [], [{"code": "io_failed", "message": f"ファイルを扱えません: {e}"}], []


def _given(folder):
	"""--project で指定されたフォルダ。上へは探さない。"""
	if not (Path(folder) / projects.FOLDER / projects.INDEX).is_file():
		raise ToolError("project_not_found", "指定したフォルダに、プロジェクトがありません", folder)
	return folder


def _common(argv):
	"""引数の誤りも JSON で返せるよう、共通のオプションを先に取り出す。"""
	rest, as_json, folder = [], False, None
	items = iter(argv)
	for a in items:
		if a == "--json":
			as_json = True
		elif a == "--project":
			folder = next(items, "")
		elif a.startswith("--project="):
			folder = a.partition("=")[2]
		else:
			rest.append(a)
	return rest, as_json, folder


def main(argv=None):
	for stream in (sys.stdout, sys.stderr):
		if hasattr(stream, "reconfigure"):
			stream.reconfigure(encoding="utf-8")
	argv, as_json, folder = _common(sys.argv[1:] if argv is None else argv)
	if argv == ["--version"]:
		print(__version__)
		return 0
	command, code, data, lines, errors, warnings = execute(argv, folder)
	if as_json:
		print(json.dumps({"ok": code == 0, "command": command, "errors": errors, "warnings": warnings, "data": data}, ensure_ascii=False))
		return code
	for line in lines:
		print(line)
	for w in warnings:
		print(f"警告: {study.where(w)}{w['message']}", file=sys.stderr)
	for e in errors:
		print(f"エラー: {e.get('target', '')} {e['message']}", file=sys.stderr)
		for i in e.get("issues", []):
			print(f"  {i['path']}: {i['message']}", file=sys.stderr)
	return code
