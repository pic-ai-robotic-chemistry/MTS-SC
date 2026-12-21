import logging
import json
import time
import threading
import sys, os

parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
grandparent_dir = os.path.abspath(os.path.join(parent_dir, ".."))

if parent_dir not in sys.path:
    sys.path.append(parent_dir)
if grandparent_dir not in sys.path:
    sys.path.append(grandparent_dir)

import copy
import signal
import queue
import collections
import argparse
import shutil
import requests
import asyncio

from itertools import chain

from flask import Flask, request, jsonify
from pprint import pformat

import colorama
from colorama import Fore, Style

from scheduler.scheduler import Scheduler

from obj.db_tools import *
from utils.async_log import AsyncLog
from utils.args import parse_arguments

from obj.step import Step
from obj.task import AllTasks


database = "/database"
database_file = "/task.sqlite"
json_file_path = "/full_data.json"

database_dir = os.path.dirname(os.path.abspath(__file__)) + database


class TaskScheduling:
    def __init__(self):
        colorama.init()

        # --------------------Log settings-----------------------------
        self.logger = AsyncLog(self.__class__.__name__)
        # --------------------------------------------------------

        # --------------------Load parameters--------------------
        self.args = parse_arguments()
        if self.args.debug:
            self.logger.info_red_bright("Debug mode")
            flask_route, flask_port = "/scheduling_test", 5061
        else:
            self.logger.info_green_bright("Normal mode")
            flask_route, flask_port = "/scheduling", 5060
        # -------------------------------------------------------

        # --------------------Database settings-----------------------------
        self.db: SchedulerDatabase = SchedulerDatabase(
            database_dir + database_file, self.logger, recover=self.args.recover
        )
        # --------------------------------------------------------

        # --------------------Scheduler settings-----------------------------
        self.scheduler: Scheduler = Scheduler(self.logger, self.db)
        # ----------------------------------------------------------

        self.all_tasks: AllTasks = AllTasks(self.logger, self.db)

        # Currently received tasks, used to detect if new tasks have been generated
        self.new_task_names = {}

        # Each task group corresponds to a coroutine, each coroutine has corresponding updatedFlag and ptr
        self.task_group_to_coroutine = defaultdict(dict)

        # Task update indicator flag
        self.task_group_flag_updated = defaultdict()
        # Task step not meeting expected completion time indicator flag
        self.task_group_over_expect = defaultdict(dict)

        self.msg_lock = threading.Lock()

        # Flask backend, communicates with DMS to receive global status
        self.app = Flask(__name__)
        self.flask_route = flask_route
        self.flask_port = flask_port
        self.setup_routes()

        self.schedule_id = 0

        # Current messages to be sent to DMS
        self.assign_lock = threading.Lock()
        self.assign_cur_queue = queue.Queue()

        self.robot_list = defaultdict(list)
        self.robot_list["GX305"] = ["hf_robot_4", "ur_303_spectroscopy_robot"]

        self.exit_event = threading.Event()

        # Coroutine event loop
        self.async_loop = asyncio.new_event_loop()
        self.trigger_condition = asyncio.Condition()

    # Establish communication with DMS, receive tasks, devices, and bottle status
    def run_flask(self):
        self.logger.info(
            "Thread 1 started: Flask server, establishing communication with DMS, receiving tasks, devices, and bottle status, returning current tasks"
        )
        log = logging.getLogger("werkzeug")
        log.setLevel(logging.CRITICAL)
        self.app.run(host="0.0.0.0", port=self.flask_port, debug=True, use_reloader=False)
        self.logger.info("Thread 1 exited...")

    def task_trigger(self):
        async def _notify():
            async with self.trigger_condition:
                self.trigger_condition.notify_all()  # Notify all waiting coroutines

        asyncio.run_coroutine_threadsafe(_notify(), self.async_loop)

    def setup_routes(self):
        @self.app.route(self.flask_route, methods=["POST"])
        def scheduling():
            full_data: dict = json.loads(request.data.decode("utf-8"))
            with open(database_dir + json_file_path, "w", encoding="utf-8") as f:
                json.dump(full_data, f, indent=4, ensure_ascii=False)

            # Update task sequence and database
            with self.msg_lock:
                self.db.update_db(full_data)
                self.new_task_names = self.all_tasks.update(
                    full_data, self.task_group_flag_updated, self.task_group_over_expect
                )
                self.update_coroutines(*self.all_tasks.get_latest_task_changes())

            # Trigger coroutine updates
            self.task_trigger()

            # Wait for scheduling to process if there are instructions to send to DMS
            time.sleep(2)

            # Assign tasks
            assign_list = []
            with self.assign_lock:
                while not self.assign_cur_queue.empty():
                    try:
                        one_assign = self.assign_cur_queue.get_nowait()
                        # Filter out assigns in one_assign that do not belong to self.new_task_names
                        all_new_task_names = set().union(*self.new_task_names.values())
                        if one_assign["expr_no"] in all_new_task_names or one_assign["scheduleType"] in [
                            "scheduling_table"
                        ]:
                            assign_list.append(one_assign)
                    except queue.Empty:
                        self.logger.info("Now assign_queue is empty")
                        break

            cur_msg = {
                "code": 200,
                "message": "ok",
                "data": assign_list,
            }

            return jsonify(cur_msg), 200

    def update_coroutines(self, added_tasks, removed_tasks):
        for group, _ in chain(added_tasks.items(), self.new_task_names.items()):
            async_robot_list = self.robot_list["GX305"]

            # Establish new coroutines
            if group not in self.task_group_to_coroutine or self.task_group_to_coroutine[group].done():
                self.task_group_to_coroutine[group] = self.async_loop.create_task(
                    self.task_tracker(group, async_robot_list)
                )

        # If all tasks in the coroutine group are deleted, cancel the entire coroutine
        for group, _ in removed_tasks.items():
            if group in self.task_group_to_coroutine and not self.new_task_names.get(group, {}):
                self.task_group_to_coroutine.pop(group).cancel()

    def tracker_loop(self):
        self.logger.info("Thread 2 started: Managing coroutine thread")
        asyncio.set_event_loop(self.async_loop)

        async def check_exit_event():
            while not self.exit_event.is_set():
                await asyncio.sleep(1)

            for co in self.task_group_to_coroutine.values():
                co.cancel()

            self.async_loop.stop()

        self.async_loop.create_task(check_exit_event())
        self.async_loop.run_forever()

        self.logger.info("Thread 2 exited...")

    async def task_tracker(self, group, async_robot_list):
        self.logger.info_green_bright(f"{group} Coroutine started...")

        # Current pointer matched tasks
        async_ws_ptr_matched_tasks = {}

        # If entered this coroutine but the task sequence has not been updated, it indicates a scheduling restart
        if not self.task_group_flag_updated.get(group, False):
            self.logger.info(f"{group} Scheduling process restarted, no need to reschedule...")
            expr_no_list = list(self.new_task_names[group].keys())
            with self.msg_lock:
                async_makespan = self.db.find_makespan(group)
                async_ws_ptr = self.db.find_cur_ptr(group)
            self.logger.info(
                f"{group} Reading scheduling table, pointer: {async_ws_ptr}, makespan: {async_makespan}"
            )
            if not async_ws_ptr:
                async_ws_ptr = 0
        else:
            expr_no_list = []
            async_ws_ptr = 0
            async_makespan = 0

        # Record the previous pointer position and real time
        async_ws_ptr_old = async_ws_ptr
        async_ws_ptr2realtime = time.time()

        while True:
            # Wait for Flask to receive a message to trigger an update
            async with self.trigger_condition:
                await self.trigger_condition.wait()
            self.logger.info_cyan(f"{group} Coroutine received trigger signal, executing update...")

            # Number of consecutive reschedules without task updates, to prevent getting stuck in rescheduling loop
            rescheule_times = 0
            rescheule_threshold = 1

            while self.task_group_flag_updated.get(group, False) or self.task_group_over_expect.get(
                group, {}
            ).get("update", False):

                if not self.task_group_flag_updated.get(group) and self.task_group_over_expect.get(
                    group, {}
                ).get("update"):
                    if rescheule_times >= rescheule_threshold:
                        self.logger.info_yellow(
                            f"Number of consecutive reschedules without task updates exceeded threshold ({rescheule_times}), pausing rescheduling at this time"
                        )
                        break
                    rescheule_times += 1

                if self.task_group_flag_updated.get(group):
                    self.logger.info_yellow(f"{group} Task sequence updated, starting rescheduling...")
                if self.task_group_over_expect.get(group, {}).get("update"):
                    self.logger.info_yellow(
                        f"{group} Task step execution time did not meet expectations (early completion: {self.task_group_over_expect[group].get('step_earlier_completed', False)}, [{self.task_group_over_expect[group].get('the_earlier_completed_step', [])}]; late completion: {self.task_group_over_expect[group].get('step_later_completed', False)}, [{self.task_group_over_expect[group].get('the_later_completed_step', [])}]), starting rescheduling..."
                    )

                with self.msg_lock:
                    # Except for initialization, update expr_no_list only during rescheduling
                    expr_no_list = list(self.new_task_names.get(group, {}).keys())

                    self.logger.info(f"{group} Task sequence rescheduling started")
                    self.logger.debug(f"Current tasks: {expr_no_list}")

                    async_makespan = self.scheduler.do_schedule(
                        group, async_ws_ptr, expr_no_list, time_limit=6
                    )
                    self.logger.info(f"{group} Task sequence rescheduling ended")
                    if async_makespan is not None:
                        self.logger.info(f"{group} New schedule generated, makespan: {async_makespan}")

                        self.all_tasks.update_tasks()
                        self.task_group_flag_updated[group] = False
                        self.task_group_over_expect[group]["update"] = False
                        # Global pointer starts scanning from 0
                        async_ws_ptr = 0
                    else:
                        self.logger.info_red_bright(f"{group} MTS-SC scheduling failed...")
                        await asyncio.sleep(3)

                await asyncio.sleep(0.5)

            try:
                # 0. Find the next batch of tasks to process
                with self.msg_lock:
                    self.logger.info(f"{group} Starting to find the next batch of tasks...")
                    async_ws_ptr, async_ws_ptr_matched_tasks = self.all_tasks.find_next_steps(
                        group, async_ws_ptr, async_makespan
                    )
                    self.db.update_ptr(group, async_ws_ptr, async_makespan)
                    self.logger.info_green_bright(
                        f"{group} Next batch of tasks found, pointer [{async_ws_ptr}], Makespan [{async_makespan}]\n"
                    )

                    # Get the previous pointer position and corresponding real time for the current pointer
                    async_ws_ptr_old, async_ws_ptr2realtime = self.db.find_ws_ptr_old_and_realtime(
                        async_ws_ptr
                    )
                    self.logger.info(
                        f"{group} Previous pointer position: {async_ws_ptr_old}, Corresponding real timestamp: {async_ws_ptr2realtime}, Current timestamp: {datetime.now()}"
                    )

                    # Update plot
                    self.scheduler.plot_schedule(
                        async_ws_ptr, expr_no_list, img_name=f".{database}/{group}.svg"
                    )

                await asyncio.sleep(0.1)

                if async_makespan is not None and async_ws_ptr > async_makespan:
                    self.logger.info(
                        f"{group} Global pointer has traversed all tasks, all tasks are completed..."
                    )
                    break

                self.logger.info(
                    f"{group} Completing current pointer matched tasks one by one, process:\n1. Ensure all tasks immediately to the left of the current pointer are completed\n2. Workstations that need to start complete corresponding operations...\n"
                )
                # Complete tasks one by one

                # 1. Ensure all tasks immediately to the left of the current pointer are completed
                await asyncio.sleep(0.1)
                left_done = await self.wait_left_of_ptr_tasks_done(
                    group,
                    async_ws_ptr_matched_tasks,
                )
                if left_done:
                    self.logger.info_green(
                        f"{group} All workstations immediately to the left of the current task pointer have completed their tasks\n"
                    )
                else:
                    self.logger.info(
                        f"{group} Not all workstations immediately to the left of the current task pointer have completed their tasks, waiting for the next update...\n"
                    )
                    continue

                # 2. Workstations that need to start complete corresponding operations
                await asyncio.sleep(0.1)
                await self.send_right_of_ptr_tasks_start(
                    group,
                    async_ws_ptr,
                    async_ws_ptr_old,
                    async_ws_ptr2realtime,
                    async_robot_list,
                    async_ws_ptr_matched_tasks,
                )

            except asyncio.CancelledError:
                self.logger.info(f"{group} Coroutine cancelled...")
                break
        self.logger.info_yellow_bright(f"{group} Coroutine ended...")

    # Wait for all workstations immediately to the left of the current task pointer to complete their tasks
    async def wait_left_of_ptr_tasks_done(
        self, group, async_ws_ptr_matched_tasks: dict[str, dict[str, list[Step]]]
    ):
        left_ws_codes = "\n".join(async_ws_ptr_matched_tasks["left"])
        self.logger.info(
            f"{group} Waiting for all workstations immediately to the left of the current task pointer to complete their tasks: [{left_ws_codes}]"
        )

        done = True
        for ws_code, steps in async_ws_ptr_matched_tasks["left"].items():
            done &= all(step.get_attr("status").get() in ["completed"] for step in steps)

        return done

    # Workstations that need to start complete corresponding operations
    async def send_right_of_ptr_tasks_start(
        self,
        group,
        async_ws_ptr,
        async_ws_ptr_old,
        async_ws_ptr2realtime,
        async_robot_list,
        async_ws_ptr_matched_tasks,
    ):
        self.logger.info(f"{group} Workstations that need to start complete corresponding operations...")
        for ws_code, steps in dict(async_ws_ptr_matched_tasks["do_start"]).items():
            await asyncio.sleep(0.05)

            self.logger.info(f"{group} Sending start command to workstation {ws_code}...")

            with self.msg_lock:
                self.schedule_id += 1
                self.logger.info(
                    f"{group} Sending next task to dms, action is {Fore.GREEN+Style.BRIGHT+'start'+Style.RESET_ALL}"
                )

                for step in steps:
                    with self.assign_lock:

                        # Select robot
                        if "labx_303" in self.db.fetch_ws_sections(step.get_attr("ws_code_fjspb").get()):
                            exec_robot = async_robot_list[0]
                        else:
                            exec_robot = async_robot_list[1]

                        allow_send = True
                        # Determine how many minutes this step should be from the previous ptr and how many minutes the real time difference is
                        # if async_ws_ptr_old is not None and async_ws_ptr2realtime is not None:
                        #     realtime_delta_min = (
                        #         datetime.now() - datetime.strptime(async_ws_ptr2realtime, "%Y-%m-%d %H:%M:%S")
                        #     ).total_seconds() / 60.0
                        #     ptr_delta_min = async_ws_ptr - async_ws_ptr_old
                        #     self.logger.info(
                        #         f"ptr_delta_min: {ptr_delta_min}, realtime_delta_min: {realtime_delta_min}"
                        #     )

                        #     # If the real time difference is less than the pointer time difference, do not send start, wait for the next scheduling
                        #     if realtime_delta_min < ptr_delta_min * 1.0:
                        #         allow_send = False

                        if allow_send:
                            one_assignment = step.do_start(self.schedule_id, exec_robot)
                            self.assign_cur_queue.put(one_assignment)
                        else:
                            self.logger.info_yellow(
                                f"The real time difference for the current step is less than the pointer time difference, workstation {step.get_attr('ws_code_fjspb').get()} will not send the start command for now, waiting for the next scheduling..."
                            )
                    self.logger.info(pformat(one_assignment))
        self.logger.info(f"{group} All workstations that need to start have been started...\n")

    # Parse Ctrl-C signal
    def signal_handler(self, sig, frame):
        self.exit_event.set()

    def run(self):
        self.thread_async_loop = threading.Thread(target=self.tracker_loop)
        self.thread_async_loop.start()

        time.sleep(0.5)

        self.thread_connect_dms = threading.Thread(target=self.run_flask, daemon=True)
        self.thread_connect_dms.start()

        signal.signal(signal.SIGINT, self.signal_handler)
        while not self.exit_event.is_set():
            time.sleep(0.5)

        self.logger.info("Main program ended, closing database...")


if __name__ == "__main__":
    TS = TaskScheduling()
    TS.run()
