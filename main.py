from __future__ import annotations

import argparse
import logging
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except Exception:
                pass


_configure_stdio()

try:
    from morimens_autofarm.calibrate import run_calibration_wizard
    from morimens_autofarm.config import (
        CalibrationConfig,
        load_calibration,
        load_settings,
        save_settings,
    )
    from morimens_autofarm.ocr import EVENT_DISPLAY_NAMES, WindowsOcrWorker, detect_event_hub_title, scan_hub_bosses
    from morimens_autofarm.state_machine import BossAutoFarmEngine
    from morimens_autofarm.vision import TemplateLibrary
    from morimens_autofarm.win32_io import Win32GameIO
except ModuleNotFoundError as _missing_mod:
    _MISSING_DEP_NAME: str | None = getattr(_missing_mod, "name", str(_missing_mod))
else:
    _MISSING_DEP_NAME = None


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="《忘却前夜》三周年「群星阖眼 / 诸世垂临」双活动 Boss 分身全自动刷取工具 (Windows Steam)"
    )
    parser.add_argument("--calibrate", action="store_true", help="打开图形化模板采集与实时测试向导")
    parser.add_argument("--test-hub", action="store_true", help="测试当前游戏「群星阖眼 / 诸世垂临」界面的 4 Boss OCR 识别结果（不点击）")
    parser.add_argument("--dry-run", action="store_true", help="演练模式：只识别并打印将要执行的操作，不移动鼠标")
    parser.add_argument(
        "--event",
        choices=("auto", "zhushi", "qunxing"),
        default=None,
        help="指定活动主页：auto（默认，自动同时适配群星阖眼与诸世垂临）/ zhushi（仅诸世垂临）/ qunxing（仅群星阖眼）",
    )
    parser.add_argument("--bosses", type=str, default=None, help="指定刷取 Boss 槽位顺序，例如 1,2,3 或 2,3")
    parser.add_argument("--max-runs", type=int, default=None, help="限制本次最多完成的战斗局数")
    parser.add_argument("--cooldown", type=float, default=None, help="覆盖每次点击后的最小冷却间隔秒数（网络较卡时可设 2.0~3.0）")
    parser.add_argument("--poll", type=float, default=None, help="覆盖每轮截屏识别间隔秒数（默认 0.8）")
    parser.add_argument("--background-input", action="store_true", help="强制开启后台不抢鼠标模式（PostMessageWithWindowPos，现已默认开启）")
    parser.add_argument("--foreground", action="store_true", help="切换回传统前台 SendInput 点击模式（会移动鼠标并置前游戏窗口）")
    parser.add_argument("--no-countdown", action="store_true", help="跳过启动 3 秒倒计时立即运行")
    parser.add_argument("--pid-file", type=Path, default=None, help="写入当前运行进程 PID 文件，便于一键停止后台脚本")
    parser.add_argument("--config-dir", type=Path, default=Path("config"), help="配置与模板目录（默认 ./config）")
    return parser


def _setup_logging(log_dir: Path) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    handlers: list[logging.Handler] = [logging.FileHandler(log_file, encoding="utf-8")]
    if sys.stdout is not None:
        handlers.insert(0, logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
        force=True,
    )
    return log_file


def _validate_required_templates(calibration: CalibrationConfig, templates_dir: Path, support_select_mode: str = "first_filtered") -> list[str]:
    missing: list[str] = []
    for key in ("start_battle_btn", "auto_off"):
        if key not in calibration.templates or not (templates_dir / calibration.templates[key].filename).exists():
            missing.append(key)
    if support_select_mode == "first_filtered":
        has_support = any(
            k in calibration.templates and (templates_dir / calibration.templates[k].filename).exists()
            for k in ("support_refresh_btn", "support_confirm_btn")
        )
        if not has_support:
            missing.append("support_refresh_btn 或 support_confirm_btn (默认直选第 1 位助战模式必填其一)")
    else:
        has_support = any(
            k.startswith("support_")
            and k not in {"support_slot_btn", "support_confirm_btn", "support_refresh_btn"}
            and (templates_dir / spec.filename).exists()
            for k, spec in calibration.templates.items()
        )
        if not has_support:
            missing.append("support_1..4 (match_portrait 模式至少采集 1 个助战头像)")
    has_settlement = any(
        k.startswith("settlement_") and (templates_dir / spec.filename).exists()
        for k, spec in calibration.templates.items()
    )
    if not has_settlement:
        missing.append("settlement_1 (至少采集 1 个结算界面)")
    return missing


def _parse_boss_order(raw: str) -> list[int]:
    items = [int(part.strip()) for part in raw.split(",") if part.strip()]
    if not items or any(i not in (1, 2, 3, 4) for i in items):
        raise ValueError(f"--bosses 必须由 1~4 组成，当前值: {raw!r}")
    return items


