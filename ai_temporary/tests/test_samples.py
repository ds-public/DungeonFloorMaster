"""見本と説明書が、配った状態のまま使えること。"""

import hashlib
import html
import json
import re
from pathlib import Path

import pytest

from dungeon_floor_master import __version__
from dungeon_floor_master.cli import main as cli

ROOT = Path(__file__).resolve().parents[2]
PARTS = ROOT / "Samples/DungeonModel/output"
PAGES = [*ROOT.glob("Manual/*.html"), ROOT / "ReleaseNote/index.html"]


def test_sample(tmp_path_factory):
	"""警告がなく、書き出せる。"""
	folder = str(ROOT / "Samples/DungeonFloor")
	_, code, data, _, errors, _ = cli.execute(["check"], folder)
	assert code == 0 and not errors and data["count"]["error"] == data["count"]["warning"] == 0
	_, code, data, _, errors, _ = cli.execute(["deploy", "--to", str(tmp_path_factory.mktemp("out") / "data")], folder)
	assert code == 0 and not errors and len(data["floors"]) == 4


@pytest.mark.parametrize("name", ["stone_ruins", "forest"])
def test_sample_parts(name):
	"""パーツは、書き出したときの内容のまま。"""
	folder = PARTS / name
	files = json.loads((folder / "parts.json").read_text(encoding="utf-8"))["files"]
	assert files and all(hashlib.sha256((folder / name).read_bytes()).hexdigest() == value for name, value in files.items())


@pytest.mark.parametrize("page", PAGES, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_links(page):
	text = page.read_text(encoding="utf-8")
	for link in re.findall(r'(?:href|src)="([^"]+)"', text):
		path, _, mark = link.partition("#")
		if not link.startswith("https:"):
			target = page.parent / path if path else page
			assert target.is_file(), link
			assert not mark or f'id="{mark}"' in target.read_text(encoding="utf-8"), link


def test_commands_exist():
	"""説明書に書いたコマンドが、実際にある。"""
	commands = set(cli.build().commands)
	for page in PAGES:
		for block in re.findall(r"<pre[^>]*><code>(.*?)</code></pre>", page.read_text(encoding="utf-8"), re.S):
			for line in html.unescape(block).splitlines():
				found = re.match(r"(?:& \$dfm|\.\\dfm\.bat(?: --project \S+)?) (\S+)(?: (\S+))?(?: (\S+))?", line)
				if found:
					a, b, c = found.groups()
					assert {a, f"{a} {b}", f"{a} {b} {c}"} & commands, line


def test_version():
	"""更新履歴の最も新しい版と一致する。"""
	assert re.findall(r"<h2>Version ([^<]+)</h2>", (ROOT / "ReleaseNote/index.html").read_text(encoding="utf-8"))[0] == __version__
