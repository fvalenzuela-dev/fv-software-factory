"""Tests of the sandbox firewall: allowed-domain list and iptables rules.

Nothing here touches the network, DNS or ``iptables``: name resolution and
rule execution are replaced by fakes at the boundary.
"""

import shlex
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List

import pytest

import firewall

GITHUB_IP = "140.82.112.3"
OTHER_GITHUB_IP = "140.82.112.5"
ANTHROPIC_IP = "160.79.104.10"
DNS_SERVER = "10.0.0.2"
SECOND_DNS_SERVER = "10.0.0.3"
REAL_DOMAINS_FILE = Path(__file__).resolve().parent.parent / "sandbox" / "allowed_domains.txt"
REQUIRED_DOMAINS = [
    "api.anthropic.com",
    "github.com",
    "api.github.com",
    "codeload.github.com",
    "objects.githubusercontent.com",
    "uploads.github.com",
    "pypi.org",
    "files.pythonhosted.org",
    "registry.npmjs.org",
]


def write_text(tmp_path: Path, name: str, content: str) -> Path:
    """Write ``content`` to ``tmp_path / name`` and return the path.

    Args:
        tmp_path: Folder where the file is created.
        name: File name.
        content: Text to write.

    Returns:
        Path of the written file.
    """
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def make_resolver(table: Dict[str, List[str]]):
    """Build a fake resolver that answers from ``table`` and fails otherwise.

    Args:
        table: Domain to list of IPv4 addresses.

    Returns:
        A callable with the resolver signature of ``firewall.resolve``.
    """

    def resolver(domain: str) -> List[str]:
        if domain not in table:
            raise socket.gaierror("unknown domain")
        return table[domain]

    return resolver


class RecordingRunner:
    """Fake rule runner that records every call and can fail on one rule."""

    def __init__(self, fail_at: int = -1, code: int = 1) -> None:
        """Create the runner.

        Args:
            fail_at: Index of the call that fails, or ``-1`` for none.
            code: Exit code returned by the failing call.
        """
        self.calls: List[List[str]] = []
        self.fail_at = fail_at
        self.code = code

    def __call__(self, rule: List[str]) -> int:
        """Record ``rule`` and return its fake exit code.

        Args:
            rule: Argument list of the rule.

        Returns:
            ``code`` for the failing call, ``0`` otherwise.
        """
        self.calls.append(rule)
        return self.code if len(self.calls) - 1 == self.fail_at else 0


def forbidden_runner(rule: List[str]) -> int:
    """Fail the test if the runner is used at all.

    Args:
        rule: Argument list of the rule.

    Returns:
        Never returns.
    """
    raise AssertionError("the runner must not be called: {0}".format(rule))


def build_default_rules() -> List[List[str]]:
    """Build the rules for a small, fixed IP map.

    Returns:
        The rule list for two domains that share one IP, with one DNS server.
    """
    ip_map = {
        "github.com": [GITHUB_IP],
        "api.github.com": [GITHUB_IP, OTHER_GITHUB_IP],
    }
    return firewall.build_rules(ip_map, [DNS_SERVER])


# --- load_domains -----------------------------------------------------------


def test_load_domains_returns_only_domains_without_comments_or_blanks(tmp_path):
    path = write_text(
        tmp_path,
        "domains.txt",
        "# header\n\napi.anthropic.com\n   \n  github.com  # code host\n# end\n",
    )

    domains = firewall.load_domains(path)

    assert domains == ["api.anthropic.com", "github.com"]


def test_load_domains_lowercases_names(tmp_path):
    path = write_text(tmp_path, "domains.txt", "GitHub.COM\n")

    domains = firewall.load_domains(path)

    assert domains == ["github.com"]


def test_load_domains_rejects_duplicate_and_names_the_line(tmp_path):
    path = write_text(tmp_path, "domains.txt", "github.com\n# note\ngithub.com\n")

    with pytest.raises(ValueError, match="line 3"):
        firewall.load_domains(path)


def test_load_domains_treats_case_variants_as_duplicates(tmp_path):
    path = write_text(tmp_path, "domains.txt", "github.com\nGITHUB.com\n")

    with pytest.raises(ValueError, match="line 2"):
        firewall.load_domains(path)