def main(argv: list[str] | None = None) -> int:
    if _MISSING_DEP_NAME is not None:
        print(f"[缺少依赖] 未安装 Python 依赖包：{_MISSING_DEP_NAME}")
        print("请先双击目录中的「一键安装依赖.bat」（或运行：python -m pip install -r requirements.txt），安装后再启动。")
        return 3

    args = build_arg_parser().parse_args(argv)
    config_dir: Path = args.config_dir
    settings_path = config_dir / "settings.json"
    cal_path = config_dir / "calibration.json"
    templates_dir = config_dir / "templates"

    settings = load_settings(settings_path)
    if not settings_path.exists():
        save_settings(settings_path, settings)
    calibration = load_calibration(cal_path)

    if args.bosses is not None:
        settings.boss_order = _parse_boss_order(args.bosses)
    if args.event is not None:
        settings.event_mode = args.event
    if args.cooldown is not None:
        settings.click_cooldown_sec = max(0.0, float(args.cooldown))
    if args.poll is not None:
        settings.poll_interval_sec = max(0.1, float(args.poll))

    if args.foreground:
        use_bg_input = False
    elif args.background_input:
        use_bg_input = True
    else:
        use_bg_input = bool(settings.background_input)
    io = Win32GameIO(
        window_title=settings.window_title,
        corner_failsafe=settings.corner_failsafe and not use_bg_input,
        use_print_window=settings.use_print_window,
        background_input=use_bg_input,
    )
    ocr = WindowsOcrWorker()

    if args.pid_file is not None:
        args.pid_file.parent.mkdir(parents=True, exist_ok=True)
        args.pid_file.write_text(str(os.getpid()), encoding="utf-8")

    try:
        if args.calibrate:
            run_calibration_wizard(config_dir=config_dir, io=io, ocr=ocr)
            return 0

        if args.test_hub:
            frame = io.capture_client()
            event_key = detect_event_hub_title(frame, ocr, event_mode=settings.event_mode)
            event_name = EVENT_DISPLAY_NAMES.get(event_key, "未识别到活动标题") if event_key else "未识别到活动标题"
            cards = scan_hub_bosses(frame, calibration.boss_slots, ocr)
            print(f"窗口「{settings.window_title}」客户区尺寸: {frame.shape[1]}x{frame.shape[0]} | 识别活动: {event_name}")
            for c in cards:
                print(
                    f"  Boss {c.slot_id} | {c.title or '(无标题)'} | 状态={c.state.value} "
                    f"| 剩余={c.remaining}/{c.total} | 原始数字={c.raw_count!r}"
                )
            return 0

        log_file = _setup_logging(Path("logs"))
        print("=" * 64)
        print("《忘却前夜》三周年「群星阖眼 / 诸世垂临」双活动 Boss 自动刷取工具")
        input_label = "后台不抢鼠标 (PostMessageWithWindowPos)" if use_bg_input else "前台模拟点击 (SendInput)"
        print(f"当前模式：活动={settings.event_mode} | 助战={settings.support_select_mode} | 输入={input_label}")
        print("风险提示：第三方自动化脚本可能违反游戏服务条款，请自行评估风险。")
        if use_bg_input:
            print("使用提示：游戏窗口可被其他软件遮挡（请勿最小化），随时按 [F8] 急停。")
        else:
            print("急停方式：随时按键盘 [F8]，或迅速将鼠标甩至屏幕最左上角 (0, 0)。")
        print(f"日志文件：{log_file}")
        print("=" * 64)

        missing = _validate_required_templates(calibration, templates_dir, settings.support_select_mode)
        if missing:
            print("\n[缺少必填模板] 尚未完成校准，缺失项：")
            for item in missing:
                print(f"  - {item}")
            print("\n请先运行校准向导完成采图：\n  python main.py --calibrate")
            return 2

        templates = TemplateLibrary(templates_dir, calibration.templates)
        if args.dry_run:
            print("【提示】当前为 --dry-run 演练模式：只打印识别与决策日志，不会移动鼠标或点击！")
            print("        如需正式全自动刷取，请去掉 --dry-run 运行：python main.py")
        elif use_bg_input:
            print("【已就绪】后台不抢鼠标模式运行中（请保持游戏窗口未最小化，可正常使用其他软件，按 F8 急停）。")
        elif not args.no_countdown:
            print("3 秒后开始全自动操作，正在尝试置前游戏窗口（也可手动 Alt+Tab 切到游戏）...")
            for sec in (3, 2, 1):
                print(f"  倒计时 {sec}...")
                time.sleep(1.0)
            if settings.auto_focus_window:
                io.focus_window()
        else:
            if settings.auto_focus_window:
                io.focus_window()

        engine = BossAutoFarmEngine(
            io=io,
            ocr=ocr,
            settings=settings,
            calibration=calibration,
            templates=templates,
            dry_run=args.dry_run,
            max_runs=args.max_runs,
            debug_dir=Path("logs/debug"),
        )
        stats = engine.run()
        print("\n=== 本次运行汇总 ===")
        print(f"完成局数: {stats.runs_completed} | 战败次数: {stats.defeats}")
        if stats.last_boss_remaining:
            print("最近一次扫描剩余掉落次数:", stats.last_boss_remaining)
        if stats.pause_reason:
            print(f"脚本已暂停 ({stats.pause_reason})，请查看日志：{log_file}")
            return 4
        return 0
    except Exception as exc:
        tb = traceback.format_exc()
        crash_log = Path("logs") / "crash.log"
        try:
            crash_log.parent.mkdir(parents=True, exist_ok=True)
            crash_log.write_text(f"[{datetime.now().isoformat()}]\n{tb}", encoding="utf-8")
        except OSError:
            pass
        print(f"\n[运行异常] {exc}")
        print(f"完整报错已写入：{crash_log}")
        return 1
    finally:
        ocr.close()
        if args.pid_file is not None:
            try:
                args.pid_file.unlink(missing_ok=True)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
