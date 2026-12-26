import json
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from dungeon_floor_master.cli.main import main  # noqa: E402
from dungeon_floor_master.files import STATE, project as projects  # noqa: E402

BOX = {"min": [-2.5, 0, 0], "max": [2.5, 5, 0.3]}
# 種類ごとの範囲。モデルがないときに代わりに置かれる箱に合わせる
BOXES = {
	"floor": {"min": [-2.5, -0.1, -2.5], "max": [2.5, 0, 2.5]}, "ceiling": {"min": [-2.5, 5, -2.5], "max": [2.5, 5.1, 2.5]},
	"pillar": {"min": [-0.5, 0, -0.5], "max": [0.5, 5, 0.5]}, "object": {"min": [-0.5, 0, -0.5], "max": [0.5, 1, 0.5]},
}


def catalog(name="test_set", size=5.0):
	"""DungeonModelMaster の書き出しに依存しない、試験用のパーツセット。"""
	def part(name, kind, *animations):
		return {"id": name, "kind": kind, "description": "", "mesh": f"Models/{name}.fbx", "bounds": BOXES.get(kind, BOX), "triangles": 2, "materials": [], "slots": {}, "animations": [{"name": a, "file": f"Models/{a}.anim.json", "loop": loop} for a, loop in animations]}
	parts = [
		part("wall", "wall"), part("wall_b", "wall"), part("frame", "doorWall"), part("door", "door", ("open", False)), part("arch", "openingArch"),
		part("floor", "floor", ("glow", True)), part("floor_b", "floor"), part("floor_c", "floor"), part("ceiling", "ceiling"), part("pillar", "pillar"), part("barrel", "object"), part("torch", "object", ("burn", True), ("fall", False)),
	]
	return {"type": "dungeonPartList", "formatVersion": 1, "set": name, "description": "", "cell": {"size": size, "height": 5.0}, "materials": [], "parts": parts, "files": {}}


def put_set(base, name="test_set", preview=None, **options):
	"""base を DungeonModelMaster のプロジェクトとし、書き出し済みのセットを置く。parts.json のあるフォルダを返す。"""
	folder = base / "output" / name
	for path, value in ((folder / "parts.json", catalog(name, **options)), (set_file(folder), {"type": "dungeonSet", "formatVersion": 1, "id": name, **({"preview": preview} if preview else {})})):
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(json.dumps(value), encoding="utf-8")
	return folder


def air(folder, id, *texts):
	"""書き出し済みのセットの環境 id の項目を、「fog.end=9」のように変える。なければ加える。"""
	path = folder / "parts.json"
	value = json.loads(path.read_text(encoding="utf-8"))
	items = value.setdefault("environments", [{"id": "base", "name": "基本"}])
	item = next((e for e in items if e["id"] == id), None)
	if item is None:
		item = {"id": id, "name": id}
		items.append(item)
	for text in texts:
		keys, _, given = text.partition("=")
		*above, last = keys.split(".")
		at = item
		for k in above:
			at = at.setdefault(k, {})
		try:
			at[last] = json.loads(given)
		except ValueError:
			at[last] = given
	path.write_text(json.dumps(value), encoding="utf-8")


def enter_set(root, folder):
	"""フロアを作らずに、パーツセットを登録しておく。始めから登録してあったものとし、履歴には残さない。"""
	project = projects.Project(root)
	project.choose_set(str(set_file(folder)))
	project.commit()
	shutil.rmtree(root / STATE / "history", ignore_errors=True)


def set_file(folder):
	"""書き出し済みのフォルダに対応する、*.set.json。"""
	return folder.parents[1] / "assets" / folder.name / f"{folder.name}.set.json"


@pytest.fixture(scope="session", autouse=True)
def isolated_session(tmp_path_factory):
	"""試験の後始末で遅れて閉じる画面も、利用者の設定に書かないようにする。"""
	with pytest.MonkeyPatch.context() as patch:
		patch.setenv("DFM_SYSTEM", str(tmp_path_factory.mktemp("session") / ".system"))
		yield


@pytest.fixture(autouse=True)
def isolated_system(tmp_path_factory, monkeypatch):
	"""利用者の設定を読み書きしない。"""
	monkeypatch.setenv("DFM_SYSTEM", str(tmp_path_factory.mktemp("system") / ".system"))


@pytest.fixture
def parts(tmp_path):
	return put_set(tmp_path / "sets")


@pytest.fixture
def raw(capsys):
	"""コマンドを実行し、(終了コード, JSON の結果) を返す。"""
	def run(*args):
		code = main([*map(str, args), "--json"])
		return code, json.loads(capsys.readouterr().out)
	return run


@pytest.fixture
def root(tmp_path, parts, raw):
	folder = tmp_path / "game"
	code, out = raw("project", "new", folder)
	assert code == 0, out
	enter_set(folder, parts)
	return folder


@pytest.fixture
def dfm(root, raw):
	return lambda *args: raw("--project", root, *args)


@pytest.fixture
def ok(dfm):
	"""成功するはずのコマンド。結果の data を返す。"""
	def run(*args):
		code, out = dfm(*args)
		assert code == 0, out
		return out["data"]
	return run


@pytest.fixture
def snapshot(root):
	return lambda: {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "DungeonFloors").rglob("*") if p.is_file()}


@pytest.fixture
def example():
	"""仕様書にあるフロアの例。"""
	text = (ROOT / "documents" / "03-DataFormat.md").read_text(encoding="utf-8")
	return next(v for v in map(json.loads, re.findall(r"```json\n(.*?)```", text, re.S)) if v.get("type") == "dungeonFloor")
