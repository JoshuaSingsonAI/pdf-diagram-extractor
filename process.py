import argparse
import csv
import os
import subprocess
import requests
import shutil
import re
import sys

# Configuration
CSV_FILE = "Template.csv"
DEFAULT_RESOLUTION = "2560x1440"


def parse_resolution(value):
    """Validate a WIDTHxHEIGHT resolution string (e.g. '2560x1440')."""
    match = re.fullmatch(r"([1-9]\d*)[xX]([1-9]\d*)", value.strip())
    if not match:
        raise argparse.ArgumentTypeError(
            f"Invalid resolution '{value}'. Expected WIDTHxHEIGHT (e.g., 2560x1440)."
        )
    return f"{match.group(1)}x{match.group(2)}"


def build_parser():
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Download PDFs from a CSV, extract diagrams, and upscale them to PNG."
    )
    parser.add_argument(
        "--csv",
        default=CSV_FILE,
        help=f"Path to the input CSV file (default: {CSV_FILE}).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output directory for extracted diagrams (default: CSV filename without extension).",
    )
    parser.add_argument(
        "--resolution",
        type=parse_resolution,
        default=DEFAULT_RESOLUTION,
        help=f"Target ImageMagick resize resolution as WIDTHxHEIGHT (default: {DEFAULT_RESOLUTION}).",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="Keep source PDF and intermediate extracted files instead of deleting them.",
    )
    return parser


def convert_ppms_to_png(mogrify_cmd, ppms, resolution, cwd):
    """Convert extracted PPM files to PNG at the target resolution using mogrify."""
    # Using -filter Lanczos for better quality during upscale
    return run_tool(
        [
            mogrify_cmd,
            "-format",
            "png",
            "-filter",
            "Lanczos",
            "-resize",
            resolution,
            "-quality",
            "100",
            *ppms,
        ],
        cwd=cwd,
    )

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def sanitize_filename(filename):
    """Sanitize a string into a safe filename across Windows and POSIX systems."""
    # Remove invalid characters for Windows filenames
    sanitized = re.sub(r'[\\/*?:"<>|]', "_", filename).strip()
    stem = sanitized.split(".", 1)[0].rstrip(" .").upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        sanitized = f"_{sanitized}"
    return sanitized

def run_tool(cmd, cwd=None):
    if not isinstance(cmd, list):
        raise ValueError("cmd must be a list of arguments to avoid shell injection")
    try:
        cmd_str = " ".join(cmd)
        print(f"    Running: {cmd_str}")
        result = subprocess.run(cmd, cwd=cwd, shell=False, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"    Tool returned error (code {result.returncode}): {result.stderr}")
        return result
    except Exception as e:
        print(f"    Error running command: {e}")
        return None

def process_row(
    name,
    url,
    tools,
    output_dir,
    resolution=DEFAULT_RESOLUTION,
    keep_temp=False,
):
    sku_folder = sanitize_filename(name)
    folder_path = os.path.join(output_dir, sku_folder)
    print(f"\n> Processing: {name}")
    
    if not os.path.exists(folder_path):
        os.makedirs(folder_path, exist_ok=True)
    
    # 1. Download PDF
    pdf_path = os.path.join(folder_path, "source.pdf")
    print(f"    Downloading PDF...")
    try:
        response = requests.get(url, timeout=30, stream=True)
        response.raise_for_status()
        with open(pdf_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        print(f"    Downloaded {os.path.getsize(pdf_path)} bytes.")
    except Exception as e:
        print(f"    Failed to download {url}: {e}")
        return

    # 2. Extract images
    print(f"    Extracting images...")
    run_tool([tools["pdfimages"], "source.pdf", "img"], cwd=folder_path)

    # 3. Delete PDF after extraction unless --keep-temp is enabled
    if not keep_temp and os.path.exists(pdf_path):
        os.remove(pdf_path)
        print(f"    Deleted source PDF.")

    # Check extracted files
    files = os.listdir(folder_path)
    extracted = [f for f in files if f.startswith("img")]
    print(f"    Extracted {len(extracted)} image parts.")
    if not extracted:
        print("    No images extracted from PDF.")
        return

    # a. Mogrify PPM to PNG
    ppms = sorted([f for f in os.listdir(folder_path) if f.lower().endswith(".ppm")])
    if len(ppms) >= 2:
        diagram_ppm = ppms[1]
        print(f"    Possible diagram identified: {diagram_ppm}")
        print(f"    Converting to high-resolution PNG ({resolution})...")
        convert_ppms_to_png(tools["mogrify"], ppms, resolution, cwd=folder_path)

        diagram_png = f"{os.path.splitext(diagram_ppm)[0]}.png"
        if os.path.exists(os.path.join(folder_path, diagram_png)):
            shutil.copy(os.path.join(folder_path, diagram_png), os.path.join(folder_path, "temp_diagram.png"))
            print(f"    Saved diagram.")
    elif ppms:
        print(f"    Could not find enough images to identify a diagram. Converting all to {resolution}...")
        convert_ppms_to_png(tools["mogrify"], ppms, resolution, cwd=folder_path)

    # b. Cleanup - Keeping ONLY the diagram unless --keep-temp is enabled
    saved = False
    temp_diagram_path = os.path.join(folder_path, "temp_diagram.png")
    final_diagram_path = os.path.join(folder_path, f"{sku_folder}.png")
    if os.path.exists(temp_diagram_path):
        shutil.move(temp_diagram_path, final_diagram_path)
        saved = True

    if keep_temp:
        if saved:
            print(f"    Done. Saved {sku_folder}.png and kept temporary files.")
        else:
            print("    Done. Kept temporary files (no diagram found).")
        return

    print(f"    Performing cleanup (keeping only the diagram)...")

    # Delete everything else in the folder
    for item in os.listdir(folder_path):
        item_path = os.path.join(folder_path, item)
        if saved and item == f"{sku_folder}.png":
            continue
        try:
            if os.path.isdir(item_path):
                shutil.rmtree(item_path)
            else:
                os.remove(item_path)
        except OSError:
            pass

    if saved:
        print(f"    Done. Kept only: {sku_folder}.png")
    else:
        print(f"    Done. Folder cleaned (no diagram found).")


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    csv_file = args.csv
    if args.output is not None:
        if not args.output.strip():
            parser.error("--output must be a non-empty directory path.")
        output_dir = args.output
    else:
        output_dir = os.path.splitext(csv_file)[0] or "output"

    tools = {
        "pdfimages": "pdfimages",
        "mogrify": "mogrify"
    }

    # Verify dependencies are in PATH
    for tool_name, tool_cmd in tools.items():
        if shutil.which(tool_cmd) is None:
            print(f"Warning: '{tool_name}' was not found in your system PATH.")
            print(f"Please ensure it is installed and added to PATH for proper execution.")

    if not os.path.exists(csv_file):
        print(f"Error: {csv_file} not found.")
        return 1

    # Create main output folder
    if not os.path.exists(output_dir):
        os.makedirs(output_dir, exist_ok=True)
        print(f"Created main output folder: {output_dir}")

    with open(csv_file, mode='r', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        for row in reader:
            if len(row) >= 2:
                name = row[0].strip()
                url = row[1].strip()
                if name and url.startswith("http"):
                    process_row(
                        name,
                        url,
                        tools,
                        output_dir,
                        resolution=args.resolution,
                        keep_temp=args.keep_temp,
                    )

    print("\nAll tasks completed!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
