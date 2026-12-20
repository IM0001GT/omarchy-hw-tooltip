#!/usr/bin/env python3
import importlib.util
import os
import sys
import stat
import tempfile
import unittest
from importlib.machinery import SourceFileLoader

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOD = os.path.join(ROOT, "scripts", "hw_tooltip.py")


def load_mod():
    loader = SourceFileLoader("hw_tooltip", MOD)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def write_tree(root, files):
    for rel, content in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)


class FdinfoLoad(unittest.TestCase):
    def setUp(self):
        self.hw = load_mod()

    def test_i915_render_ns_is_percent_of_window(self):
        before = {"1:1": {"render": 1_000_000_000}}
        after = {"1:1": {"render": 1_500_000_000}}
        dt_ns = 1_000_000_000
        self.assertEqual(self.hw.fdinfo_pct(before, after, dt_ns), 50)

    def test_xe_cycles_use_total_cycles_not_wall_clock(self):
        before = {"1:1": {"rcs@cycles": 100, "rcs@total": 1000}}
        after = {"1:1": {"rcs@cycles": 180, "rcs@total": 1100}}
        dt_ns = 2_000_000_000
        # 80 busy / 100 elapsed total cycles = 80%
        self.assertEqual(self.hw.fdinfo_pct(before, after, dt_ns), 80)

    def test_xe_prefers_rcs_over_video(self):
        before = {
            "1:1": {
                "rcs@cycles": 10,
                "rcs@total": 100,
                "vcs@cycles": 90,
                "vcs@total": 100,
            }
        }
        after = {
            "1:1": {
                "rcs@cycles": 20,
                "rcs@total": 200,
                "vcs@cycles": 190,
                "vcs@total": 200,
            }
        }
        self.assertEqual(self.hw.fdinfo_pct(before, after, 1_000_000_000), 10)

    def test_parse_i915_engine_ns(self):
        text = (
            "drm-client-id:\t4\n"
            "drm-engine-render:\t12345 ns\n"
            "drm-engine-capacity-render:\t1\n"
            "drm-engine-video:\t9 ns\n"
        )
        client, engines = self.hw.parse_fdinfo_engines(text)
        self.assertEqual(client, "4")
        self.assertEqual(engines["render"], 12345)
        self.assertEqual(engines["video"], 9)
        self.assertNotIn("capacity-render", engines)

    def test_parse_xe_cycles_and_totals(self):
        text = (
            "drm-client-id: 7\n"
            "drm-cycles-rcs: 111\n"
            "drm-total-cycles-rcs: 1000\n"
            "drm-cycles-ccs: 5\n"
            "drm-total-cycles-ccs: 1000\n"
        )
        client, engines = self.hw.parse_fdinfo_engines(text)
        self.assertEqual(client, "7")
        self.assertEqual(engines["rcs@cycles"], 111)
        self.assertEqual(engines["rcs@total"], 1000)
        self.assertEqual(engines["ccs@cycles"], 5)

    def test_idle_clients_report_zero_not_missing(self):
        before = {"1:1": {"render": 50}}
        after = {"1:1": {"render": 50}}
        self.assertEqual(self.hw.fdinfo_pct(before, after, 1_000_000_000), 0)

    def test_empty_after_is_none(self):
        self.assertIsNone(self.hw.fdinfo_pct({}, {}, 1_000_000_000))


class IdleResidency(unittest.TestCase):
    def setUp(self):
        self.hw = load_mod()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_xe_gtidle_keeps_render_gt_skips_media(self):
        write_tree(self.root, {
            "class/drm/card0/device/tile0/gt0/gtidle/name": "gt0-rc\n",
            "class/drm/card0/device/tile0/gt0/gtidle/idle_residency_ms": "1200\n",
            "class/drm/card0/device/tile0/gt1/gtidle/name": "gt1-mc\n",
            "class/drm/card0/device/tile0/gt1/gtidle/idle_residency_ms": "9999\n",
            "class/drm/card1/device/tile1/gt0/gtidle/name": "gt0-rc\n",
            "class/drm/card1/device/tile1/gt0/gtidle/idle_residency_ms": "40\n",
        })
        vals = self.hw.collect_idle_residency(self.root)
        self.assertEqual(len(vals), 2)
        self.assertIn(1200, vals.values())
        self.assertIn(40, vals.values())
        self.assertNotIn(9999, vals.values())

    def test_i915_rc6_still_collected(self):
        write_tree(self.root, {
            "class/drm/card0/gt/gt0/rc6_enable": "1\n",
            "class/drm/card0/gt/gt0/rc6_residency_ms": "333\n",
        })
        vals = self.hw.collect_idle_residency(self.root)
        self.assertEqual(list(vals.values()), [333])


