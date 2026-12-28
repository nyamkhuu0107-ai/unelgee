"""Үнэлгээний вэб. Дотоод сүлжээнд зөвхөн Python хэрэгтэй: python server.py"""
import json
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("UNELGEE_DATA") or os.path.join(HERE, "data.json")
PORT = int(os.environ.get("UNELGEE_PORT") or os.environ.get("PORT") or 8080)
BUCKET = os.environ.get("S3_BUCKET")  # байвал өгөгдлийг диск биш файлын санд хадгална
OBJECT = os.environ.get("S3_PREFIX", "") + "data.json"
JUDGES = 5
PEOPLE = 20
CRITERIA = 8
LOCK = threading.Lock()
S3 = None
SEEN = {}  # шүүгчийн түлхүүр -> сүүлд холбогдсон хугацаа


def token():
    return secrets.token_urlsafe(12)


def blank():
    return [[None] * len(S["criteria"]) for _ in S["people"]]


def password():
    return f"{secrets.randbelow(10**6):06}"


def new_state():
    people = [f"Оролцогч {i}" for i in range(1, PEOPLE + 1)]
    return {
        "admin": token(),
        "title": "Үнэлгээ",
        "people": people,
        "criteria": [f"Төрөл {i}" for i in range(1, CRITERIA + 1)],
        "judges": [
            {"name": f"Шүүгч {i}", "user": f"shuugch{i}", "pass": password(), "token": token(),
             "marks": [[None] * CRITERIA for _ in people], "sent": [False] * PEOPLE}
            for i in range(1, JUDGES + 1)
        ],
    }


def upgrade(old):
    """Нийтлэг нэвтрэх нэртэй хувилбарын файлыг нэр, оноотой нь шилжүүлнэ."""
    return {
        **{k: old[k] for k in ("admin", "title", "people", "criteria")},
        "judges": [
            {"name": j["name"], "user": f"shuugch{i}", "pass": password(), "token": token(),
             "marks": j["marks"], "sent": [j["done"]] * len(old["people"])}
            for i, j in enumerate(old["judges"], 1)
        ],
    }


def s3():
    global S3
    if S3 is None:
        import boto3
        from botocore.config import Config

        S3 = boto3.client("s3", config=Config(connect_timeout=5, read_timeout=10))
    return S3


def load():
    """Хадгалсан төлөв, огт хадгалаагүй бол None. Бусад алдаанд зогсоно: оноог дарж бичихээс сэргийлнэ."""
    if BUCKET:
        try:
            return json.loads(s3().get_object(Bucket=BUCKET, Key=OBJECT)["Body"].read())
        except s3().exceptions.NoSuchKey:
            return None
    if os.path.exists(DATA):
        with open(DATA, encoding="utf-8") as f:
            return json.load(f)
    return None


def save():
    if BUCKET:
        data = json.dumps(S, ensure_ascii=False, indent=2).encode()
        s3().put_object(Bucket=BUCKET, Key=OBJECT, Body=data, ContentType="application/json")
        return
    tmp = DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(S, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA)


def lan_ip():
    # UDP connect нь өгөгдөл илгээхгүй, зөвхөн ашиглах сүлжээний хаягийг олно.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def results():
    """Бүх шүүгч оноогоо илгээсэн оролцогчид, байраар."""
    rows = []
    top = len(S["judges"]) * len(S["criteria"]) * 10
    for p in range(len(S["people"])):
        if all(j["sent"][p] for j in S["judges"]):
            marks = [j["marks"][p] for j in S["judges"]]  # [шүүгч][төрөл]
            total, money = sum(map(sum, marks)), S["money"][p]
            # Авах дүн = мөнгөн дүн x авсан оноо / дээд оноо, бүхэл төгрөгт тоймлоно
            award = (2 * money * total + top) // (2 * top)
            rows.append({"p": p, "marks": marks, "total": total, "money": money, "award": award})
    rows.sort(key=lambda r: -r["total"])
    for r in rows:
        r["rank"] = 1 + sum(o["total"] > r["total"] for o in rows)
    return rows


def is_admin(key):
    return secrets.compare_digest(key.encode(), S["admin"].encode())


def find_judge(key):
    for j in S["judges"]:
        if secrets.compare_digest(key.encode(), j["token"].encode()):
            return j
    return None


