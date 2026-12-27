"""大型物件の棚卸し（読むだけ）。要素を種類ごとに数え、編集できる物とできない物（ホットリンク内など）に分ける。

使い方：
    python scripts/inventory.py                         # 数だけ（種類 × 編集可否）。数万要素でも数分で終わる想定
    python scripts/inventory.py --details Wall          # 壁の詳細を分割して取り、取得データ/ に1行1要素で保存
    python scripts/inventory.py --details Wall --story 3 --label T01前   # 3階（階の index）だけ。変更前の控えに使う
    python scripts/inventory.py --details Wall --bbox   # 3D の範囲（高さの確かめ用）も取る

決まり：
- 読み取りは種類ごと・config.json の chunk_size 個ごとに分ける。全要素の詳細を1回で取らない。
- 取ったデータは work/取得データ/ に残し、同じ物を何度も Archicad に聞かない（聞き直す時は --label を変える）。
- 平面図の窓で流す。3D や断面の窓のままだと 0 件や一部だけが返る（その時は警告を出す）。
- GetElementsInDrawOrder は使わない。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tapir_http as t

OUT = os.path.join(t.WORK, '取得データ')


def opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args else default


def elements_of(ty):
    return t.call('GetElementsByType', {'elementType': ty}).get('elements', [])


def editable(els):
    """編集できる要素だけを返す（ホットリンク内・ロック・他人の確保は外れる）。"""
    out = []
    for part in t.chunks(els, t.CHUNK * 10):      # ID だけなので大きめに分ける
        out.extend(t.call('FilterElements', {'elements': part, 'filters': ['IsEditable']}).get('elements', []))
    return out


def window_warning():
    try:
        w = t.call('GetCurrentWindowType', {}, timeout=30).get('currentWindowType')
    except Exception:
        return None
    if w and w != 'FloorPlan':
        print('注意: 今の窓は %s。平面図の窓に切り替えてから流し直す（このままだと件数が欠ける）' % w)
    return w


def count_all(info):
    stories = t.call('GetStories', {}).get('stories', [])
    try:
        hot = t.call('GetHotlinks', {}).get('hotlinks', [])
    except Exception as e:
        hot = None
        print('（ホットリンクの一覧は読めなかった: %s）' % str(e)[:80])

    def flat(nodes):
        n = 0
        for h in nodes or []:
            n += 1 + flat(h.get('children'))
        return n

    rows, total, total_ed = [], 0, 0
    for ty in t.CFG['element_types']:
        try:
            els = elements_of(ty)
        except Exception as e:
            rows.append((ty, '?', '?', str(e)[:60]))
            continue
        ed = len(editable(els)) if els else 0
        rows.append((ty, len(els), ed, ''))
        total += len(els)
        total_ed += ed
        print('   %-12s %7d 件（編集可 %d）' % (ty, len(els), ed), flush=True)
    summary = {'time': time.strftime('%Y-%m-%d %H:%M:%S'), 'projectPath': info.get('projectPath'),
               'window': window_warning(), 'stories': len(stories),
               'hotlinks': None if hot is None else flat(hot),
               'types': [{'type': r[0], 'count': r[1], 'editable': r[2], 'note': r[3]} for r in rows],
               'total': total, 'editable': total_ed}
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, 'inventory.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    md = ['# 棚卸し（%s）' % summary['time'], '', '- 対象：`%s`' % info.get('projectPath'),
          '- 階：%d　ホットリンク：%s　窓：%s' % (len(stories), summary['hotlinks'], summary['window']), '',
          '| 種類 | 件数 | 編集可 | 編集不可（ホットリンク内など） |', '|---|---:|---:|---:|']
    for ty, n, ed, note in rows:
        md.append('| %s | %s | %s | %s |' % (ty, n, ed, note or (n - ed if isinstance(n, int) else '')))
    md.append('| 合計 | %d | %d | %d |' % (total, total_ed, total - total_ed))
    with open(os.path.join(OUT, 'inventory.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(md) + '\n')
    print('合計 %d 件（編集可 %d、編集不可 %d）→ work/取得データ/inventory.md' % (total, total_ed, total - total_ed))
    if total and total_ed < total:
        print('編集不可の要素は本体から変えられない。元のモジュールで直し、本体で「更新」する')


def details(ty, story, label, bbox):
    els = elements_of(ty)
    print('%s %d 件の詳細を %d 個ずつ取る' % (ty, len(els), t.CHUNK))
    det = t.call_chunked('GetDetailsOfElements', 'elements', els, 'detailsOfElements')
    rows = [{'elementId': e['elementId'], 'details': d} for e, d in zip(els, det)]
    if story is not None:
        rows = [r for r in rows if r['details'].get('floorIndex') == story]
        print('   階 index=%d に絞った：%d 件' % (story, len(rows)))
    if bbox and rows:
        bbs = t.call_chunked('Get3DBoundingBoxes', 'elements', [{'elementId': r['elementId']} for r in rows], 'boundingBoxes3D')
        for r, b in zip(rows, bbs):
            r['bbox'] = b.get('boundingBox3D')
    ed = {e['elementId']['guid'] for e in editable([{'elementId': r['elementId']} for r in rows])}
    for r in rows:
        r['editable'] = r['elementId']['guid'] in ed
    os.makedirs(OUT, exist_ok=True)
    name = 'elements_%s%s%s.jsonl' % (ty, '' if story is None else '_story%d' % story, '_' + label if label else '')
    with open(os.path.join(OUT, name), 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    print('→ work/取得データ/%s（%d 件、うち編集可 %d）' % (name, len(rows), sum(r['editable'] for r in rows)))


def main():
    args = sys.argv[1:]
    info = t.assert_target()
    print('対象：%s' % info.get('projectPath'))
    ty = opt(args, '--details')
    if ty:
        window_warning()
        s = opt(args, '--story')
        details(ty, None if s is None else int(s), opt(args, '--label', ''), '--bbox' in args)
    else:
        count_all(info)
    return 0


if __name__ == '__main__':
    sys.exit(main())
