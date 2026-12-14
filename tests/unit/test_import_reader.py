"""Lecture de fichiers temporaires uniquement ; aucune création d'import réel."""
import codecs
import csv
import io
import json

import pytest

from app import import_reader as reader
from app.validation import FIELDS


def delimited(event, extension):
    cells = [str(event.get(field, "")) for field in FIELDS]
    if extension == ".txt":
        return "\t".join(cells)
    stream = io.StringIO()
    csv.writer(stream, delimiter=";", lineterminator="").writerow(cells)
    return stream.getvalue()


@pytest.mark.parametrize("extension", [".json", ".jsonl", ".csv", ".txt"])
def test_formats_preserve_same_event(http_event, extension):
    line = json.dumps(http_event) if extension in {".json", ".jsonl"} else delimited(http_event, extension)
    event, errors = reader.parse_event(line, extension)
    assert errors == []
    assert event == http_event


@pytest.mark.parametrize("line,code", [
    ('{"level":"INFO","level":"ERROR"}', "JSON_DUPLICATE_KEY"),
    ('{"nested":{"a":1,"a":2}}', "JSON_DUPLICATE_KEY"),
    ('{"value":NaN}', "INVALID_TYPE"),
    ('{"value":Infinity}', "INVALID_TYPE"),
    ('{broken', "JSON_SYNTAX"),
    ('[]', "ROW_STRUCTURE"),
])
def test_invalid_json_has_precise_diagnostic(line, code):
    _, errors = reader.parse_event(line, ".jsonl")
    assert any(e["code"] == code for e in errors)


@pytest.mark.parametrize("line", ['a;"unfinished', 'a"b;c', '"a"x;b'])
def test_malformed_csv_quotes_are_rejected(line):
    event, errors = reader.parse_event(line, ".csv")
    assert event is None
    assert errors[0]["code"] == "ROW_STRUCTURE"


@pytest.mark.parametrize("extension,line", [(".csv", "a;b"), (".txt", "a\tb")])
def test_wrong_column_count_is_rejected(extension, line):
    _, errors = reader.parse_event(line, extension)
    assert errors[0]["code"] == "ROW_STRUCTURE"


@pytest.mark.parametrize("field,value,code", [
    ("status_code", "0200", "INVALID_VALUE"),
    ("status_code", "99999999999999", "INVALID_VALUE"),
    ("response_time_ms", "-1", "INVALID_DURATION"),
    ("response_time_ms", "99999999999999", "INVALID_DURATION"),
])
def test_bad_numeric_cell_not_reported_as_missing(http_event, field, value, code):
    http_event[field] = value
    _, errors = reader.parse_event(delimited(http_event, ".csv"), ".csv")
    assert any(e["field"] == field and e["code"] == code for e in errors)
    assert not any(e["field"] == field and e["code"] == "REQUIRED_FIELD" for e in errors)


@pytest.mark.parametrize("name,data,limit,code", [
    ("logs.exe", b"text", 100, "FILE_FORMAT"),
    ("logs.txt", b"", 100, "FILE_EMPTY"),
    ("logs.txt", b"12345", 4, "FILE_SIZE"),
    ("logs.txt", codecs.BOM_UTF8 + b"text", 100, "FILE_ENCODING"),
    ("logs.txt", b"\xff", 100, "FILE_ENCODING"),
    ("logs.txt", b"a" * 65535 + b"\xc3", 70000, "FILE_ENCODING"),
])
def test_file_rejections(tmp_path, name, data, limit, code):
    path = tmp_path / name
    path.write_bytes(data)
    with pytest.raises(reader.FileValidationError) as caught:
        reader.check_file(path, limit)
    assert caught.value.code == code


@pytest.mark.parametrize("raw,expected", [(b"a\r\n", "a"), (b"a\n", "a"), (b"a\t", "a\t")])
def test_decode_line_preserves_empty_cells(raw, expected):
    assert reader.decode_line(raw) == expected


@pytest.mark.parametrize("extension", [".csv", ".txt", ".jsonl"])
def test_physical_lines_and_preview(tmp_path, http_event, extension):
    line = json.dumps(http_event, ensure_ascii=False) if extension == ".jsonl" else delimited(http_event, extension)
    header = ";".join(FIELDS) + "\n" if extension == ".csv" else ""
    path = tmp_path / ("logs" + extension)
    path.write_text(header + (line + "\n") * 12, encoding="utf-8")
    rows = list(reader.iter_events(path))
    assert len(rows) == 12
    assert rows[0]["source_line"] == (2 if extension == ".csv" else 1)
    preview = reader.preview_file(path)
    assert preview["preview_count"] == 10
    assert preview["can_confirm"] is True
    assert preview["errors"] == []


@pytest.mark.parametrize("content,code", [("bad;header\n", "CSV_HEADER"), (";".join(FIELDS) + "\n", "FILE_EMPTY")])
def test_invalid_csv_header_or_no_data(tmp_path, content, code):
    path = tmp_path / "logs.csv"
    path.write_text(content)
    preview = reader.preview_file(path)
    assert preview["can_confirm"] is False
    assert preview["errors"][0]["code"] == code


def test_preview_reports_rejected_physical_line(tmp_path, http_event):
    path = tmp_path / "logs.jsonl"
    path.write_text(json.dumps(http_event) + "\n{broken\n", encoding="utf-8")
    preview = reader.preview_file(path)
    assert preview["preview_count"] == 2
    assert preview["can_confirm"] is False
    assert preview["errors"][0]["source_line"] == 2
