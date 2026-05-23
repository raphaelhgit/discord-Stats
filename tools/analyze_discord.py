#!/usr/bin/env python3
"""Analyse complète d'un export Discord (zip package.zip ou dossier)."""

from __future__ import annotations

import json
import re
import statistics
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import datetime

from package_reader import PackageRoot

SPAM_WORDS = {"space", "invader", "spam", "https"}

STOPWORDS = {
    "le", "la", "les", "un", "une", "des", "de", "du", "et", "en", "à", "a", "au", "aux",
    "je", "tu", "il", "elle", "on", "nous", "vous", "ils", "elles", "me", "te", "se",
    "ce", "c", "ça", "ca", "mon", "ma", "mes", "ton", "ta", "tes", "son", "sa", "ses",
    "qui", "que", "quoi", "dont", "où", "ou", "si", "ne", "pas", "plus", "moins", "très",
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "is", "it",
    "i", "you", "he", "she", "we", "they", "my", "your", "his", "her", "our", "their",
    "with", "from", "that", "this", "be", "are", "was", "were", "have", "has", "had",
    "do", "does", "did", "not", "no", "yes", "ok", "oui", "non", "bah", "bref", "genre",
    "mdr", "lol", "ptdr", "xd", "haha", "ah", "oh", "eh", "hein", "bon", "ben", "c'est",
}

TYPE_LABELS = {
    "DM": "Messages privés",
    "GROUP_DM": "Groupes privés",
    "GUILD_TEXT": "Salons serveur",
    "GUILD_VOICE": "Salons vocaux",
    "GUILD_NEWS": "Annonces",
    "PUBLIC_THREAD": "Fils publics",
    "PRIVATE_THREAD": "Fils privés",
    "0": "Salon serveur",
    "1": "Messages privés",
    "3": "Groupes privés",
}

WEEKDAYS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]
WORD_RE = re.compile(r"[a-zA-ZàâäéèêëïîôùûüçÀÂÄÉÈÊËÏÎÔÙÛÜÇ']{3,}", re.UNICODE)
URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
EMOJI_RE = re.compile(
    "["
    "\U0001F600-\U0001F64F\U0001F300-\U0001F5FF\U0001F680-\U0001F6FF"
    "\U0001F1E0-\U0001F1FF\U00002702-\U000027B0\U000024C2-\U0001F251"
    "]+",
    flags=re.UNICODE,
)


def truncate(s: str, n: int = 48) -> str:
    s = s.replace("\n", " ").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def fmt_duration_ms(ms: int) -> str:
    if ms <= 0:
        return "0 min"
    total_min = ms // 60000
    hours, minutes = divmod(total_min, 60)
    if hours >= 24:
        days, hours = divmod(hours, 24)
        return f"{days} j {hours} h {minutes} min"
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min"


def parse_event_dt(ev: dict) -> datetime | None:
    ts = ev.get("timestamp")
    if isinstance(ts, str):
        ts = ts.strip('"').replace("T", " ")[:19]
        try:
            return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass
    for key in ("_day_utc", "_day_pt"):
        day = ev.get(key)
        if day and isinstance(day, str):
            try:
                return datetime.strptime(day[:10], "%Y-%m-%d")
            except ValueError:
                pass
    return None


MAX_VOICE_SESSION_MS = 86_400_000  # 24 h — filtre les durées corrompues dans l'export


def voice_session_ms(ev: dict) -> int | None:
    raw = ev.get("duration")
    if raw is None:
        return None
    dur = int(raw)
    if dur <= 0:
        return None
    return min(dur, MAX_VOICE_SESSION_MS)


def build_voice_channel_map(
    pkg: PackageRoot,
    serveurs_name: str | None,
    channel_index: dict,
    channel_meta: dict[str, dict],
) -> dict[str, dict]:
    mapping: dict[str, dict] = {}
    if serveurs_name:
        for server_dir in pkg.iter_subdirs(serveurs_name):
            ch_file = f"{serveurs_name}/{server_dir}/channels.json"
            guild_file = f"{serveurs_name}/{server_dir}/guild.json"
            if not pkg.file_exists(ch_file) or not pkg.file_exists(guild_file):
                continue
            guild = pkg.load_json(guild_file)
            for ch in pkg.load_json(ch_file):
                mapping[str(ch["id"])] = {
                    "name": ch.get("name", "?"),
                    "type": ch.get("type"),
                    "guild_id": str(guild.get("id", "")),
                    "guild_name": guild.get("name"),
                }
    for cid, meta in channel_meta.items():
        mapping.setdefault(
            cid,
            {"name": meta.get("name", cid), "type": meta.get("raw_type"), "guild_id": None, "guild_name": None},
        )
    for cid, label in channel_index.items():
        mapping.setdefault(
            str(cid),
            {"name": anonymize_name(truncate(str(label))), "type": None, "guild_id": None, "guild_name": None},
        )
    return mapping


