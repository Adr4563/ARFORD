r"""panel.py -- resultados del Romeo REAL, en vivo, leyendo su log.

La pagina de pruebas (pruebas/web) simula a Romeo en la PC. Esta, en
cambio, mira al robot: corre en la Pi, lee el log que deja
~/lanzar_romeo.sh (o ~/lanzar_tunel.sh) y muestra frase a frase lo que
entendio, lo que respondio, lo que leyo de la voz, el texto y la cara, tu
emocion fusionada (S_u) y el animo de Romeo, en dos cubos 3D.

No toca ROS ni el robot: solo lee el archivo. Por eso no cuesta nada y se
puede abrir y cerrar cuando se quiera.

Uso, en la Pi:
    python3 panel.py [ruta-del-log]       (por defecto ~/romeo_run.log)
y abrir http://<ip-de-la-pi>:8090/
"""
import json
import os
import re
import subprocess
import sys
import urllib.request

from flask import Flask, jsonify, Response

# Imagen de lo que ve la camara (ROMEO_CARA_JPG, la escribe _emotion_detector).
# Default = donde la pone lanzar_romeo.sh. Si no existe aun, /cara.jpg da 404.
CARA_JPG = os.path.expanduser(
    os.environ.get("ROMEO_CARA_JPG", "~/romeo/ultima_cara.jpg"))

LOG = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/romeo_run.log")
PUERTO = int(os.environ.get("ROMEO_PANEL_PUERTO", "8090"))

_MSG = re.compile(r"\]: (.*)$")
_NUM = r"([+-]?\d+\.\d+)"
_TRANSCRITO = re.compile(r"\[mic\] transcrito: '(.*)'$")
_ASISTENTE = re.compile(r"^Asistente(?: \[[^\]]*\])?: (.*)$")
_BASE = re.compile(r"\[afecto\] perfil (\w+): empatia ([\d.]+), base \(" + _NUM + r", " + _NUM + r", " + _NUM + r"\)")
_CAMBIO_PERFIL = re.compile(r"\[afecto\] perfil cambiado por boton: \w+ -> (\w+) \(empatia ([\d.]+)")
_VOZ = re.compile(r"\[afecto\] la voz suena a (\w+) \(confianza ([\d.]+)")
_TEXTO = re.compile(r"\[afecto\] el texto expresa (\w+) \(confianza ([\d.]+)")
_CARA = re.compile(r"\[afecto\] la camara vio (\w+) \(confianza ([\d.]+)")
_SIN_CARA = re.compile(r"\[afecto\] la camara no vio cara")
_FUSION = re.compile(r"\[afecto\] usuario \(fusion de ([^)]*)\): v=" + _NUM + r" a=" + _NUM + r" d=" + _NUM)
_ROMEO = re.compile(r"\[afecto\] v " + _NUM + r"->" + _NUM + r"\s+a " + _NUM + r"->" + _NUM + r"\s+d " + _NUM + r"->" + _NUM)
_AEB = re.compile(r"\[aeb\] v=" + _NUM + r" a=" + _NUM + r" d=" + _NUM + r" -> (\S+) \(cara (\w+)")


def _leer():
    """Recorre el log y arma un turno por cada frase transcrita."""
    estado = {"perfil": None, "empatia": None, "base": None, "romeo": None,
              "estado_romeo": None, "turnos": [], "log": LOG}
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            lineas = f.readlines()
    except OSError:
        estado["error"] = f"No encuentro {LOG}. ¿Está corriendo Romeo?"
        return estado
    turno = None
    for linea in lineas:
        m = _MSG.search(linea)
        if not m:
            continue
        msg = m.group(1).strip()
        if (b := _BASE.search(msg)):
            estado["perfil"], estado["empatia"] = b.group(1), float(b.group(2))
            estado["base"] = dict(zip("vad", map(float, b.groups()[2:])))
        elif (cp := _CAMBIO_PERFIL.search(msg)):
            estado["perfil"], estado["empatia"] = cp.group(1), float(cp.group(2))
        elif (t := _TRANSCRITO.search(msg)):
            turno = {"texto": t.group(1), "lecturas": [], "fusion": None,
                     "romeo": estado["romeo"], "respuesta": None, "sin_cara": False}
            estado["turnos"].append(turno)
        elif (a := _ASISTENTE.search(msg)):
            if turno is not None and turno["respuesta"] is None:
                turno["respuesta"] = a.group(1)
            estado["ultima_respuesta"] = a.group(1)
        elif (r := _ROMEO.search(msg)):
            v = list(map(float, r.groups()))
            estado["romeo"] = {"v": v[1], "a": v[3], "d": v[5]}
            if turno is not None:
                turno["romeo"] = estado["romeo"]
        elif (e := _AEB.search(msg)):
            estado["romeo"] = dict(zip("vad", map(float, e.groups()[:3])))
            estado["estado_romeo"], estado["cara"] = e.group(4), e.group(5)
            if turno is not None:
                turno["romeo"] = estado["romeo"]
        elif turno is None:
            continue
        elif (x := _VOZ.search(msg)):
            turno["lecturas"].append({"fuente": "Voz (SER)", "emocion": x.group(1), "confianza": float(x.group(2))})
        elif (x := _TEXTO.search(msg)):
            turno["lecturas"].append({"fuente": "Texto (TER)", "emocion": x.group(1), "confianza": float(x.group(2))})
        elif (x := _CARA.search(msg)):
            turno["lecturas"].append({"fuente": "Cara (FER)", "emocion": x.group(1), "confianza": float(x.group(2))})
        elif _SIN_CARA.search(msg):
            turno["sin_cara"] = True
        elif (fu := _FUSION.search(msg)):
            turno["fusion"] = dict(zip("vad", map(float, fu.groups()[1:])))
    # Un turno sin animo de Romeo todavia (la primera frase) toma la base.
    for t in estado["turnos"]:
        if t["romeo"] is None:
            t["romeo"] = estado["base"]
    return estado


app = Flask(__name__)


@app.route("/")
def pagina():
    return PAGINA


@app.route("/cara.jpg")
def cara_jpg():
    """La ultima imagen que vio la camara, con el recuadro y la emocion del
    FER. Si todavia no hay ninguna, 404 (la pagina muestra un aviso)."""
    try:
        with open(CARA_JPG, "rb") as f:
            datos = f.read()
        return Response(datos, mimetype="image/jpeg",
                        headers={"Cache-Control": "no-store"})
    except OSError:
        return "sin imagen aun", 404


import glob as _glob
CUADROS_DIR = os.path.expanduser(os.environ.get("ROMEO_CUADROS_DIR", "~/romeo/cuadros_turno"))

@app.route("/cuadros")
def cuadros():
    """Lista cuantos cuadros de cara capturo el FER en el ultimo turno."""
    try:
        fs = sorted(_glob.glob(os.path.join(CUADROS_DIR, "cara_*.jpg")),
                    key=lambda x: int("".join(c for c in os.path.basename(x) if c.isdigit()) or 0))
        ts = max((os.path.getmtime(f) for f in fs), default=0)
        return jsonify(n=len(fs), ts=round(ts, 2))
    except Exception:
        return jsonify(n=0, ts=0)

@app.route("/cuadro/<int:i>.jpg")
def cuadro(i):
    """Sirve el cuadro i del turno (cara_i.jpg)."""
    try:
        with open(os.path.join(CUADROS_DIR, f"cara_{i}.jpg"), "rb") as f:
            return Response(f.read(), mimetype="image/jpeg", headers={"Cache-Control": "no-store"})
    except OSError:
        return "no hay", 404

@app.route("/estado")
def estado():
    return jsonify(_leer())


# Traza del calculo afectivo que escribe el orquestador, una linea JSON por
# turno (romeo_brain/traza_afectiva.py). El default coincide con donde la
# escribe lanzar_romeo.sh (ROMEO_TRAZA_AFECTO=~/romeo/romeo_afecto.jsonl):
# si el panel arranca sin esa variable en el entorno, cae a la misma ruta
# en vez de buscar en ~/ y no encontrarla.
TRAZA = os.path.expanduser(
    os.environ.get("ROMEO_TRAZA_AFECTO", "~/romeo/romeo_afecto.jsonl"))


