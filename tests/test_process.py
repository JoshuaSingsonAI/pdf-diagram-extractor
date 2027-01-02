import io
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import process


class _FakeResponse:
    def __init__(self, content=b"%PDF-1.4\nfake"):
        self._content = content

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size=8192):
        stream = io.BytesIO(self._content)
        while chunk := stream.read(chunk_size):
            yield chunk


def test_build_parser_defaults():
    args = process.build_parser().parse_args([])
    assert args.csv == "Template.csv"
    assert args.output is None
    assert args.resolution == "2560x1440"
    assert args.keep_temp is False


def test_build_parser_custom_flags():
    args = process.build_parser().parse_args(
        [
            "--csv",
            "custom.csv",
            "--output",
            "diagrams_out",
            "--resolution",
            "1920X1080",
            "--keep-temp",
        ]
    )
    assert args.csv == "custom.csv"
    assert args.output == "diagrams_out"
    assert args.resolution == "1920x1080"
    assert args.keep_temp is True


@pytest.mark.parametrize("bad_value", ["1440p", "0x1080", "1920x0", "-100x200", "2560x1440;echo", "abc"])
def test_build_parser_rejects_invalid_resolution(bad_value):
    with pytest.raises(SystemExit):
        process.build_parser().parse_args(["--resolution", bad_value])


def test_main_missing_csv_returns_nonzero(tmp_path):
    missing_csv = tmp_path / "does_not_exist.csv"
    exit_code = process.main(["--csv", str(missing_csv)])
    assert exit_code == 1


def test_main_rejects_empty_output(tmp_path):
    csv_file = tmp_path / "items.csv"
    csv_file.write_text("SKU1,https://example.com/a.pdf\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        process.main(["--csv", str(csv_file), "--output", "   "])


def test_main_uses_csv_stem_when_output_omitted(tmp_path):
    csv_file = tmp_path / "catalog.csv"
    csv_file.write_text(
        "Product SKU,PDF Source URL\n"
        "SKU_001,https://example.com/one.pdf\n"
        "SKU_002,not-a-url\n",
        encoding="utf-8",
    )

    with patch("process.shutil.which", return_value="/usr/bin/mock"), patch(
        "process.process_row"
    ) as mock_process_row:
        exit_code = process.main(["--csv", str(csv_file), "--resolution", "1280x720", "--keep-temp"])

    assert exit_code == 0
    expected_output = str(tmp_path / "catalog")
    assert Path(expected_output).is_dir()
    mock_process_row.assert_called_once()
    call_args, call_kwargs = mock_process_row.call_args
    assert call_args[:2] == ("SKU_001", "https://example.com/one.pdf")
    assert call_args[3] == expected_output
    assert call_kwargs["resolution"] == "1280x720"
    assert call_kwargs["keep_temp"] is True


def test_main_uses_explicit_output_directory(tmp_path):
    csv_file = tmp_path / "catalog.csv"
    csv_file.write_text("SKU_001,https://example.com/one.pdf\n", encoding="utf-8")
    explicit_out = tmp_path / "custom_out"

    with patch("process.shutil.which", return_value="/usr/bin/mock"), patch(
        "process.process_row"
    ) as mock_process_row:
        exit_code = process.main(["--csv", str(csv_file), "--output", str(explicit_out)])

    assert exit_code == 0
    assert explicit_out.is_dir()
    assert mock_process_row.call_args.args[3] == str(explicit_out)
    assert mock_process_row.call_args.kwargs["resolution"] == "2560x1440"
    assert mock_process_row.call_args.kwargs["keep_temp"] is False


def _simulate_tools(cmd, cwd=None):
    cwd_path = Path(cwd)
    if cmd[0] == "pdfimages":
        (cwd_path / "img-000.ppm").write_bytes(b"ppm0")
        (cwd_path / "img-001.ppm").write_bytes(b"ppm1")
    elif cmd[0] == "mogrify":
        for name in cmd[1:]:
            if name.endswith(".ppm"):
                (cwd_path / name.replace(".ppm", ".png")).write_bytes(b"png")
    result = MagicMock()
    result.returncode = 0
    result.stderr = ""
    return result


def test_process_row_cleanup_by_default_and_passes_resolution(tmp_path):
    tools = {"pdfimages": "pdfimages", "mogrify": "mogrify"}
    with patch("process.requests.get", return_value=_FakeResponse()), patch(
        "process.run_tool", side_effect=_simulate_tools
    ) as mock_run:
        process.process_row(
            "SKU_A",
            "https://example.com/spec.pdf",
            tools,
            str(tmp_path),
            resolution="3840x2160",
            keep_temp=False,
        )

    sku_dir = tmp_path / "SKU_A"
    remaining = sorted(p.name for p in sku_dir.iterdir())
    assert remaining == ["SKU_A.png"]

    mogrify_cmd = mock_run.call_args_list[1].args[0]
    resize_idx = mogrify_cmd.index("-resize")
    assert mogrify_cmd[resize_idx + 1] == "3840x2160"


def test_process_row_keep_temp_preserves_intermediate_files(tmp_path):
    tools = {"pdfimages": "pdfimages", "mogrify": "mogrify"}
    with patch("process.requests.get", return_value=_FakeResponse()), patch(
        "process.run_tool", side_effect=_simulate_tools
    ):
        process.process_row(
            "SKU_B",
            "https://example.com/spec.pdf",
            tools,
            str(tmp_path),
            resolution="1920x1080",
            keep_temp=True,
        )

    sku_dir = tmp_path / "SKU_B"
    remaining = sorted(p.name for p in sku_dir.iterdir())
    assert "SKU_B.png" in remaining
    assert "source.pdf" in remaining
    assert "img-000.ppm" in remaining
    assert "img-001.ppm" in remaining
    assert "img-001.png" in remaining
    assert "temp_diagram.png" not in remaining


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("foo/bar", "foo_bar"),
        ("foo\\bar\\baz", "foo_bar_baz"),
        ("/leading/and/trailing/", "_leading_and_trailing_"),
        ("mixed/slash\\and:colon", "mixed_slash_and_colon"),
        ('bad*chars?"<>|here', "bad_chars_____here"),
        ("  SKU / 001  ", "SKU _ 001"),
    ],
)
def test_sanitize_filename_slashes_and_invalid_chars(raw, expected):
    assert process.sanitize_filename(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("café_résumé", "café_résumé"),
        ("日本語テスト", "日本語テスト"),
        ("naïve/модель—01", "naïve_модель—01"),
        ("SKU_São_Paulo_Ω42", "SKU_São_Paulo_Ω42"),
    ],
)
def test_sanitize_filename_preserves_unicode(raw, expected):
    assert process.sanitize_filename(raw) == expected


