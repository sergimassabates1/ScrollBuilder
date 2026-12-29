"""Ensayo de SB-679: cola de publicación en disco, sin PR; es la única que escribe en `main`. Una pasada corta; quien la repite es systemd.

Fases de una tanda: probar -> instalar -> comprobar -> guardar (main) -> hecha. Cada fase se apunta
ANTES de hacerla y repetirla no hace daño: si el proceso muere, la pasada siguiente la retoma.
Uso: cola.py pasada | pedir <carpeta> <autor> <título> [--tarea ID] | revisar <sha> <revisor> | estado
"""

# ruff: noqa: E501
import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

R = Path(__file__).resolve().parent / "mundo"
ORIGEN, CLON, VERS, ACTUAL = R / "origen.git", R / "clon", R / "versiones", R / "actual"
ENTRADA = R / "entrada.git"  # los commits pedidos: ni rama ni PR en el origen
PUERTO, UNIDAD, MAX = 18679, "ensayo679-app.service", 3
ID = [
    "-c",
    "user.name=cola",
    "-c",
    "user.email=cola@example.invalid",
    "-c",
    "core.hooksPath=/dev/null",
]


def bd():
    c = sqlite3.connect(R / "cola.db", timeout=20, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=FULL")
    c.executescript("""
    CREATE TABLE IF NOT EXISTS cambios(id INTEGER PRIMARY KEY, sha TEXT UNIQUE, autor TEXT, titulo TEXT, tarea TEXT, revisado TEXT, revisor TEXT,
      estado TEXT, motivo TEXT DEFAULT '', solo INT DEFAULT 0);
    CREATE TABLE IF NOT EXISTS tandas(id INTEGER PRIMARY KEY, fase TEXT, miembros TEXT, base TEXT, sha TEXT, anterior TEXT);
    CREATE TABLE IF NOT EXISTS pruebas(arbol TEXT PRIMARY KEY, ok INT, detalle TEXT, segundos REAL);
    CREATE TABLE IF NOT EXISTS eventos(at REAL, pid INT, que TEXT);""")
    return c


def git(*a, cwd=CLON, ok=False):
    r = subprocess.run(["git", *ID, *a], cwd=cwd, capture_output=True, text=True)
    if ok:
        return r.returncode == 0
    if r.returncode:
        raise RuntimeError(f"git {a[0]}: {r.stderr.strip()[:200]}")
    return r.stdout.strip()


class Cola:
    def __init__(self):
        self.c = bd()

    def di(self, que):
        self.c.execute("INSERT INTO eventos VALUES(?,?,?)", (time.time(), os.getpid(), que))
        print(que, flush=True)

    def pon(self, ids, estado, motivo=""):
        for i in ids:
            self.c.execute("UPDATE cambios SET estado=?, motivo=? WHERE id=?", (estado, motivo, i))
            self.di(f"cambio {i}: {estado}{' · ' + motivo if motivo else ''}")

    def tanda(self, t, **k):
        self.c.execute(
            f"UPDATE tandas SET {', '.join(x + '=?' for x in k)} WHERE id=?", (*k.values(), t["id"])
        )

    def cambio(self, i):
        return self.c.execute("SELECT * FROM cambios WHERE id=?", (i,)).fetchone()

    # --- git
    def preparar(self):
        for x in CLON.glob(".git/*.lock"):
            x.unlink()  # restos de una pasada muerta: hay un solo dueño del clon
        if not (CLON / ".git").exists() or not git("rev-parse", "HEAD", ok=True):
            shutil.rmtree(CLON, ignore_errors=True)
            git("clone", "-q", str(ORIGEN), str(CLON), cwd=R)
        git("merge", "--abort", ok=True)
        git("fetch", "-q", "--prune", "origin")
        git("fetch", "-q", str(ENTRADA), "refs/cola/*:refs/cola/*")

    def unir(self, base, ids):
        """(sha de la unión, el primero que choca o None)."""
        git("checkout", "-q", "--force", "--detach", base)
        git("clean", "-qfdx")
        for i in ids:
            m = self.cambio(i)
            # Un commit por cambio, sin commits de unión: la historia queda en línea.
            if not git("merge", "-q", "--squash", m["sha"], ok=True):
                git("reset", "-q", "--merge", ok=True)
                return None, i
            git("commit", "-q", "--allow-empty", "-m", m["titulo"])
        return git("rev-parse", "HEAD"), None

    def probar(self, sha):
        """Cada árbol se prueba una vez: si el proceso muere, lo ya probado vale."""
        arbol = git("rev-parse", sha + "^{tree}")
        if r := self.c.execute("SELECT * FROM pruebas WHERE arbol=?", (arbol,)).fetchone():
            return r["ok"], r["detalle"]
        self.di(f"prueba {sha[:8]}")
        git("checkout", "-q", "--force", "--detach", sha)
        git("clean", "-qfdx")
        ini = time.time()
        r = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "-v"],
            cwd=CLON,
            capture_output=True,
            text=True,
            timeout=120,
        )
        malas = [x.split()[1] for x in r.stderr.splitlines() if x.startswith(("FAIL:", "ERROR:"))]
        self.c.execute(
            "INSERT INTO pruebas VALUES(?,?,?,?)",
            (arbol, r.returncode == 0, ", ".join(malas), time.time() - ini),
        )
        self.di(
            f"prueba {sha[:8]}: {'verde' if r.returncode == 0 else 'rojo · ' + ', '.join(malas)}"
        )
        return r.returncode == 0, ", ".join(malas)

    # --- una pasada
    def pasada(self):
        self.preparar()
        while True:
            t = self.c.execute(
                "SELECT * FROM tandas WHERE fase!='hecha' ORDER BY id LIMIT 1"
            ).fetchone()
            if t is None and not self.formar():
                return
            if t is not None:
                getattr(self, "f_" + t["fase"])(t, json.loads(t["miembros"]))

    def formar(self):
        ids = []
        for m in self.c.execute(
            "SELECT * FROM cambios WHERE estado='esperando' AND revisado=sha AND revisor!=autor ORDER BY solo, id"
        ).fetchall():
            if m["solo"] and ids:
                break
            ids.append(m["id"])
            if m["solo"] or len(ids) == MAX:
                break
        if not ids:
            return False
        self.c.execute("BEGIN")
        self.c.execute("INSERT INTO tandas(fase, miembros) VALUES('probar', ?)", (json.dumps(ids),))
        self.pon(ids, "publicando")
        self.c.execute("COMMIT")
        return True

    def quitar(self, t, ids, i, estado, motivo):
        self.c.execute("BEGIN")
        self.pon([i], estado, motivo)
        if estado == "esperando":
            self.c.execute("UPDATE cambios SET solo=1 WHERE id=?", (i,))
        quedan = [x for x in ids if x != i]
        self.tanda(t, miembros=json.dumps(quedan), fase="probar" if quedan else "hecha")
        self.c.execute("COMMIT")

    def f_probar(self, t, ids):
        base = git("rev-parse", "origin/main")
        sha, choca = self.unir(base, ids)
        if choca:
            solo, _ = self.unir(base, [choca])
            return self.quitar(
                t,
                ids,
                choca,
                *(
                    ("esperando", "choca con otro de la tanda: va en la siguiente")
                    if solo
                    else ("parado", "choca con lo publicado")
                ),
            )
        if self.probar(sha)[0]:
            anterior = os.readlink(ACTUAL).rsplit("/", 1)[-1]
            return self.tanda(t, base=base, sha=sha, anterior=anterior, fase="instalar")
        ok, mal = self.probar(base)
        if not ok:
            self.pon(ids, "parado", f"lo publicado ya falla: {mal}")
            return self.tanda(t, fase="hecha")
        a, b = 0, len(ids)  # el prefijo a pasa, el prefijo b falla
        while b - a > 1:
            k = (a + b) // 2
            a, b = (k, b) if self.probar(self.unir(base, ids[:k])[0])[0] else (a, k)
        malo = ids[b - 1]
        ok, mal = self.probar(self.unir(base, [malo])[0])
        self.quitar(
            t,
            ids,
            malo,
            *(
                ("esperando", "falla junto a otro: va solo en la siguiente")
                if ok
                else ("parado", f"falla la prueba {mal}")
            ),
        )

    def poner(self, sha):
        destino = VERS / sha
        if not destino.exists():
            tmp = VERS / (sha + ".tmp")
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir()
            tar = subprocess.run(
                ["git", "archive", sha], cwd=CLON, capture_output=True, check=True
            ).stdout
            subprocess.run(["tar", "x", "-C", str(tmp)], input=tar, check=True)
            (tmp / "VERSION").write_text(sha)
            os.replace(tmp, destino)
        nuevo = R / "actual.nuevo"
        nuevo.unlink(missing_ok=True)
        nuevo.symlink_to(destino)
        os.replace(nuevo, ACTUAL)  # de golpe: nunca queda a medias
        subprocess.run(["systemctl", "--user", "restart", UNIDAD], capture_output=True)

    def sana(self, sha):
        for _ in range(16):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{PUERTO}/version", timeout=1) as r:
                    if r.read().decode() == sha:
                        return True
            except OSError:
                pass
            time.sleep(0.25)
        return False

    def f_instalar(self, t, ids):
        self.di(f"instala {t['sha'][:8]} (antes {t['anterior'][:8]})")
        self.poner(t["sha"])
        self.tanda(t, fase="comprobar")

    def f_comprobar(self, t, ids):
        if self.sana(t["sha"]):
            self.di("comprobada: responde con la versión nueva")
            return self.tanda(t, fase="guardar")
        self.poner(t["anterior"])
        self.di(
            f"vuelve a {t['anterior'][:8]}: {'responde' if self.sana(t['anterior']) else 'NO RESPONDE'}"
        )
        self.c.execute("BEGIN")
        if len(ids) == 1:
            self.pon(ids, "parado", "al instalarlo no arrancó; sigue la versión anterior")
        else:
            self.pon(ids, "esperando", "la tanda no arrancó: van de uno en uno")
            self.c.executemany("UPDATE cambios SET solo=1 WHERE id=?", [(i,) for i in ids])
        self.tanda(t, fase="hecha")
        self.c.execute("COMMIT")

    def f_guardar(self, t, ids):
        git("fetch", "-q", "origin")
        if not git("merge-base", "--is-ancestor", t["sha"], "origin/main", ok=True):
            git("checkout", "-q", "--force", "-B", "main", t["sha"])
            if not git("push", "-q", "origin", "main", ok=True):  # sin forzar: alguien movió main
                self.di("main se ha movido: se vuelve a probar con lo nuevo")
                git("fetch", "-q", "origin")
                return self.tanda(t, fase="probar")
        self.c.execute("BEGIN")
        self.pon(ids, "en producción")
        self.tanda(t, fase="hecha")
        self.c.execute("COMMIT")