@pytest.mark.parametrize(
    "bad_line",
    [
        "*.github.com",
        "140.82.112.3",
        "https://github.com",
        "git hub.com",
        "localhost",
        "github.com.",
        "-bad.com",
        "bad-.com",
        "a..com",
        "github.com/path",
        "github.com:443",
        "user@github.com",
        "bad_name.com",
    ],
)
def test_load_domains_rejects_invalid_entry_and_names_the_line(tmp_path, bad_line):
    path = write_text(tmp_path, "domains.txt", "github.com\n" + bad_line + "\n")

    with pytest.raises(ValueError, match="line 2"):
        firewall.load_domains(path)


@pytest.mark.parametrize("content", ["", "\n\n", "# only a comment\n   \n"])
def test_load_domains_rejects_empty_list(tmp_path, content):
    path = write_text(tmp_path, "domains.txt", content)

    with pytest.raises(ValueError, match="no domains"):
        firewall.load_domains(path)


def test_load_domains_accepts_numeric_inner_label_when_the_last_label_has_letters(tmp_path):
    path = write_text(tmp_path, "domains.txt", "sub.1.example.com\n")

    domains = firewall.load_domains(path)

    assert domains == ["sub.1.example.com"]


def test_load_domains_rejects_name_whose_last_label_is_numeric(tmp_path):
    path = write_text(tmp_path, "domains.txt", "github.123\n")

    with pytest.raises(ValueError, match="line 1"):
        firewall.load_domains(path)


def test_default_domains_path_points_to_the_shipped_list():
    assert firewall.DEFAULT_DOMAINS_PATH.resolve() == REAL_DOMAINS_FILE


def test_shipped_allowed_domains_file_matches_the_plan():
    domains = firewall.load_domains(REAL_DOMAINS_FILE)

    assert domains == REQUIRED_DOMAINS


# --- parse_dns_servers ------------------------------------------------------


def test_parse_dns_servers_reads_ipv4_nameservers_once():
    text = (
        "# generated\nsearch local\nnameserver 10.0.0.2\n"
        "nameserver 2001:db8::1\nnameserver 10.0.0.3\nnameserver 10.0.0.2\n"
        "options ndots:0\n"
    )

    servers = firewall.parse_dns_servers(text)

    assert servers == ["10.0.0.2", "10.0.0.3"]


@pytest.mark.parametrize("text", ["", "search local\n", "nameserver 2001:db8::1\n"])
def test_parse_dns_servers_rejects_when_no_ipv4_resolver(text):
    with pytest.raises(ValueError, match="nameserver"):
        firewall.parse_dns_servers(text)


# --- default_resolver -------------------------------------------------------


def test_default_resolver_returns_unique_ipv4_addresses(monkeypatch):
    seen = {}

    def fake_getaddrinfo(host, port, family, kind):
        seen["args"] = (host, port, family, kind)
        return [
            (family, kind, 6, "", (GITHUB_IP, port)),
            (family, kind, 6, "", (GITHUB_IP, port)),
            (family, kind, 6, "", (OTHER_GITHUB_IP, port)),
        ]

    monkeypatch.setattr(firewall.socket, "getaddrinfo", fake_getaddrinfo)

    ips = firewall.default_resolver("github.com")

    assert ips == [GITHUB_IP, OTHER_GITHUB_IP]
    assert seen["args"] == ("github.com", 443, socket.AF_INET, socket.SOCK_STREAM)


# --- resolve ----------------------------------------------------------------


def test_resolve_maps_each_domain_to_its_ips():
    resolver = make_resolver({"github.com": [GITHUB_IP], "api.anthropic.com": [ANTHROPIC_IP]})

    result = firewall.resolve(["github.com", "api.anthropic.com"], resolver)

    assert result.ip_map == {"github.com": [GITHUB_IP], "api.anthropic.com": [ANTHROPIC_IP]}
    assert result.unresolved == []


def test_resolve_omits_unresolved_domain_and_reports_it():
    resolver = make_resolver({"github.com": [GITHUB_IP]})

    result = firewall.resolve(["github.com", "gone.example.org"], resolver)

    assert result.ip_map == {"github.com": [GITHUB_IP]}
    assert result.unresolved == ["gone.example.org"]


