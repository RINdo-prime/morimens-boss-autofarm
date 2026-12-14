from __future__ import annotations

import ctypes
from pathlib import Path

import numpy as np
from PIL import Image, ImageTk

from morimens_autofarm.config import (
    DEFAULT_TEMPLATE_KEYS,
    CalibrationConfig,
    NormPoint,
    NormRect,
    SettingsConfig,
    TemplateSpec,
    load_calibration,
    load_settings,
    save_calibration,
)
from morimens_autofarm.ocr import OCRBackend, scan_hub_bosses
from morimens_autofarm.state_machine import BossAutoFarmEngine
from morimens_autofarm.vision import TemplateLibrary
from morimens_autofarm.win32_io import GameIO

_VK_F9 = 0x78


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def crop_and_save_template(
    frame_rgb: np.ndarray,
    pixel_bbox: tuple[int, int, int, int],
    spec_name: str,
    templates_dir: Path,
    calibration: CalibrationConfig,
    color_check: bool = False,
    threshold: float = 0.82,
    pad_ratio: float = 0.08,
    custom_click_point: NormPoint | None = None,
    max_color_diff: float = 28.0,
) -> TemplateSpec:
    frame_h, frame_w = frame_rgb.shape[:2]
    x1, y1, x2, y2 = pixel_bbox
    rx1, rx2 = sorted((max(0, min(frame_w, int(x1))), max(0, min(frame_w, int(x2)))))
    ry1, ry2 = sorted((max(0, min(frame_h, int(y1))), max(0, min(frame_h, int(y2)))))
    if rx2 - rx1 < 4 or ry2 - ry1 < 4:
        raise ValueError("Selected template box is too small (minimum 4x4 pixels).")

    templates_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{spec_name}.png"
    crop = frame_rgb[ry1:ry2, rx1:rx2]
    Image.fromarray(crop).save(templates_dir / filename, format="PNG")

    search_roi = NormRect(
        x1=_clamp01(rx1 / frame_w - pad_ratio),
        y1=_clamp01(ry1 / frame_h - pad_ratio),
        x2=_clamp01(rx2 / frame_w + pad_ratio),
        y2=_clamp01(ry2 / frame_h + pad_ratio),
    )
    spec = TemplateSpec(
        name=spec_name,
        filename=filename,
        ref_width=frame_w,
        ref_height=frame_h,
        search_roi=search_roi,
        threshold=threshold,
        color_check=color_check,
        max_color_diff=max_color_diff,
        click_point=custom_click_point,
    )
    calibration.templates[spec_name] = spec
    return spec


def save_region_roi(
    frame_rgb: np.ndarray,
    pixel_bbox: tuple[int, int, int, int],
    region_name: str,
    calibration: CalibrationConfig,
) -> NormRect:
    frame_h, frame_w = frame_rgb.shape[:2]
    x1, y1, x2, y2 = pixel_bbox
    rx1, rx2 = sorted((max(0, min(frame_w, int(x1))), max(0, min(frame_w, int(x2)))))
    ry1, ry2 = sorted((max(0, min(frame_h, int(y1))), max(0, min(frame_h, int(y2)))))
    if rx2 - rx1 < 10 or ry2 - ry1 < 10:
        raise ValueError("Selected region is too small (minimum 10x10 pixels).")

    roi = NormRect(
        x1=_clamp01(rx1 / frame_w),
        y1=_clamp01(ry1 / frame_h),
        x2=_clamp01(rx2 / frame_w),
        y2=_clamp01(ry2 / frame_h),
    )
    if region_name == "support_list_roi":
        calibration.support_list_roi = roi
    else:
        raise ValueError(f"Unsupported region name: {region_name}")
    return roi


