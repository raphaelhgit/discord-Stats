#!/usr/bin/env python3
"""Accès unifié à un export Discord (dossier décompressé ou package.zip)."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Iterator


class PackageRoot:
    """Lit un export Discord depuis un dossier ou un fichier zip."""

    def __init__(
        self,
        *,
        directory: Path | None = None,
        zip_path: Path | None = None,
        zip_prefix: str = "",
    ) -> None:
        self._dir = directory
        self._zip_path = zip_path
        self._zip_prefix = zip_prefix.replace("\\", "/")
        if self._zip_prefix and not self._zip_prefix.endswith("/"):
            self._zip_prefix += "/"
        self._zf: zipfile.ZipFile | None = None
        self._names: set[str] = set()
        if zip_path is not None:
            self._zf = zipfile.ZipFile(zip_path, "r")
            self._names = set(self._zf.namelist())

    @property
    def source_label(self) -> str:
        if self._zip_path:
            return f"zip:{self._zip_path.name}"
        if self._dir:
            return f"dossier:{self._dir}"
        return "inconnu"

    @classmethod
    def open(cls, location: Path) -> PackageRoot:
        location = location.resolve()
        if location.is_file() and location.suffix.lower() == ".zip":
            return cls(zip_path=location, zip_prefix=cls._detect_zip_prefix(location))
        if location.is_dir():
            return cls(directory=location)
        raise FileNotFoundError(f"Source introuvable : {location}")

    @classmethod
    def open_default(cls, root_dir: Path) -> PackageRoot:
        """Cherche package.zip dans root_dir, sinon un export décompressé à la racine."""
        root_dir = root_dir.resolve()
        zip_path = root_dir / "package.zip"
        if zip_path.is_file():
            return cls.open(zip_path)
        if (root_dir / "Messages").is_dir() or (root_dir / "Compte").is_dir():
            return cls.open(root_dir)
        raise FileNotFoundError(
            f"Place ton export Discord sous forme de package.zip dans :\n  {root_dir}\n"
            f"(ou décompresse-le directement dans ce dossier)."
        )

    @staticmethod
    def _detect_zip_prefix(zip_path: Path) -> str:
        with zipfile.ZipFile(zip_path, "r") as zf:
            markers = (
                "Messages/index.json",
                "Messages\\index.json",
                "Compte/user.json",
                "Compte\\user.json",
                "Account/user.json",
            )
            for name in zf.namelist():
                normalized = name.replace("\\", "/")
                for marker in markers:
                    marker = marker.replace("\\", "/")
                    if normalized.endswith(marker):
                        return normalized[: -len(marker)]
        return ""

    def close(self) -> None:
        if self._zf is not None:
            self._zf.close()
            self._zf = None

    def __enter__(self) -> PackageRoot:
        return self

    def __exit__(self, *_args) -> None:
        self.close()

    def _full(self, rel: str) -> str:
        rel = rel.replace("\\", "/").lstrip("/")
        if self._dir is not None:
            return rel
        return self._zip_prefix + rel

    def _path(self, rel: str) -> Path:
        if self._dir is None:
            raise RuntimeError("Accès Path interdit en mode zip")
        return self._dir / rel.replace("\\", "/")

    def file_exists(self, rel: str) -> bool:
        if self._dir is not None:
            return self._path(rel).is_file()
        return self._full(rel) in self._names

    def is_dir(self, rel: str) -> bool:
        if self._dir is not None:
            return self._path(rel).is_dir()
        prefix = self._full(rel).rstrip("/") + "/"
        return any(n.startswith(prefix) and n != prefix for n in self._names)

    def load_json(self, rel: str):
        if self._dir is not None:
            with self._path(rel).open(encoding="utf-8") as f:
                return json.load(f)
        full = self._full(rel)
        with self._zf.open(full) as raw:
            return json.load(io.TextIOWrapper(raw, encoding="utf-8"))

    def iter_subdirs(self, rel: str) -> Iterator[str]:
        if self._dir is not None:
            base = self._path(rel)
            if not base.is_dir():
                return
            for entry in sorted(base.iterdir()):
                if entry.is_dir():
                    yield entry.name
            return

        prefix = self._full(rel).rstrip("/") + "/"
        seen: set[str] = set()
        for name in sorted(self._names):
            if not name.startswith(prefix):
                continue
            rest = name[len(prefix) :]
            if not rest:
                continue
            part = rest.replace("\\", "/").split("/")[0]
            if part and part not in seen:
                seen.add(part)
                yield part

    def iter_lines(self, rel: str) -> Iterator[str]:
        if self._dir is not None:
            with self._path(rel).open(encoding="utf-8") as f:
                yield from f
            return
        full = self._full(rel)
        with self._zf.open(full) as raw:
            yield from io.TextIOWrapper(raw, encoding="utf-8")

    def resolve_folder(self, *candidates: str) -> str | None:
        for name in candidates:
            if self.is_dir(name):
                return name
        return None

    @property
    def compte(self) -> str | None:
        return self.resolve_folder("Compte", "Account")

    @property
    def messages(self) -> str | None:
        return self.resolve_folder("Messages")

    @property
    def serveurs(self) -> str | None:
        return self.resolve_folder("Serveurs", "Servers")

    @property
    def activite(self) -> str | None:
        return self.resolve_folder("Activité", "Activity", "Activities")
