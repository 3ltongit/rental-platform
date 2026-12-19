"""Skedarët statikë me cache afatgjatë.

Shabllonet i referojnë me `static_url("css/app.css")` -> `/static/css/app.css?v=3f2a9c01`:
hash-i i përmbajtjes ndryshon sa herë ndryshon skedari, ndaj shfletuesi mund ta mbajë
një vit pa e rikontrolluar (`immutable`) dhe e merr të riun vetëm kur ndryshon URL-ja.
Pa `?v=` (p.sh. një lidhje e vjetër) cache-i është i shkurtër.
"""

import hashlib
import os
from pathlib import Path

from starlette.responses import Response
from starlette.staticfiles import PathLike, StaticFiles
from starlette.types import Scope

LONG_CACHE = "public, max-age=31536000, immutable"
SHORT_CACHE = "public, max-age=300"


class AssetVersions:
    """Hash-i i përmbajtjes për çdo skedar, i rillogaritur vetëm kur ndryshon skedari."""

    def __init__(self) -> None:
        self._cache: dict[Path, tuple[int, str]] = {}

    def url(self, prefix: str, root: Path, path: str) -> str:
        file = root / path
        try:
            mtime = file.stat().st_mtime_ns
        except OSError:  # p.sh. klienti s'ka theme.css: lidhja mbetet pa version
            return f"{prefix}/{path}"
        cached = self._cache.get(file)
        if cached is None or cached[0] != mtime:
            digest = hashlib.sha256(file.read_bytes()).hexdigest()[:10]
            cached = (mtime, digest)
            self._cache[file] = cached
        return f"{prefix}/{path}?v={cached[1]}"


class CachedStaticFiles(StaticFiles):
    """StaticFiles me Cache-Control: afatgjatë kur URL-ja ka version (ose emrat janë unikë)."""

    def __init__(self, *, directory: Path, immutable_names: bool = False) -> None:
        super().__init__(directory=directory)
        # Fotot e ngarkuara kanë emra uuid: një emër s'merr kurrë përmbajtje tjetër.
        self.immutable_names = immutable_names

    def file_response(
        self,
        full_path: PathLike,
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        versioned = b"v=" in scope.get("query_string", b"")
        response.headers["Cache-Control"] = (
            LONG_CACHE if versioned or self.immutable_names else SHORT_CACHE
        )
        return response
