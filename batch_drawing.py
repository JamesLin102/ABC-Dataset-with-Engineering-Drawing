import sys
import os
import time
import argparse
import subprocess
from datetime import datetime

FREECADPATH = r"C:\Program Files\FreeCAD 1.0\bin"

if not os.path.exists(FREECADPATH):
    print(f"FreeCAD path not found: {FREECADPATH}")
else:
    sys.path.append(FREECADPATH)
    if os.name == "nt":
        if sys.version_info >= (3, 8):
            os.add_dll_directory(FREECADPATH)
        os.environ["PATH"] = FREECADPATH + os.pathsep + os.environ.get("PATH", "")

try:
    import FreeCAD as App
    import Part
    import TechDraw
    import importSVG
except ImportError as e:
    print("Failed to import FreeCAD modules. Check installation and paths.")
    print(f"Last sys.path entry: {sys.path[-1]}")
    raise e


def ensure_freecad_user_dirs():
    """Ensure FreeCAD has writable user/temp directories."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    fallback_dir = os.path.join(base_dir, "_freecad_user")
    os.makedirs(fallback_dir, exist_ok=True)

    try:
        user_dir = App.getUserAppDataDir()
    except Exception:
        user_dir = ""

    if (not user_dir) or (user_dir == "/") or (not os.path.isdir(user_dir)):
        if hasattr(App, "setUserAppDataDir"):
            App.setUserAppDataDir(fallback_dir)
        elif hasattr(App, "ConfigSet"):
            App.ConfigSet("UserAppData", fallback_dir)
        else:
            os.environ["APPDATA"] = fallback_dir
            os.environ["USERPROFILE"] = fallback_dir

    if hasattr(App, "setTempPath"):
        App.setTempPath(fallback_dir)

    try:
        prefs = App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw")
        prefs.SetString("TemplateDir", fallback_dir)
    except Exception:
        pass

    try:
        general = App.ParamGet("User parameter:BaseApp/Preferences/General")
        general.SetString("TempPath", fallback_dir)
        general.SetString("UserAppData", fallback_dir)
    except Exception:
        pass

    try:
        from PySide2 import QtCore

        QtCore.QDir.setCurrent(fallback_dir)
    except Exception:
        pass
    try:
        os.chdir(fallback_dir)
    except Exception:
        pass


def project_bbox(shape_bbox, direction):
    d = App.Vector(*direction)
    if d.Length == 0:
        return (0.0, 0.0, 0.0, 0.0)
    d.normalize()
    up = App.Vector(0, 0, 1)
    if abs(d.dot(up)) > 0.9:
        up = App.Vector(0, 1, 0)
    x_axis = up.cross(d)
    if x_axis.Length == 0:
        x_axis = App.Vector(1, 0, 0)
    x_axis.normalize()
    y_axis = d.cross(x_axis)
    if y_axis.Length == 0:
        y_axis = App.Vector(0, 1, 0)
    y_axis.normalize()

    corners = [
        App.Vector(shape_bbox.XMin, shape_bbox.YMin, shape_bbox.ZMin),
        App.Vector(shape_bbox.XMin, shape_bbox.YMin, shape_bbox.ZMax),
        App.Vector(shape_bbox.XMin, shape_bbox.YMax, shape_bbox.ZMin),
        App.Vector(shape_bbox.XMin, shape_bbox.YMax, shape_bbox.ZMax),
        App.Vector(shape_bbox.XMax, shape_bbox.YMin, shape_bbox.ZMin),
        App.Vector(shape_bbox.XMax, shape_bbox.YMin, shape_bbox.ZMax),
        App.Vector(shape_bbox.XMax, shape_bbox.YMax, shape_bbox.ZMin),
        App.Vector(shape_bbox.XMax, shape_bbox.YMax, shape_bbox.ZMax),
    ]
    xs = [c.dot(x_axis) for c in corners]
    ys = [c.dot(y_axis) for c in corners]
    return (min(xs), min(ys), max(xs), max(ys))


def build_svg_document(svg_body, width, height, stroke_width=0.2, unit="mm"):
    width_attr = f"{width}{unit}" if unit else str(width)
    height_attr = f"{height}{unit}" if unit else str(height)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="{width_attr}" height="{height_attr}" '
        f'viewBox="0 0 {width} {height}">\n'
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="white"/>\n'
        f'<g stroke="black" fill="none" stroke-width="{stroke_width}">\n'
        f"{svg_body}\n"
        "</g>\n"
        "</svg>\n"
    )


def write_svg_to_pdf_png(svg_path, pdf_path=None, png_path=None, png_dpi=300):
    from svglib.svglib import svg2rlg
    from reportlab.graphics import renderPDF, renderPM

    drawing = svg2rlg(svg_path)
    if pdf_path:
        renderPDF.drawToFile(drawing, pdf_path)
    if png_path:
        renderPM.drawToFile(drawing, png_path, fmt="PNG", dpi=png_dpi)


def generate_drawing_from_step(step_path, pdf_path, png_path=None):
    if png_path is None:
        png_path = os.path.splitext(pdf_path)[0] + ".png"
    os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
    doc = App.newDocument("DrawingDoc")

    try:
        shape = Part.Shape()
        shape.read(step_path)
        feature = doc.addObject("Part::Feature", "MyPart")
        feature.Shape = shape

        bbox = feature.Shape.BoundBox

        page_w = 297.0
        page_h = 210.0

        safe_left = page_w * 0.0209
        safe_top = page_h * 0.0296
        safe_right = page_w * 0.4684
        safe_bottom = page_h * 0.9066

        shift_x = page_w * 0.30
        safe_left += shift_x
        safe_right += shift_x

        col_gap = 10.0
        row_gap = 10.0
        usable_w = safe_right - safe_left
        usable_h = safe_bottom - safe_top

        inset_w = usable_w * 0.05
        inset_h = usable_h * 0.05
        safe_left += inset_w
        safe_right -= inset_w
        safe_top += inset_h
        safe_bottom -= inset_h
        usable_w = safe_right - safe_left
        usable_h = safe_bottom - safe_top

        col_w = (usable_w - col_gap) / 2.0
        row_h = (usable_h - row_gap) / 2.0

        view_configs = {
            "Front": {"dir": (0, -1, 0), "x": safe_left + col_w * 0.5, "y": safe_top + row_h * 0.5},
            "Top": {"dir": (0, 0, 1), "x": safe_left + col_w * 0.5, "y": safe_top + row_h * 1.5 + row_gap},
            "Right": {"dir": (1, 0, 0), "x": safe_left + col_w * 1.5 + col_gap, "y": safe_top + row_h * 0.5},
            "Iso": {"dir": (1, -1, 1), "x": safe_left + col_w * 1.5 + col_gap, "y": safe_top + row_h * 1.5 + row_gap},
        }

        center_x = (safe_left + safe_right) * 0.5
        center_y = (safe_top + safe_bottom) * 0.5
        for v in view_configs.values():
            v["x"] = center_x + (v["x"] - center_x) * 0.8
            v["y"] = center_y + (v["y"] - center_y) * 0.8

        proj_boxes = {}
        max_w = 0.0
        max_h = 0.0
        for name, config in view_configs.items():
            b = project_bbox(bbox, config["dir"])
            proj_boxes[name] = b
            w = max(0.001, b[2] - b[0])
            h = max(0.001, b[3] - b[1])
            if w > max_w:
                max_w = w
            if h > max_h:
                max_h = h

        cell_w = col_w
        cell_h = row_h
        dynamic_scale = min(cell_w / max_w, cell_h / max_h) * 0.9

        doc.recompute()

        temp_svg = pdf_path.replace(".pdf", "_temp.svg")
        temp_pdf = pdf_path + ".tmp"
        temp_png = png_path + ".tmp"
        svg_body = ""

        template_svg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_freecad_user", "TestTemplate.svg")
        if os.path.exists(template_svg_path):
            with open(template_svg_path, "r", encoding="utf-8") as tf:
                template_raw = tf.read()
            template_raw = TechDraw.removeSvgTags(template_raw)
            svg_body += template_raw + "\n"

        for name, config in view_configs.items():
            view_svg = TechDraw.projectToSVG(feature.Shape, App.Vector(*config["dir"]))
            if view_svg:
                view_svg = TechDraw.removeSvgTags(view_svg)
                b = proj_boxes.get(name, (0.0, 0.0, 0.0, 0.0))
                cx = (b[0] + b[2]) * 0.5
                cy = (b[1] + b[3]) * 0.5
                tx = config["x"] - cx * dynamic_scale
                ty = config["y"] - cy * dynamic_scale
                svg_body += (
                    f'<g transform="translate({tx},{ty}) scale({dynamic_scale})">'
                    + view_svg
                    + "</g>\n"
                )

        if not svg_body:
            raise ValueError("All projections are empty. Check model geometry.")

        with open(temp_svg, "w", encoding="utf-8") as f:
            f.write(build_svg_document(svg_body, 297, 210, 0.2, unit="mm"))

        write_svg_to_pdf_png(temp_svg, pdf_path=temp_pdf, png_path=temp_png, png_dpi=300)

        if os.path.exists(temp_svg):
            os.remove(temp_svg)
        if os.path.exists(pdf_path):
            os.remove(pdf_path)
        if os.path.exists(png_path):
            os.remove(png_path)
        os.replace(temp_pdf, pdf_path)
        os.replace(temp_png, png_path)

    finally:
        App.closeDocument(doc.Name)


def map_step_to_output_paths(step_path, step_root, output_root):
    rel = os.path.relpath(step_path, step_root)
    rel_dir = os.path.dirname(rel)
    base = os.path.basename(rel)
    if base.lower().endswith(".step"):
        base = base[:-5]
    base = base.replace("_step_", "_pdf_")
    output_dir = os.path.join(output_root, rel_dir)
    os.makedirs(output_dir, exist_ok=True)
    pdf_path = os.path.join(output_dir, base + ".pdf")
    png_path = os.path.join(output_dir, base + ".png")
    return pdf_path, png_path


def find_step_files(step_root):
    for root, _, files in os.walk(step_root):
        for name in files:
            if name.lower().endswith(".step"):
                yield os.path.join(root, name)


def write_log(log_path, lines):
    with open(log_path, "a", encoding="utf-8") as f:
        for line in lines:
            f.write(line + "\n")
        f.flush()


def parse_args():
    parser = argparse.ArgumentParser(description="Batch STEP -> engineering drawing (PDF + PNG) generator")
    parser.add_argument("--workers", type=int, default=1, help="Number of parallel worker processes")
    parser.add_argument("--step-root", default=None, help="STEP root directory")
    parser.add_argument("--output-root", default=None, help="Output root directory for PDF + PNG")
    parser.add_argument(
        "--single-step",
        default=None,
        help="Internal use: process exactly one STEP file path",
    )
    parser.add_argument(
        "--single-pdf",
        default=None,
        help="Internal use: output PDF path for --single-step",
    )
    return parser.parse_args()


def run_single(step_path, pdf_path):
    ensure_freecad_user_dirs()
    generate_drawing_from_step(step_path, pdf_path)


def main():
    args = parse_args()
    base_dir = os.path.dirname(os.path.abspath(__file__))
    step_root = args.step_root or os.path.join(base_dir, "abc_0000_step_v00")
    output_root = args.output_root or os.path.join(base_dir, "abc_0000_img_v00")
    log_path = os.path.join(base_dir, "batch_drawing.log")
    timeout_seconds = 300.0
    workers = max(1, int(args.workers))

    if args.single_step:
        if not args.single_pdf:
            raise ValueError("--single-pdf is required when --single-step is set")
        run_single(args.single_step, args.single_pdf)
        return

    ensure_freecad_user_dirs()

    if not os.path.isdir(step_root):
        print(f"STEP root not found: {step_root}")
        return

    os.makedirs(output_root, exist_ok=True)

    total = 0
    ok = 0
    skipped = 0
    failed = 0

    step_files = list(find_step_files(step_root))
    step_iter = iter(step_files)
    total = len(step_files)

    script_path = os.path.abspath(__file__)
    running = []

    while True:
        while len(running) < workers:
            try:
                step_path = next(step_iter)
            except StopIteration:
                break
            pdf_path, _ = map_step_to_output_paths(step_path, step_root, output_root)
            cmd = [
                sys.executable,
                script_path,
                "--single-step",
                step_path,
                "--single-pdf",
                pdf_path,
            ]
            proc = subprocess.Popen(cmd)
            running.append(
                {
                    "proc": proc,
                    "step_path": step_path,
                    "pdf_path": pdf_path,
                    "started": time.monotonic(),
                }
            )

        if not running:
            break

        now = time.monotonic()
        next_running = []
        for item in running:
            proc = item["proc"]
            step_path = item["step_path"]
            pdf_path = item["pdf_path"]
            elapsed = now - item["started"]

            rc = proc.poll()
            if rc is not None:
                if rc == 0:
                    ok += 1
                else:
                    failed += 1
                    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    write_log(
                        log_path,
                        [f"[{ts}] [FAIL] {step_path} -> {pdf_path} | return_code={rc}"],
                    )
                continue

            if elapsed > timeout_seconds:
                skipped += 1
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                write_log(
                    log_path,
                    [f"[{ts}] [SKIP_TIMEOUT] {step_path} -> {pdf_path} | timeout=300s"],
                )
                continue

            next_running.append(item)

        running = next_running
        if running:
            time.sleep(0.2)

    finished = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{finished}] Done. total={total}, ok={ok}, skipped={skipped}, failed={failed}")



if __name__ == "__main__":
    main()
