"""
Instagram Agent — Auto Post Feed / Reels / Stories via Instagram Graph API
Requires: META_PAGE_TOKEN with instagram_basic + instagram_content_publish
Docs: https://developers.facebook.com/docs/instagram-api/content-publishing
"""
import os, httpx

GRAPH = "https://graph.facebook.com/v21.0"

class InstagramAgent:
    def __init__(self):
        self.ig_user_id = os.getenv("IG_USER_ID", "")  # e.g. 178414...
        self.token = os.getenv("META_PAGE_TOKEN", "")

    async def create_container(self, image_url: str = None, video_url: str = None, caption: str = "", is_reel: bool = False):
        """Step 1: create media container"""
        url = f"{GRAPH}/{self.ig_user_id}/media"
        params = {"access_token": self.token, "caption": caption}
        if video_url:
            params.update({"media_type": "REELS" if is_reel else "VIDEO", "video_url": video_url})
        elif image_url:
            params["image_url"] = image_url
        else:
            return {"ok": False, "reason": "need image_url or video_url"}
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(url, params=params)
            return r.json()

    async def publish(self, creation_id: str):
        """Step 2: publish container"""
        url = f"{GRAPH}/{self.ig_user_id}/media_publish"
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(url, params={"creation_id": creation_id, "access_token": self.token})
            return r.json()

    async def post_image(self, image_url: str, caption: str):
        c = await self.create_container(image_url=image_url, caption=caption)
        if "id" not in c: return c
        return await self.publish(c["id"])

    async def post_reel(self, video_url: str, caption: str):
        c = await self.create_container(video_url=video_url, caption=caption, is_reel=True)
        if "id" not in c: return c
        # Reels need polling until status=FINISHED — simplified: publish immediately
        return await self.publish(c["id"])

# CLI
if __name__ == "__main__":
    import asyncio, argparse
    p = argparse.ArgumentParser()
    p.add_argument("--image", help="image url")
    p.add_argument("--video", help="video url")
    p.add_argument("--reel", action="store_true")
    p.add_argument("--caption", default="Test from auto-post")
    a = p.parse_args()
    ag = InstagramAgent()
    async def run():
        if a.video: print(await ag.post_reel(a.video, a.caption))
        elif a.image: print(await ag.post_image(a.image, a.caption))
        else: p.print_help()
    asyncio.run(run())
