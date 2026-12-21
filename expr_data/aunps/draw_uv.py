import matplotlib.pyplot as plt
import os
import copy
from pprint import pprint
import numpy as np
from scipy.optimize import curve_fit
import pandas as pd

COLOR_MAP = {1: "#4e76b3", 2: "#94bfdd", 3: "#e9f3f5", 4: "#fdd59f", 5: "#c1873c", "gauss": "#083147"}


def gaussian(x, A, mu, sigma):
    return A * np.exp(-((x - mu) ** 2) / (2 * sigma**2))


def gaussian_fit_and_fwhm(
    wavelengths,
    values,
    fit_min=500,
    fit_max=550,
    draw_min=400,
    draw_max=700,
    n_points=800,
):
    """
    Perform Gaussian fitting within [fit_min, fit_max].
    Use the fitted parameters to draw the complete Gaussian curve over [draw_min, draw_max].
    """
    wavelengths = np.asarray(wavelengths)
    values = np.asarray(values)

    # Fitting interval
    mask = (wavelengths >= fit_min) & (wavelengths <= fit_max)
    x_fit = wavelengths[mask]
    y_fit = values[mask]

    if len(x_fit) < 5:
        return None, None, np.nan, np.nan

    # Initial values
    A0 = y_fit.max()
    mu0 = x_fit[np.argmax(y_fit)]
    sigma0 = 20.0

    try:
        popt, _ = curve_fit(gaussian, x_fit, y_fit, p0=[A0, mu0, sigma0])
        A, mu, sigma = popt

        # draw the Gaussian over the complete interval
        x_full = np.linspace(draw_min, draw_max, n_points)
        y_full = gaussian(x_full, A, mu, sigma)

        fwhm = 2 * np.sqrt(2 * np.log(2)) * abs(sigma)

        return x_full, y_full, mu, fwhm

    except RuntimeError:
        return None, None, np.nan, np.nan


df = pd.read_excel("aunps.xlsx", header=None)

normal_groups = {}
smart_groups = {}


for i in range(5):
    # Normal scheduling
    normal_groups[i + 1] = df.iloc[3:, 2 * i : 2 * i + 2]
    normal_groups[i + 1].columns = ["wavelength", "absorbance"]

    # Smart scheduling
    smart_groups[i + 1] = df.iloc[3:, 11 + 2 * i : 11 + 2 * i + 2]
    smart_groups[i + 1].columns = ["wavelength", "absorbance"]

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10, 5))


group_metrics = {
    "normal": {"peak_wl": [], "gauss_fwhm": []},
    "smart": {"peak_wl": [], "gauss_fwhm": []},
}


# Different fitting windows are used to account for the shift in absorption
# peaks between Greedy (500–560 nm) and MTS-SC (500–550 nm).

# Normal scheduling
gauss_mu_list = []
gauss_fwhm_list = []

for i in range(5):
    wavelengths = copy.deepcopy(normal_groups[i + 1]["wavelength"])
    values = copy.deepcopy(normal_groups[i + 1]["absorbance"])

    peak_idx = np.argmax(values)
    peak_wl = wavelengths.iloc[peak_idx]

    group_metrics["normal"]["peak_wl"].append(peak_wl)

    ax1.plot(wavelengths.to_numpy(), values.to_numpy(), color=COLOR_MAP[i + 1])

    x_fit, y_fit, mu_g, fwhm_g = gaussian_fit_and_fwhm(
        wavelengths,
        values,
        fit_min=500,
        fit_max=560,
    )
    if not np.isnan(mu_g):
        gauss_mu_list.append(mu_g)
        gauss_fwhm_list.append(fwhm_g)
    group_metrics["normal"]["gauss_fwhm"].append(fwhm_g)

# Normal scheduling: representative Gaussian
mu_g = np.mean(gauss_mu_list)
fwhm_g = np.mean(gauss_fwhm_list)
sigma_g = fwhm_g / (2 * np.sqrt(2 * np.log(2)))

x_rep = np.linspace(400, 700, 800)
A_rep = 1.0

y_rep = gaussian(x_rep, A_rep, mu_g, sigma_g)

ax1.plot(x_rep, y_rep - 0.01, "--", color=COLOR_MAP["gauss"], lw=2.0)

# Smart scheduling
gauss_mu_list = []
gauss_fwhm_list = []

for i in range(5):
    wavelengths = copy.deepcopy(smart_groups[i + 1]["wavelength"])
    values = copy.deepcopy(smart_groups[i + 1]["absorbance"])

    peak_idx = np.argmax(values)
    peak_wl = wavelengths.iloc[peak_idx]

    group_metrics["smart"]["peak_wl"].append(peak_wl)

    ax2.plot(wavelengths.to_numpy(), values.to_numpy(), color=COLOR_MAP[i + 1])

    x_fit, y_fit, mu_g, fwhm_g = gaussian_fit_and_fwhm(
        wavelengths,
        values,
        fit_min=500,
        fit_max=550,
    )
    if not np.isnan(mu_g):
        gauss_mu_list.append(mu_g)
        gauss_fwhm_list.append(fwhm_g)
    group_metrics["smart"]["gauss_fwhm"].append(fwhm_g)

# Smart scheduling: representative Gaussian
mu_g = np.mean(gauss_mu_list)
fwhm_g = np.mean(gauss_fwhm_list)
sigma_g = fwhm_g / (2 * np.sqrt(2 * np.log(2)))

x_rep = np.linspace(400, 700, 800)
A_rep = 1.0

y_rep = gaussian(x_rep, A_rep, mu_g, sigma_g)

ax2.plot(x_rep, y_rep, "--", color=COLOR_MAP["gauss"], lw=2.0)

ax1.set_ylim(ymin=-0, ymax=1.2)
ax1.set_xlim(400, 700)
ax1.set_xticklabels([])
ax1.set_yticklabels([])
ax1.set_yticks([])

ax2.set_ylim(ymin=-0, ymax=1.2)
ax2.set_xlim(400, 700)
ax2.set_xticklabels([])
ax2.set_yticklabels([])
ax2.set_yticks([])

plt.tight_layout()
plt.savefig("uv_spectra_all.png", dpi=600)


# Calculate consistency metrics
for group, metrics in group_metrics.items():
    peak_wl = np.array(metrics["peak_wl"])

    print(f"Group {group}:")
    print(f"  Peak Wavelength Mean: {peak_wl.mean():.2f} nm")
    print(f"  Peak Wavelength Std: {peak_wl.std():.2f} nm\n")

    gauss_fwhm = np.array(metrics["gauss_fwhm"])
    print(f"  Gaussian FWHM Mean: {np.nanmean(gauss_fwhm):.2f} nm")
    print(f"  Gaussian FWHM Std: {np.nanstd(gauss_fwhm):.2f} nm\n")
