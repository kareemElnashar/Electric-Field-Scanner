#!/usr/bin/env python3
"""
EET433 MEGA Project - Live Electric Field Viewer
=================================================
Reads the 16 probe voltages from the Arduino (Serial, 115200), and live-plots:
  1) Measured equipotential map (filled contours + probe values)
  2) Electric field vectors  E = -grad(V)
  3) Measured vs theory (Laplace solution) equipotential lines
  4) Error map (measured - theory) at the 16 probes

Install once:   pip install pyserial numpy scipy matplotlib

Geometry (IMPORTANT - measure your own box with a ruler):
  --length   distance between the two electrodes (inner faces), cm
  --width    inner width of the box (electrode length along y), cm
  --first-x  distance from the (+) electrode face to the CENTER of the first probe
             column (C0, C4, C8, C12), cm.   [default: grid centered]
  --first-y  distance from the side wall (y = 0) to the CENTER of the first probe
             row (C0, C1, C2, C3), cm.       [default: grid centered]
The probes are 3 cm apart (4 x 4 grid), so the last column is at first-x + 9
and the last row is at first-y + 9.
The (+) electrode is at x = 0, the (-) electrode at x = length.

Run:
  python field_viewer.py --port COM4 --avg 3 --length 22 --width 15.5 --first-x 6 --first-y 5.5 --theory-from-fit
  python field_viewer.py --csv field_log_XXXX.csv --length 22 --width 15.5 --first-x 6 --first-y 5.5
  python field_viewer.py --demo --length 22 --width 15.5 --first-x 6 --first-y 5.5

Other options:
  --vplus 4.0 --vminus 1.0   electrode voltages for the theory curves (measure them)
  --theory-from-fit          use the electrode voltages estimated from the data itself
                             (handy with series resistors: electrodes are not 5 V / 0 V)
  --avg 5                    average the last 5 scans (less noise)

Every scan is saved to field_log_<time>.csv.  Press 's' in the figure to save a PNG.
Probe k (C0..C15):  column = k % 4 (along x), row = k // 4 (along y).
"""
import argparse
import collections
import csv
import sys
import time
from datetime import datetime
from types import SimpleNamespace

import numpy as np

