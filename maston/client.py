"""The registry's HTTP API, over urllib."""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .manifest import NAME, ManifestError, version_key

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class ClientError(Exception):
    """A failed request; `status` is 0 if there was no HTTP answer."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would send the token on to wherever a redirect points."""

    def redirect_request(self, *args, **kwargs):
        return None


def check_url(url: str) -> str:
    """An http(s) URL that is safe to write into a .bazelrc, without its trailing slash."""
    if not re.fullmatch(r"https?://[A-Za-z0-9._~:/\[\]%-]+", url):
        raise ClientError(f"{url!r} isn't an http or https registry URL")
    return url.rstrip("/")


def check_package(name: str) -> str:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ClientError(f"{name!r} isn't a package name like scope/crate")
    return name


def check_version(version: str) -> str:
    try:
        version_key(version)
    except (ManifestError, TypeError):
        raise ClientError(f"{version!r} isn't a version like 1.2.3") from None
    return version


class Client:
    def __init__(self, registry: str, token: str | None = None):
        self.registry = check_url(registry)
        if token is not None and not re.fullmatch(r"[!-~]+", token):
            raise ClientError("the token has spaces or characters that a token can't have")
        self.token = token
        handlers = [_NoRedirect()]
        if urllib.parse.urlsplit(self.registry).hostname in LOCAL_HOSTS:
            handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)

    def _request(self, path: str, body: bytes | None = None, content_type: str = "") -> dict:
        request = urllib.request.Request(self.registry + path, data=body)
        if content_type:
            request.add_header("Content-Type", content_type)
        if body is not None and self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        try:
            with self._opener.open(request, timeout=120) as answer:
                text = answer.read()
        except urllib.error.HTTPError as e:
            raise ClientError(f"the registry answered {e.code}: {_error_of(e)}", e.code) from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
            reason = getattr(e, "reason", e)
            raise ClientError(f"can't reach the registry at {self.registry}: {reason}") from None
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ClientError(f"the registry's answer to {path} isn't a JSON object")
        return data

    def _list(self, path: str, key: str) -> list[dict]:
        items = self._request(path).get(key)
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise ClientError(f"the registry's answer to {path} has no list of {key}")
        return items

    def packages(self, query: str = "") -> list[dict]:
        return self._list("/api/v1/packages?" + urllib.parse.urlencode({"q": query}), "packages")

    def package(self, name: str) -> dict:
        scope, crate = check_package(name).split("/")
        data = self._request(f"/api/v1/packages/{scope}/{crate}")
        versions = data.get("versions")
        if not isinstance(versions, list) or not all(
            isinstance(v, dict) and "version" in v for v in versions
        ):
            raise ClientError(f"the registry's answer about {name} has no list of versions")
        for v in versions:
            check_version(v["version"])
        return data

    def latest_archive(self, name: str) -> bytes | None:
        """The archive of a package's newest version that isn't yanked, or None if there is no such package."""
        try:
            versions = self.package(name)["versions"]
        except ClientError as e:
            if e.status == 404:
                return None
            raise
        usable = [v for v in versions if not v.get("yanked")]
        if not usable:
            return None
        newest = max(usable, key=lambda v: version_key(v["version"]))
        try:
            with self._opener.open(f"{self.registry}/dl/{name.replace('/', '.')}/{newest['version']}.tar.gz", timeout=120) as answer:
                data = answer.read()
        except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
            raise ClientError(f"can't fetch {name} {newest['version']}: {getattr(e, 'reason', e)}") from None
        if hashlib.sha256(data).hexdigest() != newest.get("archive_sha256"):
            raise ClientError(f"{name} {newest['version']} isn't the archive that the registry lists")
        return data

    def publish(self, data: bytes) -> dict:
        return self._request("/api/v1/publish", data, "application/gzip")

    def theorems(self, query: str, kind: str = "", package: str = "", limit: int = 20) -> dict:
        arguments = {"q": query, "kind": kind, "package": package, "limit": limit}
        path = "/api/v1/theorems?" + urllib.parse.urlencode({k: v for k, v in arguments.items() if v})
        data = self._request(path)
        items = data.get("items")
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise ClientError("the registry's answer has no list of items")
        return data


def _error_of(error: urllib.error.HTTPError) -> str:
    """The `error` of a JSON answer, on one line."""
    try:
        message = json.loads(error.read())["error"]
    except (ValueError, KeyError, TypeError, OSError, http.client.HTTPException):
        message = error.reason
    return " ".join(str(message).split())
