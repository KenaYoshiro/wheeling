# requires: flask
import argparse
import json
import logging
import sqlite3
import sys

from flask import Flask, abort, jsonify, request

p = argparse.ArgumentParser()
p.add_argument("cmd")
p.add_argument("--db")
p.add_argument("--port", type=int)
a = p.parse_args()


def q(sql, *v):
    with sqlite3.connect(a.db) as c:
        c.execute("create table if not exists n(id integer primary key, title, body)")
        r = c.execute(sql, v)
        return r.fetchall(), r.lastrowid, r.rowcount


if a.cmd == "count":
    print(q("select count(*) from n")[0][0][0])
    sys.exit()
app = Flask(__name__)
logging.getLogger("werkzeug").disabled = True
d = lambda r: dict(zip(("id", "title", "body"), r))


def body():
    j = request.get_json(silent=True) or {}
    return (j["title"], j.get("body", "")) if j.get("title") else abort(400)


@app.route("/notes", methods=["GET", "POST"])
def notes():
    if request.method == "POST":
        b = body()
        return d((q("insert into n(title,body) values(?,?)", *b)[1], *b)), 201
    s = request.args.get("q", "").lower()
    return jsonify([d(r) for r in q("select * from n order by id")[0] if s in f"{r[1]}\n{r[2]}".lower()])


@app.route("/notes/<int:i>", methods=["GET", "PUT", "DELETE"])
def note(i):
    if request.method == "DELETE":
        return ("", 204) if q("delete from n where id=?", i)[2] else abort(404)
    if request.method == "PUT" and not q("update n set title=?, body=? where id=?", *body(), i)[2]:
        abort(404)
    r = q("select * from n where id=?", i)[0]
    return d(r[0]) if r else abort(404)


@app.after_request
def log(r):
    print(
        json.dumps({"method": request.method, "path": request.path, "status": r.status_code}),
        file=sys.stderr,
        flush=True,
    )
    return r


app.run("127.0.0.1", a.port)