@app.route("/traza")
def traza():
    turnos = []
    try:
        with open(TRAZA, encoding="utf-8") as f:
            for linea in f.readlines()[-30:]:
                try:
                    turnos.append(json.loads(linea))
                except ValueError:
                    pass
    except OSError:
        return jsonify(turnos=[], error=f"No encuentro {TRAZA}. ¿Está corriendo Romeo con la traza?")
    return jsonify(turnos=turnos)


@app.route("/calculo")
def calculo():
    return CALCULO


# Botones del carrito (pagina /carrito): se pasan tal cual a la pagina de
# control que sirve moving_control_node (romeo_drivers/_control_web.py),
# asi no se duplica la logica del carrito.
CARRITO_WEB = os.environ.get("ROMEO_CARRITO_WEB", "http://127.0.0.1:8080")
MOVIMIENTOS = {"F", "B", "SL", "SR", "RL", "RR", "FL", "FR", "BL", "BR", "S"}


@app.route("/carrito")
def carrito():
    return PAGINA_CARRITO


@app.route("/cmd/<comando>", methods=["POST"])
def cmd(comando):
    if comando not in MOVIMIENTOS:
        return jsonify(ok=False, error="comando desconocido"), 400
    try:
        req = urllib.request.Request(f"{CARRITO_WEB}/cmd/{comando}", method="POST")
        with urllib.request.urlopen(req, timeout=1.5) as r:
            return r.read(), r.status, {"Content-Type": "application/json"}
    except Exception as e:  # noqa: BLE001 - nodo del carrito apagado
        return jsonify(ok=False, error=f"el carrito no responde ({e})"), 503



@app.route("/trivia", methods=["POST"])
def trivia():
    """Boton: entra directo a la trivia publicando un comando de control
    en /romeo/user_input. El orquestador lo reconoce (__BOTON_TRIVIA__),
    arranca la trivia y NO toca el animo de Romeo."""
    msg = ("{text: \"__BOTON_TRIVIA__\", source: \"stdin\", "
           "t_inicio: 0.0, t_fin: 0.0, ser_etiquetas: [], ser_probabilidades: [], "
           "ter_etiquetas: [], ter_probabilidades: []}")
    cmd = ["bash", "-lc",
           "source /opt/ros/lyrical/setup.bash && "
           "source ~/ARFORD/ros2_ws/install/setup.bash && "
           "ros2 topic pub --once /romeo/user_input romeo_interfaces/msg/UserInput '" + msg + "'"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if r.returncode == 0:
            return jsonify(ok=True)
        return jsonify(ok=False, error=(r.stderr or r.stdout)[:200]), 500
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=str(e)[:200]), 500


def _pub_user_input(texto):
    """Publica `texto` en /romeo/user_input (mismo patron que /trivia)."""
    t = texto.replace('"', '\\"')
    msg = ('{text: "' + t + '", source: "stdin", '
           't_inicio: 0.0, t_fin: 0.0, ser_etiquetas: [], ser_probabilidades: [], '
           'ter_etiquetas: [], ter_probabilidades: []}')
    cmd = ["bash", "-lc",
           "source /opt/ros/lyrical/setup.bash && "
           "source ~/ARFORD/ros2_ws/install/setup.bash && "
           "ros2 topic pub --once /romeo/user_input romeo_interfaces/msg/UserInput '" + msg + "'"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if r.returncode == 0:
        return jsonify(ok=True)
    return jsonify(ok=False, error=(r.stderr or r.stdout)[:200]), 500


@app.route("/perfil", methods=["POST"])
def perfil():
    """Boton: alterna el perfil afectivo OPTIMISTIC <-> EMPATHETIC en caliente.
    El orquestador lo reconoce (__BOTON_PERFIL__) y conserva el animo actual."""
    try:
        return _pub_user_input("__BOTON_PERFIL__")
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=str(e)[:200]), 500


@app.route("/decir", methods=["POST"])
def decir():
    """Cuadro de texto: Romeo DICE el texto recibido, sin tocar su afecto.
    El texto llega como form-data 'texto'. Se antepone __DECIR__ para que el
    orquestador lo reconozca como altavoz manual."""
    from flask import request as _req
    texto = (_req.form.get("texto") or _req.args.get("texto") or "").strip()
    if not texto:
        return jsonify(ok=False, error="texto vacio"), 400
    # saltos de linea y comillas fuera: van en UNA linea del topico
    texto = " ".join(texto.split())
    try:
        return _pub_user_input("__DECIR__" + texto)
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=str(e)[:200]), 500


@app.route("/transformar", methods=["POST"])
def transformar():
    """Boton: muestra las caras de transformacion (bostezo -> pingpong ->
    transformacion). Manda el texto 'transforma', que el orquestador ya
    reconoce igual que por voz."""
    try:
        return _pub_user_input("__BOTON_CARAS__")
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=str(e)[:200]), 500


