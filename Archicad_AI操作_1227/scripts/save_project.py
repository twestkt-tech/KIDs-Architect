"""作業コピーを保存し、ファイルの更新時刻で保存できたかを確かめる。

使い方：
    python scripts/save_project.py

- 返事の「成功」ではなく、PLN の更新時刻が進んだかで判定する（参考リポジトリの決まり）。
- 大きいファイルは保存に数分かかる。上限は config.json の timeout_save（秒）。
- 原本・配布物（作業コピー以外）は保存しない。チームワークのファイルは送受信を画面で行う（この道具では行わない）。
終了コード：0＝保存できた、3＝保存に失敗（Archicad が落ちた可能性）、5＝更新時刻で確かめられない。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tapir_http as t


def main():
    info = t.assert_writable()
    p = info.get('projectPath')
    local = os.path.exists(p)
    before = os.path.getmtime(p) if local else None
    t0 = time.time()
    try:
        t.call('SaveProject', {}, timeout=t.CFG['timeout_save'])
    except Exception as e:
        print('NG: 保存に失敗（Archicad が落ちた可能性。最後に保存した PLN を開いて残りだけやり直す）: %s' % str(e)[:200])
        return 3
    sec = time.time() - t0
    if not local:
        print('保存の命令は通った（%d 秒）。この端末からファイルが見えないので、更新時刻は未確認' % sec)
        return 5
    after = os.path.getmtime(p)
    if after <= before:
        print('NG: 命令は通ったが、更新時刻が進んでいない: %s' % p)
        return 3
    print('保存した（%d 秒、%.0f MB）: %s' % (sec, os.path.getsize(p) / 1e6, p))
    return 0


if __name__ == '__main__':
    sys.exit(main())