class HeadlineTemps(unittest.TestCase):
    def setUp(self):
        self.hw = load_mod()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_cpu_prefers_package_over_cores(self):
        write_tree(self.root, {
            "class/hwmon/hwmon5/name": "coretemp\n",
            "class/hwmon/hwmon5/temp1_label": "Package id 0\n",
            "class/hwmon/hwmon5/temp1_input": "60000\n",
            "class/hwmon/hwmon5/temp2_label": "Core 0\n",
            "class/hwmon/hwmon5/temp2_input": "99000\n",
        })
        self.assertEqual(self.hw.cpu_temp_c(self.root), 60)

    def test_cpu_k10temp_uses_tctl(self):
        write_tree(self.root, {
            "class/hwmon/hwmon0/name": "k10temp\n",
            "class/hwmon/hwmon0/temp1_label": "Tctl\n",
            "class/hwmon/hwmon0/temp1_input": "47250\n",
            "class/hwmon/hwmon0/temp2_label": "Tccd1\n",
            "class/hwmon/hwmon0/temp2_input": "90000\n",
        })
        self.assertEqual(self.hw.cpu_temp_c(self.root), 47)

    def test_gpu_amd_prefers_junction_over_edge_and_mem(self):
        write_tree(self.root, {
            "class/hwmon/hwmon3/name": "amdgpu\n",
            "class/hwmon/hwmon3/temp1_label": "edge\n",
            "class/hwmon/hwmon3/temp1_input": "40000\n",
            "class/hwmon/hwmon3/temp2_label": "junction\n",
            "class/hwmon/hwmon3/temp2_input": "62000\n",
            "class/hwmon/hwmon3/temp3_label": "mem\n",
            "class/hwmon/hwmon3/temp3_input": "88000\n",
        })
        self.assertEqual(self.hw.gpu_temp_c(self.root), 62)

    def test_gpu_intel_hwmon_over_acpi_zone(self):
        write_tree(self.root, {
            "class/hwmon/hwmon7/name": "i915\n",
            "class/hwmon/hwmon7/temp1_input": "51000\n",
            "class/thermal/thermal_zone6/type": "B0D4\n",
            "class/thermal/thermal_zone6/temp": "77000\n",
            "bus/pci/devices/0000:00:02.0/vendor": "0x8086\n",
            "bus/pci/devices/0000:00:02.0/class": "0x030000\n",
        })
        self.assertEqual(self.hw.gpu_temp_c(self.root), 51)

    def test_gpu_intel_falls_back_to_b0d4(self):
        write_tree(self.root, {
            "class/thermal/thermal_zone6/type": "B0D4\n",
            "class/thermal/thermal_zone6/temp": "56000\n",
            "bus/pci/devices/0000:00:02.0/vendor": "0x8086\n",
            "bus/pci/devices/0000:00:02.0/class": "0x030000\n",
        })
        self.assertEqual(self.hw.gpu_temp_c(self.root), 56)

    def test_gpu_nvidia_query_beats_hwmon(self):
        write_tree(self.root, {
            "class/hwmon/hwmon1/name": "nvidia\n",
            "class/hwmon/hwmon1/temp1_input": "30000\n",
        })
        self.assertEqual(self.hw.gpu_temp_c(self.root, nvidia_c=71), 71)

    def test_ram_uses_sodimm_not_ambient_or_wifi(self):
        write_tree(self.root, {
            "class/hwmon/hwmon4/name": "dell_ddv\n",
            "class/hwmon/hwmon4/temp1_label": "CPU\n",
            "class/hwmon/hwmon4/temp1_input": "57000\n",
            "class/hwmon/hwmon4/temp2_label": "SODIMM\n",
            "class/hwmon/hwmon4/temp2_input": "45000\n",
            "class/hwmon/hwmon4/temp3_label": "Ambient\n",
            "class/hwmon/hwmon4/temp3_input": "35000\n",
            "class/hwmon/hwmon6/name": "iwlwifi_1\n",
            "class/hwmon/hwmon6/temp1_input": "41000\n",
        })
        self.assertEqual(self.hw.ram_temp_c(self.root), 45)

    def test_nvme_composite_not_extra_sensors(self):
        write_tree(self.root, {
            "class/nvme/nvme0/hwmon2/name": "nvme\n",
            "class/nvme/nvme0/hwmon2/temp1_label": "Composite\n",
            "class/nvme/nvme0/hwmon2/temp1_input": "38850\n",
            "class/nvme/nvme0/hwmon2/temp2_label": "Sensor 1\n",
            "class/nvme/nvme0/hwmon2/temp2_input": "71000\n",
        })
        os.makedirs(os.path.join(self.root, "class/block/nvme0n1"), exist_ok=True)
        os.symlink(
            os.path.join(self.root, "class/nvme/nvme0"),
            os.path.join(self.root, "class/block/nvme0n1/device"),
        )
        self.assertEqual(self.hw.disk_temp_c("/dev/nvme0n1p2", self.root), 39)

    def test_wifi_and_battery_are_not_cpu_or_gpu(self):
        write_tree(self.root, {
            "class/hwmon/hwmon1/name": "BAT0\n",
            "class/hwmon/hwmon1/temp1_label": "temp\n",
            "class/hwmon/hwmon1/temp1_input": "25100\n",
            "class/hwmon/hwmon6/name": "iwlwifi_1\n",
            "class/hwmon/hwmon6/temp1_input": "41000\n",
        })
        self.assertIsNone(self.hw.cpu_temp_c(self.root))
        self.assertIsNone(self.hw.gpu_temp_c(self.root))
        self.assertIsNone(self.hw.ram_temp_c(self.root))

    def test_gorgon_point_uses_acpi_package_not_gpu_edge(self):
        # Ryzen AI 400: k10temp does not bind (PCI 1022:114b). Firmware
        # reports the package as acpitz with a critical trip at Tjmax.
        write_tree(self.root, {
            "class/hwmon/hwmon4/name": "dell_smm\n",
            "class/hwmon/hwmon4/temp1_input": "49000\n",
            "class/hwmon/hwmon4/temp2_input": "31000\n",
            "class/hwmon/hwmon6/name": "amdgpu\n",
            "class/hwmon/hwmon6/temp1_label": "edge\n",
            "class/hwmon/hwmon6/temp1_input": "51000\n",
            "class/hwmon/hwmon8/name": "mt7925_phy0\n",
            "class/hwmon/hwmon8/temp1_input": "52000\n",
            "class/thermal/thermal_zone0/type": "acpitz\n",
            "class/thermal/thermal_zone0/temp": "49000\n",
            "class/thermal/thermal_zone0/trip_point_0_type": "critical\n",
            "class/thermal/thermal_zone0/trip_point_0_temp": "105000\n",
            "class/thermal/thermal_zone0/trip_point_1_type": "hot\n",
            "class/thermal/thermal_zone0/trip_point_1_temp": "101000\n",
            "class/thermal/thermal_zone1/type": "acpitz\n",
            "class/thermal/thermal_zone1/temp": "34000\n",
            "class/thermal/thermal_zone1/trip_point_0_type": "critical\n",
            "class/thermal/thermal_zone1/trip_point_0_temp": "70000\n",
        })
        self.assertEqual(self.hw.cpu_temp_c(self.root), 49)
        self.assertEqual(self.hw.gpu_temp_c(self.root), 51)

    def test_acpi_zone_without_package_trip_is_not_cpu(self):
        write_tree(self.root, {
            "class/thermal/thermal_zone0/type": "acpitz\n",
            "class/thermal/thermal_zone0/temp": "42000\n",
        })
        self.assertIsNone(self.hw.cpu_temp_c(self.root))

    def test_k10temp_beats_acpi_package_and_ec_label(self):
        write_tree(self.root, {
            "class/hwmon/hwmon0/name": "k10temp\n",
            "class/hwmon/hwmon0/temp1_label": "Tctl\n",
            "class/hwmon/hwmon0/temp1_input": "47250\n",
            "class/hwmon/hwmon4/name": "dell_ddv\n",
            "class/hwmon/hwmon4/temp1_label": "CPU\n",
            "class/hwmon/hwmon4/temp1_input": "80000\n",
            "class/thermal/thermal_zone0/type": "acpitz\n",
            "class/thermal/thermal_zone0/temp": "81000\n",
            "class/thermal/thermal_zone0/trip_point_0_type": "critical\n",
            "class/thermal/thermal_zone0/trip_point_0_temp": "105000\n",
        })
        self.assertEqual(self.hw.cpu_temp_c(self.root), 47)

    def test_ec_cpu_label_when_package_driver_is_missing(self):
        write_tree(self.root, {
            "class/hwmon/hwmon4/name": "dell_ddv\n",
            "class/hwmon/hwmon4/temp1_label": "CPU\n",
            "class/hwmon/hwmon4/temp1_input": "57000\n",
            "class/hwmon/hwmon4/temp2_label": "SODIMM\n",
            "class/hwmon/hwmon4/temp2_input": "45000\n",
            "class/hwmon/hwmon4/temp3_label": "Ambient\n",
            "class/hwmon/hwmon4/temp3_input": "35000\n",
        })
        self.assertEqual(self.hw.cpu_temp_c(self.root), 57)
        self.assertEqual(self.hw.ram_temp_c(self.root), 45)


