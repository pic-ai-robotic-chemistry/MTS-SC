import collections
from typing import DefaultDict, Tuple, Dict, List
from pydantic import BaseModel, ConfigDict
from ortools.sat.python import cp_model


class Task(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    start: cp_model.IntVar
    end: cp_model.IntVar
    interval: cp_model.IntervalVar


class OptionalTask(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    start: cp_model.IntVar
    end: cp_model.IntVar
    interval: cp_model.IntervalVar
    presence: cp_model.IntVar


def mtssc_or(jobs_data, time_limit=120):
    machines_list = list(
        {m_id for job in jobs_data["detail"].values() for machines, *_ in job for m_id in machines}
    )
    batch_capacities = {
        m_id: capacity for m_id, capacity in enumerate(jobs_data["info"]["machine_capacities"])
    }
    machines_available_time = {
        m_id: time for m_id, time in enumerate(jobs_data["info"]["machines_available_time"])
    }

    horizon = int(1e9)

    model = cp_model.CpModel()
    optional_task_type = collections.namedtuple("optional_task_type", "start end interval presence")

    all_tasks: DefaultDict[Tuple[int, int], Task] = collections.defaultdict(Task)
    tasks_to_machine: DefaultDict[Tuple[int, int], Dict[int, OptionalTask]] = collections.defaultdict(dict)

    for job_id, job in jobs_data["detail"].items():
        for task_id, (machines, durations, _) in enumerate(job):
            # Create interval variables for the main task
            start_var = model.new_int_var(0, horizon, f"start_J{job_id}_T{task_id}")
            end_var = model.new_int_var(0, horizon, f"end_J{job_id}_T{task_id}")
            duration_var = model.new_int_var(0, horizon, f"duration_J{job_id}_T{task_id}")
            interval_var = model.new_interval_var(
                start_var,
                duration_var,
                end_var,
                f"I_J{job_id}_T{task_id}",
            )
            all_tasks[job_id, task_id] = Task(start=start_var, end=end_var, interval=interval_var)

            # Create interval variables and presence variables for each optional task
            for m_id, duration in zip(machines, durations):
                presence = model.NewBoolVar(f"presence_J{job_id}_T{task_id}_M{m_id}")
                start_var: cp_model.IntVar = model.NewIntVar(
                    0, horizon, f"start_J{job_id}_T{task_id}_M{m_id}"
                )
                end_var = model.NewIntVar(0, horizon, f"end_J{job_id}_T{task_id}_M{m_id}")
                interval_var: cp_model.IntervalVar = model.new_optional_interval_var(
                    start_var,
                    duration,
                    end_var,
                    presence,
                    f"B{job_id}-T{task_id}-M{m_id}-D{duration}",
                )
                tasks_to_machine[job_id, task_id][m_id] = OptionalTask(
                    start=start_var, end=end_var, interval=interval_var, presence=presence
                )

    # --- 2. Add constraints ---

    # Allocation : Each task must be assigned to exactly one machine
    for task_key, m_optional_tasks in tasks_to_machine.items():
        model.add(sum([ot.presence for ot in m_optional_tasks.values()]) == 1)
        for m_id, optional_task in m_optional_tasks.items():
            model.add(all_tasks[task_key].start == optional_task.start).OnlyEnforceIf(optional_task.presence)
            model.add(all_tasks[task_key].end == optional_task.end).OnlyEnforceIf(optional_task.presence)

    # Sequencing: Ensure priority constraints of tasks within each jo
    for job_id, job in jobs_data["detail"].items():
        for task_id in range(len(job) - 1):
            model.add(all_tasks[job_id, task_id].end <= all_tasks[job_id, task_id + 1].start)

    # Batch processing
    # Calculate the total number of tasks on each machine to set an upper limit for MAX_BATCHES
    tasks_per_machine_count = collections.defaultdict(int)
    for job_id, job in jobs_data["detail"].items():
        for task_id, (machines, _, _) in enumerate(job):
            for m_id in machines:
                tasks_per_machine_count[m_id] += 1

    # Create Interval variables for each possible batch on each machine
    machine_batches: DefaultDict[int, List[OptionalTask]] = collections.defaultdict(list)
    for m_id in machines_list:
        for i in range(tasks_per_machine_count[m_id]):
            batch_itv_start = model.NewIntVar(0, horizon, f"batch_start_M{m_id}_B{i}")
            batch_itv_duration = model.NewIntVar(0, horizon, f"batch_duration_M{m_id}_B{i}")
            batch_itv_end = model.NewIntVar(0, horizon, f"batch_end_M{m_id}_B{i}")
            batch_itv_presence = model.NewBoolVar(f"batch_presence_M{m_id}_B{i}")
            batch_itv = model.NewOptionalIntervalVar(
                batch_itv_start,
                batch_itv_duration,
                batch_itv_end,
                batch_itv_presence,
                f"batch_I_M{m_id}_B{i}",
            )

            machine_batches[m_id].append(
                OptionalTask(
                    start=batch_itv_start, end=batch_itv_end, interval=batch_itv, presence=batch_itv_presence
                )
            )

    # Store the batch assignment of each task
    task_to_batch = collections.defaultdict(dict)

    # Main constraint loop: iterate over each task's each optional machine
    for (job_id, task_id), m_optional_tasks in tasks_to_machine.items():
        for m_id, optional_task in m_optional_tasks.items():
            presence = optional_task.presence

            # Introduce a list of boolean variables indicating whether the task belongs to a certain batch on that machine
            is_in_batch = [
                model.NewBoolVar(f"is_in_batch_J{job_id}_T{task_id}_M{m_id}_B{i}")
                for i in range(tasks_per_machine_count[m_id])
            ]
            task_to_batch[job_id, task_id][m_id] = is_in_batch

            # If the task is assigned to this machine, it must belong to exactly one batch
            model.Add(sum(is_in_batch) == 1).OnlyEnforceIf(presence)
            # If the task is not assigned to this machine, it does not belong to any batch
            model.Add(sum(is_in_batch) == 0).OnlyEnforceIf(presence.Not())

            # For each batch on machine m_id
            for i in range(tasks_per_machine_count[m_id]):
                batch_itv = machine_batches[m_id][i].interval
                batch_itv_presence = machine_batches[m_id][i].presence

                # The duration of the task and the batch must be the same
                model.Add(optional_task.interval.size_expr() == batch_itv.size_expr()).OnlyEnforceIf(
                    is_in_batch[i]
                )

                # The start time of the task and the batch must be the same (synchronization)
                model.Add(optional_task.start == batch_itv.start_expr()).OnlyEnforceIf(is_in_batch[i])

                # The batch must exist if it has member tasks
                model.Add(batch_itv_presence == True).OnlyEnforceIf(is_in_batch[i])

    # Capacity constraints within each batch on each machine
    for m_id in machines_list:
        for i in range(tasks_per_machine_count[m_id]):
            batch_itv = machine_batches[m_id][i]
            batch_itv_presence = machine_batches[m_id][i].presence
            # Calculate the number of tasks belonging to this batch
            batch_members_count = sum(
                task_to_batch[task_key][m_id][i]
                for task_key in task_to_batch
                if m_id in task_to_batch[task_key]
            )
            # The number of tasks in a batch does not exceed the machine capacity
            model.Add(batch_members_count <= batch_capacities[m_id]).OnlyEnforceIf(batch_itv_presence)

    # Different batches must not overlap
    for m_id in machines_list:
        model.AddNoOverlap(ot.interval for ot in machine_batches[m_id])

    # Available: Tasks must be scheduled after the available time of each machine
    for task_key, m_optional_tasks in tasks_to_machine.items():
        for m_id, optional_task in m_optional_tasks.items():
            model.Add(optional_task.start >= machines_available_time.get(m_id, 0))

    # Parameter constraint: Tasks with different parameter combinations on the same machine cannot be processed simultaneously
    workstation_param_dict = collections.defaultdict(lambda: collections.defaultdict(list))
    for job_id, job in jobs_data["detail"].items():
        for task_id, (machines, _, param_id) in enumerate(job):
            for m_id in machines:
                workstation_param_dict[m_id][param_id].append(
                    tasks_to_machine[job_id, task_id][m_id].interval
                )

    for m_id in workstation_param_dict.keys():
        param_ids = list(workstation_param_dict[m_id].keys())
        for i in range(len(param_ids)):
            for j in range(i + 1, len(param_ids)):
                itvs_comb1 = workstation_param_dict[m_id][param_ids[i]]
                itvs_comb2 = workstation_param_dict[m_id][param_ids[j]]
                for itv_comb1 in itvs_comb1:
                    for itv_comb2 in itvs_comb2:
                        model.add_no_overlap([itv_comb1, itv_comb2])

    # Time synchronization
    # Job Lock: Locked segments need to be connected together
    for job_id, job in jobs_data["detail"].items():
        for task_id, *_ in enumerate(job):
            if (
                task_id + 1 < len(job)
                and jobs_data["info"]["job_lock"][job_id][task_id] == True
                and jobs_data["info"]["job_lock"][job_id][task_id + 1] == True
            ):
                model.add(all_tasks[job_id, task_id].end == all_tasks[job_id, task_id + 1].start)

    for job_id, job in jobs_data["detail"].items():
        if jobs_data["info"]["job_rightnow"][job_id]:
            model.add(all_tasks[job_id, 0].start == jobs_data["info"]["job_avail_time"][job_id])
        else:
            model.add(all_tasks[job_id, 0].start >= jobs_data["info"]["job_avail_time"][job_id])

    # --- 3. Define objective function ---
    makespan_var = model.NewIntVar(0, horizon, "makespan")
    last_tasks_ends = [all_tasks[job_id, len(job) - 1].end for job_id, job in jobs_data["detail"].items()]
    model.AddMaxEquality(makespan_var, last_tasks_ends)

    model.Minimize(makespan_var)

    # --- 4. Solve ---
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    result = solver.Solve(model)

    if result in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        makespan = solver.ObjectiveValue()
        ws_table = collections.defaultdict(list)

        for job_id, job in jobs_data["detail"].items():
            for task_id, (machines, _, task_param) in enumerate(job):
                task_key = (job_id, task_id)
                for m_id in machines:
                    optional_task = tasks_to_machine[task_key][m_id]
                    if solver.BooleanValue(optional_task.presence):
                        itv = optional_task.interval
                        ws_table[m_id].append(
                            {
                                "name": itv.name,
                                "ws_code_fjspb": str(m_id),
                                "start_time": solver.Value(itv.start_expr()),
                                "end_time": solver.Value(itv.end_expr()),
                                "duration": solver.Value(itv.size_expr()),
                                "expr_no": itv.name.split("-")[0][1:],
                                "fjspb_index": int(itv.name.split("-")[1][1:]),
                                "param": task_param,
                            }
                        )

        for ws_name in ws_table:
            ws_table[ws_name].sort(key=lambda x: x["start_time"])

        return makespan, ws_table, batch_capacities, machines_list
    else:
        print("MTS-SC: No solution found or infeasible.")
        return None, None, None, None
