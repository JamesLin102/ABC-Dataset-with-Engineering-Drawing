import sys
import os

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


def map_step_to_output(step_path, step_root, output_root):
    rel = os.path.relpath(step_path, step_root)
    rel_dir = os.path.dirname(rel)
    base = os.path.basename(rel)
    if base.lower().endswith(".step"):
        base = base[:-5]
    base = base.replace("_step_", "_pdf_")
    out_dir = os.path.join(output_root, rel_dir)
    os.makedirs(out_dir, exist_ok=True)
    return out_dir, base


def build_svg_document(svg_body, width, height, stroke_width=0.2, unit="px", wrap_group=True):
    if unit:
        width_attr = f"{width}{unit}"
        height_attr = f"{height}{unit}"
    else:
        width_attr = str(width)
        height_attr = str(height)

    if wrap_group:
        content = f'<g stroke="black" fill="none" stroke-width="{stroke_width}">\n{svg_body}\n</g>\n'
    else:
        content = f"{svg_body}\n"

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="{width_attr}" height="{height_attr}" '
        f'viewBox="0 0 {width} {height}">\n'
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="white"/>\n'
        f"{content}"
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


def generate_drawing_from_step(step_path, output_dir, output_base):
    print(f"Processing: {step_path}")
    os.makedirs(output_dir, exist_ok=True)
    doc = App.newDocument("DrawingDoc")

    try:
        shape = Part.Shape()
        shape.read(step_path)
        feature = doc.addObject("Part::Feature", "MyPart")
        feature.Shape = shape

        bbox = feature.Shape.BoundBox
        max_length = max(bbox.XLength, bbox.YLength, bbox.ZLength)
        print(f"  -> Max model length: {max_length:.2f} mm")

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
        print(f"  -> Projected max: {max_w:.2f} x {max_h:.2f} mm, scale: {dynamic_scale:.4f}")

        doc.recompute()

        output_pdf_path = os.path.join(output_dir, output_base + ".pdf")
        output_png_path = os.path.join(output_dir, output_base + ".png")
        temp_svg = os.path.join(output_dir, output_base + "_temp.svg")
        print("Assembling SVG content...")

        svg_body = ""

        template_svg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_freecad_user", "TestTemplate.svg")
        if os.path.exists(template_svg_path):
            try:
                with open(template_svg_path, "r", encoding="utf-8") as tf:
                    template_raw = tf.read()
                template_raw = TechDraw.removeSvgTags(template_raw)
                svg_body += template_raw + "\n"
                print(f"  -> Template added: {template_svg_path}")
            except Exception as e:
                print(f"Template read failed, skipped: {e}")

        try:
            for name, config in view_configs.items():
                try:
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
                except Exception as e:
                    print(f"View {name} projection failed: {e}")

            if not svg_body:
                raise ValueError("All projections are empty. Check model geometry.")

            with open(temp_svg, "w", encoding="utf-8") as f:
                f.write(build_svg_document(svg_body, 297, 210, 0.2, unit="mm"))
            print("  -> SVG temp file created")

        except Exception as e:
            print(f"SVG assembly failed: {e}")
            raise e

        write_svg_to_pdf_png(temp_svg, pdf_path=output_pdf_path, png_path=output_png_path, png_dpi=300)
        print(f"  -> PDF created: {output_pdf_path}")
        print(f"  -> PNG created: {output_png_path}")
        print("")

        if os.path.exists(temp_svg):
            os.remove(temp_svg)

    finally:
        App.closeDocument(doc.Name)


if __name__ == "__main__":
    base_dir = os.path.dirname(os.path.abspath(__file__))
    ensure_freecad_user_dirs()
    step_root = os.path.join(base_dir, "abc_0000_step_v00")
    output_root = os.path.join(base_dir, "abc_0000_img_v00")
    os.makedirs(output_root, exist_ok=True)

    test_step_file = os.path.join(
        step_root,
        "00000000",
        "00000000_290a9120f9f249a7a05cfe9c_step_000.step",
    )
    output_dir, output_base = map_step_to_output(test_step_file, step_root, output_root)

    print(f"Looking for STEP file: {test_step_file}")
    if os.path.exists(test_step_file):
        generate_drawing_from_step(test_step_file, output_dir, output_base)
    else:
        print(f"STEP file not found: {test_step_file}")