def view(key):
    base = {
        "title": S["title"],
        "people": S["people"],
        "criteria": S["criteria"],
        "judges": [{"name": j["name"], "sent": j["sent"]} for j in S["judges"]],
        "results": results(),
    }
    if is_admin(key):
        now = time.monotonic()
        return {
            **base,
            "role": "admin",
            "screen": S["screen"],
            "money": S["money"],
            "address": f"http://{lan_ip()}:{PORT}",
            "accounts": [
                {"user": j["user"], "pass": j["pass"], "online": now - SEEN.get(j["token"], -99) < 10}
                for j in S["judges"]
            ],
        }
    if secrets.compare_digest(key.encode(), S["screen"].encode()):
        return {**base, "role": "screen", "last": S.get("last")}
    j = find_judge(key)
    if j:
        SEEN[key] = time.monotonic()
        return {**base, "role": "judge", "me": j["name"], "marks": j["marks"], "sent": j["sent"]}
    return None


def clean(value, limit=80):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def moved(old, new):
    """Тоо өөрчлөгдсөн эсвэл нэр байраа сольсон бол өгсөн оноо өөр мөрөнд очно."""
    return len(old) != len(new) or any(n != o and n in old for o, n in zip(old, new))


def login(body):
    """Нэвтрэх нэр, нууц үг зөв бол шүүгчийн түлхүүрийг буцаана."""
    user, pw = clean(body.get("user")).casefold(), clean(body.get("pass"))
    for j in S["judges"]:
        if j["user"].casefold() == user and secrets.compare_digest(j["pass"].encode(), pw.encode()):
            return j["token"]
    return None


def act(key, body):
    """Алдааны мессеж буцаана, амжилттай бол None."""
    what = body.get("do")
    judge = find_judge(key)
    if judge and what in ("score", "submit"):
        if body.get("people") != S["people"] or body.get("criteria") != S["criteria"]:
            return "Нэрсийн жагсаалт дөнгөж өөрчлөгдлөө. Сүүлийн оноогоо шалгана уу."
        if what == "submit":
            p = body.get("p")
            if type(p) is not int or not 0 <= p < len(S["people"]):
                return "Буруу хүсэлт."
            if None in judge["marks"][p]:
                return "Бүх төрлөөр оноо өгнө үү."
            judge["sent"][p] = True
            if all(j["sent"][p] for j in S["judges"]):
                S["last"] = p  # дэлгэцэнд харуулах сүүлд дууссан оролцогч
        else:
            items = body.get("items")
            if not isinstance(items, list) or not all(
                isinstance(x, list)
                and len(x) == 3
                and all(type(n) is int for n in x)
                and 0 <= x[0] < len(S["people"])
                and 0 <= x[1] < len(S["criteria"])
                and 1 <= x[2] <= 10
                for x in items
            ):
                return "Оноо 1-10 байх ёстой."
            if any(judge["sent"][x[0]] for x in items):
                return "Энэ оролцогчийн оноог аль хэдийн илгээсэн байна."
            for p, c, v in items:
                judge["marks"][p][c] = v
    elif is_admin(key):
        i = body.get("i")
        if what == "settings":
            lists = [body.get(k) for k in ("people", "criteria", "judges")]
            if not all(isinstance(x, list) for x in lists):
                return "Буруу хүсэлт."
            people, criteria, names = [[clean(n) for n in x] for x in lists]
            money = body.get("money")
            if money is None and len(people) == len(S["people"]):
                money = S["money"]
            if (
                not isinstance(money, list)
                or len(money) != len(people)
                or not all(type(m) is int and 0 <= m <= 10**12 for m in money)
            ):
                return "Мөнгөн дүнг зөв оруулна уу."
            money = [m for p, m in zip(people, money) if p]
            people = [p for p in people if p]
            accounts = body.get("accounts")
            if not isinstance(accounts, list) or not all(isinstance(a, dict) for a in accounts):
                return "Буруу хүсэлт."
            accounts = [(clean(a.get("user")), clean(a.get("pass"))) for a in accounts]
            if not 1 <= len(people) <= 100:
                return "1-100 оролцогч оруулна уу."
            if len(criteria) != CRITERIA or not all(criteria):
                return "8 төрлийн нэрийг бүгдийг нь бичнэ үү."
            if len(names) != JUDGES or not all(names):
                return "5 шүүгчийн нэрийг бүгдийг нь оруулна уу."
            if len(accounts) != JUDGES or not all(u and len(p) >= 4 for u, p in accounts):
                return "Шүүгч бүрд нэвтрэх нэр, 4-өөс доошгүй тэмдэгттэй нууц үг оруулна уу."
            if len({u.casefold() for u, _ in accounts}) != JUDGES:
                return "Шүүгчдийн нэвтрэх нэр давхардсан байна."
            if any(x is not None for j in S["judges"] for row in j["marks"] for x in row) and (
                moved(S["people"], people) or moved(S["criteria"], criteria)
            ):
                return (
                    "Оноо өгч эхэлсэн тул нэр засаж болно, харин нэмэх, хасах, "
                    "дарааллыг солих боломжгүй. Эхлээд бүх оноог цэвэрлэнэ үү."
                )
            resize = len(people) != len(S["people"])
            S.update(title=clean(body.get("title")) or "Үнэлгээ", people=people, criteria=criteria, money=money)
            for j, n, (user, pw) in zip(S["judges"], names, accounts):
                if (user, pw) != (j["user"], j["pass"]):
                    j["token"] = token()  # хуучин нэр, нууц үгээр орсон төхөөрөмжийг гаргана
                j.update({"name": n, "user": user, "pass": pw})
                if resize:
                    j["marks"], j["sent"] = blank(), [False] * len(people)
        elif what == "reopen":
            p = body.get("p")
            if type(i) is not int or type(p) is not int or not (0 <= i < JUDGES and 0 <= p < len(S["people"])):
                return "Буруу хүсэлт."
            S["judges"][i]["sent"][p] = False
        elif what == "reset":
            for j in S["judges"]:
                j["marks"], j["sent"] = blank(), [False] * len(S["people"])
        else:
            return "Буруу хүсэлт."
    else:
        return "Танд энэ үйлдлийг хийх эрх алга."
    save()
    return None


