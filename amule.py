"""Integración con aMule WebUI (puerto 4711) y Jellyfin (puerto 8096) en la Raspberry Pi.

- Configuración en ~/.config/buscamule-es/config.json (permisos 600).
- Si ya configuraste la clave de Jellyfin en BuscaTorrent ES, la hereda como valor inicial
  sin modificar nada de BuscaTorrent ES.
- Vigilante en segundo plano que detecta descargas completadas y pide a Jellyfin reescanear.
"""
import html
import http.cookiejar
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CONFIG_BASE = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
CONFIG_PATH = CONFIG_BASE / "buscamule-es" / "config.json"
BT_CONFIG_PATH = CONFIG_BASE / "buscatorrent-es" / "config.json"

DEFAULTS = {
    "amule_url": "http://raspberrypi.local:4711",
    "amule_pass": "",
    "default_category": "all",
    "jellyfin_url": "http://raspberrypi.local:8096",
    "jellyfin_key": "",
    "jellyfin_autoscan": True,
}
SECRET_KEYS = ("amule_pass", "jellyfin_key")

_lock = threading.RLock()


# ------------------------------------------------------------- config ---
def load_config():
    with _lock:
        cfg = dict(DEFAULTS)
        # Si existe config de BuscaTorrent ES y aún no existe la nuestra, hereda solo Jellyfin
        if not CONFIG_PATH.exists() and BT_CONFIG_PATH.exists():
            try:
                bt = json.loads(BT_CONFIG_PATH.read_text())
                for k in ("jellyfin_url", "jellyfin_key", "jellyfin_autoscan"):
                    if bt.get(k):
                        cfg[k] = bt[k]
            except (OSError, json.JSONDecodeError):
                pass
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text()))
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        return cfg


def save_config(cfg):
    with _lock:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        tmp.replace(CONFIG_PATH)


def public_config():
    cfg = load_config()
    out = {k: v for k, v in cfg.items() if k not in SECRET_KEYS}
    for k in SECRET_KEYS:
        out["has_" + k] = bool(cfg.get(k))
    return out


def update_config(new):
    cfg = load_config()
    for k in DEFAULTS:
        if k not in new:
            continue
        v = new[k]
        if k in SECRET_KEYS and v in (None, ""):
            continue
        if k.endswith("_url") and isinstance(v, str):
            v = v.strip().rstrip("/")
            if v and not v.startswith("http"):
                v = "http://" + v
        cfg[k] = v
    save_config(cfg)
    amule.reset()
    return public_config()


# ------------------------------------------------------- idioma/calidad ---
RE_LATINO = re.compile(r"\b(latino|latam|espa[ñn]ol\s+latino|audio\s+latino)\b", re.I)
RE_CAST = re.compile(r"\b(castellano|cast|esp(?:a[ñn]a)?|spain|es-es|spa)\b", re.I)
RE_SUBS = re.compile(r"\b(vose|subs?\s*esp|subtitulad[oa]s?|sub\s*espa[ñn]ol|spanish\s+subs?)\b", re.I)
RE_GENERIC = re.compile(r"\b(espa[ñn]ol|spanish|subs?\s*esp|vose|sub(?:titulado)?s?\s+(?:en\s+)?espa[ñn]ol)\b", re.I)
RE_QUALITY = [
    ("4K", re.compile(r"\b(2160p|4k|uhd)\b", re.I)),
    ("1080p", re.compile(r"\b1080p?\b", re.I)),
    ("720p", re.compile(r"\b720p?\b", re.I)),
    ("SD", re.compile(r"\b(480p|dvdrip|xvid|hdrip|webrip|microhd|bdrip)\b", re.I)),
]


def detect_lang(title: str):
    t = title.replace(".", " ").replace("_", " ")
    if RE_LATINO.search(t):
        return "latino"
    if RE_CAST.search(t):
        return "castellano"
    if RE_SUBS.search(t):
        return "subtitulado"
    if RE_GENERIC.search(t):
        return "español"
    return "desconocido"


def detect_quality(title: str):
    for name, rx in RE_QUALITY:
        if rx.search(title):
            return name
    return None


