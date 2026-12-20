"""tkinter のモックの自動検証。デザイン案 × 画面状態の全組み合わせでウィジェットの配置を読み取り、
機械で検出できる違反を JSON で返す。使い方と結果の読み方は references/tkinter.md と references/inspection.md。

    python inspect_tk.py --manifest docs/mocks/<名前>/manifest.json [--out inspection.json]

終了コード: 0 = 違反なし / 1 = 違反あり / 2 = 検証不能 / 3 = 未実施(tkinter が無い、ディスプレイが無い)
"""
import argparse
import importlib.util
import json
import pathlib
import sys

sys.dont_write_bytecode = True  # モックのフォルダに __pycache__ を作らない

# Windows では標準出力がコンソールの文字コード(cp932)になり、読む側の UTF-8 と食い違うので固定する
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def finish(result, code, out_path):
    text = json.dumps(result, ensure_ascii=False, indent=1)
    if out_path:
        pathlib.Path(out_path).write_text(text + "\n", encoding="utf-8")
    print(text)
    sys.exit(code)


def hexof(widget, color):
    r, g, b = widget.winfo_rgb(color)
    return "#%02x%02x%02x" % (r >> 8, g >> 8, b >> 8)


def lum(h):
    v = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from walk(child)


class Unverifiable(Exception):
    pass


# 検証用のウィンドウを置く位置。画面の外に置き、表示された扱い(配置が計算される状態)のまま人の目に触れさせない。
# 非表示(withdraw)にすると部品の大きさが 1×1 になり読み取れないので、隠すのではなく画面の外に出す。
# Windows には仮想ディスプレイが無いので、こうしないと利用者の画面にウィンドウが出る
OFFSCREEN = -32000


def place_offscreen(root, width, height):
    root.geometry("%dx%d+%d+%d" % (width, height, OFFSCREEN, OFFSCREEN))
    if sys.platform == "win32":
        try:
            root.attributes("-toolwindow", True)  # タスクバーにボタンを出さない
        except Exception:  # noqa: BLE001 - 属性が無い Tk でも検証は続ける
            pass


