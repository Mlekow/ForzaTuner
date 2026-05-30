# Lifting UDP loopback restrictions for Windows UWP apps (Forza Horizon)
# Requires running as administrator
# Just run it once, no need to repeat after restarting the system

Write-Host "正在检查 Forza Horizon UDP 回环权限..." -ForegroundColor Cyan

# Check if running as administrator
if (-NOT ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole] "Administrator")) {
    Write-Host "❌ 请以管理员身份运行此脚本！" -ForegroundColor Red
    Write-Host "右键点击 PowerShell → '以管理员身份运行'" -ForegroundColor Yellow
    pause
    exit
}

# Get the AppContainer SID of Forza Horizon 6
$forzaPackages = Get-AppxPackage | Where-Object { $_.Name -like "*ForzaHorizon*" -or $_.Name -like "*Forza*Horizon*" }

if ($forzaPackages.Count -eq 0) {
    Write-Host "⚠️  未找到 Forza Horizon 应用，尝试通用方法..." -ForegroundColor Yellow
    # Universally lift all UWP application loopback restrictions
    CheckNetIsolation LoopbackExempt -s
    Write-Host ""
    Write-Host "当前豁免列表已显示。如果 ForzaHorizon 不在列表中，请运行：" -ForegroundColor Cyan
    Write-Host 'CheckNetIsolation LoopbackExempt -a -n="<PackageFamilyName>"' -ForegroundColor Green
} else {
    foreach ($pkg in $forzaPackages) {
        $pfn = $pkg.PackageFamilyName
        Write-Host "找到: $($pkg.Name)" -ForegroundColor Green
        Write-Host "正在添加回环豁免: $pfn" -ForegroundColor Cyan
        $result = & CheckNetIsolation LoopbackExempt -a -n="$pfn" 2>&1
        Write-Host $result
    }
    Write-Host ""
    Write-Host "✅ 完成！Forza Horizon 现在可以向 127.0.0.1 发送 UDP 数据" -ForegroundColor Green
    Write-Host "   请在游戏中设置 Data Out IP: 127.0.0.1，端口: 20777" -ForegroundColor Cyan
}

pause