def test_resolve_treats_empty_answer_as_unresolved():
    resolver = make_resolver({"github.com": [GITHUB_IP], "empty.example.org": []})

    result = firewall.resolve(["github.com", "empty.example.org"], resolver)

    assert result.ip_map == {"github.com": [GITHUB_IP]}
    assert result.unresolved == ["empty.example.org"]


def test_resolve_fails_when_no_domain_resolves():
    with pytest.raises(ValueError, match="none of the allowed domains"):
        firewall.resolve(["a.example.org", "b.example.org"], make_resolver({}))


# --- build_rules ------------------------------------------------------------


def test_build_rules_matches_the_exact_expected_list():
    rules = build_default_rules()

    assert rules == [
        ["iptables", "-P", "OUTPUT", "DROP"],
        ["ip6tables", "-P", "OUTPUT", "DROP"],
        ["iptables", "-F", "OUTPUT"],
        ["ip6tables", "-F", "OUTPUT"],
        ["iptables", "-A", "OUTPUT", "-o", "lo", "-j", "ACCEPT"],
        [
            "iptables", "-A", "OUTPUT", "-m", "conntrack",
            "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT",
        ],
        ["iptables", "-A", "OUTPUT", "-p", "udp", "--dport", "53", "-d", DNS_SERVER, "-j", "ACCEPT"],
        ["iptables", "-A", "OUTPUT", "-p", "tcp", "--dport", "53", "-d", DNS_SERVER, "-j", "ACCEPT"],
        ["iptables", "-A", "OUTPUT", "-p", "tcp", "--dport", "443", "-d", GITHUB_IP, "-j", "ACCEPT"],
        ["iptables", "-A", "OUTPUT", "-p", "tcp", "--dport", "443", "-d", OTHER_GITHUB_IP, "-j", "ACCEPT"],
    ]


def test_build_rules_starts_with_the_output_drop_policy():
    rules = build_default_rules()

    assert rules[0] == ["iptables", "-P", "OUTPUT", "DROP"]


def test_build_rules_always_blocks_ipv6_output_and_never_accepts_it():
    rules = build_default_rules()

    ipv6_rules = [rule for rule in rules if rule[0] == "ip6tables"]
    assert ["ip6tables", "-P", "OUTPUT", "DROP"] in ipv6_rules
    assert all("ACCEPT" not in rule for rule in ipv6_rules)


def test_build_rules_allows_loopback_and_established_connections():
    rules = build_default_rules()

    assert ["iptables", "-A", "OUTPUT", "-o", "lo", "-j", "ACCEPT"] in rules
    established = [rule for rule in rules if "ESTABLISHED,RELATED" in rule]
    assert len(established) == 1
    assert established[0][-2:] == ["-j", "ACCEPT"]


def test_build_rules_has_one_https_rule_per_resolved_ip():
    ip_map = {"github.com": [GITHUB_IP], "api.anthropic.com": [ANTHROPIC_IP]}

    rules = firewall.build_rules(ip_map, [DNS_SERVER])

    for address in (GITHUB_IP, ANTHROPIC_IP):
        expected = ["iptables", "-A", "OUTPUT", "-p", "tcp", "--dport", "443", "-d", address, "-j", "ACCEPT"]
        assert rules.count(expected) == 1


def test_build_rules_allows_dns_only_toward_the_given_servers_over_udp_and_tcp():
    rules = firewall.build_rules({"github.com": [GITHUB_IP]}, [DNS_SERVER, SECOND_DNS_SERVER])

    dns_rules = [rule for rule in rules if "53" in rule]
    assert sorted(rule[rule.index("-d") + 1] for rule in dns_rules) == [DNS_SERVER, DNS_SERVER, SECOND_DNS_SERVER, SECOND_DNS_SERVER]
    for server in (DNS_SERVER, SECOND_DNS_SERVER):
        protocols = sorted(rule[rule.index("-p") + 1] for rule in dns_rules if server in rule)
        assert protocols == ["tcp", "udp"]
    assert all("-d" in rule for rule in dns_rules)


def test_build_rules_dedupes_ips_shared_by_several_domains():
    ip_map = {"github.com": [GITHUB_IP], "api.github.com": [GITHUB_IP]}

    rules = firewall.build_rules(ip_map, [DNS_SERVER])

    https_rules = [rule for rule in rules if "443" in rule]
    assert len(https_rules) == 1


