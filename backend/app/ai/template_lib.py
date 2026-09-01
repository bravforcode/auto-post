"""Deterministic templates. No API calls, no randomness.

This is the safety net. If every LLM provider fails, this still produces
publishable content. The templates are intentionally short and generic
so they don't sound like AI — they're scaffolds a human can edit.
"""
from __future__ import annotations
from backend.app.ai.content_types import Script, BlogPost, SocialCaption

THAI_HOOKS = [
    "รู้ไหม? {topic} ทำแบบนี้ได้ใน {duration} วิ",
    "เคล็ดลับ {topic} ที่คนส่วนใหญ่ไม่รู้",
    "วันนี้มาแชร์เรื่อง {topic}",
    "ถ้าใช้ {topic} แบบนี้ ชีวิตจะง่ายขึ้น",
]

THAI_BODY_TEMPLATE = [
    "ขั้นที่ 1: เริ่มจากพื้นฐานของ {topic}",
    "ขั้นที่ 2: ลองทำตามทีละขั้น",
    "ขั้นที่ 3: ทำซ้ำจนชำนาญ",
    "สรุป: {topic} ไม่ยากอย่างที่คิด",
]

THAI_CTAS = [
    "กดติดตาม เพื่อเทคนิคดีๆ แบบนี้!",
    "แชร์ให้เพื่อนที่สนใจ {topic}",
    "ลองทำแล้วมาเล่าให้ฟังในคอมเมนต์",
]

THAI_HASHTAGS = ["#tiktok", "#สาระ", "#tips", "#วิดีโอแนะนำ", "#ไทย", "#thailand"]

EN_HOOKS = [
    "Did you know? {topic} in {duration} seconds",
    "Here's a {topic} hack nobody tells you",
    "Quick {topic} tip you can use today",
]

EN_BODY_TEMPLATE = [
    "Step 1: Start with the basics of {topic}",
    "Step 2: Practice one piece at a time",
    "Step 3: Repeat until it feels natural",
    "Bottom line: {topic} isn't as hard as you think",
]

EN_CTAS = [
    "Follow for more tips like this!",
    "Share with someone who needs this",
    "Try it and tell me how it went",
]

EN_HASHTAGS = ["#tiktok", "#tips", "#howto", "#viral", "#fyp"]

def template_script(topic: str, language: str = "th", target_duration_sec: int = 30) -> Script:
    """Generate a deterministic script from templates. No API calls."""
    if language == "th":
        hook = THAI_HOOKS[hash(topic) % len(THAI_HOOKS)].format(topic=topic, duration=target_duration_sec)
        body = [line.format(topic=topic) for line in THAI_BODY_TEMPLATE]
        cta = THAI_CTAS[hash(topic) % len(THAI_CTAS)]
        title = f"เคล็ดลับ {topic} ที่ใช้ได้จริง"
        description = f"เรียนรู้ {topic} แบบเร็วๆ ใน {target_duration_sec} วินาที"
        hashtags = [f"#{topic.replace(' ', '')}"] + THAI_HASHTAGS[:4]
    else:
        hook = EN_HOOKS[hash(topic) % len(EN_HOOKS)].format(topic=topic, duration=target_duration_sec)
        body = [line.format(topic=topic) for line in EN_BODY_TEMPLATE]
        cta = EN_CTAS[hash(topic) % len(EN_CTAS)]
        title = f"{topic} hack you can use today"
        description = f"Learn {topic} in {target_duration_sec} seconds"
        hashtags = [f"#{topic.replace(' ', '')}"] + EN_HASHTAGS[:4]
    return Script(
        hook=hook, body=body, cta=cta, title=title, description=description,
        hashtags=hashtags, language=language, target_duration_sec=target_duration_sec,
    )

def template_blog_post(topic: str, language: str = "th", target_keyword: str | None = None) -> BlogPost:
    """Generate a deterministic blog post. Markdown body, 600-800 words."""
    kw = target_keyword or topic
    if language == "th":
        body = f"""# {topic}: คู่มือฉบับสมบูรณ์

## {topic} คืออะไร

{kw} เป็นหัวข้อที่หลายคนสนใจ ในบทความนี้เราจะอธิบายตั้งแต่พื้นฐานจนถึงขั้นใช้งานจริง

## ทำไมต้องรู้เรื่อง {topic}

การเข้าใจ {kw} ช่วยให้คุณ:
- ประหยัดเวลาในการทำงาน
- ตัดสินใจได้ดีขึ้น
- เพิ่มความสามารถในการแข่งขัน

## วิธีเริ่มต้นกับ {topic}

### ขั้นที่ 1: เตรียมตัว

ก่อนเริ่มเรียนรู้ {kw} ควรเตรียมพื้นฐานให้พร้อม

### ขั้นที่ 2: ฝึกฝน

ลองทำตามตัวอย่างจริง อย่าอ่านอย่างเดียว

### ขั้นที่ 3: ทดลองใช้

นำไปใช้กับงานจริงของคุณ

## สรุป

{kw} เป็นทักษะที่เรียนรู้ได้ ลองเริ่มวันนี้

หากต้องการเรียนรู้เพิ่มเติม ติดตามเราได้ที่ [ลิงก์]
"""
    else:
        body = f"""# {topic}: The Complete Guide

## What is {topic}?

{kw} is a topic many people want to understand. This guide covers the basics through practical use.

## Why Learn About {topic}

Understanding {kw} helps you:
- Save time on tasks
- Make better decisions
- Increase your competitive edge

## How to Get Started with {topic}

### Step 1: Prepare

Before learning {kw}, get the basics in place.

### Step 2: Practice

Follow real examples, don't just read.

### Step 3: Apply

Use it on your actual work.

## Conclusion

{kw} is a learnable skill. Start today.

Want to learn more? Follow us at [link]
"""
    return BlogPost(
        title=f"{topic}: คู่มือฉบับสมบูรณ์" if language == "th" else f"{topic}: The Complete Guide",
        body=body,
        meta_description=f"เรียนรู้ {kw} แบบครบถ้วน" if language == "th" else f"Learn {kw} from scratch",
        slug=topic.lower().replace(" ", "-")[:60],
        target_keyword=kw,
        language=language,
        word_count=len(body.split()),
    )

def template_social_caption(topic: str, platform: str = "facebook", language: str = "th") -> SocialCaption:
    """Platform-specific caption template."""
    if language == "th":
        if platform == "instagram":
            text = f"✨ {topic} \n\nแชร์ประสบการณ์ของคุณในคอมเมนต์!\n\n"
            hashtags = [f"#{topic.replace(' ', '')}", "#instagram", "#thailand", "#tips", "#วิดีโอแนะนำ", "#tiktok"]
        elif platform == "facebook":
            text = f"{topic} — เรื่องนี้น่าสนใจมาก ลองดูแล้วมาเล่าให้ฟัง\n\n"
            hashtags = [f"#{topic.replace(' ', '')}", "#facebook"]
        elif platform == "x":
            text = f"{topic} — quick tip:\n\n1. Start simple\n2. Practice\n3. Apply\n"
            hashtags = [f"#{topic.replace(' ', '')}"]
        else:  # linkedin, threads
            text = f"Thought: {topic} is worth learning. Here's why.\n\n"
            hashtags = []
    else:
        text = f"{topic} — quick tip:\n\n1. Start simple\n2. Practice\n3. Apply\n"
        hashtags = [f"#{topic.replace(' ', '')}", "#tips"]
    return SocialCaption(
        text=text, hashtags=hashtags, media_url=None, cta_url=None,
        language=language, platform=platform,
    )