#!/usr/bin/env python3
"""e-KRÉTA helper for the quaternion.kreta plugin. Unofficial API.

Usage: kreta.py fetch [--max-age SECONDS] | schools | login | browser-start |
       browser-finish | logout

Input (including credentials) is one JSON object on stdin, never argv. Output
is one JSON object on stdout. The password is used once and never stored; the
OAuth tokens live in the desktop keyring.
"""

import base64
import contextlib
import datetime as dt
import fcntl
import hashlib
import html
import http.cookiejar
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

APP = "quaternion.kreta"
IDP = "https://idp.e-kreta.hu"
CLIENT_ID = "kreta-ellenorzo-student-mobile-ios"
REDIRECT = "https://mobil.e-kreta.hu/ellenorzo-student/prod/oauthredirect"
SCOPE = ("openid email offline_access kreta-ellenorzo-webapi.public "
         "kreta-eugyintezes-webapi.public kreta-fileservice-webapi.public "
         "kreta-mobile-global-webapi.public kreta-dkt-webapi.public kreta-ier-webapi.public")
BROWSER_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) "
              "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1")
TOKEN_UA = "eKretaStudent/264745 CFNetwork/1494.0.7 Darwin/23.4.0"
API_UA = "hu.ekreta.student/1.0.5/Android/0/0"
DKT_ENTRY = "https://kretadktapi-kk.e-kreta.hu/dktapi"
REPORT_VERSION = 2  # Bump when the report gains fields, to skip an older cache.
MAX_BYTES = 8 * 1024 * 1024
TIMEOUT = 20
INSTITUTE = re.compile(r"[a-z0-9][a-z0-9-]{1,63}")


class Fail(Exception):
    def __init__(self, code, message=""):
        super().__init__(code)
        self.code, self.message = code, message


# ---- HTTP -------------------------------------------------------------------

class NoRedirect(urllib.request.HTTPRedirectHandler):
    # Never follow automatically: a redirect must not carry a password or a
    # bearer token anywhere we have not checked.
    def redirect_request(self, *args, **kwargs):
        return None


def opener(cookies=None):
    handlers = [NoRedirect()]
    if cookies is not None:
        handlers.append(urllib.request.HTTPCookieProcessor(cookies))
    return urllib.request.build_opener(*handlers)


