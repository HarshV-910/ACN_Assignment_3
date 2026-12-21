# Software-Defined Networking — OpenFlow Controller and Congestion-Aware Routing

**COL7524 — Advanced Computer Networks, IIT Delhi | Assignment 3**

This coursework project explores how a software-defined network can separate forwarding decisions from packet forwarding. A Python Ryu controller manages OpenFlow 1.3 rules on virtual Open vSwitch switches in Mininet.

The assignment covers three experiments: reactive versus proactive flow installation, bandwidth-based shortest-path selection, and congestion-aware route selection for new flows.

- [Assignment specification](Assignment3.pdf)
- [Original experiment report](report.pdf)
- [Original run commands](commands.md)

## Architecture

```text
                        Ryu SDN Controller
       +------------------------------------------------+
       | Host learning | Topology graph | Routing costs |
       | Flow decisions | Port statistics | Utilization |
       +------------------------------------------------+
             ^ Packet-In / stats        | Flow-Mod / Packet-Out
             |                          v
                 OpenFlow 1.3 switches (Open vSwitch)
                           |
                        Mininet hosts
```

The controller uses Ryu's event handlers and topology discovery to maintain a directed graph of connected switches. It learns host MAC addresses and attachment ports from incoming packets, computes a forwarding path and installs source/destination MAC-based rules at priority 100. The priority-0 table-miss rule sends unmatched packets to the controller.

One controller file supports four modes through the `SDN_MODE` environment variable.

## Part 1 — Reactive and proactive forwarding

The first topology has five hosts attached to two switches:

```text
h1 --+
h2 --+-- s1 -------- s2 --+-- h4
h3 --+    10 Mbps / 5 ms  +-- h5
```

- **Reactive:** an unmatched packet triggers Packet-In. Once endpoints are known, the controller computes a path and sends Flow-Mod messages to install forwarding rules.
- **Proactive:** after learning host attachments, the controller installs paths for all ordered pairs of known hosts, instead of waiting for each pair's test traffic. It tracks installed pairs to avoid repeated rule installation. It does not preconfigure unknown hosts before discovery.

Both approaches forward subsequent matching packets directly in the switch data plane. Reactive installation uses rules on demand but can add first-packet delay; proactive installation trades flow-table space for less controller work during subsequent traffic.

### Recorded experiment results

| Measurement | Reactive | Proactive |
| --- | ---: | ---: |
| Connectivity | 20/20 | 20/20 |
| h1 → h5 average RTT | 14.273 ms | 10.860 ms |
| TCP throughput | 9.53 Mbps | 9.53 Mbps |
| s1 table-miss packets | 93 | 65 |

The original report records these measurements, showing lower RTT and fewer table-miss packets for proactive forwarding in that particular experiment.

## Part 2 — Static bandwidth-based path selection

The second topology has four switches connected in a ring, with one host attached to each switch.

```text
          2 Mbps / 20 ms
      s1 ---------------- s2
      |                    |
      |                    | 2 Mbps / 10 ms
      |                    |
      s4 ---------------- s3
          1 Mbps / 20 ms

s4 — s1: 1 Mbps / 15 ms
h1–h4 attach to s1–s4 respectively.
```

### Routing algorithm

1. Discover switches and links using Ryu's topology API.
2. Store directed edges with each source switch's egress port and configured link bandwidth.
3. Assign each edge a weight equal to inverse bandwidth: `cost = 1 / bandwidth_mbps`.
4. Compute the lowest-cost path using the weighted shortest-path algorithm in NetworkX (Dijkstra-based for these positive weights).
5. Install an OpenFlow output rule along every switch in the selected path.

For h1 to h3, the two possible routes are:

| Route | Cost |
| --- | ---: |
| s1 → s2 → s3 | 1/2 + 1/2 = 1 |
| s1 → s4 → s3 | 1/1 + 1/1 = 2 |

