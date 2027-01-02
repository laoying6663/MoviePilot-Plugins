"""元数据落盘：Emby/Jellyfin 兼容 NFO、2:3 封面裁切、中文角标与 extrafanart 剧照。

安全与边界：
- 只写调用方给定的目标目录内的相对文件名，拒绝 ``..``、绝对路径与符号链接目标；
- 原子写（同目录临时文件 + os.replace），不留下半截 NFO/图片；
- 只覆盖本模块写入并登记在 ``.avhelper-writer.json`` 的文件，未知同名文件默认跳过（可配置 fail），绝不删除文件；
- 图片下载复用同一 HttpClient（插件代理、https 白名单、限流/冷却与大小上限）。
"""
from __future__ import annotations

import errno
import hashlib
import io
import json
import logging
import os
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import numbers
from .config import POSTER_ANCHORS
from .http import HttpClient, host_allowed, safe_public_url
from .models import clean_line, clean_string_list, clean_text, scrub_secrets

logger = logging.getLogger("AVHelper.scraper.writer")

MANIFEST_NAME = ".avhelper-writer.json"
BADGE_TEXT = "中字"
BADGE_FONT_REL = Path("resources") / "fonts" / "fusion-pixel-12px-monospaced-zh_hans.ttf"
POSTER_RATIO = (2, 3)
DEFAULT_POSTER_WIDTH = 1000
DEFAULT_STILL_MAX_EDGE = 1920
IMAGE_MAX_BYTES = 25_000_000
MAX_IMAGE_PIXELS = 60_000_000
MAX_IMAGE_EDGE = 12_000

# 仅允许公开图床域名（https 公网校验仍由 http.safe_public_url 执行）。
IMAGE_ALLOWED_HOSTS = (
    "pics.dmm.co.jp",
    "*.dmm.co.jp",
    "*.jdbstatic.com",
    "*.javdb.com",
    "*.javbus.com",
    "*.r18.dev",
)

_DANGEROUS_ROOTS = {
    "/", "/config", "/app", "/media", "/mnt", "/data", "/moviepilot", "/usr", "/etc", "/var",
    "/bin", "/sbin", "/lib", "/lib64", "/boot", "/root", "/home", "/opt", "/srv", "/tmp",
    "/proc", "/sys", "/dev", "/run",
}
_ILLEGAL_NAME = re.compile(r"[<>:\"/\\|?*\x00-\x1f]")
_XML_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")

DEFAULT_WRITE_OPTIONS: Dict[str, Any] = {
    "write_nfo": True,
    "write_poster": True,
    "write_extrafanart": True,
    "badge_enabled": True,
    "poster_anchor": "smart",
    "max_stills": 20,
    "conflict_policy": "skip",
}


class WriterError(Exception):
    """落盘失败（错误文本可安全返回给 API，不含凭据）。"""


def default_font_path() -> Path:
    return Path(__file__).resolve().parent.parent / BADGE_FONT_REL


def _bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    if value in (0, 1):
        return bool(value)
    raise WriterError(f"{name} 必须是布尔值")


