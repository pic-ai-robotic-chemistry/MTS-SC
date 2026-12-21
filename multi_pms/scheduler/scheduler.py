import re
import collections
import sqlite3
from collections import defaultdict
from pprint import pprint, pformat
from typing import Any

import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import matplotlib.colors as mcolors
import matplotlib.patches as mpatches

from docplex.cp.model import *

from multi_pms.obj.db_tools import SchedulerDatabase
from multi_pms.utils.async_log import AsyncLog
from algorithm.mtssc_cp import mtssc_cp
from algorithm.mtssc_or import mtssc_or


class Scheduler:
    def __init__(self, logger: AsyncLog, db: SchedulerDatabase):
        self.logger = logger
        self.db = db

        # Plot colors.
        self.colors = self.color_filter()

    def color_filter(self):
        colors = set(mcolors.CSS4_COLORS.keys())
        whites = {
            "white",
            "whitesmoke",
            "snow",
            "seashell",
            "linen",
            "ivory",
            "honeydew",
            "floralwhite",
            "ghostwhite",
            "aliceblue",
            "azure",
            "mintcream",
            "oldlace",
            "antiquewhite",
        }
        return list(colors - whites)

    def do_schedule(self, task_group, cur_ptr, expr_no_list, time_limit=120):
        self.logger.debug(f"Starting to fetch task data, cur_ptr={cur_ptr}, expr_no_list={expr_no_list}")
        # Find unfinished task data (start_time >= cur_ptr)
        jobs_data = self.db.construct_fespb_jobs_data_from_db(cur_ptr, expr_no_list)
        self.logger.debug(f"Task data construction completed")

        # 1.shifted_jobs_data: fjspb_index is numbered starting from 0; the machine available times in ["info"] are shifted backward by cur_ptr and reset to zero.
        # 2.mapped, job_id and machine are both mapped from strings to numbers
        shifted_jobs_data, shifted_mapping = self.shift_fjspb_index(cur_ptr, jobs_data)
        mapped_jobs_data, mappings = self.map_jobs_data(shifted_jobs_data)

        for job in mapped_jobs_data["detail"].values():
            for task_id, (machines, durations, _) in enumerate(job):
                machines[:] = [m - 1 for m in machines]

        # _, mapped_ws_table, mapped_batch_capacities, mapped_machines_list = mtssc_cp(
        #     mapped_jobs_data, time_limit=time_limit
        # )

        _, mapped_ws_table, mapped_batch_capacities, mapped_machines_list = mtssc_or(
            mapped_jobs_data, time_limit=10
        )

        if mapped_ws_table is None:
            self.logger.info_red_bright("scheduler: failed.")
            return None

        # 1.remapped: job_id and machine are both mapped from numbers to strings;
        # 2.reshifted, fjspb_index is shifted back from 0 to the normal numbering, and the task is overall delayed by cur_ptr
        shifted_ws_table, machines_list, batch_capacities = self.remap_ws_table(
            mapped_ws_table, mapped_machines_list, mapped_batch_capacities, mappings
        )
        ws_table = self.reshift_ws_table(cur_ptr, shifted_ws_table, shifted_mapping)

        if ws_table:
            makespan = self.db.write_ws_table_to_db(task_group, expr_no_list, ws_table)
            return makespan
        else:
            self.logger.info_red_bright("No solution found.")
            return None

    # Re-index jobs starting from 0, recording the mapping from original index to new index
    def shift_fjspb_index(self, cur_ptr, jobs_data):
        shifted = copy.deepcopy(jobs_data)
        index_map, reverse_map = defaultdict(dict), defaultdict(dict)

        for job_id, job in shifted["detail"].items():
            mapping = {task[3]["fjspb_index"]: idx for idx, task in enumerate(job)}
            reverse = {v: k for k, v in mapping.items()}

            # Update fjspb_index
            for task in job:
                task[3]["fjspb_index"] = mapping[task[3]["fjspb_index"]]

            index_map[job_id] = mapping
            reverse_map[job_id] = reverse

        # Shift available times
        info = shifted["info"]
        info["machines_available_time"] = {k: v - cur_ptr for k, v in info["machines_available_time"].items()}
        info["job_avail_time"] = {k: v - cur_ptr for k, v in info["job_avail_time"].items()}

        return shifted, {"index_mapping": index_map, "reverse_mapping": reverse_map}

    def map_jobs_data(self, jobs_data):
        # Create mapping tables
        job_mapping = {job: idx for idx, job in enumerate(jobs_data["detail"].keys())}
        reverse_job_mapping = {idx: job for job, idx in job_mapping.items()}

        machine_names = set(jobs_data["info"]["machine_capacities"].keys())

        machine_mapping = {m: i + 1 for i, m in enumerate(machine_names)}

        reverse_machine_mapping = {idx - 1: m for m, idx in machine_mapping.items()}

        # Param mapping table
        param_mapping = {}
        param_counter = 1  # Normal parameters are numbered starting from 1, -1 means no parameter

        # Map info
        info = copy.deepcopy(jobs_data["info"])
        info["job_avail_time"] = {job_mapping[j]: t for j, t in info["job_avail_time"].items()}
        info["job_lock"] = {job_mapping[j]: l for j, l in info["job_lock"].items()}
        info["job_lock_periods"] = {job_mapping[j]: p for j, p in info["job_lock_periods"].items()}
        info["job_rightnow"] = {job_mapping[j]: r for j, r in info["job_rightnow"].items()}

        machine_capacities = {machine_mapping[m]: cap for m, cap in info["machine_capacities"].items()}
        machines_available_time = {
            machine_mapping[m]: time for m, time in info["machines_available_time"].items()
        }
        info["machine_capacities"] = [machine_capacities[key] for key in sorted(machine_capacities)]
        info["machines_available_time"] = [
            machines_available_time[key] for key in sorted(machines_available_time)
        ]

        # Map detail
        detail_mapped = {}
        for job, tasks in copy.deepcopy(jobs_data["detail"]).items():
            mapped_job = job_mapping[job]
            detail_mapped[mapped_job] = []
            for machine_list, processtimes, machine_details, extra_info in tasks:
                mapped_machine_list = [machine_mapping[m] for m in machine_list]

                # Handle parameter mapping, only get the param of the first machine_details
                first_param = machine_details[0]["param"].copy() if machine_details else {}
                first_param.pop("bottle_count", None)
                param_str = str(first_param) if first_param else "{}"  # Handle empty dictionary case

                if param_str not in param_mapping:
                    param_mapping[param_str] = -1 if first_param == {} else param_counter
                    mapped_param = param_mapping[param_str]
                    if first_param != {}:
                        param_counter += 1
                else:
                    mapped_param = param_mapping[param_str]  # Directly get the existing number

                detail_mapped[mapped_job].append((mapped_machine_list, processtimes, mapped_param))

        mappings = {
            "job_mapping": job_mapping,
            "reverse_job_mapping": reverse_job_mapping,
            "machine_mapping": machine_mapping,
            "reverse_machine_mapping": reverse_machine_mapping,
            "param_mapping": param_mapping,
            "reverse_param_mapping": {v: k for k, v in param_mapping.items()},
        }

        mapped_jobs_data = {"detail": detail_mapped, "info": info}
        return mapped_jobs_data, mappings

    def remap_ws_table(self, mapped_ws_table, mapped_machines_list, mapped_batch_capacities, mappings):
        shifted_ws_table = {}
        for ws_code, tasks in mapped_ws_table.items():
            machine_name = mappings["reverse_machine_mapping"][int(ws_code)]
            updated_tasks = []
            for task in tasks:
                job_id = mappings["reverse_job_mapping"][int(task["expr_no"])]
                # First update name then update job_id
                task["name"] = task["name"].replace(f"M{int(ws_code)}", f"M{machine_name}")
                task["name"] = task["name"].replace(f"B{int(task['expr_no'])}", f"B{job_id}")
                task["ws_code_fjspb"] = machine_name
                task["expr_no"] = job_id
                updated_tasks.append(task)
            shifted_ws_table[machine_name] = updated_tasks

        machines_list = [mappings["reverse_machine_mapping"][i] for i in mapped_machines_list]
        batch_capacities = {
            mappings["reverse_machine_mapping"][i]: capacity
            for i, capacity in mapped_batch_capacities.items()
        }
        return shifted_ws_table, machines_list, batch_capacities

    # Restore fjspb_index in ws_table, update the number after T in task names, and update start_time and end_time
    def reshift_ws_table(self, cur_ptr, shifted_ws_table, shifted_mapping):
        ws_table = copy.deepcopy(shifted_ws_table)
        for ws_code, tasks in ws_table.items():
            for task in tasks:
                expr_no = task["expr_no"]
                original_index = shifted_mapping["reverse_mapping"][expr_no][task["fjspb_index"]]
                task["fjspb_index"] = original_index
                task["name"] = re.sub(r"(T)(\d+)", rf"T{original_index}", task["name"])

                task["start_time"] += cur_ptr
                task["end_time"] += cur_ptr
        return ws_table

    def plot_schedule(self, cur_ptr, expr_no_list, img_name="schedule.svg"):
        jobs_data = self.db.construct_fespb_jobs_data_from_db(-1, expr_no_list, is_plot=True)

        machines_list = []
        for job_id, job in jobs_data["detail"].items():
            for task_id, (machines, durations, _, _) in enumerate(job):
                for m_id in machines:
                    if m_id not in machines_list:
                        machines_list.append(m_id)

        makespan = self.db.find_makespan()
        ws_table, bottle_table, _, _ = self.db.fetch_scheduling_table(expr_no_list)

        # Draw Gantt chart
        fig, (ax1, ax3) = plt.subplots(
            2, 1, figsize=(18, 10), sharex=True, gridspec_kw={"height_ratios": [2, 1]}
        )

        # Calculate the maximum number of tasks each machine can handle at the same time
        machine_max_tasks = {}
        for m_id in machines_list:
            if not ws_table[m_id]:  # If the machine has no tasks, skip
                continue
            max_time = max(
                task["end_time"] for task in ws_table[m_id] if task["end_time"]
            )  # Calculate the latest time for the machine
            time_task_count = {}
            for t in range(max_time + 1):  # Iterate from 0 to max_time
                time_task_count[t] = 0
                for task in ws_table[m_id]:
                    if task["start_time"] == t:  # Only count tasks that start at the current pointer time
                        time_task_count[t] += 1
            machine_max_tasks[m_id] = max(time_task_count.values())

        actual_machines_list = [m_id for m_id in machines_list if m_id in machine_max_tasks]

        task_height = 0.3

        # Calculate the height each machine occupies on the y-axis and the starting y-axis position for each machine
        machine_y_height = {m_id: task_height * machine_max_tasks[m_id] for m_id in actual_machines_list}

        machine_y_start = {}
        cumulative_height = 0
        for m_id in actual_machines_list:
            machine_y_start[m_id] = cumulative_height
            cumulative_height += machine_y_height[m_id]

        expr_name_to_color = {}

        for m_index, m_id in enumerate(actual_machines_list):
            current_y_base = machine_y_start[m_id]
            last_end = -1
            current_y = current_y_base
            for task in ws_table[m_id]:
                if task["start_time"] < sys.maxsize:
                    job_id = task["expr_no"]
                    bar_height = task_height

                    if last_end <= task["start_time"]:
                        current_y = current_y_base
                    else:
                        current_y += bar_height
                    last_end = task["end_time"]

                    expr_name = job_id
                    if expr_name not in expr_name_to_color:
                        expr_name_to_color[expr_name] = mcolors.CSS4_COLORS[
                            self.colors[hash(expr_name) % len(self.colors)]
                        ]
                    color = expr_name_to_color[expr_name]

                    ax1.broken_barh(
                        [(task["start_time"], task["duration"])],
                        (current_y, bar_height),
                        facecolors=color,
                        edgecolor="none",
                    )

        ax1.axvline(x=cur_ptr, color="b", linestyle="-", label="Current Pointer")
        ax1.axvline(x=makespan, color="r", linestyle="-", label="Makespan")

        yticks = [machine_y_start[m_id] + machine_y_height[m_id] / 2 for m_id in actual_machines_list]
        yticklabels = [
            f"{m}" if m != "manual_workstation" else "muffle_station" for m in actual_machines_list
        ]

        for m_id in actual_machines_list:
            ax1.axhline(y=machine_y_start[m_id], color="grey", linestyle="--", linewidth=0.5)

        ax1.set_yticks(yticks)
        ax1.set_yticklabels(yticklabels)
        ax1.set_ylim(0, cumulative_height)
        ax1.set_xlim(xmin=0)
        ax1.set_ylabel("Machines")
        ax1.set_title("Workstation Perspective")

        legend_patches = [
            mpatches.Patch(color=color, label=expr_name) for expr_name, color in expr_name_to_color.items()
        ]
        ax1.legend(handles=legend_patches, loc="upper left", fontsize=10, bbox_to_anchor=(1.01, 1.01))

        for idx, (job_id, tasks) in enumerate(bottle_table.items()):
            lock_periods = json.loads(tasks[0].get("lock_periods", "[]"))

            # Draw lock boxes
            if lock_periods:
                for period in lock_periods:
                    lock_start, lock_end = period
                    if lock_start < sys.maxsize:
                        y = task_height * idx
                        h = task_height
                        across = 0.5
                        lock_color_name = "FireBrick"
                        # Vertical line
                        ax3.plot(
                            [lock_start, lock_start],
                            [y - h / 2 + 0.1 / 2, y + h / 2 - 0.1 / 2],
                            color=lock_color_name,
                            lw=3,
                        )
                        # Bottom horizontal line
                        ax3.plot(
                            [lock_start, lock_start + across],
                            [y - h / 2 + 0.1 / 2, y - h / 2 + 0.1 / 2],
                            color=lock_color_name,
                            lw=3,
                        )
                        # Top horizontal line
                        ax3.plot(
                            [lock_start, lock_start + across],
                            [y + h / 2 - 0.1 / 2, y + h / 2 - 0.1 / 2],
                            color=lock_color_name,
                            lw=3,
                        )

                        ax3.plot(
                            [lock_end, lock_end],
                            [y - h / 2 + 0.1 / 2, y + h / 2 - 0.1 / 2],
                            color=lock_color_name,
                            lw=3,
                        )
                        # Bottom horizontal line
                        ax3.plot(
                            [lock_end - across, lock_end],
                            [y - h / 2 + 0.1 / 2, y - h / 2 + 0.1 / 2],
                            color=lock_color_name,
                            lw=3,
                        )
                        # Top horizontal line
                        ax3.plot(
                            [lock_end - across, lock_end],
                            [y + h / 2 - 0.1 / 2, y + h / 2 - 0.1 / 2],
                            color=lock_color_name,
                            lw=3,
                        )

            for task in tasks:
                if task["start_time"] < sys.maxsize and task["ws_code_fjspb"]:
                    ax3.broken_barh(
                        [(task["start_time"], task["duration"])],
                        (task_height * idx - 0.1, task_height - 0.1),
                        facecolors=mcolors.CSS4_COLORS[
                            self.colors[hash(task["ws_code_fjspb"]) % len(self.colors)]
                        ],
                    )

        ax3.axvline(x=cur_ptr, color="b", linestyle="-", label="Current Pointer")
        ax3.axvline(x=makespan, color="r", linestyle="-", label="Makespan")

        ax3.set_yticks([task_height * idx for idx in range(len(bottle_table))])
        ax3.set_yticklabels([("task {}".format(b_id)) for b_id in bottle_table.keys()])

        for idx, (job_id, tasks) in enumerate(bottle_table.items()):
            ax3.axhline(y=task_height * idx - task_height / 2, color="grey", linestyle="--", linewidth=0.5)

        ax3.set_ylim(ymin=-task_height / 2, ymax=task_height * len(bottle_table) - task_height / 2)
        ax3.set_xlim(xmin=0)
        ax3.xaxis.set_major_locator(ticker.MaxNLocator(integer=True))
        ax3.set_xlabel("Time")
        ax3.set_ylabel("Experiments")
        ax3.set_title("Experiment Perspective")

        xticks = list(ax3.get_xticks())
        xticks.extend([cur_ptr, makespan])
        ax3.set_xticks(xticks)

        ax1.set_xlim(ax3.get_xlim())

        plt.tight_layout()
        plt.savefig(img_name)
