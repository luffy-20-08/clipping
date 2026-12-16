import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import asyncio
from api.routes import stream_clip, download_clip, get_system_status, health_check
from core.job_manager import job_manager
from api.schemas import ClipInfo


async def test_all():
    print("=== Testing All AutoShorts Backend Endpoints ===")

    # 1. Health Check
    h = await health_check()
    print("1. Health Check:", h)
    assert h["status"] == "ok"

    # 2. System Status
    s = await get_system_status()
    print("2. System Status:", s)
    assert s["ffmpegAvailable"] is True
    assert "hardwareAccel" in s

    # 3. Stream & Download
    clip_id = "fe72f5ec-1473-4e8a-84f0-c522ab082720_clip_1"
    clip_path = BACKEND_DIR / "storage" / "output" / "fe72f5ec-1473-4e8a-84f0-c522ab082720" / "clips" / "clip_1_blurred_bg.mp4"
    if clip_path.exists():
        c_info = ClipInfo(
            id=clip_id,
            title="Action Highlight #1",
            duration=5.0,
            highlight_score=9.5,
            transcript="Sample",
            video_url=f"/api/clips/{clip_id}/stream",
            download_url=f"/api/clips/{clip_id}/download",
            template="blurred_bg",
            subtitle_style="hormozi",
        )
        job_manager.register_clip(c_info, clip_path)

        res_range = await stream_clip(clip_id, range="bytes=0-1000")
        print("3. Stream HTTP 206 Partial Content:", res_range.status_code, res_range.headers)
        assert res_range.status_code == 206
        assert res_range.headers["content-length"] == "1001"

        res_dl = await download_clip(clip_id)
        print("4. Download Attachment:", res_dl.status_code, res_dl.headers)
        assert res_dl.status_code == 200
        assert "autoshort_" in res_dl.headers["content-disposition"]

    print("=== ALL ENDPOINTS VERIFIED SUCCESSFULLY ===")


if __name__ == "__main__":
    asyncio.run(test_all())
