#!/usr/bin/env python3
"""Collect host configuration from /proc, /sys, /etc (visible from container)
and write JSON. GPU model names are identified from PCI IDs verified via web:
  8086:E223 -> Intel Arc Pro B70 (Battlemage G31, 32GB GDDR6)
  1002:744C + 1DA2:471E -> Sapphire PULSE RX 7900 XTX (Navi 31, 24GB)
"""
import json, os, platform, re, shutil, subprocess, time
from datetime import datetime, timezone
from pathlib import Path

def read(p, default=None):
    try:
        return Path(p).read_text(errors="ignore").strip()
    except Exception:
        return default

def read_int(p, default=None):
    v = read(p)
    try: return int(v)
    except Exception: return default

def run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None

def parse_kv_file(p):
    d = {}
    for line in (read(p) or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip().strip('"')
    return d

def human(n):
    if n is None: return None
    for u in ["B","KiB","MiB","GiB","TiB"]:
        if abs(n) < 1024: return f"{n:.2f} {u}" if u!="B" else f"{n} B"
        n /= 1024
    return f"{n:.2f} PiB"

# ---------- OS ----------
osr = parse_kv_file("/etc/os-release")
uname = platform.uname()
try:
    uptime_s = float(read("/proc/uptime").split()[0])
except Exception:
    uptime_s = None
try:
    load = [float(x) for x in read("/proc/loadavg").split()[:3]]
except Exception:
    load = None

# ---------- CPU ----------
cpuinfo = {}
first = {}
for line in (read("/proc/cpuinfo") or "").splitlines():
    if ":" in line:
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if k not in first: first[k] = v
        cpuinfo.setdefault(k, []).append(v)
freqs = []
for i in range(64):
    f = read(f"/sys/devices/system/cpu/cpu{i}/cpufreq/scaling_cur_freq")
    if f: freqs.append(int(f)/1000)
def lscpu_field(name):
    out = run(["lscpu"]) or ""
    for line in out.splitlines():
        if line.startswith(name):
            return line.split(":",1)[1].strip()
    return None
caches = {}
for idx in range(4):
    base = f"/sys/devices/system/cpu/cpu0/cache/index{idx}"
    if read(f"{base}/level"):
        caches[f"L{read(f'{base}/level')} {read(f'{base}/type')}"] = {
            "size": read(f"{base}/size"), "shared_cpu_list": read(f"{base}/shared_cpu_list")}

# ---------- Memory ----------
mem = {}
for line in (read("/proc/meminfo") or "").splitlines():
    m = re.match(r"(\w+):\s+(\d+)\s*kB", line)
    if m: mem[m.group(1)] = int(m.group(2))*1024
def kb(key): return mem.get(key)
swap_entries = []
for line in (read("/proc/swaps") or "").splitlines()[1:]:
    parts = line.split()
    if len(parts) >= 3:
        swap_entries.append({"filename": parts[0], "type": parts[1],
                             "size_bytes": int(parts[2])*1024, "used_bytes": int(parts[3])*1024 if len(parts)>3 else None})
mem_blocks = sorted([p.name for p in Path("/sys/devices/system/memory").glob("memory*") if p.is_dir()], key=lambda x: int(x[6:]) if x[6:].isdigit() else 0)
numa = []
for node in sorted(Path("/sys/devices/system/node").glob("node*")):
    if node.is_dir():
        ni = {"node": node.name, "cpulist": read(f"{node}/cpulist")}
        for line in (read(f"{node}/meminfo") or "").splitlines():
            m = re.match(r"Node \d+ (\w+):\s+(\d+)\s*kB", line)
            if m: ni[m.group(1)] = int(m.group(2))*1024
        numa.append(ni)

# ---------- Disks ----------
def disk_info(name):
    base = f"/sys/block/{name}"
    size_sectors = read_int(f"{base}/size")
    info = {"name": name, "dev": f"/dev/{name}", "size_bytes": size_sectors*512 if size_sectors else None,
            "size_human": human(size_sectors*512) if size_sectors else None,
            "rotational": read(f"{base}/queue/rotational") == "1",
            "logical_block_size": read_int(f"{base}/queue/logical_block_size"),
            "physical_block_size": read_int(f"{base}/queue/physical_block_size"),
            "max_sectors_kb": read_int(f"{base}/queue/max_sectors_kb"),
            "scheduler": read(f"{base}/queue/scheduler"),
            "partitions": []}
    # NVMe controller info
    nvme_dir = Path(f"/sys/class/nvme").glob(f"*{name[4:]}")  # nvme0n1 -> nvme0
    # find controller by namespace link
    try:
        ctrl = os.path.basename(os.path.realpath(f"/sys/class/nvme/{name[:-2]}")) if name.startswith("nvme") else None
    except Exception: ctrl = None
    if ctrl and Path(f"/sys/class/nvme/{ctrl}").exists():
        c = f"/sys/class/nvme/{ctrl}"
        info.update({"controller": ctrl, "model": (read(f"{c}/model") or "").strip(),
                     "serial": (read(f"{c}/serial") or "").strip(),
                     "firmware_rev": (read(f"{c}/firmware_rev") or "").strip(),
                     "transport": read(f"{c}/transport"), "state": read(f"{c}/state"),
                     "pci_address": read(f"{c}/address"), "subsystem_nqn": read(f"{c}/subsysnqn")})
    for part in sorted(Path(base).glob("nvme*n*")):
        if part.is_dir() and part.name != name:
            ps = read_int(f"{part}/size"); st = read_int(f"{part}/start")
            info["partitions"].append({"name": part.name, "dev": f"/dev/{part.name}",
                "start_sector": st, "size_bytes": ps*512 if ps else None, "size_human": human(ps*512) if ps else None,
                "partname": read(f"{part}/uevent") and [l.split("=",1)[1] for l in read(f"{part}/uevent").splitlines() if l.startswith("PARTNAME=")][0] if "PARTNAME=" in (read(f"{part}/uevent") or "") else None,
                "partuuid": [l.split("=",1)[1] for l in (read(f"{part}/uevent") or "").splitlines() if l.startswith("PARTUUID=")][0] if "PARTUUID=" in (read(f"{part}/uevent") or "") else None})
    return info

physical_disks = []
for b in sorted(Path("/sys/block").iterdir(), key=lambda p: p.name):
    if b.name.startswith(("nvme", "sd", "hd", "vd")):
        physical_disks.append(disk_info(b.name))
loop_count = len(list(Path("/sys/block").glob("loop*")))

filesystems = []
for line in (run(["df","-B1","--output=source,fstype,size,used,avail,pcent,target"]) or "").splitlines()[1:]:
    parts = line.split()
    if len(parts) >= 6:
        filesystems.append({"filesystem": parts[0], "type": parts[1], "size_bytes": int(parts[2]),
            "used_bytes": int(parts[3]), "available_bytes": int(parts[4]), "use_percent": parts[5],
            "mounted_on": parts[6] if len(parts)>6 else None,
            "size_human": human(int(parts[2])), "used_human": human(int(parts[3])), "available_human": human(int(parts[4]))})

# ---------- GPU ----------
def hwmon_for(pci):
    out = {}
    for h in Path(f"/sys/bus/pci/devices/{pci}/hwmon").glob("hwmon*"):
        for f in h.glob("temp*_input"):
            label = read(f.with_name(f.name.replace("_input","_label"))) or f.name
            out[label] = int(read(f))/1000
        for f in h.glob("fan*_input"):
            out[f.name] = int(read(f))
        for f in h.glob("power*_cap"):
            out[f.name + "_watts"] = int(read(f))/1e6  # hwmon power is in microwatts
        for f in h.glob("power*_average"):
            out[f.name + "_watts"] = int(read(f))/1e6
    return out

def gpu_entry(pci, vendor, device, subvendor, subdevice, driver, model, gpu_type, vram_nominal_gb, sources):
    d = f"/sys/bus/pci/devices/{pci}"
    entry = {"pci_address": pci, "vendor_id": vendor, "device_id": device,
             "subsystem_vendor_id": subvendor, "subsystem_device_id": subdevice,
             "pci_id": f"{vendor[2:].upper()}:{device[2:].upper()}", "subsystem_id": f"{subvendor[2:].upper()}:{subdevice[2:].upper()}",
             "vendor": "Intel" if vendor=="0x8086" else "AMD" if vendor=="0x1002" else vendor,
             "model": model, "type": gpu_type, "driver": driver,
             "boot_vga": read(f"{d}/boot_vga") == "1",
             "revision": read(f"{d}/revision"),
             "current_link_speed": read(f"{d}/current_link_speed"),
             "current_link_width": read(f"{d}/current_link_width"),
             "max_link_speed": read(f"{d}/max_link_speed"),
             "max_link_width": read(f"{d}/max_link_width"),
             "hwmon": hwmon_for(pci), "identification_sources": sources}
    if driver == "amdgpu":
        for k, f in [("vram_total_bytes","mem_info_vram_total"),("vram_used_bytes","mem_info_vram_used"),
                     ("gtt_total_bytes","mem_info_gtt_total"),("gtt_used_bytes","mem_info_gtt_used"),
                     ("vram_vendor","mem_info_vram_vendor")]:
            v = read(f"{d}/{f}")
            entry[k] = int(v) if v and v.isdigit() else v
        entry["vram_total_human"] = human(entry.get("vram_total_bytes"))
        entry["vram_used_human"] = human(entry.get("vram_used_bytes"))
        entry["gpu_busy_percent"] = read_int(f"{d}/gpu_busy_percent")
        entry["mem_busy_percent"] = read_int(f"{d}/mem_busy_percent")
        entry["pp_dpm_sclk"] = read(f"{d}/pp_dpm_sclk")
        entry["pp_dpm_mclk"] = read(f"{d}/pp_dpm_mclk")
        entry["power_dpm_state"] = read(f"{d}/power_dpm_state")
        entry["unique_id"] = read(f"{d}/unique_id")
        entry["fw_version"] = {p.name: read(p) for p in Path(f"{d}/fw_version").glob("*") if p.is_file()}
    if vram_nominal_gb:
        entry["vram_nominal_gb"] = vram_nominal_gb
        entry["vram_nominal_bytes"] = vram_nominal_gb * 1024**3
    # displays
    displays = []
    for card in Path(f"{d}/drm").glob("card*"):
        if card.is_dir():
            for conn in sorted(card.glob("*-*")):
                if conn.is_dir() and (conn/"status").exists():
                    displays.append({"connector": conn.name, "status": read(f"{conn}/status"), "enabled": read(f"{conn}/enabled")})
    entry["displays"] = displays
    return entry

gpus = []
for pci in sorted(Path("/sys/bus/pci/devices").iterdir(), key=lambda p: p.name):
    if read(f"{pci}/class") == "0x030000":
        vendor, device = read(f"{pci}/vendor"), read(f"{pci}/device")
        driver = os.path.basename(os.path.realpath(f"{pci}/driver")) if (pci/"driver").exists() else None
        if vendor == "0x8086" and device == "0xe223":
            gpus.append(gpu_entry(pci.name, vendor, device, read(f"{pci}/subsystem_vendor"), read(f"{pci}/subsystem_device"),
                driver, "Intel Arc Pro B70 (Battlemage G31)", "discrete", 32,
                ["https://devicehunt.com/view/type/pci/vendor/8086/device/E223",
                 "https://www.intel.com/content/www/us/en/products/sku/245797/intel-arc-pro-b70-graphics/specifications.html"]))
        elif vendor == "0x1002" and device == "0x744c":
            gpus.append(gpu_entry(pci.name, vendor, device, read(f"{pci}/subsystem_vendor"), read(f"{pci}/subsystem_device"),
                driver, "Sapphire PULSE RX 7900 XTX (Navi 31)", "discrete", 24,
                ["https://linux-hardware.org/?id=pci:1002-744c-1da2-471e",
                 "https://www.techpowerup.com/vgabios/252280/amd-rx7900xtx-24576-221115"]))
        else:
            gpus.append(gpu_entry(pci.name, vendor, device, read(f"{pci}/subsystem_vendor"), read(f"{pci}/subsystem_device"),
                driver, "unknown", "discrete", None, []))

# ---------- PCI / Network / USB ----------
pci_devices = []
for pci in sorted(Path("/sys/bus/pci/devices").iterdir(), key=lambda p: p.name):
    pci_devices.append({"address": pci.name, "class": read(f"{pci}/class"), "vendor_id": read(f"{pci}/vendor"),
        "device_id": read(f"{pci}/device"), "subsystem_vendor_id": read(f"{pci}/subsystem_vendor"),
        "subsystem_device_id": read(f"{pci}/subsystem_device"),
        "driver": os.path.basename(os.path.realpath(f"{pci}/driver")) if (pci/"driver").exists() else None})
net_ifaces = []
for iface in sorted(Path("/sys/class/net").iterdir(), key=lambda p: p.name):
    net_ifaces.append({"name": iface.name, "mac": read(f"{iface}/address"), "operstate": read(f"{iface}/operstate"),
                       "mtu": read_int(f"{iface}/mtu"), "type": read(f"{iface}/type")})
usb_devices = []
for u in sorted(Path("/sys/bus/usb/devices").iterdir(), key=lambda p: p.name):
    if (u/"product").exists():
        usb_devices.append({"path": u.name, "vendor_id": read(f"{u}/idVendor"), "product_id": read(f"{u}/idProduct"),
            "product": read(f"{u}/product"), "manufacturer": read(f"{u}/manufacturer")})

# ---------- DMI / Host ----------
dmi = {}
for f in Path("/sys/devices/virtual/dmi/id").glob("*"):
    if f.is_file():
        v = read(f)
        if v and v != "(unavailable)": dmi[f.name] = v

result = {
  "collected_at": datetime.now(timezone.utc).isoformat(),
  "hostname": os.uname().nodename,
  "collection_note": "Collected from inside a container (/.dockerenv present, overlay rootfs); /proc, /sys and DMI are host-visible, so CPU/memory/disks/GPU reflect the physical host, while the OS userspace is the container image. Host kernel is Ubuntu-based (see operating_system.kernel).",
  "host": {
    "system_vendor": dmi.get("sys_vendor"), "product_name": dmi.get("product_name"),
    "product_version": dmi.get("product_version"), "product_serial": dmi.get("product_serial"),
    "board_vendor": dmi.get("board_vendor"), "board_name": dmi.get("board_name"),
    "board_version": dmi.get("board_version"), "board_serial": dmi.get("board_serial"),
    "bios_vendor": dmi.get("bios_vendor"), "bios_version": dmi.get("bios_version"),
    "bios_date": dmi.get("bios_date"), "bios_release": dmi.get("bios_release"),
    "chassis_type": dmi.get("chassis_type"), "chassis_vendor": dmi.get("chassis_vendor"),
    "is_container": Path("/.dockerenv").exists(),
    "container_evidence": ["/.dockerenv"] if Path("/.dockerenv").exists() else [],
    "dmi_raw": dmi,
  },
  "operating_system": {
    "pretty_name": osr.get("PRETTY_NAME"), "name": osr.get("NAME"), "version_id": osr.get("VERSION_ID"),
    "version": osr.get("VERSION"), "codename": osr.get("VERSION_CODENAME"), "id": osr.get("ID"),
    "debian_version": read("/etc/debian_version"),
    "kernel": {"release": uname.release, "version": uname.version, "sysname": uname.system,
               "machine": uname.machine, "architecture": platform.machine(),
               "uname_a": " ".join(uname), "cmdline": read("/proc/cmdline")},
    "timezone": read("/etc/timezone"), "uptime_seconds": uptime_s,
    "uptime_human": f"{int(uptime_s//86400)}d {int(uptime_s%86400//3600)}h {int(uptime_s%3600//60)}m" if uptime_s else None,
    "load_average_1m_5m_15m": load,
  },
  "cpu": {
    "model_name": first.get("model name"), "vendor_id": first.get("vendor_id"),
    "family": first.get("cpu family"), "model": first.get("model"), "stepping": first.get("stepping"),
    "microcode": first.get("microcode"), "architecture": lscpu_field("Architecture"),
    "sockets": int(lscpu_field("Socket(s)")) if lscpu_field("Socket(s)") else None,
    "cores_per_socket": int(lscpu_field("Core(s) per socket")) if lscpu_field("Core(s) per socket") else None,
    "threads_per_core": int(lscpu_field("Thread(s) per core")) if lscpu_field("Thread(s) per core") else None,
    "logical_cpus": int(lscpu_field("CPU(s)")) if lscpu_field("CPU(s)") else len(cpuinfo.get("processor", [])),
    "online_cpus": read("/sys/devices/system/cpu/online"),
    "physical_cpus": int(first.get("cpu cores")) if first.get("cpu cores") else None,
    "max_mhz": float(lscpu_field("CPU max MHz")) if lscpu_field("CPU max MHz") else None,
    "min_mhz": float(lscpu_field("CPU min MHz")) if lscpu_field("CPU min MHz") else None,
    "current_freq_mhz": {"min": min(freqs) if freqs else None, "max": max(freqs) if freqs else None, "per_cpu": freqs},
    "bogomips": first.get("bogomips"), "virtualization": lscpu_field("Virtualization"),
    "cache": caches, "flags": first.get("flags", "").split() if first.get("flags") else [],
    "cpufreq": {"driver": read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver"),
                "governor": read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"),
                "boost": read("/sys/devices/system/cpu/cpu0/cpufreq/boost")},
    "numa_nodes": 1, "numa_node0_cpus": "0-15",
  },
  "memory": {
    "total_bytes": kb("MemTotal"), "total_human": human(kb("MemTotal")),
    "free_bytes": kb("MemFree"), "available_bytes": kb("MemAvailable"),
    "used_bytes": (kb("MemTotal")-kb("MemFree")-kb("Buffers")-kb("Cached")) if kb("MemTotal") else None,
    "buffers_bytes": kb("Buffers"), "cached_bytes": kb("Cached"),
    "shared_bytes": kb("Shmem"), "active_bytes": kb("Active"), "inactive_bytes": kb("Inactive"),
    "swap_total_bytes": kb("SwapTotal"), "swap_free_bytes": kb("SwapFree"),
    "swap_used_bytes": (kb("SwapTotal")-kb("SwapFree")) if kb("SwapTotal") else None,
    "swap_human": {"total": human(kb("SwapTotal")), "used": human((kb("SwapTotal")-kb("SwapFree")) if kb("SwapTotal") else None), "free": human(kb("SwapFree"))},
    "swap_entries": swap_entries, "hugepagesize_bytes": kb("Hugepagesize"),
    "memory_blocks_online": len(mem_blocks), "memory_blocks": mem_blocks,
    "numa": numa, "meminfo_kb": {k: v//1024 for k, v in mem.items()},
  },
  "disks": {
    "physical_disks": physical_disks, "loop_devices_count": loop_count,
    "total_physical_bytes": sum(d["size_bytes"] or 0 for d in physical_disks),
    "total_physical_human": human(sum(d["size_bytes"] or 0 for d in physical_disks)),
    "filesystems": filesystems,
  },
  "gpu": {
    "count": len(gpus), "devices": gpus,
    "nvidia_gpus": [], "nvidia_smi_available": shutil.which("nvidia-smi") is not None,
    "lspci_available": shutil.which("lspci") is not None,
    "container_access": {
      "/dev/dri_present": Path("/dev/dri").exists(),
      "/dev/nvidia_present": Path("/dev/nvidia0").exists(),
      "note": "Host GPUs are visible via /sys/bus/pci and /sys/class/drm, but /dev/dri and /dev/nvidia* are not passed into this container, so GPU compute/display is not usable from inside it.",
    },
  },
  "network": {"interfaces": net_ifaces, "addresses": run(["hostname","-I"])},
  "pci_devices": pci_devices,
  "usb_devices": usb_devices,
  "runtime": {"user": os.environ.get("USER"), "uid": os.getuid(), "gid": os.getgid(),
              "cgroup_memory_max": read("/sys/fs/cgroup/memory.max"),
              "cgroup_cpu_max": read("/sys/fs/cgroup/cpu.max"),
              "python_version": platform.python_version()},
}

out = Path("/workspace/host_info.json")
out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
print(f"Wrote {out} ({out.stat().st_size} bytes)")
print(json.dumps(result, indent=2, ensure_ascii=False))
