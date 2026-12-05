"""Plaintext attachment parser and offline standard-image OCR cache for WeChat Intelligence Hub.

Processes ONLY standard unencrypted files:
- Plaintext documents: .txt, .md, .csv, .tsv, .json
- Office Open XML documents (stdlib zipfile + XML): .docx, .xlsx, .pptx
- PDF documents (via local pdftotext or macOS PDFKit when available)
- Standard unencrypted images: .png, .jpg, .jpeg, .webp, .heic, .bmp, .tif, .tiff
  using OS-native offline OCR (macOS Vision VNRecognizeTextRequest / Windows WinRT OCR).

Explicitly skips proprietary encrypted .dat containers and never makes network calls.
All extracted text is labeled [图片OCR｜待核实] or [附件提取｜待核实] as auxiliary evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
from typing import Any, Callable, Iterable
import xml.etree.ElementTree as ET
import zipfile


TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".tsv", ".json"}
OFFICE_EXTENSIONS = {".docx", ".xlsx", ".pptx"}
PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".heic", ".bmp", ".tif", ".tiff"}
SUPPORTED_MEDIA_EXTENSIONS = TEXT_EXTENSIONS | OFFICE_EXTENSIONS | PDF_EXTENSIONS | IMAGE_EXTENSIONS

IMAGE_EVIDENCE_LABEL = "图片OCR｜待核实"
DOC_EVIDENCE_LABEL = "附件提取｜待核实"
UNVERIFIED_PREFIXES = (f"[{IMAGE_EVIDENCE_LABEL}]", f"[{DOC_EVIDENCE_LABEL}]")

MAX_TEXT_READ_BYTES = 512 * 1024
MAX_ZIP_UNCOMPRESSED_BYTES = 16 * 1024 * 1024
MAX_ZIP_MEMBERS = 500
MAX_EXTRACTED_CHARS = 12000


@dataclass
class MediaExtraction:
    file_sha256: str
    extractor: str
    file_name: str
    file_ext: str
    media_kind: str
    status: str
    evidence_label: str
    extracted_text: str = ""
    source_chat: str = ""
    source_sender: str = ""
    source_time: str = ""
    source_ref: str = ""
    cached: bool = False

    def evidence_line(self, max_chars: int = 400) -> str:
        snippet = " ".join(self.extracted_text.split()).strip()
        if len(snippet) > max_chars:
            snippet = snippet[: max_chars - 1].rstrip() + "…"
        if not snippet:
            return ""
        return f"[{self.evidence_label}] {self.file_name}: {snippet}"


@dataclass
class MediaIngestSummary:
    items: list[MediaExtraction] = field(default_factory=list)
    processed: int = 0
    cache_hits: int = 0
    extracted_ok: int = 0
    skipped_dat: int = 0
    skipped_unsupported: int = 0
    failed: int = 0


def is_unverified_media_evidence(text: str | None) -> bool:
    cleaned = str(text or "").lstrip()
    return any(cleaned.startswith(prefix) for prefix in UNVERIFIED_PREFIXES)


def init_media_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        create table if not exists media_extractions (
            id integer primary key autoincrement,
            file_sha256 text not null,
            extractor text not null,
            file_name text not null,
            file_ext text not null,
            media_kind text not null,
            source_chat text not null default '',
            source_sender text not null default '',
            source_time text not null default '',
            source_ref text not null default '',
            status text not null,
            evidence_label text not null,
            extracted_text text not null default '',
            char_count integer not null default 0,
            created_at text not null,
            updated_at text not null,
            unique(file_sha256, extractor)
        );

        create index if not exists idx_media_extractions_chat on media_extractions(source_chat);
        create index if not exists idx_media_extractions_time on media_extractions(source_time);
        """
    )


def has_media_table(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "select 1 from sqlite_master where type = 'table' and name = 'media_extractions'"
    ).fetchone()
    return row is not None


