###############################################################
# Copyright 2026 Lawrence Livermore National Security, LLC
# (c.f. AUTHORS, NOTICE.LLNS, COPYING)
#
# This file is part of the Flux resource manager framework.
# For details, see https://github.com/flux-framework.
#
# SPDX-License-Identifier: LGPL-3.0
###############################################################

"""Restrict queue access based on the submitting host."""

import errno
import platform
import socket

from flux.hostlist import Hostlist
from flux.job.validator import ValidatorPlugin


def _hostnames():
    names = []
    for name in (platform.node(), socket.gethostname()):
        if name:
            names.append(name)
            names.append(name.split(".", 1)[0])
    return list(dict.fromkeys(names))


def _matching_hosts(config):
    matches = []
    for hosts, values in config.items():
        try:
            if any(name in Hostlist(hosts) for name in _hostnames()):
                matches.append(values)
        except (TypeError, ValueError):
            raise ValueError(f"invalid hostlist '{hosts}'")
    return matches


def _parse_host_values(values, key):
    result = {}
    for item in values or []:
        host, sep, value = item.partition(":")
        if not sep or not host or not value:
            raise ValueError(f"invalid --{key} argument '{item}'")
        result.setdefault(host, {"allow": [], "deny": []})
        result[host][key].extend(
            queue for queue in value.split(",") if queue
        )
    return result


class Validator(ValidatorPlugin):
    def __init__(self, parser):
        parser.add_argument(
            "--queue-allow",
            action="append",
            metavar="HOST:QUEUE,...",
            help="allow selected queues on a host",
        )
        parser.add_argument(
            "--queue-deny",
            action="append",
            metavar="HOST:QUEUE,...",
            help="deny selected queues on a host",
        )
        super().__init__(parser)
        self.config = {}

    def configure(self, args):
        self.config = {}
        for base in (
            "ingest.validator.queue-access",
            "ingest.validator.queue_access",
            "ingest.validator.queue-override",
            "ingest.validator.queue_override",
        ):
            value = self.flux.conf_get(base, {})
            if isinstance(value, dict):
                self.config.update(value)

        for host, values in _parse_host_values(args.queue_allow, "allow").items():
            entry = self.config.setdefault(host, {"allow": [], "deny": []})
            if not isinstance(entry, dict):
                entry = self.config[host] = {"allow": [], "deny": []}
            entry["allow"].extend(values["allow"])
        for host, values in _parse_host_values(args.queue_deny, "deny").items():
            entry = self.config.setdefault(host, {"allow": [], "deny": []})
            if not isinstance(entry, dict):
                entry = self.config[host] = {"allow": [], "deny": []}
            entry["deny"].extend(values["deny"])

    def validate(self, args):
        queue = args.jobspec.get("attributes", {}).get("system", {}).get("queue")
        if not queue:
            return

        hostname = socket.gethostname()
        for values in _matching_hosts(self.config):
            if isinstance(values, list):
                allowed = values
                denied = []
            elif isinstance(values, dict):
                allowed = values.get("allow", [])
                denied = values.get("deny", [])
            else:
                continue

            if queue in denied:
                return (
                    errno.EPERM,
                    f"queue '{queue}' is not allowed on host '{hostname}'",
                )
            if allowed and queue not in allowed:
                return (
                    errno.EPERM,
                    f"queue '{queue}' is not allowed on host '{hostname}'",
                )
