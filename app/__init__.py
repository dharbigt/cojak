import os
import json
import math
import random

from dotenv import load_dotenv
load_dotenv()

from datetime import timedelta
from flask import Flask, render_template, jsonify, request, redirect, url_for, session, abort
from flask_login import LoginManager, login_required
from flask_migrate import Migrate
from flask_bcrypt import Bcrypt
from flask_mail import Mail
from flask_wtf.csrf import CSRFProtect, CSRFError
from sqlalchemy import text
import re

import requests

from app.config import VERSION

BASEDIR = os.path.abspath(os.path.dirname(__file__))
UNIHAN_FILTER = "1"  # Show all characters, regardless of whether they have GIF images

migrate = Migrate()

from app.models import db, User, Place, bcrypt

mail = Mail()


def unicode_to_char(raw_code: str | None) -> str:
    """Convert a kUnicode string (e.g., 'U+4E00' or '4E00') into the actual character."""
    if not raw_code:
        return ""

    # Handle both "U+4E00" and "4E00" formats
    parts = raw_code.split()
    token = parts[0].strip() if parts else raw_code.strip()
    token = token.upper().replace("U+", "").replace(" ", "")

    try:
        if token:  # Make sure token is not empty
            return chr(int(token, 16))
        return ""
    except (ValueError, OverflowError):
        return raw_code


def parse_first_int(token: str | None) -> int | None:
    if not token:
        return None
    digits = re.sub(r"\D", "", token)
    return int(digits) if digits else None


def parse_rs_unicode(value: str | None) -> tuple[int | None, int | None]:
    if not value:
        return None, None

    first = value.split()[0]
    radical_part, _, strokes_part = first.partition(".")
    radical = parse_first_int(radical_part)
    strokes = parse_first_int(strokes_part)
    return radical, strokes


def kangxi_radical_char(radical_number: int | None) -> str | None:
    if radical_number and 1 <= radical_number <= 214:
        return chr(0x2F00 + radical_number - 1)
    return None


def parse_total_strokes(value: str | None) -> int | None:
    if not value:
        return None
    if isinstance(value, int):
        return value
    token = str(value).split()[0]
    return parse_first_int(token)


def normalize_unicode_input(token: str) -> str:
    token = token.strip().upper()
    if token.startswith("U+"):
        token = token[2:]
    token = token.replace("0X", "")
    value = int(token, 16)
    # Pad to appropriate width: 4 digits for BMP, 5+ for supplementary planes
    width = max(4, len(token))
    return f"{value:0{width}X}"


def convert_pinyin_tone_numbers_to_marks(pinyin_str: str) -> str:
    """Convert pinyin tone numbers (e.g., 'CHEN2' or 'HUI4 KUAI4') to tone marks (e.g., 'chén')."""
    if not pinyin_str:
        return ""
    
    # Tone mark mappings for each vowel
    tone_marks = {
        'a': ['a', 'ā', 'á', 'ǎ', 'à'],
        'e': ['e', 'ē', 'é', 'ě', 'è'],
        'i': ['i', 'ī', 'í', 'ǐ', 'ì'],
        'o': ['o', 'ō', 'ó', 'ǒ', 'ò'],
        'u': ['u', 'ū', 'ú', 'ǔ', 'ù'],
        'ü': ['ü', 'ǖ', 'ǘ', 'ǚ', 'ǜ'],
        'v': ['v', 'ǖ', 'ǘ', 'ǚ', 'ǜ'],  # v as alternative for ü
    }
    
    # Split by spaces to handle multiple readings
    syllables = pinyin_str.strip().split()
    converted = []
    
    for syllable in syllables:
        syllable = syllable.strip().lower()
        if not syllable:
            continue
        
        # Extract tone number from the end
        tone_num = 0
        if syllable and syllable[-1].isdigit():
            tone_num = int(syllable[-1])
            syllable = syllable[:-1]  # Remove the tone number
        
        # Clamp tone_num to valid range (0-4)
        # Tone 0 and 5+ are neutral/unmarked tones, so they map to index 0
        if tone_num > 4:
            tone_num = 0
        
        # Find which vowel to apply the tone mark to
        result = []
        tone_applied = False
        
        # Rules for tone mark placement:
        # 1. If 'a' or 'e' exists, mark it
        # 2. If 'ou' exists, mark 'o'
        # 3. Otherwise mark the last vowel
        
        if 'a' in syllable:
            syllable = syllable.replace('a', tone_marks['a'][tone_num])
            tone_applied = True
        elif 'e' in syllable:
            syllable = syllable.replace('e', tone_marks['e'][tone_num])
            tone_applied = True
        elif 'ou' in syllable:
            syllable = syllable.replace('ou', tone_marks['o'][tone_num] + 'u')
            tone_applied = True
        else:
            # Mark the last vowel
            for i in range(len(syllable) - 1, -1, -1):
                if syllable[i] in tone_marks:
                    syllable = syllable[:i] + tone_marks[syllable[i]][tone_num] + syllable[i+1:]
                    tone_applied = True
                    break
        
        converted.append(syllable)
    
    return ' '.join(converted)


def convert_pinyin_tone_marks_to_numbers(pinyin_str: str) -> str:
    """Convert pinyin tone marks (e.g., 'dào') to tone numbers (e.g., 'dao4')."""
    if not pinyin_str:
        return ""

    mark_to_plain_tone = {
        'ā': ('a', 1), 'á': ('a', 2), 'ǎ': ('a', 3), 'à': ('a', 4),
        'ē': ('e', 1), 'é': ('e', 2), 'ě': ('e', 3), 'è': ('e', 4),
        'ī': ('i', 1), 'í': ('i', 2), 'ǐ': ('i', 3), 'ì': ('i', 4),
        'ō': ('o', 1), 'ó': ('o', 2), 'ǒ': ('o', 3), 'ò': ('o', 4),
        'ū': ('u', 1), 'ú': ('u', 2), 'ǔ': ('u', 3), 'ù': ('u', 4),
        'ǖ': ('v', 1), 'ǘ': ('v', 2), 'ǚ': ('v', 3), 'ǜ': ('v', 4),
    }

    syllables = pinyin_str.strip().split()
    converted = []
    for syllable in syllables:
        syllable = syllable.lower()
        tone_num = 0
        result = []
        for char in syllable:
            if char in mark_to_plain_tone:
                plain, tone = mark_to_plain_tone[char]
                result.append(plain)
                tone_num = tone
            else:
                result.append(char)
        plain_syllable = ''.join(result)
        converted.append(f"{plain_syllable}{tone_num}" if tone_num else plain_syllable)
    return ' '.join(converted)


def fetch_first_unihan_row():
    query = text(
        f"""
        SELECT rowid AS row_id
        FROM unihan
        WHERE {UNIHAN_FILTER}
        ORDER BY rowid
        LIMIT 1
        """
    )
    return db.session.execute(query).mappings().first()


def romaji_to_hiragana(romaji_str: str) -> str:
    """Convert romaji (Latin characters) to hiragana (Japanese characters)."""
    if not romaji_str:
        return ""
    
    # Mapping of romaji to hiragana
    # This includes common kun and on readings
    romaji_map = {
        'a': 'あ', 'i': 'い', 'u': 'う', 'e': 'え', 'o': 'お',
        'ka': 'か', 'ki': 'き', 'ku': 'く', 'ke': 'け', 'ko': 'こ',
        'kya': 'きゃ', 'kyu': 'きゅ', 'kyo': 'きょ',
        'ga': 'が', 'gi': 'ぎ', 'gu': 'ぐ', 'ge': 'げ', 'go': 'ご',
        'gya': 'ぎゃ', 'gyu': 'ぎゅ', 'gyo': 'ぎょ',
        'sa': 'さ', 'si': 'し', 'su': 'す', 'se': 'せ', 'so': 'そ',
        'sha': 'しゃ', 'shu': 'しゅ', 'sho': 'しょ', 'shi': 'し',
        'za': 'ざ', 'zi': 'じ', 'zu': 'ず', 'ze': 'ぜ', 'zo': 'ぞ',
        'ja': 'じゃ', 'ju': 'じゅ', 'jo': 'じょ', 'jya': 'じゃ', 'jyu': 'じゅ', 'jyo': 'じょ',
        'ta': 'た', 'ti': 'ち', 'tu': 'つ', 'te': 'て', 'to': 'と',
        'cha': 'ちゃ', 'chu': 'ちゅ', 'cho': 'ちょ', 'chi': 'ち', 'tsu': 'つ',
        'da': 'だ', 'di': 'ぢ', 'du': 'づ', 'de': 'で', 'do': 'ど',
        'na': 'な', 'ni': 'に', 'nu': 'ぬ', 'ne': 'ね', 'no': 'の',
        'nya': 'にゃ', 'nyu': 'にゅ', 'nyo': 'にょ',
        'ha': 'は', 'hi': 'ひ', 'hu': 'ふ', 'he': 'へ', 'ho': 'ほ',
        'hya': 'ひゃ', 'hyu': 'ひゅ', 'hyo': 'ひょ', 'fu': 'ふ',
        'ba': 'ば', 'bi': 'び', 'bu': 'ぶ', 'be': 'べ', 'bo': 'ぼ',
        'bya': 'びゃ', 'byu': 'びゅ', 'byo': 'びょ',
        'pa': 'ぱ', 'pi': 'ぴ', 'pu': 'ぷ', 'pe': 'ぺ', 'po': 'ぽ',
        'pya': 'ぴゃ', 'pyu': 'ぴゅ', 'pyo': 'ぴょ',
        'ma': 'ま', 'mi': 'み', 'mu': 'む', 'me': 'め', 'mo': 'も',
        'mya': 'みゃ', 'myu': 'みゅ', 'myo': 'みょ',
        'ya': 'や', 'yu': 'ゆ', 'yo': 'よ',
        'ra': 'ら', 'ri': 'り', 'ru': 'る', 're': 'れ', 'ro': 'ろ',
        'rya': 'りゃ', 'ryu': 'りゅ', 'ryo': 'りょ',
        'wa': 'わ', 'wi': 'ゐ', 'we': 'ゑ', 'wo': 'を', 'n': 'ん',
    }
    
    result = ""
    romaji = romaji_str.lower().strip()
    i = 0
    
    while i < len(romaji):
        # Try longest matches first (4 characters for tsu, then 3, 2, 1)
        matched = False
        for length in [4, 3, 2, 1]:
            if i + length <= len(romaji):
                substr = romaji[i:i+length]
                if substr in romaji_map:
                    result += romaji_map[substr]
                    i += length
                    matched = True
                    break
        
        if not matched:
            # Character not found in map, keep as-is
            result += romaji[i]
            i += 1

    return result


def katakana_to_hiragana(katakana_str: str) -> str:
    """Convert Katakana characters to their Hiragana equivalents."""
    if not katakana_str:
        return ""
    result = []
    for ch in katakana_str:
        codepoint = ord(ch)
        if 0x30A1 <= codepoint <= 0x30F4:
            result.append(chr(codepoint - 0x60))
        elif ch in ("ヵ", "ヶ"):
            # Special-case small ka/ke
            result.append(chr(ord(ch) - 0x60))
        else:
            result.append(ch)
    return "".join(result)


