"""Keep the `live` branch of the tree in README.md true: the song, the tide, and today's commits.

    python3 live.py            read the three sources and rewrite the text between the two markers
    python3 live.py connect    give this repository its Spotify keys (once, then every six months)

A source that does not answer keeps its last line. A line says when it was read once that is
over an hour ago or on another day. Needs Python and nothing else.
"""

import base64
import getpass
import html
import http.server
import json
import math
import os
import re
import secrets
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import webbrowser
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

REPOSITORY = "benpham3206/benpham3206"
README = Path(__file__).with_name("README.md")
START, END = "<!-- live:start -->", "<!-- live:end -->"
MONTEREY = ZoneInfo("America/Los_Angeles")
TIDE = ("https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?station=9413450&product=water_level"
        "&datum=MLLW&units=english&time_zone=gmt&format=json&range=1")
GITHUB = "https://api.github.com/search/commits"
ACCOUNTS, PLAYER = "https://accounts.spotify.com", "https://api.spotify.com/v1/me/player"
KEYS = ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET", "SPOTIFY_REFRESH_TOKEN")
SCOPES = "user-read-currently-playing user-read-recently-played"
CALLBACK = "http://127.0.0.1:9413/callback"


def ask(url, headers=None, form=None):
    """Return the JSON at `url`, or None when the answer is empty, as Spotify's is in silence."""
    data = urllib.parse.urlencode(form).encode() if form else None
    with urllib.request.urlopen(urllib.request.Request(url, data, headers or {}), timeout=20) as answer:
        body = answer.read(8_000_000)
    return json.loads(body) if body.strip() else None


def spotify_token(keys, form):
    pair = f"{keys['SPOTIFY_CLIENT_ID']}:{keys['SPOTIFY_CLIENT_SECRET']}".encode()
    answer = ask(f"{ACCOUNTS}/api/token", {"Authorization": "Basic " + base64.b64encode(pair).decode()}, form)
    new = answer.get("refresh_token")
    if new and new != keys.get("SPOTIFY_REFRESH_TOKEN"):
        # Spotify may replace the key, and then the old one stops working. The Action cannot save a secret.
        if keys.get("SPOTIFY_REFRESH_TOKEN"):
            print("::warning::Spotify replaced its key. Run `python3 live.py connect` again.")
        keys["SPOTIFY_REFRESH_TOKEN"] = new
    return answer["access_token"]


def plain(text, most=60):
    """Make outside text one short line without control or invisible characters."""
    text = "".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in text)
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most - 1].rstrip() + "…"


def song(keys):
    if not all(keys.get(key) for key in KEYS):
        return None
    token = spotify_token(keys, {"grant_type": "refresh_token", "refresh_token": keys["SPOTIFY_REFRESH_TOKEN"]})
    headers = {"Authorization": f"Bearer {token}"}
    now = ask(f"{PLAYER}/currently-playing", headers) or {}
    words, track = "playing on Spotify", now.get("item")
    if not (now.get("is_playing") and now.get("currently_playing_type") == "track" and track):
        words, track = "last on Spotify", ask(f"{PLAYER}/recently-played?limit=1", headers)["items"][0]["track"]
    title = html.escape(plain(f"{track['name']}, {track['artists'][0]['name']}"))
    # A file from his own disk has no page on Spotify, so its title stands without a link.
    if re.fullmatch(r"[A-Za-z0-9]{22}", track.get("id") or ""):
        title = f'<a href="https://open.spotify.com/track/{track["id"]}">{title}</a>'
    return f"{words}: {title}", datetime.now(UTC)


