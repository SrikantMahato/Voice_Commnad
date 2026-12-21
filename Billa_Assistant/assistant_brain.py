"""
Entertainment, Weather, Date/Math, and optional LLM AI Brain for Billa
(supports Bhojpuri, Hindi, and English).
"""
from __future__ import annotations

import random
import re
from datetime import datetime
from typing import Any, Dict, Optional

import requests


JOKES_BHOJPURI = [
    "एक दिन पप्पू अपना बाबूजी से कहलस: पापा, हमार फोन पानी में गिर गइल! बाबूजी बोललें: त रोवत काहे बाड़? पप्पू: अब हमार मोबाइल स्विमिंग सीख रहल बा!",
    "मास्टर जी: बताव पप्पू, बिजली कहाँ से आवेला? पप्पू: सर, मामा के घर से! मास्टर जी: ऊ कइसे? पप्पू: जब भी लाइट जाला, पापा कहेलें — फिर काट देहलस साला!",
    "एगो दोस्त दोसरा से: भाई, गर्मी बहुत बा, पंखा चला द! दोसर दोस्त: अरे भाई, पंखा त हमहीं बानी — हवा खाए खातिर हमरे पास आ जा!",
]

JOKES_HINDI = [
    "टीचर: बताओ, सबसे ज्यादा बिजली कहाँ गिरती है? छात्र: सर, हमारे घर के मीटर पर, जब पापा बिल देखते हैं!",
    "पप्पू डॉक्टर से: डॉक्टर साहब, जब मैं चाय पीता हूँ तो मेरी दाहिनी आँख में दर्द होता है। डॉक्टर: अरे भाई, कप से चम्मच निकाल कर पिया करो!",
    "दोस्त: भाई, तेरा फोन हमेशा साइलेंट क्यों रहता है? दूसरा दोस्त: भाई, घंटी बजती है तो दिल धक-धक करता है — लगता है मम्मी काम बताने वाली हैं!",
]

JOKES_ENGLISH = [
    "Why did the smart fan apply for a job? Because it wanted to be a big fan of yours!",
    "I told my smart AC it was doing a great job. Now it's acting really cool about it!",
    "Why don't smart bulbs ever get lonely? Because they always brighten up the room!",
]

SHAYARI_LIST = {
    "bhojpuri": "हवा में ठंडक आ कमरा में चैन बा, जब बिल्ला साथ बा त का टेंशन बा मालिक!",
    "hindi": "तकनीक जब दिल से जुड़ जाए, तो हर कमरा जन्नत बन जाए!",
    "english": "Smart home lights and a gentle breeze, Billa keeps your life at ease!",
}


def get_random_joke(lang: str) -> str:
    if lang == "bhojpuri":
        return random.choice(JOKES_BHOJPURI)
    if lang == "hindi":
        return random.choice(JOKES_HINDI)
    return random.choice(JOKES_ENGLISH)


def get_shayari(lang: str) -> str:
    return SHAYARI_LIST.get(lang, SHAYARI_LIST["hindi"])


def get_date_day_reply(lang: str) -> str:
    now = datetime.now()
    day_en = now.strftime("%A")
    date_str = now.strftime("%d %B %Y")
    day_hi = {
        "Monday": "सोमवार", "Tuesday": "मंगलवार", "Wednesday": "बुधवार",
        "Thursday": "गुरुवार", "Friday": "शुक्रवार", "Saturday": "शनिवार", "Sunday": "रविवार",
    }.get(day_en, day_en)
    if lang == "bhojpuri":
        return f"आज {day_hi} बा मालिक, तारीख {date_str}।"
    if lang == "hindi":
        return f"आज {day_hi} है, तारीख {date_str} है।"
    return f"Today is {day_en}, {date_str}."