@pytest.mark.parametrize(
    "reserved",
    [
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "COM5",
        "COM9",
        "LPT1",
        "LPT4",
        "LPT9",
        "con",
        "Nul",
        "lpt3",
        "con.txt",
        "AUX.pdf",
        "  com1  ",
    ],
)
def test_sanitize_filename_neutralizes_windows_reserved_names(reserved, tmp_path):
    sanitized = process.sanitize_filename(reserved)
    assert sanitized.startswith("_")
    stem = sanitized.split(".", 1)[0].rstrip(" .").upper()
    assert stem not in process._WINDOWS_RESERVED_NAMES
    target = tmp_path / f"{sanitized}.png"
    target.write_bytes(b"ok")
    assert target.is_file()


@pytest.mark.parametrize("name", ["COM0", "COM10", "LPT0", "LPT10", "CONSOLE", "CON_1", "NUL2"])
def test_sanitize_filename_allows_non_reserved_lookalikes(name):
    assert process.sanitize_filename(name) == name


def test_run_tool_calls_subprocess_with_shell_false_and_list_args(tmp_path):
    completed = MagicMock(returncode=0, stderr="")
    cmd = ["pdfimages", "source.pdf", "img"]

    with patch("process.subprocess.run", return_value=completed) as mock_run:
        result = process.run_tool(cmd, cwd=str(tmp_path))

    assert result is completed
    mock_run.assert_called_once_with(
        cmd,
        cwd=str(tmp_path),
        shell=False,
        capture_output=True,
        text=True,
    )
    assert isinstance(mock_run.call_args.args[0], list)
    assert mock_run.call_args.kwargs["shell"] is False


