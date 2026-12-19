#!/usr/bin/env python3
"""Ryu controller used for all three assignment experiments.

Run one mode at a time:

    SDN_MODE=reactive ryu-manager sdn_controller.py
    SDN_MODE=proactive ryu-manager sdn_controller.py
    SDN_MODE=static ryu-manager sdn_controller.py
    SDN_MODE=congestion ryu-manager sdn_controller.py

The mode is read from the environment so that the same source file can be
used with the three supplied Mininet topologies.
"""

import os
import time
from collections import defaultdict

import networkx as nx
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import (
    CONFIG_DISPATCHER,
    DEAD_DISPATCHER,
    MAIN_DISPATCHER,
    set_ev_cls,
)
from ryu.lib import hub
from ryu.lib.packet import ethernet, ether_types, packet
from ryu.ofproto import ofproto_v1_3
from ryu.topology import event
from ryu.topology.api import get_link, get_switch


class AssignmentController(app_manager.RyuApp):
    """Learning switch with static and congestion-aware shortest paths."""

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    DISCOVERY_INTERVAL = 5
    UTILIZATION_THRESHOLD = 0.70

    # These are the bandwidths in p3_topo.py.  The p1 link is handled below.
    LINK_BANDWIDTH_MBPS = {
        frozenset(("s1", "s2")): 2,
        frozenset(("s2", "s3")): 2,
        frozenset(("s3", "s4")): 1,
        frozenset(("s4", "s1")): 1,
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.mode = os.environ.get("SDN_MODE", "reactive").lower()
        valid_modes = {"reactive", "proactive", "static", "congestion"}
        if self.mode not in valid_modes:
            raise ValueError(f"SDN_MODE must be one of {sorted(valid_modes)}")

        self.datapaths = {}
        self.graph = nx.DiGraph()
        self.hosts = {}
        self.mac_to_port = defaultdict(dict)
        self.installed_pairs = set()
        self.port_samples = {}
        self.port_utilization = {}
        self.monitor_thread = hub.spawn(self._monitor)

        self.logger.info("Starting assignment controller in %s mode", self.mode)

    @staticmethod
    def _switch_name(dpid):
        return f"s{dpid}"

    def _bandwidth(self, src, dst):
        names = frozenset((self._switch_name(src), self._switch_name(dst)))
        return self.LINK_BANDWIDTH_MBPS.get(names, 10)

    @set_ev_cls(
        ofp_event.EventOFPStateChange,
        [MAIN_DISPATCHER, CONFIG_DISPATCHER, DEAD_DISPATCHER],
    )
    def _state_change(self, ev):
        datapath = ev.datapath
        if ev.state == MAIN_DISPATCHER:
            self.datapaths[datapath.id] = datapath
        elif ev.state == DEAD_DISPATCHER:
            self.datapaths.pop(datapath.id, None)

    @set_ev_cls(event.EventSwitchEnter)
    def _switch_enter(self, ev):
        self._refresh_topology()

    @set_ev_cls(event.EventLinkAdd)
    def _link_add(self, ev):
        self._refresh_topology()

    def _refresh_topology(self):
        """Build a directed switch graph from Ryu's topology view."""
        graph = nx.DiGraph()
        for switch in get_switch(self, None):
            graph.add_node(switch.dp.id)
            self.datapaths[switch.dp.id] = switch.dp

        for link in get_link(self, None):
            src = link.src.dpid
            dst = link.dst.dpid
            graph.add_edge(
                src,
                dst,
                port=link.src.port_no,
                bandwidth=self._bandwidth(src, dst),
            )
        self.graph = graph
        self.logger.info("Discovered switch graph: %s", list(graph.edges()))

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def _switch_features(self, ev):
        datapath = ev.msg.datapath
        self.datapaths[datapath.id] = datapath
        parser = datapath.ofproto_parser
        ofproto = datapath.ofproto
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER,
                                           ofproto.OFPCML_NO_BUFFER)]
        self._add_flow(datapath, 0, match, actions)

    def _add_flow(self, datapath, priority, match, actions, buffer_id=None):
        parser = datapath.ofproto_parser
        kwargs = {
            "datapath": datapath,
            "priority": priority,
            "match": match,
            "instructions": [
                parser.OFPInstructionActions(
                    datapath.ofproto.OFPIT_APPLY_ACTIONS, actions
                )
            ],
        }
        if buffer_id is not None:
            kwargs["buffer_id"] = buffer_id
        datapath.send_msg(parser.OFPFlowMod(**kwargs))

    def _edge_cost(self, src, dst):
        edge = self.graph[src][dst]
        if self.mode == "congestion":
            utilization = self.port_utilization.get((src, edge["port"]), 0.0)
            if utilization >= self.UTILIZATION_THRESHOLD:
                return 1000.0 + utilization
        return 1.0 / edge["bandwidth"]

    def _is_switch_port(self, dpid, port_no):
        return any(
            data["port"] == port_no
            for _, _, data in self.graph.out_edges(dpid, data=True)
        )

    def _path(self, src, dst):
        for u, v in self.graph.edges:
            self.graph[u][v]["weight"] = self._edge_cost(u, v)
        try:
            return nx.shortest_path(self.graph, src, dst, weight="weight")
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None

    def _install_path(self, src_mac, dst_mac):
        source = self.hosts.get(src_mac)
        destination = self.hosts.get(dst_mac)
        if source is None or destination is None:
            return None

        src_switch, src_port = source
        dst_switch, dst_port = destination
        path = self._path(src_switch, dst_switch)
        if path is None:
            return None

        for index, switch in enumerate(path):
            datapath = self.datapaths.get(switch)
            if datapath is None:
                return None
            in_port = src_port if index == 0 else self.graph[path[index - 1]][switch]["port"]
            out_port = (
                dst_port
                if index == len(path) - 1
                else self.graph[switch][path[index + 1]]["port"]
            )
            match = datapath.ofproto_parser.OFPMatch(
                eth_src=src_mac, eth_dst=dst_mac
            )
            actions = [datapath.ofproto_parser.OFPActionOutput(out_port)]
            self._add_flow(datapath, 100, match, actions)

        self.logger.info(
            "Selected path %s -> %s: %s", src_mac, dst_mac, path
        )
        return path

    def _install_known_pairs(self):
        macs = list(self.hosts)
        for src_mac in macs:
            for dst_mac in macs:
                if src_mac == dst_mac:
                    continue
                pair = (src_mac, dst_mac)
                if pair not in self.installed_pairs:
                    if self._install_path(src_mac, dst_mac) is not None:
                        self.installed_pairs.add(pair)

    def _send_packet(self, msg, out_port):
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        actions = [parser.OFPActionOutput(out_port)]
        data = None if msg.buffer_id != ofproto.OFP_NO_BUFFER else msg.data
        packet_out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=msg.buffer_id,
            in_port=msg.match["in_port"],
            actions=actions,
            data=data,
        )
        datapath.send_msg(packet_out)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        dpid = datapath.id
        in_port = msg.match["in_port"]
        parsed_packet = packet.Packet(msg.data)
        eth = parsed_packet.get_protocol(ethernet.ethernet)
        if eth is None:
            return
        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return
        src_mac = eth.src
        dst_mac = eth.dst

        from_switch = self._is_switch_port(dpid, in_port)
        if not from_switch:
            self.mac_to_port[dpid][src_mac] = in_port
            previous = self.hosts.get(src_mac)
            self.hosts[src_mac] = (dpid, in_port)
            if previous != (dpid, in_port):
                self.installed_pairs.clear()

        if self.mode == "proactive":
            self._install_known_pairs()
        elif dst_mac in self.hosts:
            self._install_path(src_mac, dst_mac)

        destination = self.hosts.get(dst_mac)
        if destination and destination[0] == dpid:
            self._send_packet(msg, destination[1])
        elif destination and self._path(dpid, destination[0]):
            edge_path = self._path(dpid, destination[0])
            self._send_packet(msg, self.graph[edge_path[0]][edge_path[1]]["port"])
        else:
            self._send_packet(msg, datapath.ofproto.OFPP_FLOOD)

    def _monitor(self):
        while True:
            for datapath in list(self.datapaths.values()):
                parser = datapath.ofproto_parser
                request = parser.OFPPortStatsRequest(datapath, 0, datapath.ofproto.OFPP_ANY)
                datapath.send_msg(request)
            self._refresh_topology()
            hub.sleep(self.DISCOVERY_INTERVAL)

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def _port_stats_reply(self, ev):
        now = time.monotonic()
        dpid = ev.msg.datapath.id
        for stat in ev.msg.body:
            key = (dpid, stat.port_no)
            total_bytes = stat.tx_bytes + stat.rx_bytes
            previous = self.port_samples.get(key)
            self.port_samples[key] = (total_bytes, now)
            if previous is None:
                continue
            old_bytes, old_time = previous
            elapsed = now - old_time
            if elapsed <= 0:
                continue
            edge = next(
                (
                    (src, dst)
                    for src, dst, data in self.graph.edges(data=True)
                    if src == dpid and data["port"] == stat.port_no
                ),
                None,
            )
            if edge:
                capacity = self.graph[edge[0]][edge[1]]["bandwidth"] * 1_000_000
                self.port_utilization[key] = max(
                    0.0, (total_bytes - old_bytes) * 8 / elapsed / capacity
                )
                self.logger.info(
                    "Link %s-%s utilization %.1f%%",
                    edge[0],
                    edge[1],
                    self.port_utilization[key] * 100,
                )