if __name__ == "__main__":
    if sys.argv[1] == "pasada":
        with open(R / "pasada.lock", "w") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                sys.exit(0)
            Cola().pasada()
    elif sys.argv[1] == "pedir":
        carpeta, autor, titulo = sys.argv[2:5]
        tarea = sys.argv[6] if len(sys.argv) > 6 else None
        sha = git("rev-parse", "HEAD", cwd=carpeta)
        # Se copia ya: la carpeta del agente puede desaparecer sin perder el cambio.
        git("fetch", "-q", carpeta, f"{sha}:refs/cola/{sha}", cwd=ENTRADA)
        bd().execute(
            "INSERT OR IGNORE INTO cambios(sha, autor, titulo, tarea, estado) VALUES(?,?,?,?,'esperando')",
            (sha, autor, titulo, tarea),
        )
        print(sha)
    elif sys.argv[1] == "revisar":
        bd().execute(
            "UPDATE cambios SET revisado=sha, revisor=? WHERE sha=?", (sys.argv[3], sys.argv[2])
        )
    else:
        for r in bd().execute("SELECT * FROM cambios"):
            print(
                f"{r['id']} {r['titulo']:<24} {(r['tarea'] or 'sin tarea'):<10} {r['estado']}{' · ' + r['motivo'] if r['motivo'] else ''}"
            )
