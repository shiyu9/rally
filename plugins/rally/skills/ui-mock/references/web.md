# Web のモック

## モックのルール

- **単一の HTML ファイル**(`mock.html`)にする。CSS と JavaScript はファイルの中に書く。外部への通信を行わない
  (利用者がローカルのファイルとして開いても、通信できない環境でも表示できる)
- 本番が UI ライブラリや CSS フレームワークを使うなら、モックでも同じものを同じバージョンで使う。
  その場合は、ライブラリのファイルをモックと同じフォルダに置いて相対パスで読み込む
- デザイン案と画面状態は、URL のパラメータで切り替える: `mock.html?variant=a&state=many`。
  パラメータが無いときは、最初の案の通常の画面状態を表示する
- 値の候補(`manifest.json` の `params`)も URL のパラメータで切り替える: `mock.html?variant=a&font=18`。パラメータの名前は
  `params` の `id`、値は候補の `id`。パラメータが無いときはデフォルト値を使う。反映した値は、`<body>` の
  `data-param-<id>` 属性に設定する(`data-param-font="18"`)。対応していない値では設定しない。
  操作用のバーには、値の候補を切り替えるリンクも置く
- モックの画面は `data-mock-root` 属性を付けた要素の中に構築する。案や画面状態を切り替えるリンクのバーなど、
  モックの操作用の部分は、その要素の外に置く(色の検証は `data-mock-root` の中だけを対象にする)。
  縦方向の収まり(`fits_height`・`page_height`)には操作用のバーの高さも含まれるので、バーは 1 行に収める
- 表示が終わったら、`document.body.dataset.variant` と `document.body.dataset.state` に、表示した案と
  画面状態の `id` を設定する。表示できない組み合わせでは設定しない(自動検証が「画面状態の欠落」を検出する手掛かり)
- 色・文字の大きさ・余白は、CSS のカスタムプロパティ(`:root{--text:#1f2933}`)で 1 か所に定義する
- 文字が表示幅に収まらないときの扱い(省略・折り返し)を CSS で明示する。指定しないと、長い文字列の
  画面状態で「はみ出し」になる

```html
<body>
<header class="mockbar">モック(合否の判定には使いません) <a href="?variant=a">案 a</a> <a href="?variant=b">案 b</a></header>
<main data-mock-root></main>
<script>
const q = new URLSearchParams(location.search);
const variant = q.get('variant') || 'a';
const state = q.get('state') || 'normal';
const root = document.querySelector('[data-mock-root]');
if (render(root, variant, state)) {          // 表示できた組み合わせだけ true を返す
  document.body.dataset.variant = variant;
  document.body.dataset.state = state;
}
</script>
</body>
```

## 自動検証の実行

```
node <スキルのフォルダ>/scripts/inspect_web.js --manifest docs/mocks/<名前>/manifest.json --out docs/mocks/<名前>/inspection.json
```

| オプション | 内容 |
|---|---|
| `--manifest` | `manifest.json` のパス(必須) |
| `--channel` | 検証に使うブラウザ。`msedge`(Microsoft Edge)、`chrome`(Google Chrome)。省略時は Playwright に同梱の Chromium |
| `--out` | 結果を書き出すファイル |

- 利用者の表示ソフトウェアが Edge か Chrome で、AI の実行環境にも導入されていれば、`--channel` で同じブラウザを使う
- Safari・Firefox で閲覧する利用者の場合は、Chromium で検証し、`viewing.inspected_with` に
  「Chromium で検証。Safari との差異は未検証」と書く
- 必要なもの: Node.js と、`require('playwright')` で読み込める Playwright

## 自動検証を実行できないとき

結果が「未実施」になるのは、Playwright を読み込めないか、ブラウザを起動できないときである。

1. プロジェクトが既に Playwright を使っている(E2E で使用)なら、プロジェクトのフォルダで実行する
2. 使っていないなら、**導入してよいかを利用者に 1 回だけ確認する**(導入はプロジェクトの依存関係を増やす)。
   利用者が閲覧端末の前にいない・コマンドを実行できない環境なら、確認せずに 3 へ進む
3. 導入しないときは、自動検証を行わない。デザイン案の一覧の検証結果の欄に「自動検証は未実施(Playwright が無い)」と
   書き、検証項目 5 つを受入テストに残す

## スクリーンショットの取得

利用者がモックを操作できないとき(表示のみ)は、Playwright で全組み合わせのうち通常の画面状態の
スクリーンショットを、`manifest.json` の表示領域の大きさで取得して提示する。取得した画像を加工しない。