def hiragana_to_romaji(hiragana_str: str) -> str:
    """Convert hiragana (Japanese characters) to romaji (Latin characters)."""
    if not hiragana_str:
        return ""

    # Normalize katakana input into hiragana for consistent mapping
    hiragana_str = katakana_to_hiragana(hiragana_str)

    # Reverse mapping of hiragana to romaji
    hiragana_map = {
        'あ': 'A', 'い': 'I', 'う': 'U', 'え': 'E', 'お': 'O',
        'か': 'KA', 'き': 'KI', 'く': 'KU', 'け': 'KE', 'こ': 'KO',
        'きゃ': 'KYA', 'きゅ': 'KYU', 'きょ': 'KYO',
        'が': 'GA', 'ぎ': 'GI', 'ぐ': 'GU', 'げ': 'GE', 'ご': 'GO',
        'ぎゃ': 'GYA', 'ぎゅ': 'GYU', 'ぎょ': 'GYO',
        'さ': 'SA', 'し': 'SI', 'す': 'SU', 'せ': 'SE', 'そ': 'SO',
        'しゃ': 'SHA', 'しゅ': 'SHU', 'しょ': 'SHO',
        'ざ': 'ZA', 'じ': 'ZI', 'ず': 'ZU', 'ぜ': 'ZE', 'ぞ': 'ZO',
        'じゃ': 'JA', 'じゅ': 'JU', 'じょ': 'JO',
        'た': 'TA', 'ち': 'TI', 'つ': 'TU', 'て': 'TE', 'と': 'TO',
        'ちゃ': 'CHA', 'ちゅ': 'CHU', 'ちょ': 'CHO',
        'だ': 'DA', 'ぢ': 'DI', 'づ': 'DU', 'で': 'DE', 'ど': 'DO',
        'な': 'NA', 'に': 'NI', 'ぬ': 'NU', 'ね': 'NE', 'の': 'NO',
        'にゃ': 'NYA', 'にゅ': 'NYU', 'にょ': 'NYO',
        'は': 'HA', 'ひ': 'HI', 'ふ': 'HU', 'へ': 'HE', 'ほ': 'HO',
        'ひゃ': 'HYA', 'ひゅ': 'HYU', 'ひょ': 'HYO',
        'ば': 'BA', 'び': 'BI', 'ぶ': 'BU', 'べ': 'BE', 'ぼ': 'BO',
        'びゃ': 'BYA', 'びゅ': 'BYU', 'びょ': 'BYO',
        'ぱ': 'PA', 'ぴ': 'PI', 'ぷ': 'PU', 'ぺ': 'PE', 'ぽ': 'PO',
        'ぴゃ': 'PYA', 'ぴゅ': 'PYU', 'ぴょ': 'PYO',
        'ま': 'MA', 'み': 'MI', 'む': 'MU', 'め': 'ME', 'も': 'MO',
        'みゃ': 'MYA', 'みゅ': 'MYU', 'みょ': 'MYO',
        'や': 'YA', 'ゆ': 'YU', 'よ': 'YO',
        'ら': 'RA', 'り': 'RI', 'る': 'RU', 'れ': 'RE', 'ろ': 'RO',
        'りゃ': 'RYA', 'りゅ': 'RYU', 'りょ': 'RYO',
        'わ': 'WA', 'ゐ': 'WI', 'ゑ': 'WE', 'を': 'WO', 'ん': 'N',
    }
    
    result = ""
    hiragana = hiragana_str.strip()
    i = 0
    
    while i < len(hiragana):
        # Try longest matches first (3 characters)
        matched = False
        for length in [3, 2, 1]:
            if i + length <= len(hiragana):
                substr = hiragana[i:i+length]
                if substr in hiragana_map:
                    result += hiragana_map[substr]
                    i += length
                    matched = True
                    break
        
        if not matched:
            # Character not found in map, keep as-is
            result += hiragana[i]
            i += 1
    
    return result


def normalize_japanese_readings(reading_str: str) -> list[str]:
    """Normalize a space/semicolon separated string of readings into plain hiragana tokens."""
    if not reading_str:
        return []

    tokens = re.split(r"[\s,;]+", reading_str.strip())
    normalized: list[str] = []

    for token in tokens:
        if not token:
            continue
        # Remove okurigana separators and common middle dots/hyphens
        cleaned = re.sub(r"[.・･·‧-]", "", token)
        if not cleaned:
            continue
        cleaned = katakana_to_hiragana(cleaned)
        if re.search(r"[A-Za-z]", cleaned):
            cleaned = romaji_to_hiragana(cleaned)
        normalized.append(cleaned)

    return normalized


def contains_hangul(text: str) -> bool:
    """Detect if a string includes Hangul syllables."""
    return any(0xAC00 <= ord(ch) <= 0xD7A3 for ch in text)


def compose_hangul(initial_idx: int, vowel_idx: int, final_idx: int = 0) -> str:
    """Compose Hangul syllable from jamo indices."""
    base = 0xAC00
    return chr(base + 588 * initial_idx + 28 * vowel_idx + final_idx)


def romanization_to_hangul(token: str) -> str:
    """
    Convert a single romanized Korean syllable (Revised Romanization-ish) to Hangul.
    This is a best-effort mapper for the Unihan readings, which are simple syllables.
    """
    token = token.lower().strip()
    if not token:
        return ""

    # Normalize some legacy romanization quirks (c -> j, wu -> u, yu/yo with leading w)
    token = re.sub(r"^c", "j", token)
    token = token.replace("wu", "u")

    initials = {
        "kk": 1, "gg": 1, "k": 15, "g": 0,
        "ss": 10, "s": 9,
        "jj": 13, "j": 12, "ch": 14,
        "tt": 4, "t": 16, "d": 3,
        "pp": 8, "p": 17, "b": 7,
        "rr": 5, "r": 5, "l": 5,
        "m": 6, "n": 2,
        "h": 18,
    }
    vowels = {
        "yae": 3, "ya": 2, "yo": 12, "yu": 17,
        "yeo": 6, "ye": 7,
        "wae": 10, "wa": 9, "we": 15, "wi": 16, "wo": 14,
        "ae": 1, "oe": 11, "eo": 4, "ui": 19,
        "eu": 18,
        "a": 0, "e": 5, "o": 8, "u": 13, "i": 20,
    }
    finals = {
        "kk": 2, "k": 1, "g": 1,
        "ks": 3,
        "nj": 5, "nh": 6,
        "n": 4, "ng": 21,
        "t": 7, "d": 7, "j": 22, "ch": 23,
        "l": 8, "lg": 9, "lk": 9, "lm": 10, "lb": 11, "ls": 12, "lt": 13, "lp": 14, "lh": 15,
        "m": 16,
        "p": 17, "b": 17, "ps": 18,
        "s": 19, "ss": 20,
        "kq": 24, "q": 24,
        "th": 25, "ph": 26,
        "h": 27,
        "": 0,
    }

    def pick_longest(prefixes, text):
        for length in sorted({len(k) for k in prefixes}, reverse=True):
            candidate = text[:length]
            if candidate in prefixes:
                return candidate
        return ""

    # Split possible composite syllables separated by hyphen/dot
    syllables = re.split(r"[-.·‧]", token)
    built = []
    for syl in syllables:
        if not syl:
            continue
        # Find the vowel portion anywhere in the syllable
        vowel_match = None
        for v in sorted(vowels, key=len, reverse=True):
            m = re.search(v, syl)
            if m:
                vowel_match = (v, m.start(), m.end())
                break
        if not vowel_match:
            built.append(syl)
            continue
        vowel_part, v_start, v_end = vowel_match
        before = syl[:v_start]
        after = syl[v_end:]

        initial_part = pick_longest(initials, before) if before else ""
        initial_idx = initials.get(initial_part, 11)  # default to ㅇ
        vowel_idx = vowels[vowel_part]
        final_part = pick_longest(finals, after) if after else ""
        final_idx = finals.get(final_part, 0)

        built.append(compose_hangul(initial_idx, vowel_idx, final_idx))
    return "".join(built)


def hangul_to_romaja(text: str) -> str:
    """Convert Hangul syllables to a simple Revised Romanization string."""
    l_list = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h"]
    v_list = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i"]
    t_list = ["", "k", "k", "ks", "n", "nj", "nh", "t", "l", "lk", "lm", "lb", "ls", "lt", "lp", "lh", "m", "p", "ps", "t", "t", "ng", "t", "t", "k", "t", "p", "t"]

    result = []
    for ch in text:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            s_index = code - 0xAC00
            l = s_index // 588
            v = (s_index % 588) // 28
            t = s_index % 28
            result.append(f"{l_list[l]}{v_list[v]}{t_list[t]}")
        else:
            result.append(ch)
    return "".join(result)


def format_korean_reading(reading_str: str) -> tuple[str, str]:
    """
    Return a tuple of (formatted_html, plain_text) for Korean.
    Displays as 'hangul (romaja)' for each reading, space-separated.
    """
    if not reading_str:
        return "", ""

    tokens = reading_str.split()
    formatted = []
    plain_parts = []
    for token in tokens:
        if not token:
            continue
        romaja = token.lower()
        if contains_hangul(token):
            hangul = token
            romaja = hangul_to_romaja(token)
        else:
            hangul = romanization_to_hangul(token)
        if hangul:
            hangul_link = f'<a href="/search/korean/hangul/{hangul}" style="color: var(--liddell); text-decoration: none;">{hangul}</a>'
            romaja_link = f'<a href="/search/korean/romaja/{romaja}" style="color: var(--liddell); text-decoration: none;">{romaja}</a>'
            formatted.append(f"{hangul_link} ({romaja_link})")
            plain_parts.append(f"{hangul} ({romaja})")
        else:
            formatted.append(romaja)
            plain_parts.append(romaja)
    return " ".join(formatted), " ".join(plain_parts)


def normalize_korean_hangul_tokens(reading_str: str) -> set[str]:
    """Return a set of Hangul syllable strings for the given Korean reading field."""
    tokens = re.split(r"[\s,;]+", reading_str or "")
    hangul_set: set[str] = set()
    for token in tokens:
        if not token:
            continue
        cleaned = re.sub(r"[.・･·‧-]", "", token)
        if not cleaned:
            continue
        if contains_hangul(cleaned):
            hangul_set.add(cleaned)
        else:
            hangul = romanization_to_hangul(cleaned)
            if hangul:
                hangul_set.add(hangul)
    return hangul_set


def korean_romaja_tokens(reading_str: str) -> set[str]:
    """Return a set of romaja strings (lowercase) for the given Korean reading field."""
    tokens = re.split(r"[\s,;]+", reading_str or "")
    romaja_set: set[str] = set()
    for token in tokens:
        if not token:
            continue
        cleaned = re.sub(r"[.・･·‧-]", "", token)
        if not cleaned:
            continue
        if contains_hangul(cleaned):
            romaja_set.add(hangul_to_romaja(cleaned).lower())
        else:
            romaja_set.add(cleaned.lower())
    return romaja_set


