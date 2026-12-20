# tkinter のモック

## モックのルール

- **Python のスクリプト 1 ファイル**(`mock.py`)にする。標準ライブラリだけで動かす
- `build(root, variant, state)` という関数を用意する。渡されたウィンドウ(`root`)に画面を構築し、
  構築できたら `True`、対応していないデザイン案・画面状態なら `False` を返す。自動検証はこの関数を呼ぶ
- 値の候補(`manifest.json` の `params`)があるときは、`build(root, variant, state, params)` と 4 つ目の引数を受け取る。
  `params` は `{項目の id: 候補の id}` の辞書で、全項目が入る。対応していない候補では `False` を返す。
  直接実行のときは、項目ごとのオプション(`--row 2.0`)で切り替えられるようにし、省略時はデフォルト値を使う
- `build` の中で `root.mainloop()` を呼ばない。`root.geometry()` と `root.withdraw()` も呼ばない
  (ウィンドウの大きさと表示は、呼び出す側が決める)
- スクリプトを直接実行したときは、利用者への提示用としてウィンドウを表示する:
  `python mock.py --variant a --state normal`。ウィンドウの大きさは `manifest.json` の表示領域に合わせる
- ウィンドウのタイトルに「モック(合否の判定には使いません)」と入れる
- 色は辞書 1 つに定義して使う(`C = {"text": "#1f2933", ...}`)。ウィジェットごとに値を直接書かない
- **ウィジェットは本番で使うものと同じにする。** 本番が ttk のウィジェット(`ttk.Treeview` の表、`ttk.Scrollbar`)を
  使う画面は、モックでも ttk を使う。一覧・表は、通常 `ttk.Treeview` とスクロールバーで構築する
- ttk のウィジェットは、内部の文字の位置と色を外から読み取れず、自動検証の対象外になる。対象外になった件数
  (`unread_widgets`)をデザイン案の一覧に書き、その部分のはみ出し・文字の省略・コントラスト比を受入テストに残す。
  **自動検証で読み取れるようにするために、tk のラベルを並べた作りに置き換えない**
- ttk のテーマは本番と同じものを使う。OS の標準のテーマでは変えられない色がある(表の見出しの背景など。Windows での
  挙動は未確認)。本番で再現できるか分からない配色を値の候補にするときは、テーマを仮決めした項目として提示し、
  本番の OS での見え方を受入テストに残す
- 件数が多い画面状態は、本番と同じスクロールの部品で表示する。スクロールを使わない画面で件数を打ち切るときは、
  打ち切ること自体が仕様になるので、得失の欄に書く

```python
import argparse
import tkinter as tk

C = {"bg": "#ffffff", "text": "#1f2933"}

def build(root, variant, state):
    if variant not in ("a", "b") or state not in ("normal", "empty", "many", "error"):
        return False
    tk.Label(root, text="貸し借りの記録", bg=C["bg"], fg=C["text"]).pack(anchor="w")
    return True

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="a")
    ap.add_argument("--state", default="normal")
    args = ap.parse_args()
    root = tk.Tk()
    root.title("モック(合否の判定には使いません)")
    root.geometry("720x480")
    build(root, args.variant, args.state)
    root.mainloop()
```

## 自動検証の実行

```
python <スキルのフォルダ>/scripts/inspect_tk.py --manifest docs/mocks/<名前>/manifest.json --out docs/mocks/<名前>/inspection.json
```

- tkinter にヘッドレスモードは無い。スクリプトは、組み合わせの数だけウィンドウを作り、**画面の外の座標**に置いて
  読み取る(表示された扱いのまま、人の目には見えない。Windows ではタスクバーにもボタンを出さない)。Windows では、
  画面にウィンドウを出してはいけない端末でも、このスクリプトはそのまま実行してよい
- **ウィンドウを非表示(`withdraw`)にして検証しない**(非表示にすると部品の大きさが 1×1 になり、配置を読み取れない。
  スクリプトはこの場合を「検証不能」として止める)
- モックを直接実行して利用者に見せるとき(`python mock.py`)は、ウィンドウが画面に表示される。利用者の端末で
  AI が直接実行するときは、先に伝える

### ディスプレイが無い環境

Linux のサーバーやクラウドのセッションでは、仮想ディスプレイ(Xvfb)の上で実行する。
Windows では画面の外に置くので、仮想ディスプレイは要らない(macOS は、画面の外に置いたウィンドウを
画面の内側へ戻すことがあり、未確認)。

```
xvfb-run -a python inspect_tk.py --manifest ...
```

この場合、利用者の OS(Windows・macOS)とはフォントとウィジェットの大きさが異なる。
`viewing.inspected_with` に「Linux の仮想ディスプレイで検証。<利用者の OS> の Tk・フォントとの差異は未検証」と
書き、文字の省略とはみ出しを受入テストに残す。

## 自動検証を実行できないとき

結果が「未実施」になるのは、tkinter を読み込めないか、ウィンドウを表示できないときである。

1. 別の Python に tkinter が入っていないかを確かめる(同じ端末に複数の Python があることが多い)
2. 仮想ディスプレイを使えるなら、上の方法で実行する
3. どちらもできないときは、自動検証を行わない。デザイン案の一覧の検証結果の欄に「自動検証は未実施(理由)」と
   書き、検証項目 5 つを受入テストに残す

## スクリーンショットの取得

利用者の閲覧端末で Python を実行できないときは、モックのウィンドウのスクリーンショットを提示する。
取得には、実行環境にあるツール(仮想ディスプレイなら `import -window root`、Windows なら PowerShell の画面取得)を使う。
取得できないときは、その旨を伝え、モックの操作可否を「表示のみ・画像なし」と記録して、デザイン案の一覧の文面
(軸・得失・検証結果)だけで選定してもらう。
