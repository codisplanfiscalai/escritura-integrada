"""Single public brand per installation, independent of the selected fiscal company."""
import base64
import binascii
import io
import json
import re
from html import escape
from typing import Literal

from fastapi import Request, UploadFile, File
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from PIL import Image, ImageOps, UnidentifiedImageError
from fontTools.ttLib import TTFont, TTLibError
from fontTools.ttLib.woff2 import WOFF2DirectoryEntry

from .core import DomainError, audit, pack
from .permissions import require

KEY = "installation-identity:v1"
BASE = {"display_name": "Escriture", "short_name": "Escriture", "footer_name": "", "footer_line": "",
        "primary": "#245AD4", "secondary": "#0B1B29", "font": "system", "revision": 0}
FONTS = {
    "system": 'Inter, "Segoe UI", system-ui, sans-serif',
    "arial": 'Arial, Helvetica, sans-serif',
    "verdana": 'Verdana, Geneva, sans-serif',
    "georgia": 'Georgia, "Times New Roman", serif',
    "times": '"Times New Roman", Times, serif',
    "custom": '"EscritureMarca", Inter, "Segoe UI", system-ui, sans-serif',
}
ASSETS = {"logo", "logo-dark", "icon", "font"}
LIMIT = 1024 * 1024
STATIC_HEADERS = {"Cache-Control": "no-cache"}


class IdentityInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: int = Field(ge=0, strict=True)
    display_name: str = Field(min_length=2, max_length=90)
    short_name: str = Field(min_length=2, max_length=24)
    footer_name: str = Field(default="", max_length=90)
    footer_line: str = Field(default="", max_length=100)
    primary: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    secondary: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    font: Literal["system", "arial", "verdana", "georgia", "times", "custom"]


def _row(conn):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (KEY,)).fetchone()
    return json.loads(row[0]) if row else {**BASE, "assets": {}}


def _public(data):
    assets = data.get("assets", {})
    v = data["revision"]
    return {key: data[key] for key in BASE} | {
        "logo": f"/identity/logo.png?v={v}" if "logo" in assets else None,
        "logo_dark": f"/identity/logo-dark.png?v={v}" if "logo-dark" in assets else None,
        "icon": f"/identity/icon-192.png?v={v}" if "icon" in assets else None,
        "font_available": "font" in assets,
    }


def _luminance(color):
    vals = [int(color[i:i+2], 16)/255 for i in (1,3,5)]
    r,g,b = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in vals]
    return .2126*r + .7152*g + .0722*b