The original configuration selects s1 → s2 → s3. In the report's metric-change test, temporarily reducing the controller-side s1–s2 bandwidth value from 2 to 0.1 increased the upper-path cost to 10.5, so the controller selected s1 → s4 → s3. The original baseline measured 12/12 connectivity, 60.985 ms average RTT and 1.63 Mbps TCP throughput for h1 → h3.

The bandwidth map is configured in the controller; link delays are emulated by Mininet but are not used in the route cost. The temporary metric modification was an original experiment, not the committed default configuration.

## Part 3 — Congestion-aware routing

The controller extends the static cost model using periodic OpenFlow port-statistics requests. A Ryu monitoring green thread polls connected switches and refreshes topology information every five seconds.

For each inter-switch egress port, it stores the previous total of transmitted and received bytes and its timestamp. The next reply is used to estimate utilization:

```text
delta_bytes = current_total_bytes - previous_total_bytes
utilization = (8 * delta_bytes) / (elapsed_seconds * link_capacity_bps)
```

The controller uses a congestion threshold of **70%**. With utilization represented as a fraction:

- Below the threshold: use `1 / bandwidth_mbps`.
- At or above the threshold: use `1000 + utilization`.

The high penalty makes a congested edge less attractive to the weighted shortest-path algorithm. Updated weights influence later path computations when new forwarding decisions are needed.

### Recorded congestion experiment

Background traffic from h1 to h2 saturated the s1–s2 link. A fresh h1 → h3 flow was initiated after removing its previous MAC-pair forwarding rules.

| Metric | Static | Congestion-aware |
| --- | ---: | ---: |
| Selected path | s1 → s2 → s3 | s1 → s4 → s3 |
| Average RTT | 4629.397 ms | 77.126 ms |
| Packet loss | 0% | 0% |
| s1–s2 utilization | ~100% | ~100% |

The observed RTT decreased by approximately 98.3% in this short, three-packet test. This is a result from the recorded scenario, not a general latency or throughput guarantee.

### Data structures

| Structure | Use |
| --- | --- |
| `networkx.DiGraph` | Directed switch topology; edge attributes store port, bandwidth and route cost. |
| `dict: datapath_id -> datapath` | Connected OpenFlow switches for sending Flow-Mod and statistics messages. |
| `dict: MAC -> (switch_id, port)` | Learned host attachment points used as routing endpoints. |
| `defaultdict(dict)` | Per-switch MAC-to-port learning table. |
| `dict: frozenset({switch1, switch2}) -> bandwidth` | Undirected configured bandwidth lookup for the ring. |
| `set: (source_MAC, destination_MAC)` | Tracks successfully installed proactive host pairs and avoids duplicate installations. |
| `dict: (switch_id, port) -> (total_bytes, timestamp)` | Previous port-statistics samples for computing utilization. |
| `dict: (switch_id, port) -> utilization` | Latest congestion estimate for each monitored port. |
| `list` of switch IDs | Ordered shortest path used to install per-hop forwarding rules. |

The controller uses graph algorithms rather than enumerating all possible routes. It relies on NetworkX for weighted shortest paths, while Ryu handles event dispatch, OpenFlow message parsing and communication with switches.

## File organization

| File | Purpose |
| --- | --- |
| `sdn_controller.py` | All four modes: event handling, switch discovery, learning host locations, weighted route selection, flow installation and port monitoring. |
| `p1_topo.py` | Reference two-switch, five-host topology for reactive/proactive experiments. |
| `p3_topo.py` | Reference four-switch ring with bandwidth and delay settings for the routing experiments. |
| `requirements.txt` | Pinned Python dependencies including Ryu, NetworkX, eventlet and greenlet. |
| `commands.md` | Original terminal commands for the Mininet experiments. |
| `Assignment3.pdf` | Original coursework specification and requirements. |
| `report.pdf` | Design explanation, observed flow-table/path evidence, results and limitations. |

Important controller methods:

