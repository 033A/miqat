#!/usr/bin/env python3
"""Store-zip validator and packager for the Miqat Guard MV3 extension.

Builds deterministic, validated extension archives for:
- Chromium (Chrome Web Store / Edge Add-ons)
- Firefox (Mozilla Add-ons / AMO)

Stdlib-only; imports ``content_blocker`` lazily so arbitrary MV3 source trees
can also be validated and packaged independently.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from platform_utils import get_data_dir

DIST_DIR = get_data_dir() / "dist"
MIRROR_DIST_DIR = Path.home() / "projects" / "miqat" / "dist"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

_FIXED_ZIP_DATE_TIME = (2026, 1, 1, 0, 0, 0)
_EXCLUDED_NAMES = frozenset({"local_config.json", "__pycache__", ".DS_Store"})
_TEXT_EXTENSIONS = frozenset({".json", ".js", ".html", ".css", ".txt"})
_REQUIRED_ICONS = ("icons/icon16.png", "icons/icon48.png", "icons/icon128.png")
_FORBIDDEN_CDN_SUBSTRINGS = (
    "https://cdn.",
    "http://cdn.",
    "unpkg.com",
    "jsdelivr.net",
    "cdnjs.cloudflare.com",
    "fonts.googleapis.com",
)
_INLINE_EVENT_RE = re.compile(r"\bon[a-z]+\s*=", re.IGNORECASE)


def _import_content_blocker() -> tuple[Any, Any, Any, str]:
    """Lazily import extension helpers from ``content_blocker``."""
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    from content_blocker import (  # noqa: PLC0415
        X_GUARD_EXT_VERSION,
        X_GUARD_REQUIRED_FILES,
        build_x_guard_manifest,
        install_x_guard_extension,
    )

    return install_x_guard_extension, build_x_guard_manifest, X_GUARD_REQUIRED_FILES, X_GUARD_EXT_VERSION


class _StrictMV3HTMLParser(HTMLParser):
    """Verify MV3 CSP script rules inside an HTML document."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.errors: list[str] = []
        self._in_script = False
        self._script_index = 0
        self._current_script_has_src = False
        self._current_script_body: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        for attr_name, _attr_val in attrs:
            if attr_name and re.fullmatch(r"on[a-z]+", attr_name, re.IGNORECASE):
                self.errors.append(f"inline event attribute '{attr_name}' found on <{tag_lower}>")

        if tag_lower == "script":
            self._script_index += 1
            if self._in_script:
                self.errors.append(f"nested <script> tag (#{self._script_index}) is forbidden")
            self._in_script = True
            self._current_script_body = []
            src_values = [
                val.strip()
                for name, val in attrs
                if name.lower() == "src" and val is not None and val.strip()
            ]
            self._current_script_has_src = bool(src_values)
            if not self._current_script_has_src:
                self.errors.append(f"<script> tag (#{self._script_index}) is missing a non-empty src attribute")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() == "script":
            self._in_script = False
            self._current_script_has_src = False
            self._current_script_body = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._current_script_body.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_script:
            body = "".join(self._current_script_body).strip()
            if body:
                self.errors.append(f"<script> tag (#{self._script_index}) must have an empty body")
            self._in_script = False
            self._current_script_has_src = False
            self._current_script_body = []

    def close(self) -> None:
        super().close()
        if self._in_script:
            self.errors.append(f"unclosed <script> tag (#{self._script_index})")


def build_store_manifest(base_manifest: dict, target: str) -> dict:
    """Return a store-specific deep copy of ``base_manifest``.

    Args:
        base_manifest: Base MV3 manifest dictionary.
        target: Either ``"chromium"`` or ``"firefox"``.
    """
    manifest = copy.deepcopy(base_manifest)
    manifest.pop("update_url", None)

    if target == "chromium":
        manifest["background"] = {"service_worker": "background.js"}
        manifest.pop("browser_specific_settings", None)
        return manifest

    if target == "firefox":
        manifest["background"] = {"scripts": ["background.js"]}
        manifest["browser_specific_settings"] = {
            "gecko": {
                "id": "miqat-guard@033a.github.io",
                "strict_min_version": "121.0",
                "data_collection_permissions": {"required": ["none"]},
            }
        }
        return manifest

    raise ValueError(f"Unknown store target: {target!r} (expected 'chromium' or 'firefox')")


