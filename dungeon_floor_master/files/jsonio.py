"""JSON の厳格な読み込み、決まった書式での出力、複数ファイルの一括保存。"""

import json
import os
import time
import uuid

from ..errors import ToolError

LINE_LIMIT = 140


def _pairs(items):
	out = {}
	for k, v in items:
		if k in out:
			raise ValueError(f"項目 {k} が重複しています")
		out[k] = v
	return out


def _constant(name):
	raise ValueError(f"{name} は使えません")


def parse(data, label):
	try:
		text = data.decode("utf-8") if isinstance(data, bytes) else data
		if text.startswith("\ufeff"):
			raise ValueError("BOM なしの UTF-8 で保存してください")
		return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
	except (ValueError, RecursionError) as e:
		raise ToolError("json_invalid", f"JSON を読めません: {e}", label) from e


def load(path, label=None):
	try:
		return parse(path.read_bytes(), label or str(path))
	except FileNotFoundError as e:
		raise ToolError("not_found", "見つかりません", label or str(path)) from e
	except OSError as e:
		raise ToolError("read_failed", f"読み込めません: {e.strerror}", label or str(path)) from e


def dumps(value):
	"""タブで字下げする。短い配列とオブジェクトは 1 行にまとめ、人が読みやすくする。"""
	return _format(value, 0) + "\n"


def _format(value, depth):
	if not isinstance(value, (dict, list)) or not value:
		return json.dumps(value, ensure_ascii=False, allow_nan=False)
	flat = _flat(value)
	holds_objects = isinstance(value, list) and any(isinstance(v, dict) for v in value)
	if depth and not holds_objects and len(flat) + depth * 4 <= LINE_LIMIT:
		return flat
	pad, end = "\t" * (depth + 1), "\t" * depth
	if isinstance(value, dict):
		rows = [f"{pad}{json.dumps(k, ensure_ascii=False)}: {_format(v, depth + 1)}" for k, v in value.items()]
		return "{\n" + ",\n".join(rows) + f"\n{end}}}"
	return "[\n" + ",\n".join(pad + _format(v, depth + 1) for v in value) + f"\n{end}]"


def _flat(value):
	if isinstance(value, dict) and value:
		return "{ " + ", ".join(f"{json.dumps(k, ensure_ascii=False)}: {_flat(v)}" for k, v in value.items()) + " }"
	if isinstance(value, list) and value:
		return "[ " + ", ".join(_flat(v) for v in value) + " ]"
	return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _replace(old, new):
	"""GUI などが読んでいる間は Windows が置き換えを拒むため、少し待ってやり直す。"""
	for wait in (0.02, 0.05, 0.1, 0.2, 0.4, 0.8, None):
		try:
			return os.replace(old, new)
		except PermissionError:
			if wait is None:
				raise
			time.sleep(wait)


def commit(changes):
	"""{パス: 内容（None は削除）} をまとめて反映する。途中で失敗したら、すべて元に戻す。"""
	mark = uuid.uuid4().hex[:8]
	ready, done = {}, []
	try:
		for path, data in changes.items():
			if data is not None:
				path.parent.mkdir(parents=True, exist_ok=True)
				ready[path] = path.with_name(f".{path.name}.{mark}.tmp")
				with open(ready[path], "xb") as f:
					f.write(data)
					f.flush()
					os.fsync(f.fileno())
		for path in changes:
			backup = None
			if path.exists():
				backup = path.with_name(f".{path.name}.{mark}.bak")
				_replace(path, backup)
			done.append((path, backup))
			if path in ready:
				_replace(ready[path], path)
	except OSError as e:
		for path, backup in reversed(done):
			if backup is not None:
				os.replace(backup, path)
			else:
				path.unlink(missing_ok=True)
		raise ToolError("write_failed", f"保存できないため、変更を取り消しました: {e.strerror or e}", str(e.filename or "")) from e
	finally:
		for path in ready.values():
			path.unlink(missing_ok=True)
	for _, backup in done:
		if backup is not None:
			backup.unlink(missing_ok=True)
