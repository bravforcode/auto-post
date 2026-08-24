"""
Clip Poster — batch post short clips to TikTok / IG Reels / FB Reels / YouTube Shorts
Input: folder C:\auto-post\clips\  (mp4 files + captions.json)
"""
import os, json, argparse, httpx, asyncio
from pathlib import Path

CLIPS_DIR = Path(__file__).parent.parent.parent / "clips"
CAPTIONS = CLIPS_DIR / "captions.json"

async def post_to_ig_reel(video_url: str, caption: str):
    from backend.agents.social.instagram_agent import InstagramAgent
    ag = InstagramAgent()
    return await ag.post_reel(video_url, caption)

async def post_to_fb_reel(video_path: Path, caption: str):
    token = os.getenv("META_PAGE_TOKEN","")
    page_id = os.getenv("META_PAGE_ID","")
    if not token or not page_id: return {"ok": False, "reason": "META_PAGE_TOKEN/PAGE_ID not set"}
    url = f"https://graph.facebook.com/v21.0/{page_id}/video_reels"
    async with httpx.AsyncClient(timeout=60) as c:
        # Use resumable upload — simplified single shot
        with open(video_path, "rb") as f:
            r = await c.post(url, params={"access_token": token, "description": caption}, files={"video": f})
            return r.json()

def load_captions():
    if CAPTIONS.exists(): return json.loads(CAPTIONS.read_text(encoding="utf-8"))
    return {}

async def batch_post(dry_run=True):
    caps = load_captions()
    for mp4 in sorted(CLIPS_DIR.glob("*.mp4")):
        cap = caps.get(mp4.name, f"Clip {mp4.stem} #autopost")
        print(f"[{'DRY' if dry_run else 'LIVE'}] {mp4.name} -> {cap[:60]}")
        if not dry_run:
            # TODO: upload to public URL first, then call IG/FB APIs
            print("  -> would publish (implement upload_to_cdn first)")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="actually publish")
    args = ap.parse_args()
    asyncio.run(batch_post(dry_run=not args.live))
