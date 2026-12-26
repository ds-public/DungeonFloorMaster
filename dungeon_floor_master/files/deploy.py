"""ゲームに組み込むファイルの書き出し。置いたファイルの照合値を一覧に残し、ほかのファイルには触れない。"""

import re
from pathlib import Path

from dungeon_kit import daytime

from ..errors import ToolError
from ..floor import binary, environment, rules
from . import jsonio
from .project import digest

LIST, FOLDER = "DungeonFloorList.json", "Floors"
TYPE, VERSION = "dungeonFloorList", 1
FORMATS = {"json": ".json", "binary": ".bytes"}
_FILE = re.compile(FOLDER + r"/[A-Za-z0-9_-]{1,64}\.(json|bytes)")


def flattened(floor, parts):
	"""置物の親子を解消し、番号を除いたフロア。パーツセットの名前はスロットにもあるため、ゲーム用の形式には加えない。"""
	out = floor.copy()
	out.part_set = None
	out.props = rules.View(floor, parts).flat
	return out


def game_json(floor, zones, screen):
	"""環境の中身を含む、ゲーム用の JSON。"""
	out = {}
	for k, v in floor.to_json().items():
		if k == "environments" and screen:
			out["screen"] = screen
		out[k] = zones if k == "environments" else v
	return out


def contents(floor, parts, name, formats):
	"""1 フロア分の {相対パス: 内容}。環境は、パーツセットから写す。バイナリは読み戻して照合する。"""
	zones, screen = environment.packed(environment.values(floor, parts), daytime.PRESETS)
	floor = flattened(floor, parts)
	out, value = {}, game_json(floor, zones, screen)
	if "json" in formats:
		out[f"{FOLDER}/{name}.json"] = jsonio.dumps(value).encode("utf-8")
	if "binary" in formats:
		data = binary.encode(floor, zones, screen)
		if game_json(*binary.decode(data)) != {**value, "description": ""}:
			raise ToolError("verify_failed", "バイナリを読み戻した内容が、元のフロアと一致しません", floor.id)
		out[f"{FOLDER}/{name}.bytes"] = data
	return out


def _previous(folder):
	"""前回の一覧。なければ空の一覧。"""
	path = folder / LIST
	if not path.exists():
		return {"floors": [], "files": {}}
	value = jsonio.load(path)
	good = isinstance(value, dict) and value.get("type") == TYPE and value.get("formatVersion") == VERSION and isinstance(value.get("floors"), list) and isinstance(value.get("files"), dict)
	if not good or not all(isinstance(f, dict) and isinstance(f.get("id"), str) for f in value["floors"]) or not all(_FILE.fullmatch(k) and isinstance(v, str) for k, v in value["files"].items()):
		raise ToolError("deploy_conflict", "本ツールが置いたものではない一覧があるため、書き出しません", str(path))
	return value


def _name(entry):
	return Path(entry.get("json") or entry.get("binary") or "").stem


def plan(folder, title, floors, parts, formats, order, partial):
	"""書き出す内容を決める。{パス: 内容（None は削除）} を返す。

	floors は ファイル名 → Floor。order はプロジェクトのフロアの順番。partial なら、floors にないものをそのまま残す。
	"""
	folder, new, entries = Path(folder).resolve(), {}, {}
	old = _previous(folder)
	for name, floor in floors.items():
		new.update(contents(floor, parts, name, formats))
		entries[name] = {"id": floor.id, **{k: f"{FOLDER}/{name}{FORMATS[k]}" for k in FORMATS if k in formats}}
	kept = {}
	if partial:
		for entry in old["floors"]:
			if _name(entry) not in floors:
				entries[_name(entry)] = entry
				kept.update({entry[k]: old["files"][entry[k]] for k in FORMATS if entry.get(k) in old["files"]})
		same = [e["id"] for e in entries.values()]
		if len(set(same)) != len(same):
			raise ToolError("floor_id_duplicate", "書き出し先に残るフロアと、識別名が重なります。--floors を付けずに、すべて書き出してください")
	changes, conflicts = {}, []
	for path, data in {**{p: None for p in old["files"] if p not in kept}, **new}.items():
		target = folder / path
		now = target.read_bytes() if target.is_file() else None
		if now == data:
			continue
		if now is not None and digest(now) != old["files"].get(path):
			conflicts.append({"path": path, "message": "本ツールの外で変わったか、本ツールが置いたものではないファイルです"})
		changes[target] = data
	if conflicts:
		raise ToolError("deploy_conflict", "書き出し先に、上書きできないファイルがあります。退避するか取り除いてから、やり直してください", str(folder), conflicts)
	names = sorted(entries, key=lambda n: (order.index(n) if n in order else len(order), n))
	files = {**kept, **{k: digest(v) for k, v in new.items()}}
	listing = {"type": TYPE, "formatVersion": VERSION, "name": title, "floors": [entries[n] for n in names], "times": daytime.PRESETS, "files": {k: files[k] for k in sorted(files)}}
	data = jsonio.dumps(listing).encode("utf-8")
	if not (folder / LIST).is_file() or (folder / LIST).read_bytes() != data:
		changes[folder / LIST] = data
	return changes
