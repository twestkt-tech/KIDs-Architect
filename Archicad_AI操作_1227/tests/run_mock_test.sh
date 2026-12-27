#!/usr/bin/env bash
# 模擬サーバーでスクリプトの流れを通す（Archicad は要らない）。キットのフォルダで：bash tests/run_mock_test.sh
# 確かめること：原本には書かない／対象の取り違えで止まる／3万要素を分割して読む／編集不可を送らない／
#               「受け付けて変わらない」を読み直しで見つける／同じ計画を2回流さない／STD 名が消えたら型崩れと出す
set -u
KIT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$KIT"
T="$(mktemp -d)"; export ARCHICAD_WORK="$T/work"; PY="${PY:-python3}"
mkdir -p "$T/原本" "$T/01_作業PLN"; : > "$T/原本/本体.pln"; : > "$T/01_作業PLN/本体_試作01.pln"
$PY tests/mock_archicad.py 19723 "$T/原本/本体.pln" 100 & A=$!
$PY tests/mock_archicad.py 19724 "$T/01_作業PLN/本体_試作01.pln" 30000 & B=$!
trap 'kill $A $B 2>/dev/null; rm -rf "$T"' EXIT
sleep 1; fail=0
t() { local want=$1 name=$2; shift 2; "$@" > "$T/out.txt" 2>&1; local rc=$?
      if [ $rc -eq "$want" ]; then echo "OK   $name"; else echo "FAIL $name (rc=$rc, 期待 $want)"; cat "$T/out.txt"; fail=1; fi; }

t 0 "一覧（2つ見つかる）"            $PY scripts/check_connection.py
grep -q "開いている Archicad：2" "$T/out.txt" || { echo "FAIL 2つ見つからない"; fail=1; }
t 0 "原本を固定"                     $PY scripts/check_connection.py --pin 19723
cat > "$T/plan0.json" <<EOF
{"id":"T00","kind":"details","changes":[{"elementId":{"guid":"W000002"},"details":{"layerIndex":9}}]}
EOF
t 1 "原本には書き込まない"           $PY scripts/apply_changes.py "$T/plan0.json" --apply
t 1 "原本は保存しない"               $PY scripts/save_project.py
t 0 "作業コピーを固定"               $PY scripts/check_connection.py --pin 19724
t 1 "ポート取り違えで止まる"         env ARCHICAD_PORT=19723 $PY scripts/inventory.py
t 0 "型の控え（前）"                 $PY scripts/guard_std.py snapshot 前
t 0 "棚卸し 3万要素"                 $PY scripts/inventory.py
grep -q "合計 30000 件（編集可 15000" "$T/out.txt" || { echo "FAIL 棚卸しの数"; cat "$T/out.txt"; fail=1; }
t 0 "詳細を分割して取る（階3）"      $PY scripts/inventory.py --details Wall --story 3 --bbox --label T01前
[ "$(wc -l < "$T/work/取得データ/elements_Wall_story3_T01前.jsonl")" = 750 ] || { echo "FAIL 階3の件数"; fail=1; }
$PY - "$T" <<'EOF'
import json, sys
T = sys.argv[1]
ch = [{"elementId": {"guid": "W%06d" % i}, "details": {"layerIndex": 12}} for i in range(3, 2003, 2)]   # 奇数＝編集不可
ch += [{"elementId": {"guid": "W%06d" % i}, "details": {"layerIndex": 12}} for i in range(4, 1404, 2)]
json.dump({"id": "T01", "説明": "壁のレイヤー", "kind": "details", "changes": ch}, open(T + "/plan1.json", "w"))
json.dump({"id": "T02", "kind": "details", "changes": [{"elementId": {"guid": "W000010"}, "details": {"stuck": 1}}]}, open(T + "/plan2.json", "w"))
EOF
t 0 "計画の表示だけ"                 $PY scripts/apply_changes.py "$T/plan1.json"
t 0 "反映（編集不可1000は送らない）" $PY scripts/apply_changes.py "$T/plan1.json" --apply
grep -q "編集できる：700　編集できない（送らない）：1000" "$T/out.txt" || { echo "FAIL 編集可否の数"; cat "$T/out.txt"; fail=1; }
t 2 "同じ計画を2回流さない"          $PY scripts/apply_changes.py "$T/plan1.json" --apply
t 1 "受け付けて変わらない値を見つける" $PY scripts/apply_changes.py "$T/plan2.json" --apply
t 0 "保存（更新時刻で確かめる）"     $PY scripts/save_project.py
t 0 "型の控え（後）"                 $PY scripts/guard_std.py snapshot 後
t 0 "型は保たれている"               $PY scripts/guard_std.py compare 前 後
$PY -c "import sys; sys.path.insert(0,'scripts'); import tapir_http as t; t.call('DeleteStdLayer')" >/dev/null 2>&1
t 0 "型の控え（崩した後）"           $PY scripts/guard_std.py snapshot 崩
t 1 "STD 名が消えたら型崩れと出す"   $PY scripts/guard_std.py compare 前 崩
( $PY scripts/inventory.py --details Wall > "$T/p1.txt" 2>&1 & $PY scripts/inventory.py --details Wall --label b > "$T/p2.txt" 2>&1; wait )
if grep -q "concurrent" "$T/p1.txt" "$T/p2.txt"; then echo "FAIL 同時に送った"; fail=1; else echo "OK   2本同時に流しても、命令は1本ずつ届く"; fi
grep -c . "$T/work/logs/"api_*.jsonl | sed 's/^/     送信の記録の行数：/'
[ $fail -eq 0 ] && echo "すべて通った（模擬サーバーでの確認。Archicad 実機では未検証）" || echo "失敗あり"
exit $fail