def try_simple_math(text: str, lang: str) -> Optional[str]:
    lowered = text.lower()
    m = re.search(
        r"(-?\d+(?:\.\d+)?)\s*(\+|plus|jod|जोड़|\-|minus|ghata|घटा|\*|x|×|into|guna|gunaa|गुणा|/|divided by|bhaag|bhag|bhaga|भाग|भागा)\s*(\d+(?:\.\d+)?)",
        lowered,
    )
    if not m:
        return None
    a = float(m.group(1))
    op = m.group(2)
    b = float(m.group(3))
    if op in ("+", "plus", "jod", "जोड़"):
        res = a + b
    elif op in ("-", "minus", "ghata", "घटा"):
        res = a - b
    elif op in ("*", "x", "×", "into", "guna", "gunaa", "गुणा"):
        res = a * b
    else:
        if b == 0:
            return "Zero se divide nahi kar sakte!" if lang != "english" else "Cannot divide by zero."
        res = a / b
    val = int(res) if res == int(res) else round(res, 2)
    if lang == "bhojpuri":
        return f"मालिक, एकर जवाब {val} होई।"
    if lang == "hindi":
        return f"इसका जवाब {val} होगा।"
    return f"The answer is {val}."


def fetch_weather(city: str = "Patna", lang: str = "hindi") -> str:
    """Fetch live weather via free Open-Meteo API (no API key needed)."""
    city_name = (city or "Patna").strip() or "Patna"
    try:
        geo = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": city_name, "count": 1, "language": "en", "format": "json"},
            timeout=5,
        )
        geo.raise_for_status()
        results = (geo.json() or {}).get("results") or []
        if results:
            lat = results[0]["latitude"]
            lon = results[0]["longitude"]
            resolved_city = results[0].get("name", city_name)
        else:
            lat, lon, resolved_city = 25.5941, 85.1376, "Patna"

        wx = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code",
            },
            timeout=5,
        )
        wx.raise_for_status()
        cur = (wx.json() or {}).get("current") or {}
        temp = cur.get("temperature_2m", "--")
        hum = cur.get("relative_humidity_2m", "--")
        wind = cur.get("wind_speed_10m", "--")
        code = int(cur.get("weather_code", 0) or 0)

        if code in (0, 1):
            cond_en, cond_hi, cond_bho = "clear sky", "साफ मौसम", "एकदम साफ मौसम"
        elif code in (2, 3, 45, 48):
            cond_en, cond_hi, cond_bho = "cloudy", "हल्के बादल", "हल्का बादल"
        elif code >= 51:
            cond_en, cond_hi, cond_bho = "rainy", "बारिश के आसार", "बारिश वाला मौसम"
        else:
            cond_en, cond_hi, cond_bho = "pleasant", "सुहावना मौसम", "बढ़िया मौसम"

        if lang == "bhojpuri":
            return f"मालिक, अभी {resolved_city} में {temp}°C तापमान बा, नमी {hum}% आ {cond_bho} बा।"
        if lang == "hindi":
            return f"अभी {resolved_city} में {temp}°C तापमान है, नमी {hum}% और {cond_hi} है।"
        return f"Current weather in {resolved_city}: {temp}°C, humidity {hum}%, wind {wind} km/h with {cond_en}."
    except Exception:
        if lang == "bhojpuri":
            return f"मालिक, अभी इंटरनेट से {city_name} के मौसम जानकारी ना मिल पाइल।"
        if lang == "hindi":
            return f"अभी {city_name} का लाइव मौसम प्राप्त नहीं हो सका।"
        return f"Could not fetch live weather for {city_name} right now."


def ask_ai_brain(query: str, lang: str, provider: str = "", api_key: str = "") -> Optional[str]:
    """Optional Gemini / OpenAI Q&A fallback when configured in Settings."""
    api_key = (api_key or "").strip()
    provider = (provider or "gemini").strip().lower()
    if not api_key or not query:
        return None

    lang_instruction = {
        "bhojpuri": "Reply concisely in friendly Bhojpuri (Devanagari script, 1-2 short sentences).",
        "hindi": "Reply concisely in friendly Hindi (Devanagari script, 1-2 short sentences).",
        "english": "Reply concisely in friendly English (1-2 short sentences).",
    }.get(lang, "Reply concisely in Hindi (1-2 short sentences).")
    prompt = f"You are Billa, a smart home voice assistant. {lang_instruction}\nUser question: {query}"

    try:
        if provider == "openai":
            r = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": "gpt-4o-mini",
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 140,
                },
                timeout=10,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()

        # Default: Google Gemini REST API
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
        r = requests.post(
            url,
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=10,
        )
        r.raise_for_status()
        candidates = (r.json() or {}).get("candidates") or []
        if candidates:
            parts = candidates[0].get("content", {}).get("parts") or []
            if parts:
                return str(parts[0].get("text", "")).strip()
    except Exception:
        return None
    return None