def analyze_voice(
    pkg: PackageRoot,
    activite_name: str | None,
    channel_map: dict[str, dict],
    channel_index: dict,
) -> dict:
    if not activite_name:
        return {"available": False}

    seen: set[str] = set()
    ch_duration: Counter = Counter()
    ch_sessions: Counter = Counter()
    guild_duration: Counter = Counter()
    month_duration: Counter = Counter()
    year_duration: Counter = Counter()
    hour_duration: Counter = Counter()
    ch_monthly: dict[str, Counter] = defaultdict(Counter)

    joins = leaves = speaking = listening = 0
    lines_scanned = 0

    event_files = [
        f"{activite_name}/{sub}/events-2026-00000-of-00001.json"
        for sub in ("modeling", "reporting", "analytics")
    ]

    voice_markers = (
        '"event_type":"voice_',
        '"event_type":"join_voice',
        '"event_type":"leave_voice',
        '"event_type":"start_speaking"',
        '"event_type":"start_listening"',
    )

    for rel in event_files:
        if not pkg.file_exists(rel):
            continue
        for line in pkg.iter_lines(rel):
            lines_scanned += 1
            if not any(m in line for m in voice_markers):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            eid = ev.get("event_id")
            if eid and eid in seen:
                continue
            if eid:
                seen.add(eid)

            et = ev.get("event_type")
            cid = str(ev.get("channel_id", ""))

            if et == "voice_disconnect":
                dur = voice_session_ms(ev)
                if dur is None:
                    continue
                ch_duration[cid] += dur
                ch_sessions[cid] += 1
                dt = parse_event_dt(ev)
                if dt:
                    ym = dt.strftime("%Y-%m")
                    month_duration[ym] += dur
                    year_duration[str(dt.year)] += dur
                    hour_duration[dt.hour] += dur
                    ch_monthly[cid][ym] += dur
                info = channel_map.get(cid, {})
                ch_type = ev.get("channel_type")
                if info.get("guild_name"):
                    guild_key = info["guild_name"]
                elif ch_type in (1, 3):
                    guild_key = "Messages privés / Groupes"
                else:
                    guild_key = "Serveur inconnu"
                guild_duration[guild_key] += dur
            elif et == "join_voice_channel":
                joins += 1
            elif et == "leave_voice_channel":
                leaves += 1
            elif et == "start_speaking":
                speaking += 1
            elif et == "start_listening":
                listening += 1

    total_ms = sum(ch_duration.values())
    session_count = sum(ch_sessions.values())

    def channel_label(cid: str) -> str:
        info = channel_map.get(cid, {})
        if info.get("name"):
            return str(info["name"])
        return str(channel_index.get(cid, f"Salon {cid}"))

    top_voice = []
    for cid, ms in ch_duration.most_common(50):
        info = channel_map.get(cid, {})
        sessions = ch_sessions[cid]
        top_voice.append({
            "id": cid,
            "name": channel_label(cid),
            "guild": info.get("guild_name") or "Privé / inconnu",
            "duration_ms": ms,
            "duration_fmt": fmt_duration_ms(ms),
            "sessions": sessions,
            "avg_session_fmt": fmt_duration_ms(ms // sessions) if sessions else "0 min",
            "share_pct": round(ms / total_ms * 100, 2) if total_ms else 0,
            "by_month": [
                {"label": m, "value_ms": d, "hours": round(d / 3_600_000, 2)}
                for m, d in sorted(ch_monthly[cid].items())
            ],
        })

    return {
        "available": total_ms > 0 or joins > 0,
        "lines_scanned": lines_scanned,
        "note": (
            "Temps calculé via voice_disconnect (millisecondes), plafonné à 24 h par session "
            "(certaines lignes de l'export contiennent des durées aberrantes). "
            "Peut être incomplet si les statistiques d'usage étaient désactivées."
        ),
        "total_ms": total_ms,
        "total_fmt": fmt_duration_ms(total_ms),
        "total_hours": round(total_ms / 3_600_000, 1),
        "sessions": session_count,
        "avg_session_fmt": fmt_duration_ms(total_ms // session_count) if session_count else "0 min",
        "joins": joins,
        "leaves": leaves,
        "speaking_events": speaking,
        "listening_events": listening,
        "by_month": [
            {"label": m, "hours": round(d / 3_600_000, 2), "value_fmt": fmt_duration_ms(d)}
            for m, d in sorted(month_duration.items())
        ],
        "by_year": [
            {"label": y, "hours": round(d / 3_600_000, 1), "value_fmt": fmt_duration_ms(d)}
            for y, d in sorted(year_duration.items())
        ],
        "by_hour": [
            {"label": f"{h:02d}h", "minutes": round(hour_duration[h] / 60_000, 0)}
            for h in range(24)
        ],
        "by_guild": [
            {
                "label": g,
                "hours": round(d / 3_600_000, 1),
                "value_fmt": fmt_duration_ms(d),
                "share_pct": round(d / total_ms * 100, 1) if total_ms else 0,
            }
            for g, d in guild_duration.most_common(30)
        ],
        "top_channels": top_voice,
    }


def anonymize_name(name: str) -> str:
    if "Direct Message with" in name:
        user = name.replace("Direct Message with ", "").split("#")[0].strip()
        return f"DM — {user}"
    if name.startswith("Unknown channel in "):
        return name.replace("Unknown channel in ", "") + " (salon)"
    return name


def channel_series(cid: str, counters: dict[str, dict]) -> dict:
    return {
        "by_month": [{"label": m, "value": c} for m, c in sorted(counters["monthly"][cid].items())],
        "by_year": [{"label": y, "value": c} for y, c in sorted(counters["yearly"][cid].items())],
        "by_hour": [{"label": f"{h:02d}h", "value": counters["hourly"][cid][h]} for h in range(24)],
        "by_weekday": [{"label": d, "value": counters["weekday"][cid][d]} for d in WEEKDAYS],
    }


def analyze_package(pkg: PackageRoot, activity_lines: int = 500_000) -> dict:
    compte = pkg.compte
    messages_name = pkg.messages
    serveurs_name = pkg.serveurs
    activite_name = pkg.activite

    if not compte or not messages_name:
        raise ValueError("Export invalide : dossiers Compte/Messages introuvables dans la source.")

    user = pkg.load_json(f"{compte}/user.json")
    channel_index = pkg.load_json(f"{messages_name}/index.json")

    by_year: Counter = Counter()
    by_month: Counter = Counter()
    by_day: Counter = Counter()
    by_hour: Counter = Counter()
    by_weekday: Counter = Counter()
    by_type: Counter = Counter()
    by_channel: Counter = Counter()
    length_buckets = Counter({"0": 0, "1-10": 0, "11-50": 0, "51-200": 0, "201+": 0})
    lengths: list[int] = []

    channel_meta: dict[str, dict] = {}
    channel_time: dict[str, dict] = {}
    guild_counts: Counter = Counter()
    guild_channels: Counter = Counter()
    guild_names: dict[str, str] = {}
    guild_time: dict[str, dict] = defaultdict(lambda: {"first": None, "last": None, "months": set()})

    ch_monthly: dict[str, Counter] = defaultdict(Counter)
    ch_yearly: dict[str, Counter] = defaultdict(Counter)
    ch_hourly: dict[str, Counter] = defaultdict(Counter)
    ch_weekday: dict[str, Counter] = defaultdict(Counter)
    guild_monthly: dict[str, Counter] = defaultdict(Counter)

    words: Counter = Counter()
    urls: Counter = Counter()
    heatmap: Counter = Counter()

    total_messages = 0
    total_chars = 0
    empty_messages = 0
    with_attachments = 0
    questions = 0
    emoji_messages = 0
    all_caps = 0
    dm_channels = 0

    first_date = None
    last_date = None

    counters = {
        "monthly": ch_monthly,
        "yearly": ch_yearly,
        "hourly": ch_hourly,
        "weekday": ch_weekday,
    }

    for channel_dir in pkg.iter_subdirs(messages_name):
        messages_file = f"{messages_name}/{channel_dir}/messages.json"
        if not pkg.file_exists(messages_file):
            continue

        channel_id = channel_dir.lstrip("c")
        ch_type = "INCONNU"
        ch_name = channel_index.get(channel_id, channel_id)
        guild_id = None
        guild_name = None

        channel_file = f"{messages_name}/{channel_dir}/channel.json"
        if pkg.file_exists(channel_file):
            ch = pkg.load_json(channel_file)
            ch_type = ch.get("type", "INCONNU")
            if ch.get("name"):
                ch_name = ch["name"]
            if ch.get("guild"):
                guild_id = ch["guild"].get("id")
                guild_name = ch["guild"].get("name")
            elif "Unknown channel in " in str(ch_name):
                guild_name = str(ch_name).replace("Unknown channel in ", "")

        if str(ch_type) in ("DM", "1"):
            dm_channels += 1

        try:
            messages = pkg.load_json(messages_file)
        except json.JSONDecodeError:
            continue
        if not messages:
            continue

        count = len(messages)
        by_channel[channel_id] = count
        by_type[ch_type] += count
        channel_meta[channel_id] = {
            "name": anonymize_name(truncate(str(ch_name))),
            "type": TYPE_LABELS.get(str(ch_type), str(ch_type)),
            "raw_type": str(ch_type),
        }

        ch_first = None
        ch_last = None
        ch_months: set[str] = set()

        for msg in messages:
            total_messages += 1
            ts = msg.get("Timestamp", "")
            content = msg.get("Contents") or ""
            ln = len(content)

            lengths.append(ln)
            total_chars += ln
            if ln == 0:
                length_buckets["0"] += 1
                empty_messages += 1
            elif ln <= 10:
                length_buckets["1-10"] += 1
            elif ln <= 50:
                length_buckets["11-50"] += 1
            elif ln <= 200:
                length_buckets["51-200"] += 1
            else:
                length_buckets["201+"] += 1

            if msg.get("Attachments"):
                with_attachments += 1
            if content.strip().endswith("?"):
                questions += 1
            if EMOJI_RE.search(content):
                emoji_messages += 1
            if len(content) > 3 and content.isupper() and any(c.isalpha() for c in content):
                all_caps += 1

            if ts:
                try:
                    dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
                    ym = ts[:7]
                    y = str(dt.year)
                    wd = WEEKDAYS[dt.weekday()]

                    by_year[y] += 1
                    by_month[ym] += 1
                    by_day[ts[:10]] += 1
                    by_hour[dt.hour] += 1
                    by_weekday[wd] += 1
                    heatmap[(wd, dt.hour)] += 1

                    ch_months.add(ym)
                    ch_monthly[channel_id][ym] += 1
                    ch_yearly[channel_id][y] += 1
                    ch_hourly[channel_id][dt.hour] += 1
                    ch_weekday[channel_id][wd] += 1

                    if guild_id or guild_name:
                        gid = guild_id or guild_name
                        guild_counts[gid] += 1
                        guild_channels[gid] += 0  # incremented once per channel below
                        if guild_name:
                            guild_names[gid] = guild_name
                        guild_monthly[gid][ym] += 1
                        gt = guild_time[gid]
                        gt["months"].add(ym)
                        if gt["first"] is None or dt < gt["first"]:
                            gt["first"] = dt
                        if gt["last"] is None or dt > gt["last"]:
                            gt["last"] = dt

                    if ch_first is None or dt < ch_first:
                        ch_first = dt
                    if ch_last is None or dt > ch_last:
                        ch_last = dt
                    if first_date is None or dt < first_date:
                        first_date = dt
                    if last_date is None or dt > last_date:
                        last_date = dt
                except ValueError:
                    pass

            for w in WORD_RE.findall(content.lower()):
                if w not in STOPWORDS and w not in SPAM_WORDS and len(w) > 2:
                    words[w] += 1
            for url in URL_RE.findall(content):
                domain = re.sub(r"^https?://(www\.)?", "", url).split("/")[0].lower()
                urls[domain] += 1

        if guild_id or guild_name:
            gid = guild_id or guild_name
            guild_channels[gid] += 1

        ch_span = (ch_last - ch_first).days + 1 if ch_first and ch_last else 1
        ch_active_months = len(ch_months) or 1
        channel_time[channel_id] = {
            "first": ch_first.strftime("%Y-%m") if ch_first else None,
            "last": ch_last.strftime("%Y-%m") if ch_last else None,
            "active_months": ch_active_months,
            "active_years": len({m[:4] for m in ch_months}),
            "avg_per_month": round(count / ch_active_months, 1),
            "avg_per_day": round(count / ch_span, 1),
        }

    # Serveurs officiels
    servers_joined = []
    if serveurs_name:
        for server_dir in pkg.iter_subdirs(serveurs_name):
            gf = f"{serveurs_name}/{server_dir}/guild.json"
            if pkg.file_exists(gf):
                g = pkg.load_json(gf)
                servers_joined.append({"id": g.get("id"), "name": g.get("name")})
                guild_names.setdefault(g["id"], g.get("name"))

    span_days = (last_date - first_date).days + 1 if first_date and last_date else 1
    months_active = len(by_month)
    month_values = list(by_month.values())

    all_months = sorted(by_month.items())
    by_month_all = []
    avg_month = round(total_messages / months_active, 1) if months_active else 0
    for ym, val in all_months:
        y, m = map(int, ym.split("-"))
        dim = monthrange(y, m)[1]
        by_month_all.append({
            "label": ym,
            "value": val,
            "avg_per_day": round(val / dim, 1),
            "vs_monthly_avg": round(val - avg_month, 1),
        })

    yearly_growth = []
    years_sorted = sorted(by_year.items())
    for i, (y, val) in enumerate(years_sorted):
        prev = years_sorted[i - 1][1] if i > 0 else None
        growth = round((val - prev) / prev * 100, 1) if prev and prev > 0 else None
        yearly_growth.append({"label": y, "value": val, "growth_pct": growth})

    busiest_day = by_day.most_common(1)[0] if by_day else (None, 0)
    heatmap_data = [
        {"day": d, "hour": h, "value": heatmap[(d, h)]}
        for d in WEEKDAYS for h in range(24)
    ]

    top_channels = []
    for cid, n in by_channel.most_common(50):
        meta = channel_meta[cid]
        time = channel_time[cid]
        top_channels.append({
            "id": cid,
            "name": meta["name"],
            "type": meta["type"],
            "messages": n,
            "share_pct": round(n / total_messages * 100, 2) if total_messages else 0,
            "period": f"{time['first']} → {time['last']}",
            **time,
            **channel_series(cid, counters),
        })

    top_servers = []
    for gid, n in guild_counts.most_common(50):
        gt = guild_time[gid]
        months = len(gt["months"]) or 1
        span = (gt["last"] - gt["first"]).days + 1 if gt["first"] and gt["last"] else 1
        top_servers.append({
            "id": str(gid),
            "name": guild_names.get(gid, str(gid)),
            "messages": n,
            "channels": guild_channels[gid],
            "share_pct": round(n / total_messages * 100, 2) if total_messages else 0,
            "period": f"{gt['first'].strftime('%Y-%m') if gt['first'] else '?'} → {gt['last'].strftime('%Y-%m') if gt['last'] else '?'}",
            "active_months": months,
            "avg_per_month": round(n / months, 1),
            "avg_per_day": round(n / span, 1),
            "by_month": [{"label": m, "value": c} for m, c in sorted(guild_monthly[gid].items())],
        })

    # Billing résumé (sans données sensibles)
    billing = {"payments_count": 0, "descriptions": Counter()}
    pay_path = f"{compte}/user_data_exports/discord_billing/payments.json"
    if pkg.file_exists(pay_path):
        pay = pkg.load_json(pay_path)
        billing["payments_count"] = pay.get("record_count", len(pay.get("records", [])))
        for rec in pay.get("records", []):
            desc = rec.get("description") or "Autre"
            billing["descriptions"][desc] += 1
    billing["top_descriptions"] = [
        {"label": k, "value": v} for k, v in billing["descriptions"].most_common(8)
    ]

    # Activité
    activity = {"lines_analyzed": 0, "browsers": Counter(), "cities": Counter(), "event_types": Counter()}
    events_path = f"{activite_name}/modeling/events-2026-00000-of-00001.json" if activite_name else None
    if activity_lines > 0 and events_path and pkg.file_exists(events_path):
        lines = 0
        for line in pkg.iter_lines(events_path):
            lines += 1
            if lines > activity_lines:
                break
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            activity["event_types"][ev.get("event_type", "?")] += 1
            if ev.get("browser"):
                activity["browsers"][ev["browser"]] += 1
            city = ev.get("city")
            if city and city != "null":
                activity["cities"][city] += 1
        activity["lines_analyzed"] = lines

    voice_channel_map = build_voice_channel_map(pkg, serveurs_name, channel_index, channel_meta)
    voice = analyze_voice(pkg, activite_name, voice_channel_map, channel_index)

    premium_until = user.get("premium_until")
    dm_msgs = sum(n for cid, n in by_channel.items() if channel_meta.get(cid, {}).get("raw_type") in ("DM", "1"))
    guild_msgs = total_messages - dm_msgs

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": pkg.source_label,
        "account": {
            "display_name": user.get("global_name") or user.get("username"),
            "premium_until": premium_until[:10] if premium_until else None,
            "clients": [
                f.replace("USED_", "").replace("_", " ").title()
                for f in user.get("flags", []) if f.startswith("USED_")
            ],
        },
        "overview": {
            "total_messages": total_messages,
            "total_channels": len(by_channel),
            "total_servers_joined": len(servers_joined),
            "total_servers_with_messages": len(guild_counts),
            "dm_channels": dm_channels,
            "total_chars": total_chars,
            "avg_length": round(total_chars / total_messages, 1) if total_messages else 0,
            "median_length": round(statistics.median(lengths), 1) if lengths else 0,
            "max_length": max(lengths) if lengths else 0,
            "empty_messages": empty_messages,
            "with_attachments": with_attachments,
            "attachment_rate_pct": round(with_attachments / total_messages * 100, 1) if total_messages else 0,
            "questions": questions,
            "emoji_messages": emoji_messages,
            "all_caps_messages": all_caps,
            "dm_messages": dm_msgs,
            "guild_messages": guild_msgs,
            "first_message": first_date.strftime("%Y-%m-%d") if first_date else None,
            "last_message": last_date.strftime("%Y-%m-%d") if last_date else None,
            "busiest_day": busiest_day[0],
            "busiest_day_count": busiest_day[1],
        },
        "averages": {
            "per_day": round(total_messages / span_days, 1) if span_days else 0,
            "per_month": avg_month,
            "per_year": round(total_messages / len(by_year), 1) if by_year else 0,
            "median_month": round(statistics.median(month_values), 1) if month_values else 0,
            "span_days": span_days,
            "months_with_activity": months_active,
            "peak_month": max(all_months, key=lambda x: x[1])[0] if all_months else None,
            "peak_month_count": max(month_values) if month_values else 0,
        },
        "by_year": [{"label": y, "value": c} for y, c in sorted(by_year.items())],
        "yearly_growth": yearly_growth,
        "by_month_all": by_month_all,
        "by_hour": [{"label": f"{h:02d}h", "value": by_hour[h]} for h in range(24)],
        "by_weekday": [{"label": d, "value": by_weekday[d]} for d in WEEKDAYS],
        "by_type": [{"label": TYPE_LABELS.get(str(t), str(t)), "value": c} for t, c in by_type.most_common()],
        "length_buckets": [{"label": k, "value": length_buckets[k]} for k in ["0", "1-10", "11-50", "51-200", "201+"]],
        "heatmap": heatmap_data,
        "top_channels": top_channels,
        "top_servers": top_servers,
        "top_words": [{"label": w, "value": c} for w, c in words.most_common(20)],
        "top_domains": [{"label": d, "value": c} for d, c in urls.most_common(15)],
        "billing": {
            "payments_count": billing["payments_count"],
            "top_descriptions": billing["top_descriptions"],
        },
        "activity": {
            "lines_analyzed": activity["lines_analyzed"],
            "browsers": [{"label": b, "value": c} for b, c in activity["browsers"].most_common(8)],
            "cities": [{"label": c, "value": n} for c, n in activity["cities"].most_common(10)],
            "event_types": [{"label": t, "value": c} for t, c in activity["event_types"].most_common(12)],
        },
        "voice": voice,
    }
