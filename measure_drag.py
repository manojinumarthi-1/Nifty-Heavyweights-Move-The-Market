"""
Interactive GoCharting Horizontal Drag Measurer & Tester
========================================================
1. Connects to your open GoCharting Chrome window (port 9222).
2. Listens for ONE manual left-click-and-drag on the chart in Chrome.
3. Prints the exact start (x1, y1), end (x2, y2), horizontal delta (dx),
   and viewport percentages so we can plug them directly into
   `gocharting_fut_capture.py`.

Usage:
    python measure_drag.py
    python measure_drag.py --test-drag 450
"""

import argparse
import time
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By


def attach_to_chrome(port: int = 9222):
    opts = Options()
    opts.add_experimental_option("debuggerAddress", f"127.0.0.1:{port}")
    driver = webdriver.Chrome(options=opts)
    for handle in driver.window_handles:
        driver.switch_to.window(handle)
        if "gocharting.com" in driver.current_url:
            break
    print(f"[Connected] {driver.current_url}")
    return driver


def drag_chart_horizontal(driver, start_x: int, start_y: int, dx: int, steps: int = 12):
    """
    Smoothly left-click-and-drags horizontally on the GoCharting chart canvas
    from (start_x, start_y) to (start_x + dx, start_y).
    Uses pointer/mouse events via ActionChains for reliable canvas panning.
    """
    body = driver.find_element(By.TAG_NAME, "body")
    # ActionChains.move_to_element_with_offset is relative to element center in Selenium 4,
    # so use viewport-origin W3C pointer actions for exact (x, y) coordinates!
    actions = ActionChains(driver)
    actions.w3c_actions.pointer_action.move_to_location(start_x, start_y)
    actions.w3c_actions.pointer_action.pointer_down()
    step_dx = dx / steps
    for i in range(1, steps + 1):
        actions.w3c_actions.pointer_action.move_to_location(
            int(round(start_x + step_dx * i)),
            int(round(start_y)),
        )
        actions.w3c_actions.pointer_action.pause(0.025)
    actions.w3c_actions.pointer_action.pointer_up()
    actions.perform()


def measure_manual_drag(driver):
    vp = driver.execute_script("return {w: window.innerWidth, h: window.innerHeight};")
    print(f"[Viewport] {vp['w']} x {vp['h']} px")
    print("\n>>> NOW go to your GoCharting Chrome tab and LEFT-CLICK + DRAG horizontally ONCE.")
    print(">>> Waiting for your drag (press Ctrl+C to cancel)...\n")

    driver.execute_script("""
        window.__dragResult = null;
        window.__dragStart = null;
        if (window.__dragCleanup) window.__dragCleanup();

        const onDown = (e) => {
            if (e.button !== 0) return;
            window.__dragStart = {x: Math.round(e.clientX), y: Math.round(e.clientY)};
        };
        const onUp = (e) => {
            if (e.button !== 0 || !window.__dragStart) return;
            const end = {x: Math.round(e.clientX), y: Math.round(e.clientY)};
            const dx = end.x - window.__dragStart.x;
            const dy = end.y - window.__dragStart.y;
            if (Math.abs(dx) >= 10 || Math.abs(dy) >= 10) {
                window.__dragResult = {start: window.__dragStart, end: end, dx: dx, dy: dy};
                window.__dragCleanup();
            }
            window.__dragStart = null;
        };
        window.__dragCleanup = () => {
            window.removeEventListener('mousedown', onDown, true);
            window.removeEventListener('mouseup', onUp, true);
        };
        window.addEventListener('mousedown', onDown, true);
        window.addEventListener('mouseup', onUp, true);
    """)

    while True:
        res = driver.execute_script("return window.__dragResult;")
        if res:
            s = res["start"]
            e = res["end"]
            dx = res["dx"]
            dy = res["dy"]
            w, h = vp["w"], vp["h"]
            direction = "RIGHT (+)" if dx > 0 else "LEFT (-)"
            print("=" * 60)
            print("CAPTURED YOUR DRAG!")
            print(f"  Start (x1, y1): ({s['x']}, {s['y']})   [{s['x']/w*100:.1f}%, {s['y']/h*100:.1f}%]")
            print(f"  End   (x2, y2): ({e['x']}, {e['y']})   [{e['x']/w*100:.1f}%, {e['y']/h*100:.1f}%]")
            print(f"  Horizontal dx : {dx:+d} px  ({dx/w*100:+.1f}% of width)  [{direction}]")
            print(f"  Vertical   dy : {dy:+d} px")
            print("=" * 60)
            print(f"\nTo test this exact drag programmatically, run:")
            print(f"  python measure_drag.py --test-drag {dx} --start-x {s['x']} --start-y {s['y']}")
            return res
        time.sleep(0.2)


def main():
    parser = argparse.ArgumentParser(description="Measure or test horizontal drag on GoCharting chart.")
    parser.add_argument("--port", type=int, default=9222)
    parser.add_argument("--test-drag", type=int, default=None, help="Horizontal pixels to drag (+right, -left).")
    parser.add_argument("--start-x", type=int, default=None, help="Start X pixel (defaults to 50% width).")
    parser.add_argument("--start-y", type=int, default=None, help="Start Y pixel (defaults to 50% height).")
    args = parser.parse_args()

    driver = attach_to_chrome(args.port)

    if args.test_drag is not None:
        vp = driver.execute_script("return {w: window.innerWidth, h: window.innerHeight};")
        sx = args.start_x if args.start_x is not None else int(vp["w"] * 0.5)
        sy = args.start_y if args.start_y is not None else int(vp["h"] * 0.5)
        print(f"Dragging chart from ({sx}, {sy}) by dx={args.test_drag:+d} px -> ({sx + args.test_drag}, {sy})...")
        drag_chart_horizontal(driver, sx, sy, args.test_drag)
        time.sleep(1.0)
        print("Done! Check your GoCharting Chrome window.")
    else:
        measure_manual_drag(driver)


if __name__ == "__main__":
    main()
