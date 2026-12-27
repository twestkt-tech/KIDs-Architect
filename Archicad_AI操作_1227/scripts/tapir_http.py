"""Archicad JSON API + Tapir の最小クライアント（大型物件向け）。標準ライブラリだけで動く。

参考にした形：supertask/ai-architecture-lab の scripts/tapir_http.py（call / api の2本）。
大型物件向けに足したもの：
  1. 対象の固定   … work/target.json にポートとプロジェクトの場所を書き、送る前に毎回照合する
                     （Archicad を本体・モジュールで複数開いた時の取り違えを防ぐ）
  2. 書き込みの番人 … 作業コピー（config.json の write_markers を含む場所）以外には書き込まない
  3. 分割送信     … 要素の一覧を CHUNK 個ずつに分けて送る（数万要素を1回で送らない）
  4. 1本ずつ送る  … ファイルの鍵（work/archicad.lock）で、同時に2つの命令を送らない
  5. 送信の記録   … work/logs/api_YYYYMMDD.jsonl に命令名・件数・秒数・成否を残す

Archicad 実機では未実行（2026-12-27 時点。tests/ の模擬サーバーでのみ確認）。
"""
import contextlib
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
WORK = os.environ.get('ARCHICAD_WORK') or os.path.join(KIT, 'work')
TARGET = os.path.join(WORK, 'target.json')
LOCK = os.path.join(WORK, 'archicad.lock')

for _s in (sys.stdout, sys.stderr):          # Windows の端末で記号が出せずに止まるのを防ぐ
    with contextlib.suppress(Exception):
        _s.reconfigure(errors='replace')


def config():
    with open(os.path.join(KIT, 'config.json'), encoding='utf-8') as f:
        return json.load(f)


CFG = config()
CHUNK = int(os.environ.get('ARCHICAD_CHUNK') or CFG['chunk_size'])
HOST = os.environ.get('ARCHICAD_HOST') or '127.0.0.1'


class ArchicadError(RuntimeError):
    pass


def target():
    """固定した対象（無ければ None）。"""
    if os.path.exists(TARGET):
        with open(TARGET, encoding='utf-8') as f:
            return json.load(f)
    return None


def default_port():
    if os.environ.get('ARCHICAD_PORT'):
        return int(os.environ['ARCHICAD_PORT'])
    t = target()
    return int(t['port']) if t else 19723


@contextlib.contextmanager
def _exclusive(wait):
    """同時に1本だけ送る。古い鍵（前の実行が落ちた跡）は wait 秒で捨てる。"""
    os.makedirs(WORK, exist_ok=True)
    start = time.time()
    while True:
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - os.path.getmtime(LOCK) > wait:
                    os.remove(LOCK)
                    continue
            if time.time() - start > wait:
                raise ArchicadError('ほかの実行が Archicad に命令を送っている（work/archicad.lock）。終わってから流す')
            time.sleep(0.2)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.remove(LOCK)


