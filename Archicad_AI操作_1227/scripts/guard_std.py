"""STD テンプレートの型の番人（読むだけ）。作業の前後で、属性の名前・階・発行セットを控えて比べる。

使い方：
    python scripts/guard_std.py snapshot 作業前          # work/型の控え/std_作業前.json
    python scripts/guard_std.py snapshot 作業後
    python scripts/guard_std.py compare 作業前 作業後    # 消えた・増えた名前を出す

判定：
- STD- / STD_ で始まる名前が1つでも消えた、階の構成が変わった、発行セットが消えた → 「型が崩れた」（終了コード 1）
- 増えただけ → 一覧を出す（新設は指示書に提案名がある物だけのはず。無い物は消す前に相談）
名前の変更は「消えた＋増えた」として出る。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tapir_http as t

OUT = os.path.join(t.WORK, '型の控え')


def path(label):
    return os.path.join(OUT, 'std_%s.json' % label)


def snapshot(label):
    info = t.assert_target()
    snap = {'time': time.strftime('%Y-%m-%d %H:%M:%S'), 'projectPath': info.get('projectPath'),
            'attributes': {}, 'unread': []}
    for ty in t.CFG['attribute_types']:
        try:
            at = t.call('GetAttributesByType', {'attributeType': ty}).get('attributes', [])
            snap['attributes'][ty] = sorted(a.get('name', '') for a in at)
            print('   %-17s %5d' % (ty, len(at)))
        except Exception as e:
            snap['unread'].append(ty)
            print('   %-17s 読めない（未確認として残す）: %s' % (ty, str(e)[:60]))
    st = t.call('GetStories', {}).get('stories', [])
    snap['stories'] = [{'index': s.get('index'), 'name': s.get('name'), 'level': round(s.get('level', 0), 4)} for s in st]
    try:
        r = t.api('API.GetPublisherSetNames')
        snap['publisherSets'] = sorted(r.get('result', {}).get('publisherSetNames', []))
    except Exception:
        snap['publisherSets'] = None
        snap['unread'].append('PublisherSets')
    os.makedirs(OUT, exist_ok=True)
    with open(path(label), 'w', encoding='utf-8') as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    std = sum(1 for names in snap['attributes'].values() for n in names if n.startswith(tuple(t.CFG['std_prefixes'])))
    print('控えた → work/型の控え/std_%s.json（STD 名 %d、階 %d、発行セット %s）'
          % (label, std, len(st), '読めない' if snap['publisherSets'] is None else len(snap['publisherSets'])))
    return 0


def compare(a, b):
    with open(path(a), encoding='utf-8') as f:
        A = json.load(f)
    with open(path(b), encoding='utf-8') as f:
        B = json.load(f)
    pre = tuple(t.CFG['std_prefixes'])
    broken = False
    if t.norm(A['projectPath']) != t.norm(B['projectPath']):
        print('注意: 2つの控えは別のファイル（%s / %s）' % (A['projectPath'], B['projectPath']))
    for ty in sorted(set(A['attributes']) | set(B['attributes'])):
        if ty not in A['attributes'] or ty not in B['attributes']:
            print('[%s] 片方で読めていない → 未確認' % ty)
            continue
        gone = sorted(set(A['attributes'][ty]) - set(B['attributes'][ty]))
        new = sorted(set(B['attributes'][ty]) - set(A['attributes'][ty]))
        std_gone = [n for n in gone if n.startswith(pre)]
        if std_gone:
            broken = True
            print('[%s] STD 名が消えた（型が崩れた）: %s' % (ty, std_gone))
        if [n for n in gone if not n.startswith(pre)]:
            print('[%s] 消えた（STD 以外。標準の属性は残す決まり）: %s' % (ty, [n for n in gone if not n.startswith(pre)]))
        if new:
            print('[%s] 増えた（指示書の提案名か確かめる）: %s' % (ty, new))
    if A['stories'] != B['stories']:
        broken = True
        print('階の構成が変わった（型が崩れた）\n   前: %s\n   後: %s' % (A['stories'], B['stories']))
    if A.get('publisherSets') is None or B.get('publisherSets') is None:
        print('発行セットは読めていない → 未確認（画面で確かめる）')
    else:
        gone = sorted(set(A['publisherSets']) - set(B['publisherSets']))
        if gone:
            broken = True
            print('発行セットが消えた（型が崩れた）: %s' % gone)
    print('判定：%s' % ('型が崩れた。保存せず、控えの PLN に戻すかを相談する' if broken else '属性名・階・発行セットは保たれている（読めた範囲）'))
    return 1 if broken else 0


def main():
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == 'snapshot':
        return snapshot(a[1])
    if len(a) == 3 and a[0] == 'compare':
        return compare(a[1], a[2])
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
