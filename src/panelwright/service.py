"""The service that makes pictures, in limn's own settings file.

The file is limn's, and its command and app read it too, so only what is asked for changes, and
comments stay. Keys and passwords go in and are never shown again, not even to the app's page."""

from __future__ import annotations

import io
import os
import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

import limn.core
import yaml
from limn.config import ConfigurationError, find_home_config, load_config, resolve_settings
from limn.providers import PROVIDERS, ProviderError
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

from .checks import ComicError
from .edit import new_yaml

SECRETS = ("api_key", "username", "password")
KINDS = ("swarmui", "openai-compatible", "openai", "gemini")  # limn has other names for two
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,59}")


def place() -> Path:
    return find_home_config() or Path.home() / ".limn.yaml"


def _read() -> CommentedMap:
    try:
        data = new_yaml().load(place().read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = None
    except (OSError, ValueError, YAMLError):
        raise ComicError(f"{place().name} in your home folder cannot be read") from None
    data = CommentedMap() if data is None else data
    services = data.get("providers") if isinstance(data, Mapping) else 0
    if not isinstance(data, Mapping) or not (services is None or isinstance(services, Mapping)):
        raise ComicError(f"{place().name} in your home folder is not laid out as limn expects")
    return data


def _write(data: CommentedMap) -> None:
    out = io.StringIO()
    new_yaml().dump(data, out)
    yaml.safe_load(out.getvalue())  # as limn will
    target = place().resolve()  # it may be a link to where somebody keeps such files
    draft = target.with_name(f"{target.name}.new")
    draft.unlink(missing_ok=True)
    # Only this person may read it, from the moment it exists. Windows ignores this, and there
    # the home folder's own permissions decide.
    kept_private = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(kept_private, "w", encoding="utf-8") as file:
        file.write(out.getvalue())
    os.replace(draft, target)


def _block(data: Mapping, name: str) -> Mapping:
    block = (data.get("providers") or {}).get(name)
    return block if isinstance(block, Mapping) else {}


def _value(data: Mapping, name: str, key: str) -> str:
    """A service's own value, or the one given for all of them."""
    block = _block(data, name)
    return str((block[key] if key in block else data.get(key)) or "")


def _kind(data: Mapping, name: str) -> str:
    return str(_block(data, name).get("type") or name).lower()


def _sign_in(data: Mapping, name: str) -> str:
    if _value(data, name, "username") or _value(data, name, "password"):
        return "password"
    return "key" if _value(data, name, "api_key") else "none"


def services() -> dict:
    """For the page: what there is, and whether there is a key, but never what it is."""
    data = _read()
    used = str(data.get("provider") or "")
    names = [str(n) for n in data.get("providers") or {}]
    names += [used] if used and used not in names else []
    return {
        "used": used,
        "services": [
            {
                "name": n,
                "kind": _kind(data, n),
                "address": _value(data, n, "base_url"),
                "model": _value(data, n, "model"),
                "sign_in": _sign_in(data, n),
                "username": _value(data, n, "username"),
            }
            for n in names
        ],
        "kinds": [{"kind": k, "refs": bool(PROVIDERS[k].supports_refs)} for k in KINDS],
    }


def use(name: str) -> None:
    data = _read()
    if name not in (data.get("providers") or {}):
        raise ComicError(f"there is no service '{name}'")
    data["provider"] = name
    _write(data)


def _server(address: str) -> tuple:
    try:
        parts = urlsplit(address)
        return parts.scheme, parts.hostname, parts.port
    except ValueError:
        return ("", None, None)


def _check_address(address: str, kind: str) -> str:
    address = address.strip().rstrip("/")
    if not address:
        if kind in ("swarmui", "openai-compatible"):
            raise ComicError("it needs an address, such as http://localhost:7801")
        return ""
    parts = urlsplit(address) if _server(address)[1] else None
    if parts is None or parts.scheme not in ("http", "https"):
        raise ComicError("the address should start with https:// or http://")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ComicError("the address should have no password, ? or # in it")
    return address


def save(
    name: str, kind: str, address: str, model: str, sign_in: str, username: str, secret: str
) -> str:
    """Change a service, or add one when `name` is empty. Returns its name.

    An empty `secret` keeps the one there is, unless the pictures would now come from another
    server, as a key is for one server alone."""
    if kind not in PROVIDERS or sign_in not in ("none", "key", "password"):
        raise ComicError("unknown kind of service")
    address, model, username = _check_address(address, kind), model.strip(), username.strip()
    secret = secret.strip()
    data = _read()
    if data.get("providers") is None:
        data["providers"] = CommentedMap()
    all_, new = data["providers"], not name
    if new:
        name, n = kind, 2
        while name in all_:
            name, n = f"{kind}-{n}", n + 1
    elif not NAME.fullmatch(name) or (name not in all_ and name != data.get("provider")):
        raise ComicError(f"there is no service '{name}'")
    moved = new or (
        _kind(data, name) != kind or _server(_value(data, name, "base_url")) != _server(address)
    )
    field = {"key": "api_key", "password": "password"}.get(sign_in)
    if field and not secret:
        # What this service has already, and only if it goes where it went before.
        secret = "" if moved else _value(data, name, field)
        if not secret:
            raise ComicError(
                "type the key or password again, as the address has changed"
                if not new and _sign_in(data, name) != "none" and moved
                else "type the key or password"
            )
    if sign_in == "password" and not username:
        raise ComicError("type the user name as well")
    if not isinstance(all_.get(name), Mapping):
        all_[name] = CommentedMap()
    block = all_[name]
    wanted = {"base_url": address, "model": model, "api_key": "", "username": "", "password": ""}
    if field:
        wanted[field] = secret
    if sign_in == "password":
        wanted["username"] = username
    if "type" in block or name.lower() != kind:
        block["type"] = kind
    for key, value in wanted.items():
        if value:
            block[key] = value
        elif data.get(key):
            block[key] = None  # or the one given for all services would be sent here
        else:
            block.pop(key, None)
    if not data.get("provider"):
        data["provider"] = name
    _write(data)
    return name


def models(name: str) -> list[str]:
    """Ask the service what it offers, which also shows whether it can be reached."""
    try:
        return limn.core.list_models(resolve_settings(load_config(), name))
    except (ConfigurationError, ProviderError, ValueError, OSError) as e:
        raise ComicError(f"it did not answer as it should: {e}") from None
    except Exception:  # an answer limn did not expect, as from a server of another kind
        raise ComicError(
            "it answered in a way limn does not understand. Check the kind of service, the "
            "address and the key"
        ) from None
