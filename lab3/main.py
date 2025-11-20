import random
from enum import Enum

PHYSICAL_PAGES_COUNT = 50
VIRTUAL_PAGES_PER_PROCESS = 100
WORKING_SET_SIZE = 10
LOCALITY_PROBABILITY = 0.9
READ_WRITE_RATIO = 0.7
TIME_QUANTUM = 20
WS_CHANGE_INTERVAL = 50
SIMULATION_STEPS = 5000
PROCESS_LIFETIME_RANGE = (1000, 2500)


class AlgoType(Enum):
    RANDOM = 1
    CLOCK = 2


class PTE:
    def __init__(self):
        self.present = False
        self.referenced = False
        self.modified = False
        self.frame_number = -1


class PhysicalPage:
    def __init__(self, id):
        self.id = id
        self.owner_process = None
        self.virtual_page_id = -1

    def is_free(self):
        return self.owner_process is None


class Process:
    def __init__(self, pid, pages_count, ws_size):
        self.pid = pid
        self.page_table = [PTE() for _ in range(pages_count)]
        self.num_pages = pages_count
        self.ws_size = ws_size
        self.working_set = []
        self._init_working_set()
        self.access_count = 0
        self.lifetime = random.randint(*PROCESS_LIFETIME_RANGE)

    def _init_working_set(self):
        self.working_set = random.sample(range(self.num_pages), self.ws_size)

    def update_working_set(self):
        if self.working_set:
            to_remove = random.choice(self.working_set)
            self.working_set.remove(to_remove)

            new_page = random.randint(0, self.num_pages - 1)
            while new_page in self.working_set:
                new_page = random.randint(0, self.num_pages - 1)
            self.working_set.append(new_page)

    def generate_access(self):
        self.access_count += 1
        if random.random() < LOCALITY_PROBABILITY:
            vpn = random.choice(self.working_set)
        else:
            vpn = random.randint(0, self.num_pages - 1)

        is_write = random.random() > READ_WRITE_RATIO
        return vpn, is_write


class MMU:
    def __init__(self, kernel):
        self.kernel = kernel

    def access_memory(self, process, vpn, is_write):
        pte = process.page_table[vpn]

        if not pte.present:
            return False

        pte.referenced = True
        if is_write:
            pte.modified = True
        return True


class Kernel:
    def __init__(self, total_frames, algo_type):
        self.frames = [PhysicalPage(i) for i in range(total_frames)]
        self.algo_type = algo_type
        self.page_faults = 0
        self.disk_writes = 0
        self.clock_hand = 0
        self.pid_counter = 0

    def create_process(self, ws_size):
        self.pid_counter += 1
        return Process(self.pid_counter, VIRTUAL_PAGES_PER_PROCESS, ws_size)

    def terminate_process(self, process):
        for pte in process.page_table:
            if pte.present:
                frame_id = pte.frame_number
                self.frames[frame_id].owner_process = None
                self.frames[frame_id].virtual_page_id = -1

                pte.present = False
                pte.frame_number = -1

    def handle_page_fault(self, process, vpn):
        self.page_faults += 1
        free_frame = next((f for f in self.frames if f.is_free()), None)

        if free_frame:
            self._map_page(free_frame, process, vpn)
        else:
            victim_frame = self._select_victim()
            self._evict_page(victim_frame)
            self._map_page(victim_frame, process, vpn)

    def _map_page(self, frame, process, vpn):
        frame.owner_process = process
        frame.virtual_page_id = vpn
        pte = process.page_table[vpn]
        pte.present = True
        pte.frame_number = frame.id
        pte.referenced = True
        pte.modified = False

    def _evict_page(self, frame):
        old_proc = frame.owner_process
        if old_proc:
            old_vpn = frame.virtual_page_id
            old_pte = old_proc.page_table[old_vpn]

            if old_pte.modified:
                self.disk_writes += 1

            old_pte.present = False
            old_pte.frame_number = -1
            old_pte.referenced = False
            old_pte.modified = False

        frame.owner_process = None
        frame.virtual_page_id = -1

    def _select_victim(self):
        if self.algo_type == AlgoType.RANDOM:
            return random.choice(self.frames)

        elif self.algo_type == AlgoType.CLOCK:
            while True:
                frame = self.frames[self.clock_hand]

                if frame.is_free():
                    victim = frame
                    self.clock_hand = (self.clock_hand + 1) % len(self.frames)
                    return victim

                proc = frame.owner_process
                pte = proc.page_table[frame.virtual_page_id]

                if not pte.referenced:
                    victim = frame
                    self.clock_hand = (self.clock_hand + 1) % len(self.frames)
                    return victim
                else:
                    pte.referenced = False
                    self.clock_hand = (self.clock_hand + 1) % len(self.frames)


