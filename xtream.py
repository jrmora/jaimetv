import json
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from i18n import N_, Message


class CatalogError(Exception):
    """Error operativo seguro para mostrar sin exponer credenciales."""


ACTIONS = {
    "vod_categories": "get_vod_categories",
    "series_categories": "get_series_categories",
    "movies": "get_vod_streams",
    "series": "get_series",
}
CONFIG_PATH = Path(__file__).resolve().parent / "config.local.json"


class XtreamClient:
    def __init__(self, server_url, username, password):
        if not all(isinstance(value, str) and value.strip() for value in (server_url, username, password)):
            raise CatalogError(N_(
                "Completa server_url, username y password en config.local.json "
                "o configura XTREAM_SERVER_URL, XTREAM_USERNAME y XTREAM_PASSWORD."
            ))
        try:
            parts = urlsplit(server_url.strip())
            valid = (
                parts.scheme in {"http", "https"}
                and parts.hostname
                and parts.port != 0
                and not parts.username
                and not parts.password
                and not parts.query
                and not parts.fragment
            )
        except ValueError:
            valid = False
        if not valid:
            raise CatalogError(N_("XTREAM_SERVER_URL debe ser una URL HTTP(S) sin credenciales ni parámetros."))
        path = parts.path.rstrip("/")
        if path.endswith("/player_api.php"):
            path = path.removesuffix("/player_api.php")
        self.endpoint = urlunsplit(
            (parts.scheme, parts.netloc, path + "/player_api.php", "", "")
        )
        self.credentials = {"username": username, "password": password}
        self.session = requests.Session()
        retry = Retry(
            total=2,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            raise_on_status=False,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.mount("http://", HTTPAdapter(max_retries=retry))

    @classmethod
    def from_env(cls):
        fields = {
            "server_url": "XTREAM_SERVER_URL",
            "username": "XTREAM_USERNAME",
            "password": "XTREAM_PASSWORD",
        }
        config = {}
        if not all(env in os.environ for env in fields.values()):
            try:
                content = CONFIG_PATH.read_text(encoding="utf-8")
            except FileNotFoundError:
                content = None
            except OSError:
                raise CatalogError(N_("No se pudo leer config.local.json. Revisa los permisos.")) from None
            except UnicodeError:
                raise CatalogError(N_("config.local.json debe estar codificado en UTF-8.")) from None
            if content is not None:
                try:
                    config = json.loads(content)
                except ValueError:
                    raise CatalogError(N_("config.local.json no contiene JSON válido. Revisa comillas y comas.")) from None
                if not isinstance(config, dict) or any(
                    key not in fields or not isinstance(value, str)
                    for key, value in config.items()
                ):
                    raise CatalogError(N_(
                        "config.local.json debe ser un objeto con server_url, username y password como texto."
                    ))
        return cls(**{
            field: os.environ.get(env, config.get(field))
            for field, env in fields.items()
        })

    def fetch(self, action):
        try:
            with self.session.get(
                self.endpoint,
                params={**self.credentials, "action": action},
                timeout=(10, 120),
                allow_redirects=False,
            ) as response:
                if response.status_code != 200:
                    template = {
                        429: N_("{action}: la API respondió HTTP {status}. "
                                "Demasiadas peticiones; espera antes de volver a intentarlo."),
                        503: N_("{action}: la API respondió HTTP {status}. "
                                "Servicio no disponible en el proveedor; espera y vuelve a intentarlo."),
                    }.get(response.status_code, N_("{action}: la API respondió HTTP {status}."))
                    raise CatalogError(Message(template, action=action, status=response.status_code))
                payload = response.json()
        except ValueError:
            raise CatalogError(Message(N_("{action}: la API no devolvió JSON válido."), action=action)) from None
        except requests.exceptions.SSLError:
            raise CatalogError(Message(
                N_("{action}: fallo TLS. Comprueba el certificado y el protocolo HTTPS del servidor."), action=action
            )) from None
        except requests.Timeout:
            raise CatalogError(Message(
                N_("{action}: tiempo de espera agotado al conectar o leer la respuesta del servidor."), action=action
            )) from None
        except requests.RequestException:
            # Los errores de requests pueden incluir la URL con usuario y contraseña.
            raise CatalogError(Message(N_("{action}: fallo de conexión, TLS o tiempo de espera."), action=action)) from None
        if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
            raise CatalogError(Message(
                N_("{action}: se esperaba una lista de objetos; comprueba el acceso y las credenciales."), action=action
            ))
        return payload

    def download(self):
        return {table: self.fetch(action) for table, action in ACTIONS.items()}

    def close(self):
        self.session.close()
