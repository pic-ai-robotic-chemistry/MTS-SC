# MTS-SC

MTS-SC is a project repository for multi-task scheduling scenarios. It mainly includes scheduling algorithms, experimental data, and engineering files for the scheduling system.

## Project Structure

- [algorithm](algorithm): complete constraint-programming models for MTS-SC.
- [expr_data](expr_data): raw experimental data, real scheduling results, and plotting scripts.
- [multi_pms](multi_pms): engineering files for the scheduling system, including the scheduling service, example inputs, database, utility classes, and scheduler implementation.
- [multi_pms/scheduling.py](multi_pms/scheduling.py): the main entry point, responsible for starting the scheduling service and interacting with external systems.

## Runtime Environment

The code is intended to run with **Python 3.10**.

Create a virtual environment and install the dependencies from the repository root:

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

`docplex` provides the Python modeling API used by the IBM implementation. Running that implementation also requires the CP Optimizer engine included in IBM ILOG CPLEX Optimization Studio; it is not required for the default OR-Tools implementation.

## Complete Scheduling Models

The [algorithm](algorithm) directory contains two complete implementations of the scheduling model:

- [algorithm/mtssc_or.py](algorithm/mtssc_or.py) implements the model with Google OR-Tools. OR-Tools is open source and free to use. This is the implementation currently selected by the scheduler.
- [algorithm/mtssc_cp.py](algorithm/mtssc_cp.py) implements the same model with DOcplex and IBM CP Optimizer, which are part of the commercial IBM ILOG CPLEX Optimization Studio. IBM provides the product at no cost to eligible students and faculty through the [IBM Academic Initiative](https://www.ibm.com/products/ilog-cplex-optimization-studio/pricing).

Both implementations include task-to-workstation allocation, operation precedence, batch synchronization and capacity, workstation availability, heterogeneous-parameter non-overlap, locked-operation time synchronization, and makespan minimization.

## Minimal Simulation Example

Example DMS input files for the two experiments are provided at:

- [multi_pms/dms_link/aunps.json](multi_pms/dms_link/aunps.json)
- [multi_pms/dms_link/zif.json](multi_pms/dms_link/zif.json)

Start the scheduling service from the `multi_pms` directory in the first terminal:

```bash
cd multi_pms
python scheduling.py --debug
```

Then start the simulated DMS in a second terminal:

```bash
cd multi_pms
python fake_dms.py --debug --case aunps  # AuNPs
# or
python fake_dms.py --debug --case zif    # ZIF-8
```

In debug mode, the two programs communicate through the local `/scheduling_test` endpoint and perform simulated AuNPs or ZIF-8 scheduling. The generated artifacts are stored in [multi_pms/database](multi_pms/database):

- `task.sqlite` is the task database. Its `task_scheduled` table records every operation, including its scheduled start time (`start_time`), end time (`end_time`), and assigned workstation (`ws_code_fjspb`).
- `main_group.svg` is the visualized simulation schedule.

The fake DMS keeps sending status updates until it is stopped. With `--debug`, enter `1` when prompted to pause the updates and enter `1` again to resume.

## Experimental Data and Result Reproduction

The [expr_data](expr_data) directory is organized by experiment:

| Experiment | Raw measurement data and plot                            | Measurement plotting script    | Real scheduling data and comparison script                                                        |
| ---------- | -------------------------------------------------------- | ------------------------------ | ------------------------------------------------------------------------------------------------- |
| AuNPs      | `expr_data/aunps/aunps.xlsx` → `uv_spectra_all.png` | `expr_data/aunps/draw_uv.py` | `aunps_mts_sc.sqlite` and `aunps_greedy.xlsx`; plotted by `expr_data/aunps/draw_compare.py` |
| ZIF-8      | `expr_data/zif/zif.xlsx` → `zif_xrd.png`            | `expr_data/zif/draw_zif.py`  | `zif_mts_sc.sqlite` and `zif_greedy.xlsx`; plotted by `expr_data/zif/draw_compare.py`       |

The scripts use relative data paths, so run them from the corresponding experiment directory:

```bash
# AuNPs raw-data plot and scheduling-result comparison
cd expr_data/aunps
python draw_uv.py
python draw_compare.py

# ZIF-8 raw-data plot and scheduling-result comparison
cd ../zif
python draw_zif.py
python draw_compare.py
```

Each `draw_compare.py` generates `compare.png` from the included real MTS-SC scheduling database and the corresponding comparison data.

> MTS-SC and Greedy start times were aligned for comparison.
