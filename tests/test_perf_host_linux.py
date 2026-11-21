"""CORRECTNESS ONLY: the Linux host sampler (Amendment 5 section 9 item 1) on a fake root and,
where `dbus-daemon` exists, a private bus. No sampler runs against the real machine here."""

import hashlib
import json
import pathlib
import shutil
import subprocess
import tempfile

import pytest

from ledger import perf_host_linux as host
from ledger.perf_host_linux import (
    LINUX_HOST_KEYS,
    DBusConnection,
    DBusError,
    LinuxHostSampler,
    decode_message,
    encode_call,
    power_settings_record,
    power_settings_sha256,
    systemd_unit_path,
)

CPUFREQ = {
    "scaling_driver": "amd-pstate-epp",
    "scaling_governor": "powersave",
    "energy_performance_preference": "balance_performance",
}


def fake_root(tmp_path, *, ac="1", platform="balanced-performance", policies=2, meminfo=True):
    def write(path, text):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")

    write("sys/class/power_supply/ACAD/online", ac)
    write("sys/class/power_supply/BAT1/status", "Not charging")
    write("sys/class/power_supply/BAT1/capacity", "80")
    write("sys/firmware/acpi/platform_profile", platform)
    write("sys/firmware/acpi/platform_profile_choices", "low-power balanced balanced-performance")
    for n in range(policies):
        for name, value in CPUFREQ.items():
            write(f"sys/devices/system/cpu/cpufreq/policy{n}/{name}", value)
    if meminfo:
        write(
            "proc/meminfo",
            "MemTotal:       15728640 kB\nMemFree:         4007000 kB\n"
            "MemAvailable:    8346000 kB\nSwapTotal:       4194300 kB\nSwapFree:        4194300 kB",
        )
    write("proc/stat", "cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 50 0 50 400 0 0 0 0 0 0")
    return tmp_path


class FakeBus:
    def __init__(self, profile="balanced", units=None, idle_ms=1500, fail=()):
        self.profile, self.idle_ms, self.fail = profile, idle_ms, set(fail)
        self.units = {
            "nvidia-powerd.service": "inactive",
            "auto-power-profile.timer": "inactive",
            **(units or {}),
        }

    def get_property(self, destination, path, interface, name):
        if name == "ActiveProfile":
            if "ppd" in self.fail:
                raise DBusError("org.freedesktop.DBus.Error.ServiceUnknown")
            return self.profile
        unit = next(u for u in self.units if systemd_unit_path(u) == path)
        if unit in self.fail:
            raise DBusError("org.freedesktop.DBus.Error.UnknownObject")
        return self.units[unit]

    def call(self, destination, path, interface, member, signature="", args=()):
        if "idle" in self.fail:
            raise DBusError("org.freedesktop.DBus.Error.ServiceUnknown")
        return [self.idle_ms]


def test_systemd_object_path_escaping():
    assert (
        systemd_unit_path("nvidia-powerd.service")
        == "/org/freedesktop/systemd1/unit/nvidia_2dpowerd_2eservice"
    )
    assert systemd_unit_path("auto-power-profile.timer").endswith("auto_2dpower_2dprofile_2etimer")


def test_a_full_sample_has_exactly_the_linux_keys_and_the_registered_values(tmp_path):
    sample = LinuxHostSampler(fake_root(tmp_path), FakeBus(), FakeBus(), clock=lambda: 0.0).sample()
    assert set(sample) == LINUX_HOST_KEYS and sample["error"] is None
    assert sample["ac_online"] is True and sample["power_profile"] == "balanced"
    assert sample["platform_profile"] == "balanced-performance"
    assert sample["nvidia_powerd_state"] == sample["auto_power_profile_timer_state"] == "inactive"
    assert sample["free_ram_gib"] == round(8346000 * 1024 / 1024**3, 4)  # MemAvailable, not MemFree (4.6).
    assert sample["mem_free_gib"] < sample["free_ram_gib"]
    assert sample["idle_input_s"] == 1.5 and sample["foreground_process"] is None
    assert sample["battery_status"] == "Not charging" and sample["battery_capacity_pct"] == 80


