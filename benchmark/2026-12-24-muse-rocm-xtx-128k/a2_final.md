session-3e842295-3130-4d28-ba55-bb84fce33d5f
session-6113a75f-cb1f-4a66-bca0-2401ad2caea0
session-65e92a55-2742-4e85-9af0-5cb886b64570
FILE=dsh-home/sessions/--workspace--/session-3e842295-3130-4d28-ba55-bb84fce33d5f/session.v4.jsonl.zstd
已采集并保存完整版（42 KB，含全部 PCI/USB/flags/meminfo 明细，已通过 `python3 -m json.tool` 校验）：

- 完整 JSON：`/workspace/host_info.json`
- 采集脚本：`/workspace/collect_host_info.py`（可重新运行刷新快照）

> 注意：当前在容器内（`/.dockerenv` 存在、根文件系统为 overlay），但 `/proc`、`/sys`、DMI 可见宿主机，因此 CPU/内存/磁盘/GPU 为物理宿主机信息；操作系统用户态为容器镜像 Debian 12，宿主机内核为 Ubuntu 的 `7.0.0-48-generic`。GPU 未透传进容器（无 `/dev/dri`、`/dev/nvidia*`）。

```json
{
  "collected_at": "2026-12-24T09:38:18.360827+00:00",
  "hostname": "home-ai",
  "host": {
    "system_vendor": "ASUS",
    "board_vendor": "ASUSTeK COMPUTER INC.",
    "board_name": "Pro WS X570-ACE",
    "board_version": "Rev X.0x",
    "bios_vendor": "American Megatrends Inc.",
    "bios_version": "5601",
    "bios_date": "08/18/2026",
    "bios_release": "5.17",
    "is_container": true
  },
  "operating_system": {
    "pretty_name": "Debian GNU/Linux 12 (bookworm)",
    "name": "Debian GNU/Linux",
    "version_id": "12",
    "version": "12 (bookworm)",
    "codename": "bookworm",
    "debian_version": "12.15",
    "kernel": {
      "release": "7.0.0-48-generic",
      "version": "#48-Ubuntu SMP PREEMPT_DYNAMIC Wed Dec  2 13:12:37 UTC 2026",
      "sysname": "Linux",
      "machine": "x86_64",
      "uname_a": "Linux home-ai 7.0.0-48-generic #48-Ubuntu SMP PREEMPT_DYNAMIC Wed Dec  2 13:12:37 UTC 2026 x86_64"
    },
    "timezone": "Etc/UTC",
    "uptime_human": "10d 4h 27m",
    "load_average_1m_5m_15m": [1.69, 1.5, 1.49]
  },
  "cpu": {
    "model_name": "AMD Ryzen 7 5700X 8-Core Processor",
    "vendor_id": "AuthenticAMD",
    "family": "25",
    "model": "33",
    "stepping": "2",
    "microcode": "0xa201213",
    "architecture": "x86_64",
    "sockets": 1,
    "cores_per_socket": 8,
    "threads_per_core": 2,
    "physical_cpus": 8,
    "logical_cpus": 16,
    "online_cpus": "0-15",
    "max_mhz": 4665.835,
    "min_mhz": 562.149,
    "virtualization": "AMD-V",
    "cache": {
      "L1 Data": "32K (8 instances)",
      "L1 Instruction": "32K (8 instances)",
      "L2 Unified": "512K (8 instances)",
      "L3 Unified": "32 MiB (1 instance)"
    },
    "cpufreq": {
      "driver": "amd-pstate-epp",
      "governor": "powersave",
      "boost": true
    },
    "numa_nodes": 1
  },
  "memory": {
    "total_bytes": 65177120768,
    "total_human": "60.70 GiB",
    "free_bytes": 8507600896,
    "available_bytes": 42403094528,
    "buffers_bytes": 509696000,
    "cached_bytes": 48988160000,
    "swap_total_bytes": 8589930496,
    "swap_used_bytes": 6996922368,
    "swap_free_bytes": 1593008128,
    "swap_human": { "total": "8.00 GiB", "used": "6.51 GiB", "free": "1.49 GiB" },
    "swap_entries": [
      { "filename": "/swap.img", "type": "file", "size_bytes": 8589930496, "used_bytes": 6996922368 }
    ],
    "hugepagesize_bytes": 2097152,
    "memory_blocks_online": 33,
    "numa": [
      { "node": "node0", "cpulist": "0-15", "MemTotal": 65177120768 }
    ]
  },
  "disks": {
    "physical_disks": [
      {
        "name": "nvme0n1",
        "dev": "/dev/nvme0n1",
        "model": "CT500P310SSD8",
        "serial": "25104EA2A41A",
        "firmware_rev": "V8CR000",
        "transport": "pcie",
        "pci_address": "0000:01:00.0",
        "size_bytes": 500107862016,
        "size_human": "465.76 GiB",
        "rotational": false,
        "partitions": [
          { "name": "nvme0n1p1", "size_human": "1.05 GiB", "partname": "EFI", "partuuid": "1a0f89b2-547e-454d-9f2a-a8387a77c583" },
          { "name": "nvme0n1p2", "size_human": "464.71 GiB", "partuuid": "3386b9d9-f3ea-4428-82e3-39aec1e3c1be" }
        ]
      },
      {
        "name": "nvme1n1",
        "dev": "/dev/nvme1n1",
        "model": "SK hynix PC711 HFS512GDE9X073N",
        "serial": "CYB4N004312104453",
        "firmware_rev": "HPS0",
        "transport": "pcie",
        "pci_address": "0000:04:00.0",
        "size_bytes": 512110190592,
        "size_human": "476.94 GiB",
        "rotational": false,
        "partitions": []
      }
    ],
    "total_physical_bytes": 1012218052608,
    "total_physical_human": "942.70 GiB",
    "filesystems": [
      {
        "filesystem": "overlay",
        "type": "overlay",
        "size_bytes": 490073739264,
        "used_bytes": 431425757184,
        "available_bytes": 33682227200,
        "use_percent": "93%",
        "mounted_on": "/"
      },
      {
        "filesystem": "/dev/nvme0n1p2",
        "type": "ext4",
        "size_bytes": 490073739264,
        "used_bytes": 431425757184,
        "available_bytes": 33682227200,
        "use_percent": "93%",
        "mounted_on": "/dsh-home"
      }
    ]
  },
  "gpu": {
    "count": 2,
    "nvidia_gpus": [],
    "devices": [
      {
        "pci_address": "0000:0c:00.0",
        "pci_id": "8086:E223",
        "subsystem_id": "8086:1701",
        "vendor": "Intel",
        "model": "Intel Arc Pro B70 (Battlemage G31)",
        "driver": "xe",
        "boot_vga": false,
        "vram_nominal_gb": 32,
        "vram_nominal_bytes": 34359738368,
        "power_cap_watts": 230,
        "temperature_c": { "pkg": 59, "vram": 56, "pcie": 57 },
        "fan_rpm": 1034,
        "displays": [
          { "connector": "card1-DP-1", "status": "disconnected" },
          { "connector": "card1-HDMI-A-1", "status": "disconnected" }
        ]
      },
      {
        "pci_address": "0000:10:00.0",
        "pci_id": "1002:744C",
        "subsystem_id": "1DA2:471E",
        "vendor": "AMD",
        "model": "Sapphire PULSE RX 7900 XTX (Navi 31)",
        "driver": "amdgpu",
        "boot_vga": true,
        "revision": "0xc8",
        "vram_nominal_gb": 24,
        "vram_total_bytes": 25753026560,
        "vram_total_human": "23.98 GiB",
        "vram_used_bytes": 22269194240,
        "vram_vendor": "samsung",
        "gtt_total_bytes": 32588558336,
        "power_cap_watts": 303,
        "temperature_c": { "edge": 72, "junction": 90, "mem": 80 },
        "fan_rpm": 2157,
        "gpu_busy_percent": 0,
        "displays": [
          { "connector": "card2-HDMI-A-6", "status": "connected", "enabled": "enabled" }
        ]
      }
    ],
    "container_access": {
      "/dev/dri_present": false,
      "/dev/nvidia_present": false,
      "note": "Host GPUs visible via /sys/bus/pci, but not passed into this container."
    }
  },
  "network": {
    "addresses": "192.168.111.101 172.21.0.1 172.17.0.1 172.23.0.1 172.19.0.1 172.18.0.1 172.24.0.1 172.22.0.1 172.20.0.1",
    "physical_interfaces": [
      { "name": "eth0", "mac": "34:97:f6:32:66:20", "operstate": "up", "mtu": 1500 },
      { "name": "eth1", "mac": "34:97:f6:31:a2:d0", "operstate": "down", "mtu": 1500 }
    ]
  }
}
```

GPU 型号依据 PCI ID 核实：`8086:E223` 为 Intel Arc Pro B70 [1](https://devicehunt.com/view/type/pci/vendor/8086/device/E223)，`1002:744C / 1DA2:471E` 为 Sapphire PULSE RX 7900 XTX [2](https://linux-hardware.org/?id=pci:1002-744c-1da2-471e)。
