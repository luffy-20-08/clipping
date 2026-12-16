import shutil
import subprocess
import logging
from typing import Dict, Any, Tuple, List
import httpx

logger = logging.getLogger(__name__)

# Cache hardware detection results to avoid repeated subprocess calls
_CACHED_FFMPEG_INFO: Tuple[bool, List[str], str] | None = None
_CACHED_CUDA_INFO: Tuple[bool, int, str] | None = None


def check_ffmpeg() -> Tuple[bool, List[str], str]:
    """
    Checks if ffmpeg is available and detects supported encoders (e.g., h264_nvenc, libx264).
    Returns (ffmpeg_available, supported_encoders, version_str).
    """
    global _CACHED_FFMPEG_INFO
    if _CACHED_FFMPEG_INFO is not None:
        return _CACHED_FFMPEG_INFO

    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        _CACHED_FFMPEG_INFO = (False, [], "")
        return _CACHED_FFMPEG_INFO

    version_str = ""
    encoders: List[str] = []

    try:
        ver_proc = subprocess.run(
            ["ffmpeg", "-version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False
        )
        if ver_proc.returncode == 0 and ver_proc.stdout:
            version_str = ver_proc.stdout.splitlines()[0].strip()
    except Exception as e:
        logger.warning(f"Error checking ffmpeg version: {e}")

    try:
        enc_proc = subprocess.run(
            ["ffmpeg", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False
        )
        if enc_proc.returncode == 0 and enc_proc.stdout:
            stdout_text = enc_proc.stdout
            for enc in ("h264_nvenc", "libx264", "hevc_nvenc", "libx265"):
                if enc in stdout_text:
                    encoders.append(enc)
    except Exception as e:
        logger.warning(f"Error checking ffmpeg encoders: {e}")

    _CACHED_FFMPEG_INFO = (True, encoders, version_str)
    return _CACHED_FFMPEG_INFO


def check_nvdec() -> Tuple[bool, List[str]]:
    """
    Checks if NVIDIA NVDEC hardware decoding (cuda hwaccel) is available.
    Returns (has_nvdec, supported_decoders).
    """
    has_nvdec = False
    supported = []
    try:
        proc = subprocess.run(
            ["ffmpeg", "-decoders"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False
        )
        if proc.returncode == 0 and proc.stdout:
            for dec in ("h264_cuvid", "hevc_cuvid", "av1_cuvid", "vp9_cuvid"):
                if dec in proc.stdout:
                    supported.append(dec)
            if supported:
                has_nvdec = True
    except Exception as e:
        logger.warning(f"Error checking NVDEC decoders: {e}")
    return has_nvdec, supported


def check_cuda() -> Tuple[bool, int, str]:
    """
    Checks CUDA availability using PyTorch or CTranslate2.
    Returns (has_cuda, device_count, device_name).
    """
    global _CACHED_CUDA_INFO
    if _CACHED_CUDA_INFO is not None:
        return _CACHED_CUDA_INFO

    # 1. Check PyTorch if available
    try:
        import torch
        if torch.cuda.is_available():
            count = torch.cuda.device_count()
            name = torch.cuda.get_device_name(0) if count > 0 else "cuda"
            _CACHED_CUDA_INFO = (True, count, f"cuda:0 ({name})")
            return _CACHED_CUDA_INFO
    except (ImportError, Exception):
        pass

    # 2. Check CTranslate2
    try:
        import ctranslate2
        cuda_count = ctranslate2.get_cuda_device_count()
        if cuda_count > 0:
            _CACHED_CUDA_INFO = (True, cuda_count, "cuda:0")
            return _CACHED_CUDA_INFO
    except (ImportError, Exception):
        pass

    _CACHED_CUDA_INFO = (False, 0, "cpu")
    return _CACHED_CUDA_INFO


def check_ollama(timeout: float = 1.5) -> bool:
    """
    Checks if Ollama service is reachable at http://localhost:11434/api/tags.
    """
    try:
        response = httpx.get("http://localhost:11434/api/tags", timeout=timeout)
        return response.status_code == 200
    except Exception:
        return False


def get_system_info() -> Dict[str, Any]:
    """
    Gathers overall system hardware and service availability.
    Returns:
        ffmpegAvailable: bool
        hardwareAccel: str (e.g. 'cuda', 'nvenc', or 'cpu')
        device: str (e.g. 'cuda:0' or 'cpu')
        ollamaAvailable: bool
    """
    ffmpeg_available, encoders, version_str = check_ffmpeg()
    has_cuda, cuda_count, device_str = check_cuda()
    ollama_available = check_ollama()

    if has_cuda and "h264_nvenc" in encoders:
        hw_accel = "cuda"
    elif has_cuda:
        hw_accel = "cuda"
    elif "h264_nvenc" in encoders:
        hw_accel = "nvenc"
    else:
        hw_accel = "cpu"

    return {
        "ffmpegAvailable": ffmpeg_available,
        "hardwareAccel": hw_accel,
        "device": device_str if has_cuda else "cpu",
        "ollamaAvailable": ollama_available,
        "ffmpegVersion": version_str,
        "encoders": encoders,
    }