class FanInputs(unittest.TestCase):
    def setUp(self):
        self.hw = load_mod()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        # IT8613E: fan2 wired, fan3 unwired.
        write_tree(self.root, {
            "class/hwmon/hwmon1/name": "it8613\n",
            "class/hwmon/hwmon1/fan2_input": "2860\n",
            "class/hwmon/hwmon1/fan3_input": "0\n",
            "class/hwmon/hwmon2/name": "coretemp\n",
            "class/hwmon/hwmon2/temp1_input": "55000\n",
        })

    def tearDown(self):
        self.tmp.cleanup()

    def test_lists_every_fan_by_default(self):
        self.assertEqual(self.hw.fan_rpms(self.root), [
            ("it8613/fan2", 2860, ""),
            ("it8613/fan3", 0, ""),
        ])

    def test_ignore_exact_key(self):
        rows = self.hw.fan_rpms(self.root, self.hw.fan_ignore_patterns("it8613/fan3"))
        self.assertEqual(rows, [("it8613/fan2", 2860, "")])

    def test_ignore_is_case_insensitive_and_globbed(self):
        for raw in ("IT8613/FAN3", "*/fan3", "it86*/fan[3-5]"):
            rows = self.hw.fan_rpms(self.root, self.hw.fan_ignore_patterns(raw))
            self.assertEqual([r[0] for r in rows], ["it8613/fan2"], raw)

    def test_zero_rpm_is_not_hidden_without_a_rule(self):
        # A stopped real fan must stay visible; only explicit rules hide inputs.
        keys = [r[0] for r in self.hw.fan_rpms(self.root, ())]
        self.assertIn("it8613/fan3", keys)

    def test_patterns_split_on_spaces_and_commas(self):
        self.assertEqual(self.hw.fan_ignore_patterns(" a/fan1, b/fan2  c/* "),
                         ["a/fan1", "b/fan2", "c/*"])
        self.assertEqual(self.hw.fan_ignore_patterns(""), [])

    def test_label_and_numeric_order(self):
        write_tree(self.root, {
            "class/hwmon/hwmon3/name": "nct6798\n",
            "class/hwmon/hwmon3/fan10_input": "900\n",
            "class/hwmon/hwmon3/fan2_input": "1200\n",
            "class/hwmon/hwmon3/fan2_label": "CPU  Fan\n",
            "class/hwmon/hwmon3/fan4_input": "garbage\n",
        })
        rows = [r for r in self.hw.fan_rpms(self.root) if r[0].startswith("nct")]
        self.assertEqual(rows, [("nct6798/fan2", 1200, "CPU Fan"), ("nct6798/fan10", 900, "")])

    def test_emit_lists_every_fan(self):
        import contextlib
        import io
        os.environ[self.hw.FAN_IGNORE_ENV] = "it8613/fan3"
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.hw.emit_fans(self.root)
        finally:
            del os.environ[self.hw.FAN_IGNORE_ENV]
        # The widget feed lists every input; QML applies ignoreFans.
        self.assertEqual(buf.getvalue(), "fan it8613/fan2 2860\nfan it8613/fan3 0\n")


