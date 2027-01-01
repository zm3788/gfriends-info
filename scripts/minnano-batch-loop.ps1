# 本地批量补 minnano 档案: 每 100 个名字一批, 批完校验、提交、推送。
# 由 agent 以独立进程启动, 用户说停之前一直循环。
# 单批出坏数据时只回滚这一批并继续, 不退出 —— 之前一条 height=100 就把整个循环停了。
#
# 工作池来自数据本身(--pool data, 默认): 扩面池(数据里无档案的 key) + 复核池(有档案,30 天后到期)。
# 没有到期名字时 CLI 只打一行中文、不输出 JSON, 所以先用字符串判断再解析 JSON,
# 否则会被当成"解析失败"无限空转(2027-01-01 空转 110 轮就是这么来的)。
$ErrorActionPreference = "Continue"
$repo = "D:\Projects\gfriends-info"
$py = Join-Path $repo ".venv\Scripts\python.exe"
$log = "C:\Users\Administrator\AppData\Local\Temp\minnano-batch-loop.log"
$doneFlag = "C:\Users\Administrator\AppData\Local\Temp\minnano-loop-done.flag"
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
$emptyStreak = 0      # 连续"没有到期名字"的轮数: 工作池真的空了才退出
$parseStreak = 0      # 连续解析失败轮数: 防止 CLI 坏掉时静默空转
if (Test-Path -LiteralPath $doneFlag) { Remove-Item -LiteralPath $doneFlag -Force }
Log "=== 开始批量补档案 (每批 100 个假名名, 工作池=数据派生) ==="

while ($true) {
    $batch++
    Log "--- 第 $batch 批开始 ---"
    $raw = & $py -m scraper.cli l2 --sites minnano --kana-only --pool data --limit 100 --quiet 2>&1 | Out-String
    $raw = $raw.Trim()

    if ($raw -like "*没有到期的名字*") {
        $emptyStreak++
        # 连跑两轮都没有到期的,说明工作池(或退避窗口)真的空了,收工
        if ($emptyStreak -ge 2) {
            Log "没有到期的名字了,工作池已空,循环结束"
            New-Item -ItemType File -Path $doneFlag -Force | Out-Null
            break
        }
        Log "本轮没有到期的名字,30 秒后再确认一次"
        Start-Sleep -Seconds 30
        continue
    }

    $result = $null
    try { $result = $raw | ConvertFrom-Json } catch {
        $parseStreak++
        Log ("解析结果失败(连续 {0} 次): {1}" -f $parseStreak, $raw.Substring(0, [Math]::Min(300, $raw.Length)))
        if ($parseStreak -ge 5) { Log "连续 5 次解析失败,循环停止,需要人工看 CLI 输出"; break }
        Start-Sleep -Seconds 30
        continue
    }
    $parseStreak = 0

    $names = [int]$result.names
    if ($names -eq 0) {
        # CLI 有 JSON 但一个名字都没处理(理论上不该出现),按空轮处理
        $emptyStreak++
        if ($emptyStreak -ge 2) { Log "连续空批,循环结束"; New-Item -ItemType File -Path $doneFlag -Force | Out-Null; break }
        Start-Sleep -Seconds 30
        continue
    }
    $emptyStreak = 0

    $detail = $result.sites_detail.minnano
    Log ("处理 {0} 个: 命中 {1} / 查无此人 {2} / 站点故障 {3} / 熔断 {4} / 耗时 {5}s" -f $names, $detail.record, $detail.none, $detail.error, $detail.breaker, $result.seconds)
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

    # 每批数据一变,文档里的规模数字就过期,提交前一并刷新(锚点缺失只告警,不阻断这一批)
    $doc = & $py -m tools.sync_readme_stats 2>&1 | Out-String
    Log ("文档同步: {0}" -f (($doc.Trim() -split "`n") -join " | "))

    git add -A data state README.md TODO.md 2>&1 | Out-Null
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
