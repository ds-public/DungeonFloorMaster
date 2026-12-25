"""データを変える操作の共通の手順。下書きを一括して保存し、履歴に残す。"""

from . import history, work


def save(project, text, source="ai", **marks):
	"""下書きを保存し、履歴の番号を返す。変更がなければ None。排他は呼び出し側で取る。"""
	if not project.changes():
		project.pending = {}
		return None
	state = work.touch(project.root, text) if source == "ai" else None
	old = history.scan(project)
	history.catch_up(project, old, work.now())
	project.commit()
	info = {"id": state["id"], "text": state["text"]} if state else None
	return history.record(project, old, history.scan(project), text, source, info, work.now(), **marks)
