"""Allow-list firewall for the sandbox container.

Reads the allowed domains, resolves them and turns the result into
``iptables`` / ``ip6tables`` rules: outbound traffic is dropped by default and
only loopback, established connections, DNS toward the resolvers of
``/etc/resolv.conf`` and HTTPS toward the resolved IPs are allowed. IPv6
output is blocked entirely and inbound traffic is left untouched.

The script runs as root (``docker exec -u root``). ``--dry-run`` only prints
the rules, so it needs no privileges.
"""

import argparse
import ipaddress
import re
import shlex
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

DEFAULT_DOMAINS_PATH = Path(__file__).with_name("allowed_domains.txt")
DEFAULT_RESOLV_CONF = Path("/etc/resolv.conf")
COMMENT_MARKER = "#"
NAMESERVER_KEYWORD = "nameserver"
NAMESERVER_PARTS = 2
HTTPS_PORT = 443
DNS_PORT = 53
COMMAND_NOT_FOUND_CODE = 127
LABEL_PATTERN = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?")
TOP_LEVEL_PATTERN = re.compile(r"[a-z0-9-]*[a-z][a-z0-9-]*")
DOMAIN_SEPARATOR = "."
MIN_DOMAIN_LABELS = 2
IPV4_FILTER = "iptables"
IPV6_FILTER = "ip6tables"
ACCEPT = "ACCEPT"

INVALID_DOMAIN_MESSAGE = "line {number}: '{entry}' is not a plain domain name"
DUPLICATE_DOMAIN_MESSAGE = "line {number}: '{entry}' is listed twice"
NO_DOMAINS_MESSAGE = "the domain list has no domains: without it there is no useful outbound access"
NO_RESOLVED_MESSAGE = "none of the allowed domains resolved; no rule was applied"
NO_NAMESERVER_MESSAGE = "no IPv4 nameserver found in the resolver configuration"
NOT_IPV4_MESSAGE = "'{address}' is not a valid IPv4 address"
NO_ADDRESSES_MESSAGE = "there are no IP addresses to allow"
NO_DNS_SERVERS_MESSAGE = "at least one DNS server is required"
UNRESOLVED_NOTICE = "warning: domain did not resolve and was skipped: {domain}"
RULE_FAILED_MESSAGE = "error: rule failed with exit code {code}: {rule}"
ERROR_MESSAGE = "error: {detail}"

Resolver = Callable[[str], List[str]]
RuleRunner = Callable[[List[str]], int]


@dataclass
class Resolution:
    """Outcome of resolving the allowed domains.

    Attributes:
        ip_map: Domain to the IPv4 addresses it resolved to.
        unresolved: Domains that did not resolve and were skipped.
    """

    ip_map: Dict[str, List[str]] = field(default_factory=dict)
    unresolved: List[str] = field(default_factory=list)


@dataclass
class ApplyResult:
    """Outcome of applying a rule list.

    Attributes:
        returncode: ``0`` when every rule was applied, otherwise the exit code
            of the first rule that failed.
        failed_rule: The rule that failed, or ``None``.
    """

    returncode: int
    failed_rule: Optional[List[str]] = None


def load_domains(path: Path) -> List[str]:
    """Read the allowed-domain list from a file.

    Blank lines and ``#`` comments (whole-line or trailing) are ignored.
    Domains are lowercased. Wildcards, IP literals, schemes, ports, paths,
    spaces and duplicates are rejected.

    Args:
        path: File with one domain per line.

    Returns:
        The domains, in file order.

    Raises:
        ValueError: If an entry is invalid or duplicated (the message names
            the line) or if the list is empty.
    """
    domains: List[str] = []
    for number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        entry = raw_line.split(COMMENT_MARKER, 1)[0].strip().lower()
        if not entry:
            continue
        if not is_plain_domain(entry):
            raise ValueError(INVALID_DOMAIN_MESSAGE.format(number=number, entry=entry))
        if entry in domains:
            raise ValueError(DUPLICATE_DOMAIN_MESSAGE.format(number=number, entry=entry))
        domains.append(entry)
    if not domains:
        raise ValueError(NO_DOMAINS_MESSAGE)
    return domains