def test_power_hash_is_the_canonical_rule5_record(tmp_path):
    sample = LinuxHostSampler(fake_root(tmp_path), FakeBus(), None).sample()
    record = {
        "daemon_profile": "balanced",
        "energy_performance_preferences": ["balance_performance"],
        "nvidia_powerd_state": "inactive",
        "platform_profile": "balanced-performance",
        "platform_profile_choices": "low-power balanced balanced-performance",
        "scaling_driver": "amd-pstate-epp",
        "scaling_governors": ["powersave"],
    }
    text = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert sample["power_settings_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert not text.endswith("\n")


@pytest.mark.parametrize(
    "change",
    [
        {"profile": "performance"},
        {"units": {"nvidia-powerd.service": "active"}},
    ],
)
def test_the_hash_moves_with_each_bus_input(tmp_path, change):
    base = LinuxHostSampler(fake_root(tmp_path), FakeBus(), None).sample()["power_settings_sha256"]
    other = LinuxHostSampler(fake_root(tmp_path), FakeBus(**change), None).sample()["power_settings_sha256"]
    assert base != other


def test_the_hash_moves_with_the_platform_profile_and_ignores_scaling_max_freq(tmp_path):
    a = LinuxHostSampler(fake_root(tmp_path / "a"), FakeBus(), None).sample()["power_settings_sha256"]
    b = LinuxHostSampler(fake_root(tmp_path / "b", platform="balanced"), FakeBus(), None).sample()
    assert a != b["power_settings_sha256"]
    root = fake_root(tmp_path / "c")
    (root / "sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq").write_text("5100000\n")
    assert LinuxHostSampler(root, FakeBus(), None).sample()["power_settings_sha256"] == a


def test_unreadable_values_are_null_and_named_never_guessed(tmp_path):
    root = fake_root(tmp_path, ac="2", meminfo=False)
    sample = LinuxHostSampler(
        root, FakeBus(fail={"ppd", "nvidia-powerd.service", "idle"}), FakeBus(fail={"idle"})
    ).sample()
    assert sample["ac_online"] is None and sample["free_ram_gib"] is None
    assert sample["power_profile"] is None and sample["nvidia_powerd_state"] is None
    assert sample["power_settings_sha256"] is None and sample["idle_input_s"] is None
    assert "power_profile" in sample["error"] and "nvidia-powerd.service" in sample["error"]
    assert "MemAvailable" in sample["error"]
    no_bus = LinuxHostSampler(fake_root(tmp_path / "x"), None, None).sample()
    assert no_bus["power_profile"] is None and "no system bus" in no_bus["error"]


def test_cpu_utilisation_comes_from_proc_stat_deltas(tmp_path):
    root = fake_root(tmp_path)
    sampler = LinuxHostSampler(root, FakeBus(), None)
    assert sampler.sample()["cpu_utilization_pct"] is None  # No previous reading.
    (root / "proc/stat").write_text("cpu  150 0 150 900 0 0 0 0 0 0\n")
    assert sampler.sample()["cpu_utilization_pct"] == 50.0  # 100 busy of 200 jiffies.


def test_sampling_never_starts_a_process(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a registered channel must not spawn a process per sample")

    for name in ("Popen", "run", "call", "check_output"):
        monkeypatch.setattr(subprocess, name, refuse)
    monkeypatch.setattr(host.os, "fork", refuse, raising=False)
    sampler = LinuxHostSampler(fake_root(tmp_path), FakeBus(), FakeBus())
    for _ in range(3):
        sampler.sample()


def test_disagreeing_cpufreq_drivers_are_unreadable(tmp_path):
    root = fake_root(tmp_path)
    (root / "sys/devices/system/cpu/cpufreq/policy1/scaling_driver").write_text("acpi-cpufreq\n")
    sample = LinuxHostSampler(root, FakeBus(), None).sample()
    assert sample["power_settings_sha256"] is None and "cpufreq" in sample["error"]


def test_power_settings_record_names_exactly_the_rule5_inputs():
    record = power_settings_record(
        "b", "bp", "c", {"scaling_driver": "d", "scaling_governors": ["g"], "epp": ["e"]}, "s"
    )
    assert set(record) == {
        "daemon_profile",
        "platform_profile",
        "platform_profile_choices",
        "scaling_driver",
        "scaling_governors",
        "energy_performance_preferences",
        "nvidia_powerd_state",
    }
    assert power_settings_sha256(record) == power_settings_sha256(dict(reversed(record.items())))


# --- wire format -------------------------------------------------------------------------------
def test_an_encoded_call_decodes_to_its_own_fields_and_body():
    raw = encode_call(
        7,
        "org.example",
        "/org/example",
        "org.freedesktop.DBus.Properties",
        "Get",
        "ss",
        ("org.example.Iface", "ActiveProfile"),
    )
    assert len(raw) % 1 == 0 and raw[0:4] == b"l\x01\x00\x01"
    header, body, used = decode_message(raw + b"trailing")
    assert used == len(raw) and header["serial"] == 7 and header["type"] == 1
    assert (
        header["field_1"] == "/org/example"
        and header["field_3"] == "Get"
        and header["field_6"] == "org.example"
    )
    assert body == ["org.example.Iface", "ActiveProfile"]
    with pytest.raises(DBusError, match="truncated"):
        decode_message(raw[:-1])


@pytest.fixture
def private_bus(tmp_path):
    daemon = shutil.which("dbus-daemon")
    if daemon is None:
        pytest.skip("dbus-daemon not installed")
    short = pathlib.Path(tempfile.mkdtemp(prefix="lb", dir="/tmp"))  # Unix socket paths max 108 bytes.
    config = short / "bus.conf"
    config.write_text(
        '<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
        '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">'
        f"<busconfig><type>session</type><listen>unix:path={short}/bus</listen>"
        '<auth>EXTERNAL</auth><policy context="default"><allow send_destination="*" eavesdrop="true"/>'
        '<allow eavesdrop="true"/><allow own="*"/></policy></busconfig>',
        encoding="utf-8",
    )
    process = subprocess.Popen(
        [daemon, "--config-file", str(config), "--nofork", "--print-address"],
        stdout=subprocess.PIPE,
        text=True,
    )
    address = process.stdout.readline().strip()
    try:
        yield address
    finally:
        process.terminate()
        process.wait(timeout=5)
        shutil.rmtree(short, ignore_errors=True)


def test_the_client_authenticates_and_reads_properties_on_a_real_bus(private_bus):
    bus = DBusConnection(private_bus, timeout_s=2.0).connect()
    try:
        assert bus.unique_name.startswith(":")
        (bus_id,) = bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetId")
        assert len(bus_id) == 32
        (names,) = bus.call(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames"
        )
        assert "org.freedesktop.DBus" in names and bus.unique_name in names
        (owner,) = bus.call(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "GetNameOwner",
            "s",
            (bus.unique_name,),
        )
        assert owner == bus.unique_name
        features = bus.get_property(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Features"
        )
        assert isinstance(features, list)
        with pytest.raises(DBusError, match="NameHasNoOwner|ServiceUnknown"):
            bus.get_property(
                "org.freedesktop.UPower.PowerProfiles",
                "/org/freedesktop/UPower/PowerProfiles",
                "org.freedesktop.UPower.PowerProfiles",
                "ActiveProfile",
            )
    finally:
        bus.close()


def test_a_missing_daemon_leaves_the_sample_null_on_a_real_bus(private_bus, tmp_path):
    bus = DBusConnection(private_bus, timeout_s=2.0).connect()
    try:
        sample = LinuxHostSampler(fake_root(tmp_path), bus, bus).sample()
    finally:
        bus.close()
    assert sample["power_profile"] is None and sample["nvidia_powerd_state"] is None
    assert sample["idle_input_s"] is None and sample["power_settings_sha256"] is None
    assert sample["ac_online"] is True  # File values still read.
