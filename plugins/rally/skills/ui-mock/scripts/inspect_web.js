// Web モックの自動検証。デザイン案 × 画面状態の全組み合わせをヘッドレスモードのブラウザに表示し、
// 機械で検出できる違反を JSON で返す。使い方と結果の読み方は references/web.md と references/inspection.md。
//
//   node inspect_web.js --manifest docs/mocks/<名前>/manifest.json [--channel msedge|chrome] [--out inspection.json]
//
// 終了コード: 0 = 違反なし / 1 = 違反あり / 2 = 検証不能 / 3 = 未実施(Playwright が無い)
'use strict';
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');

function arg(name) {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 ? process.argv[i + 1] : null;
}

function finish(result, code, outPath) {
  const text = JSON.stringify(result, null, 1);
  if (outPath) fs.writeFileSync(outPath, text + '\n', 'utf8');
  console.log(text);
  process.exit(code);
}

// ページの中で実行する読み取り。違反の一覧と、提示時に添える情報を返す
function readPage(tokens) {
  const out = [];
  const root = document.querySelector('[data-mock-root]');
  const hex = (c) => {
    const m = c.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(',').map((s) => parseFloat(s));
    if (p.length > 3 && p[3] === 0) return 'transparent';
    return '#' + p.slice(0, 3).map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');
  };
  const lum = (h) => {
    const v = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255)
      .map((x) => (x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4)));
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  };
  const bgOf = (el) => {
    for (let e = el; e; e = e.parentElement) {
      const b = hex(getComputedStyle(e).backgroundColor);
      if (b && b !== 'transparent') return b;
    }
    return '#ffffff';
  };
  const name = (el) => el.tagName.toLowerCase()
    + (el.className ? '.' + String(el.className).trim().split(/\s+/).join('.') : '')
    + '「' + (el.textContent || '').trim().slice(0, 16) + '」';
  const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';

  if (document.documentElement.scrollWidth > window.innerWidth + 1) {
    out.push({ check: 'はみ出し', detail: 'ページの幅 ' + document.documentElement.scrollWidth
      + 'px が表示領域の幅 ' + window.innerWidth + 'px を超える(横スクロールが発生する)' });
  }
  const all = [...document.querySelectorAll('body *')]
    .filter((e) => !['SCRIPT', 'STYLE'].includes(e.tagName) && visible(e));
  const leaves = all.filter((e) => e.children.length === 0 && (e.textContent || '').trim());

  if (tokens.length && root) {
    for (const el of all) {
      if (!root.contains(el)) continue;
      const cs = getComputedStyle(el);
      const props = [['color', cs.color], ['background-color', cs.backgroundColor],
        ['border-top-color', cs.borderTopWidth !== '0px' ? cs.borderTopColor : 'rgba(0,0,0,0)']];
      for (const [prop, val] of props) {
        const hx = hex(val);
        if (hx && hx !== 'transparent' && !tokens.includes(hx)) {
          out.push({ check: '制約にない色', detail: name(el) + ' の ' + prop + ' が ' + hx });
        }
      }
    }
  }
  for (const el of leaves) {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (r.right > window.innerWidth + 1 || r.left < -1) {
      out.push({ check: 'はみ出し', detail: name(el) + ' が表示領域の外(left ' + Math.round(r.left)
        + ', right ' + Math.round(r.right) + ')' });
    }
    const fg = hex(cs.color);
    const bg = bgOf(el);
    if (fg && fg !== 'transparent') {
      const a = lum(fg);
      const b = lum(bg);
      const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      const px = parseFloat(cs.fontSize);
      const large = px >= 24 || (px >= 18.66 && parseInt(cs.fontWeight, 10) >= 700);
      if (ratio < (large ? 3 : 4.5)) {
        out.push({ check: 'コントラスト比の不足', detail: name(el) + ' ' + fg + ' / ' + bg + ' = ' + ratio.toFixed(2) });
      }
    }
  }
  for (let i = 0; i < leaves.length; i++) {
    for (let j = i + 1; j < leaves.length; j++) {
      const a = leaves[i].getBoundingClientRect();
      const b = leaves[j].getBoundingClientRect();
      const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (w > 2 && h > 2) {
        out.push({ check: '要素の重なり', detail: name(leaves[i]) + ' と ' + name(leaves[j])
          + '(' + Math.round(w) + '×' + Math.round(h) + 'px)' });
      }
    }
  }
  return {
    violations: out,
    // 違反ではなく、デザイン案の一覧に載せる情報
    // 横方向の省略(1 行で末尾を切る)と、縦方向の省略(行数を制限して切る)の両方を数える
    clipped: leaves.filter((e) => e.scrollWidth > e.clientWidth || e.scrollHeight > e.clientHeight + 1).length,
    // 内容の下端(表示領域より低くても実際の高さを返す)
    page_height: Math.max(0, ...all.map((e) => Math.round(e.getBoundingClientRect().bottom + window.scrollY))),
    fits_height: document.documentElement.scrollHeight <= window.innerHeight + 1,
    inner: { width: window.innerWidth, height: window.innerHeight },
    rendered: !!(root && root.children.length),
    state: document.body.dataset.state || null,
    variant: document.body.dataset.variant || null,
    params: Object.fromEntries([...document.body.attributes].filter((a) => a.name.startsWith('data-param-'))
      .map((a) => [a.name.slice('data-param-'.length), a.value])),
  };
}