def normalize_write_options(raw: Any, *, base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """校验落盘选项；未知键忽略，类型不对抛 ``WriterError``。"""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise WriterError("落盘选项必须是 JSON 对象")
    data = dict(base or DEFAULT_WRITE_OPTIONS)
    data.update({key: value for key, value in raw.items() if key in DEFAULT_WRITE_OPTIONS})
    anchor = str(data.get("poster_anchor") or "smart").strip().lower()
    if anchor not in POSTER_ANCHORS:
        raise WriterError(f"poster_anchor 只支持 {' / '.join(POSTER_ANCHORS)}")
    try:
        max_stills = int(data.get("max_stills", 20))
        if isinstance(data.get("max_stills"), bool):
            raise ValueError
    except (TypeError, ValueError):
        raise WriterError("max_stills 必须是整数")
    if not 1 <= max_stills <= 100:
        raise WriterError("max_stills 必须在 1–100 之间")
    policy = str(data.get("conflict_policy") or "skip").strip().lower()
    if policy not in ("skip", "fail"):
        raise WriterError("conflict_policy 只支持 skip / fail")
    return {
        "write_nfo": _bool(data.get("write_nfo", True), "write_nfo"),
        "write_poster": _bool(data.get("write_poster", True), "write_poster"),
        "write_extrafanart": _bool(data.get("write_extrafanart", True), "write_extrafanart"),
        "badge_enabled": _bool(data.get("badge_enabled", True), "badge_enabled"),
        "poster_anchor": anchor,
        "max_stills": max_stills,
        "conflict_policy": policy,
    }


def writer_status() -> Dict[str, Any]:
    """供状态页展示的落盘能力快照（不加载 Pillow，不发起网络）。"""
    import importlib.util

    font = default_font_path()
    font_ok = font.is_file() and not font.is_symlink() and os.access(font, os.R_OK)
    return {
        "pillowAvailable": importlib.util.find_spec("PIL") is not None,
        "fontAvailable": bool(font_ok),
        "fontFile": font.name,
        "fontLicense": "OFL-1.1",
        "fontSource": "Fusion Pixel Font 12px monospaced zh_hans (2026.10.25)",
        "badgeText": BADGE_TEXT,
        "posterRatio": "2:3",
        "nfoFormat": "Emby/Jellyfin compatible movie NFO",
    }


def _xml_safe(value: Any) -> str:
    return _XML_ILLEGAL.sub("", str(value or ""))


def _add(parent: ET.Element, tag: str, text: Any) -> Optional[ET.Element]:
    value = _xml_safe(text).strip()
    if not value:
        return None
    child = ET.SubElement(parent, tag)
    child.text = value
    return child


def build_nfo(meta: Dict[str, Any], *, poster_name: str = "",
              extrafanart_names: Iterable[str] = (),
              uniqueid: str = "", uniqueid_type: str = "") -> bytes:
    """生成通用 movie NFO（UTF-8、标准 XML 转义），返回完整字节。"""
    if not isinstance(meta, dict):
        raise WriterError("元数据无效")
    number = clean_line(meta.get("number"), 64)
    if not number:
        raise WriterError("缺少番号，无法生成 NFO")
    title = clean_line(meta.get("title"), 300) or number
    original = clean_line(meta.get("title_ja") or meta.get("title_en") or "", 300)
    plot = clean_text(meta.get("plot") or meta.get("plot_zh") or meta.get("plot_ja") or "", 4000)
    release = numbers.normalize_release_date(meta.get("release_date"))
    year = release[:4] if release else ""
    runtime = numbers.runtime_minutes(meta.get("runtime_min"))
    studio = clean_line(meta.get("studio"), 200)
    label = clean_line(meta.get("label"), 200)
    series = clean_line(meta.get("series"), 200)
    director = clean_line(meta.get("director"), 200)
    tags = clean_string_list(meta.get("tags"), limit=80, item_limit=120)
    actors = clean_string_list(meta.get("actors"), limit=80, item_limit=120)

    root = ET.Element("movie")
    _add(root, "title", title)
    if uniqueid:
        node = ET.SubElement(root, "uniqueid", {"type": clean_line(uniqueid_type, 64) or "javdb", "default": "true"})
        node.text = _xml_safe(clean_line(uniqueid, 128))
    if original and original != title:
        _add(root, "originaltitle", original)
    _add(root, "sorttitle", title)
    if plot:
        _add(root, "plot", plot)
        _add(root, "outline", plot)
    if release:
        _add(root, "releasedate", release)
        _add(root, "premiered", release)
    if year:
        _add(root, "year", year)
    if runtime:
        _add(root, "runtime", str(runtime))
    if studio:
        _add(root, "studio", studio)
    if label:
        _add(root, "label", label)
    if series:
        _add(root, "series", series)
        set_node = ET.SubElement(root, "set")
        _add(set_node, "name", series)
    if director:
        _add(root, "director", director)
    for tag in tags:
        _add(root, "genre", tag)
    for tag in tags:
        _add(root, "tag", tag)
    for index, actor in enumerate(actors, 1):
        node = ET.SubElement(root, "actor")
        _add(node, "name", actor)
        _add(node, "type", "Actor")
        _add(node, "order", str(index))
    if poster_name:
        thumb = ET.SubElement(root, "thumb", {"aspect": "poster"})
        thumb.text = _xml_safe(poster_name)
    stills = [str(name) for name in extrafanart_names if str(name)]
    if stills:
        fanart = ET.SubElement(root, "fanart")
        for name in stills:
            thumb = ET.SubElement(fanart, "thumb")
            thumb.text = _xml_safe(name)
    try:
        ET.indent(root, space="  ")
    except AttributeError:  # pragma: no cover - Python < 3.9
        pass
    body = ET.tostring(root, encoding="utf-8", xml_declaration=False)
    data = b'<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n' + body + b"\n"
    try:
        ET.fromstring(data)
    except ET.ParseError as error:
        raise WriterError(f"NFO XML 校验失败：{error}")
    return data


def _pil():
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as error:  # pragma: no cover - 宿主缺 Pillow 时
        raise WriterError("pillow_unavailable") from error
    return Image, ImageDraw, ImageFont


def _open_rgb(blob: bytes):
    """解码并做尺寸/像素安全限制，透明图铺白底，返回 RGB Image。"""
    Image, _ImageDraw, _ImageFont = _pil()
    try:
        with Image.open(io.BytesIO(blob)) as opened:
            width, height = opened.size
            if width < 8 or height < 8:
                raise WriterError("image_too_small")
            if width > MAX_IMAGE_EDGE or height > MAX_IMAGE_EDGE or width * height > MAX_IMAGE_PIXELS:
                raise WriterError("image_dimensions_too_large")
            opened.load()
            if opened.mode in ("RGBA", "LA") or (opened.mode == "P" and "transparency" in opened.info):
                rgba = opened.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.split()[-1])
                return background
            return opened.convert("RGB")
    except WriterError:
        raise
    except Exception as error:
        raise WriterError(f"image_decode_failed:{type(error).__name__}")


