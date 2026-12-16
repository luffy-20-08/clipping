# ==============================================================================
# AutoShorts AI - Windows Dependencies Installer
# Installs FFmpeg via winget and provides CUDA Toolkit instructions
# ==============================================================================

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "   AutoShorts AI - System Dependency Installer (Windows)  " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ""

# ------------------------------------------------------------------------------
# 1. Install FFmpeg using Windows Package Manager (winget)
# ------------------------------------------------------------------------------
Write-Host "[1/2] Checking FFmpeg installation..." -ForegroundColor Yellow

$ffmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($ffmpegCmd) {
    $ffmpegVersion = (& ffmpeg -version)[0]
    Write-Host "[OK] FFmpeg is already installed and available in PATH:" -ForegroundColor Green
    Write-Host "     $ffmpegVersion" -ForegroundColor Gray
} else {
    Write-Host "[*] FFmpeg not found in PATH. Checking winget..." -ForegroundColor Yellow
    $wingetCmd = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $wingetCmd) {
        Write-Host "[ERROR] 'winget' (Windows Package Manager) was not found." -ForegroundColor Red
        Write-Host "Please install 'App Installer' from the Microsoft Store or download FFmpeg manually from:" -ForegroundColor White
        Write-Host "https://www.gyan.dev/ffmpeg/builds/" -ForegroundColor Cyan
    } else {
        Write-Host "[*] Installing FFmpeg (Gyan.FFmpeg) via winget..." -ForegroundColor Cyan
        try {
            winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
            Write-Host "[OK] FFmpeg installation completed successfully." -ForegroundColor Green
            Write-Host "[NOTE] If 'ffmpeg' is not recognized immediately, restart your PowerShell terminal to reload the PATH variable." -ForegroundColor Magenta
        } catch {
            Write-Host "[ERROR] Failed to install FFmpeg via winget: $_" -ForegroundColor Red
            Write-Host "You can manually download and extract FFmpeg from https://www.gyan.dev/ffmpeg/builds/ and add its 'bin' directory to your PATH." -ForegroundColor Yellow
        }
    }
}

Write-Host ""
Write-Host "----------------------------------------------------------" -ForegroundColor DarkGray
Write-Host ""

# ------------------------------------------------------------------------------
# 2. NVIDIA CUDA Toolkit Instructions
# ------------------------------------------------------------------------------
Write-Host "[2/2] NVIDIA GPU & CUDA Acceleration Setup" -ForegroundColor Yellow
Write-Host ""
Write-Host "AutoShorts AI comes with automatic CPU int8 fallback, so it runs 100% locally on any machine without a dedicated GPU." -ForegroundColor White
Write-Host "However, to enable 10x-20x ultra-fast Whisper transcription on an NVIDIA GPU, you need the CUDA Toolkit runtime." -ForegroundColor White
Write-Host ""
Write-Host "IMPORTANT: GPU driver toolkits require a graphical installer with kernel-level driver registration and cannot be installed headlessly via CLI." -ForegroundColor Magenta
Write-Host ""
Write-Host "Please download and install the official NVIDIA CUDA Toolkit manually:" -ForegroundColor White
Write-Host ">>> https://developer.nvidia.com/cuda-downloads" -ForegroundColor Cyan
Write-Host ""
Write-Host "Recommended Installer Options:" -ForegroundColor White
Write-Host "  * Operating System : Windows" -ForegroundColor Gray
Write-Host "  * Architecture     : x86_64" -ForegroundColor Gray
Write-Host "  * Version          : Windows 10 / Windows 11" -ForegroundColor Gray
Write-Host "  * Installer Type   : exe (local) or exe (network)" -ForegroundColor Gray
Write-Host ""
Write-Host "After running the NVIDIA graphical installer:" -ForegroundColor White
Write-Host "  1. Complete the standard on-screen wizard." -ForegroundColor Gray
Write-Host "  2. Restart your terminal (or system) so CUDA DLLs (e.g. cublas64_12.dll) are loaded." -ForegroundColor Gray
Write-Host "  3. AutoShorts AI will automatically detect CUDA and switch from CPU to GPU mode." -ForegroundColor Gray
Write-Host ""
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  Setup instructions complete! Ready to run AutoShorts AI." -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Cyan