(async () => {
  const manifestPath = arg('manifest');
  const outPath = arg('out');
  if (!manifestPath) finish({ status: '検証不能', reason: '--manifest の指定が無い' }, 2, null);
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  const dir = path.dirname(path.resolve(manifestPath));
  const mockFile = path.join(dir, manifest.mock || 'mock.html');
  const vp = manifest.viewing && manifest.viewing.viewport;
  if (!fs.existsSync(mockFile)) finish({ status: '検証不能', reason: 'モックのファイルが無い: ' + mockFile }, 2, outPath);
  if (!vp || !vp.width || !vp.height) finish({ status: '検証不能', reason: 'manifest の viewing.viewport に表示領域の幅と高さが無い' }, 2, outPath);
  const tokens = ((manifest.tokens && manifest.tokens.colors) || [])
    .map((c) => (typeof c === 'string' ? c : c.value).toLowerCase());

  let chromium;
  try {
    ({ chromium } = require('playwright'));
  } catch (e) {
    finish({ status: '未実施', reason: 'Playwright を読み込めない(' + e.code + ')。references/web.md の「自動検証を実行できないとき」を参照' }, 3, outPath);
  }
  const channel = arg('channel');
  let browser;
  try {
    browser = await chromium.launch(channel ? { channel } : {});
  } catch (e) {
    finish({ status: '未実施', reason: 'ブラウザを起動できない: ' + String(e.message).split('\n')[0] }, 3, outPath);
  }
  const browserName = (channel || 'chromium') + ' ' + browser.version();
  const results = [];
  let unverifiable = null;
  // 値の候補(params)は、ほかをデフォルト値にしたまま 1 つずつ切り替えて検証する
  const params = manifest.params || [];
  const defaults = Object.fromEntries(params.map((p) => [p.id, p.default || p.options[0].id]));
  const settings = [defaults];
  for (const p of params) {
    for (const o of p.options) {
      if (o.id !== defaults[p.id]) settings.push(Object.assign({}, defaults, { [p.id]: o.id }));
    }
  }
  for (const v of manifest.variants) {
    for (const s of manifest.states) {
     for (const setting of settings) {
      const page = await browser.newPage({ viewport: { width: vp.width, height: vp.height } });
      const url = pathToFileURL(mockFile).href + '?variant=' + encodeURIComponent(v.id) + '&state=' + encodeURIComponent(s.id)
        + Object.entries(setting).map(([k, val]) => '&' + encodeURIComponent(k) + '=' + encodeURIComponent(val)).join('');
      await page.goto(url);
      const r = await page.evaluate(readPage, tokens);
      await page.close();
      if (r.inner.width !== vp.width || r.inner.height !== vp.height) {
        unverifiable = '指定の表示領域 ' + vp.width + '×' + vp.height + ' で表示できなかった(実際は '
          + r.inner.width + '×' + r.inner.height + ')';
        break;
      }
      if (!r.rendered || r.state !== s.id || r.variant !== v.id) {
        r.violations.push({ check: '画面状態の欠落', detail: 'デザイン案 ' + v.id + ' の画面状態 ' + s.id + ' が表示されない' });
      }
      for (const [k, val] of Object.entries(setting)) {
        if (r.params[k.toLowerCase()] !== val) {
          r.violations.push({ check: '画面状態の欠落', detail: 'デザイン案 ' + v.id + ' の画面状態 ' + s.id
            + ' で、値の候補 ' + k + '=' + val + ' が反映されない' });
        }
      }
      const row = { variant: v.id, state: s.id, fits_height: r.fits_height, page_height: r.page_height,
        clipped: r.clipped, violations: r.violations };
      if (params.length) row.params = setting;
      results.push(row);
     }
     if (unverifiable) break;
    }
    if (unverifiable) break;
  }
  await browser.close();
  if (unverifiable) finish({ status: '検証不能', reason: unverifiable, inspected_with: browserName }, 2, outPath);

  const byCheck = {};
  let total = 0;
  for (const r of results) {
    for (const v of r.violations) {
      byCheck[v.check] = (byCheck[v.check] || 0) + 1;
      total += 1;
    }
  }
  finish({ status: total ? '違反あり' : '違反なし', inspected_with: browserName,
    viewport: { width: vp.width, height: vp.height }, tokens_checked: tokens.length > 0,
    combinations: results.length, violations: total, by_check: byCheck, results }, total ? 1 : 0, outPath);
})();
