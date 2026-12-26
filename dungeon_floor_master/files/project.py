"""プロジェクトのフォルダと、その中のファイル。"""

import hashlib
import os
import re
import subprocess
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from dungeon_kit import catalog, daytime

from ..errors import ToolError
from ..floor import fields, inspect, model
from . import STATE, about, jsonio

TYPE, VERSION = "dungeonFloorProject", 1
FOLDER, INDEX, FLOORS, SUFFIX = "DungeonFloors", "DungeonFloors.json", "Floors", ".floor.json"
CELL = 5
# プレビューの解像度（縦横比に使う）と、カメラの縦の画角（度）
PREVIEW, SIZES, ANGLES = {"size": [1920, 1080], "fov": 60}, (16, 16384), (20, 120)
SET_FILE = ".set.json"		# DungeonModelMaster の、パーツセットのファイル名の終わり
SET_NAME = re.compile(r"[^/\\\s]{1,64}")


def find(start):
	"""start から上へ、プロジェクトのフォルダを探す。"""
	start = Path(start).resolve()
	for folder in (start, *start.parents):
		if (folder / FOLDER / INDEX).is_file():
			return folder
	raise ToolError("project_not_found", "プロジェクトが見つかりません。dfm project new で作るか、--project でフォルダを指定してください", str(start))


def _upgrade(value):
	"""以前のエフェクトの name と description を、id、name、memo に直す。"""
	items = value.get("effects") if isinstance(value, dict) else None
	for item in items if isinstance(items, list) else ():
		if isinstance(item, dict) and "id" not in item and "name" in item and "description" in item:
			size, memo = item.pop("size", None), item.pop("description")
			item.update({"id": item["name"], "name": item.pop("name"), **({"memo": memo} if memo else {}), "size": size})