def is_plain_domain(entry: str) -> bool:
    """Tell whether ``entry`` is a plain, fully qualified host name.

    Args:
        entry: Lowercased candidate.

    Returns:
        ``True`` for names such as ``api.github.com``; ``False`` for
        wildcards, IP literals, names without a dot and anything with
        characters outside letters, digits, hyphens and dots.
    """
    labels = entry.split(DOMAIN_SEPARATOR)
    if len(labels) < MIN_DOMAIN_LABELS:
        return False
    if not all(LABEL_PATTERN.fullmatch(label) for label in labels):
        return False
    return TOP_LEVEL_PATTERN.fullmatch(labels[-1]) is not None


def parse_dns_servers(text: str) -> List[str]:
    """Extract the IPv4 nameservers from the text of ``resolv.conf``.

    IPv6 nameservers are ignored because IPv6 output is blocked.

    Args:
        text: Content of the resolver configuration.

    Returns:
        The distinct IPv4 nameservers, in file order.

    Raises:
        ValueError: If there is no IPv4 nameserver.
    """
    servers: List[str] = []
    for raw_line in text.splitlines():
        parts = raw_line.split(COMMENT_MARKER, 1)[0].split()
        if len(parts) < NAMESERVER_PARTS or parts[0] != NAMESERVER_KEYWORD:
            continue
        if is_ipv4(parts[1]) and parts[1] not in servers:
            servers.append(parts[1])
    if not servers:
        raise ValueError(NO_NAMESERVER_MESSAGE)
    return servers


def is_ipv4(address: str) -> bool:
    """Tell whether ``address`` is a valid dotted IPv4 address.

    Args:
        address: Candidate text.

    Returns:
        ``True`` only for IPv4 addresses.
    """
    try:
        ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return True


def default_resolver(domain: str) -> List[str]:
    """Resolve ``domain`` to its distinct IPv4 addresses (system DNS).

    Args:
        domain: Host name to resolve.

    Returns:
        The IPv4 addresses, in the order the resolver returned them.

    Raises:
        OSError: If the name does not resolve.
    """
    answers = socket.getaddrinfo(domain, HTTPS_PORT, socket.AF_INET, socket.SOCK_STREAM)
    addresses: List[str] = []
    for answer in answers:
        address = answer[-1][0]
        if address not in addresses:
            addresses.append(address)
    return addresses


def resolve(domains: Sequence[str], resolver: Resolver) -> Resolution:
    """Resolve every domain, skipping the ones that fail.

    Args:
        domains: Allowed domains.
        resolver: Function that returns the IPv4 addresses of a domain or
            raises ``OSError``.

    Returns:
        The IP map of the domains that resolved and the list of those that
        did not.

    Raises:
        ValueError: If no domain resolved.
    """
    result = Resolution()
    for domain in domains:
        try:
            addresses = resolver(domain)
        except OSError:
            addresses = []
        if addresses:
            result.ip_map[domain] = list(addresses)
        else:
            result.unresolved.append(domain)
    if not result.ip_map:
        raise ValueError(NO_RESOLVED_MESSAGE)
    return result


def accept_rule(*conditions: str) -> List[str]:
    """Build an ``iptables -A OUTPUT ... -j ACCEPT`` rule.

    Args:
        *conditions: Match arguments placed between the chain and the target.

    Returns:
        The argument list of the rule.
    """
    return [IPV4_FILTER, "-A", "OUTPUT", *conditions, "-j", ACCEPT]


def unique_ipv4(addresses: Sequence[str]) -> List[str]:
    """Validate and deduplicate IPv4 addresses, keeping their order.

    Args:
        addresses: Candidate addresses.

    Returns:
        The distinct addresses.

    Raises:
        ValueError: If any address is not IPv4.
    """
    unique: List[str] = []
    for address in addresses:
        if not is_ipv4(address):
            raise ValueError(NOT_IPV4_MESSAGE.format(address=address))
        if address not in unique:
            unique.append(address)
    return unique


