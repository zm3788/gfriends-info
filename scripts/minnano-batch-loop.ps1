# 本地批量补 minnano 档案: 每 100 个名字一批, 批完校验、提交、推送。
# 由 agent 以独立进程启动, 用户说停之前一直循环。
# 单批出坏数据时只回滚这一批并继续, 不退出 —— 之前一条 height=100 就把整个循环停了。
$ErrorActionPreference = "Continue"
$repo = "D:\Projects\gfriends-info"
$py = Join-Path $repo ".venv\Scripts\python.exe"
$log = "C:\Users\Administrator\AppData\Local\Temp\minnano-batch-loop.log"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
Set-Location $repo

function Log($text) {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $text
    Add-Content -LiteralPath $log -Value $line -Encoding utf8
}

$batch = 0
$processed = 0
$rejected = 0
$doneFlag = "C:\Users\Administrator\AppData\Local\Temp\minnano-loop-done.flag"
if (Test-Path -LiteralPath $doneFlag) { Remove-Item -LiteralPath $doneFlag -Force }
Log "=== 开始批量补档案 (每批 100 个假名名) ==="

while ($true) {
    $batch++
    Log "--- 第 $batch 批开始 ---"
    $raw = & $py -m scraper.cli l2 --sites minnano --kana-only --limit 100 --quiet 2>&1 | Out-String
    $raw = $raw.Trim()
    $result = $null
    try { $result = $raw | ConvertFrom-Json } catch { Log "解析结果失败: $($raw.Substring(0,[Math]::Min(300,$raw.Length)))"; Start-Sleep -Seconds 30; continue }

    $names = [int]$result.names
    $detail = $result.sites_detail.minnano
    Log ("处理 {0} 个: 命中 {1} / 查无此人 {2} / 站点故障 {3} / 熔断 {4} / 耗时 {5}s" -f $names, $detail.record, $detail.none, $detail.error, $detail.breaker, $result.seconds)

    if ($names -eq 0) {
        Log "没有到期的假名名了,循环结束"
        New-Item -ItemType File -Path $doneFlag -Force | Out-Null
        break
    }
    $processed += $names

    $val = & $py -m tools.validate 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) {
        $rejected++
        Log ("第 {0} 批校验失败,回滚这一批并继续: {1}" -f $batch, (($val.Trim() -split "`n" | Select-Object -First 3) -join " | "))
        git checkout -- data state 2>&1 | Out-Null
        Start-Sleep -Seconds 5
        continue
    }
    Log ("校验通过: {0}" -f ($val.Trim() -split "`n" | Select-Object -Last 1))

    git add -A data state 2>&1 | Out-Null
    git commit -q -m "chore(data): 本地 minnano 补档案 第 $batch 批 ($names 个假名, 累计 $processed)" 2>&1 | Out-Null

    $pushed = $false
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        git pull -q --rebase --autostash 2>&1 | Out-Null
        git push origin main 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) { $pushed = $true; break }
        Log "第 $attempt 次 push 失败,15 秒后重试"
        Start-Sleep -Seconds 15
    }
    if ($pushed) { Log "已推送 (第 $batch 批, 累计 $processed)" } else { Log "push 三次失败,本轮先留在本地,下一批继续" }

    Start-Sleep -Seconds 2
}

Log "=== 循环退出: 共 $batch 批 / $processed 个名字 / 回滚 $rejected 批 ==="