def _png(image, size, square=False, maskable=False):
    image = image.copy()
    image.thumbnail((size, size), Image.Resampling.LANCZOS)
    if square:
        base = Image.new("RGBA", (size, size), "#132B3D" if maskable else (0,0,0,0))
        if maskable:
            image.thumbnail((int(size*.69), int(size*.69)), Image.Resampling.LANCZOS)
        base.alpha_composite(image, ((size-image.width)//2,(size-image.height)//2))
        image = base
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return base64.b64encode(out.getvalue()).decode("ascii")


def _asset(kind, raw):
    if not raw or len(raw) > LIMIT:
        raise DomainError("Arquivo vazio ou acima de 1 MiB.", 413)
    if kind == "font":
        if raw[:4] != b"wOF2" or len(raw) < 48 or int.from_bytes(raw[16:20],"big") > 8*LIMIT:
            raise DomainError("Use uma fonte WOFF2 válida.")
        try:
            directory = io.BytesIO(raw)
            directory.seek(48)
            count = int.from_bytes(raw[12:14],"big")
            if not 1 <= count <= 64 or int.from_bytes(raw[36:40],"big") > LIMIT:
                raise TTLibError("font directory exceeds the supported limits")
            total = 0
            for _ in range(count):
                entry = WOFF2DirectoryEntry()
                entry.fromFile(directory)
                total += max(entry.length,entry.origLength)
                if total > 8*LIMIT:
                    raise TTLibError("font table data exceeds the supported limits")
            with TTFont(io.BytesIO(raw), recalcBBoxes=False, recalcTimestamp=False) as font:
                if not font.getBestCmap() or len(font.getGlyphOrder()) > 8192:
                    raise TTLibError("unsupported glyph map")
                safe = {"head","hhea","maxp","OS/2","hmtx","cmap","loca","glyf","name","post","CFF ","CFF2","GDEF","GSUB","GPOS","fvar","avar","gvar","STAT","HVAR","MVAR","kern","cvt ","fpgm","prep","gasp"}
                for table in list(font.keys()):
                    if table != "GlyphOrder" and table not in safe:
                        del font[table]
                for key in font.keys():
                    font[key]  # Force parsing retained tables.
                out = io.BytesIO()
                font.flavor = "woff2"
                font.save(out)
            if out.tell() > LIMIT:
                raise TTLibError("asset too large")
            return {"woff2": base64.b64encode(out.getvalue()).decode("ascii")}
        except Exception as exc:
            raise DomainError("Não foi possível validar a fonte WOFF2.") from exc
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG","JPEG","WEBP"]) as image:
            if image.width > 2048 or image.height > 2048 or image.width*image.height > 4_000_000 or getattr(image,"is_animated",False):
                raise DomainError("Use uma imagem estática de até 2.048 px por lado.")
            image = ImageOps.exif_transpose(image).convert("RGBA")
            if not image.getbbox():
                raise DomainError("A imagem não pode ser inteiramente transparente.")
            if kind == "icon":
                if image.width != image.height or image.width < 192:
                    raise DomainError("Use um ícone quadrado de pelo menos 192 × 192 px.")
                return {str(n):_png(image,n,True) for n in (32,180,192,512)} | {"mask":_png(image,512,True,True)}
            return {"png": _png(image,1024)}
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise DomainError("Use arquivo PNG, JPEG ou WebP válido; SVG não é aceito no upload.") from exc


def _modify(db, request, revision, operation, change):
    user = request.state.session["user"]
    with db.transaction() as conn:
        require(conn,user["id"],None,admin=True)
        conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO NOTHING", (KEY,pack({**BASE,"assets":{}})))
        conn.execute("UPDATE meta SET value=value WHERE key=?", (KEY,))
        data = _row(conn)
        if revision != data["revision"]:
            raise DomainError("O registro mudou. Recarregue antes de salvar.",409,"identity_conflict")
        change(data,conn)
        data["revision"] += 1
        conn.execute("UPDATE meta SET value=? WHERE key=?", (pack(data),KEY))
        audit(conn,None,user["username"],operation,"installation_identity","1",{"revision":data["revision"]})
        return _public(data)


def branded_html(index, db):
    with db.read() as conn:
        data = _row(conn)
    title = escape(data["display_name"])
    html = index.read_text(encoding="utf-8")
    html = re.sub(r"<title>[^<]*</title>",lambda _: f"<title>{title}</title>",html,count=1)
    html = html.replace('name="theme-color" content="#0B1B29"', f'name="theme-color" content="{data["secondary"]}"')
    html = html.replace('name="apple-mobile-web-app-title" content="Escriture"',f'name="apple-mobile-web-app-title" content="{escape(data["short_name"],quote=True)}"')
    theme = f'<link id="installation-theme" rel="stylesheet" href="/identity/theme.css?v={data["revision"]}">'
    html = html.replace("</head>", theme + "</head>", 1)
    if "icon" in data["assets"]:
        html=html.replace('href="/brand.svg" type="image/svg+xml"', f'href="/identity/icon-32.png?v={data["revision"]}" type="image/png"')
        html=html.replace('href="/icons/escriture-apple-180.png"', f'href="/identity/icon-180.png?v={data["revision"]}"')
    return Response(html,media_type="text/html",headers=STATIC_HEADERS)


def register(app, db, frontend, demo):
    def data():
        with db.read() as conn:
            return _row(conn)

    @app.get("/api/installation-identity")
    def identity():
        return _public(data())

    def writable(request):
        with db.read() as conn:
            require(conn,request.state.session["user"]["id"],None,admin=True)
        if demo:
            raise DomainError("O registro da instalação é somente leitura na demonstração.",403)

    @app.put("/api/system/installation-identity")
    def save_identity(request: Request, payload: IdentityInput):
        writable(request)
        values = payload.model_dump()
        for key in ("display_name","short_name","footer_name","footer_line"):
            if any(ord(ch)<32 or ord(ch)==127 for ch in values[key]):
                raise DomainError("Nomes e subtítulos precisam estar em uma única linha.")
        for key in ("primary","secondary"):
            if 1.05/(_luminance(values[key])+.05) < 4.5:
                raise DomainError("Use cores mais escuras para manter a legibilidade do texto branco.")
            values[key] = values[key].upper()
        def change(current,conn):
            if values["font"] == "custom" and "font" not in current["assets"]:
                raise DomainError("Envie uma fonte WOFF2 antes de escolhê-la.")
            current.update(values)
        return _modify(db,request,payload.revision,"alterar_marca",change)

    @app.post("/api/system/installation-identity/assets/{kind}")
    async def upload_asset(request: Request, kind: Literal["logo","logo-dark","icon","font"],
                           revision: int, file: UploadFile = File(...), license_confirmed: bool = False):
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(writable,request)
        if kind == "font" and not license_confirmed:
            raise DomainError("Confirme que você tem autorização para publicar a fonte.")
        raw = await file.read(LIMIT+1)
        content = await run_in_threadpool(_asset,kind,raw)
        def change(d,conn):
            conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (KEY+":"+kind,pack(content)))
            d["assets"][kind] = True
        return await run_in_threadpool(_modify,db,request,revision,"enviar_ativo_marca",change)

    @app.delete("/api/system/installation-identity/assets/{kind}")
    def remove_asset(request: Request, kind: Literal["logo","logo-dark","icon","font"], revision: int):
        writable(request)
        def change(d,conn):
            d["assets"].pop(kind,None)
            conn.execute("DELETE FROM meta WHERE key=?",(KEY+":"+kind,))
            if kind == "font" and d["font"] == "custom":
                d["font"] = "system"
        return _modify(db,request,revision,"remover_ativo_marca",change)

    @app.get("/identity/theme.css")
    def theme():
        d = data()
        css = f'html:root{{--primary:{d["primary"]};--accent:{d["primary"]};--primary-hover:color-mix(in srgb,{d["primary"]} 80%,#000);--installation-secondary:{d["secondary"]};font-family:{FONTS[d["font"]]}}}'
        if d["font"] == "custom":
            css = f'@font-face{{font-family:EscritureMarca;src:url("/identity/brand.woff2?v={d["revision"]}") format("woff2");font-display:swap}}'+css
        return Response(css,media_type="text/css",headers=STATIC_HEADERS)

    @app.get("/identity/{asset}")
    def image(asset: str):
        routes = {"logo.png":("logo","png",None),"logo-dark.png":("logo-dark","png",None),"brand.woff2":("font","woff2",None),
                  "icon-32.png":("icon","32","brand.svg"),"icon-180.png":("icon","180","icons/escriture-apple-180.png"),
                  "icon-192.png":("icon","192","icons/escriture-192.png"),"icon-512.png":("icon","512","icons/escriture-512.png"),
                  "icon-mask.png":("icon","mask","icons/escriture-maskable-512.png")}
        if asset not in routes:
            raise DomainError("Arquivo de marca não encontrado.",404)
        kind,variant,fallback = routes[asset]
        with db.read() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key=?",(KEY+":"+kind,)).fetchone()
        encoded = json.loads(row[0]).get(variant) if row else None
        if encoded:
            try:
                return Response(base64.b64decode(encoded,validate=True),media_type="font/woff2" if kind=="font" else "image/png",headers=STATIC_HEADERS)
            except binascii.Error as exc:
                raise DomainError("Arquivo de marca indisponível.",404) from exc
        if fallback and (frontend/fallback).is_file():
            return FileResponse(frontend/fallback,headers=STATIC_HEADERS)
        raise DomainError("Arquivo de marca não encontrado.",404)

    @app.get("/manifest.webmanifest")
    def manifest():
        d = data()
        icons = [{"src":f"/identity/icon-{n}.png?v={d['revision']}","sizes":f"{n}x{n}","type":"image/png","purpose":"any"} for n in (192,512)]
        icons.append({"src":f"/identity/icon-mask.png?v={d['revision']}","sizes":"512x512","type":"image/png","purpose":"maskable"})
        return JSONResponse({"id":"/","name":d["display_name"],"short_name":d["short_name"],"lang":"pt-BR","start_url":"/","scope":"/","display":"standalone","theme_color":d["secondary"],"background_color":"#F4F7FB","icons":icons},media_type="application/manifest+json",headers=STATIC_HEADERS)
