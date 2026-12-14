#!/usr/bin/env python3
"""章の順序を入れ替える前の原稿(第 1 章が文書情報)を、今の章の順序に書き換える。

使い方: python spec_migrate.py <原稿のパス> [--dry-run]

- 章のまとまりを新しい順に並べ替え、章見出し(## N)と節見出し(### N.M)の番号を振り直す
- 本文の「第 N 章」「N 章」と、節の名前が続く「N.M 名前」も新しい番号に書き換える。書き換えた行は
  標準出力に「-」「+」で並べる。名前の続かない「N.M」は版の番号と見分けられないので書き換えず、
  「?」で並べる(旧い節の番号なら手で直す)
- 章の中身は変えない。元の原稿は <原稿>.bak に残す
"""
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec_build  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

NEW_NUMBERS = dict((name, no) for no, name, _, _ in spec_build.CHAPTERS + [spec_build.CODE_CHAPTER])
# 生成する章も、旧番号で文中から指されていることがある
OLD_ALL = dict(spec_build.OLD_NUMBERS)
OLD_ALL.update({7: "機能一覧", 13: "仕様の確定状況", 15: "保守のための情報"})
OLD_TO_NEW = dict((old, NEW_NUMBERS[name]) for old, name in OLD_ALL.items())
# 節を持つ章(旧番号)
OLD_SUB_CHAPTERS = (3, 4, 5, 15)
SUB_NAMES = [name for subs in spec_build.REQUIRED_SUBS.values() for name in subs] + [
    "環境変数", "ファイル・フォルダの更新処理", "例外の送出箇所", "例外の包括的な捕捉箇所"]

HEAD_RE = re.compile(r"^##\s+(\d+)\s+(.+)$")
SUB_RE = re.compile(r"^###\s+(\d+)\.(\d+)\s+(.+)$")


def rewrite_refs(line):
    """本文の章・節の番号を新しい番号にする。"""
    def chapter_no(m):
        old = int(m.group(2))
        return "{0}{1}{2}".format(m.group(1), OLD_TO_NEW.get(old, old), m.group(3))
    # 1 回で置き換える(2 回に分けると、書き換えた番号をもう一度書き換えてしまう)
    line = re.sub(r"(第\s*|(?<![\d.]))(\d+)(\s*章)", chapter_no, line)

    # 節の番号は、節の名前が続くときだけ書き換える(「PowerShell 5.1」のような版の番号と見分けられないため)
    def sub_no(m):
        old = int(m.group(1))
        if old not in OLD_SUB_CHAPTERS:
            return m.group(0)
        return "{0}.{1}{2}".format(OLD_TO_NEW[old], m.group(2), m.group(3))
    return re.sub(r"(?<![\d.A-Za-z_/-])(\d+)\.(\d)(\s*(?:{0}))".format("|".join(SUB_NAMES)), sub_no, line)


def suspicious(line):
    """節の番号らしいが、名前が続かず書き換えなかったもの。"""
    return re.search(r"(?<![\d.A-Za-z_/-])(3|4|5)\.[1-3](?![\d.])", line)


def migrate(text):
    """(新しい原稿, 書き換えた本文の行の一覧, 番号を確かめてほしい行の一覧) を返す。旧い章立てでなければ SpecError。"""
    lines = text.splitlines()
    head, blocks, current = [], {}, None
    order = []
    for line in lines:
        m = HEAD_RE.match(line.strip())
        if m:
            current = int(m.group(1))
            if spec_build.OLD_NUMBERS.get(current) != m.group(2).strip():
                raise spec_build.SpecError(
                    "「{0}」は旧い章立ての章見出しではありません。この原稿は書き換えの対象外です。".format(line.strip()))
            blocks[current] = []
            order.append(current)
            continue
        (head if current is None else blocks[current]).append(line)
    if sorted(order) != sorted(spec_build.OLD_NUMBERS) or order != sorted(order):
        raise spec_build.SpecError("旧い章立ての章がそろっていません(見つかった章: {0})。".format(
            " ".join(str(n) for n in order) or "なし"))

    changed, unsure = [], []
    out = list(head)
    for new_no, name, _, authored in spec_build.CHAPTERS:
        if not authored:
            continue
        old_no = [n for n, v in spec_build.OLD_NUMBERS.items() if v == name][0]
        out.append("## {0} {1}".format(new_no, name))
        for line in blocks[old_no]:
            m = SUB_RE.match(line.strip())
            if m and int(m.group(1)) == old_no:
                out.append("### {0}.{1} {2}".format(new_no, m.group(2), m.group(3)))
                continue
            new_line = rewrite_refs(line)
            if new_line != line:
                changed.append((line, new_line))
            if suspicious(new_line):
                unsure.append(new_line)
            out.append(new_line)
        # 章の間の空行を保つ
        while out and out[-1] == "" and len(out) > 1 and out[-2] == "":
            out.pop()
    if out and out[-1] != "":
        out.append("")
    # 旧い最終章の後ろの空行と、新しい最終章の後ろの空行をそろえる
    body = "\n".join(out)
    body = re.sub(r"([^\n])\n(## \d)", r"\1\n\n\2", body)
    return body if body.endswith("\n") else body + "\n", changed, unsure


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    path = args[0]
    with io.open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        new_text, changed, unsure = migrate(text)
    except spec_build.SpecError as error:
        print(error, file=sys.stderr)
        return 1
    for before, after in changed:
        print("- " + before.strip())
        print("+ " + after.strip())
    for line in unsure:
        print("? " + line.strip())
    if unsure:
        print("「?」の行は、節の番号に見えるが書き換えていません。旧い節の番号(3.x・4.x・5.x)なら手で直します。")
    if "--dry-run" in argv:
        return 0
    with io.open(path + ".bak", "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(new_text)
    print("{0} を新しい章の順序に書き換えました(本文の番号の書き換え {1} 行。元の原稿は {0}.bak)。".format(
        path, len(changed)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
