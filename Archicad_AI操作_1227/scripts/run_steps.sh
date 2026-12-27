#!/usr/bin/env bash
# 目的：指示を1本ずつ、新しい AI エージェントの実行（＝新しい会話）に渡し、1本ごとに Archicad を保存する。
#       Archicad に命令するエージェントは同時に1つだけ。このスクリプトを2本同時に流さない。
#
# 使い方（キットのフォルダで。<KIT>/work/prompts/ に指示ファイルを置いてから）：
#   STEPS='10_基準階_試作 30_点検' AGENT_CMD='claude -p' bash scripts/run_steps.sh
#   STEPS='30_点検' AGENT_CMD='codex exec' bash scripts/run_steps.sh
#
# 変数（環境変数）：
#   AGENT_CMD  必須。最後の引数に指示文を1つ受け取る非対話コマンド。
#   STEPS      必須。流す指示名を空白区切りで（work/prompts/<名前>.md の .md を除いた名前）。
#   WORK       作業フォルダ（既定 <KIT>/work）。エージェントはここで起動する。
#   MAX_SEC    1本の上限秒（既定 2700）。timeout コマンドが無ければ上限なし。
#   PY         Python（既定 python）。
#
# 終了コード：0＝最後まで流した、2＝指定が足りない、3＝保存に失敗、4＝対象の確認に失敗。
# 権限の確認を飛ばす設定は付けない前提（付けるかは本人が決める）。
# Archicad 実機では未実行（2026-12-27 時点）。
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
KIT="$(dirname "$HERE")"
WORK="${WORK:-$KIT/work}"
MAX_SEC="${MAX_SEC:-2700}"
PY="${PY:-python}"

usage() {
  echo "$1"
  echo "使い方：STEPS='10_基準階_試作 30_点検' AGENT_CMD='claude -p' bash scripts/run_steps.sh"
  exit 2
}
[ -n "${AGENT_CMD:-}" ] || usage "AGENT_CMD が指定されていない"
read -r -d '' -a STEP_LIST <<< "${STEPS:-}"
[ "${#STEP_LIST[@]}" -gt 0 ] || usage "STEPS が指定されていない"
[ -d "$WORK/prompts" ] || usage "$WORK/prompts が無い"
WORK="$(cd "$WORK" && pwd)"
LOG="$WORK/logs"
mkdir -p "$LOG"
TO=(); command -v timeout >/dev/null 2>&1 && TO=(timeout "$MAX_SEC")

for s in "${STEP_LIST[@]}"; do
  [ -f "$WORK/prompts/$s.md" ] || { echo "== $s：$WORK/prompts/$s.md が無い。飛ばす"; continue; }
  ( cd "$KIT" && "$PY" scripts/check_connection.py --check ) || { echo "対象が違う。止める（$s は流していない）"; exit 4; }
  echo "== $s $(date +%T)"
  # AGENT_CMD は空白で区切って使う
  ( cd "$WORK" && ${TO[@]+"${TO[@]}"} $AGENT_CMD "prompts/$s.md を読んで、指示どおりに作業してください。" < /dev/null ) > "$LOG/$s.txt" 2>&1
  rc=$?
  echo "rc=$rc $(date +%T)（記録：$LOG/$s.txt）"
  ( cd "$KIT" && "$PY" scripts/save_project.py )
  src=$?
  if [ "$src" -ne 0 ] && [ "$src" -ne 5 ]; then
    echo "保存に失敗（Archicad が落ちた可能性）。止める。再開は、最後に保存した PLN を開いて、残りだけ STEPS で流す"
    exit 3
  fi
done
echo "== 終わり $(date +%T)"