def test_build_rules_dedupes_dns_servers():
    rules = firewall.build_rules({"github.com": [GITHUB_IP]}, [DNS_SERVER, DNS_SERVER])

    dns_rules = [rule for rule in rules if "53" in rule]
    assert len(dns_rules) == 2


def test_build_rules_only_accepts_https_dns_loopback_and_established():
    rules = build_default_rules()

    accepts = [rule for rule in rules if "ACCEPT" in rule]
    for rule in accepts:
        allowed = (
            "lo" in rule
            or "ESTABLISHED,RELATED" in rule
            or ("53" in rule and DNS_SERVER in rule)
            or ("443" in rule and rule[rule.index("-d") + 1] in (GITHUB_IP, OTHER_GITHUB_IP))
        )
        assert allowed, rule


def test_build_rules_returns_lists_of_strings_never_shell_strings():
    rules = build_default_rules()

    assert isinstance(rules, list)
    for rule in rules:
        assert isinstance(rule, list)
        assert all(isinstance(part, str) for part in rule)


@pytest.mark.parametrize(
    "bad_address",
    ["not-an-ip", "::1", "2001:db8::1", "1.2.3.4; rm -rf /", "-j", "1.2.3", "", "999.1.1.1"],
)
def test_build_rules_rejects_ips_that_are_not_ipv4(bad_address):
    with pytest.raises(ValueError, match="IPv4"):
        firewall.build_rules({"github.com": [bad_address]}, [DNS_SERVER])


@pytest.mark.parametrize("bad_server", ["2001:db8::1", "dns.example.org", "", "-j"])
def test_build_rules_rejects_dns_servers_that_are_not_ipv4(bad_server):
    with pytest.raises(ValueError, match="IPv4"):
        firewall.build_rules({"github.com": [GITHUB_IP]}, [bad_server])


def test_build_rules_rejects_empty_ip_map():
    with pytest.raises(ValueError, match="no IP addresses"):
        firewall.build_rules({}, [DNS_SERVER])


def test_build_rules_rejects_empty_dns_server_list():
    with pytest.raises(ValueError, match="DNS server"):
        firewall.build_rules({"github.com": [GITHUB_IP]}, [])


# --- apply / system_runner --------------------------------------------------


def test_apply_runs_every_rule_in_order_as_argument_lists():
    rules = build_default_rules()
    runner = RecordingRunner()

    result = firewall.apply(rules, runner)

    assert runner.calls == rules
    assert all(isinstance(call, list) for call in runner.calls)
    assert result.returncode == 0
    assert result.failed_rule is None


def test_apply_stops_at_the_first_failing_rule_with_its_exit_code():
    rules = build_default_rules()
    runner = RecordingRunner(fail_at=3, code=4)

    result = firewall.apply(rules, runner)

    assert runner.calls == rules[:4]
    assert result.returncode == 4
    assert result.failed_rule == rules[3]


def test_apply_never_reports_success_for_a_failing_rule():
    runner = RecordingRunner(fail_at=0, code=1)

    result = firewall.apply([["iptables", "-L"]], runner)

    assert result.returncode != 0