def inspect(tk, mock, variant, state, size, tokens, setting=None):
    """1 つの組み合わせを読み取る。戻り値は (違反の一覧, 文字の省略の件数, 読み取れなかったウィジェットの件数)。"""
    width, height = size
    root = tk.Tk()
    place_offscreen(root, width, height)
    try:
        built = mock.build(root, variant, state, dict(setting)) if setting else mock.build(root, variant, state)
        if not built:
            return [{"check": "画面状態の欠落",
                     "detail": "デザイン案 %s の画面状態 %s が構築されない" % (variant, state)}], 0, 0
        root.update()
        actual = (root.winfo_width(), root.winfo_height())
        # 非表示のウィンドウは Linux では 1×1 になるが、Windows では指定の大きさのまま返るので、表示の有無も見る
        if actual != (width, height) or not root.winfo_ismapped():
            raise Unverifiable("指定のウィンドウの大きさ %d×%d で表示できなかった(実際は %d×%d)。"
                               "ウィンドウを非表示にしていないか確かめる" % (width, height, actual[0], actual[1]))
        ox, oy = root.winfo_rootx(), root.winfo_rooty()
        out, leaves, clipped, unread = [], [], 0, 0
        for w in walk(root):
            keys = w.keys()
            text = str(w.cget("text"))[:14] if "text" in keys else ""
            name = "%s「%s」" % (str(w).split(".")[-1], text)
            if not w.winfo_ismapped():
                # 配置を指定したのに表示されないウィジェットは、ウィンドウに収まらなかったもの
                # (pack・grid は、収まらないウィジェットを領域の外に置かず、表示しない)
                if w.winfo_manager():
                    out.append({"check": "はみ出し", "detail": "%s がウィンドウに収まらず表示されない" % name})
                continue
            if w.winfo_class().startswith("T") and w.winfo_class() not in ("Toplevel", "Text", "Tk"):
                unread += 1  # ttk のウィジェット(クラス名が TButton・Treeview・TCombobox など)
                continue
            if "fg" not in keys and "bg" not in keys and "background" not in keys:
                unread += 1  # ttk のウィジェットなど、色を外から読み取れないもの
                continue
            if tokens:
                for opt in ("bg", "fg"):
                    if opt in keys:
                        hx = hexof(w, w.cget(opt))
                        if hx not in tokens:
                            out.append({"check": "制約にない色", "detail": "%s の %s が %s" % (name, opt, hx)})
            if "text" not in keys or "fg" not in keys or not text:
                continue
            x, y = w.winfo_rootx() - ox, w.winfo_rooty() - oy
            ww, hh = w.winfo_width(), w.winfo_height()
            leaves.append((name, x, y, ww, hh))
            if x < -1 or y < -1 or x + ww > width + 1 or y + hh > height + 1:
                out.append({"check": "はみ出し",
                            "detail": "%s が表示領域の外(x %d〜%d, y %d〜%d)" % (name, x, x + ww, y, y + hh)})
            if w.winfo_reqwidth() > ww + 1:
                clipped += 1
            fg, bg = hexof(w, w.cget("fg")), hexof(w, w.cget("bg"))
            a, b = lum(fg), lum(bg)
            ratio = (max(a, b) + 0.05) / (min(a, b) + 0.05)
            if ratio < 4.5:
                out.append({"check": "コントラスト比の不足", "detail": "%s %s / %s = %.2f" % (name, fg, bg, ratio)})
        for i in range(len(leaves)):
            for j in range(i + 1, len(leaves)):
                n1, x1, y1, w1, h1 = leaves[i]
                n2, x2, y2, w2, h2 = leaves[j]
                ow = min(x1 + w1, x2 + w2) - max(x1, x2)
                oh = min(y1 + h1, y2 + h2) - max(y1, y2)
                if ow > 2 and oh > 2:
                    out.append({"check": "要素の重なり", "detail": "%s と %s(%d×%d px)" % (n1, n2, ow, oh)})
        return out, clipped, unread
    finally:
        root.destroy()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    manifest_path = pathlib.Path(args.manifest).resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    mock_file = manifest_path.parent / manifest.get("mock", "mock.py")
    size = (manifest.get("viewing") or {}).get("viewport") or {}
    if not mock_file.exists():
        finish({"status": "検証不能", "reason": "モックのファイルが無い: %s" % mock_file}, 2, args.out)
    if not size.get("width") or not size.get("height"):
        finish({"status": "検証不能", "reason": "manifest の viewing.viewport にウィンドウの幅と高さが無い"}, 2, args.out)
    tokens = [(c if isinstance(c, str) else c["value"]).lower()
              for c in (manifest.get("tokens") or {}).get("colors", [])]
    try:
        import tkinter as tk
    except ImportError as e:
        finish({"status": "未実施", "reason": "tkinter を読み込めない(%s)" % e}, 3, args.out)
    try:
        probe = tk.Tk()
        tk_version = str(probe.tk.call("info", "patchlevel"))
        probe.destroy()
    except tk.TclError as e:
        finish({"status": "未実施", "reason": "ウィンドウを表示できない(%s)。references/tkinter.md の"
                "「ディスプレイが無い環境」を参照" % e}, 3, args.out)
    spec = importlib.util.spec_from_file_location("ui_mock_target", mock_file)
    mock = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mock)

    inspected_with = "Python %s / Tk %s" % (sys.version.split()[0], tk_version)
    results, unread_total = [], 0
    # 値の候補(params)は、ほかをデフォルト値にしたまま 1 つずつ切り替えて検証する
    params = manifest.get("params") or []
    defaults = {p["id"]: p.get("default", p["options"][0]["id"]) for p in params}
    settings = [defaults] if params else [None]
    for p in params:
        for o in p["options"]:
            if o["id"] != defaults[p["id"]]:
                settings.append(dict(defaults, **{p["id"]: o["id"]}))
    for v in manifest["variants"]:
        for s in manifest["states"]:
            for setting in settings:
                try:
                    viol, clipped, unread = inspect(tk, mock, v["id"], s["id"], (size["width"], size["height"]),
                                                    tokens, setting)
                except Unverifiable as e:
                    finish({"status": "検証不能", "reason": str(e), "inspected_with": inspected_with}, 2, args.out)
                unread_total += unread
                row = {"variant": v["id"], "state": s["id"], "clipped": clipped,
                       "unread_widgets": unread, "violations": viol}
                if setting:
                    row["params"] = setting
                results.append(row)
    by_check, total = {}, 0
    for r in results:
        for viol in r["violations"]:
            by_check[viol["check"]] = by_check.get(viol["check"], 0) + 1
            total += 1
    finish({"status": "違反あり" if total else "違反なし", "inspected_with": inspected_with,
            "viewport": {"width": size["width"], "height": size["height"]}, "tokens_checked": bool(tokens),
            "combinations": len(results), "violations": total, "by_check": by_check,
            "unread_widgets": unread_total, "results": results}, 1 if total else 0, args.out)


if __name__ == "__main__":
    main()