def parse_ed2k_name(link: str) -> str:
    """Extrae el nombre del archivo de un enlace ed2k://|file|NOMBRE|TAMAÑO|HASH|/."""
    m = re.match(r"ed2k://\|file\|([^|]+)\|", link.strip(), re.I)
    return urllib.parse.unquote(m.group(1)) if m else link.strip()[:60]


# -------------------------------------------------------------- aMuleWeb ---
class AmuleError(Exception):
    pass


def _strip_tags(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", s)).strip()


def _collapse_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _is_login_page(body: str) -> bool:
    low = body.lower()
    return ('name="login"' in low or "name='login'" in low) and ('name="pass"' in low or "enter password" in low)


class AmuleClient:
    def __init__(self):
        self._jar = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self._jar))
        self._logged = False
        self._bad = None

    def reset(self):
        with _lock:
            self._jar.clear()
            self._logged = False
            self._bad = None

    def _raw(self, method, path, data=None, timeout=12):
        base = load_config()["amule_url"]
        body = urllib.parse.urlencode(data).encode() if isinstance(data, dict) else data
        req = urllib.request.Request(
            base + path,
            data=body,
            method=method,
            headers={"User-Agent": "BuscaMuleES/1.0", "Referer": base + "/"},
        )
        try:
            with self._opener.open(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding", "").lower() == "gzip":
                    import gzip
                    raw = gzip.decompress(raw)
                return r.status, raw.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")
        except (urllib.error.URLError, OSError) as e:
            raise AmuleError(f"No se puede conectar con aMule en {base} ({getattr(e, 'reason', e)})")

    def login(self):
        cfg = load_config()
        sig = (cfg["amule_url"], cfg["amule_pass"])
        if self._bad == sig:
            raise AmuleError("Contraseña de aMule WebUI incorrecta.")
        # 1. Obtener cookie de sesión
        self._raw("GET", "/login.php")
        # 2. Enviar contraseña
        code, txt = self._raw("POST", "/login.php", {"pass": cfg["amule_pass"], "submit": "Submit"})
        if code >= 400 or _is_login_page(txt):
            # Algunos templates usan "/" en lugar de "/login.php"
            code, txt = self._raw("POST", "/", {"pass": cfg["amule_pass"], "submit": "Submit"})
        if code >= 400 or _is_login_page(txt):
            self._bad = sig
            raise AmuleError("Contraseña de aMule WebUI incorrecta.")
        self._logged = True

    def page(self, method, path, data=None, timeout=12):
        with _lock:
            if not self._logged:
                self.login()
            code, txt = self._raw(method, path, data, timeout=timeout)
            if _is_login_page(txt):
                self._logged = False
                self.login()
                code, txt = self._raw(method, path, data, timeout=timeout)
            if code >= 400:
                raise AmuleError(f"aMule respondió {code}")
            if _is_login_page(txt):
                raise AmuleError("Sesión rechazada por aMule WebUI.")
            return txt

    def categories(self, page_html=None):
        txt = page_html or self.page("GET", "/footer.php")
        sel = re.search(r"<select[^>]+name=['\"](?:selectcat|targetcat|category)['\"][^>]*>(.*?)</select>", txt, re.I | re.S)
        if not sel:
            txt = self.page("GET", "/amuleweb-main-dload.php")
            sel = re.search(r"<select[^>]+name=['\"](?:selectcat|targetcat|category)['\"][^>]*>(.*?)</select>", txt, re.I | re.S)
        if not sel:
            return [{"id": "0", "name": "Todas (defecto)"}]
        cats = []
        for m in re.finditer(r"<option[^>]*value=['\"]?([^'\">\s]*)['\"]?[^>]*>(.*?)</option>", sel.group(1), re.I | re.S):
            cid = m.group(1).strip()
            cname = _collapse_ws(_strip_tags(m.group(2)))
            if cname:
                cats.append({"id": cid or "0", "name": cname})
        return cats or [{"id": "0", "name": "Todas (defecto)"}]

    def info(self):
        foot = self.page("GET", "/footer.php")
        status = _collapse_ws(_strip_tags(foot))
        cats = self.categories(foot)
        dls = self.downloads()
        return {"ok": True, "categories": cats, "active": len(dls), "status": status[:160]}

    def add_ed2k(self, links, category=None):
        """Envía uno o varios enlaces ed2k:// a aMule (POST /footer.php)."""
        if isinstance(links, str):
            links = [l.strip() for l in re.split(r"[\r\n]+", links) if l.strip()]
        valid = [l for l in links if l.lower().startswith("ed2k://")]
        if not valid:
            raise AmuleError("No se encontraron enlaces ed2k:// válidos.")
        cat = str(category if category not in (None, "", "0") else load_config().get("default_category", "all"))
        if cat == "0":
            cat = "all"
        added = []
        for link in valid:
            self.page("POST", "/footer.php", {
                "ed2klink": link,
                "selectcat": cat,
                "Submit": "Download link",
            })
            added.append(parse_ed2k_name(link))
        return added

    def downloads(self):
        txt = self.page("GET", "/amuleweb-main-dload.php")
        items = []
        seen = set()
        for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", txt, re.I | re.S):
            # Buscamos un hash MD4 (32 hex) en un checkbox o enlace de comando
            hm = re.search(r"name=['\"]([0-9A-Fa-f]{32})['\"]", tr) or re.search(r"\b([0-9A-Fa-f]{32})\b", tr)
            if not hm:
                continue
            h = hm.group(1).upper()
            if h in seen:
                continue
            tds = [_collapse_ws(_strip_tags(td)) for td in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.I | re.S)]
            if len(tds) < 3:
                continue
            # El nombre suele ser la celda de texto más larga (o la primera no vacía después del checkbox)
            name = ""
            for td in tds:
                if td and not re.match(r"^[\d.,\s%]+(?:B|KB|MB|GB|TB|kB/s|MB/s|B/s)?$", td, re.I) and td.lower() not in ("downloading", "waiting", "paused", "complete", "completing", "error"):
                    name = td
                    break
            if not name:
                continue
            joined = " | ".join(tds)
            pm = re.search(r"(\d+(?:[.,]\d+)?)\s*%", joined)
            progress = float(pm.group(1).replace(",", ".")) if pm else 0.0
            sm = re.search(r"(\d+(?:[.,]\d+)?\s*(?:B|KB|kB|MB|GB)/s)", joined, re.I)
            speed = sm.group(1) if sm else "—"
            sizes = re.findall(r"\b\d+(?:[.,]\d+)?\s*(?:Bytes|B|KiB|MiB|GiB|TiB|KB|kB|MB|GB|TB)\b", joined, re.I)
            size = sizes[0] if sizes else "?"
            completed = sizes[1] if len(sizes) > 1 else ""
            # Estado
            state = "En cola"
            for st_rx, st_lbl in [
                (r"\bdownloading\b", "Descargando"),
                (r"\bpaused\b", "Pausado"),
                (r"\bcomplet(?:e|ed|ing)\b", "Completado"),
                (r"\bwaiting\b", "Esperando fuentes"),
                (r"\bhash", "Comprobando"),
                (r"\berror\b", "Error"),
            ]:
                if re.search(st_rx, joined, re.I):
                    state = st_lbl
                    break
            if progress >= 100:
                state = "Completado"
            seen.add(h)
            items.append({
                "hash": h,
                "name": name,
                "size": size,
                "completed": completed,
                "progress": min(progress, 100.0),
                "speed": speed,
                "state": state,
                "paused": state == "Pausado",
            })
        return items

    def action(self, file_hash: str, act: str):
        if act not in ("pause", "resume", "cancel"):
            raise AmuleError("Acción no válida")
        h = file_hash.strip().upper()
        if not re.fullmatch(r"[0-9A-F]{32}", h):
            raise AmuleError("Hash inválido")
        self.page("POST", "/amuleweb-main-dload.php", {"command": act, h: "on"})

    def search_network(self, query: str, search_type: str = "Global", wait_s: float = 4.0):
        """Lanza una búsqueda en la red eD2K/Kad de aMule (POST) y devuelve los resultados."""
        st = search_type if search_type in ("Global", "Local", "Kad") else "Global"
        self.page("POST", "/amuleweb-main-search.php", {
            "command": "search",
            "searchval": query,
            "searchtype": st,
            "avail": "",
            "minsize": "",
            "minsizeu": "MByte",
            "maxsize": "",
            "maxsizeu": "MByte",
            "Search": "Search",
        }, timeout=15)
        time.sleep(wait_s)
        txt = self.page("GET", "/amuleweb-main-search.php", timeout=15)
        return self._parse_search_results(txt)

    @staticmethod
    def _parse_search_results(txt: str):
        results = []
        seen = set()
        for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", txt, re.I | re.S):
            hm = re.search(r"name=['\"]([0-9A-Fa-f]{32})['\"]", tr)
            if not hm:
                continue
            h = hm.group(1).upper()
            if h in seen:
                continue
            tds = [_collapse_ws(_strip_tags(td)) for td in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.I | re.S)]
            non_empty = [t for t in tds if t]
            if not non_empty:
                continue
            name = non_empty[0]
            joined = " | ".join(non_empty[1:])
            sm = re.search(r"\b\d+(?:[.,]\d+)?\s*(?:Bytes|B|KB|kB|MB|GB|TB)\b", joined, re.I)
            size = sm.group(0) if sm else "?"
            nums = [int(n) for n in re.findall(r"\b(\d+)\b", joined)]
            sources = nums[-1] if nums else 0
            seen.add(h)
            results.append({
                "hash": h,
                "name": name,
                "size": size,
                "sources": sources,
                "lang": detect_lang(name),
                "quality": detect_quality(name),
            })
        results.sort(key=lambda r: r["sources"], reverse=True)
        return results

    def download_search_result(self, file_hash: str, category=None):
        h = file_hash.strip().upper()
        if not re.fullmatch(r"[0-9A-F]{32}", h):
            raise AmuleError("Hash inválido")
        cat = str(category if category not in (None, "", "0") else load_config().get("default_category", "all"))
        if cat == "0":
            cat = "all"
        self.page("POST", "/amuleweb-main-search.php", {"command": "download", h: "on", "targetcat": cat})


