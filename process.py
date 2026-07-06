import csv
import os
import subprocess
import requests
import shutil
import re
import sys

# Configuration
CSV_FILE = "Template.csv"

def sanitize_filename(filename):
    # Remove invalid characters for Windows filenames
    return re.sub(r'[\\/*?:"<>|]', "_", filename).strip()

def run_tool(cmd, cwd=None, use_shell=False):
    try:
        if isinstance(cmd, list):
            cmd_str = " ".join(cmd)
        else:
            cmd_str = cmd
            use_shell = True # String commands usually need shell for wildcards
            
        print(f"    Running: {cmd_str}")
        result = subprocess.run(cmd, cwd=cwd, shell=use_shell, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"    Tool returned error (code {result.returncode}): {result.stderr}")
        return result
    except Exception as e:
        print(f"    Error running command: {e}")
        return None

def process_row(name, url, tools, output_dir):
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

    # 3. Delete PDF after extraction
    if os.path.exists(pdf_path):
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
        print(f"    Converting to high-resolution PNG (1440p)...")
        # Upscale to 1440p width (2560) or height (1440)
        # Using -filter Lanczos for better quality during upscale
        run_tool(f"{tools['mogrify']} -format png -filter Lanczos -resize 2560x1440 -quality 100 *.ppm", cwd=folder_path)
        
        diagram_png = diagram_ppm.replace(".ppm", ".png")
        if os.path.exists(os.path.join(folder_path, diagram_png)):
            shutil.copy(os.path.join(folder_path, diagram_png), os.path.join(folder_path, "temp_diagram.png"))
            print(f"    Saved diagram.")
    else:
        print("    Could not find enough images to identify a diagram. Converting all to 1440p...")
        run_tool(f"{tools['mogrify']} -format png -filter Lanczos -resize 2560x1440 -quality 100 *.ppm", cwd=folder_path)

    # b. Cleanup - Keeping ONLY the diagram
    print(f"    Performing cleanup (keeping only the diagram)...")
    
    saved = False
    if os.path.exists(os.path.join(folder_path, "temp_diagram.png")):
        shutil.move(os.path.join(folder_path, "temp_diagram.png"), os.path.join(folder_path, f"{sku_folder}.png"))
        saved = True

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
        except:
            pass

    if saved:
        print(f"    Done. Kept only: {sku_folder}.png")
    else:
        print(f"    Done. Folder cleaned (no diagram found).")


def main():
    tools = {
        "pdfimages": "pdfimages",
        "mogrify": "mogrify"
    }

    # Verify dependencies are in PATH
    for tool_name, tool_cmd in tools.items():
        if shutil.which(tool_cmd) is None:
            print(f"Warning: '{tool_name}' was not found in your system PATH.")
            print(f"Please ensure it is installed and added to PATH for proper execution.")

    if not os.path.exists(CSV_FILE):
        print(f"Error: {CSV_FILE} not found.")
        return

    # Create main output folder based on CSV name
    output_dir = os.path.splitext(CSV_FILE)[0]
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)
        print(f"Created main output folder: {output_dir}")

    with open(CSV_FILE, mode='r', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        for row in reader:
            if len(row) >= 2:
                name = row[0].strip()
                url = row[1].strip()
                if name and url.startswith("http"):
                    process_row(name, url, tools, output_dir)

    print("\nAll tasks completed!")

if __name__ == "__main__":
    main()
