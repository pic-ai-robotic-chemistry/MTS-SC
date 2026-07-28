import json
import sys, os

import pandas as pd

from datetime import datetime
import matplotlib.dates as mdates

parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
grandparent_dir = os.path.abspath(os.path.join(parent_dir, ".."))

if parent_dir not in sys.path:
    sys.path.append(parent_dir)
if grandparent_dir not in sys.path:
    sys.path.append(grandparent_dir)


import matplotlib.pyplot as plt
import matplotlib.patches as mpatches


from multi_pms.utils.async_log import AsyncLog
from multi_pms.obj.db_tools import SchedulerDatabase


database_file = "/zif_mts_sc.sqlite"
database_dir = os.path.dirname(os.path.abspath(__file__))

SPECIFIED_COLOR = {
    "starting_station_303": "#082c48",
    "liquid_dispensing_move3": "#4e76b3",
    "liquid_dispensing_5ml": "#94bfdd",
    "magnetic_stirring2": "#c7deed",
    "magnetic_stirring3": "#e9f3f5",
    "pure": "#fdebcb",
    "ultrasonic_cleaning_ultrasonic_cleaning": "#f5d8a7",
    "put_workstation_303_spectroscopy": "#d9b77d",
    "magnetic_stirring_303_lab_spectroscopy": "#eeac54",
    "high_flux_xrd_workstation_303_spectroscopy_xrd": "#c1873c",
}