def crop_poster(image: Any, *, anchor: str = "smart", max_width: int = DEFAULT_POSTER_WIDTH):
    """裁切为精确 2:3 的封面；智能锚点对宽幅双拼封面（如 DMM 包装图）取右侧正面。"""
    Image, _ImageDraw, _ImageFont = _pil()
    if anchor not in POSTER_ANCHORS:
        anchor = "smart"
    width, height = image.size
    if width < 2 or height < 2:
        raise WriterError("image_too_small")
    if width * 3 > height * 2:
        new_w = max(2, int(round(height * 2 / 3)))
        if new_w > width:
            new_w = width
        if anchor == "right":
            x0 = width - new_w
        elif anchor == "left":
            x0 = 0
        elif anchor == "center":
            x0 = (width - new_w) // 2
        else:  # smart：宽幅包装图取右侧正面，其他居中
            x0 = width - new_w if width >= height * 1.35 else (width - new_w) // 2
        cropped = image.crop((x0, 0, x0 + new_w, height))
    else:
        new_h = max(2, int(round(width * 3 / 2)))
        if new_h > height:
            new_h = height
        y0 = (height - new_h) // 2
        cropped = image.crop((0, y0, width, y0 + new_h))
    cw, ch = cropped.size
    out_w = max(2, min(int(max_width), cw))
    out_w = (out_w // 2) * 2
    out_h = out_w * 3 // 2
    if (cw, ch) != (out_w, out_h):
        resample = getattr(Image.Resampling, "LANCZOS", Image.LANCZOS)
        cropped = cropped.resize((out_w, out_h), resample)
    if cropped.size != (out_w, out_h) or out_w * 3 != out_h * 2:
        raise WriterError("poster_ratio_invalid")
    return cropped


def _encode_jpeg(image: Any, quality: int = 92) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=int(quality), optimize=True)
    return buffer.getvalue()


