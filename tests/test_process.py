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