def plot_schedule(expr_no_list, img_name):
    _, (ax1, ax3) = plt.subplots(2, 1, figsize=(18, 7), sharex=True, gridspec_kw={"height_ratios": [1, 1]})

    # greedy
    df = pd.read_excel("./zif_greedy.xlsx", engine="openpyxl", header=None)

    bottle_table = {}
    current_exp = None
    steps_list = []

    for idx, row in df.iterrows():

        col0 = str(row.iloc[0])
        col1 = row.iloc[1]
        col2 = row.iloc[2]
        start_time = row.iloc[3]
        end_time = row.iloc[4]

        if "ZIF" in col0:
            if current_exp is not None and steps_list:
                bottle_table[current_exp] = steps_list
            current_exp = col0
            steps_list = []
            continue

        if pd.isna(row.iloc[0]) or col0 == "ProcessControl":
            continue

        step_dict = {"ws_type": col1, "ws_code_fjspb": col2, "start_time": start_time, "end_time": end_time}
        steps_list.append(step_dict)

    if current_exp is not None and steps_list:
        bottle_table[current_exp] = steps_list

    for exp, steps in bottle_table.items():
        for step in steps:
            step["start_time"] = datetime.strptime(step["start_time"], "%Y-%m-%d %H:%M:%S")
            step["end_time"] = datetime.strptime(step["end_time"], "%Y-%m-%d %H:%M:%S")

    yticks = []
    yticklabels = []
    earliest_start = None
    latest_end_greedy = None

    task_height = 0.3
    for i, (exp, steps) in enumerate(bottle_table.items()):
        yticks.append(i * task_height)
        yticklabels.append(exp.split("-")[-1])

        for _, step in enumerate(steps):

            start = mdates.date2num(step["start_time"])
            end = mdates.date2num(step["end_time"])
            ax1.broken_barh(
                [(start, end - start)],
                (task_height * i - 0.1, task_height - 0.1),
                facecolors=SPECIFIED_COLOR.get(step["ws_code_fjspb"], "red"),
            )

            if not SPECIFIED_COLOR.get(step["ws_code_fjspb"]):
                print("red ", step["ws_code_fjspb"])

            if earliest_start is None or start < earliest_start:
                earliest_start = start
            if latest_end_greedy is None or end > latest_end_greedy:
                latest_end_greedy = end

    for idx, (_, tasks) in enumerate(bottle_table.items()):
        ax1.axhline(y=task_height * idx - task_height / 2, color="grey", linestyle="--", linewidth=0.5)

    yticklabels = []
    ax1.set_yticks(yticks)
    ax1.set_yticklabels(yticklabels)

    ax1.set_ylim(ymin=-task_height / 2, ymax=task_height * len(bottle_table) - task_height / 2)

    # no-wait
    jobs_data = db.construct_fespb_jobs_data_from_db(-1, expr_no_list, is_plot=True)

    machines_list = []
    for _, job in jobs_data["detail"].items():
        for _, (machines, _, _, _) in enumerate(job):
            for m_id in machines:
                if m_id not in machines_list:
                    machines_list.append(m_id)

    _, bottle_table, _, _ = db.fetch_scheduling_table(expr_no_list, is_draw=True)

    bottle_table = {k: bottle_table[k] for k in expr_no_list if k in bottle_table}

    task_height = 0.3

    yticks = []
    yticklabels = []

    latest_end_nowait = None

    for idx, (_, tasks) in enumerate(bottle_table.items()):
        yticks.append(task_height * idx)
        yticklabels.append(tasks[0].get("expr_name", "0")[-2:])

        for task in tasks:
            if task["real_start_time"] and task["ws_code_fjspb"]:
                real_start_time = datetime.strptime(task["real_start_time"], "%Y-%m-%d %H:%M:%S")
                real_end_time = datetime.strptime(task["real_end_time"], "%Y-%m-%d %H:%M:%S")
                start = mdates.date2num(real_start_time)
                end = mdates.date2num(real_end_time)

                ax3.broken_barh(
                    [(start, end - start)],
                    (task_height * idx - 0.1, task_height - 0.1),
                    facecolors=SPECIFIED_COLOR.get(task["ws_code_fjspb"], "green"),
                )

                if latest_end_nowait is None or end > latest_end_nowait:
                    latest_end_nowait = end

    ax3.xaxis_date()
    ax3.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))

    yticklabels = []
    ax3.set_yticks(yticks)
    ax3.set_yticklabels(yticklabels)

    ax3.set_xlim(earliest_start, latest_end_greedy)
    ax3.set_xticks([])
    ax3.set_xticklabels([])

    for idx, (_, tasks) in enumerate(bottle_table.items()):
        ax3.axhline(y=task_height * idx - task_height / 2, color="grey", linestyle="--", linewidth=0.5)

    ax3.set_ylim(ymin=-task_height / 2, ymax=task_height * len(bottle_table) - task_height / 2)

    # ax3.set_xlabel("Time")
    # ax3.set_ylabel("Experiments")
    # ax3.set_title("Experiment Perspective")

    legend_patches = []
    for ws_name, color in SPECIFIED_COLOR.items():
        patch = mpatches.Patch(color=color, label=ws_name)
        legend_patches.append(patch)
    ax3.legend(
        handles=legend_patches,
        title="Workstation",
        loc="upper center",
        bbox_to_anchor=(0.5, -0.15),
        ncol=2,
        frameon=False,
    )

    plt.tight_layout()
    plt.savefig(img_name, dpi=600)

    print(f"Earliest start time (greedy): {mdates.num2date(earliest_start)}")
    print(f"Latest end time (greedy): {mdates.num2date(latest_end_greedy)}")
    print(f"Latest end time (nowait): {mdates.num2date(latest_end_nowait)}")

    total_time_greedy_days = latest_end_greedy - earliest_start
    total_time_greedy_mins = total_time_greedy_days * 24 * 60
    print(f"Total time (greedy): {total_time_greedy_mins:.2f} minutes")

    total_time_nowait_days = latest_end_nowait - earliest_start
    total_time_nowait_mins = total_time_nowait_days * 24 * 60
    print(f"Total time (nowait): {total_time_nowait_mins:.2f} minutes")


if __name__ == "__main__":
    logger = AsyncLog()
    db: SchedulerDatabase = SchedulerDatabase(database_dir + database_file, logger, recover=True)
    plot_schedule(
        [
            "STC202601201548049421",
            "STC202601201548132700",
            "STC202601201547412700",
            "STC202601201548283958",
            "STC202601201548213423",
        ],
        img_name=f"./compare.png",
    )