class NvidiaSuspendGate(unittest.TestCase):
    def setUp(self):
        self.hw = load_mod()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_device_keeps_the_query(self):
        missing = os.path.join(self.root, "no-such-nvidia")
        self.assertTrue(self.hw.nvidia_query_allowed(missing))

    def test_closed_device_node_skips_the_query(self):
        path = os.path.join(self.root, "nvidia0")
        with open(path, "w", encoding="utf-8"):
            pass
        self.assertFalse(self.hw.nvidia_query_allowed(path))


class MultipleGpus(unittest.TestCase):
    def setUp(self):
        self.hw = load_mod()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_lists_vga_and_3d_skips_network(self):
        write_tree(self.root, {
            "bus/pci/devices/0000:00:02.0/class": "0x030000\n",
            "bus/pci/devices/0000:00:02.0/vendor": "0x8086\n",
            "bus/pci/devices/0000:00:02.0/device": "0x8a56\n",
            "bus/pci/devices/0000:00:02.0/boot_vga": "1\n",
            "bus/pci/devices/0000:01:00.0/class": "0x030200\n",
            "bus/pci/devices/0000:01:00.0/vendor": "0x10de\n",
            "bus/pci/devices/0000:01:00.0/device": "0x2757\n",
            "bus/pci/devices/0000:00:1f.6/class": "0x020000\n",
            "bus/pci/devices/0000:00:1f.6/vendor": "0x8086\n",
        })
        gpus = self.hw.list_pci_gpus(self.root)
        self.assertEqual([g["pci"] for g in gpus], ["0000:00:02.0", "0000:01:00.0"])
        self.assertTrue(gpus[0]["boot_vga"])
        self.assertEqual(gpus[0]["vendor"], "0x8086")
        self.assertEqual(gpus[1]["vendor"], "0x10de")

    def test_boot_vga_is_listed_first(self):
        write_tree(self.root, {
            "bus/pci/devices/0000:01:00.0/class": "0x030000\n",
            "bus/pci/devices/0000:01:00.0/vendor": "0x1002\n",
            "bus/pci/devices/0000:01:00.0/device": "0x73df\n",
            "bus/pci/devices/0000:00:02.0/class": "0x030000\n",
            "bus/pci/devices/0000:00:02.0/vendor": "0x8086\n",
            "bus/pci/devices/0000:00:02.0/device": "0x8a56\n",
            "bus/pci/devices/0000:00:02.0/boot_vga": "1\n",
        })
        gpus = self.hw.list_pci_gpus(self.root)
        self.assertEqual(gpus[0]["pci"], "0000:00:02.0")

    def test_parse_fdinfo_pdev(self):
        text = (
            "drm-client-id:\t4\n"
            "drm-pdev:\t0000:00:02.0\n"
            "drm-engine-render:\t100 ns\n"
        )
        client, pdev, engines = self.hw.parse_fdinfo(text)
        self.assertEqual(client, "4")
        self.assertEqual(pdev, "0000:00:02.0")
        self.assertEqual(engines["render"], 100)

    def test_fdinfo_pct_is_independent_per_pdev(self):
        before = {
            "0000:00:02.0|1:1": {"render": 0},
            "0000:01:00.0|2:1": {"gfx": 0},
        }
        after = {
            "0000:00:02.0|1:1": {"render": 200_000_000},
            "0000:01:00.0|2:1": {"gfx": 800_000_000},
        }
        dt = 1_000_000_000
        igpu = {k: v for k, v in after.items() if k.startswith("0000:00:02.0|")}
        dgpu = {k: v for k, v in after.items() if k.startswith("0000:01:00.0|")}
        igpu0 = {k: v for k, v in before.items() if k.startswith("0000:00:02.0|")}
        dgpu0 = {k: v for k, v in before.items() if k.startswith("0000:01:00.0|")}
        self.assertEqual(self.hw.fdinfo_pct(igpu0, igpu, dt), 20)
        self.assertEqual(self.hw.fdinfo_pct(dgpu0, dgpu, dt), 80)

    def test_nvidia_smi_rows_keep_each_card(self):
        text = (
            "00000000:01:00.0, NVIDIA GeForce RTX 4070, 12, 45\n"
            "00000000:02:00.0, NVIDIA GeForce RTX 4090, 88, 71\n"
        )
        rows = self.hw.parse_nvidia_smi_gpus(text)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["pci"], "0000:01:00.0")
        self.assertEqual(rows[0]["pct"], 12)
        self.assertEqual(rows[0]["temp"], 45)
        self.assertIn("4070", rows[0]["name"])
        self.assertEqual(rows[1]["pct"], 88)
        self.assertIsNone(rows[0]["fan"])

    def test_fractional_nvidia_temp_is_celsius_not_concatenated_digits(self):
        text = "00000000:01:00.0, NVIDIA GeForce RTX 3090, 12, 58.72, 61\n"
        rows = self.hw.parse_nvidia_smi_gpus(text, ("util", "temp", "fan"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["pct"], 12)
        self.assertEqual(rows[0]["temp"], 59)
        self.assertEqual(rows[0]["fan"], 61)
        self.assertIn("3090", rows[0]["name"])

    def test_nvidia_temp_rejects_an_impossible_reading(self):
        self.assertIsNone(self.hw.parse_smi_number("5872", -40, 150))
        self.assertIsNone(self.hw.parse_smi_number("[N/A]", -40, 150))
        self.assertEqual(self.hw.parse_smi_number("47.44", -40, 150), 47)
        self.assertEqual(self.hw.parse_smi_number("0", 0, 150), 0)

    def test_normalize_pci_strips_extra_zeros(self):
        self.assertEqual(self.hw.normalize_pci("00000000:01:00.0"), "0000:01:00.0")
        self.assertEqual(self.hw.normalize_pci("01:00.0"), "0000:01:00.0")


class PrivateWrites(unittest.TestCase):
    def setUp(self):
        self.hw = load_mod()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_creates_owned_regular_file(self):
        dest = os.path.join(self.root, "gpu.state")
        self.hw.write_private_file(dest, "hello\n")
        self.assertEqual(self.hw.read_private_file(dest), "hello\n")
        st = os.lstat(dest)
        self.assertTrue(stat.S_ISREG(st.st_mode))
        self.assertEqual(st.st_mode & 0o777, 0o600)
        self.assertFalse(os.path.exists(dest + ".tmp"))

    def test_write_does_not_follow_dest_symlink(self):
        target = os.path.join(self.root, "secret")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("keep\n")
        dest = os.path.join(self.root, "gpu.state")
        os.symlink(target, dest)
        self.hw.write_private_file(dest, "safe\n")
        self.assertEqual(self.hw.read_private_file(dest), "safe\n")
        self.assertFalse(os.path.islink(dest))
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "keep\n")

    def test_read_does_not_follow_symlink(self):
        target = os.path.join(self.root, "secret")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("keep\n")
        dest = os.path.join(self.root, "gpu.state")
        os.symlink(target, dest)
        self.assertIsNone(self.hw.read_private_file(dest))

    def test_existing_cache_parent_keeps_its_mode(self):
        cache = os.path.join(self.root, ".cache")
        os.mkdir(cache, 0o755)
        os.chmod(cache, 0o755)
        self.hw.open_owned_dirfd(os.path.join(cache, "hw-tooltip"))
        self.assertEqual(stat.S_IMODE(os.stat(cache).st_mode), 0o755)
        leaf = os.path.join(cache, "hw-tooltip")
        self.assertTrue(os.path.isdir(leaf))
        self.assertEqual(stat.S_IMODE(os.stat(leaf).st_mode), 0o700)

    def test_runtime_file_without_xdg_runtime_does_not_tighten_cache(self):
        cache = os.path.join(self.root, ".cache")
        os.mkdir(cache, 0o755)
        os.chmod(cache, 0o755)
        old_home = os.environ.get("HOME")
        old_runtime = os.environ.pop("XDG_RUNTIME_DIR", None)
        os.environ["HOME"] = self.root
        try:
            path = self.hw.runtime_file("activity")
            self.assertEqual(path, os.path.join(cache, "hw-tooltip", "activity"))
            self.assertEqual(stat.S_IMODE(os.stat(cache).st_mode), 0o755)
        finally:
            if old_home is not None:
                os.environ["HOME"] = old_home
            else:
                del os.environ["HOME"]
            if old_runtime is not None:
                os.environ["XDG_RUNTIME_DIR"] = old_runtime


