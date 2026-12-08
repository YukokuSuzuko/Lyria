"""Lyria's persistent syllable timeline and ASS karaoke rendering.

All times are absolute media seconds. Source spans are Python code-point
offsets in the original line, never indices into an acoustic spelling. Nothing
here changes the raw CTC evidence or a caller's list. A missing dictionary is
normal: measured word boundaries are still usable without invented readings.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
from itertools import groupby
import math
import re
import sys
import unicodedata

from .alignment_romaji import hiragana, kana_alignment_units


_FIELDS = frozenset("index text ruby morae start end source_start source_end kind origin".split())
_MORA_FIELDS = {"kana", "start", "end"}
_ORIGINS = {"qwen", "nextfire", "sudachi_even", "manual"}
_TAGS = {"kf", "k", "ko"}
_LIMIT = 24000


def _number(value, field):
    if type(value) not in (int, float):
        raise ValueError(f"Invalid karaoke {field}")
    try:
        if math.isfinite(value):
            return float(value)
    except OverflowError:
        pass
    raise ValueError(f"Invalid karaoke {field}")


def _interval(start, end):
    a, b = _number(start, "start"), _number(end, "end")
    if not 0 <= a < b:
        raise ValueError("Invalid karaoke time interval")
    return a, b


def _string(value):
    return (isinstance(value, str) and len(value) <= _LIMIT
            and not any(ord(c) < 32 and c not in "\t\r\n" or 0xD800 <= ord(c) <= 0xDFFF for c in value))


def _kana_string(value):
    return _string(value) and all("ぁ" <= c <= "ゖ" or c in "ーゝゞ" for c in hiragana(value))


def _ruby_string(value):
    """Allow kana, romaji, pinyin (with tone marks), and jyutping; forbid tags, newlines, and Hanzi."""
    if not _string(value):
        return False
    if not value:
        return True
    if any(c in "{}\\\r\n\t" for c in value) or _has_han(value):
        return False
    for c in value:
        if "ぁ" <= c <= "ゖ" or "ァ" <= c <= "ヺ" or c in "ーゝゞ・ '-’":
            continue
        if c.isascii() and (c.isalnum() or c in "'-"):
            continue
        cat = unicodedata.category(c)
        if cat[0] in ("L", "M") and ("LATIN" in unicodedata.name(c, "") or cat.startswith("M")):
            continue
        return False
    return bool(value.strip())


def validate_karaoke_units(units):
    """Strict wire contract. Empty is the canonical pre-v0.7 value."""
    if not isinstance(units, list) or len(units) > _LIMIT:
        raise ValueError("Invalid karaoke unit list")
    last_end = 0.0
    count = 0
    for i, u in enumerate(units):
        if not isinstance(u, dict) or set(u) != _FIELDS or type(u["index"]) is not int or u["index"] != i:
            raise ValueError("Invalid karaoke fields or index")
        if (not _string(u["text"]) or not _ruby_string(u["ruby"])
                or u["kind"] not in ("lyric", "rest") or not isinstance(u["origin"], str)
                or u["origin"] not in _ORIGINS):
            raise ValueError("Invalid karaoke content or origin")
        a, b = _interval(u["start"], u["end"])
        if a < last_end:
            raise ValueError("Overlapping or unordered karaoke units")
        last_end = b
        x, y = u["source_start"], u["source_end"]
        if (x is None) != (y is None) or (x is not None and not
                (type(x) is int and type(y) is int and 0 <= x < y)):
            raise ValueError("Invalid karaoke source offsets")
        ms = u["morae"]
        if not isinstance(ms, list) or (u["kind"] == "rest" and (u["text"] or u["ruby"] or ms or x is not None)):
            raise ValueError("Invalid karaoke rest or morae")
        if u["kind"] == "lyric" and not u["text"]:
            raise ValueError("Empty karaoke lyric")
        count += len(ms)
        if count > _LIMIT:
            raise ValueError("Too many karaoke morae")
        edge = a
        for m in ms:
            if not isinstance(m, dict) or set(m) != _MORA_FIELDS or not _kana_string(m["kana"]) or not m["kana"]:
                raise ValueError("Invalid karaoke mora")
            c, d = _interval(m["start"], m["end"])
            if c < edge or d > b:
                raise ValueError("Karaoke mora outside its owner or out of order")
            edge = d
    return units


def _finish(units):
    for i, u in enumerate(units):
        u["index"] = i
    return validate_karaoke_units(units)


def _unit(text, start, end, a, b, origin, *, ruby="", morae=None, kind="lyric"):
    return dict(index=0, text=text, ruby=ruby, morae=morae or [], start=start, end=end,
                source_start=a, source_end=b, kind=kind, origin=origin)


def _rest(start, end, origin="manual"):
    return _unit("", start, end, None, None, origin, kind="rest")


def _has_han(text):
    return any(0x3400 <= ord(c) <= 0x9fff or 0xf900 <= ord(c) <= 0xfaff
               or 0x20000 <= ord(c) <= 0x323af or c == "々" for c in text)


def _kana_parts(text):
    if not text:
        return []
    h = hiragana(text).replace("ヽ", "ゝ").replace("ヾ", "ゞ")
    if not all("ぁ" <= c <= "ゖ" or c in "ーゝゞ" for c in h):
        raise ValueError("Karaoke ruby must be kana")
    # A leading length mark can be a syllable carried across a word boundary.
    small = "ゃゅょぁぃぅぇぉゎ"
    result = []
    for c in h:
        if result and c in small and result[-1][-1] not in "っんーゝゞ" + small:
            result[-1] += c
        else:
            result.append(c)
    return result


def _bounds(start, end, weights):
    total = sum(weights)
    if not weights:
        return []
    values, n = [start], 0
    for w in weights[:-1]:
        n += w
        values.append(start + (end - start) * (n / total))
    return values + [end]


def _morae(parts, a, b):
    times = _bounds(a, b, [1] * len(parts))
    return [dict(kana=k, start=x, end=y) for k, x, y in zip(parts, times, times[1:])]


def _retime(u, a, b):
    """Keep source offsets immutable. Force shared endpoints exactly equal."""
    old_a, old_b = u["start"], u["end"]
    def at(t):
        if t == old_a:
            return a
        if t == old_b:
            return b
        return max(a, min(b, a + (t - old_a) / (old_b - old_a) * (b - a)))
    for m in u["morae"]:
        m["start"], m["end"] = at(m["start"]), at(m["end"])
    u["start"], u["end"] = a, b


def _normal(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold()
                   if unicodedata.category(c)[0] in "LN")


def _layout_spans(text, spans):
    """Attach punctuation/space to a neighboring word, never invent its time."""
    if not spans:
        return []
    result = []
    cursor = 0
    for j, (a, b, kana) in enumerate(spans):
        if not cursor <= a < b <= len(text):
            raise ValueError("Invalid karaoke word ownership")
        if j and a > cursor:
            x, _, old = result[-1]
            result[-1] = x, a, old
        result.append((a if j else 0, b, kana))
        cursor = b
    x, _, k = result[-1]
    result[-1] = (x, len(text), k)
    return result


def _fallback_spans(text):
    from .graphemes import character_gaps
    gaps = character_gaps(text)
    words = []
    prev_latin = prev_large_kana = False
    for a, b in zip(gaps, gaps[1:]):
        s = text[a:b]
        if not any(unicodedata.category(c)[0] in "LN" for c in s):
            continue
        base = s[0]
        latin = "LATIN" in unicodedata.name(base, "") or base.isdecimal()
        kana = hiragana(s)
        small = kana in set("ゃゅょぁぃぅぇぉゎ")
        # Join neighboring Latin graphemes, including an internal apostrophe,
        # but never consume the next Han word or discard punctuation/whitespace.
        if words and ((latin and prev_latin and text[words[-1][1]:a] in ("", "'", "’"))
                      or (small and prev_large_kana and words[-1][1] == a)):
            words[-1] = words[-1][0], b, []
        else:
            words.append((a, b, []))
        prev_latin = latin
        prev_large_kana = len(kana) == 1 and "ぁ" <= kana <= "ゖ" and not small
    return _layout_spans(text, words or ([(0, len(text), [])] if text else []))


def _japanese(language):
    return language is None or str(language).casefold() in {"japanese", "ja", "ja-jp", "jp", "日本語"}


def _dictionary_spans(text, tokenizer, language):
    if not (_japanese(language) and _has_han(text)):
        return None
    # The frozen app deliberately isolates its verified dictionary in a worker.
    # Never add a user-controlled directory to sys.path or install a dictionary.
    try:
        if callable(tokenizer):
            result = tokenizer(text)
        elif tokenizer is None and getattr(sys, "frozen", False):
            result = _bundled_reads((text,)).get(text)
        else:
            from .sudachi_readings import convert_sudachi
            result = convert_sudachi(text, tokenizer=tokenizer)
        if not isinstance(result, dict) or any(x.get("hard_error") for x in result.get("issues", [])):
            return None
        source = result.get("units", [])
        spans = []
        for (a, b), group in groupby(source, key=lambda v: (v["source_start"], v["source_end"])):
            if type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text):
                return None
            items = list(group)
            if any(v.get("source_text", text[a:b]) != text[a:b] for v in items):
                return None
            kana = "".join(v.get("kana", "") for v in items)
            if not _normal(text[a:b]) and not kana:
                continue
            spans.append((a, b, _kana_parts(kana) if kana else []))
        if not spans or any(_normal(text[x:y]) for x, y in zip([0]+[b for _, b, _ in spans],
                                                                [a for a, _, _ in spans]+[len(text)])):
            return None
        return _layout_spans(text, spans)
    except (ImportError, OSError, RuntimeError, ValueError, TypeError, KeyError, IndexError):
        return None


def _bundled_reads(texts):
    from .bundled_reading import bundled_available, BUNDLED_RUNTIME
    if not texts or not bundled_available():
        return {}
    from .local_alignment_runtime import run_worker
    rows = [dict(id=str(i), text=t) for i, t in enumerate(texts)]
    response = run_worker(dict(operation="readings", reading_tool="sudachi", rows=rows),
                          BUNDLED_RUNTIME, timeout=90)
    return {r["text"]: {"units": r.get("alignment_units", []), "issues": r.get("reading_issues", [])}
            for r in response.get("rows", []) if r.get("text") in texts}


def prepare_karaoke_tokenizer(texts, *, language=None):
    """Batch verified frozen dictionary reads. Reuse this callable for all rows.

    In a source build, use one lazily created tokenizer per conversion batch.
    In a frozen build use the existing isolated reader, not a new dependency.
    """
    if not _japanese(language):
        return lambda _: None
    if getattr(sys, "frozen", False):
        words = list(dict.fromkeys(t for t in texts if _has_han(t)))
        table = {}
        try:
            for n in range(0, len(words), 512):
                table.update(_bundled_reads(tuple(words[n:n+512])))
        except (ImportError, OSError, RuntimeError, ValueError):
            pass
        return table.get
    from .sudachi_readings import convert_sudachi, create_tokenizer
    tokenizer = None
    unavailable = False

    @lru_cache(maxsize=2048)
    def read(text):
        nonlocal tokenizer, unavailable
        if unavailable:
            return None
        if tokenizer is None:
            try:
                tokenizer = create_tokenizer()
            except (ImportError, OSError, RuntimeError, ValueError):
                unavailable = True
                return None
        return convert_sudachi(text, tokenizer=tokenizer)
    return read


def _timed_pieces(text, a, b, base, origin, tokenizer, language):
    spans = _dictionary_spans(text, tokenizer, language) or _fallback_spans(text)
    if not spans:
        return []
    times = _bounds(a, b, [max(1, len(k)) for _, _, k in spans])
    out = []
    for (lo, hi, ks), left, right in zip(spans, times, times[1:]):
        s = text[lo:hi]
        out.append(_unit(s, left, right, base + lo, base + hi, origin,
                         ruby="".join(ks) if _has_han(s) else "", morae=_morae(ks, left, right)))
    return out


def build_even_karaoke_units(text, start, end, *, tokenizer=None, language=None):
    """Morphological or grapheme fallback, equally weighted by available morae."""
    a, b = _interval(start, end)
    if not _string(text):
        raise ValueError("Invalid karaoke text")
    if not text.strip():
        return []
    return _finish(_timed_pieces(text, a, b, 0, "sudachi_even", tokenizer, language))


def karaoke_from_qwen(text, words, *, offset_seconds=0.0, language=None, tokenizer=None):
    """Map the approved sequence back to exact displayed grapheme occurrences.

    Never duplicate a glyph if normalization expands it across two model words.
    Ambiguous ownership yields no syllable track, not manufactured evidence.
    """
    from .japanese_readings import temporary_reading_input
    from .graphemes import character_gaps
    if not _string(text):
        raise ValueError("Invalid karaoke text")
    offset = _number(offset_seconds, "offset")
    if offset < 0:
        raise ValueError("Invalid karaoke offset")
    cleaned, owners = temporary_reading_input(text)
    gaps = character_gaps(cleaned)
    chars, owner = [], []
    for a, b in zip(gaps, gaps[1:]):
        label = _normal(cleaned[a:b])
        chars.extend(label)
        owner.extend([(a, b)] * len(label))
    if not words or "".join(_normal(w["text"]) for w in words) != "".join(chars):
        return []
    cursor, out = 0, []
    for i, w in enumerate(words):
        length = len(_normal(w["text"]))
        if not length:
            return []
        end_cursor = cursor + length
        if end_cursor < len(owner) and owner[end_cursor - 1] == owner[end_cursor]:
            return []
        clean_start, clean_end = owner[cursor][0], owner[end_cursor-1][1]
        lo = owners[clean_start] if i else 0
        hi = owners[owner[end_cursor][0]] if end_cursor < len(owner) else len(text)
        x, y = _interval(w["start_time"], w["end_time"])
        x, y = x + offset, y + offset
        if out and x < out[-1]["end"]:
            # Legacy models accept a millisecond of timestamp roundoff.
            if out[-1]["end"] - x > .001000001 or out[-1]["end"] >= y:
                return []
            x = out[-1]["end"]
        pieces = _timed_pieces(cleaned[clean_start:clean_end], x, y, clean_start, "qwen", tokenizer, language)
        for j, u in enumerate(pieces):
            left = lo if not j else owners[u["source_start"]]
            right = owners[pieces[j+1]["source_start"]] if j+1 < len(pieces) else hi
            u.update(text=text[left:right], source_start=left, source_end=right)
        out.extend(pieces)
        cursor = end_cursor
    return _finish(out)


def _nextfire_parts(text, tokens, alignment_units):
    """Aggregate *measured* roman-letter intervals using submitted ownership.

    The anti-CTC validator is unchanged. Use the kana of the corresponding input
    mora, not the letter labels as a guessed pronunciation. Unknown ownership
    does not license assigning kana to arbitrary surface characters.
    """
    from .alignment_tokens import validate_alignment_tokens
    from .experimental_nextfire_alignment import normalize_reading
    validate_alignment_tokens(tokens)
    if not tokens or any(t["source_start"] is None for t in tokens):
        return []
    pieces = []
    j = 0
    for owner in alignment_units or []:
        if not owner.get("reading"):
            continue
        labels = normalize_reading(owner["reading"])
        ts = tokens[j:j + len(labels)]
        pos = owner.get("source_start"), owner.get("source_end")
        if (not ts or "".join(t["label"] for t in ts) != labels
                or any((t["source_start"], t["source_end"]) != pos for t in ts)):
            return []
        ks = _kana_parts(owner.get("kana", "")) if owner.get("kana") else []
        # Only character boundaries backed by the romanization are precise.
        # A multi-mora manual annotation with an unrelated supplied reading
        # has a measured *word* span, not individually measured morae.
        ms = []
        if len(ks) == 1:
            ms = _morae(ks, ts[0]["start"], ts[-1]["end"])
        elif ks:
            try:
                rs = [u["reading"] for u in kana_alignment_units("".join(ks))]
            except ValueError:
                rs = []
            if "".join(rs) == labels and len(rs) == len(ks):
                k = 0
                for s, r in zip(ks, rs):
                    ms.append(dict(kana=s, start=ts[k]["start"], end=ts[k+len(r)-1]["end"]))
                    k += len(r)
        pieces.append((pos, ts[0]["start"], ts[-1]["end"], "".join(ks), ms))
        j += len(ts)
    if not pieces:  # Measured source spans but no recoverable kana metadata.
        for pos, group in groupby(tokens, key=lambda t: (t["source_start"], t["source_end"])):
            ts = list(group)
            pieces.append((pos, ts[0]["start"], ts[-1]["end"], "", []))
    elif j != len(tokens):
        return []
    out, seen = [], 0
    for (lo, hi), group in groupby(pieces, key=lambda p: p[0]):
        if not 0 <= seen <= lo < hi <= len(text) or _normal(text[seen:lo]):
            return []
        gs = list(group)
        ruby = "".join(x[3] for x in gs) if _has_han(text[lo:hi]) else ""
        if out and lo > seen:
            out[-1]["text"] += text[seen:lo]
            out[-1]["source_end"] = lo
        first = lo if out else 0
        out.append(_unit(text[first:hi], gs[0][1], gs[-1][2], first, hi, "nextfire", ruby=ruby,
                         morae=[m for g in gs for m in g[4]]))
        seen = hi
    if _normal(text[seen:]):
        return []
    out[-1]["text"] += text[seen:]
    out[-1]["source_end"] = len(text)
    return _finish(out)


def karaoke_from_nextfire(text, tokens, alignment_units):
    from .alignment_tokens import validate_alignment_tokens
    validate_alignment_tokens(tokens)
    try:
        return _nextfire_parts(text, tokens, alignment_units)
    except (IndexError, TypeError, ValueError, KeyError):
        # Valid raw acoustic evidence survives malformed or stale optional
        # spelling/ownership metadata; never apply it to unrelated graphemes.
        return []


def unknown_karaoke_source(units):
    out = deepcopy(validate_karaoke_units(units))
    for u in out:
        u["source_start"] = u["source_end"] = None
    return out


def normalize_karaoke_units(units, *, gap_snap_ms=80.0, rest_threshold_ms=180.0, audio_rms=None):
    """Snap tiny gaps; insert explicit silent beats for large gaps.

    audio_rms may be (values, fps) or {"values": ..., "fps": ..., "start": ...}.
    start is the media time of frame zero. A partial or silent-only envelope is
    not sufficient evidence to shorten anything. A trimmed tail remains a rest,
    so normalization cannot change the total duration of the rendered line.
    """
    gap = _number(gap_snap_ms, "snap") / 1000
    rest = _number(rest_threshold_ms, "rest gap") / 1000
    if not 0 <= gap <= rest:
        raise ValueError("Invalid karaoke gap thresholds")
    out = []
    for u in deepcopy(validate_karaoke_units(units)):
        if out and u["kind"] == out[-1]["kind"] == "lyric":
            pause = u["start"] - out[-1]["end"]
            if 0 < pause < gap - 1e-12:
                prev = out[-1]
                old = prev["end"]
                prev["end"] = u["start"]
                if prev["morae"] and prev["morae"][-1]["end"] == old:
                    prev["morae"][-1]["end"] = u["start"]
            elif pause > 0 and pause + 1e-12 >= rest:
                out.append(_rest(out[-1]["end"], u["start"], u["origin"]))
        out.append(u)
    if out and out[-1]["kind"] == "lyric" and audio_rms is not None:
        _trim_tail(out, audio_rms)
    return _finish(out)


def _trim_tail(out, audio_rms):
    if isinstance(audio_rms, dict):
        values, rate, origin = audio_rms["values"], audio_rms["fps"], audio_rms.get("start", 0.0)
    else:
        values, rate = audio_rms
        origin = 0.0
    rate, origin = _number(rate, "RMS frame rate"), _number(origin, "RMS origin")
    if rate <= 0 or origin < 0:
        raise ValueError("Invalid karaoke RMS coordinates")
    u = out[-1]
    a, b = u["start"], u["end"]
    if a < origin or b > origin + len(values) / rate + 1e-9 or b - a < .38:
        return
    first = max(0, math.floor((a-origin) * rate))
    stop = min(len(values), math.ceil((b-origin) * rate))
    v = [float(x) for x in values[first:stop]]
    if not v or any(not math.isfinite(x) or x < 0 for x in v):
        return
    peak = max(v)
    if peak < 1e-6:
        return
    active = [i for i, x in enumerate(v) if x >= peak * .10]
    if not active:
        return
    last_active = origin + (first + active[-1] + 1) / rate
    cut = max(a + .08, last_active + .06)
    if u["morae"]:
        cut = max(cut, u["morae"][-1]["start"] + .03)
    if b - cut < .24:
        return
    if u["morae"]:
        u["morae"][-1]["end"] = min(u["morae"][-1]["end"], cut)
    u["end"] = cut
    out.append(_rest(cut, b, u["origin"]))


def _offset(index, size):
    if type(index) is not int or not 0 <= index < size:
        raise ValueError("Karaoke index out of range")


def move_karaoke_boundary(units, boundary_index, new_time, *, min_unit_duration=.03):
    """Boundary i is between units i and i+1; clamp rather than crossing."""
    out = deepcopy(validate_karaoke_units(units))
    _offset(boundary_index, len(out)-1)
    duration = _number(min_unit_duration, "minimum duration")
    a, b = out[boundary_index:boundary_index+2]
    lo, hi = a["start"] + duration, b["end"] - duration
    if duration <= 0 or lo > hi + 1e-12:
        raise ValueError("Not enough room to move karaoke boundary")
    t = min(hi, max(lo, _number(new_time, "boundary time")))
    _retime(a, a["start"], t)
    _retime(b, t, b["end"])
    a["origin"] = "manual"
    b["origin"] = "manual"
    return _finish(out)


def tap_karaoke_boundary(units, boundary_index, new_time, *, min_unit_duration=.03):
    """Sequential rhythm tap at boundary_index, proportionally pushing right-hand syllables if late."""
    out = deepcopy(validate_karaoke_units(units))
    _offset(boundary_index, len(out)-1)
    duration = _number(min_unit_duration, "minimum duration")
    rem = len(out) - 1 - boundary_index
    lo = out[boundary_index]["start"] + duration
    hi = out[-1]["end"] - rem * duration
    if duration <= 0 or lo > hi + 1e-12:
        raise ValueError("Not enough room to tap karaoke boundary")
    t = min(hi, max(lo, _number(new_time, "tap time")))
    _retime(out[boundary_index], out[boundary_index]["start"], t)
    out[boundary_index]["origin"] = "manual"
    nxt = out[boundary_index + 1]
    if t <= nxt["end"] - duration + 1e-12:
        _retime(nxt, t, nxt["end"])
        nxt["origin"] = "manual"
    else:
        right = out[boundary_index + 1:]
        total_end = out[-1]["end"]
        weights = [max(1e-6, u["end"] - u["start"]) for u in right]
        w_sum = sum(weights)
        extra = max(0.0, (total_end - t) - rem * duration)
        cursor = t
        for j, (u, w) in enumerate(zip(right, weights)):
            nxt_end = total_end if j == len(right) - 1 else cursor + duration + extra * (w / w_sum)
            _retime(u, cursor, nxt_end)
            u["origin"] = "manual"
            cursor = nxt_end
    return _finish(out)


def update_unit_ruby(units, unit_index, new_ruby):
    out = deepcopy(validate_karaoke_units(units))
    _offset(unit_index, len(out))
    if not isinstance(new_ruby, str) or out[unit_index]["kind"] != "lyric":
        raise ValueError("Invalid lyric or ruby")
    cleaned = new_ruby.strip()
    if cleaned and not _ruby_string(cleaned):
        raise ValueError("Invalid lyric or ruby")
    u = out[unit_index]
    if not cleaned:
        u.update(ruby="", morae=[], origin="manual")
        return _finish(out)
    try:
        parts = _kana_parts(cleaned)
    except ValueError:
        u.update(ruby=cleaned, morae=[], origin="manual")
    else:
        u.update(ruby="".join(parts), morae=_morae(parts, u["start"], u["end"]), origin="manual")
    return _finish(out)


def _split_text(u, offset, time):
    from .graphemes import validate_character_gap
    s = u["text"]
    validate_character_gap(s, offset)
    if not 0 < offset < len(s) or not u["start"] < time < u["end"]:
        raise ValueError("Karaoke split must be inside text and time")
    a, b = deepcopy(u), deepcopy(u)
    a["text"], b["text"] = s[:offset], s[offset:]
    a["end"] = b["start"] = time
    if u["source_start"] is not None and u["source_end"] - u["source_start"] == len(s):
        a["source_end"] = b["source_start"] = u["source_start"] + offset
    else:
        a["source_start"] = a["source_end"] = b["source_start"] = b["source_end"] = None
    ms = u["morae"]
    # A frame can cut inside a mora. Assign it once to the side containing
    # its centre; stretch that partition to its new interval, never duplicate
    # the kana to invent a second pronunciation.
    n = sum((m["start"]+m["end"])/2 <= time for m in ms)
    if len(ms) > 1:
        n = min(len(ms)-1, max(1, n))
    for part, originals in ((a, ms[:n]), (b, ms[n:])):
        part["morae"] = deepcopy(originals)
        if originals:
            x, y = part["start"], part["end"]
            part["start"], part["end"] = originals[0]["start"], originals[-1]["end"]
            _retime(part, x, y)
        if u["ruby"]:
            part["ruby"] = "".join(m["kana"] for m in originals)
    if u["ruby"] and not ms:
        # Unmeasured ruby: preserve the reading if kana, else keep on left half.
        try:
            rs = _kana_parts(u["ruby"])
        except ValueError:
            a["ruby"], b["ruby"] = u["ruby"], ""
        else:
            n = round(len(rs)*(time-u["start"])/(u["end"]-u["start"]))
            for p, ks in ((a, rs[:n]), (b, rs[n:])):
                p["ruby"], p["morae"] = "".join(ks), _morae(ks, p["start"], p["end"])
    return a, b


def split_karaoke_unit(units, unit_index, text_offset, *, new_time=None):
    """Split at a code-point gap; an omitted time uses the text fraction."""
    out = deepcopy(validate_karaoke_units(units))
    _offset(unit_index, len(out))
    u = out[unit_index]
    if u["kind"] != "lyric" or type(text_offset) is not int:
        raise ValueError("Split requires an interior lyric offset")
    t = (u["start"] + (u["end"]-u["start"])*text_offset/len(u["text"])
         if new_time is None else _number(new_time, "split time"))
    halves = _split_text(u, text_offset, t)
    for part in halves:
        part["origin"] = "manual"
    out[unit_index:unit_index+1] = halves
    return _finish(out)


def merge_karaoke_units(units, unit_index):
    """Merge adjacent syllables at i and i+1; never consume a silent rest."""
    out = deepcopy(validate_karaoke_units(units))
    _offset(unit_index, len(out)-1)
    a, b = out[unit_index:unit_index+2]
    if a["kind"] != b["kind"]:
        raise ValueError("A lyric cannot absorb a karaoke rest")
    if a["source_end"] is not None and a["source_end"] == b["source_start"]:
        a["source_end"] = b["source_end"]
    else:
        a["source_start"] = a["source_end"] = None
    a.update(text=a["text"]+b["text"], ruby=a["ruby"]+b["ruby"], morae=a["morae"]+b["morae"],
             end=b["end"], origin="manual")
    del out[unit_index+1]
    return _finish(out)


def _known(u, text):
    a, b = u["source_start"], u["source_end"]
    return (isinstance(text, str) and a is not None and b is not None and b <= len(text)
            and text[a:b] == u["text"])


def split_cue_karaoke(units, cut, character=None, *, source_text=None):
    """Split the cue in absolute time. Clear unprovable text ownership.

    Indivisible graphemes crossing a time cut belong to one side only. A
    measured word crossing compatible time and text cuts is split/retimed.
    """
    from .graphemes import character_gaps
    validate_karaoke_units(units)
    if not units:
        return [], []
    if character is not None and (type(character) is not int or character < 0):
        raise ValueError("Invalid karaoke source cut")
    if cut is not None:
        cut = _number(cut, "cue cut")
    left, right = [], []
    for u in deepcopy(units):
        known = character is not None and _known(u, source_text)
        a, b = u["source_start"], u["source_end"]
        if cut is None:
            if not known:
                raise ValueError("A timed karaoke track needs a time cut")
            if a < character < b:
                cut_at = u["start"] + (u["end"]-u["start"])*(character-a)/(b-a)
                l, r = _split_text(u, character-a, cut_at)
                left.append(l); right.append(r)
            else:
                (left if b <= character else right).append(u)
        elif u["end"] <= cut:
            left.append(u)
        elif u["start"] >= cut:
            right.append(u)
        elif u["kind"] == "rest":
            left.append(_rest(u["start"], cut, u["origin"]))
            right.append(_rest(cut, u["end"], u["origin"]))
        else:
            gaps = character_gaps(u["text"])
            offset = character-a if known else None
            if not known and len(gaps) > 2:
                frac = (cut-u["start"])/(u["end"]-u["start"])
                offset = min(gaps[1:-1], key=lambda n: abs(n-len(u["text"])*frac))
            if offset in gaps[1:-1]:
                l, r = _split_text(u, offset, cut)
                left.append(l); right.append(r)
            elif (known and b <= character) or (not known and cut-u["start"] >= u["end"]-cut):
                _retime(u, u["start"], cut)
                left.append(u)
            else:
                _retime(u, cut, u["end"])
                right.append(u)
    for side, lower, upper in ((left, 0, character), (right, character, len(source_text or ""))):
        for u in side:
            if character is not None and _known(u, source_text) and lower <= u["source_start"] < u["source_end"] <= upper:
                u["source_start"] -= lower
                u["source_end"] -= lower
            else:
                u["source_start"] = u["source_end"] = None
    return _finish(left), _finish(right)


def _stretch_track(us, a, b):
    old_a, old_b = us[0]["start"], us[-1]["end"]
    def at(t):
        return a if t == old_a else b if t == old_b else a+(b-a)*(t-old_a)/(old_b-old_a)
    for u in us:
        _retime(u, at(u["start"]), at(u["end"]))


def merge_cue_karaoke(parts, *, start=None, end=None):
    """Join in display order. Preserve nonoverlapping measured intervals.

    Only conflicting blocks are reallocated, proportionally inside the union
    of their old times, never pushed past the resulting cue's end.
    """
    blocks = []
    offset = 0
    for units, text in parts:
        us = deepcopy(validate_karaoke_units(units))
        for u in us:
            if _known(u, text):
                u["source_start"] += offset
                u["source_end"] += offset
            else:
                u["source_start"] = u["source_end"] = None
        offset += len(text or "")
        if not us:
            continue
        a, b, tracks = us[0]["start"], us[-1]["end"], [us]
        while blocks and a < blocks[-1][1]:
            x, y, prev = blocks.pop()
            a, b, tracks = min(x,a), max(y,b), prev + tracks
        blocks.append((a,b,tracks))
    out = []
    for a, b, tracks in blocks:
        if len(tracks) > 1:
            bounds = _bounds(a,b,[t[-1]["end"]-t[0]["start"] for t in tracks])
            for t, x, y in zip(tracks,bounds,bounds[1:]):
                _stretch_track(t,x,y)
        for t in tracks:
            out.extend(t)
    if out and start is not None and end is not None:
        a, b = _interval(start, end)
        if out[0]["start"] < a or out[-1]["end"] > b:
            _stretch_track(out, a, b)
    return _finish(out)


def stretch_karaoke_units(units, start, end):
    """Proportionally shift and scale an existing syllable track into [start, end]."""
    a, b = _interval(start, end)
    out = deepcopy(validate_karaoke_units(units))
    if not out:
        return []
    _stretch_track(out, a, b)
    return _finish(out)


_WS_TOKEN_RE = re.compile(r"[\s\u00a0\u3000]+")


def rebind_karaoke_surface_whitespace(units, surface_text: str) -> list[dict] | None:
    """Re-project whitespace edits onto karaoke_units when non-whitespace glyphs still match.

    Returns rebound units preserving edited spaces/newlines (e.g. 'away' -> 'a way'),
    a deepcopy of units if unchanged, or None if non-whitespace characters diverged
    (or if an interior whitespace split falls inside a syllable carrying sub-morae).
    """
    if not units or not isinstance(surface_text, str):
        return None
    norm_nl = lambda s: s.replace("\r\n", "\n").replace("\r", "\n")
    target = norm_nl(surface_text).strip()
    if not target:
        return None
    lyric_pos = [idx for idx, u in enumerate(units) if u.get("kind") == "lyric"]
    if not lyric_pos:
        return None

    compact = lambda s: _WS_TOKEN_RE.sub("", s)
    raw_joined = "".join(str(units[i].get("text") or "") for i in lyric_pos)
    if norm_nl(raw_joined).strip() == target:
        return deepcopy(units)
    if compact(raw_joined) != compact(target):
        return None

    # Parse target into non-whitespace chars and trailing whitespace gaps
    chars: list[str] = []
    gaps: list[str] = []
    leading_ws = ""
    pos = 0
    n = len(target)
    m_lead = _WS_TOKEN_RE.match(target, pos)
    if m_lead:
        leading_ws = m_lead.group(0)
        pos = m_lead.end()
    while pos < n:
        ch = target[pos]
        pos += 1
        m_ws = _WS_TOKEN_RE.match(target, pos)
        if m_ws:
            ws_str = m_ws.group(0)
            pos = m_ws.end()
        else:
            ws_str = ""
        chars.append(ch)
        gaps.append(ws_str)

    unit_char_counts = [len(compact(str(units[i].get("text") or ""))) for i in lyric_pos]
    if sum(unit_char_counts) != len(chars):
        return None

    char_cursor = 0
    first_lyric_done = False
    out = []
    lyric_set = set(lyric_pos)
    lyric_idx_to_count = dict(zip(lyric_pos, unit_char_counts))

    for idx, u in enumerate(units):
        if idx not in lyric_set:
            out.append(deepcopy(u))
            continue
        cnt = lyric_idx_to_count[idx]
        if cnt <= 0:
            out.append(deepcopy(u))
            continue
        # Partition chars[char_cursor : char_cursor + cnt] along any internal non-empty gaps
        pieces: list[str] = []
        piece_weights: list[int] = []
        cur_piece = leading_ws if not first_lyric_done else ""
        first_lyric_done = True
        cur_weight = 0
        for offset in range(cnt):
            ci = char_cursor + offset
            is_last_in_unit = (offset == cnt - 1)
            cur_piece += chars[ci] + gaps[ci]
            cur_weight += 1
            if gaps[ci] and not is_last_in_unit:
                pieces.append(cur_piece)
                piece_weights.append(cur_weight)
                cur_piece = ""
                cur_weight = 0
        if cur_piece or cur_weight:
            pieces.append(cur_piece)
            piece_weights.append(max(1, cur_weight))
        char_cursor += cnt

        if len(pieces) == 1:
            nu = deepcopy(u)
            nu["text"] = pieces[0]
            if pieces[0] != u["text"]:
                nu["source_start"] = nu["source_end"] = None
            out.append(nu)
        else:
            # Splitting inside a unit containing timed morae cannot preserve mora boundaries safely
            if u.get("morae"):
                return None
            bounds = _bounds(float(u["start"]), float(u["end"]), piece_weights)
            for p_txt, left, right in zip(pieces, bounds, bounds[1:]):
                out.append(_unit(p_txt, left, right, None, None, u.get("origin") or "manual", ruby="", morae=[]))

    return _finish(out)


def karaoke_matches_surface(units, surface_text: str) -> bool:
    """Return True iff lyric units cover surface_text without missing/stale words."""
    if not units or not isinstance(surface_text, str):
        return False
    compact = lambda s: _WS_TOKEN_RE.sub("", s)
    unit_text = compact("".join(u["text"] for u in units if u.get("kind") == "lyric"))
    target_text = compact(surface_text)
    return bool(unit_text) and unit_text == target_text


_ASS_K_TAG_RE = re.compile(r"^(kf|ko|kt|k|K)\s*([-+]?\d+(?:\.\d+)?)$")
_DUAL_HEADER_CONFLICT_RE = re.compile(
    r"^(?:an\d|pos\s*\(.*\)|move\s*\(.*\)|q\d|fs\d+(?:\.\d+)?|fsc[xy]\d+(?:\.\d+)?|fsp[-+]?\d+(?:\.\d+)?|r(?![a-zA-Z]).*)$",
    re.IGNORECASE,
)


def _sanitize_dual_extra_tags(extra_tags: str) -> str:
    if not extra_tags or not isinstance(extra_tags, str):
        return ""
    from .subtitles import _top_tags
    kept = []
    for block in re.findall(r"\{([^}]*)\}", extra_tags) or [extra_tags.strip("{}")]:
        for raw_tag in _top_tags(block):
            t = raw_tag.strip()
            if not t or _DUAL_HEADER_CONFLICT_RE.fullmatch(t):
                continue
            kept.append("\\" + t)
    return "".join(kept)


def parse_ass_karaoke_line(raw_text: str, event_start: float, event_end: float, *, lyria_escapes: bool = False) -> dict | None:
    """Losslessly parse ASS \\k / \\kf / \\ko / \\K syllable tags into karaoke_units.

    Preserves leading/internal/trailing silent rests (e.g. Aegisub's leading {\\kf351}),
    karaskel furigana (漢字|<かんじ and #|<じ), dominant tag flavor, and clean visual prefix tags.
    Returns None when the line has no karaoke timing tags.
    """
    if not isinstance(raw_text, str) or "{" not in raw_text:
        return None
    if type(event_start) not in (int, float) or type(event_end) not in (int, float) or not (0 <= event_start < event_end):
        return None
    from .subtitles import _top_tags

    tokens = []  # list of ('k', tag_flavor, cs_float, is_kt) or ('text', str)
    visual_prefix_tags = []
    saw_any_k = False
    saw_visible_text = False
    tag_counts = {"kf": 0, "ko": 0, "k": 0}

    i, n = 0, len(raw_text)
    drawing = False
    text_buf = []

    def flush_text():
        if text_buf:
            tokens.append(("text", "".join(text_buf)))
            text_buf.clear()

    while i < n:
        ch = raw_text[i]
        if ch == "{":
            end = raw_text.find("}", i + 1)
            if end < 0:
                if not drawing:
                    text_buf.append(raw_text[i:])
                break
            block_tags = _top_tags(raw_text[i + 1:end])
            non_k_in_block = []
            for raw_t in block_tags:
                t = raw_t.strip()
                p_match = re.fullmatch(r"p\s*(\d+)", t, re.IGNORECASE)
                if p_match:
                    drawing = int(p_match.group(1)) > 0
                    non_k_in_block.append(t)
                    continue
                if t.startswith("r") and (len(t) == 1 or not t[1].isalpha()):
                    drawing = False
                m_k = _ASS_K_TAG_RE.fullmatch(t)
                if m_k and not drawing:
                    flush_text()
                    raw_kind, val_s = m_k.group(1), m_k.group(2)
                    cs = float(val_s)
                    if raw_kind == "kt":
                        tokens.append(("k", "k", cs, True))
                        saw_any_k = True
                    else:
                        flavor = "kf" if raw_kind in ("kf", "K") else ("ko" if raw_kind == "ko" else "k")
                        if cs > 0:
                            tag_counts[flavor] += 1
                        tokens.append(("k", flavor, max(0.0, cs), False))
                        saw_any_k = True
                else:
                    if t:
                        non_k_in_block.append(t)
            if non_k_in_block and not saw_visible_text and not drawing:
                # Filter out \fscx100 spacer resets if they follow \k0 spacer
                filtered = [t for t in non_k_in_block if not re.fullmatch(r"fscx\d+(?:\.\d+)?", t, re.IGNORECASE)]
                if filtered:
                    visual_prefix_tags.extend("\\" + t for t in filtered)
            i = end + 1
            continue
        if ch == "\\" and i + 1 < n:
            nxt = raw_text[i + 1]
            if lyria_escapes and nxt == "\u2060":
                if not drawing:
                    text_buf.append("\\")
                    saw_visible_text = True
                i += 2
                continue
            if nxt in "Nnh{}\\":
                if not drawing:
                    mapped = {"N": "\n", "n": "\n", "h": "\u00a0"}.get(nxt, nxt)
                    text_buf.append(mapped)
                    if mapped.strip():
                        saw_visible_text = True
                i += 2
                continue
        if not drawing:
            text_buf.append(ch)
            if ch.strip():
                saw_visible_text = True
        i += 1
    flush_text()

    if not saw_any_k:
        return None

    # Walk tokens to build segments: (kind, text, start_sec, end_sec)
    cursor_sec = float(event_start)
    pending_k = None  # [start_sec, duration_sec]
    raw_segments = []  # dicts with kind, text, start, end

    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok[0] == "k":
            _, _flavor, cs, is_kt = tok
            dur = cs / 100.0
            if is_kt:
                target_t = float(event_start) + dur
                if pending_k is not None and pending_k[1] > 1e-6:
                    raw_segments.append({"kind": "rest", "text": "", "start": pending_k[0], "end": pending_k[0] + pending_k[1]})
                cursor_sec = max(float(event_start), target_t)
                pending_k = None
            else:
                if pending_k is not None:
                    if pending_k[1] > 1e-6:
                        raw_segments.append({"kind": "rest", "text": "", "start": pending_k[0], "end": pending_k[0] + pending_k[1]})
                    cursor_sec = pending_k[0] + pending_k[1]
                pending_k = [cursor_sec, dur]
            idx += 1
            continue

        # Text token
        txt = tok[1]
        idx += 1
        # Ignore zero-duration non-breaking spacer from dual-furigana (\k0 + \h)
        if pending_k is not None and pending_k[1] <= 1e-6 and txt == "\u00a0":
            pending_k = None
            continue
        if not txt:
            continue
        if pending_k is None:
            # Leading text before any \k tag: attach minimal 0.02s or merge into next if possible
            seg_start = cursor_sec
            seg_end = min(float(event_end), cursor_sec + 0.01)
            raw_segments.append({"kind": "lyric", "text": txt, "start": seg_start, "end": seg_end})
            cursor_sec = seg_end
        else:
            seg_start = pending_k[0]
            dur = pending_k[1]
            pending_k = None
            if dur <= 1e-6:
                # Zero-duration \k0 with real text: borrow tiny epsilon or merge into previous/next
                if raw_segments and raw_segments[-1]["kind"] == "lyric":
                    raw_segments[-1]["text"] += txt
                    continue
                dur = 0.01
            seg_end = seg_start + dur
            raw_segments.append({"kind": "lyric", "text": txt, "start": seg_start, "end": seg_end})
            cursor_sec = seg_end

    if pending_k is not None and pending_k[1] > 1e-6:
        raw_segments.append({"kind": "rest", "text": "", "start": pending_k[0], "end": pending_k[0] + pending_k[1]})

    if not any(s["kind"] == "lyric" and s["text"].strip() for s in raw_segments):
        return None

    # Check Aegisub karaskel ruby syntax: surface|<reading and #|<continuation
    has_karaskel_ruby = any(
        s["kind"] == "lyric" and re.search(r"[|｜][!！<＜]?[ぁ-ヿーゝゞ]+", s["text"])
        for s in raw_segments
    )

    built = []
    plain_parts = []
    src_cursor = 0
    for seg in raw_segments:
        a, b = seg["start"], seg["end"]
        if b <= a + 1e-7:
            continue
        if seg["kind"] == "rest":
            if built and built[-1]["kind"] == "rest":
                built[-1]["end"] = b
            else:
                built.append(_rest(a, b, "manual"))
            continue
        txt = seg["text"]
        ruby = ""
        morae = []
        if has_karaskel_ruby and ("|" in txt or "｜" in txt):
            pair = re.split(r"[|｜]", txt, maxsplit=1)
            body_txt = pair[0]
            rd = pair[1].lstrip("!！<＜").strip() if len(pair) > 1 else ""
            if body_txt.lstrip().startswith(("#", "＃")):
                if built and built[-1]["kind"] == "lyric":
                    prev = built[-1]
                    prev["end"] = b
                    if rd:
                        try:
                            kp = _kana_parts(rd)
                        except ValueError:
                            prev["ruby"] = (prev["ruby"] + rd) if _ruby_string(prev["ruby"] + rd) else prev["ruby"]
                        else:
                            if not prev["morae"] and prev["ruby"]:
                                try:
                                    prev_kp = _kana_parts(prev["ruby"])
                                    prev["morae"] = _morae(prev_kp, prev["start"], a)
                                except ValueError:
                                    pass
                            prev["morae"].extend(_morae(kp, a, b))
                            prev["ruby"] = "".join(m["kana"] for m in prev["morae"])
                    continue
            txt = body_txt
            if rd and _ruby_string(rd):
                try:
                    kp = _kana_parts(rd)
                    ruby = "".join(kp)
                    morae = _morae(kp, a, b)
                except ValueError:
                    ruby = rd
        if not txt:
            if built and built[-1]["kind"] == "rest":
                built[-1]["end"] = b
            else:
                built.append(_rest(a, b, "manual"))
            continue
        s_start = src_cursor
        s_end = src_cursor + len(txt)
        src_cursor = s_end
        plain_parts.append(txt)
        built.append(_unit(txt, a, b, s_start, s_end, "manual", ruby=ruby, morae=morae))

    if not any(u["kind"] == "lyric" for u in built):
        return None

    # Ensure strictly monotonic times bounded inside [event_start, event_end]
    raw_end = built[-1]["end"]
    ev_start, ev_end = float(event_start), float(event_end)
    if raw_end > ev_end + 1e-6 or built[0]["start"] < ev_start - 1e-6:
        # Scale proportionally if total karaoke duration exceeds event duration, else clip
        span_in = max(1e-6, raw_end - built[0]["start"])
        span_out = ev_end - ev_start
        if raw_end > ev_end + 1e-6 and span_out > 1e-4:
            _stretch_track(built, max(ev_start, built[0]["start"]) if built[0]["start"] < ev_end else ev_start, ev_end)
    units = _finish(built)
    units = clip_karaoke_units(units, ev_start, ev_end)
    if not any(u["kind"] == "lyric" for u in units):
        return None

    # Re-verify contiguous source_start..source_end after clipping
    clean_text = "".join(u["text"] for u in units if u["kind"] == "lyric")
    pos = 0
    for u in units:
        if u["kind"] == "lyric":
            u["source_start"] = pos
            u["source_end"] = pos + len(u["text"])
            pos += len(u["text"])

    dominant_tag = "kf"
    if tag_counts["ko"] > tag_counts["kf"] and tag_counts["ko"] >= tag_counts["k"]:
        dominant_tag = "ko"
    elif tag_counts["k"] > tag_counts["kf"] and tag_counts["k"] > tag_counts["ko"]:
        dominant_tag = "k"

    prefix_str = ("{" + "".join(visual_prefix_tags) + "}") if visual_prefix_tags else ""
    return {
        "units": validate_karaoke_units(units),
        "tag": dominant_tag,
        "clean_text": clean_text,
        "visual_prefix_tags": prefix_str,
    }


def clip_karaoke_units(units, start, end):
    """Intersect with one real media interval. Never invent extra duration."""
    a,b = _interval(start,end)
    result = []
    for u in deepcopy(validate_karaoke_units(units)):
        x,y = max(a,u["start"]), min(b,u["end"])
        if x >= y:
            continue
        if (x,y) != (u["start"],u["end"]):
            u["source_start"] = u["source_end"] = None
            u["start"],u["end"] = x,y
            old_morae = u["morae"]
            u["morae"] = [dict(kana=m["kana"],start=max(m["start"],x),end=min(m["end"],y))
                          for m in old_morae if m["start"] < y and m["end"] > x]
            if old_morae and u["ruby"] == "".join(m["kana"] for m in old_morae):
                u["ruby"] = "".join(m["kana"] for m in u["morae"])
        result.append(u)
    return _finish(result)


def _escape(text):
    # Import lazily: Mapping imports the validator in this module.
    from .export import escape_text
    return escape_text(text)


def _ticks(time, base):
    return round((time-base)*100)


def _marker(tag, c):
    return "{\\" + tag + str(c) + "}"


def _timings(units, start=None, end=None):
    """All durations are differences of absolute cumulative centiseconds."""
    if not units:
        if start is not None and end is not None and end > start:
            yield None, 0, _ticks(end, start)
        return
    base = units[0]["start"] if start is None else start
    stop = units[-1]["end"] if end is None else end
    if base > units[0]["start"] or units[-1]["end"] > stop:
        raise ValueError("Karaoke units outside event time")
    cursor = 0
    for u in units:
        a, b = _ticks(u["start"],base), _ticks(u["end"],base)
        if a > cursor:
            yield None, cursor, a
        yield u, a, b
        cursor = b
    total = _ticks(stop, base)
    if cursor < total:
        yield None, cursor, total


def _render_tag(tag):
    if not isinstance(tag, str) or tag not in _TAGS:
        raise ValueError("Only kf, k and ko are karaoke tags")


def render_ass_inline_karaoke(units, *, tag="kf", line_start=None, line_end=None):
    _render_tag(tag)
    validate_karaoke_units(units)
    parts = []
    for u, a, b in _timings(units, line_start, line_end):
        if u is None or u["kind"] == "rest":
            parts.append(_marker("k",b-a))
        else:
            parts.append(_marker(tag,b-a)+_escape(u["text"]))
    return "".join(parts)


def _ruby_sequence(u, line_start):
    """(duration, kana-or-None) using exactly the same global tick origin."""
    if u["morae"] and u["ruby"] == "".join(m["kana"] for m in u["morae"]):
        cursor = _ticks(u["start"],line_start)
        for m in u["morae"]:
            a,b = _ticks(m["start"],line_start),_ticks(m["end"],line_start)
            if cursor < a:
                yield a-cursor,None
            yield b-a,m["kana"]
            cursor = b
        end = _ticks(u["end"],line_start)
        if cursor < end:
            yield end-cursor,None
    else:
        yield _ticks(u["end"],line_start)-_ticks(u["start"],line_start),u["ruby"] or None


def render_ass_aegisub_templater(units, *, tag="kf", per_mora=False, line_start=None, line_end=None):
    _render_tag(tag)
    validate_karaoke_units(units)
    if not units:
        return render_ass_inline_karaoke(units, tag=tag, line_start=line_start, line_end=line_end)
    base_origin = units[0]["start"] if line_start is None else line_start
    parts = []
    for u,a,b in _timings(units, line_start, line_end):
        if u is None or u["kind"] == "rest":
            parts.append(_marker("k",b-a))
        elif not per_mora or not u["ruby"] or not u["morae"] or u["ruby"] != "".join(m["kana"] for m in u["morae"]):
            parts.append(_marker(tag,b-a)+_escape(u["text"])+("|<"+_escape(u["ruby"]) if u["ruby"] else ""))
        else:
            first = True
            for duration, kana in _ruby_sequence(u,base_origin):
                if kana is None:
                    parts.append(_marker("k",duration))
                else:
                    base = _escape(u["text"]) if first else "#"
                    parts.append(_marker(tag,duration)+base+"|<"+_escape(kana))
                    first = False
    return "".join(parts)


def _fmt(x):
    return f"{x:.6f}".rstrip("0").rstrip(".") or "0"


def _approx_width(text, size):
    """Only used when the caller has no shaping engine / font metrics."""
    return size*sum(0 if unicodedata.combining(c) else
                    1 if unicodedata.east_asian_width(c) in "WF" else .52 for c in text)


def render_ass_dual_furigana_events(units, style_spec, play_res, *, line_start, line_end,
                                     margin_v, align=2, measure_width=None, tag="kf",
                                     anchor_x=None, anchor_y=None, extra_tags=""):
    """Return exactly two serializable AssEvents, main and ruby, not templates.

    style_spec accepts a style mapping (name, font_size/size, ruby_size,
    ruby_gap, margin_l, margin_r), or AssStyle. One shared left origin and
    measured invisible advances centre each surface/ruby pair in a column;
    ASS permits only one effective pos per event. measure_width must report
    advances in script pixels for the requested face at the supplied size.
    """
    from .ass_document import AssEvent
    from .ass_styles import _resolution
    _render_tag(tag)
    validate_karaoke_units(units)
    start,end = _interval(line_start,line_end)
    width,height = _resolution(play_res)
    if type(align) is not int or not 1 <= align <= 9:
        raise ValueError("Invalid karaoke ASS alignment")
    opt = style_spec.get if isinstance(style_spec, dict) else lambda k,d: getattr(style_spec,k,d)
    name = opt("name","Default")
    size = _number(opt("font_size",opt("size",opt("fontsize",48))),"font size")
    ruby_size = _number(opt("ruby_size",size*.5),"ruby size")
    gap_y = _number(opt("ruby_gap",size*.08),"ruby separation")
    margin = _number(margin_v,"vertical margin")
    if min(size,ruby_size)<=0 or min(margin,gap_y)<0:
        raise ValueError("Invalid karaoke layout sizes")
    if any("\n" in u["text"] or "\r" in u["text"] for u in units):
        raise ValueError("Dual furigana requires one visual line")
    measure = measure_width or _approx_width

    def advance(value, fs):
        n = _number(measure(value,fs),"measured advance") if value else 0.
        if n < 0:
            raise ValueError("Negative measured text advance")
        return n

    def spacing(amount, fs):
        if amount <= 1e-7:
            return ""
        blank = advance("\u00a0",fs)
        if not blank:
            raise ValueError("Cannot measure the nonbreaking spacer")
        # A no-break space has no ink. Give its advance the desired width and
        # zero karaoke duration, not part of the neighboring visible sweep.
        return "{\\k0\\fscx"+_fmt(100*amount/blank)+r"}\h{\fscx100}"

    columns = {}
    for u in units:
        if u["kind"] == "lyric":
            mw,rw = advance(u["text"],size),advance(u["ruby"],ruby_size)
            columns[u["index"]] = max(mw,rw), mw, rw
    total = sum(cell[0] for cell in columns.values())
    col,row = (align-1)%3, (align-1)//3
    ml,mr = _number(opt("margin_l",0),"left margin"),_number(opt("margin_r",0),"right margin")
    if anchor_x is not None:
        ax = _number(anchor_x, "anchor x")
        x = (ax, ax - total / 2.0, ax - total)[col]
    else:
        x = (ml,(width-total)/2,width-mr-total)[col]
    block = size+ruby_size+gap_y
    if anchor_y is not None:
        ay = _number(anchor_y, "anchor y")
        top = (ay - block, ay - block / 2.0, ay)[row]
    else:
        top = (height-margin-block,(height-block)/2,margin)[row]
    extra = _sanitize_dual_extra_tags(extra_tags)

    def head(y,fs):
        return r"{\an7\q2\fscx100\fscy100\fsp0\pos("+_fmt(x)+","+_fmt(y)+r")\fs"+_fmt(fs)+extra+"}"

    main,ruby = [head(top+ruby_size+gap_y,size)],[head(top,ruby_size)]
    for u,a,b in _timings(units,start,end):
        if u is None or u["kind"] == "rest":
            main.append(_marker("k",b-a)); ruby.append(_marker("k",b-a))
            continue
        cw,mw,rw = columns[u["index"]]
        p = spacing((cw-mw)/2,size)
        main.extend((p,_marker(tag,b-a),_escape(u["text"]),p))
        q = spacing((cw-rw)/2,ruby_size)
        ruby.append(q)
        for duration, kana in _ruby_sequence(u,start):
            ruby.append(_marker(tag if kana is not None else "k",duration))
            if kana is not None:
                ruby.append(_escape(kana))
        ruby.append(q)
    return (AssEvent(layer=0,start=start,end=end,style=name,text="".join(main)),
            AssEvent(layer=1,start=start,end=end,style=name,text="".join(ruby)))