def run_calibration_wizard(config_dir: Path, io: GameIO, ocr: OCRBackend) -> None:
    import tkinter as tk
    from tkinter import messagebox

    cal_path = config_dir / "calibration.json"
    settings_path = config_dir / "settings.json"
    templates_dir = config_dir / "templates"
    calibration = load_calibration(cal_path)
    settings = load_settings(settings_path) if settings_path.exists() else SettingsConfig()

    root = tk.Tk()
    root.title("忘却前夜 诸世垂临 — 模板采集与识别校准向导")
    root.geometry("1420x820")

    canvas_w, canvas_h = 1040, 585
    state: dict[str, object] = {
        "frame": None,
        "photo": None,
        "scale_x": 1.0,
        "scale_y": 1.0,
        "drag_start": None,
        "rect_id": None,
        "selected_bbox": None,
        "custom_click": None,
        "click_marker_id": None,
        "f9_was_down": False,
        "overlay_ids": [],
    }

    # Layout frames
    left_frame = tk.Frame(root, width=330, padx=8, pady=8)
    left_frame.pack(side=tk.LEFT, fill=tk.Y)
    right_frame = tk.Frame(root, padx=8, pady=8)
    right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

    tk.Label(left_frame, text="采集项目清单 (点击切换)", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
    listbox = tk.Listbox(left_frame, width=44, height=28, font=("Microsoft YaHei UI", 9))
    listbox.pack(fill=tk.BOTH, expand=True, pady=(4, 8))

    info_var = tk.StringVar(value="点击「截取游戏画面 (F9)」抓取当前游戏画面，左键拖拽框选目标。")
    tk.Label(right_frame, textvariable=info_var, anchor="w", justify="left", font=("Microsoft YaHei UI", 10), fg="#1a4d8f").pack(fill=tk.X, pady=(0, 6))

    toolbar = tk.Frame(right_frame)
    toolbar.pack(fill=tk.X, pady=(0, 6))

    canvas = tk.Canvas(right_frame, width=canvas_w, height=canvas_h, bg="#1e1e1e", cursor="crosshair")
    canvas.pack()

    log_box = tk.Text(right_frame, height=8, font=("Consolas", 9), bg="#111111", fg="#e0e0e0")
    log_box.pack(fill=tk.BOTH, expand=True, pady=(6, 0))

    def append_log(msg: str) -> None:
        log_box.insert(tk.END, msg + "\n")
        log_box.see(tk.END)

    def current_item() -> dict:
        sel = listbox.curselection()
        idx = int(sel[0]) if sel else 0
        return DEFAULT_TEMPLATE_KEYS[idx]

    def refresh_list(select_idx: int | None = None) -> None:
        prev = listbox.curselection()
        target_idx = select_idx if select_idx is not None else (int(prev[0]) if prev else 0)
        listbox.delete(0, tk.END)
        for item in DEFAULT_TEMPLATE_KEYS:
            key = item["key"]
            if item["kind"] == "region":
                done = True
            else:
                done = key in calibration.templates and (templates_dir / f"{key}.png").exists()
            badge = "[已采]" if done else ("[必填]" if item["required"] else "[可选]")
            listbox.insert(tk.END, f"{badge} {key} — {item['label'][:22]}")
        target_idx = max(0, min(len(DEFAULT_TEMPLATE_KEYS) - 1, target_idx))
        listbox.selection_set(target_idx)
        listbox.activate(target_idx)
        update_prompt()

    def update_prompt(_evt=None) -> None:
        item = current_item()
        extra = " | 可右键点击画面设置安全空白点击点" if item["allow_custom_click"] else ""
        info_var.set(f"当前项 [{item['key']}]: {item['label']}{extra}")
        clear_selection()

    def clear_overlays() -> None:
        for oid in state["overlay_ids"]:  # type: ignore[union-attr]
            canvas.delete(oid)
        state["overlay_ids"] = []

    def clear_selection() -> None:
        if state["rect_id"] is not None:
            canvas.delete(state["rect_id"])
            state["rect_id"] = None
        if state["click_marker_id"] is not None:
            canvas.delete(state["click_marker_id"])
            state["click_marker_id"] = None
        state["selected_bbox"] = None
        state["custom_click"] = None

    def capture_frame() -> None:
        try:
            frame = io.capture_client()
        except Exception as exc:
            append_log(f"[错误] 抓取游戏窗口失败: {exc}")
            messagebox.showerror("抓屏失败", f"未能抓取游戏窗口「{settings.window_title}」：\n{exc}")
            return
        clear_overlays()
        clear_selection()
        fh, fw = frame.shape[:2]
        scale = min(canvas_w / fw, canvas_h / fh)
        disp_w = max(1, int(round(fw * scale)))
        disp_h = max(1, int(round(fh * scale)))
        state["frame"] = frame
        state["scale_x"] = fw / float(disp_w)
        state["scale_y"] = fh / float(disp_h)
        pil_disp = Image.fromarray(frame).resize((disp_w, disp_h), Image.Resampling.BILINEAR)
        photo = ImageTk.PhotoImage(pil_disp)
        state["photo"] = photo
        canvas.delete("all")
        canvas.create_image(0, 0, anchor=tk.NW, image=photo)
        append_log(f"[抓屏] 已捕获客户区 {fw}x{fh}（画布显示 {disp_w}x{disp_h}）")

    def on_mouse_down(evt) -> None:
        if state["frame"] is None:
            return
        state["drag_start"] = (evt.x, evt.y)
        if state["rect_id"] is not None:
            canvas.delete(state["rect_id"])
        state["rect_id"] = canvas.create_rectangle(evt.x, evt.y, evt.x, evt.y, outline="#ffd43b", width=2)

    def on_mouse_drag(evt) -> None:
        if state["drag_start"] is None or state["rect_id"] is None:
            return
        sx, sy = state["drag_start"]  # type: ignore[misc]
        canvas.coords(state["rect_id"], sx, sy, evt.x, evt.y)

    def on_mouse_up(evt) -> None:
        if state["drag_start"] is None or state["frame"] is None:
            return
        sx, sy = state["drag_start"]  # type: ignore[misc]
        state["drag_start"] = None
        scale_x = float(state["scale_x"])
        scale_y = float(state["scale_y"])
        px1 = int(round(sx * scale_x))
        py1 = int(round(sy * scale_y))
        px2 = int(round(evt.x * scale_x))
        py2 = int(round(evt.y * scale_y))
        state["selected_bbox"] = (px1, py1, px2, py2)
        append_log(f"[选区] 像素坐标 ({min(px1, px2)}, {min(py1, py2)}) -> ({max(px1, px2)}, {max(py1, py2)})")

    def on_right_click(evt) -> None:
        if state["frame"] is None:
            return
        item = current_item()
        if not item["allow_custom_click"]:
            return
        frame: np.ndarray = state["frame"]  # type: ignore[assignment]
        fh, fw = frame.shape[:2]
        px = max(0, min(fw - 1, int(round(evt.x * float(state["scale_x"])))))
        py = max(0, min(fh - 1, int(round(evt.y * float(state["scale_y"])))))
        state["custom_click"] = NormPoint(x=px / float(fw), y=py / float(fh))
        if state["click_marker_id"] is not None:
            canvas.delete(state["click_marker_id"])
        r = 6
        state["click_marker_id"] = canvas.create_oval(evt.x - r, evt.y - r, evt.x + r, evt.y + r, outline="#00e5ff", width=2)
        append_log(f"[自定义点击点] ({px}, {py}) -> 归一化 ({px / fw:.3f}, {py / fh:.3f})")

    def save_current() -> None:
        if state["frame"] is None or state["selected_bbox"] is None:
            messagebox.showwarning("未框选", "请先截取游戏画面并用鼠标左键拖拽框选目标区域。")
            return
        item = current_item()
        frame: np.ndarray = state["frame"]  # type: ignore[assignment]
        bbox: tuple[int, int, int, int] = state["selected_bbox"]  # type: ignore[assignment]
        try:
            if item["kind"] == "region":
                roi = save_region_roi(frame, bbox, item["key"], calibration)
                append_log(f"[保存区域] {item['key']} = {roi}")
            else:
                spec = crop_and_save_template(
                    frame_rgb=frame,
                    pixel_bbox=bbox,
                    spec_name=item["key"],
                    templates_dir=templates_dir,
                    calibration=calibration,
                    color_check=bool(item["color_check"]),
                    threshold=float(item["default_threshold"]),
                    custom_click_point=state["custom_click"],  # type: ignore[arg-type]
                    max_color_diff=float(item.get("max_color_diff", 28.0)),
                )
                append_log(f"[保存模板] {spec.name} -> {spec.filename} (color_check={spec.color_check})")
            save_calibration(cal_path, calibration)
            cur_idx = int(listbox.curselection()[0]) if listbox.curselection() else 0
            next_idx = min(len(DEFAULT_TEMPLATE_KEYS) - 1, cur_idx + 1)
            refresh_list(select_idx=next_idx)
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc))

    def delete_current() -> None:
        item = current_item()
        key = item["key"]
        if item["kind"] == "region":
            append_log("[提示] 区域项不可删除，可直接重新框选覆盖。")
            return
        calibration.templates.pop(key, None)
        p = templates_dir / f"{key}.png"
        p.unlink(missing_ok=True)
        save_calibration(cal_path, calibration)
        append_log(f"[删除模板] 已移除 {key}")
        refresh_list()

    def run_live_test() -> None:
        capture_frame()
        if state["frame"] is None:
            return
        frame: np.ndarray = state["frame"]  # type: ignore[assignment]
        lib = TemplateLibrary(templates_dir, calibration.templates)
        engine = BossAutoFarmEngine(io=io, ocr=ocr, settings=settings, calibration=calibration, templates=lib, dry_run=True)
        phase, matches, hub_cards = engine.inspect_frame(frame)
        append_log(f"=== 实时识别测试: 判定阶段 = {phase.value} ===")
        if not matches:
            append_log("  (未命中任何已采集模板)")
        sx = float(state["scale_x"])
        sy = float(state["scale_y"])
        for name, m in matches.items():
            append_log(f"  命中 {name}: score={m.score:.3f}, color_diff={m.color_diff:.1f}, click={m.click_xy}")
            x1, y1, x2, y2 = m.bbox
            oid = canvas.create_rectangle(x1 / sx, y1 / sy, x2 / sx, y2 / sy, outline="#40c057", width=2)
            tid = canvas.create_text(x1 / sx + 4, max(8, y1 / sy - 10), text=f"{name} ({m.score:.2f})", fill="#40c057", anchor="w")
            state["overlay_ids"].extend([oid, tid])  # type: ignore[union-attr]
        if not hub_cards:
            hub_cards = scan_hub_bosses(frame, calibration.boss_slots, ocr)
        append_log("  [诸世垂临 4 Boss OCR 试读]:")
        for c in hub_cards:
            append_log(f"    Boss {c.slot_id} ({c.title or '-'}): {c.state.value} rem={c.remaining}/{c.total} raw=({c.raw_count!r})")

    def poll_global_f9() -> None:
        try:
            down = bool(ctypes.windll.user32.GetAsyncKeyState(_VK_F9) & 0x8000)
            if down and not state["f9_was_down"]:
                capture_frame()
            state["f9_was_down"] = down
        except Exception:
            pass
        root.after(120, poll_global_f9)

    tk.Button(toolbar, text="截取游戏画面 (F9)", command=capture_frame, bg="#1971c2", fg="white", padx=10).pack(side=tk.LEFT, padx=3)
    tk.Button(toolbar, text="保存当前选区", command=save_current, bg="#2f9e44", fg="white", padx=10).pack(side=tk.LEFT, padx=3)
    tk.Button(toolbar, text="实时识别测试", command=run_live_test, bg="#e8590c", fg="white", padx=10).pack(side=tk.LEFT, padx=3)
    tk.Button(toolbar, text="删除当前模板", command=delete_current, padx=8).pack(side=tk.LEFT, padx=3)
    tk.Button(toolbar, text="完成并关闭", command=root.destroy, padx=8).pack(side=tk.RIGHT, padx=3)

    listbox.bind("<<ListboxSelect>>", update_prompt)
    canvas.bind("<ButtonPress-1>", on_mouse_down)
    canvas.bind("<B1-Motion>", on_mouse_drag)
    canvas.bind("<ButtonRelease-1>", on_mouse_up)
    canvas.bind("<Button-3>", on_right_click)

    refresh_list(select_idx=0)
    append_log("提示：你可以一边在游戏里手动打 1 把，一边在每个关键界面按 F9 截屏并框选对应模板。")
    root.after(200, poll_global_f9)
    root.mainloop()
