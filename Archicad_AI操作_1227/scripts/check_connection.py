"""開いている Archicad を全部見つけ、対象を1つに固定する。モデルは変えない。

使い方：
    python scripts/check_connection.py            # 開いている Archicad の一覧（ポート・プロジェクト・書き込み可否）
    python scripts/check_connection.py --pin 19724  # このポートのプロジェクトを対象に固定（work/target.json）
    python scripts/check_connection.py --check    # 固定した対象が今もそのポートにあるか
    python scripts/check_connection.py --probe    # 読むだけの命令が、この版の Tapir で通るかを表にする

大型物件では本体・基準階モジュール・階段モジュールを別々の Archicad で開くことが多い。
ポートは起動順に 19723, 19724 … と振られるので、番号ではなくプロジェクトの場所で対象を確かめる。
終了コード：0＝OK、1＝見つからない、2＝Tapir が無い、4＝固定した対象と違う。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tapir_http as t


def alive(port):
    try:
        r = t.api('API.IsAlive', port=port, timeout=3)
        return bool(r.get('succeeded') and r.get('result', {}).get('isAlive'))
    except Exception:
        return False


def describe(port):
    d = {'port': port}
    try:
        info = t.project_info(port)
    except Exception as e:
        d['error'] = 'Tapir の命令が通らない: %s' % str(e)[:120]
        return d
    d.update(projectName=info.get('projectName'), projectPath=info.get('projectPath'),
             isUntitled=info.get('isUntitled'), isTeamwork=info.get('isTeamwork'))
    d['writable'] = (not info.get('isUntitled')) and t.is_work_copy(info.get('projectPath'))
    return d


def scan():
    lo, hi = t.CFG['port_range']
    return [describe(p) for p in range(lo, hi + 1) if alive(p)]


def show(found):
    for d in found:
        if 'error' in d:
            print('  port %s  %s' % (d['port'], d['error']))
            continue
        kind = '書き込み可（作業コピー）' if d['writable'] else '読むだけ（原本・配布物の扱い）'
        tw = '  チームワーク' if d.get('isTeamwork') else ''
        print('  port %s  %s  [%s]%s\n          %s' % (d['port'], d['projectName'], kind, tw, d['projectPath']))


def main():
    args = sys.argv[1:]
    if '--check' in args:
        info = t.assert_target()
        print('OK: 固定した対象のまま: %s' % info.get('projectPath'))
        return 0
    if '--probe' in args:
        t.assert_target()
        print('読むだけの命令の確認（通らない物は references/01_操作のコツ.md の「命令が無い時」）')
        for c in t.CFG['probe_readonly_commands']:
            try:
                t.call(c, {}, timeout=60)
                print('  OK  %s' % c)
            except Exception as e:
                print('  NG  %s  %s' % (c, str(e)[:100]))
        return 0
    found = scan()
    if not found:
        print('NG: Archicad が見つからない。Archicad を起動し、プロジェクトを開いてから流し直す')
        return 1
    print('開いている Archicad：%d' % len(found))
    show(found)
    if all('error' in d for d in found):
        print('NG: Tapir アドオンが入っていない（入れて Archicad を再起動する）')
        return 2
    if '--pin' in args:
        port = int(args[args.index('--pin') + 1])
        d = next((x for x in found if x['port'] == port and 'error' not in x), None)
        if not d:
            print('NG: ポート %d に使える Archicad が無い' % port)
            return 1
        if not d['projectPath']:
            print('NG: プロジェクトの場所が空で返った（描画待ちか無題）。数秒おいて流し直す')
            return 4
        os.makedirs(t.WORK, exist_ok=True)
        with open(t.TARGET, 'w', encoding='utf-8') as f:
            json.dump({'port': port, 'projectPath': d['projectPath'], 'projectName': d['projectName'],
                       'writable': d['writable']}, f, ensure_ascii=False, indent=1)
        print('固定した → work/target.json（書き込み：%s）' % ('可' if d['writable'] else '不可。読むだけ'))
        return 0
    tg = t.target()
    if tg:
        same = any(x.get('port') == tg['port'] and t.norm(x.get('projectPath')) == t.norm(tg['projectPath']) for x in found)
        print('固定した対象：port %s  %s  → %s' % (tg['port'], tg['projectPath'], '今も同じ' if same else '違う。--pin し直す'))
        return 0 if same else 4
    print('対象はまだ固定されていない。--pin <ポート> で固定する')
    return 0


if __name__ == '__main__':
    sys.exit(main())
