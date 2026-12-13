from __future__ import annotations

import re
import uuid
from typing import Any, Iterator


class RTFError(ValueError):
    pass


_DEFAULT_BODY_TEMPLATE = (
    r"{\pard\qc\qdef\sdewparatemplatestyle101"
    r"\plain\sdewtemplatestyle101\fs160"
    r"{\*\sdfsreal 80}{\*\sdfsdef 80}\sdfsauto "
)
_DEFAULT_LABEL_TEMPLATE = (
    r"{\pard\sdparawysiwghidden\sdlistlevel-1\qc\qdef"
    r"\sdewparatemplatestyle102\plain\sdewtemplatestyle102"
    r"\fs160{\*\sdfsreal 80}{\*\sdfsdef 80}\sdfsauto "
)
_DEFAULT_MARKER_TEMPLATE = (
    r"{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101"
    r"\plain\sdewtemplatestyle101\fs160"
    r"{\*\sdfsreal 80}{\*\sdfsdef 80}\sdfsauto"
)


def _read_group_end(text: str, start: int) -> int:
    if start >= len(text) or text[start] != "{":
        raise RTFError("Expected an RTF group.")
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    raise RTFError("Unbalanced RTF group.")


def _paragraph_groups(rtf: str) -> list[tuple[int, int, str]]:
    if not rtf.startswith("{\\rtf"):
        raise RTFError("The song does not contain a valid RTF document header.")
    groups: list[tuple[int, int, str]] = []
    depth = 0
    index = 0
    while index < len(rtf):
        char = rtf[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            if depth == 1 and rtf.startswith("{\\pard", index):
                end = _read_group_end(rtf, index)
                groups.append((index, end, rtf[index:end]))
                index = end
                continue
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                raise RTFError("Unexpected closing brace in RTF document.")
        index += 1
    if depth != 0:
        raise RTFError("Unbalanced RTF document.")
    return groups


def _read_control(text: str, index: int) -> tuple[str, str, int]:
    if text[index] != "\\" or index + 1 >= len(text):
        raise RTFError("Malformed RTF control sequence.")
    next_char = text[index + 1]
    if next_char in "\\{}":
        return "symbol", next_char, index + 2
    if next_char == "'":
        if index + 3 >= len(text):
            raise RTFError("Incomplete RTF hexadecimal escape.")
        digits = text[index + 2 : index + 4]
        try:
            int(digits, 16)
        except ValueError as exc:
            raise RTFError("Invalid RTF hexadecimal escape.") from exc
        return "hex", digits, index + 4
    if not next_char.isalpha():
        return "symbol", next_char, index + 2
    end = index + 1
    while end < len(text) and text[end].isalpha():
        end += 1
    word = text[index + 1 : end]
    number_end = end
    if number_end < len(text) and text[number_end] == "-":
        number_end += 1
    while number_end < len(text) and text[number_end].isdigit():
        number_end += 1
    parameter = text[end:number_end]
    if number_end < len(text) and text[number_end] == " ":
        number_end += 1
    return "word", word + parameter, number_end


def _control_parts(token: str) -> tuple[str, str | None]:
    match = re.fullmatch(r"([A-Za-z]+)(-?\d+)?", token)
    if not match:
        return token, None
    return match.group(1), match.group(2)


def _skip_group(text: str, index: int) -> int:
    return _read_group_end(text, index)


def _content_start(body: str) -> int | None:
    index = 0
    while index < len(body):
        char = body[index]
        if char == "{":
            index = _skip_group(body, index)
            continue
        if char == "\\":
            kind, token, end = _read_control(body, index)
            name, _ = _control_parts(token)
            if name == "par":
                return None
            if kind == "hex" or kind == "symbol" or name in {
                "u",
                "tab",
                "line",
                "emdash",
                "endash",
                "bullet",
                "lquote",
                "rquote",
                "ldblquote",
                "rdblquote",
            }:
                return index
            index = end
            continue
        if char == "}":
            break
        return index
    return None


def _decode_content(body: str, start: int | None, unicode_fallback: int = 1) -> str:
    if start is None:
        return ""
    output: list[str] = []
    unicode_units: list[int] = []

    def flush_unicode() -> None:
        if unicode_units:
            data = b"".join(unit.to_bytes(2, "little") for unit in unicode_units)
            output.append(data.decode("utf-16-le", errors="replace"))
            unicode_units.clear()

    index = start
    fallback = 0
    ended = False
    while index < len(body):
        char = body[index]
        if char == "\\":
            kind, token, end = _read_control(body, index)
            name, parameter = _control_parts(token)
            if kind == "word" and name == "par":
                ended = True
                index = end
                break
            if kind == "hex":
                if fallback:
                    fallback -= 1
                else:
                    flush_unicode()
                    output.append(bytes([int(token, 16)]).decode("cp1252"))
                index = end
                continue
            if kind == "symbol":
                if fallback:
                    fallback -= 1
                else:
                    flush_unicode()
                    symbols = {
                        "~": "\u00a0",
                        "-": "\u00ad",
                        "_": "\u2011",
                    }
                    output.append(
                        symbols.get(
                            token,
                            {"\\": "\\", "{": "{", "}": "}"}.get(token, token),
                        )
                    )
                index = end
                continue
            if name == "u":
                if parameter is None:
                    raise RTFError("Unicode RTF control is missing its value.")
                unit = int(parameter)
                unicode_units.append(unit & 0xFFFF)
                fallback = unicode_fallback
                index = end
                continue
            if name in {"tab", "line"}:
                if fallback:
                    fallback -= 1
                else:
                    flush_unicode()
                    output.append("\t" if name == "tab" else "\n")
                index = end
                continue
            named = {
                "emdash": "\u2014",
                "endash": "\u2013",
                "bullet": "\u2022",
                "lquote": "\u2018",
                "rquote": "\u2019",
                "ldblquote": "\u201c",
                "rdblquote": "\u201d",
            }
            if name in named:
                if not fallback:
                    flush_unicode()
                    output.append(named[name])
                else:
                    fallback -= 1
                index = end
                continue
            if name in {
                "plain",
                "fntnamaut",
                "f",
                "fs",
                "sdewtemplatestyle",
                "b",
                "cf",
                "shad",
                "sdstroke",
                "sdnotstroke",
                "sdstrokewidthf",
                "sdnotshad",
                "sdnotbold",
                "sdshadalpha",
                "sdshadradiusf",
                "sdshadoffsf",
                "sdfsauto",
                "super",
                "nosupersub",
                "i",
            }:
                index = end
                continue
            raise RTFError(
                f"Unsupported RTF control inside song text: \\{name}."
            )
        elif char == "{":
            if body.startswith(r"{\*", index):
                index = _skip_group(body, index)
                continue
            raise RTFError(
                "Inline RTF formatting or nested destinations are not supported "
                "for safe editing of this paragraph."
            )
        elif char == "}":
            break
        else:
            if fallback:
                fallback -= 1
            else:
                flush_unicode()
                output.append(char)
        index += 1
    if not ended and body[index:].strip("} \t\r\n"):
        raise RTFError("Unexpected RTF content after a paragraph.")
    flush_unicode()
    return "".join(output)


def _paragraph_prefix(body: str, start: int | None) -> str:
    if start is not None:
        return body[:start]
    index = 0
    while index < len(body):
        if body[index] == "\\":
            kind, token, end = _read_control(body, index)
            if kind == "word" and _control_parts(token)[0] == "par":
                return body[:index]
            index = end
        elif body[index] == "{":
            index = _skip_group(body, index)
        else:
            index += 1
    return body


def _paragraph_info(group: str) -> dict[str, Any]:
    if not group.startswith("{\\pard") or not group.endswith("}"):
        raise RTFError("Unsupported paragraph structure.")
    body = group[1:-1]
    marker = bool(re.search(r"\\sdslidemarker(?:\W|$)", body))
    label = bool(re.search(r"\\sdparawysiwghidden(?:\W|$)", body))
    start = _content_start(body)
    prefix = _paragraph_prefix(body, start)
    unicode_control = re.search(r"\\uc(\d+)", prefix)
    unicode_fallback = int(unicode_control.group(1)) if unicode_control else 1
    text = _decode_content(body, start, unicode_fallback)
    return {
        "marker": marker,
        "label": label,
        "prefix": "{" + prefix,
        "text": text,
    }


def _split_paragraph_group(group: str) -> tuple[list[str], bool]:
    body = group[1:-1]
    segments: list[str] = []
    start = 0
    depth = 0
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\":
            kind, token, end = _read_control(body, index)
            if depth == 0 and kind == "word" and _control_parts(token)[0] == "par":
                segments.append(body[start:index])
                start = end
            index = end
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                raise RTFError("Unexpected closing brace in RTF paragraph.")
        index += 1
    if len(segments) <= 1:
        return [group], False
    trailing = body[start:]
    if trailing.strip():
        segments.append(trailing)
    paragraphs: list[str] = []
    for segment in segments:
        formatted_segment = segment.lstrip(" \t\r\n")
        if formatted_segment.startswith("\\"):
            segment = formatted_segment
        if not re.match(r"\\pard(?:\W|$)", segment.lstrip()):
            segment = r"\pard" + segment
        paragraphs.append("{" + segment + r"\par}")
    return paragraphs, True


def _parsed_slide_count(
    parsed: list[tuple[dict[str, Any], bool]], *, whitespace_blank: bool
) -> int:
    slide_count = 0
    has_paragraph = False
    for paragraph, legacy_group in parsed:
        text = paragraph["text"]
        is_blank = not (text.strip() if whitespace_blank else text)
        if legacy_group and is_blank and not paragraph["marker"]:
            if has_paragraph:
                slide_count += 1
                has_paragraph = False
            continue
        if paragraph["marker"]:
            if has_paragraph:
                slide_count += 1
                has_paragraph = False
            if not text:
                continue
        has_paragraph = True
    return slide_count + int(has_paragraph)


def parse_rtf(rtf: str, slide_uids: str | None = None) -> dict[str, Any]:
    if not isinstance(rtf, str) or not rtf.strip():
        raise RTFError("Song lyrics are empty or not valid RTF text.")
    groups = _paragraph_groups(rtf)
    if not groups:
        raise RTFError("No EasyWorship paragraphs were found in the RTF document.")
    for previous, following in zip(groups, groups[1:]):
        if rtf[previous[1] : following[0]].strip():
            raise RTFError(
                "Unsupported content appears between EasyWorship paragraphs."
            )
    parsed: list[tuple[dict[str, Any], bool]] = []
    for _, _, group in groups:
        paragraphs, legacy_group = _split_paragraph_group(group)
        parsed.extend(
            (_paragraph_info(paragraph), legacy_group)
            for paragraph in paragraphs
        )
    header = rtf[: groups[0][0]]
    trailer = rtf[groups[-1][1] :]
    if not re.fullmatch(r"\s*}\s*", trailer):
        raise RTFError("Unsupported content appears after the EasyWorship paragraphs.")
    uid_list = [value for value in (slide_uids or "").split(",") if value]
    use_whitespace_legacy_boundaries = bool(
        uid_list
        and _parsed_slide_count(parsed, whitespace_blank=False) != len(uid_list)
        and _parsed_slide_count(parsed, whitespace_blank=True) == len(uid_list)
    )
    slides: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    style_map: dict[str, str] = {}
    body_template: str | None = None
    label_template: str | None = None
    marker_template: str | None = None
    pending_boundary = False

    def finish_slide() -> None:
        nonlocal current
        if current:
            slides.append({"id": uuid.uuid4().hex, "paragraphs": current})
            current = []

    for paragraph, legacy_group in parsed:
        is_blank = not (
            paragraph["text"].strip()
            if use_whitespace_legacy_boundaries
            else paragraph["text"]
        )
        if legacy_group and is_blank and not paragraph["marker"]:
            finish_slide()
            continue
        if paragraph["marker"]:
            marker_template = marker_template or paragraph["prefix"]
            finish_slide()
            pending_boundary = True
            if not paragraph["text"]:
                continue
        if pending_boundary:
            pending_boundary = False
        paragraph_id = uuid.uuid4().hex
        kind = "label" if paragraph["label"] else "text"
        prefix = paragraph["prefix"]
        if kind == "label":
            label_template = label_template or prefix
        else:
            body_template = body_template or prefix
        style_map[paragraph_id] = prefix
        current.append(
            {"id": paragraph_id, "kind": kind, "text": paragraph["text"]}
        )
    finish_slide()
    if not slides:
        raise RTFError("No editable song paragraphs were found.")
    body_template = body_template or _DEFAULT_BODY_TEMPLATE
    label_template = label_template or _DEFAULT_LABEL_TEMPLATE
    marker_template = marker_template or _DEFAULT_MARKER_TEMPLATE
    if uid_list and len(uid_list) > len(slides):
        missing_slides = len(uid_list) - len(slides)
        empty_legacy_paragraphs = sum(
            1
            for paragraph, legacy_group in parsed
            if legacy_group and not paragraph["text"] and not paragraph["marker"]
        )
        if missing_slides <= empty_legacy_paragraphs:
            for _ in range(missing_slides):
                paragraph_id = uuid.uuid4().hex
                style_map[paragraph_id] = body_template
                slides.append(
                    {
                        "id": uuid.uuid4().hex,
                        "paragraphs": [
                            {"id": paragraph_id, "kind": "text", "text": ""}
                        ],
                    }
                )
    if uid_list and len(uid_list) != len(slides):
        raise RTFError(
            f"The RTF has {len(slides)} slides but slide_uids contains "
            f"{len(uid_list)} entries."
        )
    return {
        "slides": slides,
        "_format": {
            "header": header,
            "trailer": trailer,
            "body_template": body_template,
            "label_template": label_template,
            "marker_template": marker_template,
            "styles": style_map,
        },
        "_slide_uids": {
            slide["id"]: uid_list[index]
            for index, slide in enumerate(slides)
            if index < len(uid_list)
        },
    }


def _escape_text(value: str) -> str:
    pieces: list[str] = []
    for char in value:
        code = ord(char)
        if char in "\\{}":
            pieces.append("\\" + char)
        elif char == "\n":
            pieces.append(r"\line ")
        elif char == "\t":
            pieces.append(r"\tab ")
        elif 32 <= code <= 126:
            pieces.append(char)
        elif code > 0xFFFF:
            encoded = char.encode("utf-16-le")
            for offset in range(0, len(encoded), 2):
                unit = int.from_bytes(encoded[offset : offset + 2], "little")
                signed = unit if unit < 0x8000 else unit - 0x10000
                pieces.append(r"\u" + str(signed) + "?")
        else:
            signed = code if code < 0x8000 else code - 0x10000
            pieces.append(r"\u" + str(signed) + "?")
    return "".join(pieces)


def normalize_content(
    incoming: Any, base_content: dict[str, Any]
) -> dict[str, Any]:
    if not isinstance(incoming, dict):
        raise RTFError("Draft must be a JSON object.")
    title = incoming.get("title")
    author = incoming.get("author", "")
    slides_in = incoming.get("slides")
    if not isinstance(title, str) or not title.strip() or len(title) > 500:
        raise RTFError("Song title is required and must be at most 500 characters.")
    if not isinstance(author, str) or len(author) > 500:
        raise RTFError("Author must be at most 500 characters.")
    if not isinstance(slides_in, list) or not slides_in or len(slides_in) > 300:
        raise RTFError("A draft must contain between 1 and 300 slides.")
    base_format = base_content.get("_format", {})
    old_styles = dict(base_format.get("styles", {}))
    body_template = base_format.get("body_template", _DEFAULT_BODY_TEMPLATE)
    label_template = base_format.get("label_template", _DEFAULT_LABEL_TEMPLATE)
    normalized_slides: list[dict[str, Any]] = []
    styles: dict[str, str] = {}
    seen_slide_ids: set[str] = set()
    seen_paragraph_ids: set[str] = set()
    paragraph_count = 0
    for slide_in in slides_in:
        if not isinstance(slide_in, dict):
            raise RTFError("Each slide must be an object.")
        slide_id = slide_in.get("id")
        if not isinstance(slide_id, str) or not 1 <= len(slide_id) <= 64:
            slide_id = uuid.uuid4().hex
        if slide_id in seen_slide_ids:
            raise RTFError("Duplicate slide identifier.")
        seen_slide_ids.add(slide_id)
        paragraphs_in = slide_in.get("paragraphs")
        if not isinstance(paragraphs_in, list) or len(paragraphs_in) > 100:
            raise RTFError("Each slide must contain no more than 100 paragraphs.")
        paragraphs: list[dict[str, str]] = []
        for paragraph_in in paragraphs_in:
            if not isinstance(paragraph_in, dict):
                raise RTFError("Each paragraph must be an object.")
            paragraph_id = paragraph_in.get("id")
            if not isinstance(paragraph_id, str) or not 1 <= len(paragraph_id) <= 64:
                paragraph_id = uuid.uuid4().hex
            if paragraph_id in seen_paragraph_ids:
                raise RTFError("Duplicate paragraph identifier.")
            seen_paragraph_ids.add(paragraph_id)
            kind = paragraph_in.get("kind")
            text = paragraph_in.get("text")
            if kind not in {"text", "label"}:
                raise RTFError("Paragraph kind must be 'text' or 'label'.")
            if not isinstance(text, str) or len(text) > 5000:
                raise RTFError("Paragraph text must be a string of at most 5000 characters.")
            paragraph_count += 1
            if paragraph_count > 1000:
                raise RTFError("A draft cannot contain more than 1000 paragraphs.")
            style = old_styles.get(paragraph_id)
            if style is None:
                style = label_template if kind == "label" else body_template
            else:
                # Style groups originate only from the source RTF, never the request.
                style = str(style)
            styles[paragraph_id] = style
            paragraphs.append(
                {"id": paragraph_id, "kind": kind, "text": text}
            )
        if not paragraphs:
            raise RTFError("Slides must contain at least one paragraph.")
        normalized_slides.append({"id": slide_id, "paragraphs": paragraphs})
    old_uids = dict(base_content.get("_slide_uids", {}))
    uid_map = {
        slide["id"]: old_uids[slide["id"]]
        for slide in normalized_slides
        if slide["id"] in old_uids
    }
    return {
        "title": title.strip(),
        "author": author.strip(),
        "slides": normalized_slides,
        "_format": {
            "header": base_format.get("header", r"{\rtf1\ansi\deff0\sdeasyworship2" + "\n" + r"{\fonttbl{\f0 Tahoma;}}" + "\n" + r"{\colortbl ;}" + "\n"),
            "trailer": base_format.get("trailer", "}"),
            "body_template": body_template,
            "label_template": label_template,
            "marker_template": base_format.get(
                "marker_template", _DEFAULT_MARKER_TEMPLATE
            ),
            "styles": styles,
        },
        "_slide_uids": uid_map,
    }


def serialize_document(content: dict[str, Any]) -> str:
    slides = content.get("slides")
    fmt = content.get("_format")
    if not isinstance(slides, list) or not slides or not isinstance(fmt, dict):
        raise RTFError("Cannot serialize an incomplete song document.")
    header = fmt.get("header")
    trailer = fmt.get("trailer", "}")
    body_template = fmt.get("body_template")
    label_template = fmt.get("label_template")
    marker_template = fmt.get("marker_template")
    styles = fmt.get("styles", {})
    if not all(
        isinstance(value, str)
        for value in (header, trailer, body_template, label_template, marker_template)
    ):
        raise RTFError("The document is missing valid EasyWorship style templates.")
    output = [header]
    for slide_index, slide in enumerate(slides):
        if slide_index:
            output.append(marker_template + r"\par}")
        for paragraph in slide["paragraphs"]:
            kind = paragraph["kind"]
            prefix = styles.get(paragraph["id"])
            if not isinstance(prefix, str):
                prefix = label_template if kind == "label" else body_template
            output.append(prefix + _escape_text(paragraph["text"]) + r"\par}")
    output.append(trailer)
    return "".join(output)


def public_content(content: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": content.get("title", ""),
        "author": content.get("author", ""),
        "slides": [
            {
                "id": slide["id"],
                "paragraphs": [
                    {
                        "id": paragraph["id"],
                        "kind": paragraph["kind"],
                        "text": paragraph["text"],
                    }
                    for paragraph in slide["paragraphs"]
                ],
            }
            for slide in content["slides"]
        ],
    }
