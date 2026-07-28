import json
import time
import sys, os
import sqlite3
import threading

import colorama
from colorama import Fore, Style

from collections import defaultdict
from datetime import datetime

from typing import Any

from multi_pms.utils.async_log import AsyncLog

colorama.init()


class SchedulerDatabase:
    def __init__(self, db_path: str, logger: AsyncLog, recover=False, *args):
        self.db_path = db_path
        self.logger = logger
        self.lock = threading.RLock()

        if not recover:
            self.is_db_init = False
        else:
            self.is_db_init = not self._is_empty_db()

    # Each operation creates a separate connection
    def _connect(self):
        return sqlite3.connect(self.db_path)

    # Check if the database is empty (no tables)
    def _is_empty_db(self) -> bool:
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = cursor.fetchall()
            return not tables

    # Clear and initialize the database table
    def reset_db(self):
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = cursor.fetchall()
            for table in tables:
                if table[0] != "sqlite_sequence":
                    cursor.execute(f"DROP TABLE {table[0]}")
            conn.commit()

            # Station definition information
            cursor.execute(
                """CREATE TABLE ws_defi_info (
                            workstationTypeCode TEXT PRIMARY KEY,
                            version TEXT,
                            allocates TEXT,
                            commands TEXT,
                            pipelines TEXT
                        )"""
            )
            # Station information
            cursor.execute(
                """CREATE TABLE ws_info (
                            workstationTypeCode TEXT,
                            workstationCode TEXT PRIMARY KEY,
                            version TEXT,
                            workstationName TEXT,
                            status TEXT,
                            sectionList TEXT,
                            allocates TEXT,
                            capacity INTEGER 
                        )"""
            )
            # Robot information
            cursor.execute(
                """CREATE TABLE robot_info (
                            robotTypeCode TEXT,
                            robotTypeName TEXT,
                            robotCode TEXT PRIMARY KEY,
                            robotName TEXT,
                            status TEXT,
                            electricityQuantity INTEGER,
                            sectionList TEXT,
                            clampList TEXT,
                            containerInfos TEXT
                        )"""
            )
            # Task information
            cursor.execute(
                """CREATE TABLE task_info (
                            task_group TEXT,
                            expr_id INTEGER,
                            expr_no TEXT PRIMARY KEY,
                            expr_name TEXT,
                            status TEXT,
                            stamp TEXT,
                            is_scheduled BOOLEAN DEFAULT FALSE,
                            abstract_status TEXT
                        )"""
            )
            # Task sequence information, start_time defaults to maximum value
            cursor.execute(
                f"""CREATE TABLE task_scheduled (
                            task_group TEXT,
                            name TEXT,
                            expr_name TEXT,
                            expr_no TEXT,
                            expr_id INTEGER,

                            step_id INTEGER,
                            job_length INTEGER,
                            
                            ws_type TEXT,
                            ws_version TEXT,
                            ws_arr TEXT,
                            ws_code_fjspb TEXT,
                            next_step_ws_code_fjspb TEXT,
                            time INTEGER,
                            
                            fjspb_index INTEGER,
                            status TEXT,
                            real_start_time TEXT,
                            real_end_time TEXT,
                            start_time INTEGER DEFAULT {sys.maxsize},
                            end_time INTEGER,
                            duration INTEGER,
                            lock BOOLEAN DEFAULT FALSE,
                            lock_periods TEXT, 

                            containers TEXT,
                            pipeline TEXT,
                            
                            PRIMARY KEY (expr_no, fjspb_index)
                        )"""
            )

            # Pointer information
            cursor.execute(
                """CREATE TABLE ptr_tb (
                            task_group TEXT PRIMARY KEY,
                            ptr INTEGER DEFAULT 0,
                            makespan INTEGER
                        )"""
            )

            conn.commit()

    # Update DB workstation info when a DMS message is received
    def update_db(self, msg: dict[str, Any]):
        task_list, robot_list, ws_list, ws_defi_list = (
            msg["taskList"],
            msg["robotList"],
            msg["workstationList"],
            msg["workstationDefinitionList"],
        )

        # Clean and reset DB if the task is uninitialized
        if not self.is_db_init:
            self.reset_db()

        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            try:
                # ----------------------Station definition information update----------------------
                conn.execute("BEGIN")
                for ws_defi in ws_defi_list:
                    cursor.execute(
                        "INSERT OR REPLACE INTO ws_defi_info (workstationTypeCode, version, allocates, commands, pipelines) VALUES (?, ?, ?, ?, ?)",
                        (
                            ws_defi["workstationTypeCode"],
                            ws_defi["version"],
                            json.dumps(ws_defi["allocates"]),
                            json.dumps(ws_defi["commands"]),
                            json.dumps(ws_defi["pipelines"]),
                        ),
                    )

                # Insert virtual process control workstation ProcessControl separately
                cursor.execute(
                    "INSERT OR REPLACE INTO ws_defi_info (workstationTypeCode, version, allocates, commands, pipelines) VALUES (?, ?, ?, ?, ?)",
                    (
                        "ProcessControl",
                        "1.0",
                        "",
                        "",
                        "",
                    ),
                )
                conn.commit()
                # -----------------------------------------------------------
                # ----------------------Station information update----------------------
                conn.execute("BEGIN")
                for ws in ws_list:
                    cursor.execute(
                        "INSERT OR REPLACE INTO ws_info (workstationTypeCode, workstationCode, version, workstationName, status, sectionList, allocates, capacity) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            ws["workstationTypeCode"],
                            ws["workstationCode"],
                            ws["version"],
                            ws["workstationName"],
                            ws["status"],
                            json.dumps(ws["sectionList"]),
                            json.dumps(ws["allocates"]),
                            ws.get("capacity", 1),
                        ),
                    )
                # Insert some virtual process control workstations separately
                for pc_ws_code in ["start", "end"]:
                    cursor.execute(
                        "INSERT OR REPLACE INTO ws_info (workstationTypeCode, workstationCode, version, workstationName, status, sectionList, allocates, capacity) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            "ProcessControl",
                            pc_ws_code,
                            pc_ws_code,
                            pc_ws_code,
                            "IDLE",
                            "",
                            "",
                            1e7,
                        ),
                    )
                conn.commit()
                # -------------------------------------------------------------------
                # ----------------------Robot information update-----------------------
                conn.execute("BEGIN")
                for rb in robot_list:
                    cursor.execute(
                        "INSERT OR REPLACE INTO robot_info (robotTypeCode, robotTypeName, robotCode, robotName, status, electricityQuantity, sectionList, clampList, containerInfos) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            rb["robotTypeCode"],
                            rb["robotTypeName"],
                            rb["robotCode"],
                            rb["robotName"],
                            rb["status"],
                            rb["electricityQuantity"],
                            json.dumps(rb["sectionList"]),
                            json.dumps(rb["clampList"]),
                            json.dumps(rb["containerInfos"]),
                        ),
                    )
                conn.commit()
                # -------------------------------------------------------------------

                # -----------------------Task information update---------------------
                conn.execute("BEGIN")
                for exp in task_list:
                    cursor.execute(
                        """
                        INSERT INTO task_info (expr_id, expr_no, expr_name, status, stamp) 
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(expr_no) DO UPDATE SET
                            expr_id = excluded.expr_id,
                            expr_name = excluded.expr_name,
                            status = excluded.status,
                            stamp = excluded.stamp
                        """,
                        (exp["id"], exp["expr_no"], exp["name"], exp["status"], exp["stamp"]),
                    )

                # Process tasks not in task_list or with status='error'
                expr_no_active_list = [exp["expr_no"] for exp in task_list if exp["status"] != "error"]

                # 1. All non-error tasks have abstract_status = ACTIVE_STATUS
                if expr_no_active_list:
                    placeholders_active = ",".join("?" * len(expr_no_active_list))
                    cursor.execute(
                        f"""
                        UPDATE task_info
                        SET abstract_status = ?
                        WHERE expr_no IN ({placeholders_active})
                        """,
                        ("active", *expr_no_active_list),
                    )

                # 2. All other tasks (including tasks with status='error' in task_list and tasks not in task_list)
                if expr_no_active_list:
                    placeholders_not_active = ",".join("?" * len(expr_no_active_list))
                    cursor.execute(
                        f"""
                        UPDATE task_info
                        SET abstract_status = ?, is_scheduled = ?
                        WHERE expr_no NOT IN ({placeholders_not_active})
                        """,
                        ("inactive", False, *expr_no_active_list),
                    )
                else:
                    # If there are no active tasks, update all
                    cursor.execute(
                        """
                        UPDATE task_info
                        SET abstract_status = ?, is_scheduled = ?
                        """,
                        ("inactive", False),
                    )

                conn.commit()
                # -----------------------------------------------------------
                # ----------------------Parse task list--------------------------
                if len(task_list) > 0:
                    conn.execute("BEGIN")

                    for exp in task_list:
                        expr_name = exp["name"]

                        fjspb_index = 0
                        is_lock = False
                        for step in exp["steps"]:
                            if step["workstationType"] == "lock":
                                is_lock = True
                            if step["workstationType"] == "unlock":
                                is_lock = False
                            if step["workstationType"] not in ["lock", "unlock"]:
                                ws_type = step["workstationType"]
                                ws_version = (
                                    ws_type if ws_type in ["start", "end"] else step["definitionVersion"]
                                )
                                ws_arr = self.fetch_ws_by_type_and_version(ws_type, ws_version)

                                step_time = int(step["time"]) if int(step["time"]) != 0 else 1

                                cursor.execute(
                                    """
                                    INSERT OR IGNORE INTO task_scheduled 
                                    (expr_no, expr_id, fjspb_index, expr_name, step_id, ws_type, ws_version, ws_arr, ws_code_fjspb, time, lock) 
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                    """,
                                    (
                                        exp["expr_no"],
                                        exp["id"],
                                        fjspb_index,
                                        expr_name,
                                        step["id"],
                                        ws_type,
                                        ws_version,
                                        ws_arr,
                                        None,
                                        step_time,
                                        is_lock,
                                    ),
                                )
                                fjspb_index += 1

                    # Update job_length in the task table
                    cursor.execute(
                        """ SELECT expr_no, MAX(fjspb_index) FROM task_scheduled GROUP BY expr_no """
                    )
                    max_fjspb_indexes = cursor.fetchall()
                    for expr_no, max_fjspb_index in max_fjspb_indexes:
                        cursor.execute(
                            """UPDATE task_scheduled SET job_length = ? WHERE expr_no = ?""",
                            (max_fjspb_index + 1, expr_no),
                        )

                    conn.commit()

                    # If the task has not been initialized, initialize the task
                    if not self.is_db_init:
                        print(
                            Fore.GREEN
                            + Style.BRIGHT
                            + "Received task when task list is empty, initializing scheduling database..."
                            + Style.RESET_ALL
                        )
                        self.is_db_init = True

                # ---------------------------------------------------------

                # ----------------------Task record update-----------------------
                conn.execute("BEGIN")
                if len(task_list) > 0:
                    for exp in task_list:
                        fjspb_index = 0
                        for step in exp["steps"]:
                            if step["workstationType"] not in ["lock", "unlock"]:
                                if "startTime" not in step:
                                    self.logger.warning(
                                        f"step is missing 'startTime' key (expr_no={exp['expr_no']})"
                                    )

                                cursor.execute(
                                    """
                                    UPDATE task_scheduled 
                                    SET status = ?, real_start_time = ?, real_end_time = ?
                                    WHERE expr_no = ? AND fjspb_index = ?
                                    """,
                                    (
                                        step["status"],
                                        step.get("startTime"),
                                        step["endTime"],
                                        exp["expr_no"],
                                        fjspb_index,
                                    ),
                                )
                                fjspb_index += 1
                conn.commit()
                # ---------------------------------------------------------

                # ----Set start_time to sys.maxsize for all inactive tasks in task_info table in task_scheduled-----
                # ------------------------Reschedule when new tasks arrive------------------------
                conn.execute("BEGIN")
                cursor.execute("SELECT expr_no FROM task_info WHERE abstract_status = ?", ("inactive",))
                inactive_expr_nos = [row[0] for row in cursor.fetchall()]
                cursor.execute(
                    f"""
                    UPDATE task_scheduled
                    SET start_time = ?
                    WHERE expr_no IN ({','.join('?' * len(inactive_expr_nos))})
                    """,
                    (sys.maxsize, *inactive_expr_nos),
                )
                conn.commit()
                # ---------------------------------------------------------

            except sqlite3.Error as e:
                conn.rollback()
                print(
                    f"Function {self.update_db.__name__} encountered an Error: {e}, rolling back transaction..."
                )

        return

    # Get all ws_code from the database
    def find_ws_code_list_from_db(self) -> list:
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            cursor.execute(f"SELECT workstationCode, workstationTypeCode, sectionList FROM ws_info")
            ws_codes = [(row[0], row[1], row[2]) for row in cursor.fetchall()]
            return ws_codes

    # Construct data for tasks in expr_no_list from the task list (start_time >= cur_ptr)
    def construct_fespb_jobs_data_from_db(self, cur_ptr: int, expr_no_list: list, is_plot=False) -> dict:
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()
            expr_no_placeholders = ",".join("?" * len(expr_no_list))

            if is_plot:
                cursor.execute(
                    f"""
                    SELECT * FROM task_scheduled 
                    WHERE expr_no IN ({expr_no_placeholders}) AND start_time >= ?
                    ORDER BY fjspb_index
                    """,
                    (*expr_no_list, cur_ptr),
                )
            else:
                # Choose tasks with start_time greater than or equal to cur_ptr and status not completed (including not_start\in_progress\error)
                cursor.execute(
                    f"""
                    SELECT * FROM task_scheduled 
                    WHERE expr_no IN ({expr_no_placeholders}) AND start_time >= ? AND status != 'completed'
                    ORDER BY fjspb_index
                    """,
                    (*expr_no_list, cur_ptr),
                )

            columns = [d[0] for d in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]

            jobs_data = {
                "detail": defaultdict(list),
                "info": {
                    "machine_capacities": {},
                    "num_jobs": None,
                    "num_machines": None,
                    "num_opers": None,
                    "machines_available_time": {},
                    "job_avail_time": {},
                    "job_lock": {},
                    "job_lock_periods": {},
                    "job_rightnow": {},
                },
            }

            # Lock for each task's steps
            job_lock = defaultdict(list)

            # Get tasks to be scheduled and all steps
            for step_data in rows:
                expr_no = step_data["expr_no"]

                if (
                    not is_plot
                    and step_data["status"] not in ["not_start"]
                    and step_data["ws_code_fjspb"] is not None
                ):
                    # ws_arr_list = [step_data["ws_code_fjspb"]]

                    # Do not schedule tasks that are in progress
                    continue
                else:
                    ws_arr_list = step_data["ws_arr"].split(",")

                    job_lock[expr_no].append(step_data["lock"])
                    jobs_data["detail"][expr_no].append(
                        (
                            ws_arr_list,
                            [step_data["time"]] * len(ws_arr_list),
                            "",
                            {
                                "start_time": step_data["start_time"],
                                "end_time": step_data["end_time"],
                                "ws_code_fjspb": step_data["ws_code_fjspb"],
                                "fjspb_index": step_data["fjspb_index"],
                                "job_length": step_data["job_length"],
                                "lock": step_data["lock"],
                                "status": step_data["status"],
                            },
                        )
                    )

            jobs_data["info"].update(
                {
                    "num_jobs": len(jobs_data["detail"]),
                    "num_opers": sum(len(v) for v in jobs_data["detail"].values()),
                }
            )

            machines_list = set()
            for one_task in jobs_data["detail"].values():
                for machines, *_ in one_task:
                    machines_list.update(machines)
            machines_list = list(machines_list)

            jobs_data["info"]["num_machines"] = len(machines_list)
            jobs_data["info"]["machine_capacities"].update(
                self.find_capacity_by_ws_code_from_db(machines_list)
            )

            # Find the available time for all workstations at the current pointer cur_ptr by iterating through all tasks
            # If the task: start_time > cur_ptr or end <= cur_ptr, the available time for the corresponding ws_code_fjspb is cur_ptr
            # If the task: start_time < cur_ptr < end, the available time for the corresponding ws_code_fjspb is end
            # If the task: start_time = cur_ptr
            #   1. If status = not_start, the available time for the corresponding ws_code_fjspb is cur_ptr
            #   2. Otherwise, the available time for the corresponding ws_code_fjspb is end
            # ws_code_fjspb may be duplicated, take the maximum available time for the corresponding ws_code_fjspb
            eligible_machines_list = list(jobs_data["info"]["machine_capacities"].keys())
            machines_available_time = defaultdict(lambda: cur_ptr)

            cursor.execute(
                f"""
                SELECT * FROM task_scheduled 
                WHERE expr_no IN ({expr_no_placeholders})
                ORDER BY fjspb_index
                """,
                expr_no_list,
            )
            columns = [description[0] for description in cursor.description]

            # Earliest start time for each task
            job_avail_time = defaultdict(int)
            # Lock periods for each task
            job_lock_periods = defaultdict(list)

            for row in cursor.fetchall():
                step_data = dict(zip(columns, row))
                expr_no = step_data["expr_no"]
                ws_code_fjspb = step_data["ws_code_fjspb"]
                start_time = step_data.get("start_time")
                end_time = step_data.get("end_time")
                lock_periods = step_data.get("lock_periods")

                job_lock_periods[expr_no] = json.loads(lock_periods) if lock_periods else []
                ws_arr_list = step_data["ws_arr"].split(",")

                for ws_code in ws_arr_list:
                    if (
                        step_data["name"] is not None and end_time is None
                    ):  # Represents a new task that has not been assigned and has no ws_code_fjspb
                        if ws_code in eligible_machines_list:
                            machines_available_time[ws_code] = max(machines_available_time[ws_code], cur_ptr)
                        job_avail_time[expr_no] = max(job_avail_time[expr_no], cur_ptr)
                    elif ws_code == ws_code_fjspb:
                        # Task starts after cur_ptr or ends before cur_ptr, take cur_ptr
                        # Task is still running at cur_ptr, take end_time
                        # Task is exactly at cur_ptr, two cases
                        if start_time > cur_ptr or end_time <= cur_ptr:
                            available_time = cur_ptr
                        elif start_time < cur_ptr < end_time:
                            available_time = end_time
                        else:
                            if step_data["status"] in ["not_start"]:
                                available_time = cur_ptr
                            else:
                                available_time = end_time

                        if ws_code in eligible_machines_list:
                            machines_available_time[ws_code] = max(
                                machines_available_time[ws_code], available_time, cur_ptr
                            )
                        job_avail_time[expr_no] = max(job_avail_time[expr_no], available_time, cur_ptr)
                    else:
                        if ws_code in eligible_machines_list:
                            machines_available_time[ws_code] = max(machines_available_time[ws_code], cur_ptr)
                        job_avail_time[expr_no] = max(job_avail_time[expr_no], cur_ptr)

            # Align the job with job_avail_time if cur_ptr is within lock_periods.
            # job_avail_time[expr_no] != end is to prevent misjudging non-lock segment operations closely connecting the last operation within the lock segment
            job_rightnow = {
                expr_no: any(
                    start <= cur_ptr + 1 < end and job_avail_time[expr_no] != end for start, end in periods
                )
                for expr_no, periods in job_lock_periods.items()
            }

            jobs_data["info"].update(
                {
                    "machines_available_time": machines_available_time,
                    "job_avail_time": job_avail_time,
                    "job_lock": job_lock,
                    "job_lock_periods": job_lock_periods,
                    "job_rightnow": job_rightnow,
                }
            )

            return jobs_data

    # “Set end_time = cur_ptr for completed steps with start <= cur_ptr < end
    # to avoid affecting subsequent scheduling
    def adjust_task_endtime_in_db(self, cur_ptr: int, expr_no_list: list):
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()
            expr_no_placeholders = ",".join("?" * len(expr_no_list))
            cursor.execute(
                f"""
                UPDATE task_scheduled
                SET end_time = ?
                WHERE end_time IS NOT NULL
                AND start_time <= ? AND end_time > ? AND status = 'completed' AND expr_no IN ({expr_no_placeholders})
                """,
                (cur_ptr, cur_ptr, cur_ptr, *expr_no_list),
            )
            conn.commit()

    # Determine if the end_time of the previous step is less than or equal to cur_ptr
    def is_last_step_endtime_lessequalthan_curptr(self, expr_no: str, fjspb_index: int, cur_ptr: int) -> bool:
        if fjspb_index == 0:
            return True  # If it is the first step, return True directly

        with self.lock, self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT end_time FROM task_scheduled
                WHERE expr_no = ? AND fjspb_index = ?
                """,
                (expr_no, fjspb_index - 1),
            )
            result = cursor.fetchone()

            if result is None or result[0] is None:
                return False  # If the previous step does not exist, return False

            last_step_end_time = result[0]
            return last_step_end_time <= cur_ptr

    # Retrieve capacity values from the database based on ws_code
    def find_capacity_by_ws_code_from_db(self, codes: list[str]) -> dict[str, int]:
        if not codes:
            return {}

        placeholders = ",".join("?" for _ in codes)
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            cursor.execute(
                f"SELECT workstationCode, capacity FROM ws_info WHERE workstationCode IN ({placeholders})",
                codes,
            )
            result = cursor.fetchall()

            capacities = {code: 0 for code in codes}
            for ws_code, capacity in result:
                capacities[ws_code] = capacity

            return capacities

    def find_makespan(self, task_group: str | None = None) -> int | None:
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            if task_group is None:
                cursor.execute("SELECT max(end_time) FROM task_scheduled")
            else:
                cursor.execute("SELECT makespan FROM ptr_tb WHERE task_group = ?", (task_group,))
            makespan = cursor.fetchone()[0]
            return makespan

    def find_cur_ptr(self, task_group: str) -> int:
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT ptr FROM ptr_tb WHERE task_group = ?", (task_group,))
            cur_ptr = cursor.fetchone()[0]
            return cur_ptr

    def write_ws_table_to_db(self, task_group: str, expr_no_list: list, ws_table: dict) -> int:
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            cursor.execute("BEGIN")
            expr_no_placeholders = ",".join("?" for _ in expr_no_list)

            cursor.execute(
                f"""
                    UPDATE task_info
                    SET
                    task_group = ?,
                    is_scheduled = ?
                    WHERE expr_no IN ({expr_no_placeholders})
                """,
                [task_group, True, *expr_no_list],
            )
            conn.commit()

            cursor.execute("BEGIN")

            # Process data into task sequences for each machine
            for ws_code_fjspb, tasks in ws_table.items():
                for task in tasks:
                    cursor.execute(
                        """
                        UPDATE task_scheduled
                        SET
                        task_group = ?,
                        name = ?,
                        ws_code_fjspb = ?,
                        start_time = ?,
                        end_time = ?,
                        duration = ?
                        WHERE expr_no = ? AND fjspb_index = ?""",
                        (
                            task_group,
                            task["name"],
                            task["ws_code_fjspb"],
                            task["start_time"],
                            task["end_time"],
                            task["duration"],
                            task["expr_no"],
                            task["fjspb_index"],
                        ),
                    )

            conn.commit()

            # Iterate through the entire list and update the next_step_ws_code_fjspb field for each task
            cursor.execute("BEGIN")
            cursor.execute("SELECT * FROM task_scheduled")
            column_names = [description[0] for description in cursor.description]
            rows = cursor.fetchall()

            for row in rows:
                row_data = dict(zip(column_names, row))

                cur_b_id = row_data["expr_no"]
                cur_fjspb_index = row_data["fjspb_index"]

                cursor.execute(
                    """
                    SELECT ws_code_fjspb 
                    FROM task_scheduled 
                    WHERE expr_no = ? AND fjspb_index = ?
                    """,
                    (cur_b_id, cur_fjspb_index + 1),
                )
                next_ws_code_fjspb = cursor.fetchone()
                if next_ws_code_fjspb:
                    # Update the next_step_ws_code_fjspb field of the current record
                    cursor.execute(
                        """
                        UPDATE task_scheduled 
                        SET next_step_ws_code_fjspb = ? 
                        WHERE expr_no = ? AND fjspb_index = ?""",
                        (next_ws_code_fjspb[0], cur_b_id, cur_fjspb_index),
                    )
            conn.commit()

            # Iterate through the entire list and shift the entire table's time to the left by earliest_time

            # Find the earliest start time
            expr_no_placeholders = ",".join("?" * len(expr_no_list))
            cursor.execute(
                f"""
                SELECT MIN(start_time) 
                FROM task_scheduled 
                WHERE expr_no IN ({expr_no_placeholders})
                """,
                expr_no_list,
            )
            earliest_time = cursor.fetchone()[0]

            # Shift the time of expr_no in progress to the left by earliest_time
            cursor.execute("BEGIN")
            cursor.execute(
                f"SELECT * FROM task_scheduled WHERE expr_no IN ({expr_no_placeholders})",
                expr_no_list,
            )
            column_names = [description[0] for description in cursor.description]
            rows = cursor.fetchall()

            for row in rows:

                row_data = dict(zip(column_names, row))
                if row_data["start_time"] and row_data["end_time"]:
                    cursor.execute(
                        """
                            UPDATE task_scheduled 
                            SET start_time = ?, end_time = ? 
                            WHERE expr_no = ? AND fjspb_index = ?""",
                        (
                            row_data["start_time"] - earliest_time,
                            row_data["end_time"] - earliest_time,
                            row_data["expr_no"],
                            row_data["fjspb_index"],
                        ),
                    )
            conn.commit()

            # Iterate through the entire list and update the lock_periods for each task
            cursor.execute("SELECT DISTINCT expr_no FROM task_scheduled")
            all_exprs = [row[0] for row in cursor.fetchall()]

            for expr_no in all_exprs:
                # Retrieve data sorted by step
                cursor.execute(
                    """
                    SELECT fjspb_index, start_time, end_time, lock
                    FROM task_scheduled
                    WHERE expr_no=?
                    ORDER BY fjspb_index
                """,
                    (expr_no,),
                )
                rows = cursor.fetchall()

                lock_periods = []
                in_lock = False
                start_time = None

                for fjspb_index, s_time, e_time, lock in rows:
                    if lock:  # Currently in a lock
                        if not in_lock:
                            # New lock period starts
                            in_lock = True
                            start_time = s_time
                        # Otherwise, still in the lock period, continue
                    else:
                        if in_lock:
                            # Lock period ends
                            lock_periods.append([start_time, prev_end_time])
                            in_lock = False
                    prev_end_time = e_time  # Save the previous end_time

                # Finalize: if still in a lock period at the end
                if in_lock:
                    lock_periods.append([start_time, prev_end_time])

                cursor.execute(
                    """
                    UPDATE task_scheduled
                    SET lock_periods=?
                    WHERE expr_no=?
                """,
                    (json.dumps(lock_periods), expr_no),
                )

            conn.commit()

            # Find the makespan
            expr_no_placeholders = ",".join("?" * len(expr_no_list))
            cursor.execute(
                f"""
                SELECT MAX(end_time) 
                FROM task_scheduled 
                WHERE expr_no IN ({expr_no_placeholders})
                """,
                expr_no_list,
            )
            makespan = cursor.fetchone()[0]

            return makespan

    def fetch_scheduling_table(self, expr_no_list, is_draw=False):
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            expr_no_placeholders = ",".join("?" * len(expr_no_list))
            cursor.execute(
                f"SELECT * FROM task_scheduled WHERE expr_no IN ({expr_no_placeholders}) ORDER BY start_time",
                expr_no_list,
            )

            tasks_info = cursor.fetchall()
            columns = [description[0] for description in cursor.description]

            raw_ws_table = defaultdict(list)
            raw_bottle_table = defaultdict(list)

            adjusted_ws_table = defaultdict(list)
            temp_bottle_table = defaultdict(list)

            for row in tasks_info:
                full_task_data = dict(zip(columns, row))
                if (
                    full_task_data["ws_code_fjspb"] and full_task_data["start_time"] < sys.maxsize
                ) or is_draw:
                    ws_code = full_task_data["ws_code_fjspb"]
                    b_id = full_task_data["expr_id"]
                    expr_no = full_task_data["expr_no"]

                    # Original format table
                    raw_ws_table[ws_code].append(full_task_data)
                    raw_bottle_table[expr_no].append(full_task_data)

                    # Only keep the required fields
                    adjusted_task_data = {
                        "stepId": full_task_data["step_id"],
                        "startTime": full_task_data["start_time"],
                        "endTime": full_task_data["end_time"],
                        "expr_no": full_task_data["expr_no"],
                        "taskInstanceId": full_task_data["expr_id"],
                    }

                    adjusted_ws_table[ws_code].append(adjusted_task_data)
                    temp_bottle_table[b_id].append(adjusted_task_data)

            adjusted_bottle_table = [
                {
                    "taskInstanceId": task_id,
                    "startTime": min([step["startTime"] for step in steps]),
                    "endTime": max([step["endTime"] for step in steps if step["endTime"]]),
                    "stepList": steps,
                }
                for task_id, steps in temp_bottle_table.items()
            ]

            return raw_ws_table, raw_bottle_table, adjusted_ws_table, adjusted_bottle_table

    # Retrieve step info using primary key (expr_no, fjspb_index).
    def fetch_step_info(self, expr_no, fjspb_index):
        if expr_no is None or fjspb_index is None:
            return None

        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT * FROM task_scheduled
                WHERE expr_no = ? AND fjspb_index = ?
                """,
                (
                    expr_no,
                    fjspb_index,
                ),
            )
            column_names = [description[0] for description in cursor.description]
            row = cursor.fetchone()

            if row is None:
                return None

            step_data = dict(zip(column_names, row))
            return step_data

    # “Retrieve all steps of the task using expr_no
    def fetch_task_info(self, expr_no):
        if expr_no is None:
            return None

        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            task_data = defaultdict()

            cursor.execute(
                "SELECT * FROM task_info WHERE expr_no = ?",
                (expr_no,),
            )
            column_names = [description[0] for description in cursor.description]
            row = cursor.fetchone()
            if row is None:
                return None

            task_info = dict(zip(column_names, row))

            task_data.update(
                {
                    "task_group": task_info["task_group"],
                    "expr_no": task_info["expr_no"],
                    "expr_name": task_info["expr_name"],
                    "expr_id": task_info["expr_id"],
                    "status": task_info["status"],
                    "stamp": task_info["stamp"],
                    "abstract_status": task_info["abstract_status"],
                    "is_scheduled": task_info["is_scheduled"],
                }
            )

            # Ensure order
            cursor.execute(
                "SELECT * FROM task_scheduled WHERE expr_no = ? ORDER BY fjspb_index",
                (expr_no,),
            )
            column_names = [description[0] for description in cursor.description]
            rows = cursor.fetchall()
            if rows is None:
                return None

            task_data["steps"] = []
            for row in rows:
                task_data["steps"].append(dict(zip(column_names, row)))
            return task_data

    # Find the sectionList of the workstation
    def fetch_ws_sections(self, ws_code) -> str:
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            if ws_code:
                cursor.execute(
                    "SELECT sectionList FROM ws_info WHERE workstationCode = ?",
                    (ws_code,),
                )
                row = cursor.fetchone()
                if row is None:
                    return ""
                return row[0]  # Return the value of the sectionList field
            else:
                return ""

    def fetch_ws_by_type_and_version(self, ws_type: str, ws_version: str) -> list:
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            if ws_type in ["start", "end"]:
                return ws_type

            cursor.execute(
                """
                SELECT workstationCode 
                FROM ws_info 
                WHERE workstationTypeCode = ? AND version = ?
                """,
                (ws_type, ws_version),
            )
            rows = cursor.fetchall()
            ws_codes = [row[0] for row in rows]
            return ",".join(ws_codes)

    def find_old_task_names(self) -> dict:
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()
            result = defaultdict(dict)

            cursor.execute("SELECT task_group, expr_no, expr_name FROM task_info")
            tasks = cursor.fetchall()

            for task_group, expr_no, expr_name in tasks:
                # None group is categorized as un_scheduled
                group = task_group if task_group is not None else "un_scheduled"

                # Query steps, only ws_code_fjspb
                cursor.execute(
                    """SELECT ws_type FROM task_scheduled
                    WHERE expr_no = ?
                    ORDER BY fjspb_index""",
                    (expr_no,),
                )
                steps = [row[0] for row in cursor.fetchall() if row[0] is not None]

                result[group].update({expr_no: {"expr_name": expr_name, "expr_steps": steps}})

            return result

    def update_ptr(self, group, new_ptr, new_makespan):
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()
            conn.execute("BEGIN")
            cursor.execute(
                """
                INSERT OR REPLACE INTO ptr_tb (task_group, ptr, makespan)
                VALUES (?, ?, ?)
                """,
                (group, new_ptr, new_makespan),
            )
            conn.commit()
            return

    # Given cur_ws_ptr, find the previous ptr position and real time
    # First determine the previous ptr position, then read the task_scheduled table to find the earliest real_start_time at that position
    def find_ws_ptr_old_and_realtime(self, cur_ws_ptr: int):
        """
        From cur_ws_ptr going backward, find the most recent task event time point (start or end),
        and return the real_time corresponding to that time point.
        """
        with self.lock, self._connect() as conn:
            cursor = conn.cursor()

            # Find the largest event time point < cur_ws_ptr
            cursor.execute(
                """
                SELECT t
                FROM (
                    SELECT start_time AS t
                    FROM task_scheduled
                    WHERE start_time < ?

                    UNION ALL

                    SELECT end_time AS t
                    FROM task_scheduled
                    WHERE end_time < ?
                )
                ORDER BY t DESC
                LIMIT 1;
                """,
                (cur_ws_ptr, cur_ws_ptr),
            )

            row = cursor.fetchone()
            if row is None or row[0] is None:
                return None, None

            ws_ptr_old = row[0]

            # Find the real_time corresponding to this event point
            cursor.execute(
                """
                SELECT
                    CASE
                        WHEN start_time = ? THEN real_start_time
                        WHEN end_time   = ? THEN real_end_time
                    END AS real_t
                FROM task_scheduled
                WHERE start_time = ? OR end_time = ?
                AND real_t IS NOT NULL
                ORDER BY real_t
                LIMIT 1;
                """,
                (ws_ptr_old, ws_ptr_old, ws_ptr_old, ws_ptr_old),
            )

            row = cursor.fetchone()
            ws_ptr2realtime = row[0] if row else None

            return ws_ptr_old, ws_ptr2realtime


def find_idle_periods(conn_sql: sqlite3.Connection, min_gap=80):
    cursor = conn_sql.cursor()

    cursor.execute("SELECT start_time, end_time FROM task_scheduled")
    rows = cursor.fetchall()

    times = []
    for s, e in rows:
        if s is not None:
            times.append(s)
        if e is not None:
            times.append(e)

    times = sorted(set(times))

    idle_periods = []
    for i in range(len(times) - 1):
        gap = times[i + 1] - times[i]
        if gap > min_gap:
            idle_periods.append((times[i], times[i + 1]))

    return idle_periods