def validate_extension_dir(
    ext_dir: Path,
    forbidden_tokens: list[str] | None = None,
) -> None:
    """Validate an extension directory against store and security gates.

    Raises ``RuntimeError`` with a clear message if any validation gate fails.
    """
    root = Path(ext_dir)
    if not root.is_dir():
        raise RuntimeError(f"Extension directory does not exist: {root}")

    errors: list[str] = []
    files = sorted(p for p in root.rglob("*") if p.is_file())

    # 1. local_config.json must NOT exist anywhere in ext_dir.
    for path in files:
        if path.name == "local_config.json":
            rel = path.relative_to(root).as_posix()
            errors.append(f"Forbidden local config file present: {rel}")

    # 2. Forbidden tokens must not appear in any text file.
    active_tokens = [tok for tok in (forbidden_tokens or []) if isinstance(tok, str) and tok.strip()]
    if active_tokens:
        for path in files:
            if path.suffix.lower() not in _TEXT_EXTENSIONS:
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="ignore")
            except OSError as exc:
                rel = path.relative_to(root).as_posix()
                errors.append(f"Failed to read text file {rel}: {exc}")
                continue
            for idx, token in enumerate(active_tokens, start=1):
                if token in content:
                    rel = path.relative_to(root).as_posix()
                    errors.append(f"Forbidden secret token #{idx} found in {rel}")

    # 3. Every .js file must pass `node --check` (if node is available).
    node_bin = shutil.which("node")
    if node_bin:
        for path in files:
            if path.suffix.lower() != ".js":
                continue
            rel = path.relative_to(root).as_posix()
            proc = subprocess.run(
                [node_bin, "--check", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip().splitlines()
                summary = detail[0] if detail else f"exit code {proc.returncode}"
                errors.append(f"JavaScript syntax check failed for {rel}: {summary}")

    # 4. Every .html file must obey strict MV3 CSP.
    for path in files:
        if path.suffix.lower() != ".html":
            continue
        rel = path.relative_to(root).as_posix()
        try:
            html = path.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"Failed to read HTML file {rel}: {exc}")
            continue

        if _INLINE_EVENT_RE.search(html):
            errors.append(f"Inline event handler (on*=) forbidden in {rel}")

        html_lower = html.lower()
        for cdn in _FORBIDDEN_CDN_SUBSTRINGS:
            if cdn in html_lower:
                errors.append(f"External CDN URL '{cdn}' forbidden in {rel}")

        parser = _StrictMV3HTMLParser()
        parser.feed(html)
        parser.close()
        for msg in parser.errors:
            errors.append(f"CSP violation in {rel}: {msg}")

    # 5. Required PNG icons must exist and start with PNG_SIGNATURE.
    for icon_rel in _REQUIRED_ICONS:
        icon_path = root / icon_rel
        if not icon_path.is_file():
            errors.append(f"Missing required icon: {icon_rel}")
            continue
        try:
            with icon_path.open("rb") as fh:
                header = fh.read(len(PNG_SIGNATURE))
        except OSError as exc:
            errors.append(f"Failed to read icon {icon_rel}: {exc}")
            continue
        if header != PNG_SIGNATURE:
            errors.append(f"Invalid PNG signature in icon: {icon_rel}")

    # 6. manifest.json must exist and parse as valid JSON with manifest_version == 3.
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        errors.append("Missing required file: manifest.json")
    else:
        try:
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid manifest.json: {exc}")
        else:
            if not isinstance(manifest_data, dict):
                errors.append("manifest.json root value must be a JSON object")
            else:
                if manifest_data.get("manifest_version") != 3:
                    errors.append(
                        f"manifest.json must have manifest_version == 3, got {manifest_data.get('manifest_version')!r}"
                    )
                if "update_url" in manifest_data:
                    errors.append("Forbidden custom 'update_url' found in manifest.json")
                gecko_cfg = (
                    manifest_data.get("browser_specific_settings", {}).get("gecko", {})
                    if isinstance(manifest_data.get("browser_specific_settings"), dict)
                    else {}
                )
                if isinstance(gecko_cfg, dict) and "update_url" in gecko_cfg:
                    errors.append(
                        "Forbidden custom 'update_url' found in browser_specific_settings.gecko"
                    )

    if errors:
        joined = "\n- ".join(errors)
        raise RuntimeError(f"Extension validation failed:\n- {joined}")


def _copy_clean_tree(src_dir: Path, dst_dir: Path) -> None:
    """Recursively copy ``src_dir`` into ``dst_dir`` excluding local/junk files."""
    for entry in sorted(src_dir.iterdir(), key=lambda p: p.name):
        if entry.name in _EXCLUDED_NAMES:
            continue
        target = dst_dir / entry.name
        if entry.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            _copy_clean_tree(entry, target)
        elif entry.is_file():
            shutil.copy2(entry, target)


def _write_deterministic_zip(
    stage_dir: Path,
    manifest: dict,
    out_zip: Path,
) -> None:
    """Write a deterministic ZIP archive with POSIX arcnames and injected manifest."""
    entries: list[tuple[str, Path]] = []
    for path in stage_dir.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(stage_dir).parts
        if any(part in _EXCLUDED_NAMES for part in rel_parts):
            continue
        arcname = "/".join(rel_parts)
        entries.append((arcname, path))
    entries.sort(key=lambda item: item[0])

    manifest_bytes = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    fd, tmp_name = tempfile.mkstemp(prefix=f".{out_zip.stem}.", suffix=".tmp", dir=out_zip.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arcname, src_path in entries:
                info = zipfile.ZipInfo(filename=arcname, date_time=_FIXED_ZIP_DATE_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                if arcname == "manifest.json":
                    zf.writestr(info, manifest_bytes)
                else:
                    zf.writestr(info, src_path.read_bytes())
        os.replace(tmp_path, out_zip)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def package_all_stores(
    source_dir: Path | None = None,
    dist_dir: Path = DIST_DIR,
    mirror_dir: Path | None = MIRROR_DIST_DIR,
    forbidden_tokens: list[str] | None = None,
    mode: str = "hide_post",
) -> dict:
    """Stage, validate, and build Chromium and Firefox store ZIP archives.

    Returns ``{"chromium": Path, "firefox": Path, "version": str, "dist_dir": Path}``.
    """
    dist_path = Path(dist_dir)

    with tempfile.TemporaryDirectory(prefix="miqat_guard_pkg_") as tmp_dir:
        stage_dir = Path(tmp_dir) / "stage"
        stage_dir.mkdir(parents=True, exist_ok=True)

        ext_version_fallback = "2.1.0"
        if source_dir is not None and Path(source_dir).is_dir():
            _copy_clean_tree(Path(source_dir), stage_dir)
        else:
            (
                install_x_guard_extension,
                _build_x_guard_manifest,
                _required_files,
                ext_version_fallback,
            ) = _import_content_blocker()
            install_x_guard_extension(mode=mode, target_dir=stage_dir, local_bridge_token=None)

        validate_extension_dir(stage_dir, forbidden_tokens=forbidden_tokens)

        base_manifest = json.loads((stage_dir / "manifest.json").read_text(encoding="utf-8"))
        version = str(base_manifest.get("version") or ext_version_fallback).strip() or ext_version_fallback
        if "/" in version or "\\" in version or ".." in version:
            raise RuntimeError(f"Invalid extension version string: {version!r}")

        chromium_manifest = build_store_manifest(base_manifest, "chromium")
        firefox_manifest = build_store_manifest(base_manifest, "firefox")

        dist_path.mkdir(parents=True, exist_ok=True)
        chromium_zip = dist_path / f"miqat-guard-chromium-v{version}.zip"
        firefox_zip = dist_path / f"miqat-guard-firefox-v{version}.zip"

        _write_deterministic_zip(stage_dir, chromium_manifest, chromium_zip)
        _write_deterministic_zip(stage_dir, firefox_manifest, firefox_zip)

    if mirror_dir is not None:
        mirror_path = Path(mirror_dir)
        if mirror_path.parent.is_dir() and mirror_path.resolve() != dist_path.resolve():
            mirror_path.mkdir(parents=True, exist_ok=True)
            shutil.copy2(chromium_zip, mirror_path / chromium_zip.name)
            shutil.copy2(firefox_zip, mirror_path / firefox_zip.name)

    return {
        "chromium": chromium_zip,
        "firefox": firefox_zip,
        "version": version,
        "dist_dir": dist_path,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for building Miqat Guard store archives."""
    parser = argparse.ArgumentParser(
        description="Validate and package Miqat Guard for Chromium and Firefox stores.",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="Optional existing MV3 extension source directory.",
    )
    parser.add_argument(
        "--dist",
        type=Path,
        default=DIST_DIR,
        help=f"Output directory for packaged ZIP archives (default: {DIST_DIR}).",
    )
    parser.add_argument(
        "--no-mirror",
        action="store_true",
        help="Do not mirror built ZIP archives into MIRROR_DIST_DIR.",
    )
    parser.add_argument(
        "--mode",
        default="hide_post",
        help="Extension default mode when generating from content_blocker (default: hide_post).",
    )
    args = parser.parse_args(argv)

    try:
        result = package_all_stores(
            source_dir=args.source,
            dist_dir=args.dist,
            mirror_dir=None if args.no_mirror else MIRROR_DIST_DIR,
            mode=args.mode,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Built v{result['version']} store archives:")
    print(f"  Chromium: {result['chromium']}")
    print(f"  Firefox:  {result['firefox']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