class LocalMounts(unittest.TestCase):
    def setUp(self):
        self.hw = load_mod()

    def test_skips_remote_and_virtual_keeps_local_block(self):
        text = "\n".join([
            "/dev/nvme0n1p2 / ext4 rw,relatime 0 0",
            "server:/export /mnt/nas nfs4 rw,relatime 0 0",
            "//server/share /mnt/smb cifs rw 0 0",
            "/dev/fuse /mnt/ssh fuse.sshfs rw 0 0",
            "tmpfs /tmp tmpfs rw 0 0",
            "overlay / overlay rw 0 0",
            "/dev/sdb1 /data xfs rw 0 0",
            "/dev/nvme0n1p2 /bind ext4 rw 0 0",
            "/dev/sde1 /media/ntfs fuseblk rw 0 0",
        ]) + "\n"
        mounts = self.hw.local_block_mounts(text)
        self.assertEqual(mounts, [
            ("/", "/dev/nvme0n1p2"),
            ("/data", "/dev/sdb1"),
            ("/media/ntfs", "/dev/sde1"),
        ])

    def test_unescapes_spaces_in_mount_paths(self):
        text = "/dev/sda1 /run/media/user/My\\040Disk ext4 rw 0 0\n"
        self.assertEqual(
            self.hw.local_block_mounts(text),
            [("/run/media/user/My Disk", "/dev/sda1")],
        )

    def test_mounted_disks_uses_proc_not_df(self):
        text = "/dev/sda1 / ext4 rw 0 0\nnfs.example:/share /mnt nfs4 rw 0 0\n"
        self.assertEqual(self.hw.mounted_disks(text), [("/", "/dev/sda1")])


class SamplerDeadline(unittest.TestCase):
    def test_workers_carry_their_own_deadline(self):
        path = os.path.join(ROOT, "scripts", "system-usage")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("timeout -k 1s 3s", text)
        self.assertIn("bound intel_gpu_top -J -n 1 -s 300 -o -", text)
        self.assertIn('bound python3 -c', text)
        self.assertIn('bound python3 "$HERE/hw_tooltip.py" tick', text)
        self.assertIn('bound python3 "$HERE/hw_tooltip.py" disks', text)


class ClipboardBound(unittest.TestCase):
    def setUp(self):
        path = os.path.join(ROOT, "scripts", "clipboard_read.py")
        loader = SourceFileLoader("clipboard_read", path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        self.clip = importlib.util.module_from_spec(spec)
        loader.exec_module(self.clip)

    def test_short_offer_is_returned(self):
        value = self.clip.read_text(
            [sys.executable, "-c", "print('cpu fan', end='')"], 32
        )
        self.assertEqual(value, "cpu fan")

    def test_oversized_offer_is_dropped(self):
        value = self.clip.read_text(
            [sys.executable, "-c", "print('x' * 200, end='')"], 32
        )
        self.assertEqual(value, "")


if __name__ == "__main__":
    unittest.main()