def _render_badge(image: Any, *, text: str = BADGE_TEXT, font_path: Optional[Path] = None):
    """返回 ``(image, applied, reason)``；字体缺失/不可用时保持原图不画字。"""
    Image, ImageDraw, ImageFont = _pil()
    path = Path(font_path) if font_path is not None else default_font_path()
    if not path.is_file() or not os.access(path, os.R_OK):
        return image, False, "font_missing"
    try:
        width = image.width
        # 原生 12px 像素字体：按 2 倍以上整数倍放大保持清晰
        multiple = max(2, int(round(width * 0.09 / 12)))
        font_size = multiple * 12
        font = ImageFont.truetype(str(path), font_size)
        probe = font.getmask(text)
        if probe.getbbox() is None:
            return image, False, "font_no_glyph"
        margin = max(12, round(width * 0.03))
        padding_x = max(10, round(font_size * 0.24))
        padding_y = max(8, round(font_size * 0.16))
        probe_draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        bbox = probe_draw.textbbox((0, 0), text, font=font)
        text_w, text_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        badge_w, badge_h = text_w + padding_x * 2, text_h + padding_y * 2
        x1, y1 = margin, margin
        x2, y2 = x1 + badge_w, y1 + badge_h
        radius = max(6, font_size // 5)
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle((x1, y1, x2, y2), radius=radius, fill=(18, 22, 32, 210))
        draw.text((x1 + padding_x - bbox[0], y1 + padding_y - bbox[1]), text, font=font,
                  fill=(255, 255, 255, 255))
        return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB"), True, ""
    except Exception as error:
        logger.warning("AVHelper scraper 角标绘制失败：%s", scrub_secrets(type(error).__name__))
        return image, False, "font_render_failed"


def _normalize_still(blob: bytes, *, max_edge: int = DEFAULT_STILL_MAX_EDGE, quality: int = 88):
    Image, _ImageDraw, _ImageFont = _pil()
    image = _open_rgb(blob)
    if max(image.size) > max_edge:
        resample = getattr(Image.Resampling, "LANCZOS", Image.LANCZOS)
        image = image.copy()
        image.thumbnail((max_edge, max_edge), resample)
    return _encode_jpeg(image, quality)


def _atomic_write(path: Path, data: bytes, *, exclusive: bool = False,
                  expected_hashes: Optional[Iterable[str]] = None) -> None:
    """原子写文件。

    - ``exclusive=True``（原先不存在的目标）：用临时文件 + 排他硬链接挂名，下载图片期间
      并发出现的同名文件不会被覆盖；文件系统不支持硬链接时退回 ``O_EXCL`` 排他创建。
    - ``expected_hashes``（原先已归属本插件的目标）：替换前重新计算目标内容哈希，已被
      外部改写则拒绝覆盖（``WriterError("conflict")``）。
    - 两者都不传（归属清单自身）：沿用同目录临时文件 + ``os.replace``。
    """
    expected = {str(item) for item in (expected_hashes or []) if item}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise WriterError("target_symlink")
        if exclusive and _exists(path):
            raise WriterError("conflict")
        if expected:
            if path.is_symlink() or not path.is_file():
                raise WriterError("conflict")
            if _file_sha256(path) not in expected:
                raise WriterError("conflict")
        fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            if exclusive:
                try:
                    os.link(temp_name, path)
                    os.unlink(temp_name)
                    return
                except FileExistsError:
                    raise WriterError("conflict")
                except OSError as error:
                    unsupported = {
                        errno.EPERM, errno.EACCES, errno.EINVAL,
                        getattr(errno, "ENOTSUP", errno.EINVAL),
                        getattr(errno, "EOPNOTSUPP", errno.EINVAL),
                    }
                    if getattr(error, "errno", None) not in unsupported:
                        raise
                    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                    try:
                        out_fd = os.open(str(path), flags, 0o600)
                    except FileExistsError:
                        raise WriterError("conflict")
                    try:
                        view = memoryview(data)
                        while view:
                            written = os.write(out_fd, view)
                            if written <= 0:
                                raise OSError("write_failed")
                            view = view[written:]
                        os.fsync(out_fd)
                    except Exception:
                        # 只清理仍指向本函数排他创建的 inode 的目标，绝不删并发替换的文件。
                        try:
                            fail_stat = os.fstat(out_fd)
                            os.close(out_fd)
                            current = os.lstat(path)
                            if (current.st_dev, current.st_ino) == (fail_stat.st_dev, fail_stat.st_ino):
                                os.unlink(path)
                        except OSError:
                            pass
                        raise
                    os.close(out_fd)
                    os.unlink(temp_name)
                    return
            if expected:
                if path.is_symlink() or not path.is_file():
                    raise WriterError("conflict")
                if _file_sha256(path) not in expected:
                    raise WriterError("conflict")
            if path.is_symlink():
                raise WriterError("target_symlink")
            os.replace(temp_name, path)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
    except WriterError:
        raise
    except Exception as error:
        raise WriterError(scrub_secrets(f"write_failed:{type(error).__name__}"))


def _root_key(path: Path) -> str:
    text = str(path).replace("\\", "/")
    text = re.sub(r"^[A-Za-z]:", "", text)
    text = re.sub(r"/+", "/", text)
    return text.rstrip("/") or "/"


def validate_target_dir(directory: Any, *, create: bool = True) -> Path:
    """校验目标目录：绝对路径、无 ..、非系统/公共根、非符号链接。"""
    text = str(directory or "").strip()
    if not text:
        raise WriterError("target_dir_required")
    path = Path(text).expanduser()
    if not path.is_absolute() or ".." in path.parts:
        raise WriterError("target_dir_must_be_absolute")
    if _root_key(path) in _DANGEROUS_ROOTS or path == Path(path.anchor):
        raise WriterError("target_dir_dangerous")
    if path.exists() or path.is_symlink():
        if path.is_symlink():
            raise WriterError("target_dir_symlink")
        if not path.is_dir():
            raise WriterError("target_dir_not_directory")
    elif create:
        path.mkdir(parents=True, exist_ok=True)
        if path.is_symlink() or not path.is_dir():
            raise WriterError("target_dir_not_directory")
    return path


def safe_component(value: Any, *, fallback: str = "item", limit: int = 120) -> str:
    """单段安全文件名：去非法字符/控制字符/首尾点空格，避开 Windows 保留名。"""
    text = str(value or "").strip()
    text = _ILLEGAL_NAME.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text or text in (".", ".."):
        text = fallback
    if text.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                        *(f"LPT{i}" for i in range(1, 10))}:
        text = "_" + text
    return text[:limit].rstrip(" .") or fallback