amule = AmuleClient()


# ------------------------------------------------------------- Jellyfin ---
def jellyfin(method, path, timeout=8):
    cfg = load_config()
    if not cfg.get("jellyfin_url"):
        raise AmuleError("Jellyfin no configurado")
    req = urllib.request.Request(
        cfg["jellyfin_url"] + path,
        method=method,
        data=b"" if method == "POST" else None,
        headers={
            "Authorization": (
                'MediaBrowser Client="BuscaMuleES", Device="PC", DeviceId="buscamule-es", '
                f'Version="1.0", Token="{cfg.get("jellyfin_key", "")}"'
            )
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            txt = r.read().decode()
            return json.loads(txt) if txt.strip() else None
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise AmuleError("Clave API de Jellyfin incorrecta.")
        raise AmuleError(f"Jellyfin respondió {e.code}")
    except (urllib.error.URLError, OSError) as e:
        raise AmuleError(f"No se puede conectar con Jellyfin ({getattr(e, 'reason', e)})")


def jellyfin_test():
    pub = jellyfin("GET", "/System/Info/Public")
    jellyfin("GET", "/Library/VirtualFolders")
    return {"server": pub.get("ServerName"), "version": pub.get("Version")}


def jellyfin_scan():
    jellyfin("POST", "/Library/Refresh")


# -------------------------------------------------------------- vigilante ---
def _watch_loop(interval=60):
    """Vigila las descargas de aMule: cuando una descarga activa se completa, avisa a Jellyfin."""
    prev_active = None
    while True:
        try:
            cfg = load_config()
            if cfg.get("amule_pass"):
                dls = amule.downloads()
                active_now = {d["hash"] for d in dls if d["progress"] < 100}
                done_now = {d["hash"] for d in dls if d["progress"] >= 100}
                if prev_active is not None:
                    # Completó porque llegó a 100% o porque aMule la quitó al terminar
                    finished = (prev_active - active_now) | (prev_active & done_now)
                    if finished and cfg.get("jellyfin_autoscan") and cfg.get("jellyfin_key"):
                        jellyfin_scan()
                        print(f"📺 {len(finished)} descarga(s) de aMule terminada(s) → Jellyfin reescaneando")
                prev_active = active_now
        except Exception:  # noqa: BLE001
            pass
        time.sleep(interval)


def start_watcher():
    threading.Thread(target=_watch_loop, daemon=True, name="amule-jellyfin-watcher").start()
