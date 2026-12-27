# 目的：指示を1本ずつ、新しい AI エージェントの実行（＝新しい会話）に渡し、1本ごとに Archicad を保存する。
#       Archicad に命令するエージェントは同時に1つだけ。このスクリプトを2本同時に流さない。
#
# 使い方（キットのフォルダで。<KIT>\work\prompts\ に指示ファイルを置いてから）：
#   $env:STEPS='10_基準階_試作 30_点検'; $env:AGENT_CMD='claude -p'; powershell -ExecutionPolicy Bypass -File scripts\run_steps.ps1
#
# 変数（環境変数。同名のパラメータ -STEPS などでも指定できる）：
#   AGENT_CMD  必須。最後の引数に指示文を1つ受け取る非対話コマンド（claude -p、codex exec など）。
#   STEPS      必須。流す指示名を空白区切りで（work\prompts\<名前>.md の .md を除いた名前）。
#   WORK       作業フォルダ（既定 <KIT>\work）。エージェントはここで起動する。
#   MAX_SEC    1本の上限秒（既定 2700）。超えたらエージェントを止め、保存へ進む。
#   PY         Python（既定 python）。
#
# 終了コード：0＝最後まで流した、2＝指定が足りない、3＝保存に失敗、4＝対象の確認に失敗。
# 権限の確認を飛ばす設定は付けない前提（付けるかは本人が決める）。
# Archicad 実機では未実行（2026-12-27 時点）。
param(
    [string]$AGENT_CMD = $env:AGENT_CMD,
    [string]$STEPS = $env:STEPS,
    [string]$WORK = $env:WORK,
    [string]$MAX_SEC = $env:MAX_SEC,
    [string]$PY = $env:PY
)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'

$Here = $PSScriptRoot
$Kit = Split-Path -Parent $Here
if (-not $WORK) { $WORK = Join-Path $Kit 'work' }
if (-not $MAX_SEC) { $MAX_SEC = '2700' }
if (-not $PY) { $PY = 'python' }

function Stop-Usage($msg) {
    Write-Host $msg
    Write-Host "使い方：`$env:STEPS='10_基準階_試作 30_点検'; `$env:AGENT_CMD='claude -p'; powershell -ExecutionPolicy Bypass -File scripts\run_steps.ps1"
    exit 2
}

# KIT で Python の道具を実行して、終了コードを返す（出力はそのまま画面へ）
function Invoke-KitPy([string[]]$PyArgs) {
    Push-Location -LiteralPath $Kit
    try {
        $global:LASTEXITCODE = -1
        & $PY @PyArgs | Out-Host
        return $global:LASTEXITCODE
    } catch {
        Write-Host "Python を実行できない: $_"
        return -1
    } finally {
        Pop-Location
    }
}

if (-not $AGENT_CMD -or -not $AGENT_CMD.Trim()) { Stop-Usage 'AGENT_CMD が指定されていない' }
$StepList = @("$STEPS" -split '\s+' | Where-Object { $_ })
if ($StepList.Count -eq 0) { Stop-Usage 'STEPS が指定されていない' }
if (-not (Test-Path -LiteralPath (Join-Path $WORK 'prompts') -PathType Container)) { Stop-Usage "$WORK\prompts が無い" }
$WORK = (Resolve-Path -LiteralPath $WORK).ProviderPath
$Log = Join-Path $WORK 'logs'
$null = New-Item -ItemType Directory -Force -Path $Log
$MaxMs = [int]$MAX_SEC * 1000

# AGENT_CMD をコマンド名と引数に分ける（空白を含むパスは " で囲む）
if ($AGENT_CMD.Trim() -notmatch '^(?:"([^"]+)"|(\S+))\s*(.*)$') { Stop-Usage 'AGENT_CMD を読めない' }
$AgentName = "$($Matches[1])$($Matches[2])"
$AgentArgs = $Matches[3]
# npm で入れた claude などは .cmd なので、実体を探す
$Found = @(Get-Command -Name $AgentName -CommandType Application -ErrorAction SilentlyContinue)
if ($Found.Count -eq 0) { Stop-Usage "AGENT_CMD のコマンドが見つからない: $AgentName" }
$AgentPath = $Found[0].Source

foreach ($s in $StepList) {
    $prompt = Join-Path (Join-Path $WORK 'prompts') "$s.md"
    if (-not (Test-Path -LiteralPath $prompt -PathType Leaf)) { Write-Host "== ${s}：$prompt が無い。飛ばす"; continue }
    if ((Invoke-KitPy @('scripts/check_connection.py', '--check')) -ne 0) {
        Write-Host "対象が違う。止める（$s は流していない）"
        exit 4
    }
    Write-Host "== $s $(Get-Date -Format HH:mm:ss)"

    $argLine = ("$AgentArgs " + '"' + "prompts/$s.md を読んで、指示どおりに作業してください。" + '"').Trim()
    $file = $AgentPath
    if ($AgentPath -match '\.(cmd|bat)$') {
        $file = $env:ComSpec
        $argLine = '/d /s /c ""' + $AgentPath + '" ' + $argLine + '"'
    }
    $out = Join-Path $Log "$s.txt"
    $err = Join-Path $Log "$s.err.tmp"
    $rc = '起動失敗'
    try {
        $p = Start-Process -FilePath $file -ArgumentList $argLine -WorkingDirectory $WORK -NoNewWindow -PassThru `
            -RedirectStandardOutput $out -RedirectStandardError $err -ErrorAction Stop
        $null = $p.Handle   # 先に取っておかないと ExitCode が空になる
        if ($p.WaitForExit($MaxMs)) {
            $p.WaitForExit()
            $rc = $p.ExitCode
        } else {
            Write-Host "上限 $MAX_SEC 秒を超えた。止める"
            # Windows では子プロセスごと止める
            if ($env:OS -eq 'Windows_NT') { & taskkill.exe /T /F /PID $p.Id | Out-Null }
            else { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
            $null = $p.WaitForExit(10000)
            $rc = '時間切れ'
        }
    } catch {
        Write-Host "エージェントを起動できない: $_"
    }
    # 標準エラーを同じ記録の後ろに足す
    if (Test-Path -LiteralPath $err) {
        try {
            $bytes = [System.IO.File]::ReadAllBytes($err)
            $fs = [System.IO.File]::Open($out, [System.IO.FileMode]::Append)
            try { $fs.Write($bytes, 0, $bytes.Length) } finally { $fs.Close() }
            Remove-Item -LiteralPath $err -Force
        } catch {
            Write-Host "標準エラーの記録は $err に残した: $_"
        }
    }
    Write-Host "rc=$rc $(Get-Date -Format HH:mm:ss)（記録：$out）"

    $saveRc = Invoke-KitPy @('scripts/save_project.py')
    if ($saveRc -ne 0 -and $saveRc -ne 5) {
        Write-Host '保存に失敗（Archicad が落ちた可能性）。止める。再開は、最後に保存した PLN を開いて、残りだけ STEPS で流す'
        exit 3
    }
}
Write-Host "== 終わり $(Get-Date -Format HH:mm:ss)"
exit 0
