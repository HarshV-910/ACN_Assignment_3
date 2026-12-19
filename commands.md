cd /home/harsh/Downloads/ACN/ACN_assignment_3
source .venv/bin/activate

---------------------------------
part 1
---------------------------------

### Terminal 2 first

```bash
cd /home/harsh/Downloads/ACN/ACN_assignment_3
sudo mn -c
```

### Terminal 1

```bash
cd /home/harsh/Downloads/ACN/ACN_assignment_3
source .venv/bin/activate
export EVENTLET_NO_GREENDNS=yes
SDN_MODE=reactive ryu-manager sdn_controller.py
```

### Terminal 2

```bash
cd /home/harsh/Downloads/ACN/ACN_assignment_3
sudo python3 p1_topo.py
```

Inside Mininet:

```text
pingall
h1 ping -c 4 h4
sh ovs-ofctl -O OpenFlow13 dump-flows s1
sh ovs-ofctl -O OpenFlow13 dump-flows s2
```
---------------------------------
part 2
---------------------------------

### Terminal 2 first

```bash
cd /home/harsh/Downloads/ACN/ACN_assignment_3
sudo mn -c
```

### Terminal 1

```bash
cd /home/harsh/Downloads/ACN/ACN_assignment_3
source .venv/bin/activate
export EVENTLET_NO_GREENDNS=yes
SDN_MODE=static ryu-manager --observe-links sdn_controller.py
```

### Terminal 2

```bash
cd /home/harsh/Downloads/ACN/ACN_assignment_3
sudo python3 p3_topo.py
```

Inside Mininet:

```text
pingall
h1 ping -c 4 h3
h1 ping -c 4 h4
```
---------------------------------
part 3
---------------------------------

### Terminal 2 first

```bash
cd /home/harsh/Downloads/ACN/ACN_assignment_3
sudo mn -c
```

### Terminal 1

```bash
cd /home/harsh/Downloads/ACN/ACN_assignment_3
source .venv/bin/activate
export EVENTLET_NO_GREENDNS=yes
SDN_MODE=congestion ryu-manager --observe-links sdn_controller.py
```

### Terminal 2

```bash
cd /home/harsh/Downloads/ACN/ACN_assignment_3
sudo python3 p3_topo.py
```

Inside Mininet:

```text
pingall
h3 iperf -s &
h4 iperf -s &
h1 iperf -c h3 -t 120 &
h2 iperf -c h4 -t 120 &
```

wait 10-15 second and run

```text
h1 ping -c 10 h4
```

now check flow table

```text
sh ovs-ofctl -O OpenFlow13 dump-flows s1
sh ovs-ofctl -O OpenFlow13 dump-flows s2
sh ovs-ofctl -O OpenFlow13 dump-flows s3
sh ovs-ofctl -O OpenFlow13 dump-flows s4
exit
```

### **the congestion threshold is 70%**