def build_rules(ip_map: Dict[str, List[str]], dns_servers: Sequence[str]) -> List[List[str]]:
    """Turn the resolved IPs and the DNS servers into firewall rules.

    The first rules set ``OUTPUT DROP`` for IPv4 and IPv6 (so a failure in the
    middle of the list leaves the container closed), then flush the chains and
    add the allowed traffic: loopback, established connections, DNS (UDP and
    TCP 53) toward each server and TCP 443 toward each distinct IP. IPv6 gets
    no ``ACCEPT`` rule at all.

    Args:
        ip_map: Domain to the IPv4 addresses it resolved to.
        dns_servers: IPv4 addresses of the resolvers DNS may reach.

    Returns:
        The rules as argument lists, ready for ``subprocess`` without a shell.

    Raises:
        ValueError: If an address is not IPv4 or if there are no addresses or
            no DNS servers.
    """
    addresses = unique_ipv4([address for ips in ip_map.values() for address in ips])
    if not addresses:
        raise ValueError(NO_ADDRESSES_MESSAGE)
    servers = unique_ipv4(dns_servers)
    if not servers:
        raise ValueError(NO_DNS_SERVERS_MESSAGE)

    rules = [
        [IPV4_FILTER, "-P", "OUTPUT", "DROP"],
        [IPV6_FILTER, "-P", "OUTPUT", "DROP"],
        [IPV4_FILTER, "-F", "OUTPUT"],
        [IPV6_FILTER, "-F", "OUTPUT"],
        accept_rule("-o", "lo"),
        accept_rule("-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED"),
    ]
    for server in servers:
        for protocol in ("udp", "tcp"):
            rules.append(accept_rule("-p", protocol, "--dport", str(DNS_PORT), "-d", server))
    for address in addresses:
        rules.append(accept_rule("-p", "tcp", "--dport", str(HTTPS_PORT), "-d", address))
    return rules


def apply(rules: Sequence[List[str]], runner: RuleRunner) -> ApplyResult:
    """Run the rules in order, stopping at the first one that fails.

    Args:
        rules: Rules as argument lists.
        runner: Function that executes one rule and returns its exit code.

    Returns:
        ``ApplyResult`` with exit code ``0`` on success, or the exit code and
        the rule of the first failure.
    """
    for rule in rules:
        code = runner(rule)
        if code:
            return ApplyResult(returncode=code, failed_rule=rule)
    return ApplyResult(returncode=0)


def system_runner(rule: List[str]) -> int:
    """Execute one rule with ``subprocess`` (no shell).

    Args:
        rule: Argument list of the command.

    Returns:
        The exit code, or ``COMMAND_NOT_FOUND_CODE`` if the binary is missing.
    """
    try:
        return subprocess.run(rule, check=False).returncode
    except OSError:
        return COMMAND_NOT_FOUND_CODE


def parse_arguments(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    """Parse the command line.

    Args:
        argv: Arguments without the program name, or ``None`` for ``sys.argv``.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(description="Apply the sandbox allow-list firewall.")
    parser.add_argument("--domains", type=Path, default=DEFAULT_DOMAINS_PATH, help="allowed domain list")
    parser.add_argument("--resolv-conf", type=Path, default=DEFAULT_RESOLV_CONF, help="resolver configuration")
    parser.add_argument("--dry-run", action="store_true", help="print the rules without applying them")
    return parser.parse_args(argv)


def main(
    argv: Optional[Sequence[str]] = None,
    resolver: Optional[Resolver] = None,
    runner: Optional[RuleRunner] = None,
) -> int:
    """Resolve the allowed domains and print or apply the firewall rules.

    Args:
        argv: Command-line arguments, or ``None`` for ``sys.argv``.
        resolver: Name resolver; defaults to ``default_resolver``.
        runner: Rule executor; defaults to ``system_runner``.

    Returns:
        ``0`` on success, the exit code of the first failing rule, or ``1`` if
        the inputs are invalid or no domain resolves.
    """
    options = parse_arguments(argv)
    resolver = resolver or default_resolver
    runner = runner or system_runner
    try:
        domains = load_domains(options.domains)
        dns_servers = parse_dns_servers(options.resolv_conf.read_text(encoding="utf-8"))
        resolution = resolve(domains, resolver)
        rules = build_rules(resolution.ip_map, dns_servers)
    except (OSError, ValueError) as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return 1
    for domain in resolution.unresolved:
        print(UNRESOLVED_NOTICE.format(domain=domain), file=sys.stderr)
    if options.dry_run:
        for rule in rules:
            print(shlex.join(rule))
        return 0
    result = apply(rules, runner)
    if result.failed_rule is not None:
        print(
            RULE_FAILED_MESSAGE.format(code=result.returncode, rule=shlex.join(result.failed_rule)),
            file=sys.stderr,
        )
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