def _safe_stem(value: Any, number: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return safe_component(number, fallback="movie")
    if any(sep in raw for sep in ("/", "\\")) or raw in (".", ".."):
        raise WriterError("stem_invalid")
    sanitized = safe_component(raw, fallback="")
    if not sanitized:
        raise WriterError("stem_invalid")
    return sanitized


def _manifest_path(movie_dir: Path) -> Path:
    return movie_dir / MANIFEST_NAME


def _validate_rel(name: str) -> str:
    text = str(name or "").replace("\\", "/").strip()
    pure = PurePosixPath(text)
    if not text or pure.is_absolute() or ".." in pure.parts or "." in pure.parts:
        raise WriterError("invalid_relative_path")
    if text == MANIFEST_NAME:
        raise WriterError("invalid_relative_path")
    return pure.as_posix()


def _load_owned(movie_dir: Path) -> Tuple[List[str], Dict[str, str], Dict[str, str]]:
    """读取归属清单，返回 ``(files, hashes, claimed)``；旧版无哈希清单按「列名即拥有」兼容。"""
    manifest = _manifest_path(movie_dir)
    if manifest.is_symlink():
        raise WriterError("manifest_symlink")
    if not manifest.is_file():
        return [], {}, {}
    try:
        if manifest.stat().st_size > 1_000_000:
            return [], {}, {}
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except Exception:
        return [], {}, {}
    if not isinstance(data, dict):
        return [], {}, {}
    files = data.get("files")
    out: List[str] = []
    if isinstance(files, list):
        for item in files:
            try:
                rel = _validate_rel(item)
            except WriterError:
                continue
            if rel not in out:
                out.append(rel)
    valid = set(out)

    def clean_map(raw: Any) -> Dict[str, str]:
        result: Dict[str, str] = {}
        if not isinstance(raw, dict):
            return result
        for key, value in raw.items():
            try:
                rel = _validate_rel(key)
            except WriterError:
                continue
            digest = str(value or "").strip().lower()
            if rel in valid and re.fullmatch(r"[0-9a-f]{64}", digest):
                result[rel] = digest
        return result

    return out, clean_map(data.get("hashes")), clean_map(data.get("claimed"))


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _data_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _save_manifest(movie_dir: Path, owned: Iterable[str], number: str,
                   hashes: Optional[Dict[str, str]] = None,
                   claimed: Optional[Dict[str, str]] = None) -> None:
    clean = sorted({_validate_rel(item) for item in owned})
    allowed = set(clean)

    def clean_map(raw: Optional[Dict[str, str]]) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for key, value in (raw or {}).items():
            rel = str(key or "")
            digest = str(value or "").strip().lower()
            if rel in allowed and re.fullmatch(r"[0-9a-f]{64}", digest):
                out[rel] = digest
        return out

    data = {
        "version": 3,
        "generator": "AVHelper scraper.writer",
        "number": str(number or ""),
        "files": clean,
        "hashes": clean_map(hashes),
        "claimed": clean_map(claimed),
    }
    _atomic_write(_manifest_path(movie_dir), json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


def _owned_file_matches(path: Path, rel: str, owned_set: set, hashes: Dict[str, str],
                        claimed: Dict[str, str]) -> bool:
    """已有同名文件是否确属本插件：新版按内容哈希（已提交或已预登记）判定，旧版清单按列名兼容。"""
    if rel not in owned_set:
        return False
    candidates = {value for value in (hashes.get(rel), claimed.get(rel)) if value}
    if not candidates:
        return True
    try:
        return _file_sha256(path) in candidates
    except OSError:
        return False


def _claim_file(movie_dir: Path, rel: str, data: bytes, owned: List[str], owned_set: set,
                hashes: Dict[str, str], claimed: Dict[str, str], number: str) -> None:
    """写目标文件之前先把「文件 + 新内容哈希」登记到清单（进程中断后重试仍认作本插件拥有）。"""
    rel = _validate_rel(rel)
    digest = _data_sha256(data)
    new_claimed = dict(claimed)
    new_claimed[rel] = digest
    new_owned = list(owned)
    if rel not in owned_set:
        new_owned.append(rel)
    _save_manifest(movie_dir, new_owned, number, hashes, new_claimed)
    if rel not in owned_set:
        owned_set.add(rel)
        owned.append(rel)
    claimed[rel] = digest


def _commit_file(movie_dir: Path, rel: str, owned: List[str], owned_set: set,
                 hashes: Dict[str, str], claimed: Dict[str, str], number: str) -> bool:
    """文件原子写出成功后把预登记哈希转正；保存失败时保留 claimed（仍可恢复归属）。"""
    digest = claimed.get(rel) or hashes.get(rel)
    if not digest:
        return True
    new_hashes = dict(hashes)
    new_hashes[rel] = digest
    new_claimed = dict(claimed)
    new_claimed.pop(rel, None)
    try:
        _save_manifest(movie_dir, owned, number, new_hashes, new_claimed)
    except WriterError:
        return False
    hashes.clear()
    hashes.update(new_hashes)
    claimed.clear()
    claimed.update(new_claimed)
    return True


def _exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _badge_needed(meta: Dict[str, Any]) -> bool:
    badge = meta.get("badge") if isinstance(meta.get("badge"), dict) else {}
    return bool(
        badge.get("is_zh_sub")
        or meta.get("is_zh_sub")
        or numbers.zh_sub_from_tags(meta.get("tags"), meta.get("title") or "")
    )


class MetadataWriter:
    """元数据落盘器；HttpClient 由调用方注入（代理/限流/白名单共用）。"""

    def __init__(self, http_client: HttpClient, *, font_path: Optional[Path] = None,
                 image_allowed_hosts: Optional[Iterable[str]] = None):
        self.http_client = http_client
        self.font_path = Path(font_path) if font_path is not None else default_font_path()
        self.image_allowed_hosts = tuple(image_allowed_hosts or IMAGE_ALLOWED_HOSTS)

    def _fetch(self, url: Any) -> bytes:
        text = str(url or "").strip()
        if not text:
            raise WriterError("missing_image_url")
        if not safe_public_url(text, self.image_allowed_hosts):
            raise WriterError("image_url_not_allowed")
        result = self.http_client.get(
            text,
            allowed_hosts=self.image_allowed_hosts,
            headers={"Accept": "image/avif,image/webp,image/*,*/*;q=0.5"},
            max_bytes=IMAGE_MAX_BYTES,
            timeout=max(15.0, float(getattr(self.http_client, "timeout", 15) or 15)),
        )
        if result.error:
            raise WriterError(f"image_fetch_failed:{scrub_secrets(result.error)[:120]}")
        if result.status < 200 or result.status >= 300:
            raise WriterError(f"image_http:{int(result.status)}")
        if not result.content:
            raise WriterError("empty_image")
        return result.content

    def write(self, meta: Dict[str, Any], target_dir: Any, *, video_path: Any = None,
              stem: Any = None, options: Any = None) -> Dict[str, Any]:
        opts = normalize_write_options(options)
        if not isinstance(meta, dict):
            return {"success": False, "error": "invalid_meta", "message": "元数据无效"}
        parsed = numbers.parse_number(meta.get("number"))
        if not parsed.matched:
            return {"success": False, "error": "invalid_meta", "message": "元数据缺少可识别的番号"}
        number = parsed.display_number
        if video_path is not None:
            video = Path(video_path)
            stem_value = stem if stem is not None else video.stem
        else:
            stem_value = stem if stem is not None else number
        try:
            stem_text = _safe_stem(stem_value, number)
            movie_dir = validate_target_dir(target_dir, create=False)
        except WriterError as error:
            return {"success": False, "error": str(error), "message": "目标目录或文件名校验失败"}

        # 读取归属清单（清单符号链接直接拒绝，避免读写到别处）。
        try:
            owned, owned_hashes, owned_claimed = _load_owned(movie_dir) if movie_dir.exists() else ([], {}, {})
        except WriterError as error:
            return {"success": False, "error": str(error), "message": "落盘归属清单不可用"}
        owned_set = set(owned)

        nfo_name = f"{stem_text}.nfo"
        poster_names = ["poster.jpg", f"{stem_text}-poster.jpg"] if stem_text != "poster" else ["poster.jpg"]
        cover = clean_line(meta.get("cover"), 1000)
        stills_source = [str(item) for item in (meta.get("stills") or []) if str(item)]
        stills_plan = stills_source[: opts["max_stills"]] if (opts["write_extrafanart"] and stills_source) else []
        stills_targets = [f"extrafanart/fanart{index}.jpg" for index in range(1, len(stills_plan) + 1)]

        planned: List[str] = []
        if opts["write_nfo"]:
            planned.append(nfo_name)
        if opts["write_poster"] and cover:
            planned.extend(poster_names)
        planned.extend(stills_targets)

        conflicts: List[Dict[str, str]] = []
        conflict_set = set()
        existing_expected: Dict[str, Optional[str]] = {}
        for rel in planned:
            path = movie_dir / PurePosixPath(rel)
            if not _exists(path):
                existing_expected[rel] = None
                continue
            if path.is_symlink():
                conflicts.append({"path": rel, "reason": "symlink"})
                conflict_set.add(rel)
            elif path.is_dir():
                conflicts.append({"path": rel, "reason": "is_directory"})
                conflict_set.add(rel)
            elif not _owned_file_matches(path, rel, owned_set, owned_hashes, owned_claimed):
                conflicts.append({"path": rel, "reason": "exists_not_owned"})
                conflict_set.add(rel)
            else:
                try:
                    existing_expected[rel] = _file_sha256(path)
                except OSError:
                    conflicts.append({"path": rel, "reason": "unreadable"})
                    conflict_set.add(rel)
        if opts["write_extrafanart"] and stills_targets:
            extra_dir = movie_dir / "extrafanart"
            if _exists(extra_dir) and (extra_dir.is_symlink() or not extra_dir.is_dir()):
                reason = "symlink" if extra_dir.is_symlink() else "not_a_directory"
                conflicts.append({"path": "extrafanart", "reason": reason})
                for rel in stills_targets:
                    conflict_set.add(rel)

        if opts["conflict_policy"] == "fail" and conflicts:
            return {
                "success": False, "error": "conflict", "message": "目标目录存在非本插件拥有的同名文件",
                "number": number, "dir": str(movie_dir), "stem": stem_text,
                "conflicts": conflicts, "written": [], "skipped": [], "errors": [],
                "files": {"nfo": "", "poster": "", "posterAlt": "", "extrafanart": []},
                "partial": True,
                "badge": {"applied": False, "skipped": False, "reason": ""},
                "stills": {"total": len(stills_plan), "ok": 0, "failed": 0},
            }

        try:
            movie_dir = validate_target_dir(movie_dir, create=True)
        except WriterError as error:
            return {"success": False, "error": str(error), "message": "无法创建目标目录"}

        written: List[str] = []
        errors: List[str] = []
        warnings: List[str] = []
        files_result: Dict[str, Any] = {"nfo": "", "poster": "", "posterAlt": "", "extrafanart": []}
        badge_state = {"applied": False, "skipped": False, "reason": ""}
        stills_ok = 0
        stills_failed = 0
        stills_names_written: List[str] = []

        def write_planned(rel: str, data: bytes):
            """预登记哈希 -> 按预检状态条件写入（新文件排他 / 已归属文件替换前复核哈希）-> 提交。

            返回 ``("ok"|"conflict"|"manifest"|"error", detail)``；并发出现的文件只记冲突，
            绝不覆盖。
            """
            expected = existing_expected.get(rel)
            try:
                _claim_file(movie_dir, rel, data, owned, owned_set, owned_hashes, owned_claimed, number)
            except WriterError as error:
                return "manifest", error
            try:
                if expected is None:
                    _atomic_write(movie_dir / PurePosixPath(rel), data, exclusive=True)
                else:
                    _atomic_write(movie_dir / PurePosixPath(rel), data, expected_hashes={expected})
            except WriterError as error:
                if str(error) == "conflict":
                    if not any(item.get("path") == rel for item in conflicts):
                        conflicts.append({"path": rel, "reason": "changed_during_write"})
                    conflict_set.add(rel)
                    return "conflict", None
                return "error", error
            if not _commit_file(movie_dir, rel, owned, owned_set, owned_hashes, owned_claimed, number):
                warnings.append("manifest_commit_failed")
            if rel not in written:
                written.append(rel)
            return "ok", None

        # 1) 封面：下载 → 2:3 裁切 → 可选中文角标
        poster_bytes: Optional[bytes] = None
        if opts["write_poster"] and cover:
            targets = [name for name in poster_names if name not in conflict_set]
            if not targets:
                warnings.append("poster_conflict_skipped")
            else:
                try:
                    raw = self._fetch(cover)
                    image = _open_rgb(raw)
                    image = crop_poster(image, anchor=opts["poster_anchor"])
                    needs_badge = bool(opts["badge_enabled"] and _badge_needed(meta))
                    if needs_badge:
                        image, applied, reason = _render_badge(image, font_path=self.font_path)
                        badge_state = {"applied": bool(applied), "skipped": not applied, "reason": reason}
                        if not applied:
                            warnings.append(f"badge_skipped:{reason}")
                            logger.warning("AVHelper scraper 封面角标跳过（%s）：%s", number, reason)
                    poster_bytes = _encode_jpeg(image, 92)
                    poster_written: List[str] = []
                    for rel in targets:
                        status, error = write_planned(rel, poster_bytes)
                        if status == "ok":
                            poster_written.append(rel)
                        elif status == "manifest":
                            errors.append(f"manifest:{error}")
                            warnings.append("manifest_save_failed")
                        elif status == "error":
                            errors.append(f"poster:{error}")
                    files_result["poster"] = "poster.jpg" if "poster.jpg" in poster_written else ""
                    alt = f"{stem_text}-poster.jpg"
                    files_result["posterAlt"] = alt if alt in poster_written else ""
                except WriterError as error:
                    errors.append(f"poster:{error}")
                except Exception as error:
                    errors.append(f"poster:{type(error).__name__}")
        elif opts["write_poster"] and not cover:
            warnings.append("no_cover")

        # 2) 剧照：逐张下载，失败不阻断其余
        if opts["write_extrafanart"] and stills_plan:
            direct_ok = True
            if "extrafanart" in conflict_set:
                direct_ok = False
            elif not (movie_dir / "extrafanart").exists():
                try:
                    validate_target_dir(movie_dir, create=True)
                    (movie_dir / "extrafanart").mkdir(exist_ok=True)
                except Exception:
                    direct_ok = False
            for index, url in enumerate(stills_plan, 1):
                rel = f"extrafanart/fanart{index}.jpg"
                if not direct_ok or rel in conflict_set:
                    stills_failed += 1
                    continue
                try:
                    raw = self._fetch(url)
                    data = _normalize_still(raw)
                    status, error = write_planned(rel, data)
                    if status == "ok":
                        stills_names_written.append(rel)
                        stills_ok += 1
                    elif status == "conflict":
                        stills_failed += 1
                    elif status == "manifest":
                        stills_failed += 1
                        errors.append(f"still:{index}:manifest:{error}")
                    else:
                        stills_failed += 1
                        errors.append(f"still:{index}:{error}")
                except WriterError as error:
                    stills_failed += 1
                    errors.append(f"still:{index}:{error}")
                except Exception as error:
                    stills_failed += 1
                    errors.append(f"still:{index}:{type(error).__name__}")
            files_result["extrafanart"] = list(stills_names_written)

        # 3) NFO：引用实际写出的封面/剧照；XML 生成失败或写入失败为致命错误
        fatal = False
        if opts["write_nfo"]:
            if nfo_name in conflict_set:
                warnings.append("nfo_conflict_skipped")
            else:
                try:
                    nfo_bytes = build_nfo(
                        meta,
                        poster_name=files_result["poster"],
                        extrafanart_names=stills_names_written,
                    )
                    status, error = write_planned(nfo_name, nfo_bytes)
                    if status == "ok":
                        files_result["nfo"] = nfo_name
                    elif status == "conflict":
                        warnings.append("nfo_conflict_skipped")
                    else:
                        errors.append(f"nfo:{error}")
                        fatal = True
                except WriterError as error:
                    errors.append(f"nfo:{error}")
                    fatal = True
                except Exception as error:
                    errors.append(f"nfo:{type(error).__name__}")
                    fatal = True

        skipped = sorted(conflict_set)
        partial = bool(conflicts or errors or skipped or warnings or badge_state.get("skipped"))
        result: Dict[str, Any] = {
            "success": not fatal,
            "number": number,
            "dir": str(movie_dir),
            "stem": stem_text,
            "files": files_result,
            "written": sorted(written),
            "skipped": sorted(set(skipped)),
            "conflicts": conflicts,
            "errors": errors,
            "warnings": warnings,
            "partial": bool(partial),
            "badge": badge_state,
            "stills": {"total": len(stills_plan), "ok": stills_ok, "failed": stills_failed},
        }
        if fatal:
            result["error"] = "nfo_write_failed"
            result["message"] = "NFO 生成或写入失败"
        elif conflicts and opts["conflict_policy"] == "skip":
            result["message"] = "已写入可写文件，部分目标因同名占用被跳过"
        elif partial:
            result["message"] = "落盘完成，但有警告或失败项"
        else:
            result["message"] = "落盘完成"
        return result
