# requires: segno, ua-parser[regex], flask
import argparse
import io
import secrets
import sqlite3
from urllib.parse import urlsplit

import segno
from flask import Flask, abort, redirect, request, send_file
from ua_parser import parse_user_agent

p = argparse.ArgumentParser()
p.add_argument("cmd")
p.add_argument("--db")
p.add_argument("--port", type=int)
a = p.parse_args()
app = Flask(__name__)


def db():
    c = sqlite3.connect(a.db)
    c.execute("create table if not exists l(code, url)")
    c.execute("create table if not exists k(code, b)")
    return c


def url(code):
    r = db().execute("select url from l where code=?", (code,)).fetchone()
    return r[0] if r else abort(404)


@app.post("/links")
def new():
    u = (request.get_json(silent=True) or {}).get("url", "")
    if urlsplit(u).scheme not in ("http", "https"):
        abort(400)
    code = secrets.token_hex(3)
    with db() as c:
        c.execute("insert into l values(?,?)", (code, u))
    return {"code": code}, 201


@app.get("/<code>")
def go(code):
    u = url(code)
    b = parse_user_agent(request.headers.get("User-Agent", ""))
    with db() as c:
        c.execute("insert into k values(?,?)", (code, b.family if b else "Other"))
    return redirect(u, 302)


@app.get("/<code>/qr.png")
def qr(code):
    f = io.BytesIO()
    segno.make(url(code), micro=False).save(f, kind="png", scale=8)
    f.seek(0)
    return send_file(f, "image/png")


@app.get("/<code>/stats")
def stats(code):
    url(code)
    r = dict(db().execute("select b, count(*) from k where code=? group by b", (code,)).fetchall())
    return {"clicks": sum(r.values()), "browsers": r}


app.run("127.0.0.1", a.port)
