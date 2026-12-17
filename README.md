# 📄 PDF Diagram Ingestion & Image Upscaling Pipeline

A lightweight command-line data engineering pipeline that downloads PDF files from a CSV of URLs, extracts raw image contents, isolates relevant diagrams, upscales them to high-resolution (1440p) PNGs using ImageMagick, and cleans up all intermediate files.

---

## 🛠️ Pipeline Architecture

1.  **Ingestion:** Reads a `Template.csv` sheet containing two columns: the target item/SKU name and the URL pointing to its PDF.
2.  **Download:** Performs streaming requests to download the PDF locally.
3.  **Extraction:** Invokes `pdfimages` (part of Poppler utilities) to extract embedded raster images (such as PPM or JPEG) from the PDF sheets.
4.  **Diagram Identification & Upscaling:** Evaluates the extracted parts, identifies the diagram sheet, and invokes ImageMagick `mogrify` with Lanczos filters to resize and upscale it to a high-resolution 2560x1440 PNG.
5.  **Sanitization:** Deletes the source PDF and all non-diagram intermediate files, preserving only the final upscaled diagram.

---

## ⚙️ Setup & Prerequisites

This pipeline relies on command-line utilities that must be installed on your system and available in your environment's `PATH`.

### 1. Install System Dependencies

#### **Windows (via Scoop or Winget)**
```powershell
# Using Scoop (Recommended)
scoop install poppler imagemagick

# Or using Winget
winget install OSGeo.GDAL # (includes pdfimages via poppler)
winget install ImageMagick.ImageMagick
```

#### **macOS (via Homebrew)**
```bash
brew install poppler imagemagick
```

#### **Linux (Ubuntu/Debian)**
```bash
sudo apt-get install poppler-utils imagemagick
```

---

## 🚀 Execution

1.  Create a file named `Template.csv` in the root directory. Format it as:
    ```csv
    Product SKU,PDF Source URL
    My_Item_001,https://example.com/spec_sheet_001.pdf
    My_Item_002,https://example.com/spec_sheet_002.pdf
    ```
2.  Run the pipeline:
    *   **Windows:** Double-click `process.bat` or run:
        ```powershell
        python process.py
        ```
    *   **macOS/Linux:**
        ```bash
        python3 process.py
        ```

### CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--csv` | `Template.csv` | Path to the input CSV file. |
| `--output` | CSV stem (e.g. `Template`) | Directory where SKU subfolders and diagrams are saved. |
| `--resolution` | `2560x1440` | Target `WIDTHxHEIGHT` resolution passed to ImageMagick `mogrify -resize`. |
| `--keep-temp` | `False` | Keep downloaded `source.pdf` and intermediate extracted files after processing. |

Example with custom options:
```bash
python process.py --csv my_skus.csv --output extracted_diagrams --resolution 1920x1080 --keep-temp
```

---

## 📁 Code Structure
*   `process.py`: Main python orchestrator mapping CSV rows, managing downloads, executing subprocess CLI tool bindings, and managing directory cleanup.
*   `process.bat`: Windows batch wrapper to check python availability and launch the pipeline.