def _log(cmd, n, sec, ok, note=''):
    d = os.path.join(WORK, 'logs')
    os.makedirs(d, exist_ok=True)
    rec = {'time': time.strftime('%Y-%m-%d %H:%M:%S'), 'cmd': cmd, 'n': n, 'sec': round(sec, 2), 'ok': ok}
    if note:
        rec['note'] = note[:300]
    with open(os.path.join(d, 'api_%s.jsonl' % time.strftime('%Y%m%d')), 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def _count(params):
    if isinstance(params, dict):
        for v in params.values():
            if isinstance(v, list):
                return len(v)
    return 0


def _post(body, port, timeout, name, n):
    port = port or default_port()
    req = urllib.request.Request('http://%s:%d' % (HOST, port), json.dumps(body).encode('utf-8'),
                                 {'Content-Type': 'application/json'})
    t0 = time.time()
    try:
        with _exclusive(timeout + 60):
            with urllib.request.urlopen(req, timeout=timeout) as r:
                res = json.load(r)
    except Exception as e:
        _log(name, n, time.time() - t0, False, repr(e))
        raise
    _log(name, n, time.time() - t0, bool(res.get('succeeded')))
    return res


def api(cmd, params=None, port=None, timeout=None):
    """Archicad 本体の命令（'API.GetProductInfo' など）。返事をそのまま返す。"""
    body = {'command': cmd}
    if params is not None:
        body['parameters'] = params
    return _post(body, port, timeout or CFG['timeout_read'], cmd, _count(params))


def call(cmd, params=None, port=None, timeout=None):
    """Tapir の命令。失敗は ArchicadError。"""
    body = {'command': 'API.ExecuteAddOnCommand',
            'parameters': {'addOnCommandId': {'commandNamespace': 'TapirCommand', 'commandName': cmd},
                           'addOnCommandParameters': params or {}}}
    r = _post(body, port, timeout or CFG['timeout_read'], cmd, _count(params))
    if not r.get('succeeded'):
        raise ArchicadError('%s: %s' % (cmd, json.dumps(r.get('error', r), ensure_ascii=False)[:500]))
    res = r['result'].get('addOnCommandResponse', {})
    if isinstance(res, dict) and res.get('error'):
        raise ArchicadError('%s: %s' % (cmd, json.dumps(res['error'], ensure_ascii=False)[:500]))
    return res


def chunks(seq, n=None):
    n = n or CHUNK
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def call_chunked(cmd, in_key, items, out_key, extra=None, size=None, port=None, timeout=None, progress=True):
    """items を size 個ずつ in_key に入れて送り、返事の out_key の並びをつないで返す。

    例：call_chunked('GetDetailsOfElements', 'elements', els, 'detailsOfElements')
    """
    out, total, pause = [], len(items), CFG.get('pause_between_chunks', 0)
    for i, part in enumerate(chunks(items, size)):
        p = dict(extra or {})
        p[in_key] = part
        r = call(cmd, p, port=port, timeout=timeout)
        got = r.get(out_key, [])
        if len(got) != len(part):
            raise ArchicadError('%s: 送った %d 件に対して返事が %d 件。止める' % (cmd, len(part), len(got)))
        out.extend(got)
        if progress and total > len(part):
            print('   %s %d / %d' % (cmd, min((i + 1) * (size or CHUNK), total), total), flush=True)
        if pause:
            time.sleep(pause)
    return out


def norm(path):
    return os.path.normcase(os.path.normpath(str(path or '').replace('\\', '/')))


def project_info(port=None):
    return call('GetProjectInfo', {}, port=port, timeout=30)


def assert_target(port=None):
    """今つながっている Archicad が、固定した対象と同じプロジェクトかを確かめる。違えば止まる。"""
    t = target()
    if not t:
        raise SystemExit('NG: 対象が固定されていない。先に python scripts/check_connection.py --pin <番号> を流す')
    port = port or default_port()          # 実際に命令を送るポートで確かめる（環境変数で変えた時も含む）
    info = project_info(port)
    if norm(info.get('projectPath')) != norm(t['projectPath']):
        raise SystemExit('NG: ポート %s のプロジェクトが固定した対象と違う。\n   固定: %s\n   現在: %s\n'
                         '   （描画待ちで場所が空で返ることがある。数秒おいて流し直し、同じなら対象を固定し直す）'
                         % (port, t['projectPath'], info.get('projectPath')))
    return info


def is_work_copy(path):
    p = str(path or '').replace('\\', '/')
    return any(m in p for m in CFG['write_markers'])


def assert_writable(port=None):
    """書き込み前に必ず呼ぶ。作業コピー以外（原本・配布用の参考モデル・TPL）には書き込まない。"""
    info = assert_target(port)
    if info.get('isUntitled'):
        raise SystemExit('NG: 無題のプロジェクト。画面で作業フォルダに名前を付けて保存してから流す')
    if not is_work_copy(info.get('projectPath')):
        raise SystemExit('NG: 作業コピーではないので書き込まない: %s\n   原本は読むだけ。複製を %s のどれかを含む場所に置いて開き直す'
                         % (info.get('projectPath'), ' / '.join(CFG['write_markers'])))
    return info