GRID = 15.0          # nominal probe grid size (cm), 3 cm margin model
SPACING = 3.0        # probe spacing (cm)
N = 4                # 4 x 4 grid
OFF = SPACING * np.arange(1, N + 1)          # 3, 6, 9, 12
PGX = np.array([OFF[k % N] for k in range(16)])    # position inside the grid
PGY = np.array([OFF[k // N] for k in range(16)])


def make_geo(length, width, first_x=None, first_y=None):
    """Probe positions in BOX coordinates: origin = bottom-left corner of the box
    (x=0 is the (+) electrode, x=length the (-) electrode).
    first_x / first_y = position of the first probe column / row (cm).
    If omitted, the grid is centered in the box."""
    if first_x is None:
        ox = (length - GRID) / 2.0
    else:
        ox = first_x - OFF[0]
    if first_y is None:
        oy = (width - GRID) / 2.0
    else:
        oy = first_y - OFF[0]
    return SimpleNamespace(L=length, W=width, ox=ox, oy=oy, PX=PGX + ox, PY=PGY + oy)


# ------------------------------------------------------------------ parsing
def parse_line(line):
    """Return (scan, time_ms, volts[16]) or None for comments / bad lines."""
    if not line:
        return None
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    parts = line.split(",")
    if len(parts) != 18:
        return None
    try:
        vals = [float(p) for p in parts]
    except ValueError:
        return None
    return int(vals[0]), vals[1], np.array(vals[2:])


# ------------------------------------------------------------------ data sources
def source_serial(port, baud):
    import serial
    from serial.tools import list_ports
    if port is None:
        ports = list(list_ports.comports())
        for p in ports:
            text = (p.description or "") + (p.manufacturer or "")
            if any(s in text for s in ("Arduino", "USB", "CH340", "ACM")):
                port = p.device
                break
        if port is None:
            print("Could not find the Arduino. Available ports:")
            for p in ports:
                print("  ", p.device, "-", p.description)
            sys.exit(1)
    print(f"Opening {port} @ {baud} ...")
    ser = serial.Serial(port, baud, timeout=0.2)
    time.sleep(2.0)                       # Arduino resets when the port opens
    while True:
        yield ser.readline().decode(errors="ignore")


def source_csv(path, delay=0.5):
    with open(path) as f:
        for line in f:
            yield line
            time.sleep(delay)
    while True:
        yield ""


def source_demo(geo, delay=0.5):
    """Fake but realistic data: linear field between the electrodes + noise."""
    rng = np.random.default_rng(1)
    scan = 0
    while True:
        scan += 1
        v = 4.0 - (4.0 - 1.0) * geo.PX / geo.L
        v += 0.05 * np.sin(geo.PY / geo.W * np.pi) * np.sin(geo.PX / geo.L * np.pi)
        v += rng.normal(0, 0.015, 16)
        yield f"{scan},{scan * 2000}," + ",".join(f"{x:.3f}" for x in v)
        time.sleep(delay)


# ------------------------------------------------------------------ theory
_LAPLACE_CACHE = {}


def laplace_unit(L, W, h=0.5):
    """Solve Laplace's equation in the L x W cm box.
    Left side V=1 (+ electrode), right side V=0 (- electrode),
    top/bottom: zero normal field (insulating walls).
    Returns (xs, ys, U[y, x]); real solution = vm + (vp - vm) * U."""
    key = (round(L, 3), round(W, 3))
    if key in _LAPLACE_CACHE:
        return _LAPLACE_CACHE[key]
    nx = int(round(L / h)) + 1
    ny = int(round(W / h)) + 1
    U = np.zeros((ny, nx))
    U[:, 0] = 1.0
    for it in range(40000):
        old = U.copy()
        U[1:-1, 1:-1] = 0.25 * (U[2:, 1:-1] + U[:-2, 1:-1] + U[1:-1, 2:] + U[1:-1, :-2])
        U[0, :] = U[1, :]
        U[-1, :] = U[-2, :]
        U[:, 0] = 1.0
        U[:, -1] = 0.0
        if it % 200 == 0 and np.abs(U - old).max() < 1e-7:
            break
    res = (np.linspace(0, L, nx), np.linspace(0, W, ny), U)
    _LAPLACE_CACHE[key] = res
    return res


def theory_field(geo, vp, vm):
    xs, ys, U = laplace_unit(geo.L, geo.W)
    return xs, ys, vm + (vp - vm) * U


def theory_at_probes(geo, vp, vm):
    from scipy.interpolate import RegularGridInterpolator
    xs, ys, V = theory_field(geo, vp, vm)
    f = RegularGridInterpolator((ys, xs), V)
    return f(np.c_[geo.PY, geo.PX])


# ------------------------------------------------------------------ measured field
def measured_field(geo, v16, vp_edge, vm_edge):
    """Interpolate the 4x4 samples over the whole box.
    Electrodes are equipotential, so x=0 and x=L are padded with vp/vm.
    Top/bottom are padded by copying the nearest row (insulating walls)."""
    from scipy.interpolate import RectBivariateSpline
    xs = np.r_[0, geo.ox + OFF, geo.L]
    ys = np.r_[0, geo.oy + OFF, geo.W]
    Z = np.zeros((6, 6))
    Z[1:5, 1:5] = v16.reshape(N, N)
    Z[1:5, 0] = vp_edge
    Z[1:5, 5] = vm_edge
    Z[0, :] = Z[1, :]
    Z[5, :] = Z[4, :]
    spl = RectBivariateSpline(ys, xs, Z, kx=3, ky=3)
    gx = np.linspace(0, geo.L, int(geo.L * 5) + 1)
    gy = np.linspace(0, geo.W, int(geo.W * 5) + 1)
    return gx, gy, spl(gy, gx)


# ------------------------------------------------------------------ plotting
def draw(fig, v16, args, geo, scan_no):
    import matplotlib
    fig.clf()
    ax = fig.subplots(2, 2).ravel()

    # linear fit V = a + b x  ->  electrode voltages estimated from the measurement itself
    b, a = np.polyfit(geo.PX, v16, 1)
    vp_fit, vm_fit = a, a + b * geo.L
    if args.theory_from_fit:
        vp_th, vm_th = vp_fit, vm_fit
    else:
        vp_th, vm_th = args.vplus, args.vminus

    gx, gy, V = measured_field(geo, v16, vp_fit, vm_fit)
    dVdy, dVdx = np.gradient(V, gy, gx)
    Ex, Ey = -dVdx, -dVdy                       # V/cm
    tx, ty, Vth = theory_field(geo, vp_th, vm_th)
    v_th_probe = theory_at_probes(geo, vp_th, vm_th)
    err = v16 - v_th_probe
    rmse = float(np.sqrt(np.mean(err ** 2)))
    resid_line = v16 - (a + b * geo.PX)
    rmse_line = float(np.sqrt(np.mean(resid_line ** 2)))

    vmin = min(vp_th, vm_th, v16.min())
    vmax = max(vp_th, vm_th, v16.max())
    if vmax - vmin < 1e-3:
        vmax = vmin + 1e-3
    levels = np.linspace(vmin, vmax, 21)

    gx_min = geo.ox + OFF[0]
    gx_max = geo.ox + OFF[-1]
    gy_min = geo.oy + OFF[0]
    gy_max = geo.oy + OFF[-1]

    def frame(a_, title):
        a_.set_xlim(0, geo.L)
        a_.set_ylim(0, geo.W)
        a_.set_aspect("equal")
        a_.set_xlabel("x (cm)")
        a_.set_ylabel("y (cm)")
        a_.set_title(title, fontsize=10, fontweight="bold")
        a_.axvline(0, color="#c0392b", lw=4, alpha=.6)
        a_.axvline(geo.L, color="#555", lw=4, alpha=.6)
        # dotted rectangle = area covered by the probes
        a_.add_patch(matplotlib.patches.Rectangle(
            (gx_min, gy_min), gx_max - gx_min, gy_max - gy_min,
            fill=False, ec="k", lw=.6, ls=":"))

    # 1) equipotential map
    a1 = ax[0]
    cf = a1.contourf(gx, gy, V, levels=levels, cmap="viridis")
    cs = a1.contour(gx, gy, V, levels=levels[::2], colors="white", linewidths=.7)
    a1.clabel(cs, fmt="%.2f", fontsize=7)
    a1.scatter(geo.PX, geo.PY, c="k", s=14, zorder=5)
    for k in range(16):
        a1.text(geo.PX[k] + .25, geo.PY[k] + .3, f"{v16[k]:.2f}", fontsize=7,
                bbox=dict(fc="white", ec="none", alpha=.7, pad=.5))
    fig.colorbar(cf, ax=a1, label="V (volts)", fraction=.046)
    frame(a1, "Measured equipotential map")

    # 2) E-field vectors
    a2 = ax[1]
    a2.contourf(gx, gy, V, levels=levels, cmap="viridis", alpha=.35)
    s = slice(5, None, 10)
    a2.quiver(gx[s], gy[s], Ex[s, s], Ey[s, s], color="#c0392b", pivot="mid",
              angles="xy", width=.006)
    a2.streamplot(gx, gy, Ex, Ey, color="k", linewidth=.5, density=.8, arrowsize=.6)
    frame(a2, f"E = -grad V   (mean |E| = {np.mean(np.hypot(Ex, Ey)) * 100:.1f} V/m)")

    # 3) measured vs theory
    a3 = ax[2]
    c_m = a3.contour(gx, gy, V, levels=levels[::2], colors="#1f77b4", linewidths=1.4)
    a3.contour(tx, ty, Vth, levels=levels[::2], colors="#d62728",
               linewidths=1.2, linestyles="--")
    a3.clabel(c_m, fmt="%.2f", fontsize=7)
    a3.scatter(geo.PX, geo.PY, c="k", s=10, zorder=5)
    a3.plot([], [], color="#1f77b4", label="measured")
    a3.plot([], [], color="#d62728", ls="--", label="theory (Laplace)")
    a3.legend(loc="lower center", fontsize=7, ncol=2, framealpha=.9)
    frame(a3, "Experiment vs theory")

    # 4) error map
    a4 = ax[3]
    E_ = err.reshape(N, N)
    lim = max(0.05, np.abs(E_).max())
    im = a4.imshow(E_, origin="lower",
                   extent=[gx_min - 1.5, gx_max + 1.5, gy_min - 1.5, gy_max + 1.5],
                   cmap="coolwarm", vmin=-lim, vmax=lim)
    for k in range(16):
        a4.text(geo.PX[k], geo.PY[k], f"C{k}\n{err[k]:+.2f}", ha="center", va="center",
                fontsize=7)
    fig.colorbar(im, ax=a4, label="measured - theory (V)", fraction=.046)
    a4.set_xlim(0, geo.L)
    a4.set_ylim(0, geo.W)
    a4.set_aspect("equal")
    a4.set_xlabel("x (cm)")
    a4.set_ylabel("y (cm)")
    a4.set_title(f"Error at the probes   RMSE = {rmse:.3f} V", fontsize=10, fontweight="bold")

    theory_tag = "theory(fit)" if args.theory_from_fit else "theory"
    fig.suptitle(
        f"EET433 MEGA Project  |  scan #{scan_no}  |  box {geo.L:g} x {geo.W:g} cm"
        f"  |  {theory_tag}: V+={vp_th:.2f} V, V-={vm_th:.2f} V"
        f"  |  fit: V+={vp_fit:.2f} V, V-={vm_fit:.2f} V, deviation from straight line = {rmse_line:.3f} V",
        fontsize=9)
    fig.tight_layout(rect=[0, 0, 1, .96])

    return dict(rmse=rmse, rmse_line=rmse_line, vp_fit=vp_fit, vm_fit=vm_fit,
                E_mean=float(np.mean(np.hypot(Ex, Ey)) * 100))


def print_table(v16, scan_no, stats):
    print(f"\nscan #{scan_no}   (rows = y, top row is the last row | cols = x, left = near (+) electrode)")
    g = v16.reshape(N, N)
    for r in range(N - 1, -1, -1):
        print("   " + "  ".join(f"{x:6.3f}" for x in g[r]))
    print(f"   RMSE vs theory = {stats['rmse']:.3f} V | straight-line deviation = "
          f"{stats['rmse_line']:.3f} V | mean |E| = {stats['E_mean']:.1f} V/m"
          f" | fit V+={stats['vp_fit']:.2f} V-={stats['vm_fit']:.2f}")


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description="Live electric-field viewer (EET433 MEGA Project)")
    ap.add_argument("--port", help="serial port, e.g. COM4 or /dev/ttyACM0 (auto-detect if omitted)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--csv", help="replay a saved log instead of using the Arduino")
    ap.add_argument("--demo", action="store_true", help="generate fake data (no hardware)")
    ap.add_argument("--length", type=float, default=30.0,
                    help="distance between the two electrodes in cm (default 30)")
    ap.add_argument("--width", type=float, default=15.0,
                    help="inner width of the box / electrode length in cm (default 15)")
    ap.add_argument("--first-x", type=float, default=None,
                    help="x of the first probe column from the (+) electrode, cm (default: centered)")
    ap.add_argument("--first-y", type=float, default=None,
                    help="y of the first probe row from the side wall, cm (default: centered)")
    ap.add_argument("--vplus", type=float, default=5.0, help="(+) electrode voltage for theory")
    ap.add_argument("--vminus", type=float, default=0.0, help="(-) electrode voltage for theory")
    ap.add_argument("--theory-from-fit", action="store_true",
                    help="use electrode voltages estimated from the data for the theory curves")
    ap.add_argument("--avg", type=int, default=3, help="number of scans to average")
    ap.add_argument("--max-scans", type=int, default=0, help="stop after N scans (0 = run forever)")
    ap.add_argument("--headless", action="store_true", help="no window, just save the PNG")
    ap.add_argument("--out", default="", help="PNG file to save when finished")
    args = ap.parse_args()

    if args.length < 1 or args.width < 1:
        sys.exit("--length and --width must be positive")
    geo = make_geo(args.length, args.width, args.first_x, args.first_y)
    if (geo.PX.min() <= 0 or geo.PX.max() >= geo.L
            or geo.PY.min() <= 0 or geo.PY.max() >= geo.W):
        sys.exit("The probe grid does not fit inside the box. Check --length, --width, "
                 "--first-x, --first-y (grid spans first + 9 cm in each direction).")

    import matplotlib
    if args.headless:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if args.demo:
        src = source_demo(geo, 0.05 if args.headless else 0.5)
    elif args.csv:
        src = source_csv(args.csv, 0.05 if args.headless else 0.5)
    else:
        src = source_serial(args.port, args.baud)

    fig = plt.figure(figsize=(14, 9.5))

    def on_key(ev):
        if ev.key == "s":
            name = f"field_snapshot_{datetime.now():%Y%m%d_%H%M%S}.png"
            fig.savefig(name, dpi=160)
            print("saved", name)
    fig.canvas.mpl_connect("key_press_event", on_key)

    log_name = f"field_log_{datetime.now():%Y%m%d_%H%M%S}.csv"
    logf = None
    writer = None
    if not args.csv:
        logf = open(log_name, "w", newline="")
        writer = csv.writer(logf)
        writer.writerow(["scan", "time_ms"] + [f"V{k}" for k in range(16)])
        print("logging to", log_name)

    buf = collections.deque(maxlen=max(1, args.avg))
    n_scans = 0
    print(f"Box: electrodes {geo.L:g} cm apart, width {geo.W:g} cm.")
    print(f"Probe grid: x = {geo.PX.min():g}..{geo.PX.max():g} cm, y = {geo.PY.min():g}..{geo.PY.max():g} cm")
    print("Waiting for data ...  (press 's' in the figure to save a PNG, close the window to stop)")

    try:
        for line in src:
            if not args.headless and not plt.fignum_exists(fig.number):
                break
            rec = parse_line(line)
            if rec is None:
                if not args.headless:
                    plt.pause(0.05)
                continue
            scan_no, t_ms, v16 = rec
            if writer:
                writer.writerow([scan_no, int(t_ms)] + [f"{x:.4f}" for x in v16])
                logf.flush()
            buf.append(v16)
            vavg = np.mean(buf, axis=0)
            stats = draw(fig, vavg, args, geo, scan_no)
            print_table(vavg, scan_no, stats)
            n_scans += 1
            if not args.headless:
                plt.pause(0.01)
            if args.max_scans and n_scans >= args.max_scans:
                break
    except KeyboardInterrupt:
        pass
    finally:
        if logf:
            logf.close()
        if args.out or args.headless:
            out = args.out or "field_final.png"
            fig.savefig(out, dpi=140)
            print("saved", out)


if __name__ == "__main__":
    main()