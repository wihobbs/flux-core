###############################################################
# Copyright 2026 Lawrence Livermore National Security, LLC
# (c.f. AUTHORS, NOTICE.LLNS, COPYING)
#
# This file is part of the Flux resource manager framework.
# For details, see https://github.com/flux-framework.
#
# SPDX-License-Identifier: LGPL-3.0
###############################################################

"""Override jobspec defaults based on the submitting host."""

import platform
import socket

from flux.hostlist import Hostlist
from flux.job.frobnicator import FrobnicatorPlugin
from flux.util import parse_fsd


def _hostnames():
    names = []
    for name in (platform.node(), socket.gethostname()):
        if name:
            names.append(name)
            names.append(name.split(".", 1)[0])
    return list(dict.fromkeys(names))


def _match_host(config):
    for hosts, values in config.items():
        try:
            if any(name in Hostlist(hosts) for name in _hostnames()):
                return values
        except (TypeError, ValueError):
            raise ValueError(f"invalid hostlist '{hosts}'")
    return {}


def _parse_host_values(values, key):
    result = {}
    for item in values or []:
        host, sep, value = item.partition(":")
        if not sep or not host or not value:
            raise ValueError(f"invalid --override-{key} argument '{item}'")
        result.setdefault(host, {})[key] = value
    return result


def _merge_config(config, updates):
    for host, values in updates.items():
        config.setdefault(host, {}).update(values)


class Frobnicator(FrobnicatorPlugin):
    def __init__(self, parser):
        parser.add_argument(
            "--override-queue",
            action="append",
            metavar="HOST:QUEUE",
            help="override the default queue for a host",
        )
        parser.add_argument(
            "--override-duration",
            action="append",
            metavar="HOST:DURATION",
            help="override the default duration for a host",
        )
        super().__init__(parser)
        self.config = {}
        self.defaults = {}
        self.queues = {}

    def configure(self, args, config):
        self.config = {}
        self.defaults = (
            config.get("policy", {}).get("jobspec", {}).get("defaults", {}).get(
                "system", {}
            )
        )
        self.queues = config.get("queues", {})
        for base in (
            "ingest.frobnicator.override-defaults",
            "ingest.frobnicator.override_defaults",
        ):
            value = config
            try:
                for component in base.split("."):
                    value = value[component]
                if isinstance(value, dict):
                    self.config.update(value)
            except (KeyError, TypeError):
                pass

        _merge_config(
            self.config, _parse_host_values(args.override_queue, "queue")
        )
        _merge_config(
            self.config, _parse_host_values(args.override_duration, "duration")
        )

    def frob(self, jobspec, user, urgency, flags):
        values = _match_host(self.config)
        if not values:
            return
        original_queue = jobspec.queue
        default_queue = self.defaults.get("queue")
        if "queue" in values and (
            not original_queue or original_queue == default_queue
        ):
            jobspec.queue = values["queue"]
        if "duration" in values:
            system = jobspec.attributes.setdefault("system", {})
            duration = system.get("duration", 0)
            default_duration = self.defaults.get("duration", 0)
            queue = original_queue or default_queue
            queue_defaults = (
                self.queues.get(queue, {})
                .get("policy", {})
                .get("jobspec", {})
                .get("defaults", {})
                .get("system", {})
            )
            default_duration = queue_defaults.get("duration", default_duration)
            if isinstance(default_duration, str):
                default_duration = parse_fsd(default_duration)
            if duration == 0 or duration == default_duration:
                jobspec.duration = values["duration"]
