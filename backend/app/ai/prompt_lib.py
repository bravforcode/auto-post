"""Prompt templates per platform. Each platform has different optimal
length, hashtag count, and tone.

Source: 2026 platform best practices + Thai cultural norms.
"""
from __future__ import annotations

THAI_SYSTEM = """คุณคือนักเขียนคอนเทนต์มืออาชีพสำหรับโซเชียลมีเดียภาษาไทย
- เขียนเป็นภาษาไทยที่เป็นธรรมชาติ ไม่แปลจากอังกฤษ
- ใช้ภาษาเข้าใจง่าย เหมาะกับคนไทยทั่วไป อายุ 25-45
- หลีกเลี่ยงศัพท์เทคนิคที่ซับซ้อน
- ใช้ emoji อย่างเหมาะสม
- ตอบเป็น JSON เท่านั้น ห้ามมีข้อความอื่นนอก JSON"""

EN_SYSTEM = """You are a professional social media content writer for an English-speaking audience.
- Write in natural, conversational English
- Use clear, accessible language
- Avoid jargon; explain when needed
- Use emojis sparingly
- Output ONLY valid JSON, no extra text"""


def build_prompt(topic: str, platform: str, language: str = "th", target_duration_sec: int = 30) -> tuple[str, str]:
    """Returns (system_prompt, user_prompt) for the given platform/language."""
    if language == "th":
        system = THAI_SYSTEM
    else:
        system = EN_SYSTEM
    user = _user_prompt_for_platform(topic, platform, language, target_duration_sec)
    return system, user


def _user_prompt_for_platform(topic: str, platform: str, language: str, dur: int) -> str:
    if platform == "tiktok":
        if language == "th":
            return f"""สร้างสคริปต์ TikTok ความยาว {dur} วินาที หัวข้อ: {topic}
JSON shape:
{{"hook": "ประโยค hook ไม่เกิน 15 คำ", "body": ["bullet 1", "bullet 2", "bullet 3"], "cta": "ประโยค CTA", "title": "title ไม่เกิน 100 chars", "description": "คำอธิบาย ไม่เกิน 200 chars รวม 3-5 hashtags", "hashtags": ["tag1","tag2","tag3"]}}"""
        return f"""Create a TikTok script of {dur} seconds. Topic: {topic}
JSON shape:
{{"hook": "1 sentence, max 15 words, attention-grabbing", "body": ["3-5 bullets, each ≤1 line"], "cta": "1 sentence CTA", "title": "≤100 chars, includes main keyword", "description": "≤200 chars, includes 3-5 hashtags", "hashtags": ["tag1","tag2","tag3"]}}"""
    if platform == "blog":
        if language == "th":
            return f"""เขียนบทความบล็อกภาษาไทย 600-800 คำ หัวข้อ: {topic}
JSON shape:
{{"title": "หัวข้อบทความ", "body": "markdown body 600-800 คำ มี heading ## และ bullet", "meta_description": "≤160 chars", "target_keyword": "keyword หลัก", "secondary_keywords": ["kw1","kw2","kw3"]}}"""
        return f"""Write a 600-800 word blog post. Topic: {topic}
JSON shape:
{{"title": "article title", "body": "markdown body 600-800 words with ## headings and bullets", "meta_description": "≤160 chars", "target_keyword": "main keyword", "secondary_keywords": ["kw1","kw2","kw3"]}}"""
    if platform == "facebook":
        if language == "th":
            return f"""เขียนโพสต์ Facebook 150-200 คำ หัวข้อ: {topic}
JSON shape:
{{"text": "เนื้อหาโพสต์ 150-200 คำ ภาษาไทยเป็นกันเอง ไม่ใช่โฆษณาตรงๆ", "hashtags": ["1-3 hashtags เท่านั้น"]}}"""
        return f"""Write a 150-200 word Facebook post. Topic: {topic}
JSON shape:
{{"text": "conversational 150-200 words, not a hard sell", "hashtags": ["1-3 hashtags"]}}"""
    if platform == "instagram":
        if language == "th":
            return f"""เขียนแคปชัน Instagram ความยาว ≤2200 chars หัวข้อ: {topic}
JSON shape:
{{"text": "แคปชัน ≤2200 chars มี emoji", "hashtags": ["≤30 hashtags, คั่นด้วย space"]}}"""
        return f"""Write an Instagram caption ≤2200 chars. Topic: {topic}
JSON shape:
{{"text": "caption ≤2200 chars, with emojis", "hashtags": ["up to 30 hashtags"]}}"""
    if platform == "x":
        if language == "th":
            return f"""เขียนทวีต ≤280 chars หัวข้อ: {topic}
JSON shape:
{{"text": "≤280 chars", "hashtags": ["1-2 hashtags"]}}"""
        return f"""Write a tweet ≤280 chars. Topic: {topic}
JSON shape:
{{"text": "≤280 chars", "hashtags": ["1-2 hashtags"]}}"""
    if platform == "linkedin":
        if language == "th":
            return f"""เขียนโพสต์ LinkedIn 150-300 คำ หัวข้อ: {topic}
JSON shape:
{{"text": "150-300 คำ เน้น value", "hashtags": ["3-5 hashtags"]}}"""
        return f"""Write a 150-300 word LinkedIn post. Topic: {topic}
JSON shape:
{{"text": "150-300 words, value-focused", "hashtags": ["3-5 hashtags"]}}"""
    # Default: generic social caption
    if language == "th":
        return f"""เขียนแคปชันสั้นๆ หัวข้อ: {topic}
JSON shape:
{{"text": "1-3 ประโยค", "hashtags": ["2-3 hashtags"]}}"""
    return f"""Write a short caption. Topic: {topic}
JSON shape:
{{"text": "1-3 sentences", "hashtags": ["2-3 hashtags"]}}"""