def tide(_keys):
    points = [(point["t"], float(point["v"])) for point in ask(TIDE)["data"] if point["v"]]
    heights = [height for _, height in points]
    if len(points) < 6 or not all(map(math.isfinite, heights)):
        raise ValueError("too few readings in the last hour")
    # Waves move single readings, so compare three with three. Under 0.1 ft in an hour is a turn.
    change = sum(heights[-3:]) / 3 - sum(heights[:3]) / 3
    way = "turning" if abs(change) < 0.1 else "rising" if change > 0 else "falling"
    when = datetime.strptime(points[-1][0], "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    return f"tide at Monterey: {way}, {heights[-1]:.1f} ft", when


def commits(keys):
    now = datetime.now(MONTEREY)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    headers = {"Authorization": f"Bearer {keys['GITHUB_TOKEN']}"} if keys.get("GITHUB_TOKEN") else {}
    found = []
    for page in range(1, 11):
        query = {"q": f"author:benpham3206 is:public author-date:>={midnight}", "per_page": 100, "page": page}
        answer = ask(f"{GITHUB}?{urllib.parse.urlencode(query)}", headers)
        found += answer["items"]
        if len(found) >= answer["total_count"] or not answer["items"]:
            break
    if answer["incomplete_results"] or len(found) != answer["total_count"]:
        raise ValueError("GitHub listed only a part")
    if not found:
        return "no public commits yet today", now
    projects = len({commit["repository"]["full_name"] for commit in found})
    return (f"{len(found)} commit{'s' * (len(found) > 1)} today in "
            f"{projects} public project{'s' * (projects > 1)}"), now


def clock(when):
    when = when.astimezone(MONTEREY)
    return f"{when:%b} {when.day}, {when.hour % 12 or 12}:{when:%M} {'am' if when.hour < 12 else 'pm'}"


def branch(old, keys, now):
    """Return the text for between the markers, or `old` when no line a person sees has changed."""
    known = {name: (text, datetime.fromisoformat(when))
             for text, name, when in re.findall(r"── (.*?)<!-- (\w+) (\S+) -->", old)}
    lines = []
    for source in (song, tide, commits):
        name = source.__name__
        try:
            line = source(keys)
        except Exception as fault:  # any fault at all keeps the last true line; its text could hold a key
            print(f"::warning::{name} did not answer: {type(fault).__name__} {getattr(fault, 'code', '')}")
            line = known.get(name)
        if line:
            text, when = line
            today = when.astimezone(MONTEREY).date() == now.astimezone(MONTEREY).date()
            late = not today or now - when > timedelta(hours=1)
            lines.append(f"{text}<!-- {name} {when.astimezone(UTC).isoformat(timespec='seconds')} -->"
                         + (f", read {clock(when)}" if late else ""))
    drawn = "".join(f"│   {'└' if line is lines[-1] else '├'}── {line}\n" for line in lines)

    def seen(text):
        return re.sub("<!--.*?-->", "", text)
    if seen(drawn) == seen(old.partition("\n")[2]):
        return old
    return f" — {clock(now)}\n{drawn}"


def update():
    page = README.read_text(encoding="utf-8")
    if page.count(START) != 1 or page.count(END) != 1 or page.index(START) > page.index(END):
        sys.exit(f"README.md needs one {START} and, after it, one {END}. Nothing was changed.")
    before, rest = page.split(START)
    old, after = rest.split(END)
    new = branch(old, dict(os.environ), datetime.now(UTC))
    print("changed" if new != old else "nothing changed")
    if new != old:
        README.write_text(before + START + new + END + after, encoding="utf-8")


def connect():
    """Ask Spotify for a key in the browser, try it, and save it as secrets of the repository."""
    keys = {"SPOTIFY_CLIENT_ID": input("Client ID: ").strip(),
            "SPOTIFY_CLIENT_SECRET": getpass.getpass("Client secret (stays hidden): ").strip()}
    state, codes = secrets.token_urlsafe(16), []

    class Callback(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked = urllib.parse.urlparse(self.path)
            answer = dict(urllib.parse.parse_qsl(asked.query))
            ours = asked.path == "/callback" and answer.get("state") == state
            if ours:
                codes.append(answer.get("code"))
            self.send_response(200 if ours else 404)
            self.end_headers()
            self.wfile.write(b"Done. Go back to Terminal." if ours else b"")

        def log_message(self, *_):
            """Stay silent, because the address holds the code."""

    with http.server.HTTPServer(("127.0.0.1", 9413), Callback) as server:
        server.timeout = 1
        webbrowser.open(f"{ACCOUNTS}/authorize?" + urllib.parse.urlencode({
            "client_id": keys["SPOTIFY_CLIENT_ID"], "response_type": "code", "redirect_uri": CALLBACK,
            "scope": SCOPES, "state": state}))
        print("Press Agree in the browser. This waits five minutes.")
        end = time.monotonic() + 300
        while not codes and time.monotonic() < end:
            server.handle_request()
    if not codes or not codes[0]:
        sys.exit("Spotify gave no permission. Nothing was saved.")
    try:
        spotify_token(keys, {"grant_type": "authorization_code", "code": codes[0], "redirect_uri": CALLBACK})
        line = song(keys)[0]
    except Exception as fault:
        sys.exit(f"Spotify refused the keys: {type(fault).__name__} {getattr(fault, 'code', '')}. Nothing was saved.")
    for key in KEYS:
        subprocess.run(["gh", "secret", "set", key, "--repo", REPOSITORY], input=keys[key], text=True, check=True)
    subprocess.run(["gh", "workflow", "run", "live.yml", "--repo", REPOSITORY], check=True)
    print(f"Works: {html.unescape(re.sub('<.*?>', '', line))}\nYour profile shows it in about a minute. "
          "Spotify ends this key after 180 days: run this again then.")


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["connect"]):
        sys.exit(__doc__)
    connect() if sys.argv[1:] else update()