class Handler(BaseHTTPRequestHandler):
    timeout = 20

    def log_message(self, *args):
        pass

    def send(self, code, data, kind="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def reply(self, key, error=None):
        v = view(key)
        if v is None:
            return self.send(403, {"error": "Дахин нэвтэрнэ үү."})
        if error:
            return self.send(400, {"error": error})
        self.send(200, v)

    def do_GET(self):
        if self.path == "/":
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html")
        if self.path == "/api":
            with LOCK:
                return self.reply(self.headers.get("X-Key", ""))
        self.send(404, {"error": "Олдсонгүй."})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if self.path != "/api" or not 0 < size <= 100_000:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.send(400, {"error": "Буруу хүсэлт."})
        key = self.headers.get("X-Key", "")
        with LOCK:
            if body.get("do") == "login":
                found = login(body)
            else:
                return self.reply(key, act(key, body))
        if found:
            return self.send(200, {"key": found})
        time.sleep(1)  # нууц үг таах оролдлогыг удаашруулна
        self.send(400, {"error": "Нэвтрэх нэр эсвэл нууц үг буруу байна."})


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # Windows дээр хоёр сервер нэг порт эзлэхээс сэргийлнэ
    daemon_threads = True


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    S = load()
    if S is not None:
        if "user" not in S["judges"][0]:
            S = upgrade(S)
            save()
    else:
        S = new_state()
        save()
    if "money" not in S:
        S["money"] = [0] * len(S["people"])
        save()
    if "screen" not in S:  # том дэлгэцийн, зөвхөн үзэх эрхтэй түлхүүр
        S["screen"] = token()
        save()
    admin_url = f"http://localhost:{PORT}/#{S['admin']}"
    try:
        server = Server(("0.0.0.0", PORT), Handler)  # nosec B104
    except OSError:
        sys.exit(f"{PORT} порт завгүй байна. Програм аль хэдийн нээлттэй эсэхийг шалгана уу.")
    print("Үнэлгээний вэб ажиллаж байна. Энэ цонхыг хааж болохгүй.\n")
    print("Зохион байгуулагч:", admin_url, flush=True)
    if not os.environ.get("UNELGEE_NO_BROWSER"):
        webbrowser.open(admin_url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
