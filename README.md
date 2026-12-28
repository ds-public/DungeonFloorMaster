# DungeonFloorMaster

グリッドで作られた迷宮を歩く 3D ダンジョン RPG の、マップデータを作るツールです。AI がコマンドでフロアの雛形を作り、人間が地図と 3D のプレビューで確かめて直します。

![見本のフロアを開いた画面](Manual/images/window.png)

## 使い始める

必要なものは、Windows 11 と Python 3.15 です。

1. `setup.bat` をダブルクリックし、必要なライブラリをこのフォルダの中に導入します。
2. `Samples` の中の `DungeonFloor` フォルダを、`dfm-gui.bat` へドラッグします。見本のフロアが開き、W、A、S、D キーで歩けます。
3. 詳しい使い方は、[ユーザーズマニュアル](https://ds-public.github.io/DungeonFloorMaster/Manual/)をブラウザで読みます。画面の「ヘルプ」からも開けます。手元のファイルは `Manual/index.html` です。

## 文書

| 場所 | 内容 |
| --- | --- |
| [マニュアル](https://ds-public.github.io/DungeonFloorMaster/Manual/) | 使い方。AI への頼み方と、AI 向けのコマンド |
| [リリースノート](https://ds-public.github.io/DungeonFloorMaster/ReleaseNote/) | 更新履歴 |
| [Samples/](Samples/) | 見本のフロアとパーツセット |
| [documents/](documents/README.md) | 開発用の仕様書 |

3D モデルは、別のツール DungeonModelMaster で作ります。

## ライセンス

このソフトウェアは [MIT ライセンス](LICENSE.txt)（[日本語の参考訳](LICENSE.ja.txt)）で公開しています。
