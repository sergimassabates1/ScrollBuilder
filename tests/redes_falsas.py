"""Una X y un LinkedIn de mentira: contestan como su documentación (23-12-2026)."""

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qs, urlsplit

from bandeja.redes import Respuesta


class RedesFalsas:
    def __init__(self) -> None:
        self.llamadas: list[tuple[str, str, dict[str, str], bytes]] = []
        self.publicados: list[dict[str, Any]] = []
        self.token = 0
        self.fallo: Respuesta | OSError | None = None  # al publicar
        self.renovar: Respuesta | None = None
        self.subida: OSError | None = None
        self.lectura: Respuesta | None = None

    def rutas(self) -> list[str]:
        return [f"{m} {urlsplit(u).path}" for m, u, _, _ in self.llamadas]

    def __call__(
        self, metodo: str, url: str, cabeceras: Mapping[str, str], cuerpo: bytes | None
    ) -> Respuesta:
        crudo = cuerpo or b""
        self.llamadas.append((metodo, url, dict(cabeceras), crudo))
        ruta = urlsplit(url).path

        def ok(d: Any, status: int = 200, **h: str) -> Respuesta:
            return Respuesta(
                status, {k.replace("_", "-"): v for k, v in h.items()}, json.dumps(d).encode()
            )

        if ruta in ("/2/oauth2/token", "/oauth/v2/accessToken"):
            if b"refresh_token" in crudo and self.renovar:
                return self.renovar
            self.token += 1
            x = ruta.startswith("/2/")
            t = {
                "access_token": f"TOKEN-{self.token}",
                "expires_in": 7200 if x else 5184000,
            }
            return ok(t | ({"refresh_token": f"REFRESCO-{self.token}"} if x else {}))
        if ruta == "/2/oauth2/revoke":
            return ok({"revoked": True})
        if ruta == "/2/users/me":
            return ok({"data": {"id": "7", "username": "marca", "name": "Marca"}})
        if ruta == "/2/users/7/tweets":
            if self.lectura:
                return self.lectura
            m = {"impression_count": 120, "like_count": 9, "reply_count": 2, "retweet_count": 3}
            return ok(
                {
                    "data": [
                        {"id": "1234567", "public_metrics": m | {"quote_count": 1}},
                        {"id": "7654321", "public_metrics": {"like_count": 4}},
                    ]
                }
            )
        if ruta == "/v2/userinfo":
            return ok({"sub": "abc", "name": "Ana Ruiz"})
        if ruta == "/rest/organizationAcls":
            return ok({"elements": [{"organization": "urn:li:organization:5"}]})
        if ruta == "/rest/organizations/5":
            return ok({"localizedName": "Marca SL"})
        if self.subida and ("media" in ruta or "videos" in ruta):
            raise self.subida
        if ruta == "/2/media/upload" and metodo == "POST":
            return ok({"data": {"id": "11"}})
        if ruta == "/2/media/upload/initialize":
            return ok({"data": {"id": "22"}})
        if ruta == "/2/media/upload/22/append":
            return ok({"data": {}})
        if ruta == "/2/media/upload/22/finalize":
            return ok(
                {
                    "data": {
                        "id": "22",
                        "processing_info": {"state": "pending", "check_after_secs": 1},
                    }
                }
            )
        if ruta == "/2/media/upload":
            assert parse_qs(urlsplit(url).query) == {"command": ["STATUS"], "media_id": ["22"]}
            return ok({"data": {"processing_info": {"state": "succeeded"}}})
        if ruta in ("/rest/images", "/rest/videos") and "initializeUpload" in url:
            pide = json.loads(crudo)["initializeUploadRequest"]
            if ruta == "/rest/images":
                return ok(
                    {
                        "value": {
                            "uploadUrl": "https://www.linkedin.com/dms/i",
                            "image": "urn:li:image:3",
                        }
                    }
                )
            fin, medio = pide["fileSizeBytes"] - 1, pide["fileSizeBytes"] // 2
            partes = [
                {
                    "uploadUrl": "https://www.linkedin.com/dms/1",
                    "firstByte": 0,
                    "lastByte": medio - 1,
                },
                {
                    "uploadUrl": "https://www.linkedin.com/dms/2",
                    "firstByte": medio,
                    "lastByte": fin,
                },
            ]
            return ok(
                {
                    "value": {
                        "video": "urn:li:video:4",
                        "uploadToken": "",
                        "uploadInstructions": partes,
                    }
                }
            )
        if ruta.startswith("/dms/"):
            return Respuesta(201, {"etag": f"e{ruta[-1]}"})
        if ruta == "/rest/videos":
            return ok({})
        if ruta.startswith("/rest/videos/"):
            return ok({"status": "AVAILABLE"})
        if ruta in ("/2/tweets", "/rest/posts"):
            if isinstance(self.fallo, OSError):
                raise self.fallo
            if self.fallo:
                return self.fallo
            self.publicados.append(json.loads(crudo))
            if ruta == "/2/tweets":
                return ok({"data": {"id": "99", "text": "x"}}, 201)
            return ok({}, 201, x_restli_id="urn:li:share:88")
        raise AssertionError(f"{metodo} {url}")
