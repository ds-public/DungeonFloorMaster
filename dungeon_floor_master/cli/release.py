"""デプロイ。プロジェクトは変えない。"""

from pathlib import Path

from ..errors import ToolError
from ..files import deploy, jsonio, lock
from ..floor import inspect
from . import study

STOP = ("set_missing", "part_missing")


def register(b):
	p = b.add("deploy", run_deploy, "検査してから、ゲームに組み込むファイルを書き出す")
	p.add_argument("--to", required=True, metavar="フォルダ")
	p.add_argument("--format", choices=[*deploy.FORMATS, "both"], default="both")
	p.add_argument("--floors", nargs="+", metavar="フロア", help="対象を絞る。ほかのフロアは、書き出し先にそのまま残す")
	p.add_argument("--dry-run", action="store_true", help="書き出さず、変わるファイルだけを返す")


def run_deploy(args, project):
	folder = Path(args.to).resolve()
	if not folder.parent.is_dir():
		raise ToolError("path_invalid", "書き出し先の親フォルダがありません", str(folder.parent))
	if folder == project.root or folder.is_relative_to(project.data):
		raise ToolError("path_invalid", "プロジェクトのフォルダそのものには書き出せません", str(folder))
	with lock.exclusive(project.root):
		settings = project.settings
		names = [project.resolve(f) for f in args.floors] if args.floors else settings["floors"]
		floors = {n: project.load(n) for n in names}
		same = [f.id.casefold() for f in floors.values()]
		if len(set(same)) != len(same):
			raise ToolError("floor_id_duplicate", "識別名が重複しています。dfm check で確かめてください")
		issues = [i for f in floors.values() for i in study.inspect_floor(project, f, False)]
		stops = [i for i in issues if i["level"] == "error" or i["code"] in STOP]
		if stops:
			raise ToolError("check_failed", "検査に合格しないため、書き出しません", None, [{"path": f"{i['target']} {i.get('slot', '')}".strip(), "message": i["message"]} for i in stops])
		formats = tuple(deploy.FORMATS) if args.format == "both" else (args.format,)
		changes = deploy.plan(folder, settings["name"], floors, project.parts, formats, settings["floors"], bool(args.floors))
		written = [p.relative_to(folder).as_posix() for p, v in changes.items() if v is not None]
		removed = [p.relative_to(folder).as_posix() for p, v in changes.items() if v is None]
		if not args.dry_run:
			jsonio.commit(changes)
	data = {"folder": str(folder), "floors": [f.id for f in floors.values()], "written": written, "removed": removed, **({"dryRun": True} if args.dry_run else {})}
	lines = [f"{len(floors)} フロアを書き出しました: {folder}" if not args.dry_run else "書き出しの予定:", *(f"  書き込み {p}" for p in written), *(f"  削除 {p}" for p in removed)]
	return 0, data, lines if changes else ["変更はありません"], inspect.grouped(issues)