| Method | Responsibility |
| --- | --- |
| `_refresh_topology()` | Reconstruct the directed graph from discovered switches and links. |
| `_switch_features()`, `_add_flow()` | Install table-miss and forwarding rules. |
| `_packet_in()` | Learn host attachment, choose/install rules and forward unmatched packets. |
| `_edge_cost()`, `_path()` | Calculate static/congestion cost and find shortest paths. |
| `_install_path()`, `_install_known_pairs()` | Send the per-switch rules for one host pair or all known pairs. |
| `_monitor()`, `_port_stats_reply()` | Poll port statistics and estimate utilization. |

## Run locally on Linux

The original experiments used Mininet, Open vSwitch, OpenFlow 1.3 and Ryu. Python dependencies are in `requirements.txt`; Mininet, Open vSwitch and iperf need to be installed as Linux system tools. Use a Python/Ryu-compatible environment (the repository includes files generated with Python 3.10).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export EVENTLET_NO_GREENDNS=yes
```

Clean up old Mininet instances with `sudo mn -c` before each experiment. Open two terminals in the cloned repository; the topology expects a controller listening on 127.0.0.1:6633.

### Part 1

Terminal 1 (controller):

```bash
source .venv/bin/activate
export EVENTLET_NO_GREENDNS=yes
SDN_MODE=reactive ryu-manager --observe-links sdn_controller.py
```

Terminal 2 (topology):

```bash
sudo python3 p1_topo.py
```

Mininet CLI:

```text
pingall
h1 ping -c 4 h5
sh ovs-ofctl -O OpenFlow13 dump-flows s1
sh ovs-ofctl -O OpenFlow13 dump-flows s2
h5 iperf -s &
h1 iperf -c h5 -t 10
```

Repeat with a fresh topology and `SDN_MODE=proactive` (after host discovery) to compare RTT, throughput and table-miss counters.

### Parts 2 and 3

Use the same controller startup with `SDN_MODE=static` or `SDN_MODE=congestion`, and start the ring topology in the other terminal:

```bash
sudo python3 p3_topo.py
```

For static path selection, use `pingall` and `h1 ping -c 4 h3`; inspect the selected path in Ryu's log and OpenFlow output ports in the switch flow tables.

For the congestion experiment, start background traffic in the Mininet CLI:

```text
h2 iperf -s &
h1 iperf -c h2 -t 120 &
```

Wait for multiple monitoring intervals so link utilization updates. If h1–h3 has already communicated, remove that MAC pair's priority-100 rules in both directions from the emulated switches before testing the fresh flow:

```text
sh for s in s1 s2 s3 s4; do ovs-ofctl -O OpenFlow13 --strict del-flows "$s" "priority=100,dl_src=00:00:00:00:00:01,dl_dst=00:00:00:00:00:03"; ovs-ofctl -O OpenFlow13 --strict del-flows "$s" "priority=100,dl_src=00:00:00:00:00:03,dl_dst=00:00:00:00:00:01"; done
h1 ping -c 3 h3
sh ovs-ofctl -O OpenFlow13 dump-flows s1
```

These MAC addresses match the supplied topology's automatic host MAC assignment. Compare the controller path logs and RTT for both static and congestion modes, starting each with a fresh Mininet instance. Exit Mininet and stop Ryu before starting the next experiment.

## Limitations

- The congestion mode selects alternative paths for new forwarding decisions; it does not migrate already installed flows automatically.
- Periodic polling introduces delay before congestion is reflected in the graph.
- Utilization is estimated from combined transmit/receive counters and a configured capacity, not an exact per-direction queue measurement.
- The threshold and high penalty are simple heuristic choices; hysteresis or smoothed utilization could improve stability.
- The controller implements MAC-based forwarding and basic unknown-destination flooding, not a production loop-prevention or fast-failover mechanism.
- Experiment values are taken from the original coursework report and depend on the topology and traffic scenario.
