"""Delete all clips: removes every library clip except live-session ones, keeps recordings,
and takes deleted clips off the post queue. Uses a temporary Clips folder, never the real one.
Run: .\\backend\\venv\\Scripts\\python.exe backend\\tests\\test_delete_all_clips.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="delall_"))
os.environ["BACKEND_BASE_DIR"] = str(tmp / "backend")
os.environ["CLIPS_DIR"] = str(tmp / "Clips")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import core.clip_library as lib  # noqa: E402
import core.post_queue as pq  # noqa: E402

clips = tmp / "Clips"
assert lib.CLIPS_DIR.resolve() == clips.resolve(), "test must run on the temporary Clips folder"


def make(job, n, edit_src=None):
    d = clips / job
    d.mkdir(parents=True, exist_ok=True)
    mp4 = d / f"clip_{n}.mp4"
    mp4.write_bytes(b"\x00" * 100)
    meta = {"id": f"{job}_clip_{n}", "job_id": job, "title": f"{job} {n}", "created_at": f"2026-11-27T00:0{n}"}
    if edit_src:
        edit_src.write_bytes(b"\x00")
        meta["edit"] = {"source": str(edit_src)}
    mp4.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
    return meta["id"]


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


moved = make("jobMoved", 1)
sc = clips / "jobMoved" / "clip_1.json"
sc.write_text(json.dumps({**json.loads(sc.read_text(encoding="utf-8")),
                          "edit": {"source": r"X:\\old place\\edit_sources\\kept.mp4", "source_dur": 5}}), encoding="utf-8")
(lib._edit_dir() / "kept.mp4").write_bytes(b"\x00")
check(lib.edit_info(moved)["edit"] is not None, "a clip stays editable after the project folder was moved")
lib.delete_clip(moved)

src = tmp / "edit_src.mp4"
a = make("jobA", 1, src)
make("jobA", 2)
make("jobB", 1)
live = make("jobLive", 1)
(clips / "jobB" / "full_recording.mp4").write_bytes(b"\x00" * 10)
pq.enqueue(a, platforms=["youtube"])

res = lib.delete_all_clips({"jobLive"})
pq.drop_clips(set(res["deleted"]))

left = [c["id"] for c in lib.list_clips()]
check(len(res["deleted"]) == 3, "three clips deleted")
check(left == [live], "the live session's clip is kept")
check(res["kept_live"] == 1 and not res["failed"], "result counts are right")
check(not src.exists(), "a clip's edit footage is deleted with it")
check((clips / "jobB" / "full_recording.mp4").exists(), "the full stream recording stays")
check(not (clips / "jobA").exists(), "an emptied job folder is removed")
check(pq.get_state()["items"] == [], "deleted clips are taken off the post queue")
print("All delete-all tests passed")
