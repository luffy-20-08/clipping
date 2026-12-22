import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import asyncio
import json
from unittest.mock import MagicMock
from api.routes import process_video, stream_job_events
from api.schemas import ProcessRequest
from core.config import UPLOADS_DIR


async def main():
    print("--- Testing Real-time SSE Streaming ---")
    test_file = UPLOADS_DIR / "sse_test_video.mp4"
    test_file.write_bytes(b"\x00" * 1024)

    req = ProcessRequest(
        file_path=str(test_file),
        clip_count=1,
        duration=10,
        template="blurred_bg",
        subtitle_style="hormozi",
    )
    raw_request = MagicMock()
    raw_request.headers = {"x-session-id": "sse-test"}
    proc_res = await process_video(req, raw_request)
    job_id = proc_res.job_id
    print("Started job:", job_id)

    mock_req = MagicMock()
    async def not_disconnected():
        return False
    mock_req.is_disconnected = not_disconnected

    sse_response = await stream_job_events(job_id, mock_req)
    generator = sse_response.body_iterator

    events_received = 0
    final_status = None

    async for item in generator:
        if isinstance(item, dict):
            event_type = item.get("event")
            data_raw = item.get("data")
            if event_type == "status" and data_raw:
                data = json.loads(data_raw)
                print(f"SSE Event [{event_type}]: status={data.get('status')}, progress={data.get('progress')}%, stage={data.get('stage')}")
                events_received += 1
                if data.get("status") in ("completed", "failed"):
                    final_status = data.get("status")
                    break

    print(f"Total SSE events received: {events_received}")
    assert events_received > 0, "No SSE events received"
    # The file is empty on purpose, so the job may end as failed; the stream must report the end.
    assert final_status in ("completed", "failed"), f"The stream never reported the end: {final_status}"
    test_file.unlink(missing_ok=True)
    print("=== SSE STREAMING TEST PASSED ===")


if __name__ == "__main__":
    asyncio.run(main())