def request(client, url, data=None, headers=None):
    """Returns (status, headers, text). HTTP errors are returned, not raised."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {})
    try:
        try:
            res = client.open(req, timeout=TIMEOUT)
        except urllib.error.HTTPError as err:
            res = err
        with res:
            raw = res.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise Fail("unexpected", "response too large")
            return res.status, res.headers, raw.decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as err:
        raise Fail("network") from err


def parse_json(text):
    try:
        return json.loads(text)
    except ValueError as err:
        raise Fail("unexpected", "invalid JSON from KRÉTA") from err


# ---- Storage ----------------------------------------------------------------

def private_dir(base):
    """Our own directory under base: owned by us, not a symlink, closed to everyone else."""
    path = os.path.join(base, APP)
    os.makedirs(base, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        os.mkdir(path, 0o700)
    try:
        # O_NOFOLLOW refuses a symlink; fstat then judges the directory we hold open.
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as err:
        raise Fail("unsafe_storage") from err
    try:
        info = os.fstat(fd)
    finally:
        os.close(fd)
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Fail("unsafe_storage")
    return path


def cache_dir():
    return private_dir(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"))


def runtime_dir():
    base = os.environ.get("XDG_RUNTIME_DIR")
    return private_dir(base) if base else cache_dir()


def write_private(path, value):
    # A fresh, exclusively created 0600 file, then an atomic swap into place.
    directory = os.path.dirname(path)
    for _ in range(10):
        tmp = os.path.join(directory, f".{os.path.basename(path)}.{secrets.token_hex(8)}.tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            break
        except FileExistsError:
            continue
    else:
        raise Fail("unsafe_storage")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(value, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def read_private(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            return None
        with os.fdopen(fd, encoding="utf-8") as handle:
            fd = -1
            value = json.load(handle)
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None
    finally:
        if fd >= 0:
            os.close(fd)


def remove(path):
    with contextlib.suppress(FileNotFoundError):
        os.remove(path)


def cache_path():
    return os.path.join(cache_dir(), "data.json")


def secret_tool(*args, value=None):
    try:
        return subprocess.run(["secret-tool", *args], input=value, capture_output=True,
                              text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as err:
        raise Fail("keyring") from err


def load_session():
    res = secret_tool("lookup", "service", APP)
    if res.returncode != 0:
        # Exit 1 with no message is "not found"; anything else is a keyring problem.
        if res.stderr.strip():
            raise Fail("keyring")
        return None
    try:
        return json.loads(res.stdout)
    except ValueError:
        return None


def save_session(session):
    res = secret_tool("store", "--label=KRÉTA login (Omarchy plugin)", "service", APP,
                      value=json.dumps(session))
    if res.returncode != 0:
        raise Fail("keyring")


def clear_session():
    remove(cache_path())
    res = secret_tool("clear", "service", APP)
    if res.returncode != 0 and load_session() is not None:
        # Failed, and the entry is still there (load_session raises if the keyring is unreadable).
        raise Fail("keyring")


@contextlib.contextmanager
def locked():
    # Refresh tokens rotate, and there is one widget per monitor.
    fd = os.open(os.path.join(runtime_dir(), "lock"), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


# ---- Login ------------------------------------------------------------------

def b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def pkce():
    verifier = b64url(secrets.token_bytes(32))
    query = urllib.parse.urlencode({
        "prompt": "login",
        "nonce": b64url(secrets.token_bytes(32)),
        "response_type": "code",
        "code_challenge_method": "S256",
        "scope": SCOPE,
        "code_challenge": b64url(hashlib.sha256(verifier.encode()).digest()),
        "redirect_uri": REDIRECT,
        "client_id": CLIENT_ID,
        "state": b64url(secrets.token_bytes(16)),
    })
    return verifier, f"{IDP}/connect/authorize?{query}"


def code_from_redirect(url):
    if not url.startswith(REDIRECT + "?"):
        return None
    return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("code", [None])[0]


def follow(client, url, data=None, headers=None):
    """Walks redirects inside the IDP. Returns (code, url, page)."""
    for _ in range(12):
        status, res_headers, text = request(client, url, data, {"User-Agent": BROWSER_UA, **(headers or {})})
        if not 300 <= status < 400:
            return None, url, text
        target = urllib.parse.urljoin(url, res_headers.get("Location", ""))
        if target.startswith(REDIRECT):
            code = code_from_redirect(target)
            if not code:
                raise Fail("unexpected", "redirect without a code")
            return code, target, ""
        if not target.startswith(IDP + "/"):
            raise Fail("unexpected", "redirect left the login server")
        url, data, headers = target, None, None
    raise Fail("unexpected", "too many redirects")


def input_value(page, name):
    for tag in re.findall(r"<input\b[^>]*>", page):
        if re.search(rf'\bname="{re.escape(name)}"', tag):
            found = re.search(r'\bvalue="([^"]*)"', tag)
            return html.unescape(found.group(1)) if found else ""
    return None


def login_error(page):
    found = re.search(r'class="[^"]*validation-summary-errors[^"]*"[^>]*>(.*?)</div>', page, re.S)
    if not found:
        return ""
    return clean(html.unescape(re.sub(r"<[^>]+>", " ", found.group(1))), 200)


def password_login(institute, username, password):
    verifier, authorize = pkce()
    client = opener(http.cookiejar.CookieJar())
    _, page_url, page = follow(client, authorize)
    token = input_value(page, "__RequestVerificationToken")
    if not token:
        raise Fail("unexpected", "login form not found")
    form = {
        "ReturnUrl": input_value(page, "ReturnUrl") or "",
        "IsTemporaryLogin": "False",
        "UserName": username,
        "Password": password,
        "InstituteCode": institute,
        "loginType": "InstituteLogin",
        "ClientId": "",
        "__RequestVerificationToken": token,
    }
    code, _, body = follow(client, f"{IDP}/account/login", form, {"Referer": page_url, "Origin": IDP})
    if not code:
        message = login_error(body)
        if message:
            raise Fail("bad_credentials", message)
        callback = re.search(r"(/connect/authorize/callback\?[^\"'\s<>]+)", body)
        if callback:
            code, _, _ = follow(client, IDP + html.unescape(callback.group(1)))
    if not code:
        raise Fail("browser_needed")
    return exchange(code, verifier)


def jwt_claims(token):
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError) as err:
        raise Fail("unexpected", "unreadable token") from err


def token_request(form):
    status, _, text = request(opener(), f"{IDP}/connect/token", form,
                              {"User-Agent": TOKEN_UA, "Accept": "*/*"})
    if status >= 500:
        raise Fail("network")
    reply = parse_json(text)
    if reply.get("error") == "invalid_grant":
        raise Fail("session_expired")
    if status != 200 or not reply.get("access_token"):
        raise Fail("unexpected", clean(reply.get("error"), 100) or f"HTTP {status}")
    return reply


def make_session(reply, old=None):
    old = old or {}
    claims = jwt_claims(reply["access_token"])
    institute = str(claims.get("kreta:institute_code") or old.get("institute") or "").lower()
    if not INSTITUTE.fullmatch(institute):
        raise Fail("unexpected", "no institute in token")
    return {
        "institute": institute,
        "access_token": reply["access_token"],
        "refresh_token": reply.get("refresh_token") or old.get("refresh_token", ""),
        "expires_at": now().timestamp() + float(reply.get("expires_in") or 1800),
    }


def exchange(code, verifier):
    return make_session(token_request({
        "code": code, "code_verifier": verifier, "redirect_uri": REDIRECT,
        "client_id": CLIENT_ID, "grant_type": "authorization_code",
    }))


def refresh(session):
    new = make_session(token_request({
        "refresh_token": session.get("refresh_token", ""),
        "institute_code": session.get("institute", ""),
        "client_id": CLIENT_ID,
        "grant_type": "refresh_token",
        "refresh_user_data": "false",
    }), session)
    save_session(new)
    return new


def search_schools(query):
    query = query.strip()[:80]
    if len(query) < 3:
        return []
    url = f"{IDP}/logininstituteselector?" + urllib.parse.urlencode({"searchValue": query})
    status, _, page = request(opener(), url, headers={"User-Agent": BROWSER_UA})
    if status != 200:
        raise Fail("network")
    return parse_schools(page)


def parse_schools(page):
    schools = []
    for code, label in re.findall(r'data-val="([^"]*)"[^>]*>([^<]*)</a>', page):
        code = html.unescape(code)
        if INSTITUTE.fullmatch(code.lower()):
            label = clean(html.unescape(label), 200)
            # "Name (code - om)" -> "Name"
            schools.append({"code": code.lower(), "name": re.sub(r"\s*\([^()]*\)$", "", label)})
    return schools[:8]


# ---- Parsing ----------------------------------------------------------------

def now():
    return dt.datetime.now(dt.timezone.utc)


def clean(value, limit=200):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()[:limit]


def rich_text(value, limit=2000):
    text = str(value or "")[:limit * 4]
    text = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</div>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]*>", "", text)).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n", text).strip()[:limit]


def name_of(item, key, field="Nev"):
    inner = item.get(key)
    return clean(inner.get(field)) if isinstance(inner, dict) else ""


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def local_time(value):
    """KRÉTA timestamps are UTC; DKT ones are naive local time (see dkt_day)."""
    try:
        stamp = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.timezone.utc)
    return stamp.astimezone()


def day(value):
    stamp = local_time(value)
    return stamp.date().isoformat() if stamp else ""


def dkt_day(value):
    found = re.match(r"\d{4}-\d{2}-\d{2}", str(value or ""))
    return found.group(0) if found else ""


def rows(value, limit=3000):
    return [row for row in value[:limit] if isinstance(row, dict)] if isinstance(value, list) else []


def weighted(pairs):
    total = sum(weight for _, weight in pairs)
    return round(sum(value * weight for value, weight in pairs) / total, 2) if total > 0 else None


def parse_grades(raw):
    subjects, months, exact = {}, {}, {}
    for row in rows(raw):
        subject = name_of(row, "Tantargy") or "?"
        kind = {"evkozi_jegy_ertekeles": "midyear", "felevi_jegy_ertekeles": "halfyear",
                "evvegi_jegy_ertekeles": "endyear"}.get(name_of(row, "Tipus"), "other")
        value = number(row.get("SzamErtek"))
        value = int(value) if value is not None and 1 <= value <= 5 else 0
        weight = number(row.get("SulySzazalekErteke"))
        weight = 100 if weight is None else weight
        percent = name_of(row, "ErtekFajta", "Uid") == "3,Szazalekos"
        date = day(row.get("KeszitesDatuma"))
        entry = subjects.setdefault(subject, {"name": subject, "grades": [], "halfYear": 0, "endYear": 0})
        counts = kind == "midyear" and value > 0 and not percent and weight > 0
        if kind == "halfyear" and value:
            entry["halfYear"] = value
        elif kind == "endyear" and value:
            entry["endYear"] = value
        else:
            text = clean(row.get("SzovegesErtek"), 80)
            entry["grades"].append({
                "value": 0 if percent else value,
                "text": text,
                "weight": weight,
                "date": date,
                "topic": clean(row.get("Tema")) or name_of(row, "Mod", "Leiras"),
                "counts": counts,
            })
        if counts:
            exact.setdefault(subject, []).append((value, weight))
            if date:
                months.setdefault(date[:7], []).append((value, weight))
    for entry in subjects.values():
        entry["grades"].sort(key=lambda g: g["date"], reverse=True)
        entry["average"] = weighted(exact.get(entry["name"], []))
    # Like the official app: the mean of the subject averages, from exact values.
    averages = [sum(v * w for v, w in p) / sum(w for _, w in p) for p in exact.values()]
    return {
        "overall": round(sum(averages) / len(averages), 2) if averages else None,
        "subjects": sorted(subjects.values(), key=lambda s: s["name"].casefold()),
        "months": [{"month": month, "average": weighted(pairs), "count": len(pairs)}
                   for month, pairs in sorted(months.items(), reverse=True)],
    }


def parse_homework(raw, dkt_raw, today):
    items = []
    for row in rows(raw):
        items.append({
            "subject": name_of(row, "Tantargy"),
            "due": day(row.get("HataridoDatuma")),
            "text": rich_text(row.get("Szoveg")),
            "teacher": clean(row.get("RogzitoTanarNeve")),
        })
    for row in rows(dkt_raw):
        title, body = clean(row.get("cim")), rich_text(row.get("szoveg"))
        items.append({
            "subject": clean(row.get("tantargyNev")),
            "due": dkt_day(row.get("beadasHatarido")) or dkt_day(row.get("oraDatum")),
            "text": "\n".join(part for part in (title, body) if part),
            "teacher": clean(row.get("alkalmazottNev")),
        })
    cutoff = (today - dt.timedelta(days=7)).isoformat()
    items = [i for i in items if i["due"] >= cutoff]
    upcoming = sorted((i for i in items if i["due"] >= today.isoformat()), key=lambda i: i["due"])
    past = sorted((i for i in items if i["due"] < today.isoformat()), key=lambda i: i["due"], reverse=True)
    for item in past:
        item["past"] = True
    return (upcoming + past)[:60]


def parse_lessons(raw, today):
    lessons = []
    for row in rows(raw):
        start, end = local_time(row.get("KezdetIdopont")), local_time(row.get("VegIdopont"))
        if not start or start.date() < today:
            continue
        index = number(row.get("Oraszam"))
        lessons.append({
            "date": start.date().isoformat(),
            "start": start.strftime("%H:%M"),
            "end": end.strftime("%H:%M") if end else "",
            "number": int(index) if index is not None else None,
            "subject": name_of(row, "Tantargy") or clean(row.get("Nev")),
            "teacher": clean(row.get("TanarNeve")),
            "substitute": clean(row.get("HelyettesTanarNeve")),
            "room": clean(row.get("TeremNeve")).replace("_", " "),
            "cancelled": name_of(row, "Allapot") == "Elmaradt",
        })
    lessons.sort(key=lambda l: (l["date"], l["start"]))
    changes = [l for l in lessons if l["cancelled"] or l["substitute"]]
    regular = [l for l in lessons if l["number"] is not None]
    first = regular[0]["date"] if regular else ""
    return {"changes": changes[:60], "day": [l for l in regular if l["date"] == first][:20]}


def parse_absences(raw):
    items = []
    for row in rows(raw):
        lesson = row.get("Ora") if isinstance(row.get("Ora"), dict) else {}
        index = number(lesson.get("Oraszam"))
        late = name_of(row, "Tipus") == "keses"
        items.append({
            "date": day(row.get("Datum")),
            "number": int(index) if index is not None else None,
            "subject": name_of(row, "Tantargy"),
            "state": {"Igazolt": "justified", "Igazolando": "pending"}.get(
                clean(row.get("IgazolasAllapota")), "unjustified"),
            "late": late,
            "minutes": int(number(row.get("KesesPercben")) or 0) if late else 0,
            "reason": name_of(row, "IgazolasTipusa", "Leiras"),
        })
    items.sort(key=lambda i: (i["date"], i["number"] or 0), reverse=True)
    missed = [i for i in items if not i["late"]]
    totals = {state: sum(i["state"] == state for i in missed)
              for state in ("justified", "pending", "unjustified")}
    return {**totals, "total": len(missed), "lates": len(items) - len(missed),
            "lateMinutes": sum(i["minutes"] for i in items), "items": items[:200]}


# ---- API --------------------------------------------------------------------

class Api:
    def __init__(self, session):
        self.session = session
        self.client = opener()

    def get(self, url, headers=None):
        for attempt in (0, 1):
            if attempt or now().timestamp() + 30 >= self.session.get("expires_at", 0):
                self.session = refresh(self.session)
            status, _, text = request(self.client, url, headers={
                "User-Agent": API_UA,
                "Authorization": "Bearer " + self.session["access_token"],
                **(headers or {}),
            })
            if status != 401:
                break
        if status != 200:
            raise Fail("unexpected", f"HTTP {status}")
        return parse_json(text)

    def student(self, path):
        return self.get(f"https://{self.session['institute']}.e-kreta.hu/ellenorzo/V3/Sajat/{path}")

    def dkt_homework(self):
        base = str(self.get(f"{DKT_ENTRY}/intezmenyek/bff/url"))
        parts = urllib.parse.urlsplit(base)
        if parts.scheme != "https" or not (parts.hostname or "").endswith(".e-kreta.hu"):
            raise Fail("unexpected", "untrusted DKT address")
        user = self.get(f"{base}/intezmenyek/felhasznalo/tanulo")
        headers = {"IntezmenyId": str(user.get("intezmenyId")), "TanevId": str(user.get("tanevId"))}
        return self.get(f"{base}/intezmenyek/tanulok/hazifeladatok", headers)


def build_report(api, previous):
    today = dt.date.today()
    previous = previous or {}
    report, warnings, errors = {}, [], []

    def section(name, keys, load):
        try:
            report.update(load())
        except Fail as err:
            if err.code in ("session_expired", "keyring"):
                raise
            errors.append(err)
            warnings.append(name)
            report.update({key: previous.get(key, empty) for key, empty in keys.items()})

    def student():
        data = api.student("TanuloAdatlap")
        return {"student": {"name": clean(data.get("Nev")), "school": clean(data.get("IntezmenyNev"))}}

    def homework():
        since = (today - dt.timedelta(days=30)).isoformat()
        plain = api.student(f"HaziFeladatok?datumTol={since}")
        try:
            dkt = api.dkt_homework()
        except Fail as err:
            if err.code in ("session_expired", "keyring"):
                raise
            dkt = []  # Not every school uses DKT.
            warnings.append("dkt")
        return {"homework": parse_homework(plain, dkt, today)}

    def timetable():
        def utc(date):
            local = dt.datetime.combine(date, dt.time()).astimezone()
            return local.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        raw = api.student(f"OrarendElemek?datumTol={utc(today)}&datumIg={utc(today + dt.timedelta(days=15))}")
        return parse_lessons(raw, today)

    section("student", {"student": {}}, student)
    section("grades", {"overall": None, "subjects": [], "months": []},
            lambda: parse_grades(api.student("Ertekelesek")))
    section("homework", {"homework": []}, homework)
    section("absences", {"absences": None},
            lambda: {"absences": parse_absences(api.student("Mulasztasok"))})
    section("timetable", {"changes": [], "day": []}, timetable)
    if len(errors) == 5:
        raise errors[0]
    report["warnings"] = warnings
    report["version"] = REPORT_VERSION
    report["fetchedAt"] = int(now().timestamp())
    return report


# ---- Commands ---------------------------------------------------------------

def cmd_fetch(max_age):
    session = load_session()
    if not session:
        return {"signedIn": False}
    # The school's code, for the link to its KRÉTA web page.
    signed_in = {"signedIn": True, "institute": session.get("institute", "")}
    cached = read_private(cache_path())
    if cached and cached.get("version") == REPORT_VERSION and now().timestamp() - cached.get("fetchedAt", 0) < max_age:
        return {**signed_in, "report": cached}
    try:
        report = build_report(Api(session), cached)
    except Fail as err:
        if err.code == "session_expired":
            clear_session()
            return {"signedIn": False, "error": err.code}
        return {**signed_in, "report": cached, "error": err.code, "message": err.message}
    write_private(cache_path(), report)
    return {**signed_in, "report": report}


def finish_login(session):
    remove(cache_path())  # Never show the previous account's data.
    save_session(session)
    return cmd_fetch(0)


def pkce_path():
    return os.path.join(runtime_dir(), "pkce.json")


def run(command, args, data):
    if command == "schools":
        return {"schools": search_schools(str(data.get("query", "")))}
    with locked():
        if command == "fetch":
            max_age = float(args[1]) if args[:1] == ["--max-age"] else 0
            return cmd_fetch(max_age)
        if command == "login":
            institute = str(data.get("institute", "")).strip().lower()
            username = str(data.get("username", "")).strip()
            password = str(data.get("password", ""))
            if not INSTITUTE.fullmatch(institute):
                raise Fail("invalid_institute")
            if not username or not password:
                raise Fail("missing_fields")
            return finish_login(password_login(institute, username, password))
        if command == "browser-start":
            verifier, url = pkce()
            write_private(pkce_path(), {"verifier": verifier})
            return {"url": url}
        if command == "browser-finish":
            pending = read_private(pkce_path())
            code = code_from_redirect(str(data.get("redirect", "")).strip())
            if not pending or not code:
                raise Fail("browser_code")
            session = exchange(code, pending["verifier"])
            remove(pkce_path())
            return finish_login(session)
        if command == "logout":
            session = load_session()
            clear_session()
            if session and session.get("refresh_token"):
                with contextlib.suppress(Fail):
                    request(opener(), f"{IDP}/connect/revocation",
                            {"token": session["refresh_token"], "token_type_hint": "refresh_token",
                             "client_id": CLIENT_ID}, {"User-Agent": TOKEN_UA})
            return {"signedIn": False}
    raise Fail("unexpected", "unknown command")


def main(argv):
    command = argv[0] if argv else ""
    try:
        data = {}
        if command in ("schools", "login", "browser-finish"):
            data = json.loads(sys.stdin.readline() or "{}")
        result = run(command, argv[1:], data)
    except Fail as err:
        result = {"error": err.code, "message": err.message}
    except Exception as err:  # The widget needs JSON; never echo input back.
        result = {"error": "unexpected", "message": type(err).__name__}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
