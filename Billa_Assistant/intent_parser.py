"""
Trilingual (Hindi, English, Bhojpuri) intent parser and response generator for Billa.
Handles both Devanagari and Romanized (Hinglish/Bhojpuri) speech-to-text transcripts.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


# Wake words and common speech-recognition variants of "Billa"
WAKE_WORDS_LATIN = (
    "hey billa",
    "oye billa",
    "are billa",
    "arre billa",
    "sun billa",
    "suno billa",
    "hello billa",
    "hi billa",
    "ok billa",
    "billa bhai",
    "billa ji",
    "billa babu",
    "billa",
    "bila",
    "beela",
    "villa",
    "bella",
)

WAKE_WORDS_DEV = (
    "हे बिल्ला",
    "अरे बिल्ला",
    "ओए बिल्ला",
    "सुन बिल्ला",
    "सुनो बिल्ला",
    "बिल्ला भाई",
    "बिल्ला जी",
    "बिल्ला",
    "बिला",
    "बीला",
    "बिल्लू",
    "वीला",
)

BHOJPURI_MARKERS = {
    "ba", "baa", "baate", "bate", "bara", "bada", "baani", "bani", "chalat", "bajat", "barat",
    "bhail", "hoi", "gail", "aail", "hota",
    "ka", "kaa", "kaisan", "kaise ba", "ka haal", "haal ba", "ka bhail",
    "rauwa", "raura", "hamar", "hamra", "tohar", "tohra", "okara",
    "kara", "kar da", "karda", "kardi", "kar di", "kar diha", "kar deha", "kar dein",
    "da", "deha", "diha", "dein", "ek go", "du go",
    "chala da", "chalawa", "chalu kar da", "chalu kara", "chalu kar diha", "band kar da", "band kara", "band kar diha",
    "bujha", "bujha da", "buta", "buta da", "bar da", "baar da", "suta", "suta da", "jalawa",
    "badha da", "ghata da", "kam kar da", "tej kar da", "tez kar da", "laga da", "laga diha", "khol da", "badal da",
    "bata da", "batawa", "suna da", "sunawa", "baja da", "dikha da", "rok da", "rakh da",
    "sagri", "sagre", "sabh", "sabhe", "tanik", "tani", "tanni", "maalik", "malik", "bhaiya", "babu",
    "ke speed", "ke awaaz", "ke awaz", "ke light", "ke batti", "ke channel", "ke volume", "ke mausam", "ke tapman",
    "बा", "बाटे", "बाड़", "बाड़े", "बाड़ी", "बानी", "चलत", "बजत", "बारत",
    "भइल", "होई", "गइल", "आइल",
    "का", "कइसन", "का हाल", "का भइल", "रउआ", "रउरा", "हमर", "हमरा", "तोहर", "तोहरा", "ओकरा",
    "करा", "कर द", "कर दा", "कर दी", "कर दीं", "कर दिहा", "कर देह", "करद", "क द", "क दा", "द", "दा", "दीं", "दिहा",
    "चला द", "चला दा", "चलावा", "चालू कर द", "चालू कर दा", "चालू करा", "चालू कर दीं",
    "हॉल में चला", "बेडरूम में चला", "किचन में चला", "में चला",
    "बंद कर द", "बंद कर दा", "बंद करा", "लगा द", "लगा दा", "लगावा",
    "बदल द", "बदल दा", "बदला", "खोल द", "खोल दा", "खोल दीं",
    "बुझा", "बुझा द", "बुझा दा", "बुता", "बुता द", "बुता दा",
    "बार द", "बार दा", "सुता द", "सुता दा", "जला द", "जला दा",
    "बढ़ा द", "बढ़ा दा", "घटा द", "घटा दा", "कम कर द", "कम कर दा", "तेज कर द", "तेज कर दा",
    "बता द", "बता दा", "बतावा", "सुना द", "सुना दा", "सुनावा", "बजा द", "बजा दा", "दिखा द", "रोक द",
    "सगरी", "सगरे", "तनिक", "तनी", "मालिक", "गो", "एक गो", "दु गो",
    "के स्पीड", "के आवाज", "के लाइट", "के बत्ती", "के चैनल", "के वॉल्यूम", "के मौसम", "के तापमान",
    "पंखा के", "टीवी के", "एसी के", "बत्ती के",
}

HINDI_MARKERS = {
    "hai", "hain", "karo", "kariye", "kijiye", "kar do", "kardo",
    "chalao", "chala do", "chalu", "band", "band karo", "band kar do",
    "badhao", "badha do", "kam karo", "kam kar do", "ghatao", "jalao",
    "jala do", "khol do", "kholo", "laga do", "lagao", "par", "pe",
    "chalo", "jao", "me chalo", "me jao", "me bolo", "bolo",
    "pankha", "batti", "bijli", "awaaz", "awaz", "thoda", "mein",
    "dhanyawad", "shukriya", "namaste", "kaise ho", "kya",
    "है", "हैं", "करो", "करिए", "कीजिए", "कर दो", "चलाओ", "कर दीजिए",
    "चला दो", "बंद करो", "बढ़ाओ", "कम करो", "घटाओ", "जलाओ", "बदल दो", "लगा दो", "खोल दो",
    "चलो", "जा", "जाओ", "में चलो", "में जा", "बोलो",
    "पंखा", "बत्ती", "आवाज", "नमस्ते", "कैसे हो", "क्या", "मेरा", "थोड़ा",
}

WORD_NUMBERS: Dict[str, int] = {
    # English
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "twenty one": 21, "twenty two": 22, "twenty three": 23,
    "twenty four": 24, "twenty five": 25, "twenty six": 26,
    "twenty seven": 27, "twenty eight": 28, "twenty nine": 29, "thirty": 30,
    # Roman Hindi / Bhojpuri
    "ek": 1, "do": 2, "du": 2, "doo": 2, "teen": 3, "tin": 3,
    "char": 4, "chaar": 4, "panch": 5, "paanch": 5,
    "chhah": 6, "chhe": 6, "che": 6, "chha": 6,
    "saat": 7, "sat": 7, "aath": 8, "nau": 9, "das": 10,
    "solah": 16, "satrah": 17, "atharah": 18, "unnis": 19,
    "bees": 20, "ikkees": 21, "baees": 22, "teees": 23, "teis": 23,
    "chaubees": 24, "chaubis": 24, "pachchees": 25, "pachis": 25,
    "chhabbees": 26, "chhabis": 26, "sattaees": 27, "satais": 27,
    "atthaees": 28, "athais": 28, "untees": 29, "untis": 29, "tees": 30,
    # Devanagari
    "शून्य": 0, "एक": 1, "दो": 2, "दु": 2, "दू": 2, "तीन": 3, "चार": 4,
    "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "छे": 6, "सात": 7,
    "आठ": 8, "नौ": 9, "दस": 10, "सोलह": 16, "सत्रह": 17, "अठारह": 18,
    "उन्नीस": 19, "बीस": 20, "इक्कीस": 21, "बाईस": 22, "तेईस": 23,
    "चौबीस": 24, "पच्चीस": 25, "छब्बीस": 26, "सत्ताईस": 27,
    "अट्ठाईस": 28, "उनतीस": 29, "तीस": 30,
    # Devanagari English numbers (common in Chrome hi-IN voice recognition)
    "ज़ीरो": 0, "जीरो": 0, "वन": 1, "टू": 2, "थ्री": 3, "फोर": 4, "फ़ोर": 4,
    "फाइव": 5, "फ़ाइव": 5, "सिक्स": 6, "सेवन": 7, "एट": 8, "नाइन": 9, "टेन": 10,
    "सिक्स्टीन": 16, "सेवेंटीन": 17, "एटीन": 18, "नाइनटीन": 19,
    "ट्वेंटी": 20, "ट्वेंटी वन": 21, "ट्वेंटी टू": 22, "ट्वेंटी थ्री": 23,
    "ट्वेंटी फोर": 24, "ट्वेंटी फाइव": 25, "ट्वेंटी सिक्स": 26,
    "ट्वेंटी सेवन": 27, "ट्वेंटी एट": 28, "ट्वेंटी नाइन": 29, "थर्टी": 30,
}


def has_wake_word(text: str) -> Tuple[bool, str]:
    """Detect and strip a Billa wake word from a transcript."""
    raw = (text or "").strip()
    if not raw:
        return False, ""

    lowered = raw.lower()
    for w in sorted(WAKE_WORDS_LATIN, key=len, reverse=True):
        m = re.match(rf"^(?:[\s,.:;!?]*){re.escape(w)}(?:[\s,.:;!?]+|$)", lowered)
        if m:
            remainder = raw[m.end():].strip(" ,.:;!?")
            return True, remainder

    for w in sorted(WAKE_WORDS_DEV, key=len, reverse=True):
        if raw.startswith(w):
            remainder = raw[len(w):].strip(" ,.:;!?।")
            return True, remainder

    # Check if wake word appears anywhere cleanly as whole word
    for w in ("billa", "बिल्ला"):
        idx = lowered.find(w)
        if idx != -1:
            before_ok = idx == 0 or not lowered[idx - 1].isalnum()
            after_idx = idx + len(w)
            after_ok = after_idx == len(lowered) or not lowered[after_idx].isalnum()
            if before_ok and after_ok:
                cleaned = (raw[:idx] + " " + raw[after_idx:]).strip(" ,.:;!?।")
                cleaned = re.sub(r"^(?:hey|oye|are|arre|sun|suno|हे|अरे|ओए|सुन|सुनो)\s+", "", cleaned, flags=re.I)
                return True, cleaned.strip()

    return False, raw


def detect_language(text: str, forced: str = "auto") -> str:
    """Detect whether the transcript is Bhojpuri, Hindi, or English."""
    if forced in ("bhojpuri", "hindi", "english"):
        return forced

    lowered = (text or "").lower()
    tokens = set(re.findall(r"[\w\u0900-\u097F]+", lowered))

    bho_score = 0
    for marker in BHOJPURI_MARKERS:
        if " " in marker:
            if re.search(rf"(?<![\w\u0900-\u097F]){re.escape(marker)}(?![\w\u0900-\u097F])", lowered):
                bho_score += 2
        elif marker in tokens:
            bho_score += 1

    # Strong Bhojpuri endings / patterns (any single unambiguous match = bhojpuri)
    if re.search(
        r"\b(?:(?:kar|k|chalu|band|chala|laga|badha|ghata|kam|tez|tej|bata|suna|dikha|baja|khol|jala|bujha|buta|bar|baar|suta|rok|lock|unlock|badal|hata|rakh|de)\s*(?:da|di|diha|deha|dein|deya)|kara|ba|baa|baate|bate|bara|baani|ka\s+haal|ka\s+bhail|kaisan|rauwa|raura|hamar|hamra|tohar|tohra|chalat|bhail|hoi|sagri|sagre|tanik|tani|tanni|ek\s+go|du\s+go|sunawa|batawa|chalawa|lagawa|diha|deha)\b",
        lowered,
    ):
        bho_score += 3
    if re.search(
        r"(?<![\w\u0900-\u097F])(?:(?:कर|क|चला|चलू|चालू|बंद|लगा|बता|सुना|बजा|दिखा|खोल|बदल|बढ़ा|घटा|जला|बुझा|बुता|बार|सुता|रोक|लॉक|अनलॉक|हटा|रख|दे)\s*(?:द|दा|दी|दीं|दिहा|देह|दें)|(?:में|पर|पे)\s+चला|करा|द|दा|दीं|दिहा|बा|बाटे|बाड़|बाड़े|बाड़ी|बानी|रउआ|रउरा|कइसन|का\s+हाल|का\s+भइल|हमर|हमरा|तोहर|तोहार|तोहरा|चलत|भइल|होई|सगरी|सगरे|तनिक|तनी|एक\s+गो|दु\s+गो|सुनावा|बतावा|चलावा|लगावा)(?![\w\u0900-\u097F])",
        text,
    ):
        bho_score += 3

    if bho_score >= 2:
        return "bhojpuri"

    has_devanagari = bool(re.search(r"[\u0900-\u097F]", text))
    hin_score = 0
    for m in HINDI_MARKERS:
        if " " in m:
            if re.search(rf"(?<![\w\u0900-\u097F]){re.escape(m)}(?![\w\u0900-\u097F])", lowered):
                hin_score += 2
        elif m in tokens:
            hin_score += 1
    if has_devanagari or hin_score >= 1:
        return "hindi"

    return "english"


def has_explicit_hindi_marker(text: str) -> bool:
    """Return True only when text contains explicit Hindi-specific grammar/verbs (not bare Devanagari nouns)."""
    lowered = (text or "").lower()
    explicit_hin = (
        "hai", "hain", "karo", "kariye", "kijiye", "kar do", "kardo", "chala do", "chalao",
        "band karo", "band kar do", "badhao", "badha do", "kam karo", "kam kar do", "ghatao",
        "jalao", "jala do", "kholo", "khol do", "lagao", "laga do", "batao", "sunao", "kaise ho",
        "chalo", "jao", "me chalo", "me jao", "me bolo", "bolo",
        "है", "हैं", "करो", "करिए", "कीजिए", "कर दो", "कर दीजिए", "चला दो", "चलाओ",
        "बंद करो", "बंद कर दो", "बढ़ाओ", "बढ़ा दो", "कम करो", "कम कर दो", "घटाओ",
        "जलाओ", "जला दो", "खोलो", "खोल दो", "लगाओ", "लगा दो", "बताओ", "सुनाओ", "कैसे हो", "कैसा है",
        "चलो", "जाओ", "जा", "में चलो", "में जा", "बोलो",
    )
    for m in explicit_hin:
        if re.search(rf"(?<![\w\u0900-\u097F]){re.escape(m)}(?![\w\u0900-\u097F])", lowered):
            return True
    return False


def extract_number(text: str) -> Optional[int]:
    """Extract numeric parameter from digits or Hindi/English/Bhojpuri number words."""
    m = re.search(r"\b(\d{1,3})\b", text)
    if m:
        return int(m.group(1))

    lowered = text.lower()
    # Ignore Hindi auxiliary verb "do / दो" ("कर दो", "बढ़ा दो", etc.) so it isn't parsed as number 2
    lowered = re.sub(
        r"\b(?:kar|chala|badha|ghata|kam|tez|laga|jala|khol|bujha|badal|rok|hata|de)\s+do\b",
        "",
        lowered,
    )
    lowered = re.sub(
        r"(?:कर|चला|बढ़ा|बढ़ा|घटा|लगा|जला|खोल|बुझा|बदल|रोक|हटा|दे)\s+दो(?![\w\u0900-\u097F])",
        "",
        lowered,
    )
    # Multi-word numbers first
    for word, val in sorted(WORD_NUMBERS.items(), key=lambda kv: len(kv[0]), reverse=True):
        if re.search(rf"(?<![\w\u0900-\u097F]){re.escape(word)}(?![\w\u0900-\u097F])", lowered):
            return val
    return None


def _contains_any(text: str, terms: Tuple[str, ...]) -> bool:
    lowered = text.lower()
    for term in terms:
        if re.search(rf"(?<![\w\u0900-\u097F]){re.escape(term)}(?![\w\u0900-\u097F])", lowered):
            return True
    return False


ROOM_LABELS_BHO = {"bedroom": "बेडरूम", "hall": "हॉल", "kitchen": "किचन"}
ROOM_LABELS_HIN = {"bedroom": "बेडरूम", "hall": "हॉल", "kitchen": "किचन"}
ROOM_LABELS_ENG = {"bedroom": "Bedroom", "hall": "Hall", "kitchen": "Kitchen"}


def _extract_room(text: str) -> str:
    if _contains_any(text, ("hall", "living room", "drawing room", "baithak", "हॉल", "बैठक", "ड्राइंग रूम", "लिविंग रूम")):
        return "hall"
    if _contains_any(text, ("kitchen", "rasoi", "किचन", "रसोई")):
        return "kitchen"
    if _contains_any(text, ("bedroom", "bed room", "master bedroom", "बेडरूम", "बेड रूम")):
        return "bedroom"
    return ""


def _extract_delay(text: str) -> Tuple[Optional[int], str]:
    """Extract '<N> sec/min/hr baad/me/after' delay and return (seconds, remaining_command)."""
    pattern = (
        r"(?:\b(?:after|in)\s+)?"
        r"(\d{1,3})\s*"
        r"(seconds|second|sec|minutes|minute|min|hours|hour|hr|ghante|ghanta|सेकंड|मिनट|घंटा|घंटे)"
        r"(?:\s*(?:ke\s+baad|baad|bad|after|later|me|mein|के\s+बाद|बाद|में))?"
    )
    m = re.search(pattern, text, flags=re.IGNORECASE)
    if not m:
        return None, text
    val = int(m.group(1))
    unit = m.group(2).lower()
    has_connector = bool(
        re.search(
            r"\b(?:baad|bad|after|later|me|mein)\b|बाद|में",
            m.group(0),
            flags=re.IGNORECASE,
        )
        or re.search(r"\b(?:after|in)\s+\d", text, flags=re.IGNORECASE)
    )
    if not has_connector:
        return None, text
    if unit in ("sec", "second", "seconds", "सेकंड"):
        secs = max(2, min(3600, val))
    elif unit in ("hr", "hour", "hours", "ghanta", "ghante", "घंटा", "घंटे"):
        secs = max(60, min(86400, val * 3600))
    else:
        secs = max(10, min(43200, val * 60))
    cleaned = (text[: m.start()] + " " + text[m.end() :]).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return secs, cleaned


DEFAULT_TV_CHANNELS: Dict[str, Tuple[str, int]] = {
    "sony sab": ("Sony Sab", 110),
    "sab tv": ("Sony Sab", 110),
    "सोनी सब": ("Sony Sab", 110),
    "aaj tak": ("Aaj Tak", 501),
    "आज तक": ("Aaj Tak", 501),
    "abp news": ("ABP News", 503),
    "zee news": ("Zee News", 505),
    "ndtv": ("NDTV", 507),
    "star sports": ("Star Sports", 401),
    "स्टार स्पोर्ट्स": ("Star Sports", 401),
    "sony ten": ("Sony Ten", 405),
    "colors": ("Colors", 107),
    "कलर्स": ("Colors", 107),
    "star plus": ("Star Plus", 103),
    "स्टार प्लस": ("Star Plus", 103),
    "zee tv": ("Zee TV", 105),
    "जी टीवी": ("Zee TV", 105),
    "sony tv": ("Sony TV", 109),
    "sony max": ("Sony Max", 301),
    "zee cinema": ("Zee Cinema", 303),
    "bhojpuri cinema": ("Bhojpuri Cinema", 321),
    "भोजपुरी सिनेमा": ("Bhojpuri Cinema", 321),
    "discovery": ("Discovery", 601),
    "cartoon network": ("Cartoon Network", 701),
    "pogo": ("Pogo", 703),
    "9xm": ("9XM", 801),
}


def match_tv_channel(text: str, custom_channels: Optional[Dict[str, Any]] = None) -> Optional[Tuple[str, int]]:
    """Match a spoken TV channel name from custom user map or default channels."""
    merged: Dict[str, Tuple[str, int]] = dict(DEFAULT_TV_CHANNELS)
    if isinstance(custom_channels, dict):
        for k, v in custom_channels.items():
            try:
                num = int(v)
                merged[str(k).strip().lower()] = (str(k).strip(), num)
            except (TypeError, ValueError):
                pass
    lowered = text.lower()
    for alias in sorted(merged.keys(), key=len, reverse=True):
        if re.search(rf"(?<![\w\u0900-\u097F]){re.escape(alias)}(?![\w\u0900-\u097F])", lowered):
            return merged[alias]
    return None


def _detect_tv_app(text: str) -> Optional[str]:
    lower_t = text.lower()
    app_labels = {
        "youtube": "YouTube",
        "netflix": "Netflix",
        "prime": "Prime Video",
        "hotstar": "Hotstar",
        "jiocinema": "JioCinema",
        "spotify": "Spotify",
    }
    for app_name, app_label in app_labels.items():
        if (
            app_name in lower_t
            or ("यूट्यूब" in text and app_name == "youtube")
            or ("जियोसिनेमा" in text and app_name == "jiocinema")
            or ("नेटफ्लिक्स" in text and app_name == "netflix")
            or ("हॉटस्टार" in text and app_name == "hotstar")
            or ("प्राइम" in text and app_name == "prime")
        ):
            return app_label
    return None


def _extract_media_query(text: str) -> str:
    """Extract song/video/show search query for TV / YouTube / OTT commands."""
    q = " " + text + " "
    noise = (
        r"\b(?:smart\s+tv|android\s+tv|tv|youtube|netflix|prime\s+video|prime|hotstar|jiocinema|spotify|pe|par|on|in|me|mein|play|karo|kar|kara|kar\s+da|da|de|do|bajao|baja|chalao|chala|lagao|laga|laga\s+da|sunao|suna|dekhao|search|video|song|songs|gaana|gana|music|movie|show)\b"
        r"|टीवी|यूट्यूब|नेटफ्लिक्स|हॉटस्टार|जियोसिनेमा|प्राइम|स्पॉटीफाई|पे|पर|में|प्ले|करो|कर\s*दा|कर\s*द|बजाओ|बजा\s*दा|बजा|चलाओ|चला\s*दा|चला|लगाओ|लगा\s*दा|लगा|सुनाओ|दिखाओ|गाना|सोंग|वीडियो|मूवी"
    )
    q = re.sub(noise, " ", q, flags=re.IGNORECASE)
    q = re.sub(r"\s+", " ", q).strip(" ,.-?!")
    return q


def _extract_tv_type_text(text: str) -> str:
    """Extract text for TV keyboard typing regardless of prefix or suffix verb order."""
    parts = re.split(
        r"\b(?:type\s+karo|type\s+kar\s*da|type|likho|write)\b|टाइप\s*(?:करो|कर\s*दा)?|लिखो",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )
    if len(parts) < 2:
        return ""
    rhs = parts[1].strip(" :,-")
    if rhs:
        return rhs
    lhs = " " + parts[0] + " "
    noise = (
        r"\b(?:smart\s+tv|android\s+tv|tv|search\s+box|box|search|keyboard|pe|par|on|in|me|mein|ko|ka|ki)\b"
        r"|टीवी|सर्च\s*बॉक्स|बॉक्स|कीबोर्ड|पे|पर|में|को"
    )
    lhs = re.sub(noise, " ", lhs, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", lhs).strip(" :,-?!")


DEVANAGARI_CITIES: Dict[str, str] = {
    "पटना": "Patna", "दिल्ली": "Delhi", "नई दिल्ली": "New Delhi",
    "मुंबई": "Mumbai", "कोलकाता": "Kolkata", "बेंगलुरु": "Bengaluru",
    "बैंगलोर": "Bengaluru", "हैदराबाद": "Hyderabad", "चेन्नई": "Chennai",
    "पुणे": "Pune", "जयपुर": "Jaipur", "लखनऊ": "Lucknow",
    "वाराणसी": "Varanasi", "बनारस": "Varanasi", "गोरखपुर": "Gorakhpur",
    "रांची": "Ranchi", "भोपाल": "Bhopal", "इंदौर": "Indore",
    "सूरत": "Surat", "अहमदाबाद": "Ahmedabad", "प्रयागराज": "Prayagraj",
    "इलाहाबाद": "Prayagraj", "कानपुर": "Kanpur", "आगरा": "Agra",
    "अयोध्या": "Ayodhya", "नोएडा": "Noida", "गुरुग्राम": "Gurugram",
    "चंडीगढ़": "Chandigarh", "शिमला": "Shimla", "मनाली": "Manali",
    "गोवा": "Goa", "गया": "Gaya", "मुजफ्फरपुर": "Muzaffarpur",
    "दरभंगा": "Darbhanga", "भागलपुर": "Bhagalpur", "पूर्णिया": "Purnia",
}


def _normalize_city_name(raw_city: str) -> str:
    c = (raw_city or "").strip(" ,.?!")
    if not c:
        return ""
    if c in DEVANAGARI_CITIES:
        return DEVANAGARI_CITIES[c]
    for dev_k, eng_v in DEVANAGARI_CITIES.items():
        if dev_k in c:
            return eng_v
    return c


def _extract_weather_city(text: str) -> str:
    """Extract optional city/location name from weather or temperature queries."""
    for dev_k, eng_v in DEVANAGARI_CITIES.items():
        if dev_k in text:
            return eng_v

    m = re.search(
        r"(?:\b(?:in|of|at|for)\s+([a-zA-Z\u0900-\u097F][a-zA-Z\u0900-\u097F\s]{1,24}?)(?=\s+(?:today|tomorrow|right|now|currently|ka|ke|ki)\b|[.,?!]|$)"
        r"|\b([a-zA-Z\u0900-\u097F]{3,20})\s+(?:ka|ke|ki|me|mein|par|pe|का|के|की|में)\s+(?:(?:aaj|abhi|kitna|kitni|kaisa|kaisi|kal|आज|अभी|कितना|कितनी|कैसा)\s+)*(?:mausam|weather|barish|rain|temperature|temp|tapman|taapman|garmi|thand|मौसम|बारिश|तापमान|टेंपरेचर|टेम्परेचर|गर्मी|ठंड))",
        text,
        flags=re.IGNORECASE,
    )
    stops = (
        "today", "aaj", "abhi", "kal", "yahan", "bahar", "outside", "tomorrow", "current", "now", "live",
        "what", "is", "the", "tell", "me", "batao", "bata", "btai", "kitna", "kitni", "kaisa", "kaisi", "kya",
        "hai", "ba", "hoga", "hogi", "ka", "ke", "ki", "me", "mein", "par", "pe", "in", "of", "at", "for",
        "mausam", "weather", "barish", "rain", "forecast", "temperature", "temp", "tapman", "taapman", "garmi", "thand",
        "आज", "अभी", "कल", "यहाँ", "बाहर", "क्या", "है", "बा", "होगा", "होगी", "कैसा", "कितना", "कितनी",
        "बताओ", "बता", "का", "के", "की", "में", "पर", "मौसम", "बारिश", "तापमान", "टेंपरेचर", "टेम्परेचर", "गर्मी", "ठंड",
    )
    if m:
        candidate = (m.group(1) or m.group(2) or "").strip()
        for stop in stops:
            candidate = re.sub(rf"(?<![\w\u0900-\u097F]){re.escape(stop)}(?![\w\u0900-\u097F])", "", candidate, flags=re.I).strip()
        candidate = re.sub(r"\s+", " ", candidate).strip(" ,.?!")
        if len(candidate) >= 2:
            return _normalize_city_name(candidate)

    # Fallback: strip weather/question filler words (handles "Delhi temperature", "Goa weather")
    cleaned = " " + text + " "
    for stop in stops:
        cleaned = re.sub(rf"(?<![\w\u0900-\u097F]){re.escape(stop)}(?![\w\u0900-\u097F])", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.?!")
    if 2 <= len(cleaned) <= 25 and not re.search(r"\d", cleaned):
        return _normalize_city_name(cleaned)
    return ""


def parse_intent(raw_text: str, forced_lang: str = "auto", last_device: str = "") -> Dict[str, Any]:
    """Parse trilingual voice command into structured device intent with room context."""
    room = _extract_room(raw_text)
    res = _parse_intent_core(raw_text, forced_lang=forced_lang, last_device=last_device, _allow_delay=True)
    if not res.get("room"):
        res["room"] = room
    return res


def _parse_intent_core(
    raw_text: str,
    forced_lang: str = "auto",
    last_device: str = "",
    _allow_delay: bool = True,
) -> Dict[str, Any]:
    """Core trilingual voice command parser."""
    woke, command_text = has_wake_word(raw_text)
    if not command_text and woke:
        lang = detect_language(raw_text, forced_lang)
        return {
            "raw_text": raw_text,
            "command_text": "",
            "wake_detected": True,
            "language": lang,
            "device": "assistant",
            "action": "wake",
            "params": {},
        }

    text = command_text or raw_text.strip()
    lang = detect_language(raw_text, forced_lang)
    num = extract_number(text)

    # Device keyword detection (including common Chrome hi-IN STT variations & any fan brand)
    fan_terms = (
        "fan", "ceiling fan", "table fan", "pedestal fan", "stand fan", "smart fan",
        "ceiling", "atomberg", "orient", "crompton", "havells", "usha", "luminous",
        "pankha", "pankhaa", "breeze", "swing", "oscillate", "reverse",
        "पंखा", "पंख", "फैन", "फेन", "सीलिंग फैन", "टेबल फैन", "पंखवा", "हवा", "बयार", "स्विंग", "रिवर्स",
    )
    led_terms = (
        "led", "fan light", "fan led", "batti", "light", "lights", "bulb", "tubelight", "tube light", "lamp",
        "लाइट", "बत्ती", "एलईडी", "बल्ब", "ट्यूबलाइट", "रोशनी", "रौशनी",
    )
    light_colors = {
        "warm": "warm", "वॉर्म": "warm", "pila": "warm",
        "cool": "cool", "कूल": "cool",
        "daylight": "daylight", "white": "white", "safed": "white", "सफेद": "white",
        "red": "red", "laal": "red", "lal": "red", "लाल": "red",
        "blue": "blue", "neela": "blue", "nila": "blue", "नीला": "blue",
        "green": "green", "hara": "green", "हरा": "green",
        "yellow": "yellow", "peela": "yellow", "पीला": "yellow",
        "purple": "purple", "baingani": "purple", "बैंगनी": "purple",
        "pink": "pink", "gulabi": "pink", "गुलाबी": "pink",
        "orange": "orange", "narangi": "orange", "नारंगी": "orange",
    }
    ac_terms = (
        "ac", "a.c", "a c", "air conditioner", "aircon", "temp", "temperature",
        "degree", "cooling", "aisi", "एसी", "ऐसी", "ए सी", "ए.सी", "तापमान", "डिग्री", "कूलिंग",
    )
    tv_terms = (
        "tv", "t.v", "t v", "television", "smart tv", "android tv", "channel",
        "youtube", "netflix", "prime", "hotstar", "jiocinema", "spotify",
        "volume", "awaaz", "awaz", "mute", "unmute", "pause", "play",
        "टीवी", "टी वी", "टी.वी", "टीबी", "टेलीविजन", "टेलिविजन", "चैनल",
        "आवाज", "वॉल्यूम", "म्यूट", "यूट्यूब", "नेटफ्लिक्स", "हॉटस्टार", "प्राइम", "जियोसिनेमा",
    )
    plug_terms = (
        "plug", "smart plug", "geyser", "gyser", "gizer", "motor", "water motor",
        "pump", "cooler", "socket",
        "प्लग", "स्मार्ट प्लग", "गीजर", "गीज़र", "मोटर", "पंप", "कूलर", "सॉकेट",
    )
    all_terms = (
        "all", "everything", "sab", "sabhi", "sab kuch", "sabh", "sagri", "sagre",
        "सब", "सभी", "सभ", "सगरी", "सगरे", "सब कुछ",
    )

    is_fan = _contains_any(text, fan_terms)
    is_led = _contains_any(text, led_terms)
    is_ac = _contains_any(text, ac_terms)
    is_tv = _contains_any(text, tv_terms)
    is_plug = _contains_any(text, plug_terms)
    is_all = _contains_any(text, all_terms)

    # Action keywords (English + Hindi + Bhojpuri)
    on_terms = (
        "on", "turn on", "switch on", "power on", "start", "enable", "open",
        "chalu", "chalao", "chala", "chala da", "chalu kar", "chalu karo", "chalu kara",
        "on kar", "on karo", "on kara", "on kar da", "laga", "laga da", "lagao",
        "jala", "jalao", "jala da", "bar", "bar da", "khol", "kholo", "khol da",
        "ऑन", "चालू", "चला", "चलाओ", "चला द", "चला दा",
        "लगा", "लगा द", "लगा दा", "लगाओ",
        "जला", "जलाओ", "जला द", "जला दा", "बार", "बार द", "बार दा", "खोल", "खोलो", "खोल द", "खोल दा",
    )
    off_terms = (
        "off", "turn off", "switch off", "power off", "stop", "disable", "close",
        "band", "band kar", "band karo", "band kara", "band kar da", "band kardi",
        "off kar", "off karo", "off kara", "off kar da",
        "bujha", "bujhao", "bujha da", "buta", "butao", "buta da", "suta", "suta da",
        "बंद", "ऑफ", "बुझा", "बुझाओ", "बुझा द", "बुझा दा", "बुता", "बुता द", "बुता दा", "सुता", "सुता द", "सुता दा",
    )
    up_terms = (
        "increase", "up", "high", "higher", "fast", "faster", "max", "maximum", "full",
        "tez", "tej", "badha", "badhao", "badha da", "badhai", "upar", "zyada", "jyada",
        "तेज", "बढ़ा", "बढ़ाओ", "बढ़ा द", "बढ़ा दा", "ज्यादा", "ऊपर", "फुल", "मैक्स", "बढ़ा", "बढ़ा द", "बढ़ा दा",
    )
    down_terms = (
        "decrease", "down", "low", "lower", "slow", "slower", "min", "minimum",
        "kam", "dhima", "dheema", "dheere", "dhire", "ghata", "ghatao", "ghata da",
        "niche", "kam kar", "kam karo", "kam kara", "kam kar da",
        "कम", "धीमा", "धीरे", "घटा", "घटाओ", "घटा द", "घटा दा", "नीचे", "स्लो",
    )
    sleep_terms = ("sleep", "night mode", "night", "sone", "sut", "sute", "नींद", "स्लीप", "नाइट")
    timer_terms = ("timer", "alarm", "reminder", "ghanta", "ghante", "minute", "minutes", "min", "second", "seconds", "sec", "टाइमर", "अलार्म", "घंटा", "घंटे", "मिनट", "सेकंड")
    mute_terms = ("mute", "chup", "shant", "म्यूट", "चुप", "शांत")
    unmute_terms = ("unmute", "bol", "आवाज चालू", "अनम्यूट")
    status_terms = (
        "status", "state", "haal", "check", "batao", "bata", "btai", "kitna", "chal raha",
        "chalat ba", "chalu hai", "chalu ba", "स्टेटस", "बता", "बताओ", "कितना", "चालू बा", "चलत बा",
    )
    greet_terms = (
        "hello", "hi", "namaste", "pranam", "pranaam", "good morning", "good evening",
        "ka haal ba", "kaisan", "kaise ho", "how are you", "who are you", "kaun ho",
        "नमस्ते", "प्रणाम", "का हाल बा", "कइसन", "कैसे हो", "कौन हो",
    )
    time_terms = ("time", "samay", "baje", "baja", "समय", "टाइम", "बजे", "बजा")

    has_on = _contains_any(text, on_terms)
    has_off = _contains_any(text, off_terms)
    has_up = _contains_any(text, up_terms)
    has_down = _contains_any(text, down_terms)
    has_sleep = _contains_any(text, sleep_terms)
    has_timer = _contains_any(text, timer_terms)
    has_swing = _contains_any(text, ("swing", "oscillate", "rotate", "ghuma", "ghoom", "घुमा", "स्विंग", "रोटेट"))
    has_reverse = _contains_any(text, ("reverse", "ulta", "उल्टा", "रिवर्स"))
    has_mute = _contains_any(text, mute_terms)
    has_unmute = _contains_any(text, unmute_terms)
    has_status = _contains_any(text, status_terms)
    has_greet = _contains_any(text, greet_terms)
    has_time = _contains_any(text, time_terms)

    # 0.1 Persistent Voice Reply Language Switch ("Bhojpuri me jawab do", "Speak in English", "Auto language")
    has_lang_cue = _contains_any(
        text,
        ("bolo", "jawab", "jawad", "baat", "reply", "speak", "talk", "language", "bhasha", "sirf", "only", "mode", "always", "hamesha", "बोलो", "बोला", "जवाब", "बात", "भाषा", "सिर्फ", "हमेशा", "मोड"),
    )
    if _contains_any(text, ("auto language", "auto mode", "auto reply", "sab bhasha", "all languages", "ऑटो भाषा", "ऑटो मोड")):
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": detect_language(raw_text, "auto"),
            "device": "assistant",
            "action": "set_language",
            "params": {"reply_lang": "auto"},
        }
    if has_lang_cue or _contains_any(text, ("bhojpuri me", "hindi me", "english me", "in bhojpuri", "in hindi", "in english", "भोजपुरी में", "हिंदी में", "हिन्दी में", "इंग्लिश में", "अंग्रेजी में")):
        if _contains_any(text, ("bhojpuri", "भोजपुरी")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": "bhojpuri",
                "device": "assistant",
                "action": "set_language",
                "params": {"reply_lang": "bhojpuri"},
            }
        if _contains_any(text, ("hindi", "हिंदी", "हिन्दी")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": "hindi",
                "device": "assistant",
                "action": "set_language",
                "params": {"reply_lang": "hindi"},
            }
        if _contains_any(text, ("english", "अंग्रेजी", "इंग्लिश")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": "english",
                "device": "assistant",
                "action": "set_language",
                "params": {"reply_lang": "english"},
            }

    # 0. Smart Scenes (1 command -> multiple appliances)
    scene_map = {
        "movie": ("movie mode", "movie night", "cinema mode", "film mode", "मूवी मोड", "फिल्म मोड", "सिनेमा मोड"),
        "good_night": ("good night", "sone chale", "sute chal", "शुभ रात्रि", "गुड नाइट"),
        "good_morning": ("good morning", "morning mode", "subah ho gayi", "सुप्रभात", "गुड मॉर्निंग", "मॉर्निंग मोड"),
        "party": ("party mode", "party time", "पार्टी मोड"),
    }

    # 0.25 Delayed Device Action ("10 second baad pankha band kar da", "15 min me geyser off")
    has_timer_word = _contains_any(text, ("timer", "alarm", "टाइमर", "अलार्म"))
    has_baad_word = _contains_any(text, ("baad", "bad", "after", "later", "बाद"))
    if _allow_delay and (not has_timer_word or has_baad_word):
        delay_secs, rem_cmd = _extract_delay(text)
        if delay_secs is not None and rem_cmd:
            inner = _parse_intent_core(rem_cmd, forced_lang=lang, last_device=last_device, _allow_delay=False)
            if inner["device"] in ("fan", "light", "ac", "tv", "plug", "all", "scene") and inner["action"] not in ("unknown", "status"):
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "delayed",
                    "action": "schedule",
                    "params": {
                        "seconds": delay_secs,
                        "target_device": inner["device"],
                        "target_action": inner["action"],
                        "target_params": inner.get("params", {}),
                        "room": _extract_room(raw_text) or inner.get("room", ""),
                        "label": inner.get("command_text", rem_cmd)[:60],
                    },
                }

    for s_key, s_phrases in scene_map.items():
        if _contains_any(text, s_phrases):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "scene",
                "action": s_key,
                "params": {},
            }

    # 0.5 General Countdown Timer / Alarm (when not targeting Fan, AC, or Plug)
    if has_timer and not is_fan and not is_ac and not is_tv and not is_led and not is_plug:
        if has_off or _contains_any(text, ("cancel", "hatao", "hata da", "हटाओ", "कैंसल")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "timer",
                "action": "cancel",
                "params": {},
            }
        val = num if num is not None else 1
        if _contains_any(text, ("second", "seconds", "sec", "सेकंड")):
            secs = max(5, min(3600, val))
        elif _contains_any(text, ("hour", "hours", "ghanta", "ghante", "घंटा", "घंटे")):
            secs = max(60, min(86400, val * 3600))
        else:
            secs = max(10, min(43200, val * 60))
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": lang,
            "device": "timer",
            "action": "start",
            "params": {"seconds": secs, "label": text[:60]},
        }

    # 1. ALL devices command (ignore when a named TV channel like "Sony Sab" is matched)
    if is_all and (has_on or has_off) and not match_tv_channel(text):
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": lang,
            "device": "all",
            "action": "off" if has_off else "on",
            "params": {},
        }

    # 2. Fan LED Light (explicitly "fan light/led") vs Dedicated Room Smart Light
    if is_led and not is_ac and not is_tv:
        if is_fan or _contains_any(text, ("fan light", "fan led", "led")):
            if num is not None and ("bright" in text.lower() or "ब्राइट" in text or num >= 10):
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "fan",
                    "action": "led_brightness",
                    "params": {"brightness": max(10, min(100, num))},
                }
            if has_off:
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "fan",
                    "action": "led_off",
                    "params": {},
                }
            if has_on or not has_status:
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "fan",
                    "action": "led_on",
                    "params": {},
                }

        # Dedicated Room Light / Smart Bulb
        for c_word, c_val in light_colors.items():
            if _contains_any(text, (c_word,)):
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "light",
                    "action": "set_color",
                    "params": {"color": c_val},
                }
        if has_off:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "light",
                "action": "off",
                "params": {},
            }
        if num is not None and 1 <= num <= 100:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "light",
                "action": "set_brightness",
                "params": {"brightness": max(10, min(100, num))},
            }
        if _contains_any(text, ("dim", "कम", "धीमा", "मद्धम")) or has_down:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "light",
                "action": "brightness_down",
                "params": {"delta": -20},
            }
        if has_up:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "light",
                "action": "brightness_up",
                "params": {"delta": 20},
            }
        if has_status:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "light",
                "action": "status",
                "params": {},
            }
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": lang,
            "device": "light",
            "action": "on",
            "params": {},
        }

    # 2.8 Location Weather & Outside Temperature (check before AC so "<City> ka temperature" works!)
    weather_only_terms = ("weather", "mausam", "barish", "rain", "forecast", "dhoop", "thand", "garmi", "मौसम", "बारिश", "धूप", "ठंड", "गर्मी")
    temp_query_terms = ("temperature", "temp", "tapman", "taapman", "तापमान", "टेंपरेचर", "टेम्परेचर")
    explicit_ac_hw = _contains_any(text, ("ac", "a.c", "a c", "air conditioner", "aircon", "aisi", "एसी", "ऐसी", "ए सी", "ए.सी"))
    if not (is_fan or is_tv or is_led or is_plug or explicit_ac_hw):
        if _contains_any(text, weather_only_terms) or (
            _contains_any(text, temp_query_terms) and num is None and not has_up and not has_down and not has_on and not has_off
        ):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "assistant",
                "action": "weather",
                "params": {"city": _extract_weather_city(text)},
            }

    # 3. AC Control
    if is_ac:
        if has_swing:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "ac",
                "action": "swing_off" if has_off else "swing_on",
                "params": {},
            }
        if has_timer:
            hrs = 0 if (has_off or num == 0) else (num if num is not None else 1)
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "ac",
                "action": "set_timer",
                "params": {"hours": hrs},
            }
        if has_off:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "ac",
                "action": "off",
                "params": {},
            }
        if num is not None:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "ac",
                "action": "set_temp",
                "params": {"temperature": max(16, min(30, num))},
            }
        if has_up or ("warm" in text.lower() or "garam" in text.lower() or "गर्म" in text):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "ac",
                "action": "temp_up",
                "params": {"delta": 1},
            }
        if has_down or ("cool" in text.lower() or "thanda" in text.lower() or "ठंडा" in text):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "ac",
                "action": "temp_down",
                "params": {"delta": -1},
            }
        if has_sleep:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "ac",
                "action": "set_mode",
                "params": {"mode": "sleep"},
            }
        if has_on:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "ac",
                "action": "on",
                "params": {},
            }
        if has_status:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "ac",
                "action": "status",
                "params": {},
            }

    # 3.5 Smart Plug / Geyser / Water Motor Control
    if is_plug and not is_ac and not is_tv:
        if has_timer and num is not None and not has_off:
            if _contains_any(text, ("second", "seconds", "sec", "सेकंड")):
                secs = max(5, min(3600, num))
            elif _contains_any(text, ("hour", "hours", "ghanta", "ghante", "घंटा", "घंटे")):
                secs = max(60, min(86400, num * 3600))
            else:
                secs = max(10, min(43200, num * 60))
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "delayed",
                "action": "schedule",
                "params": {
                    "seconds": secs,
                    "target_device": "plug",
                    "target_action": "off",
                    "target_params": {},
                    "ensure_on": True,
                    "room": _extract_room(raw_text),
                    "label": "Plug Auto-Off",
                },
            }
        if has_off:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "plug",
                "action": "off",
                "params": {},
            }
        if has_on:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "plug",
                "action": "on",
                "params": {},
            }
        if has_status:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "plug",
                "action": "status",
                "params": {},
            }

    # 4. TV Control (also triggered if a named TV channel is spoken without the word "TV")
    matched_ch = match_tv_channel(text) if (not is_fan and not is_ac and not is_led and not is_plug) else None
    if is_tv or matched_ch:
        lower_t = text.lower()
        if _contains_any(text, ("unlock", "lock khol", "lock hata", "kids lock off", "अनलॉक", "लॉक खोल")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "unlock",
                "params": {},
            }
        if _contains_any(text, ("lock", "kids lock", "child lock", "screen lock", "लॉक", "किड्स लॉक")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "lock",
                "params": {},
            }
        if _contains_any(text, ("type", "likho", "write", "टाइप", "लिखो")):
            typed_val = _extract_tv_type_text(text)
            if typed_val:
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "tv",
                    "action": "type_text",
                    "params": {"text": typed_val},
                }
        if matched_ch:
            ch_label, ch_num = matched_ch
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "set_channel",
                "params": {"channel": ch_num, "channel_name": ch_label},
            }
        target_app = _detect_tv_app(text)
        if target_app and has_off:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "off",
                "params": {},
            }
        base_media_cues = (
            "play", "bajao", "baja", "baja da", "chalao", "chala", "chala da", "sunao", "suna", "dekhao", "search",
            "song", "gana", "gaana", "video", "बजाओ", "बजा", "चलाओ", "सुनाओ", "दिखाओ", "प्ले", "गाना", "सोंग", "वीडियो",
        )
        ott_extra_cues = ("lagao", "laga", "laga da", "लगाओ", "लगा", "लगा द", "लगा दा")
        has_media_cue = _contains_any(text, base_media_cues) or (bool(target_app) and _contains_any(text, ott_extra_cues))
        if has_media_cue and not _contains_any(text, ("channel", "चैनल")):
            media_q = _extract_media_query(text)
            if len(media_q) >= 2 and media_q.lower() not in ("on", "off", "tv", "youtube", "netflix", "prime", "hotstar", "jiocinema", "spotify", "khol", "kholo"):
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "tv",
                    "action": "play_media",
                    "params": {"query": media_q, "app": target_app or "YouTube"},
                }
        if target_app:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "open_app",
                "params": {"app": target_app},
            }
        if _contains_any(text, ("pause", "play", "ruko", "rok", "रोको", "पॉज", "प्ले")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "play_pause",
                "params": {},
            }
        if _contains_any(text, ("home", "main screen", "होम")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "home",
                "params": {},
            }
        if _contains_any(text, ("back", "piche", "वापस", "बैक", "पीछे")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "back",
                "params": {},
            }
        if has_unmute:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "unmute",
                "params": {},
            }
        if has_mute or ("awaaz band" in lower_t or "awaz band" in lower_t or "आवाज बंद" in text):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "mute",
                "params": {},
            }
        if _contains_any(text, ("volume", "awaaz", "awaz", "sound", "आवाज", "वॉल्यूम")):
            if has_up:
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "tv",
                    "action": "volume_up",
                    "params": {"delta": 5},
                }
            if has_down:
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "tv",
                    "action": "volume_down",
                    "params": {"delta": -5},
                }
            if num is not None:
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "tv",
                    "action": "set_volume",
                    "params": {"volume": max(0, min(100, num))},
                }
        if _contains_any(text, ("channel", "चैनल")):
            if num is not None:
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "tv",
                    "action": "set_channel",
                    "params": {"channel": max(1, num)},
                }
            if has_down or _contains_any(text, ("prev", "previous", "pichla", "पिछला")):
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "tv",
                    "action": "channel_down",
                    "params": {},
                }
            if has_up or _contains_any(text, ("next", "agla", "aage", "change", "badlo", "badal", "badal da", "dusra", "अगला", "बदलो", "बदल", "बदल द", "बदल दा", "बदला", "चेंज", "दूसरा")):
                return {
                    "raw_text": raw_text,
                    "command_text": text,
                    "wake_detected": woke,
                    "language": lang,
                    "device": "tv",
                    "action": "channel_up",
                    "params": {},
                }
        if has_off:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "off",
                "params": {},
            }
        if has_on:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "on",
                "params": {},
            }
        if has_status:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "tv",
                "action": "status",
                "params": {},
            }

    # 4.5 Entertainment, Weather, Date & Math (check before bare-number Fan speeds like "ek joke sunao")
    if not (is_fan or is_ac or is_tv or is_led or is_plug):
        if _contains_any(text, ("weather", "mausam", "barish", "rain", "forecast", "dhoop", "thand", "मौसम", "बारिश", "धूप", "ठंड")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "assistant",
                "action": "weather",
                "params": {"city": _extract_weather_city(text)},
            }
        if _contains_any(text, ("joke", "jokes", "chutkula", "chutkule", "hasao", "hansi", "comedy", "funny", "जोक", "चुटकुला", "चुटकुले", "हंसाओ", "मजाक", "कॉमेडी")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "assistant",
                "action": "joke",
                "params": {},
            }
        if _contains_any(text, ("shayari", "shayeri", "sher", "poetry", "kavita", "poem", "शायरी", "शेर", "कविता")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "assistant",
                "action": "shayari",
                "params": {},
            }
        if _contains_any(text, ("date", "tarikh", "tareekh", "aaj ka din", "kaun sa din", "kaun din", "kaun sa din ba", "kaun din ba", "kawan din", "day today", "today date", "तारीख", "आज कौन सा दिन", "आज कौन दिन", "कौन दिन", "कवन दिन", "आज का दिन")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "assistant",
                "action": "date",
                "params": {},
            }
        if re.search(
            r"\d+(?:\.\d+)?\s*(?:\+|\-|\*|x|×|\/|divided by|plus|jod|minus|ghata|ghatana|into|guna|gunaa|bhaag|bhag|bhaga|गुणा|जोड़|घटाना|घटा|भाग|भागा)\s*\d+(?:\.\d+)?",
            text,
            flags=re.IGNORECASE,
        ):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "assistant",
                "action": "math",
                "params": {"expr": text},
            }

    # 5. Universal Smart Fan Control (any brand + all activities)
    has_speed_word = _contains_any(text, ("speed", "gati", "रफ्तार", "स्पीड"))
    if is_fan or has_speed_word or (not is_plug and (has_sleep or has_timer or has_swing or has_reverse or (num is not None and 1 <= num <= 6 and not is_ac and not is_tv))):
        if has_swing:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "swing_off" if has_off else "swing_on",
                "params": {},
            }
        if has_reverse:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "reverse_off" if has_off else "reverse_on",
                "params": {},
            }
        if has_timer:
            if has_off or num == 0:
                timer_code = 0
                hours_label = 0
            elif num in (1, 2, 3):
                timer_code = num
                hours_label = num
            elif num is not None and num >= 4:
                timer_code = 4  # Atomberg timer=4 represents 6 hours
                hours_label = 6
            else:
                timer_code = 1
                hours_label = 1
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "set_timer",
                "params": {"timer": timer_code, "hours": hours_label},
            }
        if has_sleep:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "sleep_off" if has_off else "sleep_on",
                "params": {},
            }
        if has_off:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "off",
                "params": {},
            }
        if num is not None and ("%" in text or "percent" in text.lower() or "प्रतिशत" in text) and 1 <= num <= 100:
            spd = max(1, min(6, round(num * 6 / 100)))
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "set_speed",
                "params": {"speed": spd, "percent": num},
            }
        if num is not None and (1 <= num <= 6 or is_fan or has_speed_word):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "set_speed",
                "params": {"speed": max(1, min(6, num))},
            }
        if _contains_any(text, ("medium", "normal", "mid", "मीडियम", "नॉर्मल")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "set_speed",
                "params": {"speed": 3},
            }
        if _contains_any(text, ("full", "max", "maximum", "फुल", "मैक्स")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "set_speed",
                "params": {"speed": 6},
            }
        if has_up:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "speed_up",
                "params": {"delta": 1},
            }
        if has_down:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "speed_down",
                "params": {"delta": -1},
            }
        if has_on:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "on",
                "params": {},
            }
        if has_status:
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "fan",
                "action": "status",
                "params": {},
            }

    # 5.8 Room Navigation before bare-action fallback ("हॉल में चला", "बेडरूम में चला दा", "hall me chalo")
    nav_room = _extract_room(raw_text)
    if nav_room and not (is_fan or is_led or is_ac or is_tv or is_plug or is_all):
        if _contains_any(text, ("chalo", "chala", "chala da", "ja", "jao", "aao", "switch", "select", "enter", "चलो", "चला", "चला दा", "जा", "जाओ", "सेलेक्ट", "स्विच")):
            return {
                "raw_text": raw_text,
                "command_text": text,
                "wake_detected": woke,
                "language": lang,
                "device": "room",
                "action": "select",
                "params": {"room": nav_room},
                "room": nav_room,
            }

    # 6. Context & Bare-Action Fallbacks (so Billa understands natural short commands!)
    if num is not None and 16 <= num <= 30 and not is_tv and not is_fan:
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": lang,
            "device": "ac",
            "action": "set_temp",
            "params": {"temperature": num},
        }

    if has_up or has_down or has_on or has_off:
        ctx_dev = last_device if last_device in ("fan", "light", "ac", "tv", "plug") else "fan"
        if (has_up or has_down) and ctx_dev == "plug":
            ctx_dev = "fan"
        if has_off:
            ctx_act, ctx_params = "off", {}
        elif has_on:
            ctx_act, ctx_params = "on", {}
        elif has_up:
            if ctx_dev == "tv":
                ctx_act, ctx_params = "volume_up", {"delta": 5}
            elif ctx_dev == "ac":
                ctx_act, ctx_params = "temp_up", {"delta": 1}
            elif ctx_dev == "light":
                ctx_act, ctx_params = "brightness_up", {"delta": 20}
            else:
                ctx_act, ctx_params = "speed_up", {"delta": 1}
        else:
            if ctx_dev == "tv":
                ctx_act, ctx_params = "volume_down", {"delta": -5}
            elif ctx_dev == "ac":
                ctx_act, ctx_params = "temp_down", {"delta": -1}
            elif ctx_dev == "light":
                ctx_act, ctx_params = "brightness_down", {"delta": -20}
            else:
                ctx_act, ctx_params = "speed_down", {"delta": -1}
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": lang,
            "device": ctx_dev,
            "action": ctx_act,
            "params": ctx_params,
            "_bare_fallback": True,
        }

    # 7. General Assistant Intents + Room Switch
    is_general_q = _contains_any(
        text,
        ("bare me", "baare me", "about", "kya hai", "kya hota", "what is", "who is", "where is", "kahan", "kab", "kyon", "why", "kaise", "क्या है", "कहां", "कब", "क्यों", "बारे में"),
    )
    if has_status and not is_general_q:
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": lang,
            "device": "all",
            "action": "status",
            "params": {},
        }
    if has_time:
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": lang,
            "device": "assistant",
            "action": "time",
            "params": {},
        }
    if has_greet:
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": lang,
            "device": "assistant",
            "action": "greet",
            "params": {},
        }
    room_only = _extract_room(raw_text)
    if room_only:
        return {
            "raw_text": raw_text,
            "command_text": text,
            "wake_detected": woke,
            "language": lang,
            "device": "room",
            "action": "select",
            "params": {"room": room_only},
            "room": room_only,
        }

    return {
        "raw_text": raw_text,
        "command_text": text,
        "wake_detected": woke,
        "language": lang,
        "device": "assistant",
        "action": "unknown",
        "params": {},
    }


def parse_best_intent(
    candidates: List[str],
    forced_lang: str = "auto",
    last_device: str = "",
) -> Dict[str, Any]:
    """Evaluate STT alternatives and return the best actionable intent."""
    cleaned = [c.strip() for c in (candidates or []) if c and c.strip()]
    if not cleaned:
        return parse_intent("", forced_lang=forced_lang, last_device=last_device)

    best = parse_intent(cleaned[0], forced_lang=forced_lang, last_device=last_device)
    if best.get("action") not in ("unknown", "wake"):
        # Check if STT alternatives contain the Bhojpuri variant of the command (e.g. "कर दो" #1 vs "कर द" #2)
        if forced_lang == "auto" and best.get("language") != "bhojpuri":
            for alt in cleaned[1:]:
                alt_cand = parse_intent(alt, forced_lang=forced_lang, last_device=last_device)
                if alt_cand.get("language") == "bhojpuri" and alt_cand.get("action") not in ("unknown", "wake"):
                    best["language"] = "bhojpuri"
                    break
        return best

    for alt in cleaned[1:]:
        candidate = parse_intent(alt, forced_lang=forced_lang, last_device=last_device)
        if candidate.get("action") not in ("unknown", "wake"):
            if forced_lang == "auto" and best.get("language") == "bhojpuri":
                candidate["language"] = "bhojpuri"
            return candidate
        if best.get("action") == "unknown" and candidate.get("action") == "wake":
            best = candidate

    return best


def build_reply(intent: Dict[str, Any], states: Dict[str, Any], extra: Optional[Dict[str, Any]] = None) -> Tuple[str, str]:
    """Generate natural reply text and speech locale ('hi-IN' or 'en-IN')."""
    lang = intent.get("language", "hindi")
    dev = intent.get("device")
    act = intent.get("action")
    params = intent.get("params", {})
    extra = extra or {}

    tts_lang = "en-IN" if lang == "english" else "hi-IN"

    fan = states.get("fan", {})
    ac = states.get("ac", {})
    tv = states.get("tv", {})

    if extra.get("offline_error"):
        if lang == "bhojpuri":
            return "मालिक, पंखा अभी Wi-Fi से ऑफलाइन बा (503). एक बेर स्विच आ Wi-Fi चेक कर लीं।", tts_lang
        if lang == "hindi":
            return "पंखा अभी Wi-Fi से ऑफलाइन है (503). कृपया पंखे का स्विच और Wi-Fi कनेक्शन चेक करें।", tts_lang
        return "Your smart fan appears offline on Wi-Fi right now (503). Please check its switch and Wi-Fi connection.", tts_lang

    if extra.get("fan_error"):
        err = extra["fan_error"]
        if lang == "bhojpuri":
            return f"मालिक, पंखा कंट्रोल में दिक्कत आइल: {err}", tts_lang
        if lang == "hindi":
            return f"पंखा कंट्रोल में दिक्कत आई: {err}", tts_lang
        return f"Fan control error: {err}", tts_lang

    if extra.get("tv_error"):
        err = extra["tv_error"]
        if lang == "bhojpuri":
            return f"मालिक, Android TV से कनेक्ट ना हो पाइल: {err}", tts_lang
        if lang == "hindi":
            return f"Android TV से कनेक्ट नहीं हो पाया: {err}", tts_lang
        return f"Could not reach Android TV: {err}", tts_lang

    if extra.get("ac_error"):
        err = extra["ac_error"]
        if lang == "bhojpuri":
            return f"मालिक, AC ब्रिज में दिक्कत आइल: {err}", tts_lang
        if lang == "hindi":
            return f"AC कंट्रोल में दिक्कत आई: {err}", tts_lang
        return f"AC bridge error: {err}", tts_lang

    if extra.get("light_error"):
        err = extra["light_error"]
        if lang == "bhojpuri":
            return f"मालिक, लाइट कंट्रोल में दिक्कत आइल: {err}", tts_lang
        if lang == "hindi":
            return f"लाइट कंट्रोल में दिक्कत आई: {err}", tts_lang
        return f"Light control error: {err}", tts_lang

    if extra.get("plug_error"):
        err = extra["plug_error"]
        if lang == "bhojpuri":
            return f"मालिक, स्मार्ट प्लग / गीजर कंट्रोल में दिक्कत आइल: {err}", tts_lang
        if lang == "hindi":
            return f"स्मार्ट प्लग / गीज़र कंट्रोल में दिक्कत आई: {err}", tts_lang
        return f"Smart plug error: {err}", tts_lang

    if extra.get("tv_locked") and dev not in ("all", "scene"):
        if lang == "bhojpuri":
            return "मालिक, TV पर Kids Lock चालू बा! पहले 'TV unlock kar da' बोल के लॉक खोलीं।", tts_lang
        if lang == "hindi":
            return "टीवी पर किड्स लॉक चालू है। कृपया पहले टीवी अनलॉक करें।", tts_lang
        return "TV is locked by Kids Lock. Say 'unlock TV' first.", tts_lang

    if extra.get("already_on") or extra.get("already_off"):
        dev_names = {
            "fan": ("पंखा", "पंखा", "Smart fan"),
            "light": ("लाइट", "लाइट", "Room light"),
            "plug": ("स्मार्ट प्लग / गीजर", "स्मार्ट प्लग / गीज़र", "Smart plug"),
            "ac": ("AC", "एसी", "AC"),
            "tv": ("TV", "टीवी", "TV"),
        }
        bho_n, hin_n, eng_n = dev_names.get(dev or "", ("डिवाइस", "डिवाइस", "Device"))
        if extra.get("already_on"):
            if lang == "bhojpuri":
                return f"मालिक, {bho_n} पहिले से ही चालू बा!", tts_lang
            if lang == "hindi":
                return f"जी, {hin_n} पहले से ही चालू है।", tts_lang
            return f"{eng_n} is already ON.", tts_lang
        if lang == "bhojpuri":
            return f"मालिक, {bho_n} पहिले से ही बंद बा!", tts_lang
        if lang == "hindi":
            return f"जी, {hin_n} पहले से ही बंद है।", tts_lang
        return f"{eng_n} is already OFF.", tts_lang

    if extra.get("brain_reply"):
        base_r = str(extra["brain_reply"])
        if extra.get("tv_locked"):
            note = " (TV Kids Lock se band raha)" if lang != "english" else " (TV kept OFF due to Kids Lock)"
            return base_r + note, tts_lang
        return base_r, tts_lang

    light = states.get("light", {})
    plug = states.get("plug", {})

    if dev == "room":
        r_key = str(params.get("room", intent.get("room", "bedroom")))
        if lang == "bhojpuri":
            return f"ठीक बा मालिक! अब {ROOM_LABELS_BHO.get(r_key, r_key)} के डिवाइस चुन लेहनी।", tts_lang
        if lang == "hindi":
            return f"ठीक है, अब {ROOM_LABELS_HIN.get(r_key, r_key)} रूम सक्रिय है।", tts_lang
        return f"Switched active room to {ROOM_LABELS_ENG.get(r_key, r_key)}.", tts_lang

    if dev == "delayed":
        secs = int(params.get("seconds", 10))
        t_dev = params.get("target_device", "device")
        t_act = params.get("target_action", "off")
        if secs >= 3600:
            dur_txt = f"{secs // 3600}h"
        elif secs >= 60:
            dur_txt = f"{secs // 60}m"
        else:
            dur_txt = f"{secs}s"
        if lang == "bhojpuri":
            return f"ठीक बा मालिक! {dur_txt} बाद {t_dev} {t_act} कर देम।", tts_lang
        if lang == "hindi":
            return f"ठीक है, {dur_txt} बाद {t_dev} को {t_act} कर दिया जाएगा।", tts_lang
        return f"Scheduled {t_dev} {t_act} in {dur_txt}.", tts_lang

    if dev == "plug":
        p_name = plug.get("name", "Smart Plug / Geyser")
        if act == "on":
            if lang == "bhojpuri":
                return f"हाँ मालिक! {p_name} चालू कर देहनी।", tts_lang
            if lang == "hindi":
                return f"जी, {p_name} चालू कर दिया है।", tts_lang
            return f"{p_name} turned ON.", tts_lang
        if act == "off":
            if lang == "bhojpuri":
                return f"ठीक बा मालिक, {p_name} बंद कर देहनी।", tts_lang
            if lang == "hindi":
                return f"ठीक है, {p_name} बंद कर दिया है।", tts_lang
            return f"{p_name} turned OFF.", tts_lang
        if act == "status":
            if lang == "bhojpuri":
                return f"{p_name} अभी {'चालू बा' if plug.get('power') else 'बंद बा'}।", tts_lang
            if lang == "hindi":
                return f"{p_name} अभी {'चालू है' if plug.get('power') else 'बंद है'}।", tts_lang
            return f"{p_name} is {'ON' if plug.get('power') else 'OFF'}.", tts_lang

    if dev == "scene":
        scene_labels = {
            "movie": ("मूवी मोड लगा देहनी मालिक! लाइट धीमा आ TV आ AC चालू बा।", "मूवी मोड चालू कर दिया है! लाइट डिम करके टीवी और एसी ऑन कर दिए हैं।", "Movie mode activated! Lights dimmed, TV and AC turned ON."),
            "good_night": ("शुभ रात्रि मालिक! लाइट आ TV बंद, पंखा स्लीप मोड में आ AC चालू बा।", "शुभ रात्रि! लाइट और टीवी बंद करके पंखा और एसी स्लीप मोड पर कर दिए हैं।", "Good night! Lights and TV off, fan and AC set for sleep."),
            "good_morning": ("सुप्रभात मालिक! लाइट बार देहनी, पंखा-AC बंद आ TV चालू बा।", "सुप्रभात! लाइट चालू कर दी है और पंखा-एसी बंद कर दिए हैं।", "Good morning! Lights are ON and TV is ready."),
            "party": ("पार्टी मोड चालू बा मालिक! रंगीन लाइट आ TV सेट कर देहनी।", "पार्टी मोड चालू कर दिया है! लाइट और टीवी तैयार हैं।", "Party mode activated! RGB lights and TV are ON."),
        }
        bho_t, hin_t, eng_t = scene_labels.get(act, ("सीन चालू कर देहनी मालिक।", "सीन चालू कर दिया है।", "Scene activated."))
        lock_note = ""
        if extra.get("tv_locked"):
            lock_note = " (TV Kids Lock se band raha)" if lang != "english" else " (TV kept OFF by Kids Lock)"
        if lang == "bhojpuri":
            return bho_t + lock_note, tts_lang
        if lang == "hindi":
            return hin_t + lock_note, tts_lang
        return eng_t + lock_note, tts_lang

    if dev == "timer":
        if act == "cancel":
            if lang == "bhojpuri":
                return "टाइमर बंद कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "टाइमर रद्द कर दिया गया है।", tts_lang
            return "Timer cancelled.", tts_lang
        secs = int(params.get("seconds", 60))
        if secs >= 3600:
            dur_label = f"{secs // 3600} hour" if lang == "english" else f"{secs // 3600} घंटे"
        elif secs >= 60:
            dur_label = f"{secs // 60} minute" if lang == "english" else f"{secs // 60} मिनट"
        else:
            dur_label = f"{secs} second" if lang == "english" else f"{secs} सेकंड"
        if lang == "bhojpuri":
            return f"ठीक बा मालिक! {dur_label} के टाइमर लगा देहनी।", tts_lang
        if lang == "hindi":
            return f"ठीक है, {dur_label} का टाइमर सेट कर दिया है।", tts_lang
        return f"Timer set for {dur_label}.", tts_lang

    if dev == "light":
        br = light.get("brightness", 80)
        col = light.get("color", "warm")
        if act == "on":
            if lang == "bhojpuri":
                return f"हाँ मालिक! लाइट बार देहनी, ब्राइटनेस {br}% बा।", tts_lang
            if lang == "hindi":
                return f"जी, लाइट चालू कर दी है, ब्राइटनेस {br}% है।", tts_lang
            return f"Room light is now ON at {br}%.", tts_lang
        if act == "off":
            if lang == "bhojpuri":
                return "ठीक बा मालिक, लाइट बुझा देहनी।", tts_lang
            if lang == "hindi":
                return "ठीक है, लाइट बंद कर दी है।", tts_lang
            return "Room light turned OFF.", tts_lang
        if act in ("set_brightness", "brightness_up", "brightness_down"):
            if lang == "bhojpuri":
                return f"लाइट के रोशनी {br} परसेंट कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"लाइट की ब्राइटनेस {br}% कर दी है।", tts_lang
            return f"Light brightness set to {br}%.", tts_lang
        if act == "set_color":
            if lang == "bhojpuri":
                return f"लाइट के रंग {col} कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"लाइट का रंग {col} कर दिया है।", tts_lang
            return f"Light color set to {col}.", tts_lang
        if act == "status":
            if lang == "bhojpuri":
                return f"लाइट अभी {'बारल बा' if light.get('power') else 'बुझल बा'}, {br}% ({col})।", tts_lang
            if lang == "hindi":
                return f"लाइट अभी {'चालू है' if light.get('power') else 'बंद है'}, {br}% ({col}).", tts_lang
            return f"Room light is {'ON' if light.get('power') else 'OFF'} at {br}% ({col}).", tts_lang

    if dev == "assistant":
        if act == "set_language":
            target_l = params.get("reply_lang", "auto")
            if target_l == "bhojpuri":
                return "ठीक बा मालिक! अब से हम हमेशा भोजपुरी में ही जवाब देब।", "hi-IN"
            if target_l == "hindi":
                return "ठीक है, अब से मैं हमेशा हिंदी में ही जवाब दूँगा।", "hi-IN"
            if target_l == "english":
                return "Got it! From now on, I will always reply in English.", "en-IN"
            return "Auto language mode enabled — मैं आपकी भाषा अपने आप समझ लूँगा।", "hi-IN"
        if act == "wake":
            if lang == "bhojpuri":
                return "हाँ मालिक? बोलिए!", tts_lang
            if lang == "hindi":
                return "जी बोलिए?", tts_lang
            return "Yes?", tts_lang
        if act == "greet":
            if lang == "bhojpuri":
                return "प्रणाम मालिक! सब बढ़िया बा। पंखा, AC या TV — बोलिए का चलाईं?", tts_lang
            if lang == "hindi":
                return "नमस्ते! मैं बिल्ला हूँ, एकदम बढ़िया। बताइए पंखा, एसी या टीवी में क्या कंट्रोल करूँ?", tts_lang
            return "Hello! I am Billa, ready to control your smart fan, AC, and TV.", tts_lang
        if act == "time":
            now_str = datetime.now().strftime("%I:%M %p")
            if lang == "bhojpuri":
                return f"अभी {now_str} बजत बा मालिक।", tts_lang
            if lang == "hindi":
                return f"अभी {now_str} बज रहे हैं।", tts_lang
            return f"The current time is {now_str}.", tts_lang
        if lang == "bhojpuri":
            return "फेर से बोलीं मालिक? जैसे: पंखा चालू कर दा।", tts_lang
        if lang == "hindi":
            return "दोबारा बोलिए? जैसे: पंखा चालू करो।", tts_lang
        return "Please say that again, like 'turn on fan'.", tts_lang

    if dev == "all":
        if act == "off":
            if lang == "bhojpuri":
                return "ठीक बा मालिक! पंखा, लाइट, AC आ TV सब बंद कर देहनी।", tts_lang
            if lang == "hindi":
                return "ठीक है, पंखा, लाइट, एसी और टीवी सब बंद कर दिए गए हैं।", tts_lang
            return "Done! Turned off the fan, light, AC, and TV.", tts_lang
        if act == "on":
            lock_note = ""
            if extra.get("tv_locked"):
                lock_note = " (TV Kids Lock se band raha)" if lang != "english" else " (TV kept OFF by Kids Lock)"
            if lang == "bhojpuri":
                return "लीं मालिक! पंखा, लाइट, AC आ TV सब चालू कर देहनी।" + lock_note, tts_lang
            if lang == "hindi":
                return "जी, पंखा, लाइट, एसी और टीवी सभी चालू कर दिए गए हैं।" + lock_note, tts_lang
            return "All devices have been turned on." + lock_note, tts_lang
        f_txt = f"ON (speed {fan.get('speed')})" if fan.get("power") else "OFF"
        l_txt = f"ON ({light.get('brightness')}%)" if light.get("power") else "OFF"
        a_txt = f"ON ({ac.get('temperature')}°C)" if ac.get("power") else "OFF"
        t_txt = f"ON (vol {tv.get('volume')})" if tv.get("power") else "OFF"
        if lang == "bhojpuri":
            return f"अभी के हाल ई बा: पंखा {f_txt}, लाइट {l_txt}, AC {a_txt}, आ TV {t_txt} बा।", tts_lang
        if lang == "hindi":
            return f"अभी का स्टेटस: पंखा {f_txt}, लाइट {l_txt}, एसी {a_txt}, और टीवी {t_txt} है।", tts_lang
        return f"Current status: Fan {f_txt}, Light {l_txt}, AC {a_txt}, TV {t_txt}.", tts_lang

    if dev == "fan":
        spd = fan.get("speed", 3)
        if act == "on":
            if lang == "bhojpuri":
                return f"हाँ मालिक! पंखा चालू कर देहनी, स्पीड {spd} पे बा।", tts_lang
            if lang == "hindi":
                return f"जी, पंखा चालू कर दिया है, स्पीड {spd} पर है।", tts_lang
            return f"Smart fan is now ON at speed {spd}.", tts_lang
        if act == "off":
            if lang == "bhojpuri":
                return "ठीक बा मालिक, पंखा बंद कर देहनी।", tts_lang
            if lang == "hindi":
                return "ठीक है, पंखा बंद कर दिया है।", tts_lang
            return "Smart fan has been turned OFF.", tts_lang
        if act in ("swing_on", "swing_off"):
            on_flag = act == "swing_on"
            if lang == "bhojpuri":
                return f"पंखा के स्विंग {'चालू' if on_flag else 'बंद'} कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"पंखे का स्विंग {'चालू' if on_flag else 'बंद'} कर दिया है।", tts_lang
            return f"Fan swing turned {'ON' if on_flag else 'OFF'}.", tts_lang
        if act in ("reverse_on", "reverse_off"):
            on_flag = act == "reverse_on"
            if lang == "bhojpuri":
                return f"पंखा के रिवर्स मोड {'चालू' if on_flag else 'बंद'} कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"पंखे का रिवर्स मोड {'चालू' if on_flag else 'बंद'} कर दिया है।", tts_lang
            return f"Fan reverse mode turned {'ON' if on_flag else 'OFF'}.", tts_lang
        if act in ("set_speed", "speed_up", "speed_down"):
            if lang == "bhojpuri":
                return f"लीं मालिक! पंखा के स्पीड {spd} पे सेट कर देहनी।", tts_lang
            if lang == "hindi":
                return f"पंखे की स्पीड {spd} कर दी गई है।", tts_lang
            return f"Fan speed set to {spd}.", tts_lang
        if act == "sleep_on":
            if lang == "bhojpuri":
                return "पंखा में स्लीप मोड लगा देहनी मालिक, आराम से सूतीं।", tts_lang
            if lang == "hindi":
                return "पंखे में स्लीप मोड ऑन कर दिया है।", tts_lang
            return "Fan sleep mode is now enabled.", tts_lang
        if act == "sleep_off":
            if lang == "bhojpuri":
                return "स्लीप मोड हटा देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "पंखे का स्लीप मोड बंद कर दिया है।", tts_lang
            return "Fan sleep mode disabled.", tts_lang
        if act == "set_timer":
            hrs = params.get("hours", 0)
            if hrs == 0:
                if lang == "bhojpuri":
                    return "पंखा के टाइमर बंद कर देहनी मालिक।", tts_lang
                if lang == "hindi":
                    return "पंखे का टाइमर बंद कर दिया है।", tts_lang
                return "Fan timer turned off.", tts_lang
            if lang == "bhojpuri":
                return f"पंखा में {hrs} घंटा के टाइमर लगा देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"पंखे पर {hrs} घंटे का टाइमर सेट कर दिया है।", tts_lang
            return f"Fan timer set for {hrs} hour(s).", tts_lang
        if act == "led_on":
            if lang == "bhojpuri":
                return "पंखा के लाइट बार देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "पंखे की लाइट चालू कर दी है।", tts_lang
            return "Fan LED light turned ON.", tts_lang
        if act == "led_off":
            if lang == "bhojpuri":
                return "पंखा के लाइट बुझा देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "पंखे की लाइट बंद कर दी है।", tts_lang
            return "Fan LED light turned OFF.", tts_lang
        if act == "led_brightness":
            br = fan.get("brightness", 80)
            if lang == "bhojpuri":
                return f"पंखा के लाइट ब्राइटनेस {br} परसेंट कर देहनी।", tts_lang
            if lang == "hindi":
                return f"पंखे की लाइट ब्राइटनेस {br} प्रतिशत कर दी है।", tts_lang
            return f"Fan light brightness set to {br}%.", tts_lang
        if act == "status":
            if lang == "bhojpuri":
                return f"पंखा अभी {'चालू बा' if fan.get('power') else 'बंद बा'}, स्पीड {spd} पे।", tts_lang
            if lang == "hindi":
                return f"पंखा अभी {'चालू है' if fan.get('power') else 'बंद है'}, स्पीड {spd} है।", tts_lang
            return f"Smart fan is {'ON' if fan.get('power') else 'OFF'} at speed {spd}.", tts_lang

    if dev == "ac":
        temp = ac.get("temperature", 24)
        if act == "on":
            if lang == "bhojpuri":
                return f"AC चालू कर देहनी मालिक, {temp} डिग्री पे बा।", tts_lang
            if lang == "hindi":
                return f"एसी चालू कर दिया है, तापमान {temp} डिग्री पर है।", tts_lang
            return f"AC is now ON at {temp}°C.", tts_lang
        if act == "off":
            if lang == "bhojpuri":
                return "AC बंद कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "एसी बंद कर दिया है।", tts_lang
            return "AC has been turned OFF.", tts_lang
        if act in ("set_temp", "temp_up", "temp_down"):
            if lang == "bhojpuri":
                return f"लीं मालिक, AC {temp} डिग्री पे सेट कर देहनी।", tts_lang
            if lang == "hindi":
                return f"एसी का तापमान {temp} डिग्री सेट कर दिया है।", tts_lang
            return f"AC temperature set to {temp}°C.", tts_lang
        if act == "set_mode":
            mode = ac.get("mode", "cool")
            if lang == "bhojpuri":
                return f"AC के मोड {mode} पे कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"एसी को {mode} मोड पर कर दिया है।", tts_lang
            return f"AC set to {mode} mode.", tts_lang
        if act in ("swing_on", "swing_off"):
            on_flag = act == "swing_on"
            if lang == "bhojpuri":
                return f"AC के स्विंग {'चालू' if on_flag else 'बंद'} कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"एसी का स्विंग {'चालू' if on_flag else 'बंद'} कर दिया है।", tts_lang
            return f"AC swing turned {'ON' if on_flag else 'OFF'}.", tts_lang
        if act == "set_timer":
            hrs = params.get("hours", 0)
            if hrs == 0:
                if lang == "bhojpuri":
                    return "AC के टाइमर बंद कर देहनी मालिक।", tts_lang
                if lang == "hindi":
                    return "एसी का टाइमर बंद कर दिया है।", tts_lang
                return "AC timer turned off.", tts_lang
            if lang == "bhojpuri":
                return f"AC में {hrs} घंटा के टाइमर लगा देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"एसी पर {hrs} घंटे का टाइमर सेट कर दिया है।", tts_lang
            return f"AC timer set for {hrs} hour(s).", tts_lang
        if act == "status":
            if lang == "bhojpuri":
                return f"AC अभी {'चालू बा' if ac.get('power') else 'बंद बा'}, {temp} डिग्री पे।", tts_lang
            if lang == "hindi":
                return f"एसी अभी {'चालू है' if ac.get('power') else 'बंद है'}, {temp} डिग्री पर।", tts_lang
            return f"AC is {'ON' if ac.get('power') else 'OFF'} at {temp}°C.", tts_lang

    if dev == "tv":
        vol = tv.get("volume", 25)
        ch = tv.get("channel", 101)
        if act == "on":
            if lang == "bhojpuri":
                return "TV चालू कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "टीवी चालू कर दिया है।", tts_lang
            return "TV is now ON.", tts_lang
        if act == "off":
            if lang == "bhojpuri":
                return "TV बंद कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "टीवी बंद कर दिया है।", tts_lang
            return "TV has been turned OFF.", tts_lang
        if act == "mute":
            if lang == "bhojpuri":
                return "TV के आवाज म्यूट कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "टीवी म्यूट कर दिया है।", tts_lang
            return "TV is muted.", tts_lang
        if act == "unmute":
            if lang == "bhojpuri":
                return "TV के आवाज वापस चालू कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "टीवी अनम्यूट कर दिया है।", tts_lang
            return "TV is unmuted.", tts_lang
        if act in ("volume_up", "volume_down", "set_volume"):
            if lang == "bhojpuri":
                return f"TV के आवाज {vol} पे कर देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"टीवी का वॉल्यूम {vol} कर दिया है।", tts_lang
            return f"TV volume set to {vol}.", tts_lang
        if act in ("channel_up", "channel_down", "set_channel"):
            ch_name = params.get("channel_name") or tv.get("channel_name")
            label_ch = f"{ch_name} ({ch})" if ch_name and act == "set_channel" else f"{ch}"
            if lang == "bhojpuri":
                return f"TV चैनल {label_ch} लगा देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"टीवी चैनल {label_ch} लगा दिया है।", tts_lang
            return f"Switched TV to channel {label_ch}.", tts_lang
        if act == "open_app":
            app = tv.get("app", "YouTube")
            if lang == "bhojpuri":
                return f"TV पर {app} खोल देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"टीवी पर {app} खोल दिया है।", tts_lang
            return f"Opened {app} on TV.", tts_lang
        if act == "play_media":
            q = params.get("query", tv.get("media_query", "YouTube"))
            app = params.get("app", tv.get("app", "YouTube"))
            if lang == "bhojpuri":
                return f"{app} पर '{q}' चला देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"{app} पर '{q}' चला दिया है।", tts_lang
            return f"Playing '{q}' on {app}.", tts_lang
        if act == "type_text":
            txt = params.get("text", "")
            if lang == "bhojpuri":
                return f"TV पर '{txt}' लिख देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"टीवी पर '{txt}' टाइप कर दिया है।", tts_lang
            return f"Typed '{txt}' on TV.", tts_lang
        if act == "lock":
            if lang == "bhojpuri":
                return "TV पर Kids Lock लगा देहनी मालिक! अब बिना अनलॉक किए TV ना चली।", tts_lang
            if lang == "hindi":
                return "टीवी पर किड्स लॉक लगा दिया है।", tts_lang
            return "TV Kids Lock is now ON.", tts_lang
        if act == "unlock":
            if lang == "bhojpuri":
                return "TV के Kids Lock खोल देहनी मालिक।", tts_lang
            if lang == "hindi":
                return "टीवी का किड्स लॉक हटा दिया है।", tts_lang
            return "TV unlocked.", tts_lang
        if act in ("play_pause", "home", "back", "ok", "dpad_up", "dpad_down", "dpad_left", "dpad_right"):
            if lang == "bhojpuri":
                return f"TV पर {act.replace('_', ' ')} कमांड भेज देहनी मालिक।", tts_lang
            if lang == "hindi":
                return f"टीवी पर {act.replace('_', ' ')} कर दिया है।", tts_lang
            return f"Sent {act.replace('_', ' ')} to Android TV.", tts_lang
        if act == "status":
            if lang == "bhojpuri":
                return f"TV अभी {'चालू बा' if tv.get('power') else 'बंद बा'}, चैनल {ch}, आवाज {vol} बा।", tts_lang
            if lang == "hindi":
                return f"टीवी अभी {'चालू है' if tv.get('power') else 'बंद है'}, चैनल {ch}, वॉल्यूम {vol}.", tts_lang
            return f"TV is {'ON' if tv.get('power') else 'OFF'} on channel {ch}, volume {vol}.", tts_lang

    return "Command processed.", tts_lang