PAGINA = r"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Romeo en vivo</title>
<link rel="stylesheet" media="print" onload="this.media='all'" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=Manrope:wght@400;600;700;800&display=swap">
<style>/*TEMA*/
.barra-decir{display:flex;gap:.5rem;margin:.6rem 0;align-items:center}.txt-decir{flex:1;min-width:0;padding:.55rem .8rem;border:1px solid var(--linea,#ccc);border-radius:.5rem;font-size:1rem;font-family:inherit;background:var(--fondo,#fff);color:inherit}
.perfil-badge{display:inline-block;padding:.25rem .7rem;border-radius:999px;background:var(--romeo,#e8501c);color:#fff;font-weight:700;font-size:.85rem;margin-left:.6rem;vertical-align:middle}</style></head><body>
<header class="top"><div class="top-in"><p class="marca"><span class="rombo" style="background:var(--romeo)"></span>ROMEO</p><nav class="nav"><a href="./" class="aqui">En vivo</a><a href="calculo">Cálculo VAD</a><a href="carrito">Carrito</a></nav><span class="vivo"><i></i><span id="estado">Leyendo el log…</span></span></div></header>
<main>
  <div class="barra-trivia"><button id="btn-trivia" class="btn-trivia" onclick="irTrivia()">Entrar a la trivia</button><button id="btn-perfil" class="btn-trivia" onclick="cambiarPerfil()">Cambiar perfil</button><button id="btn-transf" class="btn-trivia" onclick="transformar()">Transformación</button><span id="perfil-badge" class="perfil-badge">perfil: —</span><span id="trivia-msg" class="trivia-msg"></span></div><div class="barra-decir"><input id="txt-decir" class="txt-decir" type="text" placeholder="Escribe lo que Romeo debe decir..." maxlength="300" onkeydown="if(event.key==='Enter')decir()"><button id="btn-decir" class="btn-trivia" onclick="decir()">Decir</button></div>
  <section class="tarjeta"><h2>Cuadros capturados del último turno</h2><div class="cuadros-grid" id="cuadros"><span class="cara-vacio">Aún no hay cuadros. Háblale a Romeo.</span></div></section>
  <div class="dos">
    <section class="tarjeta"><h2>Lo que entendió</h2><p class="frase vacio" id="texto">—</p><div class="medidores" id="lecturas"></div></section>
    <section class="tarjeta"><h2>Lo que respondió Romeo</h2><p class="frase vacio" id="respuesta">—</p><p class="nota" id="animo"></p></section>
  </div>

  <div class="dos">
      <section class="modulo romeo">
        <header>Ánimo de Romeo</header>
        <div class="modulo-in">
          <p class="emo" id="emo-romeo">—</p>
          <div class="vad" id="vad-romeo"></div>
          <div class="cubo" id="cubo-romeo"><canvas></canvas></div>
        </div>
      </section>
      <section class="modulo usuario">
        <header>Tu emoción · S<sub>u</sub></header>
        <div class="modulo-in">
          <p class="emo" id="emo-usuario">—</p>
          <div class="vad" id="vad-usuario"></div>
          <div class="cubo" id="cubo-usuario"><canvas></canvas></div>
        </div>
      </section>
  </div>

  <section class="tarjeta">
    <div class="leyenda"><span><i class="rombo" style="background:var(--feliz)"></i>Feliz</span><span><i class="rombo" style="background:var(--triste)"></i>Triste</span><span><i class="rombo" style="background:var(--enojo)"></i>Enojado</span><span><i class="rombo" style="background:var(--normal)"></i>Normal</span><span><i class="rombo" style="background:var(--punto-romeo)"></i>Romeo</span><span><i class="rombo" style="background:var(--punto-usuario)"></i>Tú</span></div>
  </section>

  <section class="tarjeta">
    <h2>Todas las frases</h2>
    <div class="tabla"><table>
      <thead><tr><th>#</th><th>Dijiste</th><th>Lecturas</th><th class="n">Tú (v, a, d)</th><th class="n">Romeo (v, a, d)</th></tr></thead>
      <tbody id="tabla"><tr><td colspan="5" class="vacio">Háblale a Romeo.</td></tr></tbody>
    </table></div>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
const f2 = (x) => (x >= 0 ? "+" : "−") + Math.abs(x).toFixed(2);
const vad = (p) => p ? `${f2(p.v)}, ${f2(p.a)}, ${f2(p.d)}` : "—";
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const EMO = { felicidad: "felicidad", tristeza: "tristeza", enojo: "enojo", miedo: "miedo", sorpresa: "sorpresa", asco: "asco", neutral: "neutral" };
let datos = { turnos: [], base: null }, firma = "";
const giro = { yaw: -0.6, pitch: 0.35 };

// Emocion de un punto, con la regla del AEB (aeb.mapear): direccion por
// coseno respecto al centro, zona neutra = 20 % del camino al anclaje y
// nivel 1-4 en tramos iguales. Para Romeo el centro es su animo base (da lo
// mismo que su log); para el usuario, el origen.
const ANCLAS = { felicidad: [0.76, 0.48, 0.35], tristeza: [-0.63, -0.27, -0.33], enojo: [-0.51, 0.59, 0.25] };
const NOMBRE = { felicidad: "Feliz", tristeza: "Triste", enojo: "Enojado", neutral: "Normal" };
const COLOR_EMO = { felicidad: "--feliz", tristeza: "--triste", enojo: "--enojo", neutral: "--normal" };
const INTENS = { 1: "un poco ", 2: "", 3: "muy ", 4: "muy " };
function emocionDe(p, centro) {
  if (!p) return { clave: "neutral", nivel: 0 };
  const dv = [p.v - centro[0], p.a - centro[1], p.d - centro[2]], mag = Math.hypot(...dv);
  if (mag < 1e-6) return { clave: "neutral", nivel: 0 };
  let mejor = null, cos = -2;
  for (const [k, a] of Object.entries(ANCLAS)) {
    const c = (dv[0] * a[0] + dv[1] * a[1] + dv[2] * a[2]) / (mag * Math.hypot(...a));
    if (c > cos) { cos = c; mejor = k; }
  }
  const a = ANCLAS[mejor], dist = Math.hypot(a[0] - centro[0], a[1] - centro[1], a[2] - centro[2]), radio = 0.2 * dist;
  if (mag < radio) return { clave: "neutral", nivel: 0 };
  return { clave: mejor, nivel: Math.max(1, Math.min(4, 1 + Math.floor(4 * (mag - radio) / (dist - radio)))) };
}
const textoEmo = (e) => e.clave === "neutral" ? "Normal" : (INTENS[e.nivel] + NOMBRE[e.clave].toLowerCase()).replace(/^./, (c) => c.toUpperCase());
const centroDe = (quien) => [0, 0, 0];  // Romeo y usuario se miden desde el ORIGEN (ANIMO_DESDE_ORIGEN=1, como el robot real)

function cubo(cont, quien) {
  const cv = cont.querySelector("canvas"), w = cont.clientWidth, h = Math.min(w, 420), dpr = window.devicePixelRatio || 1;
  cv.width = w * dpr; cv.height = h * dpr; cv.style.height = h + "px";
  const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
  const css = getComputedStyle(document.documentElement), col = (n) => css.getPropertyValue(n).trim();
  const R = Math.min(w, h) * 0.26, cx = w / 2, cy = h / 2 + 10;
  const c1 = Math.cos(giro.yaw), s1 = Math.sin(giro.yaw), c2 = Math.cos(giro.pitch), s2 = Math.sin(giro.pitch);
  const P = (v, a, d) => { const x1 = v * c1 + d * s1, z1 = -v * s1 + d * c1, y2 = a * c2 - z1 * s2, z2 = a * s2 + z1 * c2, k = 4 / (4 + z2); return [cx + x1 * R * k, cy - y2 * R * k, z2]; };
  // Todos los puntos del cubo son rombos.
  const rombo = (x, y, r) => { ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath(); };
  const L = (p, q, c, wd = 1) => { const A = P(...p), B = P(...q); ctx.beginPath(); ctx.strokeStyle = c; ctx.lineWidth = wd; ctx.moveTo(A[0], A[1]); ctx.lineTo(B[0], B[1]); ctx.stroke(); };
  for (const a of [-1, 1]) for (const b of [-1, 1]) { L([-1, a, b], [1, a, b], col("--eje")); L([a, -1, b], [a, 1, b], col("--eje")); L([a, b, -1], [a, b, 1], col("--eje")); }
  L([-1, 0, 0], [1, 0, 0], col("--tenue"), 1.5); L([0, -1, 0], [0, 1, 0], col("--tenue"), 1.5); L([0, 0, -1], [0, 0, 1], col("--tenue"), 1.5);
  ctx.font = "12px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  for (const [p, t, c] of [[[1.32, 0, 0], "Valencia +", "--val"], [[0, 1.2, 0], "Arousal +", "--aro"], [[0, 0, 1.34], "Dominancia +", "--dom"], [[-1.2, 0, 0], "−", "--tenue"], [[0, -1.18, 0], "−", "--tenue"], [[0, 0, -1.2], "−", "--tenue"]]) { const [x, y] = P(...p); ctx.fillStyle = col(c); ctx.fillText(t, x, y); }
  // Punto actual: relleno con el color de su emocion. Anterior: circulo negro vacio.
  const cNegro = col("--normal"), color = cNegro;
  // Solo la frase anterior y la actual, no todo el registro.
  const turnos = datos.turnos.slice(-2);
  const pts = turnos.map((t) => quien === "romeo" ? (t.romeo || datos.base) : (t.fusion || { v: 0, a: 0, d: 0 }));
  const n = pts.length;
  ctx.globalAlpha = 0.3; pts.forEach((p, i) => { if (!p) return; const [x, y] = P(p.v, -1, p.d); ctx.beginPath(); ctx.fillStyle = col("--tenue"); rombo(x, y, 3); ctx.fill(); }); ctx.globalAlpha = 1;
  if (n === 2 && pts[0] && pts[1]) {
    const A = P(pts[0].v, pts[0].a, pts[0].d), B = P(pts[1].v, pts[1].a, pts[1].d);
    ctx.beginPath(); ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.setLineDash([5, 4]); ctx.moveTo(A[0], A[1]); ctx.lineTo(B[0], B[1]); ctx.stroke(); ctx.setLineDash([]);
    const ang = Math.atan2(B[1] - A[1], B[0] - A[0]), lejos = Math.hypot(B[0] - A[0], B[1] - A[1]);
    if (lejos > 16) {   // punta de flecha justo antes del punto actual
      const px = B[0] - 9 * Math.cos(ang), py = B[1] - 9 * Math.sin(ang);
      ctx.beginPath(); ctx.fillStyle = color; ctx.moveTo(px, py);
      ctx.lineTo(px - 9 * Math.cos(ang - 0.45), py - 9 * Math.sin(ang - 0.45));
      ctx.lineTo(px - 9 * Math.cos(ang + 0.45), py - 9 * Math.sin(ang + 0.45)); ctx.fill();
    }
  }
  // Referencias: donde estan Feliz, Triste y Enojado, y el centro "Normal".
  const centro = centroDe(quien);
  ctx.font = "11px system-ui, sans-serif";
  for (const [k, a] of Object.entries(ANCLAS)) {
    const [x, y] = P(...a);
    const ce = col(COLOR_EMO[k]);
    ctx.beginPath(); ctx.fillStyle = ce; ctx.moveTo(x, y - 7); ctx.lineTo(x + 7, y); ctx.lineTo(x, y + 7); ctx.lineTo(x - 7, y); ctx.fill();
  }
  if (true) {  // Normal (origen) en ambos cubos
    const [x, y] = P(0, 0, 0), cn = col("--normal");
    ctx.beginPath(); ctx.fillStyle = cn; ctx.moveTo(x, y - 7); ctx.lineTo(x + 7, y); ctx.lineTo(x, y + 7); ctx.lineTo(x - 7, y); ctx.fill();
  }
  const marcas = pts.map((p, i) => { if (!p) return null; const [x, y, z] = P(p.v, p.a, p.d); return { x, y, z, ultimo: i === n - 1, clave: emocionDe(p, centro).clave }; }).filter(Boolean);
  marcas.sort((a, b) => b.z - a.z);
  for (const m of marcas) {
    ctx.beginPath();
    if (m.base) {   // Normal de Romeo = su animo base: rombo negro, como las demas emociones
      ctx.fillStyle = col("--normal"); ctx.moveTo(m.x, m.y - 7); ctx.lineTo(m.x + 7, m.y); ctx.lineTo(m.x, m.y + 7); ctx.lineTo(m.x - 7, m.y); ctx.fill();
      continue;
    }
    if (m.ultimo) {
      // Romeo naranja, la persona morada; del tamaño de los rombos.
      const ce = col(quien === "romeo" ? "--punto-romeo" : "--punto-usuario");
      rombo(m.x, m.y, 7); ctx.fillStyle = ce; ctx.fill();
      ctx.fillStyle = ce;
    } else {
      rombo(m.x, m.y, 7); ctx.fillStyle = col("--tarjeta"); ctx.fill();
      ctx.strokeStyle = cNegro; ctx.lineWidth = 2.5; ctx.stroke();
      ctx.fillStyle = cNegro;
    }
  }
  if (!n) { ctx.fillStyle = col("--suave"); ctx.font = "italic 13px system-ui, sans-serif"; ctx.fillText("Háblale a Romeo para ver el recorrido.", cx, h - 14); }
}
const cubos = () => { cubo($("cubo-romeo"), "romeo"); cubo($("cubo-usuario"), "usuario"); };

for (const id of ["cubo-romeo", "cubo-usuario"]) {
  const cv = $(id).querySelector("canvas"); let prev = null;
  cv.addEventListener("pointerdown", (e) => { prev = [e.clientX, e.clientY]; cv.setPointerCapture(e.pointerId); });
  cv.addEventListener("pointermove", (e) => { if (!prev) return; giro.yaw += (e.clientX - prev[0]) * 0.01; giro.pitch = Math.max(-1.4, Math.min(1.4, giro.pitch + (e.clientY - prev[1]) * 0.01)); prev = [e.clientX, e.clientY]; cubos(); });
  cv.addEventListener("pointerup", () => prev = null); cv.addEventListener("pointercancel", () => prev = null);
}
window.addEventListener("resize", cubos);

const lect = (t) => t.lecturas.map((l) => `${l.fuente.split(" ")[0]}: ${EMO[l.emocion] || l.emocion} ${Math.round(l.confianza * 100)}%`).concat(t.sin_cara ? ["Cara: no vio"] : []);

function mostrar(d) {
  datos = d;
  $("estado").textContent = d.error || `En vivo · perfil ${d.perfil || "—"} (empatía ${d.empatia ?? "—"}) · ${d.turnos.length} frases`;
  { const pb=document.getElementById("perfil-badge"); if(pb){ const pf=d.perfil||"—"; pb.textContent = pf==="OPTIMISTIC" ? "Perfil: OPTIMISTA" : pf==="EMPATHETIC" ? "Perfil: EMPÁTICO" : "perfil: —"; } }
  const ult = d.turnos[d.turnos.length - 1];
  if (ult) {
    $("texto").className = "frase"; $("texto").textContent = ult.texto;
    $("lecturas").innerHTML = ult.lecturas.map((l) => `<div class="medidor"><b>${esc(l.fuente.split(" ")[0])}</b><div class="pista"><i style="width:${Math.round(l.confianza * 100)}%"></i></div><span>${esc(EMO[l.emocion] || l.emocion)}</span><span class="n">${Math.round(l.confianza * 100)}%</span></div>`).join("")
      + (ult.sin_cara ? '<div class="medidor"><b>Cara</b><div class="pista"></div><span class="vacio">no vio cara</span><span class="n">—</span></div>' : "");
  }
  if (d.ultima_respuesta) { $("respuesta").className = "frase"; $("respuesta").textContent = d.ultima_respuesta; }
  for (const quien of ["romeo", "usuario"]) {
    const t = d.turnos[d.turnos.length - 1];
    const p = !t ? (quien === "romeo" ? d.base : null) : (quien === "romeo" ? (t.romeo || d.base) : t.fusion);
    const e = emocionDe(p, centroDe(quien));
    const el = $("emo-" + quien);
    el.textContent = (quien === "romeo" ? "Romeo está: " : "Tú estás: ") + textoEmo(e);
    el.style.color = `var(${COLOR_EMO[e.clave]})`;
    $("vad-" + quien).innerHTML = [["Valencia", "v"], ["Arousal", "a"], ["Dominancia", "d"]].map(([n, k]) => `<div><small>${n}</small><strong>${p ? f2(p[k]) : "0.00"}</strong></div>`).join("");
    const prev = d.turnos[d.turnos.length - 2];
    if (prev) {
      const pp = quien === "romeo" ? (prev.romeo || d.base) : prev.fusion;
      const s = document.createElement("span");
      s.style.cssText = "display:block;font-size:.8rem;font-weight:400;color:var(--suave)";
      s.textContent = "antes: " + textoEmo(emocionDe(pp, centroDe(quien)));
      el.appendChild(s);
    }
  }
  if (d.romeo) $("animo").textContent = `Ánimo de Romeo: ${vad(d.romeo)}${d.estado_romeo ? " · " + d.estado_romeo.replace("_L", " nivel ") : ""}`;
  $("tabla").innerHTML = d.turnos.length ? d.turnos.map((t, i) => `<tr><td>${i + 1}</td><td>${esc(t.texto)}</td><td>${esc(lect(t).join(" · ") || "—")}</td><td class="n">${t.fusion ? vad(t.fusion) : "neutral"}</td><td class="n">${vad(t.romeo)}</td></tr>`).reverse().join("")
    : '<tr><td colspan="5" class="vacio">Háblale a Romeo.</td></tr>';
  cubos();
}

async function actualizar() {
  try {
    const d = await (await fetch("estado")).json();
    const nueva = JSON.stringify([d.turnos.length, d.ultima_respuesta, d.romeo]);
    if (nueva !== firma) { firma = nueva; mostrar(d); }
  } catch (e) { $("estado").textContent = "Sin conexión con la Pi, reintentando…"; }
}
actualizar(); setInterval(actualizar, 2000);

// Refresca la imagen de la camara cada 1.5 s (cache-bust con el timestamp).
async function irTrivia() {
  const b = $("btn-trivia"), m = $("trivia-msg");
  b.disabled = true; m.textContent = "Iniciando…";
  try {
    const r = await fetch("trivia", { method: "POST" });
    const d = await r.json();
    m.textContent = d.ok ? "¡Trivia iniciada!" : ("Error: " + (d.error||""));
  } catch (e) { m.textContent = "Sin conexión"; }
  setTimeout(() => { b.disabled = false; m.textContent = ""; }, 4000);
}

async function cambiarPerfil(){
  const b=document.getElementById('btn-perfil'), msg=document.getElementById('trivia-msg');
  b.disabled=true; msg.textContent='Cambiando perfil...';
  try{
    const r=await fetch('perfil',{method:'POST'}); const d=await r.json();
    msg.textContent = d.ok ? 'Perfil cambiado.' : ('Error: '+(d.error||''));
  }catch(e){ msg.textContent='Error: '+e; }
  setTimeout(()=>{b.disabled=false; msg.textContent='';}, 2500);
}

async function transformar(){
  const b=document.getElementById('btn-transf'), msg=document.getElementById('trivia-msg');
  b.disabled=true; msg.textContent='Transformación...';
  try{
    const r=await fetch('transformar',{method:'POST'}); const d=await r.json();
    msg.textContent = d.ok ? 'Mostrando transformación.' : ('Error: '+(d.error||''));
  }catch(e){ msg.textContent='Error: '+e; }
  setTimeout(()=>{b.disabled=false; msg.textContent='';}, 3000);
}

async function decir(){
  const inp=document.getElementById('txt-decir'), b=document.getElementById('btn-decir'), msg=document.getElementById('trivia-msg');
  const texto=(inp.value||'').trim();
  if(!texto){ msg.textContent='Escribe algo primero.'; setTimeout(()=>msg.textContent='',2000); return; }
  b.disabled=true; msg.textContent='Diciendo...';
  try{
    const fd=new FormData(); fd.append('texto', texto);
    const r=await fetch('decir',{method:'POST',body:fd}); const d=await r.json();
    msg.textContent = d.ok ? 'Dicho.' : ('Error: '+(d.error||''));
    if(d.ok) inp.value='';
  }catch(e){ msg.textContent='Error: '+e; }
  setTimeout(()=>{b.disabled=false; msg.textContent='';}, 2500);
}
// Galeria: muestra los N cuadros de cara del ultimo turno, cada 1.5s.
let _tsCuadros = -1;
async function cargarCuadros() {
  try {
    const d = await (await fetch("cuadros?t=" + Date.now())).json();
    if (d.ts === _tsCuadros) return;   // mismo turno: no recargar (evita parpadeo)
    _tsCuadros = d.ts;
    const cont = $("cuadros");
    if (!d.n) { cont.innerHTML = '<span class="cara-vacio">Aún no hay cuadros. Háblale a Romeo.</span>'; return; }
    let html = "";
    for (let i = 0; i < d.n; i++) html += `<img class="cuadro" src="cuadro/${i}.jpg?v=${d.ts}" alt="cuadro ${i}">`;
    cont.innerHTML = html;
  } catch (e) {}
}
cargarCuadros(); setInterval(cargarCuadros, 2000);
</script></body></html>"""


PAGINA_CARRITO = r"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Carrito de Romeo</title>
<link rel="stylesheet" media="print" onload="this.media='all'" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=Manrope:wght@400;600;700;800&display=swap">
<style>/*TEMA*/</style></head><body>
<header class="top"><div class="top-in"><p class="marca"><span class="rombo" style="background:var(--romeo)"></span>ROMEO</p><nav class="nav"><a href="./">En vivo</a><a href="calculo">Cálculo VAD</a><a href="carrito" class="aqui">Carrito</a></nav></div></header>
<main>
  <div>
  <h1>Carrito</h1>
  <p class="sub">Mueve el carrito de Romeo. Funciona con Romeo encendido: lo sirve su nodo del carrito.</p>
  </div>

  <div class="tarjeta">
    <h2>Controles</h2>
    <div class="carrito">
      <div>
        <div class="pad">
          <button data-c="FL" aria-label="Diagonal adelante izquierda">↖</button>
          <button data-c="F" aria-label="Adelante">↑</button>
          <button data-c="FR" aria-label="Diagonal adelante derecha">↗</button>
          <button data-c="SL" aria-label="Lateral izquierda">←</button>
          <button class="stop" data-stop aria-label="Parar">STOP</button>
          <button data-c="SR" aria-label="Lateral derecha">→</button>
          <button data-c="BL" aria-label="Diagonal atrás izquierda">↙</button>
          <button data-c="B" aria-label="Atrás">↓</button>
          <button data-c="BR" aria-label="Diagonal atrás derecha">↘</button>
        </div>
        <div class="giro">
          <button data-c="RL" aria-label="Girar a la izquierda">⟲ Girar</button>
          <button data-c="RR" aria-label="Girar a la derecha">Girar ⟳</button>
        </div>
      </div>
      <div class="ayuda-carrito">
        <p class="frase" id="carrito-estado" style="font-size:1rem">Mantén apretado un botón para mover el carrito; al soltarlo se para.</p>
        <p class="nota">En la PC también sirven las flechas del teclado y Q / E para girar. Si se corta el WiFi, el carrito se para solo en medio segundo.</p>
      </div>
    </div>
  </div>

</main>
<script>
const $ = (id) => document.getElementById(id);
// ── Carrito: mientras el boton esta apretado manda el comando cada 150 ms
// (el firmware se para solo si deja de recibir); al soltar manda "S".
let reloj = null, botonActivo = null;
async function mandar(c) {
  try {
    const r = await fetch("cmd/" + c, { method: "POST" });
    if (!r.ok) { const d = await r.json().catch(() => ({})); $("carrito-estado").textContent = d.error || "El carrito no responde."; }
    else if (c !== "S") $("carrito-estado").textContent = "Moviendo: " + (botonActivo ? botonActivo.getAttribute("aria-label") : c);
    else $("carrito-estado").textContent = "Parado.";
  } catch (e) { $("carrito-estado").textContent = "Sin conexión con la Pi."; }
}
function empezar(c, b) { parar(false); botonActivo = b; if (b) b.classList.add("activo"); mandar(c); reloj = setInterval(() => mandar(c), 150); }
function parar(enviar = true) {
  if (reloj) { clearInterval(reloj); reloj = null; }
  if (botonActivo) { botonActivo.classList.remove("activo"); botonActivo = null; }
  if (enviar) mandar("S");
}
document.querySelectorAll("button[data-c]").forEach((b) => {
  b.addEventListener("pointerdown", (e) => { e.preventDefault(); b.setPointerCapture(e.pointerId); empezar(b.dataset.c, b); });
  ["pointerup", "pointercancel", "lostpointercapture"].forEach((ev) => b.addEventListener(ev, () => { if (botonActivo === b) parar(); }));
});
document.querySelector("[data-stop]").addEventListener("pointerdown", (e) => { e.preventDefault(); parar(); });
const teclas = { w: "F", arrowup: "F", s: "B", arrowdown: "B", a: "SL", arrowleft: "SL", d: "SR", arrowright: "SR", q: "RL", e: "RR" };
document.addEventListener("keydown", (e) => { const c = teclas[e.key.toLowerCase()]; if (c && !e.repeat) { e.preventDefault(); empezar(c, document.querySelector(`[data-c="${c}"]`)); } });
document.addEventListener("keyup", (e) => { if (teclas[e.key.toLowerCase()]) parar(); });
window.addEventListener("blur", () => { if (reloj) parar(); });
document.addEventListener("visibilitychange", () => { if (document.hidden && reloj) parar(); });
</script></body></html>"""


CALCULO = r"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cálculo afectivo de Romeo</title>
<link rel="stylesheet" media="print" onload="this.media='all'" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=Manrope:wght@400;600;700;800&display=swap">
<style>/*TEMA*/</style></head><body>
<header class="top"><div class="top-in"><p class="marca"><span class="rombo" style="background:var(--romeo)"></span>ROMEO</p><nav class="nav"><a href="./">En vivo</a><a href="calculo" class="aqui">Cálculo VAD</a><a href="carrito">Carrito</a></nav></div></header>
<main>
  <div>
  <h1>Cálculo de valencia y arousal</h1>
  <p class="sub">Cada paso con los números reales del turno, tal como los calcula el robot (PULSE → ROSE → AEB, metodología de Rocha).</p>
  </div>
  <div class="barra-sup">
    <select id="turno" aria-label="Frase"></select>
    <label><input type="checkbox" id="seguir" checked> Seguir la última frase</label>
    <span class="que" id="info" style="margin:0"></span>
  </div>
  <div id="pasos" style="display:grid;gap:18px"><p class="vacio">Esperando la primera frase. Háblale a Romeo.</p></div>
</main>
<script>
const $ = (id) => document.getElementById(id);
const n2 = (x) => (x >= 0 ? "+" : "−") + Math.abs(x).toFixed(2);
const n3 = (x) => (x >= 0 ? "" : "−") + Math.abs(x).toFixed(3);
const v3 = (v) => v ? `(${n2(v[0])}, ${n2(v[1])}, ${n2(v[2])})` : "—";
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const FUENTE = { SER: ["Voz (SER)", "--ser"], TER: ["Texto (TER)", "--ter"], FER: ["Cara (FER)", "--fer"] };
let turnos = [], firma = "";

function modalidad(l) {
  const [nombre, color] = FUENTE[l.fuente] || [l.fuente, "--suave"];
  const extra = l.cuadros ? ` · ${l.cuadros} cuadros` : l.ventana ? ` · mediana de las últimas ${l.ventana} frases` : "";
  const filas = l.filas.map((f) => `<tr><td>${esc(f.emocion)}</td>
      <td><div class="barrita"><i style="width:${(f.p * 100).toFixed(0)}%;background:var(${color})"></i></div></td>
      <td class="n">${f.p.toFixed(3)}</td><td class="n">${v3(f.ancla)}</td><td class="n">${v3(f.aporte)}</td></tr>`).join("");
  const terminos = l.filas.filter((f) => f.p > 0).map((f) => `${f.p.toFixed(3)}·ln ${f.p.toFixed(3)}`).join(" + ");
  return `<div class="modalidad">
    <h3><span class="punto" style="background:var(${color})"></span>${nombre}<span class="que" style="margin:0;font-weight:400">${extra}</span></h3>
    <div class="tabla"><table>
      <thead><tr><th>Emoción</th><th></th><th class="n">p</th><th class="n">Ancla (v, a, d)</th><th class="n">p × ancla</th></tr></thead>
      <tbody>${filas}<tr class="total"><td colspan="4">S<sub>${l.fuente}</sub> = Σ p × ancla</td><td class="n">${v3(l.vad)}</td></tr></tbody>
    </table></div>
    <div class="formula">H = −(${terminos}) / ln ${l.k} = ${l.entropia.toFixed(3)}
c = 1 − H = ${l.confianza.toFixed(3)}</div>
    <p class="resultado">Dominante: ${esc(l.dominante)} · confianza ${l.confianza.toFixed(2)}</p>
  </div>`;
}

// La camara se consulto pero no vio ninguna cara: la tarjeta queda igual,
// diciendo por que no hay lectura, en vez de desaparecer.
function sinCara(t) {
  if (t.fer_sin_cara == null || t.lecturas.some((l) => l.fuente === "FER")) return "";
  return `<div class="modalidad"><h3><span class="punto" style="background:var(--fer)"></span>Cara (FER)</h3>
    <p class="vacio" style="margin:0">Sin lectura: la cámara no vio ninguna cara en los ${t.fer_sin_cara} s que duró la frase (0 cuadros), así que la cara no entra en la fusión.</p>
    <p class="que" style="margin:8px 0 0">Si pasa en todas las frases, revisa que la cámara mande imagen: mira a la cámara al hablar y comprueba su cable.</p></div>`;
}

// Los estados posibles de Romeo, con los rangos reales de |Δ| para su animo
// base. Misma cuenta que aeb.nivel(): radio neutro y cuatro tramos iguales.
// Cara, movimiento y tonos resumen aeb.py (_MOVIMIENTOS, _TONOS, _TONOS_TRIVIA).
const ESTADOS = [
  { clave: "felicidad", nombre: "Feliz", color: "--feliz", ancla: [0.76, 0.48, 0.35], cara: "Feliz",
    mov: ["Avanza y vuelve", "Avanza y vuelve", "Avanza y vuelve", "Avanza y vuelve"],
    chat: ["Se alegra contigo y celebra lo que cuentas", "Comparte tu alegría con entusiasmo y te pide que cuentes más"],
    trivia: ["Te felicita con alegría; si fallas, buen humor", "Te premia con mucho entusiasmo; si fallas, te motiva"] },
  { clave: "tristeza", nombre: "Triste", color: "--triste", ancla: [-0.63, -0.27, -0.33], cara: "Normal (no pone cara triste)",
    mov: ["—", "—", "—", "—"],
    chat: ["Entiende cómo te sientes y te da ánimo", "Te acompaña y te ayuda a sentirte un poco mejor"],
    trivia: ["Si fallas, «la próxima lo logras»; si aciertas, destaca el logro", "Igual, más suave y breve"] },
  { clave: "enojo", nombre: "Enojado", color: "--enojo", ancla: [-0.51, 0.59, 0.25], cara: "Enojado",
    mov: ["Retrocede y vuelve", "Retrocede y vuelve", "Retrocede y vuelve", "Retrocede y vuelve"],
    chat: ["Se pone de tu lado, sin regañarte", "Te da la razón en lo que sientes y te escucha, sin pedirte calma"],
    trivia: ["Con calma: «la próxima te sale»", "Muy calmado y con pocas palabras"] },
];

function tablaEstados(a) {
  const b = a.base, f = a.fraccion_neutral;
  const datos = ESTADOS.map((e) => { const d = Math.hypot(e.ancla[0] - b[0], e.ancla[1] - b[1], e.ancla[2] - b[2]); return { ...e, radio: f * d, tramo: (d - f * d) / 4 }; });
  const radios = datos.map((e) => e.radio);
  const fila = (clase, celdas) => `<tr${clase ? ' class="actual"' : ""}>${celdas.map((c, i) => `<td${i === 2 ? ' class="n"' : ""}>${c}</td>`).join("")}</tr>`;
  const marca = (si) => si ? ' <span class="chip">ahora</span>' : "";
  let filas = fila(a.nivel === 0, [`<i class="rombo" style="background:var(--normal)"></i> Normal${marca(a.nivel === 0)}`, "L0",
    `&lt; ${Math.min(...radios).toFixed(3)} a ${Math.max(...radios).toFixed(3)}`, "Normal", "—", "Sin tono: responde como siempre", "Comenta como siempre"]);
  for (const e of datos) for (let n = 1; n <= 4; n++) {
    const desde = e.radio + (n - 1) * e.tramo, hasta = e.radio + n * e.tramo, si = a.estado === `${e.clave}_L${n}`;
    filas += fila(si, [`<i class="rombo" style="background:var(${e.color})"></i> ${e.nombre}${marca(si)}`, `L${n}`,
      `${desde.toFixed(3)} – ${n === 4 ? "más" : hasta.toFixed(3)}`, e.cara, e.mov[n - 1], e.chat[n <= 2 ? 0 : 1], e.trivia[n <= 2 ? 0 : 1]]);
  }
  return `<section class="paso"><h2><span class="n">Estados</span>Niveles L1 a L4 y qué hace Romeo</h2>
    <p class="que">El nivel sale de cuánto se apartó Romeo de su ánimo base (|Δ|). Cada emoción tiene sus propios rangos, porque cada una está a distinta distancia de la base. La fila marcada es el estado de esta frase.</p>
    <div class="tabla"><table><thead><tr><th>Estado</th><th>Nivel</th><th class="n">|Δ|</th><th>Cara</th><th>Movimiento</th><th>En la conversación</th><th>En la trivia</th></tr></thead>
    <tbody>${filas}</tbody></table></div></section>`;
}

function render(t) {
  const p = t.perfil, b = p.base;
  let h = "";
  // 0. Decaimiento
  const d0 = t.decaer.antes, d1 = t.decaer.despues, movio = d0.some((x, i) => Math.abs(x - d1[i]) > 1e-4);
  h += `<section class="paso"><h2><span class="n">Paso 0</span>ROSE · Decaimiento hacia el ánimo base</h2>
    <p class="que">Antes de leer la frase, el ánimo de Romeo vuelve un poco a su base según el tiempo que pasó (latencia ${p.latencia} s, un paso cada ${p.paso} s).</p>
    <div class="formula">s_r ← b + (1 − d)ⁿ · (s_r − b)      d = ${p.decaimiento}   b = ${v3(b)}
${v3(d0)}  →  ${v3(d1)}${movio ? "" : "   (todavía dentro de la latencia: no decae)"}</div></section>`;
  // 1. Modalidades
  h += `<section class="paso"><h2><span class="n">Paso 1</span>PULSE · De probabilidades a VAD, por modalidad</h2>
    <p class="que">Cada clasificador da una probabilidad por emoción (agrupadas en las cuatro del robot). El punto VAD es el promedio de los anclajes pesado por esas probabilidades, y la confianza sale de la entropía: si duda entre varias emociones, pesa menos.</p>
    ${t.lecturas.length || t.fer_sin_cara != null ? `<div class="modalidades">${t.lecturas.map(modalidad).join("")}${sinCara(t)}</div>` : '<p class="vacio">Ninguna modalidad dio lectura en esta frase.</p>'}</section>`;
  // 2. Fusion
  const fu = t.fusion;
  let cuerpo;
  if (!fu) cuerpo = '<p class="vacio">Sin lecturas: no hay nada que fusionar.</p>';
  else if (fu.todos_neutral) cuerpo = `<p class="resultado">Todas las modalidades vieron neutral → el ánimo de Romeo no se mueve en esta frase.</p>
      <p class="que">Neutral es el origen (0, 0, 0). Como la base de Romeo es positiva, acercarlo al origen se vería como tristeza, así que se omite.</p>`;
  else {
    const filas = fu.entradas.map((e) => `<tr><td>${esc((FUENTE[e.fuente] || [e.fuente])[0])}</td><td class="n">${e.confianza.toFixed(3)}</td>
        <td class="n">${v3(e.vad)}</td><td class="n">${v3(e.vad.map((x) => x * e.confianza))}</td></tr>`).join("");
    cuerpo = `<div class="formula">S_u = Σ c_m · S_m / Σ c_m</div>
      <div class="tabla"><table><thead><tr><th>Fuente</th><th class="n">c</th><th class="n">S_m (v, a, d)</th><th class="n">c × S_m</th></tr></thead>
      <tbody>${filas}<tr class="total"><td>Σ</td><td class="n">${(fu.suma_confianzas ?? 0).toFixed(3)}</td><td></td>
      <td class="n">S_u = ${v3(fu.s_u)}</td></tr></tbody></table></div>
      <p class="resultado">Tu emoción en esta frase: S_u = ${v3(fu.s_u)}</p>`;
  }
  h += `<section class="paso"><h2><span class="n">Paso 2</span>PULSE · Fusión de las modalidades</h2>
    <p class="que">Se juntan voz, texto y cara en un solo punto, pesando cada una por su confianza.</p>${cuerpo}</section>`;
  // 3. Empatia
  const em = t.empatia;
  h += `<section class="paso"><h2><span class="n">Paso 3</span>ROSE · Empatía: Romeo se mueve hacia tu emoción</h2>
    <p class="que">Romeo toma una parte (e) de tu emoción y conserva el resto de la suya: acompaña sin hundirse.</p>
    ${em ? `<div class="formula">s_r' = e · S_u + (1 − e) · s_r        e = ${em.e}
${["v", "a", "d"].map((k, i) => `${k}: ${em.e} × ${n3(em.s_u[i])} + ${(1 - em.e).toFixed(1)} × ${n3(em.antes[i])} = ${n3(em.despues[i])}`).join("\n")}</div>
      <p class="resultado">Ánimo de Romeo: ${v3(em.antes)} → ${v3(em.despues)}</p>`
    : '<p class="vacio">No se aplicó: no hubo emoción que contagiar en esta frase.</p>'}</section>`;
  // 4. AEB
  const a = t.aeb;
  const cos = Object.entries(a.cosenos || {}).sort((x, y) => y[1] - x[1])
    .map(([e, c], i) => `<tr><td>${esc(e)}${i === 0 ? " ←" : ""}</td><td class="n">${c.toFixed(3)}</td></tr>`).join("");
  h += `<section class="paso"><h2><span class="n">Paso 4</span>AEB · Del ánimo a una emoción con nivel</h2>
    <p class="que">Se mide cuánto y hacia dónde se apartó Romeo de su base. La dirección se elige por el coseno con cada anclaje, y el nivel por qué tan lejos llegó, en cuatro tramos.</p>
    <div class="formula">Δ = s_r − b = ${v3(a.vector)} − ${v3(a.base)} = ${v3(a.desviacion)}
|Δ| = ${a.magnitud.toFixed(3)}</div>
    ${cos ? `<div class="tabla"><table><thead><tr><th>Dirección</th><th class="n">cos(Δ, ancla)</th></tr></thead><tbody>${cos}</tbody></table></div>` : ""}
    ${a.emocion ? `<div class="formula">radio neutro = ${a.fraccion_neutral} × |ancla(${a.emocion}) − b| = ${a.radio.toFixed(3)}
${a.magnitud < a.radio ? `|Δ| = ${a.magnitud.toFixed(3)} < radio → zona neutra, nivel 0`
  : `nivel = 1 + ⌊4 · (|Δ| − radio) / recorrido⌋ = 1 + ⌊4 · (${a.magnitud.toFixed(3)} − ${a.radio.toFixed(3)}) / ${a.recorrido.toFixed(3)}⌋ = ${a.nivel}`}</div>` : ""}
    <p class="resultado">Resultado: <span class="chip">${esc(a.estado.replace("_L", " · nivel "))}</span> · cara ${esc(a.cara)}${a.emocion === "tristeza" && a.cara === "content" ? " (con tristeza Romeo mantiene la cara normal)" : ""}</p></section>`;
  h += tablaEstados(a);
  $("pasos").innerHTML = h;
  $("info").textContent = `«${t.texto}» · ${new Date(t.t * 1000).toLocaleTimeString()}`;
}

function llenarSelector() {
  const sel = $("turno"), previo = sel.value;
  sel.innerHTML = turnos.map((t, i) => `<option value="${i}">${i + 1}. ${esc(t.texto).slice(0, 50)}</option>`).reverse().join("");
  sel.value = $("seguir").checked || previo === "" ? String(turnos.length - 1) : previo;
}

async function actualizar() {
  try {
    const d = await (await fetch("traza")).json();
    if (d.error) { $("info").textContent = d.error; return; }
    const nueva = JSON.stringify(d.turnos.map((t) => t.t));
    if (nueva === firma) return;
    firma = nueva; turnos = d.turnos;
    if (!turnos.length) return;
    llenarSelector();
    render(turnos[+$("turno").value]);
  } catch (e) { $("info").textContent = "Sin conexión con la Pi, reintentando…"; }
}
$("turno").addEventListener("change", () => { $("seguir").checked = +$("turno").value === turnos.length - 1; render(turnos[+$("turno").value]); });
$("seguir").addEventListener("change", () => { if ($("seguir").checked && turnos.length) { $("turno").value = String(turnos.length - 1); render(turnos[turnos.length - 1]); } });
actualizar(); setInterval(actualizar, 2000);
</script></body></html>"""


TEMA = r"""
.barra-trivia { display:flex; align-items:center; gap:12px; margin-bottom:14px; flex-wrap:wrap; }
.btn-trivia { background:#e8501c; color:#fff; border:0; border-radius:10px; padding:12px 22px; font-size:1rem; font-weight:700; cursor:pointer; font-family:inherit; }
.btn-trivia:hover { filter:brightness(1.08); }
.btn-trivia:disabled { opacity:.6; cursor:default; }
.trivia-msg { color:#555c74; font-size:.9rem; }
/* Imagen de la camara (tarjeta "Lo que ve la camara"). */
.cuadros-grid { display:flex; flex-wrap:wrap; gap:8px; justify-content:center; }
.cuadro { width:150px; height:auto; border-radius:8px; border:2px solid var(--borde); }
.cara-caja { position:relative; width:100%; max-width:420px; margin:0 auto; aspect-ratio:4/3;
  border-radius:12px; overflow:hidden; background:#0d1020; display:grid; place-items:center; }
.cara-caja img { width:100%; height:100%; object-fit:contain; display:none; }
.cara-vacio { color:#8a90a3; font-size:.9rem; padding:1rem; text-align:center; }
/* Consola del robot: barra de tinta arriba, modulos blancos, numeros en mono. */
:root { --fondo:#eceff4; --tarjeta:#ffffff; --texto:#12162b; --suave:#555c74; --tenue:#8a90a3;
  --borde:#d9dde7; --eje:#c4c9d6; --barra:#e4e7ef; --tinta:#171b34; --tinta-texto:#f2f3f9; --tinta-suave:#a9afc9;
  --val:#2a78d6; --aro:#eb6834; --dom:#1baf7a; --ok:#35d39a; --ser:#eb6834; --ter:#1baf7a; --fer:#2a78d6;
  --romeo:#e8501c; --fusion:#5b21b6;
  --enojo:#d1352b; --triste:#2a78d6; --feliz:#d4a400; --normal:#0b0b0b; --punto-romeo:#e8501c; --punto-usuario:#5b21b6;
  --ui:"Manrope",system-ui,-apple-system,"Segoe UI",sans-serif; --num:"IBM Plex Mono",ui-monospace,Consolas,monospace; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --fondo:#0f1120; --tarjeta:#1a1d31; --texto:#eef0f8; --suave:#b4b9cf; --tenue:#868ca6;
  --borde:#2d3149; --eje:#3a3f5a; --barra:#2d3149; --tinta:#0a0c18; --tinta-texto:#f2f3f9; --tinta-suave:#a9afc9;
  --val:#4d94ec; --aro:#f07a45; --dom:#2cc08c; --ser:#f07a45; --ter:#2cc08c; --fer:#4d94ec;
  --romeo:#f2652e; --fusion:#8b5cf6;
  --enojo:#ef5a4f; --triste:#4d94ec; --feliz:#f2c94c; --normal:#f0efec; --punto-romeo:#f2652e; --punto-usuario:#8b5cf6; color-scheme:dark; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--fondo); color:var(--texto); font:16px/1.5 var(--ui); }
a { color:inherit; }
.top { background:var(--tinta); color:var(--tinta-texto); }
.top-in { max-width:1120px; margin:0 auto; padding:0 20px; display:flex; flex-wrap:wrap; align-items:center; gap:4px 28px; min-height:60px; }
.marca { font-weight:800; letter-spacing:.2em; font-size:1rem; display:inline-flex; align-items:center; gap:10px; margin:0; }
.nav { display:flex; flex-wrap:wrap; gap:4px; flex:1 1 auto; }
.nav a { color:var(--tinta-suave); text-decoration:none; font-size:.9rem; font-weight:600; padding:18px 12px 16px; border-bottom:3px solid transparent; }
.nav a:hover { color:var(--tinta-texto); }
.nav a.aqui { color:var(--tinta-texto); border-color:var(--romeo); }
.nav a:focus-visible, button:focus-visible, select:focus-visible { outline:2px solid var(--romeo); outline-offset:2px; }
.vivo { display:inline-flex; align-items:center; gap:8px; font-size:.8rem; color:var(--tinta-suave); overflow-wrap:anywhere; }
.vivo i { width:8px; height:8px; border-radius:50%; background:var(--ok); flex:none; }
main { max-width:1120px; margin:0 auto; padding:24px 20px 56px; display:grid; gap:18px; }
main > * { min-width:0; }
h1 { font-size:1.6rem; font-weight:800; margin:0; letter-spacing:-.01em; text-wrap:balance; }
.sub { color:var(--suave); margin:4px 0 0; max-width:70ch; }
.tarjeta, .paso { background:var(--tarjeta); border:1px solid var(--borde); border-radius:6px; padding:20px; min-width:0; }
.etiqueta, .tarjeta > h2 { font-size:.72rem; text-transform:uppercase; letter-spacing:.1em; color:var(--suave); margin:0 0 10px; font-weight:700; }
.dos { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:18px; }
@media (max-width:720px) { .dos { grid-template-columns:minmax(0,1fr); } }
.frase { font-size:1.3rem; font-weight:600; line-height:1.35; margin:0; }
.vacio { color:var(--suave); font-style:italic; font-weight:400; }
.nota { font-size:.82rem; color:var(--suave); margin:10px 0 0; }
.punto { width:10px; height:10px; border-radius:50%; display:inline-block; }
.rombo { width:10px; height:10px; display:inline-block; transform:rotate(45deg); margin:0 3px; flex:none; }
/* Medidores de voz, texto y cara */
.medidores { display:grid; gap:8px; margin-top:14px; }
.medidor { display:grid; grid-template-columns:52px minmax(0,1fr) 92px 44px; gap:10px; align-items:center; font-size:.85rem; }
.medidor b { font-weight:700; }
.pista { height:8px; background:var(--barra); border-radius:2px; overflow:hidden; }
.pista i { display:block; height:100%; background:var(--texto); }
.medidor .n { font-family:var(--num); text-align:right; font-size:.8rem; }
/* Modulos de Romeo y de la persona */
.modulo { background:var(--tarjeta); border:1px solid var(--borde); border-radius:6px; overflow:hidden; min-width:0; }
.modulo header { color:#fff; padding:9px 16px; font-size:.78rem; font-weight:700; letter-spacing:.08em; text-transform:uppercase; }
.modulo header sub { line-height:0; }
.modulo.romeo header { background:var(--punto-romeo); }
.modulo.usuario header { background:var(--punto-usuario); }
.modulo-in { padding:16px; }
.emo { font-size:1.75rem; font-weight:800; line-height:1.15; margin:0; }
.emo span { font-family:var(--ui); }
.vad { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); border:1px solid var(--borde); border-radius:4px; margin:14px 0 6px; }
.vad div { padding:8px 10px; border-left:1px solid var(--borde); min-width:0; }
.vad div:first-child { border-left:0; }
.vad small { display:block; font-size:.68rem; color:var(--suave); text-transform:uppercase; letter-spacing:.06em; font-weight:700; }
.vad strong { font-family:var(--num); font-size:1.05rem; font-weight:600; }
.cubo canvas { width:100%; display:block; touch-action:none; cursor:grab; }
.leyenda { display:flex; flex-wrap:wrap; justify-content:center; gap:6px 18px; font-size:.85rem; font-weight:600; }
.leyenda span { display:inline-flex; align-items:center; gap:7px; }
details { font-size:.85rem; color:var(--suave); margin-top:10px; }
summary { cursor:pointer; font-weight:700; text-align:center; }
.chip { display:inline-block; border:1px solid var(--borde); border-radius:3px; padding:2px 10px; font-size:.85rem; font-weight:700; }
.tabla { overflow-x:auto; }
table { width:100%; border-collapse:collapse; font-size:.86rem; }
th { text-align:left; color:var(--suave); font-size:.68rem; text-transform:uppercase; letter-spacing:.07em; padding:7px 8px; border-bottom:2px solid var(--borde); }
td { padding:8px; border-bottom:1px solid var(--borde); vertical-align:top; }
td.n, th.n { text-align:right; white-space:nowrap; font-family:var(--num); font-size:.8rem; }
tr.total td { font-weight:700; border-top:2px solid var(--borde); }
tr.actual td { background:var(--barra); font-weight:700; }
td .rombo { width:9px; height:9px; margin-right:6px; }
/* Carrito */
.carrito { display:flex; flex-direction:column; gap:20px; align-items:center; text-align:center; }
.carrito > div:first-child { width:min(100%,420px); }
.pad { display:grid; grid-template-columns:repeat(3,1fr); gap:10px; width:min(100%,420px); margin:0 auto; }
.pad button, .giro button { font:inherit; font-size:2.2rem; aspect-ratio:1; border:0; border-radius:6px; background:var(--tinta); color:var(--tinta-texto); cursor:pointer; touch-action:none; user-select:none; }
.pad button.activo, .giro button.activo { background:var(--romeo); color:#fff; }
.pad button.stop { background:var(--enojo); color:#fff; font-size:1.3rem; font-weight:800; letter-spacing:.06em; }
.giro { display:grid; grid-template-columns:1fr 1fr; gap:10px; width:min(100%,420px); margin:10px auto 0; }
.giro button { aspect-ratio:auto; padding:20px 0; font-size:1.2rem; font-weight:700; }
.ayuda-carrito { max-width:420px; min-width:0; }
/* Calculo */
.barra-sup { display:flex; flex-wrap:wrap; gap:10px 16px; align-items:center; }
select, label { font:inherit; font-size:.9rem; }
select { padding:7px 9px; border-radius:4px; border:1px solid var(--borde); background:var(--tarjeta); color:var(--texto); max-width:100%; }
.paso h2 { font-size:1.08rem; font-weight:800; margin:0 0 4px; display:flex; flex-wrap:wrap; gap:10px; align-items:baseline; }
.paso h2 .n { font-family:var(--num); font-size:.72rem; background:var(--tinta); color:var(--tinta-texto); border-radius:3px; padding:2px 8px; font-weight:600; }
.que { color:var(--suave); font-size:.9rem; margin:0 0 12px; }
.formula { font-family:var(--num); font-size:.86rem; background:var(--tinta); color:var(--tinta-texto); border-radius:4px; padding:10px 14px; margin:10px 0; overflow-x:auto; white-space:pre-wrap; overflow-wrap:anywhere; }
.barrita { height:8px; background:var(--barra); border-radius:2px; overflow:hidden; min-width:60px; }
.barrita i { display:block; height:100%; }
.modalidades { display:grid; grid-template-columns:minmax(0,1fr); gap:14px; }
.modalidad { border:1px solid var(--borde); border-radius:4px; padding:14px; min-width:0; }
.modalidad h3 { margin:0 0 6px; font-size:.95rem; display:flex; gap:8px; align-items:center; }
.resultado { font-weight:700; margin:10px 0 0; }
@media (max-width:560px) { .medidor { grid-template-columns:44px minmax(0,1fr) 72px 40px; } .emo { font-size:1.45rem; } }
"""
for _n in ("PAGINA", "PAGINA_CARRITO", "CALCULO"):
    globals()[_n] = globals()[_n].replace("/*TEMA*/", TEMA)


if __name__ == "__main__":
    print(f"Panel de Romeo en http://0.0.0.0:{PUERTO}/ leyendo {LOG}")
    app.run(host="0.0.0.0", port=PUERTO, threaded=True)
