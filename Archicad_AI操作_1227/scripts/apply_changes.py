"""変更の計画ファイルを、安全に Archicad へ反映する。既定は表示だけ（--apply を付けた時だけ書き込む）。

使い方：
    python scripts/apply_changes.py work/計画/T01_壁レイヤー.json            # 何が変わるかを表示するだけ
    python scripts/apply_changes.py work/計画/T01_壁レイヤー.json --apply    # 反映 → 読み直して照合

計画ファイルの形（Codex の指示書か、Claude Code が棚卸しのデータから作る）：
    {"id": "T01", "説明": "基準階モジュール 3階の間仕切りを STD_50_A_… へ",
     "kind": "details",                       # details（要素の設定）か properties（プロパティ値）
     "changes": [{"elementId": {"guid": "…"}, "details": {"layerIndex": 12}}, …]}
    properties の時は changes の各行が {"elementId":…, "propertyId": {"guid": "…"}, "propertyValue": {"value": …}}

守ること（スクリプトが行う）：
- 作業コピー以外には書き込まない。固定した対象と違えば止まる。
- 編集できない要素（ホットリンク内・ロック）は送らず、一覧にして報告する（元のモジュールで直す）。
- 反映の前に、対象要素の今の値を work/控え/<id>_前.jsonl に取る（保存をまたぐ復元の元）。同じ id の控えがあれば止まる。
- chunk_size 個ずつ送り、1件でも失敗の返事があれば、そこで止まる。
- 反映の後に読み直し、計画の値になっていない要素を出す（「受け付けて何も変わらない」項目があるため）。
- 保存はしない。確かめてから python scripts/save_project.py。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tapir_http as t

BACKUP = os.path.join(t.WORK, '控え')


def same(want, got):
    if isinstance(want, dict):
        return isinstance(got, dict) and all(same(v, got.get(k)) for k, v in want.items())
    if isinstance(want, float) or isinstance(got, float):
        try:
            return abs(float(want) - float(got)) < 1e-6
        except (TypeError, ValueError):
            return False
    return want == got


def read_now(kind, changes):
    ids = [{'elementId': c['elementId']} for c in changes]
    if kind == 'details':
        return t.call_chunked('GetDetailsOfElements', 'elements', ids, 'detailsOfElements', progress=False)
    out = []                                     # properties：同じプロパティごとにまとめて読む
    for c in changes:
        r = t.call('GetPropertyValuesOfElements', {'elements': [{'elementId': c['elementId']}],
                                                   'properties': [{'propertyId': c['propertyId']}]})
        out.append(r['propertyValuesForElements'][0]['propertyValues'][0])
    return out


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    with open(args[0], encoding='utf-8') as f:
        plan = json.load(f)
    kind, changes, pid = plan.get('kind', 'details'), plan['changes'], plan['id']
    if kind not in ('details', 'properties'):
        print('NG: kind は details か properties')
        return 2
    apply = '--apply' in args
    info = t.assert_writable() if apply else t.assert_target()
    print('対象：%s\n計画 %s：%s（%d 件、%s）' % (info.get('projectPath'), pid, plan.get('説明', ''), len(changes), kind))

    ids = [{'elementId': c['elementId']} for c in changes]
    ok = set()
    for part in t.chunks(ids, t.CHUNK * 10):
        ok |= {e['elementId']['guid'] for e in
               t.call('FilterElements', {'elements': part, 'filters': ['IsEditable']}).get('elements', [])}
    todo = [c for c in changes if c['elementId']['guid'] in ok]
    skip = [c for c in changes if c['elementId']['guid'] not in ok]
    print('   編集できる：%d　編集できない（送らない）：%d' % (len(todo), len(skip)))
    for c in skip[:20]:
        print('     編集不可 %s' % c['elementId']['guid'])
    if len(skip) > 20:
        print('     … ほか %d 件' % (len(skip) - 20))
    if skip:
        print('   編集不可はホットリンク内の可能性が高い。元のモジュールを開いて同じ計画を流し、本体で「更新」する')
    if not apply:
        print('表示だけ。反映するには --apply を付ける')
        return 0
    if not todo:
        print('反映する要素が無い')
        return 0

    os.makedirs(BACKUP, exist_ok=True)
    bpath = os.path.join(BACKUP, '%s_前.jsonl' % pid)
    if os.path.exists(bpath):
        print('NG: 控え %s が既にある。同じ計画を2回流さない（やり直す時は計画の id を変える）' % bpath)
        return 2
    before = read_now(kind, todo)
    with open(bpath, 'w', encoding='utf-8') as f:
        for c, b in zip(todo, before):
            f.write(json.dumps({'elementId': c['elementId'], 'before': b}, ensure_ascii=False) + '\n')
    print('   変更前の値を控えた → work/控え/%s_前.jsonl' % pid)

    cmd, key = (('SetDetailsOfElements', 'elementsWithDetails') if kind == 'details'
                else ('SetPropertyValuesOfElements', 'elementPropertyValues'))
    done = 0
    for part in t.chunks(todo):
        res = t.call(cmd, {key: part}, timeout=t.CFG['timeout_write']).get('executionResults', [])
        bad = [r for r in res if not r.get('success', True)]
        done += len(part)
        print('   反映 %d / %d' % (done, len(todo)), flush=True)
        if bad:
            print('NG: 失敗の返事 %d 件。ここで止める（%d 件目まで送った）: %s' % (len(bad), done, json.dumps(bad[0], ensure_ascii=False)[:200]))
            return 1

    after = read_now(kind, todo)
    wrong = []
    for c, a in zip(todo, after):
        want = c['details'] if kind == 'details' else c['propertyValue']
        got = a.get('details', a) if kind == 'details' else a.get('propertyValue', a)
        if not same(want, got):
            wrong.append(c['elementId']['guid'])
    if wrong:
        print('NG: 返事は成功だが、読み直すと計画の値になっていない %d 件（例 %s）。合格にしない' % (len(wrong), wrong[:5]))
        return 1
    print('反映して読み直した：%d 件すべて計画の値。保存はまだ（確かめてから save_project.py）' % len(todo))
    return 0


if __name__ == '__main__':
    sys.exit(main())
