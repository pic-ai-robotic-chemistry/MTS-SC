import collections
from collections import defaultdict
from docplex.cp.model import *


def mtssc_cp(jobs_data, time_limit=120):
    machines_list = list(
        {m_id for job in jobs_data["detail"].values() for machines, _, _ in job for m_id in machines}
    )
    batch_capacities = {
        m_idx: capacity for m_idx, capacity in enumerate(jobs_data["info"]["machine_capacities"])
    }

    if jobs_data["info"].get("machines_available_time") is None:
        machines_available_time = {m_id: 0 for m_id in batch_capacities}
    else:
        machines_available_time = {
            m_id: time for m_id, time in enumerate(jobs_data["info"]["machines_available_time"])
        }

    # MTSSC data
    # Parameters

    # Create model
    mdl = CpoModel(name="MultiTaskScheduling")
    # ['Quiet', 'Terse', 'Normal', 'Verbose']
    if time_limit is not None:
        mdl.set_parameters(CpoParameters(LogVerbosity="Quiet", WarningLevel=1, TimeLimit=time_limit))
    else:
        mdl.set_parameters(CpoParameters(LogVerbosity="Quiet", WarningLevel=1))

    # Decision variables: interval for each task and O2M intervals
    # Interval for each task
    all_tasks = {}

    # O2M intervals
    task_to_machine = collections.defaultdict(dict)

    # Tasks on each machine, currently not used, but needed in the Synchronizing step
    machine_to_intervals = collections.defaultdict(list)
    for job_id, job in jobs_data["detail"].items():
        for task_id, (machines, durations, _) in enumerate(job):
            all_tasks[job_id, task_id] = interval_var(
                start=[0, INTERVAL_MAX],
                end=[0, INTERVAL_MAX],
            )
            for m_id, duration in zip(machines, durations):
                # Batching logic: only tasks with the same duration can be processed in the same batch
                task_to_machine[job_id, task_id][m_id] = interval_var(
                    size=[duration, duration],
                    optional=True,
                    name="B{}-T{}-M{}-D{}".format(job_id, task_id, m_id, duration),
                )
                machine_to_intervals[m_id].append(task_to_machine[job_id, task_id][m_id])

    # Add 5 types of constraints

    # Allocation ensures each task can be assigned to exactly one machine
    for job_id, job in jobs_data["detail"].items():
        for task_id, (machines, duration, _) in enumerate(job):
            mdl.add(
                alternative(
                    all_tasks[job_id, task_id],
                    [task_to_machine[job_id, task_id][m_id] for m_id in machines],
                )
            )

    # Sequencing ensures the priority constraints of tasks within each job
    for job_id, job in jobs_data["detail"].items():
        for task_id in range(len(job) - 1):
            mdl.add(end_before_start(all_tasks[job_id, task_id], all_tasks[job_id, task_id + 1]))

    # Align intervals in the same batch for O2M intervals
    state = {m_id: state_function(name="machine_" + str(m_id)) for m_id in machines_list}
    for index, m_id in enumerate(machines_list):
        for itv in machine_to_intervals[m_id]:
            mdl.add(always_equal(state[m_id], itv, index, isStartAligned=True, isEndAligned=True))

    # Batching batch size must not exceed machine capacity
    batch_usage = {m_id: step_at(0, 0) for m_id in machines_list}
    for job_id, job in jobs_data["detail"].items():
        for task_id, (machines, duration, _) in enumerate(job):
            for m_id in machines:
                batch_usage[m_id] += pulse(task_to_machine[job_id, task_id][m_id], 1)
    for m_id in machines_list:
        mdl.add(batch_usage[m_id] <= batch_capacities[m_id])

    # Availability: tasks must be scheduled after machine available time
    for m_id in machines_list:
        for itv in machine_to_intervals[m_id]:
            mdl.add(start_of(itv, INTERVAL_MAX) >= machines_available_time[m_id])

    # -----------------------Constraints for heterogeneous parameters----------------------
    # Group tasks by parameters for each machine
    workstation_param_dict = defaultdict(lambda: defaultdict(list))
    for job_id, job in jobs_data["detail"].items():
        for task_id, (machines, _, param_id) in enumerate(job):
            for m_id in machines:
                # If assigned to a machine, tasks with different parameters cannot overlap
                workstation_param_dict[m_id][param_id].append(task_to_machine[job_id, task_id][m_id])

    # On the same machine, tasks with different parameter combinations cannot be processed simultaneously
    for m_id in workstation_param_dict.keys():
        param_ids = list(workstation_param_dict[m_id].keys())
        for i in range(len(param_ids)):
            for j in range(i + 1, len(param_ids)):
                comb1 = param_ids[i]
                comb2 = param_ids[j]
                itvs_comb1 = workstation_param_dict[m_id][comb1]
                itvs_comb2 = workstation_param_dict[m_id][comb2]
                for itv_comb1 in itvs_comb1:
                    for itv_comb2 in itvs_comb2:
                        mdl.add(overlap_length(itv_comb1, itv_comb2) == 0)
    # ------------------------------------------------------------------------

    # Time synchronization
    # --------------------------lock segments need to be connected together-----------------
    for job_id, job in jobs_data["detail"].items():
        for task_id, (machines, _, _) in enumerate(job):
            if (
                task_id + 1 < len(job)
                and jobs_data["info"].get("job_lock") is not None
                and jobs_data["info"]["job_lock"][job_id][task_id] == True
                and jobs_data["info"]["job_lock"][job_id][task_id + 1] == True
            ):
                mdl.add(end_at_start(all_tasks[job_id, task_id], all_tasks[job_id, task_id + 1]))

    # If cur_ptr is within a lock segment, the first step needs to be tightly connected to job_avail_time
    for job_id, job in jobs_data["detail"].items():
        if jobs_data["info"].get("job_rightnow") is not None:
            if jobs_data["info"]["job_rightnow"][job_id] == True:
                mdl.add(start_of(all_tasks[job_id, 0]) == jobs_data["info"]["job_avail_time"][job_id])
            else:
                mdl.add(start_of(all_tasks[job_id, 0]) >= jobs_data["info"]["job_avail_time"][job_id])
    # ------------------------------------------------------------

    # Measuring, define and minimize the objective function (makespan)
    makespan_var = max(
        [end_of(all_tasks[job_id, len(job) - 1]) for job_id, job in jobs_data["detail"].items()]
    )
    mdl.minimize(makespan_var)

    # Solve the model
    msol = mdl.solve()

    if msol:
        ws_table = defaultdict(list)
        makespan = msol.get_objective_value()

        # Process data into task sequences for each machine
        for job_id, job in jobs_data["detail"].items():
            for task_id, (machines, _, task_param) in enumerate(job):
                for m_id in machines:
                    itv = msol.get_var_solution(task_to_machine[job_id, task_id][m_id])
                    if itv.is_present():
                        ws_code = itv.get_name().split("-")[2][1:]
                        ws_table[ws_code].append(
                            {
                                "name": itv.get_name(),
                                "ws_code_fjspb": ws_code,
                                "start_time": itv.get_start(),
                                "end_time": itv.get_end(),
                                "duration": itv.get_length(),
                                "expr_no": itv.get_name().split("-")[0][1:],
                                "fjspb_index": int(itv.get_name().split("-")[1][1:]),
                                "param": task_param,
                            }
                        )

        for ws_name in ws_table:
            ws_table[ws_name].sort(key=lambda x: x["start_time"])

        return makespan, ws_table, batch_capacities, machines_list
    else:
        print("MTS-SC: no solution found.")
        return None, None, None, None