def check(value, label):
	"""プロジェクトの設定の形式を調べる。"""
	issues = []
	_upgrade(value)
	if fields.keys(value, "", ("type", "formatVersion", "partSets", "effects", "floors"), ("name", "maxPropsPerCell", "preview"), issues):
		if value["type"] == TYPE and fields.is_integer(value["formatVersion"]) and value["formatVersion"] > VERSION:
			raise ToolError("version_newer", "新しい版の本ツールで作られたプロジェクトです。本ツールを更新してください", label)
		if value["type"] != TYPE or value["formatVersion"] != VERSION:
			fields.problem(issues, "type", f"type は {TYPE}、formatVersion は {VERSION} にしてください")
		if "name" in value:
			fields.name(value["name"], "name", issues)
		_check_list(value["partSets"], "partSets", "name", ("path",), (), _check_set, issues)
		_check_list(value["effects"], "effects", "id", ("name", "size"), ("memo",), _check_effect, issues)
		if "maxPropsPerCell" in value and not _is_crowd(value["maxPropsPerCell"]):
			fields.problem(issues, "maxPropsPerCell", _CROWD_ERROR)
		if "preview" in value:
			_check_preview(value["preview"], issues)
		floors = value["floors"]
		if not isinstance(floors, list) or not all(isinstance(f, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", f) for f in floors) or len({f.lower() for f in floors}) != len(floors):
			fields.problem(issues, "floors", "重複のない、ファイル名の一覧にしてください")
	if issues:
		raise ToolError("format_invalid", "プロジェクトの設定に誤りがあります", label, issues)
	return value


_CROWD_ERROR = "1 グリッドに置ける置物の最大数は、{}～{} の整数にしてください".format(*model.CROWD)


def _is_crowd(value):
	return fields.is_integer(value) and model.CROWD[0] <= value <= model.CROWD[1]


def _check_preview(value, issues):
	if not fields.keys(value, "preview", ("size", "fov"), (), issues):
		return
	size = value["size"]
	if not isinstance(size, list) or len(size) != 2 or not all(fields.is_integer(v) and SIZES[0] <= v <= SIZES[1] for v in size):
		fields.problem(issues, "preview.size", f"[ 幅, 高さ ] を、それぞれ {SIZES[0]}～{SIZES[1]} の整数で指定してください")
	fields.number(value["fov"], "preview.fov", *ANGLES, issues)


def _check_list(items, path, key, names, optional, each, issues):
	"""key は、重複させない識別名の項目。"""
	if not isinstance(items, list):
		return fields.problem(issues, path, "配列にしてください")
	seen = set()
	for i, item in enumerate(items):
		at = f"{path}[{i}]"
		if fields.keys(item, at, (key, *names), optional, issues):
			if not isinstance(item[key], str) or not SET_NAME.fullmatch(item[key]):
				fields.problem(issues, f"{at}.{key}", "1～64 文字の、空白と / を含まない名前にしてください")
			elif item[key] in seen:
				fields.problem(issues, f"{at}.{key}", "名前が重複しています")
			else:
				seen.add(item[key])
			each(item, at, issues)
	return None


def _check_set(item, at, issues):
	path = item["path"]
	if not isinstance(path, str) or not path or "\\" in path or ":" in path or PurePosixPath(path).is_absolute():
		fields.problem(issues, f"{at}.path", "/ で区切った相対パスにしてください")
	if item["name"] == model.EFFECT:
		fields.problem(issues, f"{at}.name", f"{model.EFFECT} はパーツセットの名前に使えません")


def _check_effect(item, at, issues):
	fields.name(item["name"], f"{at}.name", issues)
	if not isinstance(item.get("memo", ""), str) or len(item.get("memo", "")) > model.TEXT_LIMIT:
		fields.problem(issues, f"{at}.memo", f"{model.TEXT_LIMIT} 文字までの文字列にしてください")
	if not isinstance(item["size"], list) or len(item["size"]) != 3:
		fields.problem(issues, f"{at}.size", "[ 幅, 高さ, 奥行き ] で指定してください")
	else:
		for i, v in enumerate(item["size"]):
			fields.number(v, f"{at}.size[{i}]", 0.01, 100, issues)


def digest(data):
	return hashlib.sha256(data).hexdigest()


class Source(NamedTuple):
	"""*.set.json で選んだパーツセット。folder は、書き出し済みの parts.json のあるフォルダ。"""
	name: str
	folder: Path
	catalog: dict


def find_set(path):
	"""DungeonModelMaster のプロジェクトの assets/{名前}/{名前}.set.json から、書き出し済みの output/{名前} を探す。"""
	path = Path(path).resolve()
	name = path.name.removesuffix(SET_FILE)
	if not path.name.endswith(SET_FILE) or path.parent.name != name or path.parent.parent.name != "assets":
		raise ToolError("set_invalid", f"DungeonModelMaster のプロジェクトの assets/{{セット名}}/ にある、{{セット名}}{SET_FILE} を選んでください", str(path))
	if not path.is_file():
		raise ToolError("not_found", "パーツセットのファイルが見つかりません", str(path))
	folder = path.parents[2] / "output" / name
	if not (folder / "parts.json").is_file():
		raise ToolError("set_not_exported", f"パーツセット {name} は、まだ書き出されていません。DungeonModelMaster で書き出してから、選び直してください", str(folder))
	value = read_catalog(folder)
	if value["set"] != name:
		raise ToolError("set_invalid", f"書き出されているパーツセットの名前 {value['set']} が、{name} と違います。DungeonModelMaster で書き出し直してください", str(folder))
	return Source(name, folder, value)


def assignment(folder):
	"""書き出し済みのフォルダから、DungeonModelMaster で決めた初期の割り当て（preview）を探す。なければ空。"""
	path = folder.resolve()
	path = path.parent.parent / "assets" / path.name / (path.name + SET_FILE)
	try:
		value = jsonio.load(path).get("preview") if path.is_file() else {}
	except (ToolError, AttributeError):
		value = {}
	return value if isinstance(value, dict) else {}


class Project:
	"""読み込みと、変更の下書き。

	write と delete は下書きに加えるだけで、commit で一括して保存する。読む側は下書きを優先して見る。
	"""

	def __init__(self, root):
		self.root = Path(root).resolve()
		self.data = self.root / FOLDER
		self.pending, self.seen = {}, {}
		self.about = {}		# 次の保存で管理ファイルに書く、名前と説明
		self._parts = None

	def path(self, name):
		"""floor_001 のようなファイル名から、フロアのファイルの場所を返す。"""
		return self.data / FLOORS / (name + SUFFIX)

	def label(self, path):
		return path.relative_to(self.root).as_posix()

	def read(self, path):
		if path in self.pending:
			if self.pending[path] is None:
				raise ToolError("not_found", "見つかりません", self.label(path))
			return self.pending[path]
		try:
			data = path.read_bytes()
		except FileNotFoundError as e:
			raise ToolError("not_found", "見つかりません", self.label(path)) from e
		except OSError as e:
			raise ToolError("read_failed", f"読み込めません: {e.strerror}", self.label(path)) from e
		self.seen.setdefault(path, digest(data))
		return data

	def write(self, path, value):
		self.pending[path] = jsonio.dumps(value).encode("utf-8")

	def changes(self):
		"""下書きのうち、今のファイルと内容が違うもの。"""
		out = {}
		for path, data in self.pending.items():
			old = path.read_bytes() if path.is_file() else None
			if old != data:
				out[path] = data
		return out

	def commit(self):
		"""読み込んだ後にほかで変わったファイルがあれば、何も書かずに止める。"""
		changes = self.changes()
		for path in changes:
			now = digest(path.read_bytes()) if path.is_file() else None
			if path in self.seen and self.seen[path] != now or path not in self.seen and now is not None:
				raise ToolError("file_changed", "読み込んだ後に、ファイルが変わりました。やり直してください", self.label(path))
		if changes:
			jsonio.commit({**changes, **self._stamped(self.about)})
		self.pending, self.seen, self.about = {}, {}, {}
		return changes

	#-----------------------------------------------------------
	# 管理ファイル

	def _stamped(self, values):
		"""以前の版が設定に書いた名前があれば、管理ファイルへ移す。"""
		found = about.read(self.root)
		former = {} if "name" in found else {"name": self._former()}
		return about.stamped(self.root, {**former, **values})

	def _former(self):
		"""以前の版が、設定に書いた名前。保存前の下書きではなく、ファイルから読む。"""
		path = self.data / INDEX
		return check(jsonio.load(path), self.label(path)).get("name", "") if path.is_file() else ""

	@property
	def name(self):
		"""プロジェクトの名前。付けていなければ、フォルダの名前。"""
		return self.about.get("name") or about.read(self.root).get("name") or self._former() or self.root.name

	def describe(self, **values):
		"""名前と説明（name、memo）を、直ちに保存する。制作データの下書きには触れない。"""
		jsonio.commit(self._stamped(values))

	#-----------------------------------------------------------
	# プロジェクトの設定

	@property
	def settings(self):
		path = self.data / INDEX
		return check(jsonio.parse(self.read(path), self.label(path)), self.label(path))

	@property
	def preview(self):
		"""プレビューの解像度と画角。設定していなければ既定の値。"""
		return {**PREVIEW, **self.settings.get("preview", {})}

	@property
	def crowd(self):
		"""1 グリッドに置ける置物の最大数。作るときに決め、後から変える手段は設けない。"""
		return self.settings.get("maxPropsPerCell", model.CROWD_DEFAULT)

	def save_settings(self, value):
		value = {k: v for k, v in check(value, self.label(self.data / INDEX)).items() if k != "name"}		# 名前は、管理ファイルに書く
		self.write(self.data / INDEX, value)
		self._parts = None

	#-----------------------------------------------------------
	# フロア

	def load(self, name):
		path = self.path(name)
		return model.Floor.from_json(jsonio.parse(self.read(path), self.label(path)), self.label(path))

	def save(self, name, floor):
		"""書く前に、形式の検査を通す。"""
		value = floor.to_json()
		model.Floor.from_json(value, floor.id)
		self.write(self.path(name), value)

	def identifier(self, name):
		"""識別名だけを読む。フロアが壊れていても、読めれば返す。"""
		path = self.path(name)
		value = jsonio.parse(self.read(path), self.label(path))
		return value.get("id") if isinstance(value, dict) else None

	def resolve(self, text):
		"""識別名かファイル名から、ファイル名を返す。識別名を優先する。"""
		names, found = self.settings["floors"], []
		for name in names:
			try:
				if self.identifier(name) == text:
					found.append(name)
			except ToolError:
				continue
		if len(found) > 1:
			raise ToolError("floor_id_duplicate", f"識別名 {text} のフロアが複数あります。ファイル名で指定してください: {'、'.join(found)}", text)
		if found:
			return found[0]
		if text in names:
			return text
		raise ToolError("not_found", f"フロア {text} はありません", text)

	def new_name(self):
		"""まだ使っていないファイル名。"""
		used = [*self.settings["floors"], *(p.name[:-len(SUFFIX)] for p in (self.data / FLOORS).glob("*" + SUFFIX))]
		numbers = [int(m[1]) for m in (re.fullmatch(r"floor_(\d+)", n) for n in used) if m]
		return f"floor_{max(numbers, default=0) + 1:03d}"

	def free_identifier(self, text, but=None):
		"""識別名が使えるかを確かめる。大文字と小文字だけの違いも重複とみなす。"""
		issues = []
		if not fields.name(text, "id", issues):
			raise ToolError("value_invalid", issues[0]["message"], text)
		for name in self.settings["floors"]:
			try:
				other = self.identifier(name)
			except ToolError:
				continue
			if name != but and isinstance(other, str) and other.casefold() == text.casefold():
				raise ToolError("floor_id_duplicate", f"識別名 {text} は、すでに使っています", text)

	#-----------------------------------------------------------
	# パーツ

	def relative(self, folder):
		"""パーツセットのフォルダを、設定に書く相対パスにする。"""
		folder = Path(folder).resolve()
		try:
			return PurePosixPath(Path(os.path.relpath(folder, self.data)).as_posix()).as_posix()
		except ValueError as e:
			raise ToolError("path_invalid", "パーツセットは、プロジェクトと同じドライブに置いてください", str(folder)) from e

	def place(self, name):
		"""登録済みのパーツセットの、parts.json のあるフォルダ。"""
		for item in self.settings["partSets"]:
			if item["name"] == name:
				return (self.data / item["path"]).resolve()
		raise ToolError("not_found", f"パーツセット {name} は登録されていません", name)

	def choose_set(self, text):
		"""登録済みの名前か、*.set.json のパスから、パーツセットを決める。まだなければ登録する。"""
		if any(s["name"] == text for s in self.settings["partSets"]):
			folder = self.place(text)
			return Source(text, folder, read_catalog(folder))
		if not str(text).endswith(".json"):
			raise ToolError("not_found", f"パーツセット {text} は登録されていません。{{セット名}}{SET_FILE} のパスを指定してください", str(text))
		found, settings = find_set(text), self.settings
		if any(s["name"] == found.name for s in settings["partSets"]):
			if self.place(found.name) != found.folder.resolve():
				raise ToolError("set_conflict", f"同じ名前のパーツセット {found.name} が、別の場所で登録されています。「プロジェクト設定」の「パーツセット」か dfm project set-path で、場所を変えてください", str(self.place(found.name)))
			return found
		settings["partSets"].append({"name": found.name, "path": self.relative(found.folder)})
		self.save_settings(settings)
		return found

	def catalog(self, item):
		"""登録済みのパーツセットの parts.json。"""
		return read_catalog(self.data / item["path"])

	@property
	def parts(self):
		"""検査に使うパーツの情報。読めないセットは None にする。"""
		if self._parts is None:
			sets, labels, textures, overlays, settings = {}, {}, {}, [], self.settings
			for item in settings["partSets"]:
				try:
					found = self.catalog(item)
					sets[item["name"]], labels[item["name"]] = parts_of(found), set_label(found, item["name"])
					# 背景向けの絵を先に並べる
					materials = {m["id"]: m for m in found["materials"]}
					overlays += [f"{item['name']}/{n}" for n in found.get("overlays", ())]
					textures.update({f"{item['name']}/{n}": materials[n] for n in (*found.get("backdrops", ()), *materials)})
				except ToolError:
					sets[item["name"]] = None
			self._parts = inspect.Parts(sets, {e["id"]: e for e in settings["effects"]}, textures, overlays, self.crowd, daytime.PRESETS, labels)
		return self._parts


def parts_of(catalog):
	"""{識別名: 情報}。パーティクルも、種類が particle のパーツとし、挙動の名前をアニメーションと同じように扱えるようにする。既定は先頭の挙動とする。"""
	out = {p["id"]: p for p in catalog["parts"]}
	for p in catalog.get("particles", ()):
		out[p["id"]] = {**p, "kind": "particle", "animations": [{"name": b["name"], "loop": True} for b in p["behaviors"]], "idle": p["behaviors"][0]["name"]}
	return out


def set_label(catalog, name):
	"""パーツセットの表示用の名前。付けていなければ、識別子（name）を使う。"""
	found = catalog.get("name")
	return found.strip() if isinstance(found, str) and found.strip() else name


def read_catalog(folder):
	"""parts.json を読み、グリッドの寸法を確かめる。"""
	try:
		value = catalog.load(folder)
	except catalog.CatalogError as e:
		raise ToolError("set_missing", f"パーツセットを読めません: {e}", str(folder)) from e
	if value["cell"]["size"] != CELL or value["cell"]["height"] != CELL:
		raise ToolError("cell_size", f"1 グリッドが {CELL} m 四方で高さ {CELL} m のパーツセットだけを使えます", str(folder))
	return value


def create(folder, name, crowd=model.CROWD_DEFAULT, memo=""):
	"""新しいプロジェクトの下書きを作る。"""
	if not _is_crowd(crowd):
		raise ToolError("value_invalid", _CROWD_ERROR)
	folder = Path(folder).resolve()
	if (folder / FOLDER).exists():
		raise ToolError("exists", f"{FOLDER} フォルダがすでにあります", str(folder))
	project = Project(folder)
	project.about = {"name": name, "memo": memo}
	about.stamped(folder, project.about)		# 使えない名前や説明なら、作る前に止める
	project.save_settings({"type": TYPE, "formatVersion": VERSION, "maxPropsPerCell": crowd, "partSets": [], "effects": [], "floors": []})
	return project


def ignored_by_git(root):
	"""個人用フォルダが Git の対象外か。Git の管理下でないか、調べられなければ True。"""
	folder = root
	while not folder.exists():
		folder = folder.parent
	if not any((p / ".git").exists() for p in (folder, *folder.parents)):
		return True
	try:
		done = subprocess.run(["git", "-C", str(folder), "check-ignore", "-q", str(root / STATE / "work.json")], capture_output=True, timeout=10)
	except (OSError, subprocess.SubprocessError):
		return True
	return done.returncode != 1
