"""Comprime las respuestas de datos (el resultado de un cruce grande baja de 17 MB a 1-2 MB).
Los archivos (Excel, zip, PDF) ya vienen comprimidos y van como están."""
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
import gzip

_TIPOS = ("application/json", "text/")
MINIMO = 1024


class Comprimir:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or "gzip" not in Headers(scope=scope).get("accept-encoding", ""):
            return await self.app(scope, receive, send)
        inicio = None

        async def enviar(m):
            nonlocal inicio
            if m["type"] == "http.response.start":
                h = Headers(raw=m["headers"])
                largo = int(h.get("content-length") or 0)
                if h.get("content-type", "").startswith(_TIPOS) and largo >= MINIMO and "content-encoding" not in h:
                    inicio = m          # se manda junto con el cuerpo, ya comprimido
                    return
            elif m["type"] == "http.response.body" and inicio is not None:
                cuerpo = m.get("body", b"")
                if m.get("more_body"):  # viene en partes: va sin comprimir
                    await send(inicio)
                else:
                    # Lo grande se comprime en otro hilo, para no frenar los demás pedidos
                    cuerpo = (await run_in_threadpool(gzip.compress, cuerpo, 4)) if len(cuerpo) > 200_000 else gzip.compress(cuerpo, 4)
                    h = MutableHeaders(raw=inicio["headers"])
                    h["Content-Encoding"] = "gzip"
                    h["Content-Length"] = str(len(cuerpo))
                    h.add_vary_header("Accept-Encoding")
                    m = {**m, "body": cuerpo}
                    await send(inicio)
                inicio = None
            await send(m)
        await self.app(scope, receive, enviar)


class MarcarLecturas:
    """Los pedidos de solo lectura no avisan cambios a las pantallas (ver core/cambios.py)."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            from .cambios import es_lectura
            es_lectura.set(scope["method"] in ("GET", "HEAD", "OPTIONS"))
        await self.app(scope, receive, send)
