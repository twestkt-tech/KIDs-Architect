"""Archicad + Tapir の模擬サーバー（スクリプトの流れを、Archicad の無い所で確かめるためだけの物）。

    python tests/mock_archicad.py <port> <プロジェクトの場所> [壁の本数]

本物との違い：命令の返事の形は Tapir の公開されている説明に合わせて書いたが、実機と照合していない。
ここで通ることは「分割・番人・照合の流れが動く」ことの確認で、Archicad で動くことの確認ではない。
- 1回の要求に 1000 要素より多く入っていると失敗を返す（分割しているかの確認）
- 同時に2つの要求が来ると失敗を返す（1本ずつ送っているかの確認）
- 奇数番の壁は編集不可（ホットリンク内の想定）
- details の "stuck" は受け付けるが変わらない（読み直しの照合の確認）
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, PATH = int(sys.argv[1]), sys.argv[2]
N = int(sys.argv[3]) if len(sys.argv) > 3 else 5000
WALLS = {'W%06d' % i: {'floorIndex': i % 40, 'layerIndex': 5, 'stuck': 0} for i in range(N)}
ATTR = {'Layer': ['STD_50_A_寸法', 'STD_手順メモ', 'Archicad レイヤー'], 'LayerCombination': ['STD_LC_平面詳細']}
STORIES = [{'index': i, 'floorId': i, 'dispOnSections': True, 'level': 3.2 * i, 'name': '%dFL' % (i + 1)} for i in range(40)]
busy = threading.Lock()


def tapir(name, p):
    for v in p.values():
        if isinstance(v, list) and len(v) > 1000 and name not in ('FilterElements',):
            return {'error': {'code': 1, 'message': 'too many elements in one request'}}
    if name == 'GetAddOnVersion':
        return {'version': 'mock'}
    if name == 'GetProjectInfo':
        return {'isUntitled': False, 'isTeamwork': False, 'projectLocation': PATH, 'projectPath': PATH,
                'projectName': os.path.basename(PATH)}
    if name == 'GetStories':
        return {'firstStory': 0, 'lastStory': len(STORIES) - 1, 'actStory': 0, 'skipNullFloor': False, 'stories': STORIES}
    if name == 'GetHotlinks':
        return {'hotlinks': [{'location': 'Modules/基準階.pln', 'children': [{'location': 'Modules/階段.pln'}]}]}
    if name == 'GetCurrentWindowType':
        return {'currentWindowType': 'FloorPlan'}
    if name == 'GetElementsByType':
        return {'elements': [{'elementId': {'guid': g}} for g in WALLS] if p.get('elementType') == 'Wall' else []}
    if name == 'FilterElements':
        return {'elements': [e for e in p['elements'] if int(e['elementId']['guid'][1:]) % 2 == 0]}
    if name == 'GetDetailsOfElements':
        return {'detailsOfElements': [{'type': 'Wall', **{k: v for k, v in WALLS[e['elementId']['guid']].items() if k != 'stuck'},
                                       'details': dict(WALLS[e['elementId']['guid']])} for e in p['elements']]}
    if name == 'Get3DBoundingBoxes':
        return {'boundingBoxes3D': [{'boundingBox3D': {'zMin': 0, 'zMax': 3.2}} for _ in p['elements']]}
    if name == 'SetDetailsOfElements':
        for c in p['elementsWithDetails']:
            for k, v in c['details'].items():
                if k != 'stuck':
                    WALLS[c['elementId']['guid']][k] = v
        return {'executionResults': [{'success': True} for _ in p['elementsWithDetails']]}
    if name == 'GetAttributesByType':
        return {'attributes': [{'attributeId': {'guid': n}, 'index': i, 'name': n}
                               for i, n in enumerate(ATTR.get(p.get('attributeType'), []))]}
    if name == 'DeleteStdLayer':                 # 試験用：型を崩す
        ATTR['Layer'].remove('STD_手順メモ')
        return {}
    if name == 'SaveProject':
        with open(PATH, 'a') as f:
            f.write('x')
        return {}
    return {'error': {'code': 404, 'message': 'unknown command ' + name}}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if not busy.acquire(blocking=False):
            res = {'succeeded': False, 'error': {'code': 2, 'message': 'concurrent request'}}
        else:
            try:
                c = body['command']
                if c == 'API.IsAlive':
                    res = {'succeeded': True, 'result': {'isAlive': True}}
                elif c == 'API.GetPublisherSetNames':
                    res = {'succeeded': True, 'result': {'publisherSetNames': ['STD_平面詳細PDF']}}
                elif c == 'API.ExecuteAddOnCommand':
                    q = body['parameters']
                    res = {'succeeded': True, 'result': {'addOnCommandResponse':
                           tapir(q['addOnCommandId']['commandName'], q.get('addOnCommandParameters') or {})}}
                else:
                    res = {'succeeded': False, 'error': {'code': 404, 'message': c}}
            finally:
                busy.release()
        out = json.dumps(res).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


ThreadingHTTPServer(('127.0.0.1', PORT), H).serve_forever()