def test_system_runner_runs_the_list_without_a_shell(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen["command"] = command
        seen["kwargs"] = kwargs
        return SimpleNamespace(returncode=7)

    monkeypatch.setattr(firewall.subprocess, "run", fake_run)

    code = firewall.system_runner(["iptables", "-L"])

    assert code == 7
    assert seen["command"] == ["iptables", "-L"]
    assert not seen["kwargs"].get("shell", False)
    assert seen["kwargs"]["check"] is False


def test_system_runner_reports_a_missing_binary_as_failure(monkeypatch):
    def fake_run(command, **kwargs):
        raise FileNotFoundError("iptables")

    monkeypatch.setattr(firewall.subprocess, "run", fake_run)

    code = firewall.system_runner(["iptables", "-L"])

    assert code == 127


# --- main -------------------------------------------------------------------


def write_inputs(tmp_path: Path) -> List[str]:
    """Write a domain list and a resolv.conf and return the matching CLI options.

    Args:
        tmp_path: Folder where the files are created.

    Returns:
        The ``--domains`` and ``--resolv-conf`` options.
    """
    domains = write_text(tmp_path, "domains.txt", "github.com\napi.anthropic.com\n")
    resolv = write_text(tmp_path, "resolv.conf", "nameserver {0}\n".format(DNS_SERVER))
    return ["--domains", str(domains), "--resolv-conf", str(resolv)]


RESOLVER_TABLE = {"github.com": [GITHUB_IP], "api.anthropic.com": [ANTHROPIC_IP]}


def test_main_dry_run_prints_the_rules_and_never_calls_the_runner(tmp_path, capsys):
    options = write_inputs(tmp_path)

    code = firewall.main(
        options + ["--dry-run"],
        resolver=make_resolver(RESOLVER_TABLE),
        runner=forbidden_runner,
    )

    output = capsys.readouterr().out.splitlines()
    assert code == 0
    expected = [shlex.join(rule) for rule in firewall.build_rules(
        {"github.com": [GITHUB_IP], "api.anthropic.com": [ANTHROPIC_IP]}, [DNS_SERVER]
    )]
    assert output == expected


def test_main_dry_run_reports_unresolved_domains_on_stderr(tmp_path, capsys):
    options = write_inputs(tmp_path)

    code = firewall.main(
        options + ["--dry-run"],
        resolver=make_resolver({"github.com": [GITHUB_IP]}),
        runner=forbidden_runner,
    )

    captured = capsys.readouterr()
    assert code == 0
    assert "api.anthropic.com" in captured.err
    assert "api.anthropic.com" not in captured.out


def test_main_applies_every_rule_through_the_runner(tmp_path):
    options = write_inputs(tmp_path)
    runner = RecordingRunner()

    code = firewall.main(options, resolver=make_resolver(RESOLVER_TABLE), runner=runner)

    assert code == 0
    assert runner.calls == firewall.build_rules(
        {"github.com": [GITHUB_IP], "api.anthropic.com": [ANTHROPIC_IP]}, [DNS_SERVER]
    )


def test_main_returns_the_failing_exit_code_and_stops(tmp_path, capsys):
    options = write_inputs(tmp_path)
    runner = RecordingRunner(fail_at=2, code=9)

    code = firewall.main(options, resolver=make_resolver(RESOLVER_TABLE), runner=runner)

    assert code == 9
    assert len(runner.calls) == 3
    assert "iptables" in capsys.readouterr().err


def test_main_applies_nothing_when_no_domain_resolves(tmp_path, capsys):
    options = write_inputs(tmp_path)

    code = firewall.main(options, resolver=make_resolver({}), runner=forbidden_runner)

    assert code != 0
    assert "none of the allowed domains" in capsys.readouterr().err


def test_main_fails_with_a_message_when_the_domain_list_is_invalid(tmp_path, capsys):
    domains = write_text(tmp_path, "domains.txt", "*.github.com\n")
    resolv = write_text(tmp_path, "resolv.conf", "nameserver {0}\n".format(DNS_SERVER))

    code = firewall.main(
        ["--domains", str(domains), "--resolv-conf", str(resolv)],
        resolver=make_resolver(RESOLVER_TABLE),
        runner=forbidden_runner,
    )

    assert code == 1
    assert "line 1" in capsys.readouterr().err


def test_main_fails_when_resolv_conf_has_no_nameserver(tmp_path, capsys):
    domains = write_text(tmp_path, "domains.txt", "github.com\n")
    resolv = write_text(tmp_path, "resolv.conf", "search local\n")

    code = firewall.main(
        ["--domains", str(domains), "--resolv-conf", str(resolv)],
        resolver=make_resolver(RESOLVER_TABLE),
        runner=forbidden_runner,
    )

    assert code != 0
    assert "nameserver" in capsys.readouterr().err


def test_main_rejects_unknown_options():
    with pytest.raises(SystemExit) as raised:
        firewall.main(["--bogus"])

    assert raised.value.code == 2


def test_main_uses_the_default_resolver_and_runner_when_none_are_given(tmp_path, monkeypatch):
    options = write_inputs(tmp_path)
    runner = RecordingRunner()
    monkeypatch.setattr(firewall, "default_resolver", make_resolver(RESOLVER_TABLE))
    monkeypatch.setattr(firewall, "system_runner", runner)

    code = firewall.main(options)

    assert code == 0
    assert runner.calls
