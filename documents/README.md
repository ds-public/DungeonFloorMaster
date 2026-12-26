# DungeonFloorMaster 仕様書

要件定義、本仕様、実装計画と、実装の結果を示す。利用者向けの説明書は [Manual](../Manual/index.html) にある。

| 文書 | 内容 | 状態 |
| --- | --- | --- |
| [01 要件定義書](01-Requirements.md) | 目的、役割、要件、詳細の決定事項 | 確定 |
| [02 判断の記録](02-Decisions.md) | 仕様を決めたときの論点と理由 | 確定 |
| [03 データ形式](03-DataFormat.md) | プロジェクトとフロアの JSON | 確定 |
| [04 計算の規則](04-Rules.md) | 通行、表示、光、回転、描画の範囲 | 確定 |
| [05 コマンド](05-Commands.md) | `dfm` のコマンド、文字の地図、検査 | 確定 |
| [06 画面](06-GUI.md) | 地図での編集とプレビュー | 確定 |
| [07 内部の構成](07-Architecture.md) | フォルダ、履歴、性能 | 確定 |
| [08 パーツの連携](08-Parts.md) | DungeonModelMaster に求める内容 | 確定 |
| [09 デプロイ](09-Deploy.md) | ゲームに組み込む形式 | 確定 |
| [10 実装計画書](10-ImplementationPlan.md) | 実装と改修の段階、完了条件 | 確定 |
| [11 ブラッシュアップ 1](11-Brushup.md) | 屋外、画面全体の演出、続く動き、時間帯 | 確定 |

## 利用者向けの文書の更新

- 画面、コマンド、見本を変えたら、[Manual](../Manual/index.html) の該当するページと画像を直し、[ReleaseNote](../ReleaseNote/index.html) に日付と内容を加える。時刻は書かず、同じ版に同じ日付があれば、その一覧の先頭に加える。
- `Samples/DungeonModel` は、DungeonModelMaster の `Samples/DungeonModel` の複製である。見本のフロアは、この中の `output` のパーツセットを使う。直接は書き換えず、書き出し直したものと、`assets` ごと差し替える。
- 版は、利用者の指示があったときだけ上げる。`dungeon_floor_master/__init__.py` の `__version__` を直し、ReleaseNote の先頭に新しい版の見出しを加える。
- 見本、リンク、説明書のコマンドは、`ai_temporary/tests/test_samples.py` で確かめる。