@pytest.mark.parametrize(
    "bad_cmd",
    [
        "pdfimages source.pdf img",
        ("pdfimages", "source.pdf", "img"),
        {"cmd": "pdfimages"},
        None,
    ],
)
def test_run_tool_rejects_non_list_cmd(bad_cmd):
    with patch("process.subprocess.run") as mock_run:
        with pytest.raises(ValueError, match="list"):
            process.run_tool(bad_cmd)
    mock_run.assert_not_called()


def test_run_tool_preserves_shell_metacharacters_as_literal_args(tmp_path):
    completed = MagicMock(returncode=0, stderr="")
    cmd = [
        "mogrify",
        "-resize",
        "2560x1440",
        "file; rm -rf /.ppm",
        "$(whoami)&|echo.ppm",
    ]

    with patch("process.subprocess.run", return_value=completed) as mock_run:
        process.run_tool(cmd, cwd=str(tmp_path))

    passed_cmd = mock_run.call_args.args[0]
    assert isinstance(passed_cmd, list)
    assert passed_cmd == cmd
    assert mock_run.call_args.kwargs["shell"] is False


def test_run_tool_handles_subprocess_error_and_nonzero_exit(tmp_path):
    with patch("process.subprocess.run", side_effect=FileNotFoundError("missing")) as mock_run:
        assert process.run_tool(["missing-bin"], cwd=str(tmp_path)) is None
    assert mock_run.call_args.kwargs["shell"] is False

    failed = MagicMock(returncode=2, stderr="bad input")
    with patch("process.subprocess.run", return_value=failed) as mock_run:
        result = process.run_tool(["pdfimages", "source.pdf", "img"], cwd=str(tmp_path))
    assert result is failed
    assert mock_run.call_args.kwargs["shell"] is False


def test_convert_ppms_to_png_passes_arg_list_with_shell_false(tmp_path):
    completed = MagicMock(returncode=0, stderr="")
    ppms = ["img-000.ppm", "img 001;echo.ppm"]

    with patch("process.subprocess.run", return_value=completed) as mock_run:
        result = process.convert_ppms_to_png("mogrify", ppms, "2560x1440", cwd=str(tmp_path))

    assert result is completed
    expected_cmd = [
        "mogrify",
        "-format",
        "png",
        "-filter",
        "Lanczos",
        "-resize",
        "2560x1440",
        "-quality",
        "100",
        "img-000.ppm",
        "img 001;echo.ppm",
    ]
    mock_run.assert_called_once_with(
        expected_cmd,
        cwd=str(tmp_path),
        shell=False,
        capture_output=True,
        text=True,
    )
    assert isinstance(mock_run.call_args.args[0], list)
    assert mock_run.call_args.kwargs["shell"] is False


def test_process_row_invokes_subprocess_run_with_shell_false_and_list_args(tmp_path):
    tools = {"pdfimages": "pdfimages", "mogrify": "mogrify"}

    def fake_subprocess_run(cmd, cwd=None, shell=True, capture_output=False, text=False):
        cwd_path = Path(cwd)
        if cmd[0] == "pdfimages":
            (cwd_path / "img-000.ppm").write_bytes(b"ppm0")
            (cwd_path / "img-001.ppm").write_bytes(b"ppm1")
        elif cmd[0] == "mogrify":
            for arg in cmd[1:]:
                if arg.endswith(".ppm"):
                    (cwd_path / arg.replace(".ppm", ".png")).write_bytes(b"png")
        return MagicMock(returncode=0, stderr="")

    with patch("process.requests.get", return_value=_FakeResponse()), patch(
        "process.subprocess.run", side_effect=fake_subprocess_run
    ) as mock_run:
        process.process_row(
            "SKU; echo pwned & dir",
            "https://example.com/spec.pdf",
            tools,
            str(tmp_path),
        )

    assert mock_run.call_count == 2
    for call in mock_run.call_args_list:
        assert isinstance(call.args[0], list)
        assert call.kwargs["shell"] is False
    assert mock_run.call_args_list[0].args[0] == ["pdfimages", "source.pdf", "img"]
    assert mock_run.call_args_list[1].args[0][0] == "mogrify"
