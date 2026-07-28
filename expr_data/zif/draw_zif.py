import matplotlib.pyplot as plt
import os
import copy
from pprint import pprint
import numpy as np
import pandas as pd

COLOR_MAP = {1: "#082c48", 2: "#94bfdd", 3: "#4e76b3", 4: "#fdd59f", 5: "#c1873c"}

# Fixed windows for the first six characteristic ZIF-8 reflections.
# The ranges cover the small systematic 2theta offset observed between
# the normal and smart groups while keeping neighboring reflections separate.
ZIF8_PEAK_WINDOWS = [
    (6.8, 7.5),
    (9.7, 10.7),
    (12.0, 13.1),
    (14.0, 15.1),
    (15.8, 16.8),
    (17.4, 18.4),
]

# =========================
# 1. Find local peaks
# =========================
def find_local_peaks(two_theta, intensities):
    """
    Return all local peaks: (peak_two_theta, peak_intensity).
    """
    two_theta = np.array(two_theta)
    intensities = np.array(intensities)

    peaks = []
    for i in range(1, len(intensities) - 1):
        if intensities[i] > intensities[i - 1] and intensities[i] > intensities[i + 1]:
            peaks.append((two_theta[i], intensities[i]))

    return peaks


def find_zif8_peaks(two_theta, intensities, windows=ZIF8_PEAK_WINDOWS):
    """
    Match one peak to each characteristic ZIF-8 2theta window.

    If multiple local maxima occur in a window, retain the most intense one.
    A missing reflection is represented by (nan, nan), preserving the
    correspondence between columns and ZIF-8 reflections.
    """
    local_peaks = find_local_peaks(two_theta, intensities)
    matched_peaks = []

    for lower, upper in windows:
        candidates = [
            peak for peak in local_peaks if lower <= peak[0] <= upper
        ]
        matched_peaks.append(
            max(candidates, key=lambda peak: peak[1])
            if candidates
            else (np.nan, np.nan)
        )

    return matched_peaks


if __name__ == "__main__":
    normal_color = "#4e76b3"
    smart_color = "#c1873c"
    # =========================
    # 2. Read data
    # =========================
    df = pd.read_excel("zif.xlsx", header=None)

    normal_groups = {}
    smart_groups = {}

    for i in range(5):
        # Normal scheduling
        normal_groups[i + 1] = df.iloc[3:, 2 * i : 2 * i + 2]
        normal_groups[i + 1].columns = ["two_theta", "intensity"]

        # Smart scheduling
        smart_groups[i + 1] = df.iloc[3:, 11 + 2 * i : 11 + 2 * i + 2]
        smart_groups[i + 1].columns = ["two_theta", "intensity"]

    # =========================
    # 3. Plot data and extract metrics
    # =========================

    fig, axs = plt.subplots(1, 2, figsize=(10, 5))
    ax1, ax2= axs[0], axs[1]

    group_metrics = {
        "normal": {
            "rel_peaks": [],  # Relative peak intensities for each curve (in x order)
            "peak_x": [],  # Corresponding x positions for each curve (in x order)
        },
        "smart": {"rel_peaks": [], "peak_x": []},
    }

    # -------- Normal scheduling --------
    for i in range(5):
        two_theta = copy.deepcopy(normal_groups[i + 1]["two_theta"])
        intensities = copy.deepcopy(normal_groups[i + 1]["intensity"])

        peaks_by_x = find_zif8_peaks(two_theta, intensities)
        peak_intensities = np.array([p[1] for p in peaks_by_x], dtype=float)
        if np.all(np.isnan(peak_intensities)):
            continue

        # Normalize the six matched ZIF-8 reflections by the strongest one.
        max_peak_val = np.nanmax(peak_intensities)
        rel_intensity = (peak_intensities / max_peak_val).tolist()
        peak_x = [p[0] for p in peaks_by_x]

        group_metrics["normal"]["rel_peaks"].append(rel_intensity)
        group_metrics["normal"]["peak_x"].append(peak_x)

        ax1.plot(two_theta.to_numpy(), intensities.to_numpy() + i * 1.8, color=COLOR_MAP[i + 1], lw=2.5)

    # -------- Smart scheduling --------
    for i in range(5):
        two_theta = copy.deepcopy(smart_groups[i + 1]["two_theta"])
        intensities = copy.deepcopy(smart_groups[i + 1]["intensity"])

        peaks_by_x = find_zif8_peaks(two_theta, intensities)
        peak_intensities = np.array([p[1] for p in peaks_by_x], dtype=float)
        if np.all(np.isnan(peak_intensities)):
            continue

        max_peak_val = np.nanmax(peak_intensities)
        rel_intensity = (peak_intensities / max_peak_val).tolist()
        peak_x = [p[0] for p in peaks_by_x]

        group_metrics["smart"]["rel_peaks"].append(rel_intensity)
        group_metrics["smart"]["peak_x"].append(peak_x)

        ax2.plot(two_theta.to_numpy(), intensities.to_numpy() + i * 1.8, color=COLOR_MAP[i + 1], lw=2.5)

    ax1.set_ylim(ymin=-0.8, ymax=9)
    ax1.set_xlim(2, 20)
    ax1.set_xticklabels([])
    ax1.set_yticklabels([])
    ax1.set_yticks([])

    ax2.set_ylim(ymin=-0.8, ymax=9)
    ax2.set_xlim(2, 20)
    ax2.set_xticklabels([])
    ax2.set_yticklabels([])
    ax2.set_yticks([])

    plt.tight_layout()
    plt.savefig("zif_xrd.png", dpi=600)

    # =========================
    # 5. Within-group statistics (same fixed ZIF-8 windows)
    # =========================
    max_k = 6

    pprint(group_metrics)
    
    for group, metrics in group_metrics.items():
        rel_peaks = metrics["rel_peaks"]
        peak_x = metrics["peak_x"]

        n = len(rel_peaks)
        rel_mat = np.full((n, max_k), np.nan)
        x_mat = np.full((n, max_k), np.nan)

        for i in range(n):
            rel_mat[i, : len(rel_peaks[i])] = rel_peaks[i]
            x_mat[i, : len(peak_x[i])] = peak_x[i]

        print(f"\nGroup {group}:")
        for k in range(max_k):
            mean_rel = np.nanmean(rel_mat[:, k])
            std_rel = np.nanstd(rel_mat[:, k])
            mean_x = np.nanmean(x_mat[:, k])

            lower, upper = ZIF8_PEAK_WINDOWS[k]
            print(
                f"  Peak #{k+1} ({lower:.1f}-{upper:.1f}°, x≈{mean_x:.2f}°): "
                f"mean rel. intensity = {mean_rel:.3f}, "
                f"std = {std_rel:.3f}"
            )
