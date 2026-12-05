"""Read-only adapter for standard external WeChat archive exports (JSON / JSONL / CSV).

Supports normalized message ingestion from common user-exported archive formats
(WeFlow, chatlog, Moect, ChatLab, and generic JSON / JSONL / CSV exports) plus
safe resolution of plaintext media paths inside an authorized export directory.
Never reads live client process memory and never decrypts proprietary .dat files.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Iterable

from message_time import local_timestamp, parse_timestamp


SUPPORTED_EXPORT_SUFFIXES = {".json", ".jsonl", ".ndjson", ".csv"}
SUPPORTED_FORMATS = ("auto", "weflow", "chatlog", "moect", "chatlab", "jsonl", "csv")

_CHAT_NAME_KEYS = (
    "chat",
    "chat_name",
    "chatName",
    "talkerName",
    "talker_name",
    "sessionName",
    "session_name",
    "room",
    "room_name",
    "roomName",
    "conversationName",
    "conversation_name",
    "contact",
    "contact_name",
    "display_name",
    "displayName",
    "session",
    "talker",
)
_CHAT_ID_KEYS = (
    "talker",
    "talker_id",
    "talkerId",
    "chat_id",
    "chatId",
    "session_id",
    "sessionId",
    "room_id",
    "roomId",
    "conversation_id",
    "conversationId",
)
_SENDER_KEYS = (
    "senderName",
    "sender_name",
    "sender",
    "from_name",
    "fromName",
    "from",
    "speaker",
    "nickName",
    "nickname",
    "user",
    "author",
    "displayName",
)
_TIME_KEYS = (
    "time",
    "createTime",
    "create_time",
    "created_at",
    "createdAt",
    "timestamp",
    "datetime",
    "date",
    "strTime",
    "StrTime",
)
_CONTENT_KEYS = (
    "content",
    "text",
    "message",
    "msg",
    "body",
    "StrContent",
    "strContent",
    "summary",
)
_SELF_FLAG_KEYS = ("isSelf", "is_self", "isSend", "is_send", "fromSelf", "from_self", "outgoing")
_MEDIA_PATH_KEYS = (
    "media_path",
    "mediaPath",
    "file_path",
    "filePath",
    "local_path",
    "localPath",
    "attachment",
    "attachment_path",
    "attachmentPath",
    "image_path",
    "imagePath",
    "path",
)


@dataclass
class ImportedRecord:
    chat: str
    sender: str
    time: str
    content: str
    source_file: str
    chat_id: str = ""
    adapter: str = "generic"
    media_paths: list[Path] = field(default_factory=list)


@dataclass
class ExportImportResult:
    records: list[ImportedRecord] = field(default_factory=list)
    files_read: int = 0
    records_skipped: int = 0
    malformed_lines: int = 0
    media_paths_resolved: int = 0
    media_paths_rejected: int = 0
    skipped_dat_attachments: int = 0
    detected_formats: dict[str, int] = field(default_factory=dict)

    def note_format(self, name: str) -> None:
        self.detected_formats[name] = self.detected_formats.get(name, 0) + 1


def _first_present(row: dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        value = row.get(key)
        if value is not None and value != "":
            return value
    return None


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return int(value) == 1
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "self", "outgoing"}
    return False


def normalize_export_time(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)):
        epoch = float(value)
        if epoch <= 0:
            return ""
        # Millisecond timestamps (e.g. 1765000000000) -> seconds
        if epoch >= 1e11:
            epoch /= 1000.0
        try:
            return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S")
        except (OverflowError, OSError, ValueError):
            return ""
    text = str(value).strip()
    if not text:
        return ""
    if text.isdigit():
        return normalize_export_time(int(text))
    cleaned = text.replace("/", "-")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    parsed = parse_timestamp(cleaned)
    if parsed is not None:
        formatted = local_timestamp(cleaned)
        return formatted[:19] if len(formatted) >= 19 else formatted
    return cleaned


def _detect_row_format(row: dict[str, Any], explicit_format: str, suffix: str) -> str:
    if explicit_format != "auto":
        return explicit_format
    if suffix == ".csv":
        return "csv"
    if "talkerName" in row or "isChatRoom" in row or isinstance(row.get("contents"), dict):
        return "chatlog"
    if "sessionName" in row or "StrContent" in row or "mediaPath" in row:
        return "weflow"
    if suffix in {".jsonl", ".ndjson"}:
        return "moect" if ("conversation_id" in row or "attachments" in row) else "jsonl"
    if "conversationName" in row or "chatlab" in str(row.get("source") or "").lower():
        return "chatlab"
    return "generic"


def _extract_nested_contents_text(row: dict[str, Any]) -> tuple[str, list[str]]:
    """Extract readable link/title/file metadata and candidate media paths from nested contents."""
    extra_parts: list[str] = []
    raw_paths: list[str] = []

    for key in _MEDIA_PATH_KEYS:
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            raw_paths.append(val.strip())

    for list_key in ("attachments", "media", "files", "images"):
        items = row.get(list_key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, str) and item.strip():
                    raw_paths.append(item.strip())
                elif isinstance(item, dict):
                    p = _first_present(item, _MEDIA_PATH_KEYS)
                    if isinstance(p, str) and p.strip():
                        raw_paths.append(p.strip())
                    title = _first_present(item, ("title", "name", "fileName", "file_name"))
                    if title:
                        extra_parts.append(f"[附件: {str(title).strip()}]")

    contents = row.get("contents")
    if isinstance(contents, dict):
        for key in _MEDIA_PATH_KEYS:
            val = contents.get(key)
            if isinstance(val, str) and val.strip():
                raw_paths.append(val.strip())
        title = _first_present(contents, ("title", "fileName", "file_name", "desc"))
        url = _first_present(contents, ("url", "link"))
        if title and url:
            extra_parts.append(f"{str(title).strip()} {str(url).strip()}")
        elif title:
            extra_parts.append(f"[附件: {str(title).strip()}]")
        elif url:
            extra_parts.append(str(url).strip())

    # Preserve order while deduplicating paths
    deduped_paths = list(dict.fromkeys(raw_paths))
    return " ".join(extra_parts).strip(), deduped_paths


def _resolve_safe_media_paths(
    raw_paths: list[str],
    allowed_roots: list[Path],
    result: ExportImportResult,
) -> list[Path]:
    resolved_list: list[Path] = []
    normalized_roots = [root.expanduser().resolve() for root in allowed_roots if root]
    for raw in raw_paths:
        cleaned = raw.strip()
        if not cleaned or cleaned.startswith(("http://", "https://", "data:")):
            continue
        if cleaned.lower().endswith(".dat"):
            result.skipped_dat_attachments += 1
            continue
        candidate_input = Path(cleaned)
        matched: Path | None = None
        if candidate_input.is_absolute():
            resolved = candidate_input.resolve()
            if any(resolved.is_relative_to(root) for root in normalized_roots) and resolved.is_file():
                matched = resolved
            else:
                result.media_paths_rejected += 1
                continue
        else:
            rejected_traversal = False
            for root in normalized_roots:
                candidate = (root / candidate_input).resolve()
                if not candidate.is_relative_to(root):
                    rejected_traversal = True
                    continue
                if candidate.is_file():
                    matched = candidate
                    break
            if matched is None:
                if rejected_traversal:
                    result.media_paths_rejected += 1
                continue
        if matched is not None and matched not in resolved_list:
            resolved_list.append(matched)
            result.media_paths_resolved += 1
    return resolved_list


def _normalize_row(
    row: dict[str, Any],
    *,
    source_path: Path,
    default_chat: str,
    default_chat_id: str,
    explicit_format: str,
    self_name: str,
    allowed_media_roots: list[Path],
    result: ExportImportResult,
) -> ImportedRecord | None:
    if not isinstance(row, dict):
        result.records_skipped += 1
        return None

    extra_text, raw_media_paths = _extract_nested_contents_text(row)
    base_content = _first_present(row, _CONTENT_KEYS)
    content = str(base_content).strip() if base_content is not None else ""
    if extra_text and extra_text not in content:
        content = f"{content} {extra_text}".strip() if content else extra_text

    resolved_media = _resolve_safe_media_paths(raw_media_paths, allowed_media_roots, result)
    if not content and resolved_media:
        names = ", ".join(p.name for p in resolved_media)
        content = f"[附件: {names}]"
    if not content:
        result.records_skipped += 1
        return None

    chat_val = _first_present(row, _CHAT_NAME_KEYS) or default_chat or source_path.stem or "未命名会话"
    chat = str(chat_val).strip()
    chat_id_val = _first_present(row, _CHAT_ID_KEYS) or default_chat_id
    chat_id = str(chat_id_val).strip() if chat_id_val is not None else ""
    if chat_id == chat:
        # Only carry a distinct external identity when it adds disambiguation.
        distinct_chat_id = ""
    else:
        distinct_chat_id = chat_id

    is_self_flag = any(_is_truthy(row.get(k)) for k in _SELF_FLAG_KEYS if k in row)
    if is_self_flag:
        sender = self_name
    else:
        sender_val = _first_present(row, _SENDER_KEYS) or chat
        sender = str(sender_val).strip()

    time_str = normalize_export_time(_first_present(row, _TIME_KEYS))
    adapter = _detect_row_format(row, explicit_format, source_path.suffix.lower())
    result.note_format(adapter)

    if distinct_chat_id:
        source_file = f"external-export:chat:{distinct_chat_id}"
    else:
        source_file = f"external-export:{adapter}:{source_path.name}"

    return ImportedRecord(
        chat=chat,
        sender=sender,
        time=time_str,
        content=content,
        source_file=source_file,
        chat_id=distinct_chat_id,
        adapter=adapter,
        media_paths=resolved_media,
    )


def _extract_envelope_header(container: dict[str, Any]) -> tuple[str, str]:
    header_sources: list[dict[str, Any]] = [container]
    for key in ("session", "conversation", "chat", "meta", "contact", "header"):
        val = container.get(key)
        if isinstance(val, dict):
            header_sources.append(val)
    chat_name = ""
    chat_id = ""
    for src in header_sources:
        if not chat_name:
            cand = _first_present(src, ("name", "displayName", "display_name", *_CHAT_NAME_KEYS))
            if isinstance(cand, str) and cand.strip():
                chat_name = cand.strip()
        if not chat_id:
            cand_id = _first_present(src, ("id", *_CHAT_ID_KEYS))
            if isinstance(cand_id, str) and cand_id.strip():
                chat_id = cand_id.strip()
    return chat_name, chat_id


def _iter_json_message_groups(raw: Any) -> list[tuple[str, str, list[dict[str, Any]]]]:
    if isinstance(raw, list):
        # Could be a list of messages OR a list of conversation objects with nested messages
        if raw and all(isinstance(item, dict) and isinstance(item.get("messages"), list) for item in raw):
            groups: list[tuple[str, str, list[dict[str, Any]]]] = []
            for item in raw:
                cname, cid = _extract_envelope_header(item)
                rows = [r for r in item.get("messages", []) if isinstance(r, dict)]
                groups.append((cname, cid, rows))
            return groups
        return [("", "", [item for item in raw if isinstance(item, dict)])]

    if not isinstance(raw, dict):
        return []

    # Multi-conversation envelopes (WeFlow / ChatLab / Moect batch exports)
    for multi_key in ("conversations", "chats", "sessions"):
        val = raw.get(multi_key)
        if isinstance(val, list) and val and isinstance(val[0], dict) and isinstance(val[0].get("messages"), list):
            groups = []
            for item in val:
                cname, cid = _extract_envelope_header(item)
                rows = [r for r in item.get("messages", []) if isinstance(r, dict)]
                groups.append((cname, cid, rows))
            return groups

    # Single-conversation envelope
    cname, cid = _extract_envelope_header(raw)
    for key in ("messages", "records", "items", "rows", "results", "data"):
        val = raw.get(key)
        if isinstance(val, list):
            return [(cname, cid, [r for r in val if isinstance(r, dict)])]
        if isinstance(val, dict):
            nested = _iter_json_message_groups(val)
            if nested:
                return [
                    (sub_name or cname, sub_id or cid, sub_rows)
                    for sub_name, sub_id, sub_rows in nested
                ]
    return []


def expand_export_inputs(inputs: Iterable[Path]) -> list[Path]:
    files: list[Path] = []
    for raw_path in inputs:
        path = raw_path.expanduser()
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                if not child.is_file():
                    continue
                if any(part.startswith(".") for part in child.relative_to(path).parts):
                    continue
                if child.suffix.lower() in SUPPORTED_EXPORT_SUFFIXES:
                    files.append(child)
        else:
            raise FileNotFoundError(f"找不到外部导出路径：{path}")
    return files


def load_external_export(
    inputs: Iterable[Path],
    *,
    export_format: str = "auto",
    media_root: Path | None = None,
    self_name: str = "我",
) -> ExportImportResult:
    if export_format not in SUPPORTED_FORMATS:
        raise ValueError(f"不支持的导出格式：{export_format}（可选：{', '.join(SUPPORTED_FORMATS)}）")

    files = expand_export_inputs(inputs)
    result = ExportImportResult()

    for file_path in files:
        suffix = file_path.suffix.lower()
        allowed_roots = [file_path.parent]
        if media_root is not None:
            allowed_roots.insert(0, media_root)

        result.files_read += 1
        if suffix in {".jsonl", ".ndjson"}:
            for line in file_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    row = json.loads(stripped)
                except json.JSONDecodeError:
                    result.malformed_lines += 1
                    continue
                if not isinstance(row, dict):
                    result.records_skipped += 1
                    continue
                rec = _normalize_row(
                    row,
                    source_path=file_path,
                    default_chat=file_path.stem,
                    default_chat_id="",
                    explicit_format=export_format,
                    self_name=self_name,
                    allowed_media_roots=allowed_roots,
                    result=result,
                )
                if rec is not None:
                    result.records.append(rec)
        elif suffix == ".csv":
            with file_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    rec = _normalize_row(
                        dict(row),
                        source_path=file_path,
                        default_chat=file_path.stem,
                        default_chat_id="",
                        explicit_format=export_format,
                        self_name=self_name,
                        allowed_media_roots=allowed_roots,
                        result=result,
                    )
                    if rec is not None:
                        result.records.append(rec)
        elif suffix == ".json":
            raw = json.loads(file_path.read_text(encoding="utf-8-sig"))
            groups = _iter_json_message_groups(raw)
            for group_chat, group_chat_id, rows in groups:
                for row in rows:
                    rec = _normalize_row(
                        row,
                        source_path=file_path,
                        default_chat=group_chat or file_path.stem,
                        default_chat_id=group_chat_id,
                        explicit_format=export_format,
                        self_name=self_name,
                        allowed_media_roots=allowed_roots,
                        result=result,
                    )
                    if rec is not None:
                        result.records.append(rec)
        else:
            result.records_skipped += 1

    return result