def run_simulation(algo_type, ws_size_override=None, silent=False):
    current_ws = ws_size_override if ws_size_override else WORKING_SET_SIZE

    kernel = Kernel(PHYSICAL_PAGES_COUNT, algo_type)
    mmu = MMU(kernel)

    processes = []
    for _ in range(3):
        processes.append(kernel.create_process(current_ws))

    if not silent:
        print(f"\n--- Simulation Start: {algo_type.name} | WS Size: {current_ws} ---")
        print(f"RAM: {PHYSICAL_PAGES_COUNT} frames. Active Processes: {len(processes)}")

    total_accesses = 0

    for step in range(SIMULATION_STEPS):
        process_idx = (step // TIME_QUANTUM) % len(processes)
        current_process = processes[process_idx]

        if current_process.access_count >= current_process.lifetime:
            kernel.terminate_process(current_process)
            new_proc = kernel.create_process(current_ws)
            processes[process_idx] = new_proc
            current_process = new_proc

        if step % WS_CHANGE_INTERVAL == 0:
            current_process.update_working_set()

        vpn, is_write = current_process.generate_access()
        total_accesses += 1

        success = mmu.access_memory(current_process, vpn, is_write)

        if not success:
            kernel.handle_page_fault(current_process, vpn)
            mmu.access_memory(current_process, vpn, is_write)

    fault_rate = (kernel.page_faults / total_accesses) * 100

    if not silent:
        print("-" * 40)
        print(f"Total Accesses: {total_accesses}")
        print(f"Page Faults: {kernel.page_faults}")
        print(f"Disk Writes (Swap out): {kernel.disk_writes}")
        print(f"Fault Rate: {fault_rate:.2f}%")
        print("-" * 40)

    return {
        "algo": algo_type.name,
        "ws_size": current_ws,
        "total_accesses": total_accesses,
        "faults": kernel.page_faults,
        "disk_writes": kernel.disk_writes,
        "fault_rate": fault_rate
    }


if __name__ == "__main__":
    print("=" * 60)
    print("PAGE REPLACEMENT ALGORITHMS")
    print("=" * 60)

    stats_random = run_simulation(AlgoType.RANDOM)

    stats_clock = run_simulation(AlgoType.CLOCK)

    stats_clock_stress = run_simulation(AlgoType.CLOCK, ws_size_override=20, silent=False)

    print("\n\n" + "=" * 60)
    print("FINAL REPORT AND STATISTICS")
    print("=" * 60)

    print(f"\n1. ALGORITHM COMPARISON (WS={WORKING_SET_SIZE}, RAM={PHYSICAL_PAGES_COUNT})")
    print(f"{'Algorithm':<10} | {'Faults':<10} | {'Rate (%)':<10} | {'Swap Writes':<10}")
    print("-" * 50)
    print(
        f"{stats_random['algo']:<10} | {stats_random['faults']:<10} | {stats_random['fault_rate']:<10.2f} | {stats_random['disk_writes']:<10}")
    print(
        f"{stats_clock['algo']:<10} | {stats_clock['faults']:<10} | {stats_clock['fault_rate']:<10.2f} | {stats_clock['disk_writes']:<10}")

    diff = stats_random['faults'] - stats_clock['faults']
    percent_imp = (diff / stats_random['faults']) * 100
    print("-" * 50)
    print(f"Difference (Random - Clock): {diff} faults")
    print(f"Improvement: {percent_imp:.2f}%")

    print(f"\n2. WORKING SET SIZE IMPACT (Clock Algorithm)")
    print(f"Small WS ({WORKING_SET_SIZE}): {stats_clock['fault_rate']:.2f}% fault rate")
    print(f"Large WS (20): {stats_clock_stress['fault_rate']:.2f}% fault rate")

    print("=" * 60)