def media_extraction_counts(conn: sqlite3.Connection) -> dict[str, int]:
    if not has_media_table(conn):
        return {"total": 0, "image_ocr": 0, "document": 0, "ok": 0}
    total = conn.execute("select count(*) from media_extractions").fetchone()[0]
    image_ocr = conn.execute(
        "select count(*) from media_extractions where media_kind = 'image' and status = 'ok'"
    ).fetchone()[0]
    document = conn.execute(
        "select count(*) from media_extractions where media_kind = 'document' and status = 'ok'"
    ).fetchone()[0]
    ok_count = conn.execute(
        "select count(*) from media_extractions where status = 'ok'"
    ).fetchone()[0]
    return {"total": int(total), "image_ocr": int(image_ocr), "document": int(document), "ok": int(ok_count)}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_standard_image_magic(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            head = handle.read(16)
    except OSError:
        return False
    if len(head) < 4:
        return False
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if head.startswith(b"\xff\xd8\xff"):
        return True
    if head[:4] == b"RIFF" and len(head) >= 12 and head[8:12] == b"WEBP":
        return True
    if head[:2] == b"BM":
        return True
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return True
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return True
    return False


def _truncate_text(text: str, limit: int = MAX_EXTRACTED_CHARS) -> str:
    cleaned = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").splitlines()).strip()
    if len(cleaned) > limit:
        return cleaned[: limit - 1].rstrip() + "…"
    return cleaned


def _decode_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def extract_plaintext_file(path: Path) -> tuple[str, str]:
    with path.open("rb") as handle:
        raw = handle.read(MAX_TEXT_READ_BYTES)
    text = _truncate_text(_decode_bytes(raw))
    return ("ok" if text else "empty"), text


def _safe_open_zip(path: Path) -> zipfile.ZipFile:
    zf = zipfile.ZipFile(path, "r")
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_MEMBERS:
        zf.close()
        raise ValueError("zip_too_many_members")
    total_size = sum(max(0, info.file_size) for info in infos)
    if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
        zf.close()
        raise ValueError("zip_uncompressed_limit_exceeded")
    return zf


def extract_docx_text(path: Path) -> tuple[str, str]:
    with _safe_open_zip(path) as zf:
        if "word/document.xml" not in zf.namelist():
            return "invalid_archive", ""
        root = ET.fromstring(zf.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs: list[str] = []
    for para in root.findall(".//w:p", ns):
        runs = [node.text for node in para.findall(".//w:t", ns) if node.text]
        line = "".join(runs).strip()
        if line:
            paragraphs.append(line)
    text = _truncate_text("\n".join(paragraphs))
    return ("ok" if text else "empty"), text


def extract_xlsx_text(path: Path) -> tuple[str, str]:
    with _safe_open_zip(path) as zf:
        names = set(zf.namelist())
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [
                        node.text
                        for node in si.iter()
                        if (node.tag.endswith("}t") or node.tag == "t") and node.text
                    ]
                    shared_strings.append("".join(parts))

        sheet_names = sorted(
            name for name in names if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")
        )
        if not sheet_names:
            return "invalid_archive", ""

        lines: list[str] = []
        for idx, sheet_name in enumerate(sheet_names, 1):
            if len(sheet_names) > 1:
                lines.append(f"[Sheet {idx}]")
            sheet_root = ET.fromstring(zf.read(sheet_name))
            for row in sheet_root.iter():
                if not (row.tag.endswith("}row") or row.tag == "row"):
                    continue
                cells: list[str] = []
                for cell in row:
                    if not (cell.tag.endswith("}c") or cell.tag == "c"):
                        continue
                    cell_type = cell.attrib.get("t", "")
                    value_text = ""
                    for child in cell:
                        if child.tag.endswith("}v") or child.tag == "v":
                            raw_val = (child.text or "").strip()
                            if cell_type == "s" and raw_val.isdigit():
                                ss_idx = int(raw_val)
                                value_text = shared_strings[ss_idx] if 0 <= ss_idx < len(shared_strings) else raw_val
                            else:
                                value_text = raw_val
                        elif child.tag.endswith("}is") or child.tag == "is":
                            parts = [
                                n.text for n in child.iter()
                                if (n.tag.endswith("}t") or n.tag == "t") and n.text
                            ]
                            value_text = "".join(parts)
                    if value_text:
                        cells.append(value_text.strip())
                if cells:
                    lines.append(" | ".join(cells))
    text = _truncate_text("\n".join(lines))
    return ("ok" if text else "empty"), text


def extract_pptx_text(path: Path) -> tuple[str, str]:
    with _safe_open_zip(path) as zf:
        slides = sorted(
            name for name in zf.namelist() if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        )
        if not slides:
            return "invalid_archive", ""
        lines: list[str] = []
        for idx, slide_name in enumerate(slides, 1):
            slide_root = ET.fromstring(zf.read(slide_name))
            slide_parts = [
                node.text.strip()
                for node in slide_root.iter()
                if (node.tag.endswith("}t") or node.tag == "t") and node.text and node.text.strip()
            ]
            if slide_parts:
                lines.append(f"[Slide {idx}] " + " ".join(slide_parts))
    text = _truncate_text("\n".join(lines))
    return ("ok" if text else "empty"), text


def extract_pdf_text(path: Path, timeout: int = 20) -> tuple[str, str]:
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        proc = subprocess.run(
            [pdftotext, "-q", str(path), "-"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode == 0:
            text = _truncate_text(proc.stdout)
            return ("ok" if text else "empty"), text

    if platform.system() == "Darwin" and shutil.which("swift"):
        swift_code = (
            "import Foundation; import PDFKit; "
            "let url = URL(fileURLWithPath: CommandLine.arguments[1]); "
            "if let doc = PDFDocument(url: url), let s = doc.string { print(s) } else { exit(1) }"
        )
        proc = subprocess.run(
            ["swift", "-e", swift_code, str(path)],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode == 0:
            text = _truncate_text(proc.stdout)
            return ("ok" if text else "empty"), text

    return "extractor_unavailable", ""


def run_native_offline_ocr(path: Path, timeout: int = 25) -> tuple[str, str, str]:
    """Run OS-native offline OCR. Returns (extractor_name, status, text)."""
    system = platform.system()
    if system == "Darwin":
        swift_bin = shutil.which("swift")
        script = Path(__file__).resolve().parent / "macos_vision_ocr.swift"
        if not swift_bin or not script.is_file():
            return "macos_vision_ocr", "extractor_unavailable", ""
        try:
            proc = subprocess.run(
                [swift_bin, str(script), str(path)],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            return "macos_vision_ocr", "failed", ""
        if proc.returncode != 0:
            return "macos_vision_ocr", "failed", ""
        text = _truncate_text(proc.stdout)
        return "macos_vision_ocr", ("ok" if text else "empty"), text

    if system == "Windows":
        ps_bin = shutil.which("pwsh") or shutil.which("powershell")
        if not ps_bin:
            return "windows_winrt_ocr", "extractor_unavailable", ""
        ps_script = (
            "$ErrorActionPreference='Stop';"
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
            "$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime];"
            "$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime];"
            "$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime];"
            "$asTaskGeneric=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0];"
            "function Await($op,$t){$m=$asTaskGeneric.MakeGenericMethod($t);$task=$m.Invoke($null,@($op));$task.Wait();return $task.Result};"
            "$file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:RION_OCR_IMAGE)) ([Windows.Storage.StorageFile]);"
            "$stream=Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]);"
            "$decoder=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]);"
            "$bitmap=Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);"
            "$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();"
            "if(-not $engine){exit 3};"
            "$res=Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult]);"
            "Write-Output $res.Text"
        )
        env = dict(os.environ)
        env["RION_OCR_IMAGE"] = str(path.resolve())
        try:
            proc = subprocess.run(
                [ps_bin, "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                env=env,
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            return "windows_winrt_ocr", "failed", ""
        if proc.returncode != 0:
            return "windows_winrt_ocr", ("extractor_unavailable" if proc.returncode == 3 else "failed"), ""
        text = _truncate_text(proc.stdout)
        return "windows_winrt_ocr", ("ok" if text else "empty"), text

    return "offline_ocr", "extractor_unavailable", ""


def _default_ocr_extractor_name() -> str:
    system = platform.system()
    if system == "Darwin":
        return "macos_vision_ocr"
    if system == "Windows":
        return "windows_winrt_ocr"
    return "offline_ocr"


def expand_media_inputs(inputs: Iterable[Path]) -> list[Path]:
    files: list[Path] = []
    for raw in inputs:
        path = raw.expanduser()
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                if not child.is_file():
                    continue
                if any(part.startswith(".") for part in child.relative_to(path).parts):
                    continue
                files.append(child)
        else:
            raise FileNotFoundError(f"找不到媒体或附件路径：{path}")
    return files


def extract_single_file(
    path: Path,
    *,
    enable_ocr: bool = True,
    ocr_runner: Callable[[Path], tuple[str, str, str]] | None = None,
    pdf_runner: Callable[[Path], tuple[str, str]] | None = None,
    source_chat: str = "",
    source_sender: str = "",
    source_time: str = "",
    source_ref: str = "",
) -> MediaExtraction:
    ext = path.suffix.lower()
    digest = file_sha256(path)
    if ext == ".dat":
        return MediaExtraction(
            file_sha256=digest,
            extractor="none",
            file_name=path.name,
            file_ext=ext,
            media_kind="unsupported",
            status="skipped_encrypted_dat",
            evidence_label=IMAGE_EVIDENCE_LABEL,
            source_chat=source_chat,
            source_sender=source_sender,
            source_time=source_time,
            source_ref=source_ref,
        )

    if ext in IMAGE_EXTENSIONS:
        if not is_standard_image_magic(path):
            return MediaExtraction(
                file_sha256=digest,
                extractor="image_magic_check",
                file_name=path.name,
                file_ext=ext,
                media_kind="image",
                status="skipped_non_standard_image",
                evidence_label=IMAGE_EVIDENCE_LABEL,
                source_chat=source_chat,
                source_sender=source_sender,
                source_time=source_time,
                source_ref=source_ref,
            )
        if not enable_ocr:
            return MediaExtraction(
                file_sha256=digest,
                extractor="ocr_disabled",
                file_name=path.name,
                file_ext=ext,
                media_kind="image",
                status="skipped_ocr_disabled",
                evidence_label=IMAGE_EVIDENCE_LABEL,
                source_chat=source_chat,
                source_sender=source_sender,
                source_time=source_time,
                source_ref=source_ref,
            )
        runner = ocr_runner or run_native_offline_ocr
        extractor_name, status, text = runner(path)
        return MediaExtraction(
            file_sha256=digest,
            extractor=extractor_name,
            file_name=path.name,
            file_ext=ext,
            media_kind="image",
            status=status,
            evidence_label=IMAGE_EVIDENCE_LABEL,
            extracted_text=_truncate_text(text),
            source_chat=source_chat,
            source_sender=source_sender,
            source_time=source_time,
            source_ref=source_ref,
        )

    if ext in TEXT_EXTENSIONS:
        status, text = extract_plaintext_file(path)
        return MediaExtraction(
            file_sha256=digest,
            extractor="plaintext_reader",
            file_name=path.name,
            file_ext=ext,
            media_kind="document",
            status=status,
            evidence_label=DOC_EVIDENCE_LABEL,
            extracted_text=text,
            source_chat=source_chat,
            source_sender=source_sender,
            source_time=source_time,
            source_ref=source_ref,
        )

    if ext in OFFICE_EXTENSIONS:
        try:
            if ext == ".docx":
                status, text = extract_docx_text(path)
            elif ext == ".xlsx":
                status, text = extract_xlsx_text(path)
            else:
                status, text = extract_pptx_text(path)
        except (zipfile.BadZipFile, ET.ParseError, ValueError, OSError):
            status, text = "failed", ""
        return MediaExtraction(
            file_sha256=digest,
            extractor=f"office_{ext.lstrip('.')}",
            file_name=path.name,
            file_ext=ext,
            media_kind="document",
            status=status,
            evidence_label=DOC_EVIDENCE_LABEL,
            extracted_text=text,
            source_chat=source_chat,
            source_sender=source_sender,
            source_time=source_time,
            source_ref=source_ref,
        )

    if ext in PDF_EXTENSIONS:
        try:
            runner = pdf_runner or extract_pdf_text
            status, text = runner(path)
        except (OSError, subprocess.SubprocessError):
            status, text = "failed", ""
        return MediaExtraction(
            file_sha256=digest,
            extractor="pdf_text",
            file_name=path.name,
            file_ext=ext,
            media_kind="document",
            status=status,
            evidence_label=DOC_EVIDENCE_LABEL,
            extracted_text=_truncate_text(text),
            source_chat=source_chat,
            source_sender=source_sender,
            source_time=source_time,
            source_ref=source_ref,
        )

    return MediaExtraction(
        file_sha256=digest,
        extractor="none",
        file_name=path.name,
        file_ext=ext,
        media_kind="unsupported",
        status="skipped_unsupported",
        evidence_label=DOC_EVIDENCE_LABEL,
        source_chat=source_chat,
        source_sender=source_sender,
        source_time=source_time,
        source_ref=source_ref,
    )


def _expected_cache_extractor(ext: str, ocr_extractor_hint: str) -> str | None:
    if ext in TEXT_EXTENSIONS:
        return "plaintext_reader"
    if ext in OFFICE_EXTENSIONS:
        return f"office_{ext.lstrip('.')}"
    if ext in PDF_EXTENSIONS:
        return "pdf_text"
    if ext in IMAGE_EXTENSIONS:
        return ocr_extractor_hint
    return None


def ingest_media_files(
    conn: sqlite3.Connection,
    items: Iterable[tuple[Path, dict[str, str]]],
    *,
    enable_ocr: bool = True,
    ocr_runner: Callable[[Path], tuple[str, str, str]] | None = None,
    pdf_runner: Callable[[Path], tuple[str, str]] | None = None,
    ocr_extractor_hint: str | None = None,
) -> MediaIngestSummary:
    """Extract plaintext docs & standard images and upsert idempotently into media_extractions."""
    init_media_schema(conn)
    summary = MediaIngestSummary()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    hint = ocr_extractor_hint or _default_ocr_extractor_name()

    with conn:
        for path, meta in items:
            ext = path.suffix.lower()
            if ext == ".dat":
                summary.skipped_dat += 1
                continue
            if ext not in SUPPORTED_MEDIA_EXTENSIONS:
                summary.skipped_unsupported += 1
                continue

            source_chat = str(meta.get("chat") or "").strip()
            source_sender = str(meta.get("sender") or "").strip()
            source_time = str(meta.get("time") or "").strip()
            if not source_time:
                try:
                    source_time = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                except OSError:
                    source_time = now_str
            source_ref = str(meta.get("source_ref") or path.name).strip()

            digest = file_sha256(path)
            expected_ext = _expected_cache_extractor(ext, hint)
            cached_row = None
            if expected_ext and (ext not in IMAGE_EXTENSIONS or enable_ocr):
                cached_row = conn.execute(
                    """
                    select file_sha256, extractor, file_name, file_ext, media_kind, status,
                           evidence_label, extracted_text, source_chat, source_sender, source_time, source_ref
                    from media_extractions
                    where file_sha256 = ? and extractor = ? and status = 'ok'
                    """,
                    (digest, expected_ext),
                ).fetchone()

            if cached_row is not None:
                extraction = MediaExtraction(
                    file_sha256=str(cached_row["file_sha256"]),
                    extractor=str(cached_row["extractor"]),
                    file_name=str(cached_row["file_name"]),
                    file_ext=str(cached_row["file_ext"]),
                    media_kind=str(cached_row["media_kind"]),
                    status=str(cached_row["status"]),
                    evidence_label=str(cached_row["evidence_label"]),
                    extracted_text=str(cached_row["extracted_text"]),
                    source_chat=source_chat or str(cached_row["source_chat"]),
                    source_sender=source_sender or str(cached_row["source_sender"]),
                    source_time=source_time or str(cached_row["source_time"]),
                    source_ref=source_ref or str(cached_row["source_ref"]),
                    cached=True,
                )
                # Keep attribution updated if new metadata was supplied on a cached file
                if source_chat and not str(cached_row["source_chat"]):
                    conn.execute(
                        """
                        update media_extractions
                        set source_chat = ?, source_sender = ?, source_time = ?, updated_at = ?
                        where file_sha256 = ? and extractor = ?
                        """,
                        (source_chat, source_sender, source_time, now_str, digest, expected_ext),
                    )
                summary.cache_hits += 1
                summary.extracted_ok += 1
                summary.processed += 1
                summary.items.append(extraction)
                continue

            extraction = extract_single_file(
                path,
                enable_ocr=enable_ocr,
                ocr_runner=ocr_runner,
                pdf_runner=pdf_runner,
                source_chat=source_chat,
                source_sender=source_sender,
                source_time=source_time,
                source_ref=source_ref,
            )
            summary.processed += 1
            if extraction.status == "ok":
                summary.extracted_ok += 1
            elif extraction.status.startswith("skipped_"):
                summary.skipped_unsupported += 1
            else:
                summary.failed += 1

            conn.execute(
                """
                insert into media_extractions(
                    file_sha256, extractor, file_name, file_ext, media_kind,
                    source_chat, source_sender, source_time, source_ref,
                    status, evidence_label, extracted_text, char_count, created_at, updated_at
                )
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(file_sha256, extractor) do update set
                    status = excluded.status,
                    extracted_text = case when excluded.extracted_text != '' then excluded.extracted_text else media_extractions.extracted_text end,
                    char_count = case when excluded.char_count > 0 then excluded.char_count else media_extractions.char_count end,
                    source_chat = case when excluded.source_chat != '' then excluded.source_chat else media_extractions.source_chat end,
                    source_sender = case when excluded.source_sender != '' then excluded.source_sender else media_extractions.source_sender end,
                    source_time = case when excluded.source_time != '' then excluded.source_time else media_extractions.source_time end,
                    updated_at = excluded.updated_at
                """,
                (
                    extraction.file_sha256,
                    extraction.extractor,
                    extraction.file_name,
                    extraction.file_ext,
                    extraction.media_kind,
                    extraction.source_chat,
                    extraction.source_sender,
                    extraction.source_time,
                    extraction.source_ref,
                    extraction.status,
                    extraction.evidence_label,
                    extraction.extracted_text,
                    len(extraction.extracted_text),
                    now_str,
                    now_str,
                ),
            )
            summary.items.append(extraction)
    return summary


def query_media_extractions(
    conn: sqlite3.Connection,
    *,
    chat: str | None = None,
    since_time: str | None = None,
    until_time: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    if not has_media_table(conn):
        return []
    clauses = ["status = 'ok'", "extracted_text != ''"]
    params: list[Any] = []
    if chat:
        clauses.append("source_chat = ?")
        params.append(chat)
    if since_time:
        clauses.append("source_time >= ?")
        params.append(since_time)
    if until_time:
        clauses.append("source_time <= ?")
        params.append(until_time)
    sql = (
        "select file_name, file_ext, media_kind, source_chat, source_sender, source_time, "
        "evidence_label, extracted_text, extractor "
        f"from media_extractions where {' and '.join(clauses)} "
        "order by source_time desc, id desc limit ?"
    )
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]