def create_app():
        app = Flask(__name__)

        # Configure JSONify
        app.config['JSONIFY_PRETTYPRINT_REGULAR'] = True

        # Configure Database
        db_full_path = os.path.abspath(os.path.join(BASEDIR, '../instance/cojak.db'))
        app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_full_path}'
        app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
        app.config['DATABASE'] = db_full_path

        # Configure Sessions
        app.config['SESSION_COOKIE_SECURE'] = os.environ.get('FLASK_ENV') != 'development'
        app.config['SESSION_COOKIE_HTTPONLY'] = True  # Prevent JavaScript from accessing the cookie
        app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'  # Helps prevent CSRF attacks
    
        app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=30)  # 30 hour session timeout

        # Configure Flask-Mail
        app.config['MAIL_SERVER'] = os.environ.get('MAIL_SERVER', 'smtp.gmail.com')
        app.config['MAIL_PORT'] = int(os.environ.get('MAIL_PORT', 587))
        app.config['MAIL_USERNAME'] = os.environ.get('MAIL_USERNAME', '')
        app.config['MAIL_PASSWORD'] = os.environ.get('MAIL_PASSWORD', '')
        app.config['MAIL_USE_TLS'] = os.environ.get('MAIL_USE_TLS', 'true').lower() == 'true'
        app.config['MAIL_USE_SSL'] = os.environ.get('MAIL_USE_SSL', 'false').lower() == 'true'

        secret_key = os.environ.get('SECRET_KEY')
        if not secret_key:
            raise RuntimeError(
                "SECRET_KEY environment variable is not set. "
                "Set it in your .env file or environment before starting the app."
            )
        app.secret_key = secret_key

        # Attach the LoginManager to the app for authentication, etc.
        login_manager = LoginManager(app)
    
        # Set the login view (redirect if not logged in)
        login_manager.login_view = 'user.login'  # Replace with your actual login route
        login_manager.login_message_category = 'info'

        # Set up CSRF protections token
        csrf = CSRFProtect(app)

        # Initialize extensions
        db.init_app(app)
        migrate.init_app(app, db)
        bcrypt.init_app(app)
        mail.init_app(app)

        # Register blueprints
        from .user import user_bp
        app.register_blueprint(user_bp, url_prefix='/user')

        from .exchange import exchange_bp
        app.register_blueprint(exchange_bp, url_prefix='/exchange')
    
        from .deck import deck_bp
        app.register_blueprint(deck_bp, url_prefix='/deck')

        # Register Jinja2 filters
        app.jinja_env.filters['unicode_to_char'] = unicode_to_char

        # Register context processor to inject VERSION into all templates
        @app.context_processor
        def inject_config():
            return {'rev': VERSION}
        with app.app_context():
            db_path = app.config['DATABASE']
            os.makedirs(os.path.dirname(db_path), exist_ok=True)
            # db.create_all()  # Not needed - database already exists with tables

        # Haversine formula to calculate distance between two points on Earth's surface
        def haversine(lat1, lon1, lat2, lon2):
            R = 6371  # Radius of the Earth in km
            dLat = math.radians(lat2 - lat1)
            dLon = math.radians(lon2 - lon1)
            a = math.sin(dLat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dLon / 2) ** 2
            c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
            return R * c  # Distance in km

        # Load the user
        @login_manager.user_loader
        def load_user(user_id):
            return User.query.get(int(user_id))

        @login_manager.unauthorized_handler
        def unauthorized():
            # If the request is expecting JSON (API request), return a JSON response
            if request.accept_mimetypes.accept_json and not request.accept_mimetypes.accept_html:
                return jsonify({"error": "unauthorized, please login"}), 401
            else:
                # For non-API (web requests), redirect to the login page
                return redirect(url_for('user.login'))

        @app.before_request
        def make_session_permanent():
            session.permanent = True        

        @app.errorhandler(CSRFError)
        def handle_csrf_error(e):
            return render_template('csrf_error.html', reason=e.description), 400

        @app.route('/get_address', methods=['POST', 'GET'])
        def get_address():
            if request.method == 'POST':
                data = request.get_json()
                if not data:
                    return jsonify({'error': 'Invalid JSON data'}), 400
                latitude = data.get('latitude')
                longitude = data.get('longitude')
            elif request.method == 'GET':
                latitude = request.args.get('latitude')
                longitude = request.args.get('longitude')
            else:
                return jsonify({'error': 'Invalid request method'}), 405
        
            if latitude is None or longitude is None:
                return jsonify({'error': 'Invalid coordinates'}), 400
        
            # Use Nominatim to reverse geocode
            try:
                response = requests.get('https://nominatim.openstreetmap.org/reverse', params={
                    'lat': latitude,
                    'lon': longitude,
                    'format': 'jsonv2'
                }, headers={
                    'User-Agent': 'Cyberfreak/0.0.1 (dharbigt@gmail.com)'
                })
                response.raise_for_status()
                address = response.json()
            
                if address:
                    return jsonify({'address': address}), 200
                else:
                    return jsonify({'error': 'Address not found'}), 404
            
            except requests.RequestException as e:
                return jsonify({'error': str(e)}), 500



        # Handle the root route separately
        @app.route('/')
        def home():
            return redirect(url_for('radical_index'))

        @app.route('/about')
        def about():
            """Display about page."""
            return render_template('about.html')

        @app.route('/donate')
        def donate():
            """Display donate page."""
            return render_template('donate.html')

        @app.route('/index')
        def radical_index():
            """Display all Unihan radicals organized by stroke count."""
            try:
                query = text(
                    """
                    SELECT r.kRadicalID, r.kUnicode, r.kRadicalStrokes, r.kMandarin, 
                           r.kTraditionalVariant, r.kSimplifiedVariant, u.kDefinition
                    FROM unihan_radicals r
                    LEFT JOIN unihan u ON r.kUnicode = u.kUnicode
                    WHERE r.kRadicalStrokes IS NOT NULL AND r.kRadicalStrokes != ''
                    ORDER BY r.kRadicalStrokes ASC, r.kRadicalID ASC
                    """
                )
                radicals = db.session.execute(query).mappings().all()
            
                # Group radicals by stroke count
                stroke_groups = []
                current_stroke = None
            
                for radical in radicals:
                    rad_dict = dict(radical)
                    rad_dict['hanzi'] = unicode_to_char(rad_dict.get('kUnicode'))
                
                    # Add pronunciation if available
                    if rad_dict.get('kMandarin'):
                        rad_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(rad_dict.get('kMandarin'))
                    else:
                        rad_dict['mandarin'] = ""
                
                    stroke_count = rad_dict.get('kRadicalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({
                            'stroke_count': stroke_count,
                            'radicals': []
                        })
                
                    stroke_groups[-1]['radicals'].append(rad_dict)
            
                return render_template('radical_index.html', stroke_groups=stroke_groups, title='Unihan Hanzi Radical Chart')
            except Exception as e:
                app.logger.exception("Error fetching radicals for index")
                abort(500)

        def fetch_folded_radicals(radical_type: str):
            """Fetch radicals from unihan_folded_radicals table with optional stroke grouping."""
            try:
                query = text(
                    """
                    SELECT f.cID, f.cUID, f.cType, f.cName, f.cMandarin, 
                           f.cJapaneseOn, f.cJapaneseKun, f.cKorean,
                           r.kRadicalID, r.kRadicalStrokes, u.kDefinition
                    FROM unihan_folded_radicals f
                    LEFT JOIN unihan_radicals r ON f.cUID = r.kUnicode
                    LEFT JOIN unihan u ON f.cUID = u.kUnicode
                    WHERE f.cType = :radical_type AND r.kRadicalStrokes IS NOT NULL AND r.kRadicalStrokes != ''
                    ORDER BY CAST(r.kRadicalStrokes AS INTEGER) ASC, r.kRadicalID ASC
                    """
                )
                radicals = db.session.execute(query, {"radical_type": radical_type.upper()}).mappings().all()
            
                # Group radicals by stroke count
                stroke_groups = []
                current_stroke = None
            
                for radical in radicals:
                    rad_dict = dict(radical)
                    rad_dict['hanzi'] = unicode_to_char(rad_dict.get('cUID'))
                
                    # Add pronunciation if available
                    if rad_dict.get('cMandarin'):
                        rad_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(rad_dict.get('cMandarin'))
                    else:
                        rad_dict['mandarin'] = ""
                
                    # Clean up the name
                    name = rad_dict.get('cName', '')
                    name = name.replace("C-SIMPLIFIED", "S. C.")
                    name = name.replace("J-SIMPLIFIED", "S. J.")
                    rad_dict['cName'] = name
                
                    stroke_count = rad_dict.get('kRadicalStrokes')
                    # Create a new group if stroke_count changed
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({
                            'stroke_count': stroke_count,
                            'radicals': []
                        })
                
                    stroke_groups[-1]['radicals'].append(rad_dict)
            
                return stroke_groups
            except Exception as e:
                app.logger.exception(f"Error fetching folded radicals for type {radical_type}")
                abort(500)

        @app.route('/kangxi_index')
        def kangxi_index():
            """Display Kangxi radicals."""
            stroke_groups = fetch_folded_radicals('KANGXI')
            return render_template('radical_index.html', stroke_groups=stroke_groups, title='Kangxi Radical Chart')

        @app.route('/cjk_index')
        def cjk_index():
            """Display CJK radicals."""
            stroke_groups = fetch_folded_radicals('CJK')
            return render_template('radical_index.html', stroke_groups=stroke_groups, title='CJK Radical Chart')

        @app.route('/radk_index')
        def radk_index():
            """Display RADK (Radical Array Kanji Dictionary) index organized by radical strokes."""
            try:
                query = text(
                    """
                    SELECT DISTINCT r.rUnicode, r.rRadicalStrokes, u.kDefinition, u.kMandarin
                    FROM radk_index r
                    LEFT JOIN unihan u ON r.rUnicode = u.kUnicode
                    WHERE r.rRadicalStrokes > 0 AND r.rRadicalStrokes <= 20
                    ORDER BY r.rRadicalStrokes ASC, r.rUnicode ASC
                    """
                )
                radicals = db.session.execute(query).mappings().all()
            
                # Group radicals by stroke count
                stroke_groups = []
                current_stroke = None
            
                for radical in radicals:
                    rad_dict = dict(radical)
                    rad_dict['hanzi'] = unicode_to_char(rad_dict.get('rUnicode'))
                
                    # Convert mandarin if available
                    if rad_dict.get('kMandarin'):
                        rad_dict['kMandarin'] = convert_pinyin_tone_numbers_to_marks(rad_dict.get('kMandarin'))
                
                    stroke_count = rad_dict.get('rRadicalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({
                            'stroke_count': stroke_count,
                            'radicals': []
                        })
                
                    stroke_groups[-1]['radicals'].append(rad_dict)
            
                return render_template('radk_index.html', stroke_groups=stroke_groups, title='Hanzi Jiegou Component Index')
            except Exception as e:
                app.logger.exception("Error fetching RADK radicals for index")
                abort(500)

        @app.route('/radk/<runicode>')
        def radk_detail(runicode: str):
            """Display all kanji with a specific RADK radical, grouped by total strokes."""
            try:
                # Use input directly - database stores as-is
                search_val = runicode.strip()
            
                # Get all entries with this radical, ordered by total strokes
                query = text(
                    """
                    SELECT rUnicode, rUnicodeB, rTotalStrokes, rDefinition, rMandarin
                    FROM radk_index
                    WHERE rUnicode = :runicode
                    ORDER BY rTotalStrokes ASC, rUnicodeB ASC
                    """
                )
                rows = db.session.execute(query, {"runicode": search_val}).mappings().all()
            
                # If not found, try with U+ prefix
                if not rows:
                    if not search_val.startswith("U+"):
                        search_val_alt = f"U+{search_val}"
                        rows = db.session.execute(query, {"runicode": search_val_alt}).mappings().all()
                        if rows:
                            search_val = search_val_alt
            
                if not rows:
                    # Log what we searched for to help debug
                    app.logger.info(f"No radk_index entries found for rUnicode='{search_val}'")
                    abort(404)
            
                # Group by total strokes
                stroke_groups = []
                current_stroke = None
            
                for row in rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('rUnicodeB'))
                    if row_dict.get('rMandarin'):
                        row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('rMandarin'))
                    else:
                        row_dict['mandarin'] = ""
                
                    stroke_count = row_dict.get('rTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({
                            'stroke_count': stroke_count,
                            'entries': []
                        })
                
                    stroke_groups[-1]['entries'].append(row_dict)
            
                # Get the radical character for the title
                radical_char = unicode_to_char(search_val) if rows else "?"
            
                return render_template('radk_detail.html', radical_char=radical_char, stroke_groups=stroke_groups)
            except Exception as e:
                app.logger.exception(f"Error fetching RADK radical details for {runicode}")
                abort(500)

        @app.route('/syllable_index')
        def syllable_index():
            """Display all pinyin syllables organized in two tables."""
            try:
                # Load syllables from the JSON file
                syllables_file = os.path.join(BASEDIR, '..', 'syllables.json')
                with open(syllables_file, 'r') as f:
                    syllables = json.load(f)
            
                # Define the table structure with finals (columns) and initials (rows)
                # Split finals into two tiers
                finals_tier1 = ['a', 'ai', 'an', 'ang', 'ao', 'e', 'ei', 'en', 'eng', 'er', 'i', 'ia', 'ian', 'iang', 'iao', 'ie']
                finals_tier2 = ['in', 'ing', 'iong', 'iu', 'o', 'ong', 'ou', 'u', 'ü', 'ua', 'uai', 'uan', 'uang', 'ue', 'üe', 'ui', 'un', 'uo']
                initials = ['', 'b', 'p', 'c', 'ch', 'd', 'f', 'g', 'h', 'j', 'k', 'l', 'm', 'n', 'q', 'r', 's', 'sh', 't', 'w', 'x', 'y', 'z', 'zh']
            
                # Build the table data for tier 1
                table_data_tier1 = []
                for initial in initials:
                    row_syllables = []
                    for final in finals_tier1:
                        syllable = (initial + final).strip()
                        if syllable in syllables:
                            row_syllables.append({'text': syllable, 'exists': True})
                        else:
                            row_syllables.append({'text': None, 'exists': False})
                    table_data_tier1.append(row_syllables)
            
                # Build the table data for tier 2
                table_data_tier2 = []
                for initial in initials:
                    row_syllables = []
                    for final in finals_tier2:
                        syllable = (initial + final).strip()
                        if syllable in syllables:
                            row_syllables.append({'text': syllable, 'exists': True})
                        else:
                            row_syllables.append({'text': None, 'exists': False})
                    table_data_tier2.append(row_syllables)
            
                return render_template('syllable_index.html', 
                                     table_data_tier1=table_data_tier1, 
                                     table_data_tier2=table_data_tier2,
                                     finals_tier1=finals_tier1, 
                                     finals_tier2=finals_tier2,
                                     title='Mandarin Syllable Index')
            except Exception as e:
                app.logger.exception("Error fetching syllable index")
                abort(500)

        @app.route('/syllable/<syllable>')
        def syllable_detail(syllable: str):
            """Display all characters with a specific pinyin syllable.
            If syllable has tone marks (e.g., 'qì'), match that exact tone.
            If syllable has no tone marks (e.g., 'qi'), match any tone of that syllable.
            """
            try:
                syllable = syllable.strip().lower()
            
                # Query for all characters with mandarin readings
                query = text(
                    """
                    SELECT DISTINCT u.kUnicode, u.kDefinition, u.kMandarin, u.kTotalStrokes
                    FROM unihan u
                    WHERE u.kMandarin IS NOT NULL
                    ORDER BY u.kTotalStrokes ASC, u.kUnicode ASC
                    """
                )
            
                rows = db.session.execute(query).mappings().all()
            
                # Helper function to remove tone marks
                def remove_tone_marks(text):
                    return text.lower().replace('ā', 'a').replace('á', 'a').replace('ǎ', 'a').replace('à', 'a').replace('ē', 'e').replace('é', 'e').replace('ě', 'e').replace('è', 'e').replace('ī', 'i').replace('í', 'i').replace('ǐ', 'i').replace('ì', 'i').replace('ō', 'o').replace('ó', 'o').replace('ǒ', 'o').replace('ò', 'o').replace('ū', 'u').replace('ú', 'u').replace('ǔ', 'u').replace('ù', 'u').replace('ǖ', 'v').replace('ǘ', 'v').replace('ǚ', 'v').replace('ǜ', 'v')
            
                # Check if input syllable has tone marks
                syllable_no_tones = remove_tone_marks(syllable)
                has_tone_marks = syllable != syllable_no_tones
            
                # Filter rows that have a matching syllable
                matching_rows = []
                for row in rows:
                    if row.get('kMandarin'):
                        mandarin_with_marks = convert_pinyin_tone_numbers_to_marks(row.get('kMandarin'))
                        mandarin_readings = mandarin_with_marks.split()
                        # Check if any reading matches
                        for reading in mandarin_readings:
                            if has_tone_marks:
                                # Match exact tone when tone marks are in the input
                                if reading.lower() == syllable:
                                    matching_rows.append(row)
                                    break
                            else:
                                # Match any tone when no tone marks in input
                                if remove_tone_marks(reading) == syllable_no_tones:
                                    matching_rows.append(row)
                                    break
            
                if not matching_rows:
                    abort(404)
            
                # Group by stroke count
                stroke_groups = []
                current_stroke = None
            
                for row in matching_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                
                    # Convert mandarin if available
                    if row_dict.get('kMandarin'):
                        row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                        # Find the pinyin that matches this syllable and show it
                        mandarin_readings = row_dict['mandarin'].split()
                        matching_pinyin = None
                        for reading in mandarin_readings:
                            if has_tone_marks:
                                # Match exact tone
                                if reading.lower() == syllable:
                                    matching_pinyin = reading
                                    break
                            else:
                                # Match any tone
                                if remove_tone_marks(reading) == syllable_no_tones:
                                    matching_pinyin = reading
                                    break
                        # Default to first reading if no match found (shouldn't happen)
                        row_dict['pinyin_label'] = matching_pinyin if matching_pinyin else mandarin_readings[0] if mandarin_readings else ""
                    else:
                        row_dict['mandarin'] = ""
                        row_dict['pinyin_label'] = ""
                
                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({
                            'stroke_count': stroke_count,
                            'entries': []
                        })
                
                    stroke_groups[-1]['entries'].append(row_dict)
            
                return render_template('syllable_detail.html', syllable=syllable, stroke_groups=stroke_groups)
            except Exception as e:
                app.logger.exception(f"Error fetching syllable details for {syllable}")
                abort(500)

        @app.route('/convert', methods=['GET', 'POST'])
        def convert():
            """Convert text to HTML entities."""
            result = None
            if request.method == 'POST':
                text_input = request.form.get('text', '')
                # Convert special characters to HTML entities
                result = ""
                for char in text_input:
                    if ord(char) > 127 or char in '<>&"\'':
                        # Convert to HTML entity
                        result += f"&#{ord(char)};"
                    else:
                        result += char
        
            return render_template('convert.html', result=result)

        @app.route('/surname_index')
        def surname_index():
            """Display surname index grouped by stroke count."""
            try:
                query = text("""
                    SELECT nUnicode, nDefinition, nMandarin, 
                           nXing1Count + nXing2Count as total_count,
                           nTotalStrokes
                    FROM names_index 
                    WHERE nXing1Count > 0 
                    ORDER BY nTotalStrokes, total_count DESC
                """)
                results = db.session.execute(query).mappings().fetchall()
            
                # Get max count for bar normalization (from filtered results)
                max_query = text("SELECT max(nXing1Count + nXing2Count) AS max_count FROM names_index WHERE nXing1Count > 0")
                max_result = db.session.execute(max_query).mappings().first()
                max_count = max_result['max_count'] if max_result else 1
            
                # Get totals for percentage calculation
                total_query = text("SELECT sum(nXing1Count + nXing2Count) AS total FROM names_index")
                total_result = db.session.execute(total_query).mappings().first()
                total = total_result['total'] if total_result else 1
            
                # Group by stroke count
                stroke_groups = {}
                for row in results:
                    stroke_val = row['nTotalStrokes']
                    try:
                        strokes = int(stroke_val) if stroke_val and str(stroke_val).strip() else 0
                    except (ValueError, TypeError):
                        strokes = 0
                    if strokes not in stroke_groups:
                        stroke_groups[strokes] = []
                    # Calculate bar_width as percentage of max count (scaled to 85% to prevent overflow)
                    bar_width = (row['total_count'] / max_count * 85) if max_count else 0
                    # Get first pinyin reading only
                    mandarin_full = convert_pinyin_tone_numbers_to_marks(row['nMandarin']) if row['nMandarin'] else ''
                    mandarin_first = mandarin_full.split()[0] if mandarin_full else ''
                    stroke_groups[strokes].append({
                        'unicode': row['nUnicode'],
                        'definition': row['nDefinition'],
                        'mandarin': mandarin_first,
                        'count': row['total_count'],
                        'percentage': round(row['total_count'] / total * 100, 3),
                        'bar_width': bar_width
                    })
            
                return render_template('name_index.html', 
                                     stroke_groups=stroke_groups,
                                     title="Surname Index (Chinese)",
                                     index_type='surname')
            except Exception as e:
                app.logger.exception(f"Error in surname_index: {e}")
                abort(500)

        @app.route('/gn_index')
        def gn_index():
            """Display given name index grouped by stroke count."""
            try:
                query = text("""
                    SELECT nUnicode, nDefinition, nMandarin,
                           nMing1Count + nMing2Count as total_count,
                           nTotalStrokes
                    FROM names_index
                    WHERE nMing1Count > 0 OR nMing2Count > 0
                    ORDER BY nTotalStrokes, total_count DESC
                """)
                results = db.session.execute(query).mappings().fetchall()
            
                # Get max count for bar normalization (from filtered results)
                max_query = text("SELECT max(nMing1Count + nMing2Count) AS max_count FROM names_index WHERE nMing1Count > 0 OR nMing2Count > 0")
                max_result = db.session.execute(max_query).mappings().first()
                max_count = max_result['max_count'] if max_result else 1
            
                total_query = text("SELECT sum(nMing1Count + nMing2Count) AS total FROM names_index WHERE nMing1Count > 0 OR nMing2Count > 0")
                total_result = db.session.execute(total_query).mappings().first()
                total = total_result['total'] if total_result else 1
            
                stroke_groups = {}
                for row in results:
                    stroke_val = row['nTotalStrokes']
                    try:
                        strokes = int(stroke_val) if stroke_val and str(stroke_val).strip() else 0
                    except (ValueError, TypeError):
                        strokes = 0
                    if strokes not in stroke_groups:
                        stroke_groups[strokes] = []
                    # Calculate bar_width as percentage of max count (scaled to 85% to prevent overflow)
                    bar_width = (row['total_count'] / max_count * 85) if max_count else 0
                    # Get first pinyin reading only
                    mandarin_full = convert_pinyin_tone_numbers_to_marks(row['nMandarin']) if row['nMandarin'] else ''
                    mandarin_first = mandarin_full.split()[0] if mandarin_full else ''
                    stroke_groups[strokes].append({
                        'unicode': row['nUnicode'],
                        'definition': row['nDefinition'],
                        'mandarin': mandarin_first,
                        'count': row['total_count'],
                        'percentage': round(row['total_count'] / total * 100, 3),
                        'bar_width': bar_width
                    })
            except Exception as e:
                app.logger.exception(f"Error in gn_index: {e}")
                abort(500)
        
            return render_template('name_index.html',
                                 stroke_groups=stroke_groups,
                                 title="Given Name Index (Chinese)",
                                 index_type='gn')

        @app.route('/bgn_index')
        def bgn_index():
            """Display male given name index grouped by stroke count."""
            try:
                query = text("""
                    SELECT nUnicode, nDefinition, nMandarin,
                           nMaleCount as total_count,
                           nTotalStrokes
                    FROM names_index
                    WHERE nMaleCount > 0 AND nFemaleCount < 1
                    ORDER BY nTotalStrokes, total_count DESC
                """)
                results = db.session.execute(query).mappings().fetchall()
            
                # Get max count for bar normalization
                max_query = text("SELECT max(nMaleCount) AS max_count FROM names_index WHERE nMaleCount > 0 AND nFemaleCount < 1")
                max_result = db.session.execute(max_query).mappings().first()
                max_count = max_result['max_count'] if max_result else 1
            
                total_query = text("SELECT sum(nMaleCount) AS total FROM names_index WHERE nMaleCount > 0 AND nFemaleCount < 1")
                total_result = db.session.execute(total_query).mappings().first()
                total = total_result['total'] if total_result else 1
            
                stroke_groups = {}
                for row in results:
                    stroke_val = row['nTotalStrokes']
                    try:
                        strokes = int(stroke_val) if stroke_val and str(stroke_val).strip() else 0
                    except (ValueError, TypeError):
                        strokes = 0
                    if strokes not in stroke_groups:
                        stroke_groups[strokes] = []
                    # Calculate bar_width as percentage of max count (scaled to 85% to prevent overflow)
                    bar_width = (row['total_count'] / max_count * 85) if max_count else 0
                    # Get first pinyin reading only
                    mandarin_full = convert_pinyin_tone_numbers_to_marks(row['nMandarin']) if row['nMandarin'] else ''
                    mandarin_first = mandarin_full.split()[0] if mandarin_full else ''
                    stroke_groups[strokes].append({
                        'unicode': row['nUnicode'],
                        'definition': row['nDefinition'],
                        'mandarin': mandarin_first,
                        'count': row['total_count'],
                        'percentage': round(row['total_count'] / total * 100, 3),
                        'bar_width': bar_width
                    })
            
                return render_template('name_index.html',
                                     stroke_groups=stroke_groups,
                                     title="Male Given Name Index (Chinese)",
                                     index_type='bgn')
            except Exception as e:
                app.logger.exception(f"Error in bgn_index: {e}")
                abort(500)

        @app.route('/ggn_index')
        def ggn_index():
            """Display female given name index grouped by stroke count."""
            try:
                query = text("""
                    SELECT nUnicode, nDefinition, nMandarin,
                           nFemaleCount as total_count,
                           nTotalStrokes
                    FROM names_index
                    WHERE nFemaleCount > 0 AND nMaleCount < 1
                    ORDER BY nTotalStrokes, total_count DESC
                """)
                results = db.session.execute(query).mappings().fetchall()
            
                # Get max count for bar normalization
                max_query = text("SELECT max(nFemaleCount) AS max_count FROM names_index WHERE nFemaleCount > 0 AND nMaleCount < 1")
                max_result = db.session.execute(max_query).mappings().first()
                max_count = max_result['max_count'] if max_result else 1
            
                total_query = text("SELECT sum(nFemaleCount) AS total FROM names_index WHERE nFemaleCount > 0 AND nMaleCount < 1")
                total_result = db.session.execute(total_query).mappings().first()
                total = total_result['total'] if total_result else 1
            
                stroke_groups = {}
                for row in results:
                    stroke_val = row['nTotalStrokes']
                    try:
                        strokes = int(stroke_val) if stroke_val and str(stroke_val).strip() else 0
                    except (ValueError, TypeError):
                        strokes = 0
                    if strokes not in stroke_groups:
                        stroke_groups[strokes] = []
                    # Calculate bar_width as percentage of max count (scaled to 85% to prevent overflow)
                    bar_width = (row['total_count'] / max_count * 85) if max_count else 0
                    # Get first pinyin reading only
                    mandarin_full = convert_pinyin_tone_numbers_to_marks(row['nMandarin']) if row['nMandarin'] else ''
                    mandarin_first = mandarin_full.split()[0] if mandarin_full else ''
                    stroke_groups[strokes].append({
                        'unicode': row['nUnicode'],
                        'definition': row['nDefinition'],
                        'mandarin': mandarin_first,
                        'count': row['total_count'],
                        'percentage': round(row['total_count'] / total * 100, 3),
                        'bar_width': bar_width,
                        'bar_color': 'dustyrose'
                    })
            
                return render_template('name_index.html',
                                     stroke_groups=stroke_groups,
                                     title="Female Given Name Index (Chinese)",
                                     index_type='ggn')
            except Exception as e:
                app.logger.exception(f"Error in ggn_index: {e}")
                abort(500)

        @app.route('/agn_index')
        def agn_index():
            """Display ambigender given name index grouped by stroke count."""
            try:
                query = text("""
                    SELECT nUnicode, nDefinition, nMandarin,
                           nMaleCount, nFemaleCount,
                           nMaleCount + nFemaleCount as total_count,
                           nTotalStrokes
                    FROM names_index
                    WHERE nFemaleCount > 0 AND nMaleCount > 0
                    ORDER BY nTotalStrokes, total_count DESC
                """)
                results = db.session.execute(query).mappings().fetchall()
            
                # Get max count for bar normalization (from filtered results)
                max_query = text("SELECT max(nMaleCount + nFemaleCount) AS max_count FROM names_index WHERE nFemaleCount > 0 AND nMaleCount > 0")
                max_result = db.session.execute(max_query).mappings().first()
                max_count = max_result['max_count'] if max_result else 1
            
                total_query = text("SELECT sum(nMaleCount + nFemaleCount) AS total FROM names_index WHERE nFemaleCount > 0 AND nMaleCount > 0")
                total_result = db.session.execute(total_query).mappings().first()
                total = total_result['total'] if total_result else 1
            
                stroke_groups = {}
                for row in results:
                    stroke_val = row['nTotalStrokes']
                    try:
                        strokes = int(stroke_val) if stroke_val and str(stroke_val).strip() else 0
                    except (ValueError, TypeError):
                        strokes = 0
                    if strokes not in stroke_groups:
                        stroke_groups[strokes] = []
                    # Calculate bar widths as percentage of max count (scaled to 85% to prevent overflow)
                    bar_width = (row['total_count'] / max_count * 85) if max_count else 0
                    # For gender bars, use the same normalization as the overall frequency bar
                    male_bar_width = (row['nMaleCount'] / max_count * 85) if max_count else 0
                    female_bar_width = (row['nFemaleCount'] / max_count * 85) if max_count else 0
                    # Get first pinyin reading only
                    mandarin_full = convert_pinyin_tone_numbers_to_marks(row['nMandarin']) if row['nMandarin'] else ''
                    mandarin_first = mandarin_full.split()[0] if mandarin_full else ''
                    stroke_groups[strokes].append({
                        'unicode': row['nUnicode'],
                        'definition': row['nDefinition'],
                        'mandarin': mandarin_first,
                        'male_count': row['nMaleCount'],
                        'female_count': row['nFemaleCount'],
                        'count': row['total_count'],
                        'percentage': round(row['total_count'] / total * 100, 3),
                        'bar_width': bar_width,
                        'male_bar_width': male_bar_width,
                        'female_bar_width': female_bar_width
                    })
            
                return render_template('name_index.html',
                                     stroke_groups=stroke_groups,
                                     title="Ambigender Given Name Index (Chinese)",
                                     index_type='agn')
            except Exception as e:
                app.logger.exception(f"Error in agn_index: {e}")
                abort(500)

        @app.route('/school_index/<int:grade>')
        def school_index(grade: int):
            """Display Hong Kong school system characters by grade level (1-6)."""
            try:
                # Validate grade
                if grade < 1 or grade > 6:
                    abort(404)
            
                # Get the display mode (traditional vs simplified)
                mode = request.args.get('mode', 'traditional').lower()
                if mode not in ['traditional', 'simplified']:
                    mode = 'traditional'
            
                # Get all unihan entries with this grade level
                query = text(
                    f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kMandarin, kTotalStrokes,
                           kTraditionalVariant, kSimplifiedVariant, kGradeLevel
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND kGradeLevel = :grade AND kTotalStrokes IS NOT NULL AND kTotalStrokes != '' AND CAST(kTotalStrokes AS INTEGER) > 0
                    ORDER BY CAST(kTotalStrokes AS INTEGER) ASC
                    """
                )
                rows = db.session.execute(query, {"grade": grade}).mappings().all()
            
                if not rows:
                    abort(404)
            
                # Group by stroke count
                stroke_groups = []
                current_stroke = None
            
                for row in rows:
                    row_dict = dict(row)
                
                    # Filter based on mode
                    if mode == 'traditional':
                        # Skip characters that have simplified variants
                        if row_dict.get('kSimplifiedVariant'):
                            continue
                        unicode_to_display = row_dict.get('kUnicode')
                        # Mark if this character has a traditional variant (for display purposes)
                        row_dict['has_traditional_variant'] = bool(row_dict.get('kTraditionalVariant'))
                    else:  # simplified
                        # Skip characters that have traditional variants
                        if row_dict.get('kTraditionalVariant'):
                            continue
                        unicode_to_display = row_dict.get('kUnicode')
                        # Mark if this character has a simplified variant (for display purposes)
                        row_dict['has_simplified_variant'] = bool(row_dict.get('kSimplifiedVariant'))
                
                    row_dict['hanzi'] = unicode_to_char(unicode_to_display)
                    # Keep kUnicode as the original for the template
                    row_dict['kUnicode'] = unicode_to_display
                
                    # Convert mandarin if available
                    if row_dict.get('kMandarin'):
                        row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                    else:
                        row_dict['mandarin'] = ""
                
                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({
                            'stroke_count': stroke_count,
                            'hanzi': []
                        })
                
                    stroke_groups[-1]['hanzi'].append(row_dict)
            
                title = f"Grade {grade} Characters ({mode.capitalize()})"
                # Create a dummy radical object for the template header (not needed for school_index.html but good to have)
                return render_template('school_index.html', 
                                     stroke_groups=stroke_groups, 
                                     title=title,
                                     mode=mode,
                                     grade=grade)
            except Exception as e:
                app.logger.exception(f"Error fetching school_index for grade {grade}")
                abort(500)

        @app.route('/usenet_index/<int:frequency>')
        def usenet_index(frequency: int):
            """Display characters by USENET frequency (1-3)."""
            try:
                # Validate frequency
                if frequency < 1 or frequency > 3:
                    abort(404)
            
                # Get the display mode (traditional vs simplified)
                mode = request.args.get('mode', 'traditional').lower()
                if mode not in ['traditional', 'simplified']:
                    mode = 'traditional'
            
                # Get all unihan entries with this frequency level
                query = text(
                    f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kMandarin, kTotalStrokes,
                           kTraditionalVariant, kSimplifiedVariant, kFrequency
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND kFrequency = :frequency AND kTotalStrokes IS NOT NULL AND kTotalStrokes != '' AND CAST(kTotalStrokes AS INTEGER) > 0
                    ORDER BY CAST(kTotalStrokes AS INTEGER) ASC
                    """
                )
                rows = db.session.execute(query, {"frequency": frequency}).mappings().all()
            
                if not rows:
                    abort(404)
            
                # Group by stroke count
                stroke_groups = []
                current_stroke = None
            
                for row in rows:
                    row_dict = dict(row)
                
                    # Filter based on mode
                    if mode == 'traditional':
                        # Skip characters that have simplified variants
                        if row_dict.get('kSimplifiedVariant'):
                            continue
                        unicode_to_display = row_dict.get('kUnicode')
                        # Mark if this character has a traditional variant (for display purposes)
                        row_dict['has_traditional_variant'] = bool(row_dict.get('kTraditionalVariant'))
                    else:  # simplified
                        # Skip characters that have traditional variants
                        if row_dict.get('kTraditionalVariant'):
                            continue
                        unicode_to_display = row_dict.get('kUnicode')
                        # Mark if this character has a simplified variant (for display purposes)
                        row_dict['has_simplified_variant'] = bool(row_dict.get('kSimplifiedVariant'))
                
                    row_dict['hanzi'] = unicode_to_char(unicode_to_display)
                    # Keep kUnicode as the original for the template
                    row_dict['kUnicode'] = unicode_to_display
                
                    # Convert mandarin if available
                    if row_dict.get('kMandarin'):
                        row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                    else:
                        row_dict['mandarin'] = ""
                
                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({
                            'stroke_count': stroke_count,
                            'hanzi': []
                        })
                
                    stroke_groups[-1]['hanzi'].append(row_dict)
            
                return render_template('usenet_index.html', 
                                     stroke_groups=stroke_groups, 
                                     mode=mode,
                                     frequency=frequency)
            except Exception as e:
                app.logger.exception(f"Error fetching usenet_index for frequency {frequency}")
                abort(500)

        @app.route('/index/<int:radical_id>')
        def radical_detail(radical_id: int):
            """Display all hanzi characters with a specific radical."""
            try:
                # Get the radical info
                radical_query = text(
                    """
                    SELECT r.kRadicalID, r.kUnicode, r.kRadicalStrokes, r.kMandarin, u.kDefinition
                    FROM unihan_radicals r
                    LEFT JOIN unihan u ON r.kUnicode = u.kUnicode
                    WHERE r.kRadicalID = :radical_id 
                    LIMIT 1
                    """
                )
                radical_row = db.session.execute(radical_query, {"radical_id": radical_id}).mappings().first()
            
                if not radical_row:
                    abort(404)
            
                radical_info = dict(radical_row)
                radical_info['hanzi'] = unicode_to_char(radical_info.get('kUnicode'))
                if radical_info.get('kMandarin'):
                    radical_info['mandarin'] = convert_pinyin_tone_numbers_to_marks(radical_info.get('kMandarin'))
                else:
                    radical_info['mandarin'] = ""
            
                # Get alternate forms (other Unicode values with the same radical ID)
                alternate_query = text(
                    """
                    SELECT kUnicode FROM unihan_radicals
                    WHERE kRadicalID = :radical_id AND kUnicode != :primary_unicode
                    ORDER BY kUnicode ASC
                    """
                )
                alternate_rows = db.session.execute(alternate_query, {"radical_id": radical_id, "primary_unicode": radical_info.get('kUnicode')}).fetchall()
                radical_info['alternate_forms'] = [unicode_to_char(row[0]) for row in alternate_rows]
            
                # Get all unihan entries with this radical, ordered by stroke count
                unihan_query = text(
                    f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kMandarin, kTotalStrokes,
                           kTraditionalVariant, kSimplifiedVariant
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND kUnicodeRadical = :radical_id AND kTotalStrokes IS NOT NULL AND kTotalStrokes != '' AND CAST(kTotalStrokes AS INTEGER) > 0
                    ORDER BY CAST(kTotalStrokes AS INTEGER) ASC
                    """
                )
                unihan_rows = db.session.execute(unihan_query, {"radical_id": radical_id}).mappings().all()
            
                # Convert to list with character representations
                unihan_list = []
                current_stroke_group = None
                stroke_groups = []
            
                for row in unihan_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                
                    # Add pronunciation if available
                    if row_dict.get('kMandarin'):
                        row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                    else:
                        row_dict['mandarin'] = ""
                
                    # Group by total stroke count
                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke_group:
                        current_stroke_group = stroke_count
                        stroke_groups.append({
                            'stroke_count': stroke_count,
                            'hanzi': []
                        })
                
                    stroke_groups[-1]['hanzi'].append(row_dict)
            
                return render_template('radical_detail.html', radical=radical_info, stroke_groups=stroke_groups)
            except Exception as e:
                app.logger.exception(f"Error fetching radical detail for {radical_id}")
                abort(500)

        @app.route('/zi/')
        def zi_root():
            row = fetch_first_unihan_row()
            if not row:
                abort(404)
            return render_template('zi.html', initial_row_id=row["row_id"])

        @app.route('/unihan/batch')
        def unihan_batch():
            size = request.args.get('size', 17, type=int)
            start = request.args.get('start', 0, type=int)

            size = max(1, min(size, 25))
            start = max(0, start)

            try:
                total_query = text(f"SELECT COUNT(1) FROM unihan WHERE {UNIHAN_FILTER}")
                total = db.session.execute(total_query).scalar() or 0
            except Exception:
                app.logger.exception("Unable to count rows in unihan table")
                return jsonify({"error": "unihan table unavailable"}), 500

            if total == 0:
                return jsonify({
                    "items": [],
                    "total": 0,
                    "start": 0,
                    "size": size,
                    "next_start": 0,
                    "prev_start": 0,
                })

            start = start % total
            window = min(size, total)

            center_row_id = request.args.get('center_row_id', type=int)

            if center_row_id:
                exists_query = text(
                    f"SELECT 1 FROM unihan WHERE {UNIHAN_FILTER} AND rowid = :row_id"
                )
                exists = db.session.execute(exists_query, {"row_id": center_row_id}).first()
                if exists:
                    center_index_query = text(
                        f"SELECT COUNT(1) FROM unihan WHERE {UNIHAN_FILTER} AND rowid < :row_id"
                    )
                    center_index = db.session.execute(
                        center_index_query, {"row_id": center_row_id}
                    ).scalar() or 0
                    half_window = window // 2
                    start = (center_index - half_window) % total

            def fetch(limit: int, offset: int):
                query = text(
                    "SELECT rowid AS row_id, kUnicode, kMandarin FROM unihan "
                    f"WHERE {UNIHAN_FILTER} "
                    "ORDER BY rowid LIMIT :limit OFFSET :offset"
                )
                return db.session.execute(query, {"limit": limit, "offset": offset}).mappings().all()

            rows = fetch(window, start)
            fetched = len(rows)

            if fetched < window and fetched < total:
                wrap_limit = min(window - fetched, total - fetched)
                if wrap_limit > 0:
                    rows += fetch(wrap_limit, 0)

            items = []
            for row in rows:
                raw_code = row.get("kUnicode")
                mandarin = convert_pinyin_tone_numbers_to_marks(row.get("kMandarin") or "")
                mandarin_first = mandarin.split()[0] if mandarin else ""
                items.append({
                    "id": row.get("row_id"),
                    "unicode": raw_code,
                    "hanzi": unicode_to_char(raw_code),
                    "mandarin": mandarin_first,
                })

            step = 1
            next_start = (start + step) % total
            prev_start = (start - step) % total

            return jsonify({
                "items": items,
                "total": total,
                "start": start,
                "size": window,
                "step": step,
                "next_start": next_start,
                "prev_start": prev_start,
            })

        @app.route('/unihan/detail/<int:row_id>')
        def unihan_detail(row_id: int):
            query = text(
                """
                SELECT rowid AS row_id, *
                FROM unihan
                WHERE rowid = :row_id
                """
            )

            row = db.session.execute(query, {"row_id": row_id}).mappings().first()

            if not row:
                return jsonify({"error": "Not found"}), 404

            radical_num, strokes_without = parse_rs_unicode(row.get("kRSUnicode"))
            total_strokes = parse_total_strokes(row.get("kTotalStrokes"))

            # Look up the radical glyph using kUnicodeRadical (which is a radical ID)
            radical_char = None
            radical_id = row.get("kUnicodeRadical")
            if radical_id:
                try:
                    radical_id_num = int(radical_id)
                    radical_query = text(
                        """
                        SELECT kUnicode FROM unihan_radicals
                        WHERE kRadicalID = :radical_id
                        LIMIT 1
                        """
                    )
                    radical_row = db.session.execute(
                        radical_query, 
                        {"radical_id": radical_id_num}
                    ).mappings().first()
                    if radical_row:
                        radical_char = unicode_to_char(radical_row.get("kUnicode"))
                    # Use the radical ID as the radical number
                    radical_num = radical_id_num
                except (ValueError, TypeError):
                    pass
        
            if not radical_char:
                # Fall back to Kangxi radical if lookup failed
                radical_char = kangxi_radical_char(radical_num)

            # Helper function to format Japanese readings with hiragana and romaji links
            def format_japanese_reading(reading_str: str, mode: str) -> str:
                """
                Format Japanese reading as:
                <a href="/search/japanese/{mode}/hiragana">hiragana</a> (<a href="/search/japanese/romaji/romaji">romaji</a>)
                with only the romaji text inside the parentheses as a link, and both links styled like the Chinese pinyin links.
                """
                if not reading_str:
                    return ""
                hiragana_forms = reading_str.split()
                formatted = []
                for hiragana in hiragana_forms:
                    romaji = hiragana_to_romaji(hiragana).lower()
                    hiragana_link = f'<a href="/search/japanese/{mode}/{hiragana}" style="color: var(--liddell); text-decoration: none;">{hiragana}</a>'
                    romaji_link = f'<a href="/search/japanese/romaji/{romaji}" style="color: var(--liddell); text-decoration: none;">{romaji}</a>'
                    formatted.append(f'{hiragana_link} ({romaji_link})')
                return " ".join(formatted)

            korean_html, korean_plain = format_korean_reading(row.get("kKorean") or "")

            detail = {
                "row_id": row_id,
                "unicode": row.get("kUnicode"),
                "hanzi": unicode_to_char(row.get("kUnicode")),
                "radical_number": radical_num,
                "radical_char": radical_char,
                "strokes_without_radical": strokes_without,
                "strokes_with_radical": total_strokes,
                "definition": row.get("kDefinition") or "",
                "mandarin": convert_pinyin_tone_numbers_to_marks(row.get("kMandarin") or ""),
                "cantonese": (row.get("kCantonese") or "").lower(),
                "japanese_on_html": format_japanese_reading(romaji_to_hiragana(row.get("kJapaneseOn") or ""), "on"),
                "japanese_kun_html": format_japanese_reading(romaji_to_hiragana(row.get("kJapaneseKun") or ""), "kun"),
                "japanese_on": romaji_to_hiragana(row.get("kJapaneseOn") or ""),
                "japanese_kun": romaji_to_hiragana(row.get("kJapaneseKun") or ""),
                "korean_html": korean_html,
                "korean": korean_plain,
                "vietnamese": row.get("kVietnamese") or "",
            }

            if detail["strokes_with_radical"] is None and strokes_without is not None:
                detail["strokes_with_radical"] = strokes_without

            return jsonify(detail)

        @app.route('/unihan/radicals')
        def unihan_radicals():
            """Return a list of all radicals for the slider, filtered by stroke count"""
            query = text(
                """
                SELECT r.kRadicalID, r.kUnicode, r.kRadicalStrokes, r.kMandarin
                FROM unihan_radicals r
                WHERE r.kRadicalStrokes IS NOT NULL AND r.kRadicalStrokes != ''
                ORDER BY CAST(r.kRadicalStrokes AS INTEGER) ASC, r.kRadicalID ASC
                """
            )
        
            rows = db.session.execute(query).mappings().all()
            radicals = [
                {
                    "kRadicalID": int(row.get("kRadicalID")),
                    "hanzi": unicode_to_char(row.get("kUnicode")),
                    "kRadicalStrokes": row.get("kRadicalStrokes"),
                    "mandarin": convert_pinyin_tone_numbers_to_marks(row.get("kMandarin") or "").split()[0] if row.get("kMandarin") else "",
                }
                for row in rows
            ]
        
            return jsonify({"radicals": radicals})

        @app.route('/zi/today')
        def zi_today():
            """Display today's hanzi using proprietary algorithm™ (date-based selection)."""
            try:
                # Get count of hanzi with GIF
                count_query = text("SELECT COUNT(*) as count FROM unihan WHERE kHasGIF = '1'")
                count_result = db.session.execute(count_query).mappings().first()
                count = count_result['count'] if count_result else 0
            
                if count == 0:
                    abort(404)
            
                # Generate index using today's date
                today = int(__import__('datetime').datetime.now().strftime("%d%m%Y"))
                index = today % count
            
                # Get the codepoint at that index
                query = text("SELECT kUnicode FROM unihan WHERE kHasGIF = '1' LIMIT :limit OFFSET :offset")
                row = db.session.execute(query, {"limit": 1, "offset": index}).mappings().first()
            
                if not row:
                    abort(404)
            
                # Redirect to the actual zi_detail page
                return redirect(url_for('zi_detail', codepoint=row['kUnicode']))
            except Exception as e:
                app.logger.exception("Error fetching today's hanzi")
                abort(500)

        @app.route('/zi/random')
        def zi_random():
            """Display a random hanzi from the pool with GIF."""
            try:
                # Get count of hanzi with GIF
                count_query = text("SELECT COUNT(*) as count FROM unihan WHERE kHasGIF = '1'")
                count_result = db.session.execute(count_query).mappings().first()
                count = count_result['count'] if count_result else 0
            
                if count == 0:
                    abort(404)
            
                # Generate random index
                index = random.randint(0, count - 1)
            
                # Get the codepoint at that index
                query = text("SELECT kUnicode FROM unihan WHERE kHasGIF = '1' LIMIT :limit OFFSET :offset")
                row = db.session.execute(query, {"limit": 1, "offset": index}).mappings().first()
            
                if not row:
                    abort(404)
            
                # Redirect to the actual zi_detail page
                return redirect(url_for('zi_detail', codepoint=row['kUnicode']))
            except Exception as e:
                app.logger.exception("Error fetching random hanzi")
                abort(500)

        @app.route('/zi/<codepoint>')
        def zi_detail(codepoint: str):
            normalized = None
            try:
                normalized = normalize_unicode_input(codepoint)
            except ValueError:
                try:
                    normalized = normalize_unicode_input(f"{int(codepoint, 16):X}")
                except ValueError:
                    row = fetch_first_unihan_row()
                    if not row:
                        abort(404)
                    return render_template('zi.html', initial_row_id=row["row_id"])
        
            app.logger.info(f"Looking for codepoint: {codepoint}, normalized to: {normalized}")
        
            query = text(
                f"""
                SELECT rowid AS row_id
                FROM unihan
                WHERE {UNIHAN_FILTER} AND kUnicode = :code
                LIMIT 1
                """
            )

            row = db.session.execute(query, {"code": normalized}).mappings().first()
        
            if not row:
                app.logger.warning(f"Character not found for {normalized}, checking sample Unicode values...")
                sample_query = text("SELECT DISTINCT kUnicode FROM unihan LIMIT 5")
                samples = db.session.execute(sample_query).scalars().all()
                app.logger.info(f"Sample kUnicode values in DB: {samples}")
            
                row = fetch_first_unihan_row()
                if not row:
                    abort(404)

            return render_template('zi.html', initial_row_id=row["row_id"])

        @app.route('/cedict/entries/<codepoint>')
        def get_cedict_entries(codepoint: str):
            """Get CEDICT entries for a given Unicode codepoint."""
            normalized = None
            try:
                normalized = normalize_unicode_input(codepoint)
            except ValueError:
                return jsonify({"error": "Invalid codepoint"}), 400
        
            # cedict_index may store codes in lowercase, so try both
            normalized_lower = normalized.lower()
        
            # Get entries where this character is the first character (cPosition = 1)
            primary_query = text(
                """
                SELECT ce.cID, ce.cUnicode, ce.cPinyin, ce.cDefinition, ce.cSimpOrTrad, ci.cPosition
                FROM cedict_index ci
                JOIN cedict_entries ce ON ci.cID = ce.cID
                WHERE LOWER(ci.cUnicode) = :code AND ci.cPosition = '1'
                ORDER BY ce.cID
                """
            )
        
            # Get entries where this character appears later (cPosition != 1)
            secondary_query = text(
                """
                SELECT ce.cID, ce.cUnicode, ce.cPinyin, ce.cDefinition, ce.cSimpOrTrad, ci.cPosition
                FROM cedict_index ci
                JOIN cedict_entries ce ON ci.cID = ce.cID
                WHERE LOWER(ci.cUnicode) = :code AND ci.cPosition != '1'
                ORDER BY ce.cID
                """
            )
        
            primary_rows = db.session.execute(primary_query, {"code": normalized_lower}).mappings().all()
            secondary_rows = db.session.execute(secondary_query, {"code": normalized_lower}).mappings().all()
        
            # Convert HTML entities to actual characters
            def convert_html_entity_to_char(entity_str):
                """Convert HTML entity string like '&#x5c0f;' or '&#x6df5;&#x8b58;' to actual characters"""
                if not entity_str:
                    return entity_str
            
                result = ""
                i = 0
                while i < len(entity_str):
                    if entity_str[i:i+3] == '&#x':
                        # Find the closing semicolon
                        end = entity_str.find(';', i)
                        if end != -1:
                            hex_code = entity_str[i+3:end]
                            try:
                                code_point = int(hex_code, 16)
                                result += chr(code_point)
                                i = end + 1
                            except (ValueError, OverflowError):
                                result += entity_str[i]
                                i += 1
                        else:
                            result += entity_str[i]
                            i += 1
                    else:
                        result += entity_str[i]
                        i += 1
                return result
        
            # Add hanzi field to each entry
            primary_list = []
            for row in primary_rows:
                row_dict = dict(row)
                row_dict['hanzi'] = convert_html_entity_to_char(row_dict.get('cUnicode', ''))
                primary_list.append(row_dict)
        
            secondary_list = []
            for row in secondary_rows:
                row_dict = dict(row)
                row_dict['hanzi'] = convert_html_entity_to_char(row_dict.get('cUnicode', ''))
                secondary_list.append(row_dict)
        
            entries = {
                "primary": primary_list,
                "secondary": secondary_list,
                "codepoint": normalized,
            }
        
            return jsonify(entries)

        @app.route('/cedict/search/<term>')
        def search_cedict_by_definition(term: str):
            """Search CEDICT entries by English definition."""
            term = term.strip()
            if not term:
                return jsonify({"primary": [], "secondary": []})
        
            try:
                # Search for entries where this term appears in the definition
                # Use word boundary pattern: ' term ' and also exact match
                search_pattern = f'% {term} %'
            
                primary_query = text("""
                    SELECT DISTINCT ce.cID, ce.cUnicode, ce.cPinyin, ce.cDefinition, ce.cSimpOrTrad
                    FROM cedict_entries ce
                    JOIN cedict_index ci ON ce.cID = ci.cID
                    WHERE (ce.cDefinition LIKE :pattern OR ce.cDefinition LIKE :exact)
                    AND ci.cPosition = '1'
                    ORDER BY ce.cID
                    LIMIT 50
                """)
            
                secondary_query = text("""
                    SELECT DISTINCT ce.cID, ce.cUnicode, ce.cPinyin, ce.cDefinition, ce.cSimpOrTrad
                    FROM cedict_entries ce
                    JOIN cedict_index ci ON ce.cID = ci.cID
                    WHERE (ce.cDefinition LIKE :pattern OR ce.cDefinition LIKE :exact)
                    AND ci.cPosition != '1'
                    ORDER BY ce.cID
                    LIMIT 50
                """)
            
                primary_rows = db.session.execute(primary_query, {
                    'pattern': search_pattern,
                    'exact': term
                }).mappings().all()
            
                secondary_rows = db.session.execute(secondary_query, {
                    'pattern': search_pattern,
                    'exact': term
                }).mappings().all()
            
                # Helper function to convert HTML entities to characters
                def convert_html_entity_to_char(entity_str):
                    """Convert HTML entity string like '&#x5c0f;' or '&#x6df5;&#x8b58;' to actual characters"""
                    if not entity_str:
                        return entity_str
                
                    result = ""
                    i = 0
                    while i < len(entity_str):
                        if entity_str[i:i+3] == '&#x':
                            end = entity_str.find(';', i)
                            if end != -1:
                                hex_code = entity_str[i+3:end]
                                try:
                                    code_point = int(hex_code, 16)
                                    result += chr(code_point)
                                    i = end + 1
                                except (ValueError, OverflowError):
                                    result += entity_str[i]
                                    i += 1
                            else:
                                result += entity_str[i]
                                i += 1
                        else:
                            result += entity_str[i]
                            i += 1
                    return result
            
                # Convert rows to dictionaries with hanzi field
                primary_list = []
                for row in primary_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = convert_html_entity_to_char(row_dict.get('cUnicode', ''))
                    primary_list.append(row_dict)
            
                secondary_list = []
                for row in secondary_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = convert_html_entity_to_char(row_dict.get('cUnicode', ''))
                    secondary_list.append(row_dict)
            
                return jsonify({
                    "primary": primary_list,
                    "secondary": secondary_list
                })
        
            except Exception as e:
                app.logger.exception(f"Error searching CEDICT for term={term}")
                return jsonify({"primary": [], "secondary": [], "error": str(e)}), 500

        @app.route('/edict/search/<term>')
        def search_edict_by_kana(term: str):
            """Search EDICT entries by Japanese kana (On or Kun reading)."""
            term = term.strip()
            if not term:
                return jsonify({"entries": []})
        
            try:
                # Search for entries where this kana appears in the cKana field
                # Use word boundary pattern: space-separated kana readings
                search_pattern = f'% {term} %'
            
                query = text("""
                    SELECT DISTINCT ee.cID, ee.cUnicode, ee.cKana, ee.cDefinition
                    FROM edict_entries ee
                    WHERE (ee.cKana LIKE :pattern OR ee.cKana LIKE :exact)
                    ORDER BY ee.cID
                    LIMIT 100
                """)
            
                rows = db.session.execute(query, {
                    'pattern': search_pattern,
                    'exact': term
                }).mappings().all()
            
                # Helper function to convert HTML entities to characters
                def convert_html_entity_to_char(entity_str):
                    """Convert HTML entity string like '&#x5c0f;' or '&#x6df5;&#x8b58;' to actual characters"""
                    if not entity_str:
                        return entity_str
                
                    result = ""
                    i = 0
                    while i < len(entity_str):
                        if entity_str[i:i+3] == '&#x':
                            end = entity_str.find(';', i)
                            if end != -1:
                                hex_code = entity_str[i+3:end]
                                try:
                                    code_point = int(hex_code, 16)
                                    result += chr(code_point)
                                    i = end + 1
                                except (ValueError, OverflowError):
                                    result += entity_str[i]
                                    i += 1
                            else:
                                result += entity_str[i]
                                i += 1
                        else:
                            result += entity_str[i]
                            i += 1
                    return result
            
                # Convert rows to dictionaries with hanzi field
                entries_list = []
                for row in rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = convert_html_entity_to_char(row_dict.get('cUnicode', ''))
                    entries_list.append(row_dict)
            
                return jsonify({"entries": entries_list})
        
            except Exception as e:
                app.logger.exception(f"Error searching EDICT for term={term}")
                return jsonify({"entries": [], "error": str(e)}), 500

        @app.route('/edict/search/by-unicode/<unicode_codes>')
        def search_edict_by_unicode(unicode_codes: str):
            """Search EDICT entries by kanji Unicode values (HTML entities or codepoints)."""
            unicode_codes = unicode_codes.strip()
            if not unicode_codes:
                return jsonify({"entries": []})
        
            try:
                # Helper function to convert HTML entities to characters
                def convert_html_entity_to_char(entity_str):
                    """Convert HTML entity string like '&#x5c0f;' or '&#x6df5;&#x8b58;' to actual characters"""
                    if not entity_str:
                        return entity_str
                
                    result = ""
                    i = 0
                    while i < len(entity_str):
                        if entity_str[i:i+3] == '&#x':
                            end = entity_str.find(';', i)
                            if end != -1:
                                hex_code = entity_str[i+3:end]
                                try:
                                    code_point = int(hex_code, 16)
                                    result += chr(code_point)
                                    i = end + 1
                                except (ValueError, OverflowError):
                                    result += entity_str[i]
                                    i += 1
                            else:
                                result += entity_str[i]
                                i += 1
                        else:
                            result += entity_str[i]
                            i += 1
                    return result
            
                # Parse the unicode_codes - can be comma-separated &#xXXXX; format or 4-digit hex codes
                codes = []
                for code in unicode_codes.split(','):
                    code = code.strip()
                    if code.startswith('&#x'):
                        # HTML entity format
                        codes.append(code)
                    else:
                        # Assume it's a hex code, convert to HTML entity
                        try:
                            codes.append(f"&#x{code.lower()};")
                        except:
                            pass
            
                if not codes:
                    return jsonify({"entries": []})
            
                # Search for EDICT entries containing any of these kanji
                entries_dict = {}  # Use dict to avoid duplicates
            
                for code in codes:
                    # Search cUnicode field which contains HTML entities like &#x4E00;
                    query = text("""
                        SELECT DISTINCT ee.cID, ee.cUnicode, ee.cKana, ee.cDefinition
                        FROM edict_entries ee
                        WHERE ee.cUnicode LIKE :code
                        ORDER BY ee.cID
                        LIMIT 100
                    """)
                
                    rows = db.session.execute(query, {'code': f'%{code}%'}).mappings().all()
                
                    for row in rows:
                        cid = row.get('cID')
                        if cid not in entries_dict:
                            row_dict = dict(row)
                            # Convert HTML entities to characters
                            row_dict['hanzi'] = convert_html_entity_to_char(row_dict.get('cUnicode', ''))
                            entries_dict[cid] = row_dict
            
                entries_list = list(entries_dict.values())
                return jsonify({"entries": entries_list})
        
            except Exception as e:
                app.logger.exception(f"Error searching EDICT by Unicode for codes={unicode_codes}")
                return jsonify({"entries": [], "error": str(e)}), 500

        @app.route('/search', methods=['GET'])
        def search():
            """Handle search form submissions and redirect to appropriate search route."""
            term = request.args.get('term', '').strip()
            mode = request.args.get('mode', 'character_lookup')
        
            if not term:
                abort(400)
        
            # Special routing for definition lookup
            if mode == 'kDefinition_lookup':
                return redirect(url_for('search_definition', term=term))
        
            # Special routing for Mandarin pinyin lookup (with or without tones)
            if mode == 'kMandarin_lookup' or mode == 'kMandarin_lookup_notones':
                return redirect(url_for('search_chinese', term=term))
        
            # Special routing for Japanese On/Kun lookups
            if mode == 'kJapaneseOn_lookup':
                return redirect(url_for('search_japanese_on', term=term))
            if mode == 'kJapaneseKun_lookup':
                return redirect(url_for('search_japanese_kun', term=term))
        
            # Redirect to the specific search handler
            return redirect(url_for('search_by_mode', mode=mode, term=term))

        @app.route('/search/<mode>/<term>')
        def search_by_mode(mode: str, term: str):
            """Handle different search modes and return results."""
            term = term.strip()
            if not term:
                abort(400)
        
            try:
                if mode == 'character_lookup':
                    # Search for a character directly
                    # Handle multi-character string: zi-by-zi vertical run-down
                    if len(term) > 1 and all(ord(c) > 127 for c in term):
                        entries = []
                        for char in term:
                            char_code = f"{ord(char):04X}"
                            char_query = text(f"""
                                SELECT kUnicode, kDefinition, kMandarin, kTotalStrokes
                                FROM unihan WHERE {UNIHAN_FILTER} AND kUnicode = :code LIMIT 1
                            """)
                            char_row = db.session.execute(char_query, {"code": char_code}).mappings().first()
                            if char_row:
                                row_dict = dict(char_row)
                                row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                                row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                                entries.append(row_dict)
                            else:
                                entries.append({
                                    'kUnicode': char_code,
                                    'hanzi': char,
                                    'mandarin': '',
                                    'kDefinition': None,
                                    'kTotalStrokes': None,
                                })
                        if not entries:
                            abort(404)
                        stroke_groups = [{'stroke_count': None, 'entries': entries}]
                        return render_template('search_results.html',
                                               search_term=term,
                                               search_mode=mode,
                                               stroke_groups=stroke_groups,
                                               title=f'Character Lookup: {term}')
                    # First, try to handle it as a literal character (if user pasted a hanzi)
                    elif len(term) == 1 and ord(term[0]) > 127:
                        # It's a literal character, get its Unicode codepoint
                        normalized = f"{ord(term[0]):04X}"
                    else:
                        # Try to parse as hex code
                        try:
                            normalized = normalize_unicode_input(term)
                        except ValueError:
                            abort(404)
                
                    query = text(f"SELECT rowid AS row_id FROM unihan WHERE {UNIHAN_FILTER} AND kUnicode = :code LIMIT 1")
                    row = db.session.execute(query, {"code": normalized}).mappings().first()
                    if row:
                        return redirect(url_for('zi_detail', codepoint=normalized))
                    abort(404)
            
                elif mode == 'code_lookup':
                    # Search for a Unicode hex code
                    try:
                        normalized = normalize_unicode_input(term)
                        return redirect(url_for('zi_detail', codepoint=normalized))
                    except ValueError:
                        abort(404)
            
                elif mode == 'kMandarin_lookup':
                    # Search by Mandarin pinyin with tone numbers
                    query = text(f"""
                        SELECT rowid AS row_id, kUnicode, kDefinition, kMandarin, kTotalStrokes
                        FROM unihan
                        WHERE {UNIHAN_FILTER} AND kMandarin IS NOT NULL
                        ORDER BY kTotalStrokes ASC
                    """)
                    all_rows = db.session.execute(query).mappings().all()
                    # Accept tone marks (dào), tone numbers (dao4), or bare syllable (dao)
                    search_term = convert_pinyin_tone_marks_to_numbers(term.strip()).upper() or term.upper().strip()
                    has_tone = search_term and search_term[-1].isdigit()

                    matching_rows = []
                    for row in all_rows:
                        mandarin = (row.get('kMandarin') or '').upper()
                        for syllable in mandarin.split():
                            candidate = syllable if has_tone else syllable.rstrip('12345')
                            if search_term == candidate:
                                matching_rows.append(row)
                                break
                
                    if not matching_rows:
                        abort(404)
                
                    # Group results by stroke count
                    stroke_groups = []
                    current_stroke = None
                    for row in matching_rows:
                        row_dict = dict(row)
                        row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                        row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                    
                        stroke_count = row_dict.get('kTotalStrokes')
                        if stroke_count != current_stroke:
                            current_stroke = stroke_count
                            stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                        stroke_groups[-1]['entries'].append(row_dict)
                
                    return render_template('search_results.html', 
                                         search_term=term, 
                                         search_mode=mode,
                                         stroke_groups=stroke_groups,
                                         title=f'Search Results: {term}')
            
                elif mode == 'kMandarin_lookup_notones':
                    # Search by Mandarin pinyin without tone numbers
                    query = text(f"""
                        SELECT rowid AS row_id, kUnicode, kDefinition, kMandarin, kTotalStrokes
                        FROM unihan
                        WHERE {UNIHAN_FILTER} AND kMandarin IS NOT NULL
                        ORDER BY kTotalStrokes ASC
                    """)
                    all_rows = db.session.execute(query).mappings().all()
                    search_term = term.lower().strip()
                
                    def remove_tones(s):
                        return s.replace('1','').replace('2','').replace('3','').replace('4','').replace('5','')
                
                    matching_rows = []
                    for row in all_rows:
                        mandarin = (row.get('kMandarin') or '').upper()
                        for syllable in mandarin.split():
                            if remove_tones(syllable) == search_term.upper():
                                matching_rows.append(row)
                                break
                
                    if not matching_rows:
                        abort(404)
                
                    # Group results by stroke count
                    stroke_groups = []
                    current_stroke = None
                    for row in matching_rows:
                        row_dict = dict(row)
                        row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                        row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                    
                        stroke_count = row_dict.get('kTotalStrokes')
                        if stroke_count != current_stroke:
                            current_stroke = stroke_count
                            stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                        stroke_groups[-1]['entries'].append(row_dict)
                
                    return render_template('search_results.html', 
                                         search_term=term, 
                                         search_mode=mode,
                                         stroke_groups=stroke_groups,
                                         title=f'Search Results: {term}')
            
                elif mode in ['kCantonese_lookup', 'kCantonese_lookup_notones', 'kJapaneseOn_lookup', 'kJapaneseKun_lookup', 'kKorean_lookup', 'kVietnamese_lookup']:
                    # Generic lookup for other romanization systems
                    field_map = {
                        'kCantonese_lookup': 'kCantonese',
                        'kCantonese_lookup_notones': 'kCantonese',
                        'kJapaneseOn_lookup': 'kJapaneseOn',
                        'kJapaneseKun_lookup': 'kJapaneseKun',
                        'kKorean_lookup': 'kKorean',
                        'kVietnamese_lookup': 'kVietnamese',
                    }
                    field = field_map.get(mode)
                
                    query = text(f"""
                        SELECT rowid AS row_id, kUnicode, kDefinition, kMandarin, kTotalStrokes, {field}
                        FROM unihan
                        WHERE {UNIHAN_FILTER} AND {field} IS NOT NULL
                        ORDER BY kTotalStrokes ASC
                    """)
                    all_rows = db.session.execute(query, {field: field}).mappings().all()
                    search_term = term.lower().strip()
                
                    def remove_tones_cantonese(s):
                        return s.replace('1','').replace('2','').replace('3','').replace('4','').replace('5','').replace('6','').replace('9','')
                
                    matching_rows = []
                    for row in all_rows:
                        field_value = (row.get(field) or '').lower()
                        for syllable in field_value.split():
                            if 'notones' in mode:
                                if remove_tones_cantonese(syllable) == search_term:
                                    matching_rows.append(row)
                                    break
                            else:
                                if syllable == search_term:
                                    matching_rows.append(row)
                                    break
                
                    if not matching_rows:
                        abort(404)
                
                    # Group results by stroke count
                    stroke_groups = []
                    current_stroke = None
                    for row in matching_rows:
                        row_dict = dict(row)
                        row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                        row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                    
                        stroke_count = row_dict.get('kTotalStrokes')
                        if stroke_count != current_stroke:
                            current_stroke = stroke_count
                            stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                        stroke_groups[-1]['entries'].append(row_dict)
                
                    return render_template('search_results.html', 
                                         search_term=term, 
                                         search_mode=mode,
                                         stroke_groups=stroke_groups,
                                         title=f'Search Results: {term}')
            
            
                else:
                    abort(400)
        
            except Exception as e:
                app.logger.exception(f"Error during search for mode={mode}, term={term}")
                abort(500)

        @app.route('/search/definition/<term>')
        def search_definition(term: str):
            """Handle English definition search with whole word matching."""
            term = term.strip()
            if not term:
                abort(400)
        
            try:
                # Use SQL LIKE with word boundary pattern to filter efficiently in database
                # SQLite LIKE is case-insensitive by default for ASCII
                search_pattern = f'% {term} %'
                query = text(f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kMandarin, kTotalStrokes
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND kDefinition IS NOT NULL
                    AND (kDefinition LIKE :pattern OR kDefinition LIKE :exact)
                    ORDER BY kTotalStrokes ASC
                """)
            
                all_rows = db.session.execute(query, {
                    'pattern': search_pattern,
                    'exact': term
                }).mappings().all()
            
                if not all_rows:
                    abort(404)
            
                # Group results by stroke count
                stroke_groups = []
                current_stroke = None
                for row in all_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                    row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                
                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                    stroke_groups[-1]['entries'].append(row_dict)
            
                return render_template('search_results.html', 
                                     search_term=term, 
                                     search_mode='kDefinition_lookup',
                                     stroke_groups=stroke_groups,
                                     title=f'English Definition Search: {term}')
        
            except Exception as e:
                app.logger.exception(f"Error during definition search for term={term}")
                abort(500)

        @app.route('/search/chinese/<term>')
        def search_chinese(term: str):
            """Search for Chinese characters by pinyin, displaying both Unihan and CEDICT entries."""
            term = term.strip()
            if not term:
                abort(400)
        
            try:
                # Search Unihan by Mandarin pinyin (case-insensitive)
                query = text(f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kMandarin, kTotalStrokes
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND kMandarin IS NOT NULL
                    ORDER BY kTotalStrokes ASC
                """)
                all_rows = db.session.execute(query).mappings().all()
                # Normalize tone marks to numbers so "shéi" matches kMandarin "shei2"
                normalized_term = convert_pinyin_tone_marks_to_numbers(term.strip()) or term.strip()
                search_term_upper = normalized_term.upper()
            
                matching_rows = []
                for row in all_rows:
                    mandarin = (row.get('kMandarin') or '').upper()
                    if search_term_upper in mandarin.split():
                        matching_rows.append(row)
            
                if not matching_rows:
                    abort(404)
            
                # Group results by stroke count
                stroke_groups = []
                current_stroke = None
                for row in matching_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                    row_dict['mandarin'] = convert_pinyin_tone_numbers_to_marks(row_dict.get('kMandarin'))
                
                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                    stroke_groups[-1]['entries'].append(row_dict)
            
                return render_template('search_results.html', 
                                     search_term=term, 
                                     search_mode='pinyin_lookup',
                                     stroke_groups=stroke_groups,
                                     title=f'Pinyin Search: {term}')
        
            except Exception as e:
                app.logger.exception(f"Error during pinyin search for term={term}")
                abort(500)

        @app.route('/search/japanese/on/<term>')
        def search_japanese_on(term: str):
            """Search for Japanese characters by On reading, displaying both Unihan and EDICT entries."""
            term = term.strip()
            search_terms = set(normalize_japanese_readings(term))
            if not search_terms:
                abort(400)

            try:
                # Search Unihan by Japanese On reading (case-insensitive)
                query = text(f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kJapaneseOn, kTotalStrokes
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND kJapaneseOn IS NOT NULL
                    ORDER BY kTotalStrokes ASC
                """)
                all_rows = db.session.execute(query).mappings().all()
            
                matching_rows = []
                for row in all_rows:
                    normalized_on = set(normalize_japanese_readings(row.get('kJapaneseOn') or ''))
                    if search_terms & normalized_on:
                        matching_rows.append(row)
            
                # Group results by stroke count
                stroke_groups = []
                current_stroke = None
                for row in matching_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                    # For Japanese display, use the kJapaneseOn reading instead of mandarin
                    row_dict['mandarin'] = row_dict.get('kJapaneseOn', '')
                
                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                    stroke_groups[-1]['entries'].append(row_dict)
            
                return render_template('search_results.html', 
                                     search_term=term, 
                                     search_mode='japanese_on_edict',
                                     stroke_groups=stroke_groups,
                                     title=f'Japanese On Reading Search: {term}')
        
            except Exception as e:
                app.logger.exception(f"Error during Japanese On search for term={term}")
                abort(500)

        @app.route('/search/japanese/kun/<term>')
        def search_japanese_kun(term: str):
            """Search for Japanese characters by Kun reading, displaying both Unihan and EDICT entries."""
            term = term.strip()
            search_terms = set(normalize_japanese_readings(term))
            if not search_terms:
                abort(400)

            try:
                # Search Unihan by Japanese Kun reading (case-insensitive)
                query = text(f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kJapaneseKun, kTotalStrokes
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND kJapaneseKun IS NOT NULL
                    ORDER BY kTotalStrokes ASC
                """)
                all_rows = db.session.execute(query).mappings().all()
            
                matching_rows = []
                for row in all_rows:
                    normalized_kun = set(normalize_japanese_readings(row.get('kJapaneseKun') or ''))
                    if search_terms & normalized_kun:
                        matching_rows.append(row)
            
                # Group results by stroke count
                stroke_groups = []
                current_stroke = None
                for row in matching_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                    # For Japanese display, use the kJapaneseKun reading instead of mandarin
                    row_dict['mandarin'] = row_dict.get('kJapaneseKun', '')
                
                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                    stroke_groups[-1]['entries'].append(row_dict)
            
                return render_template('search_results.html', 
                                     search_term=term, 
                                     search_mode='japanese_kun_edict',
                                     stroke_groups=stroke_groups,
                                     title=f'Japanese Kun Reading Search: {term}')
        
            except Exception as e:
                app.logger.exception(f"Error during Japanese Kun search for term={term}")
                abort(500)

        @app.route('/search/japanese/romaji/<term>')
        def search_japanese_romaji(term: str):
            """Search for Japanese characters by romaji reading."""
            term = term.strip()
            search_terms = set(normalize_japanese_readings(term))
            if not search_terms:
                abort(400)
    
            try:
                # Search Unihan by Japanese On and Kun readings, matching against romaji
                query = text(f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kJapaneseOn, kJapaneseKun, kTotalStrokes
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND (kJapaneseOn IS NOT NULL OR kJapaneseKun IS NOT NULL)
                    ORDER BY kTotalStrokes ASC
                """)
                all_rows = db.session.execute(query).mappings().all()
            
                matching_rows = []
                for row in all_rows:
                    on_readings = set(normalize_japanese_readings(row.get('kJapaneseOn') or ''))
                    kun_readings = set(normalize_japanese_readings(row.get('kJapaneseKun') or ''))
                    if search_terms & (on_readings | kun_readings):
                        matching_rows.append(row)
            
                if not matching_rows:
                    abort(404)
            
                # Group results by stroke count
                stroke_groups = []
                current_stroke = None
                for row in matching_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                    
                    # Combine both on and kun readings for display
                    on_reading = row_dict.get('kJapaneseOn', '')
                    kun_reading = row_dict.get('kJapaneseKun', '')
                    combined = f"{on_reading} {kun_reading}".strip()
                    row_dict['mandarin'] = combined
                
                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                    stroke_groups[-1]['entries'].append(row_dict)
            
                return render_template('search_results.html', 
                                     search_term=term, 
                                     search_mode='japanese_romaji',
                                     stroke_groups=stroke_groups,
                                     title=f'Japanese Romaji Search: {term}')
        
            except Exception as e:
                app.logger.exception(f"Error during Japanese Romaji search for term={term}")
                abort(500)

        @app.route('/search/korean/hangul/<term>')
        def search_korean_hangul(term: str):
            """Search for Korean readings by Hangul (or romanization convertible to Hangul)."""
            term = term.strip()
            if not term:
                abort(400)
            desired = term if contains_hangul(term) else romanization_to_hangul(term)
            if not desired:
                abort(400)

            try:
                query = text(f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kKorean, kTotalStrokes
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND kKorean IS NOT NULL
                    ORDER BY kTotalStrokes ASC
                """)
                all_rows = db.session.execute(query).mappings().all()

                matching_rows = []
                for row in all_rows:
                    normalized = normalize_korean_hangul_tokens(row.get('kKorean') or '')
                    if desired in normalized:
                        matching_rows.append(row)

                if not matching_rows:
                    abort(404)

                stroke_groups = []
                current_stroke = None
                for row in matching_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                    _, korean_plain = format_korean_reading(row.get('kKorean') or '')
                    row_dict['mandarin'] = korean_plain
                    row_dict['korean_plain'] = korean_plain

                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                    stroke_groups[-1]['entries'].append(row_dict)

                return render_template(
                    'search_results.html',
                    search_term=term,
                    search_mode='korean_hangul',
                    stroke_groups=stroke_groups,
                    title=f'Korean Hangul Search: {term}'
                )
            except Exception:
                app.logger.exception(f"Error during Korean Hangul search for term={term}")
                abort(500)

        @app.route('/search/korean/romaja/<term>')
        def search_korean_romaja(term: str):
            """Search for Korean readings by romaja."""
            term = term.strip().lower()
            if not term:
                abort(400)

            try:
                query = text(f"""
                    SELECT rowid AS row_id, kUnicode, kDefinition, kKorean, kTotalStrokes
                    FROM unihan
                    WHERE {UNIHAN_FILTER} AND kKorean IS NOT NULL
                    ORDER BY kTotalStrokes ASC
                """)
                all_rows = db.session.execute(query).mappings().all()

                matching_rows = []
                for row in all_rows:
                    romaja_set = korean_romaja_tokens(row.get('kKorean') or '')
                    if term in romaja_set:
                        matching_rows.append(row)

                if not matching_rows:
                    abort(404)

                stroke_groups = []
                current_stroke = None
                for row in matching_rows:
                    row_dict = dict(row)
                    row_dict['hanzi'] = unicode_to_char(row_dict.get('kUnicode'))
                    _, korean_plain = format_korean_reading(row.get('kKorean') or '')
                    row_dict['mandarin'] = korean_plain
                    row_dict['korean_plain'] = korean_plain

                    stroke_count = row_dict.get('kTotalStrokes')
                    if stroke_count != current_stroke:
                        current_stroke = stroke_count
                        stroke_groups.append({'stroke_count': stroke_count, 'entries': []})
                    stroke_groups[-1]['entries'].append(row_dict)

                return render_template(
                    'search_results.html',
                    search_term=term,
                    search_mode='korean_romaja',
                    stroke_groups=stroke_groups,
                    title=f'Korean Romaja Search: {term}'
                )
            except Exception:
                app.logger.exception(f"Error during Korean Romaja search for term={term}")
                abort(500)

        # Handle the 404 route separately
        @app.route('/<path:path>', methods=['GET'])
        def catch_all(path):
            if request.accept_mimetypes.accept_json and not request.accept_mimetypes.accept_html:
                return jsonify({"error": "command not found"}), 404
            else:
                return render_template('404.html')
    
        return app
