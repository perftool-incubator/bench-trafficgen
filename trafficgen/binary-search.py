#!/usr/bin/python3 -u

from __future__ import print_function

from trex_tg_lib import *
from tg_lib import *
import sys, getopt
import argparse
import subprocess
import re
import time
import json
import string
import threading
import select
import signal
import copy
import random
import os
import os.path
import lzma
# from decimal import *

class t_global(object):
     args=None;
     bs_logger_queue = deque()
     trafficgen_dir = os.path.dirname(__file__)

def bs_logger_cleanup(notifier, thread):
     notifier.set()
     thread.join()
     return(0)

def bs_logger(msg, bso = True, prefix = ""):
     t_global.bs_logger_queue.append({ 'timestamp': time.time(),
                                       'message':   str(msg),
                                       'bso':       bso,
                                       'prefix':    prefix })
     return(0)

def write_resolved_traffic_profile(profile, output_dir, filename, log_function = print):
     resolved_path = "%s/%s" % (output_dir, filename)
     try:
          streams_only = { 'streams': profile['streams'] }
          with open(resolved_path, 'w') as fp:
               json.dump(streams_only, fp, indent=4, separators=(',', ': '), sort_keys=False, default=not_json_serializable)
          log_function("Wrote resolved traffic profile to %s" % (resolved_path))
     except:
          log_function("WARNING: Could not write resolved traffic profile to %s: %s" % (resolved_path, traceback.format_exc()))

def file_open(filename, mode):
     fp = None

     if t_global.args.compress_files:
          filename += ".xz"

     path = "%s/%s" % (t_global.args.output_dir, filename)

     if t_global.args.compress_files:
          fp = lzma.open(path, mode + "t")
     else:
          fp = open(path, mode + "t")

     return (filename, fp)

def bs_logger_worker(log, thread_exit):
     while not thread_exit.is_set() or len(t_global.bs_logger_queue):
          try:
               bs_log_entry = t_global.bs_logger_queue.popleft()

               bs_log_entry_time = format_timestamp(bs_log_entry['timestamp'])
               bs_log_entry_prefix = ""
               if bs_log_entry['bso']:
                    bs_log_entry_prefix = "[BSO]"
               if len(bs_log_entry['prefix']):
                    bs_log_entry_prefix = "[%s]" % (bs_log_entry['prefix'])
               for bs_log_entry_line in bs_log_entry['message'].split('\n'):
                    print("[%s]%s %s" % (bs_log_entry_time, bs_log_entry_prefix, bs_log_entry_line))

               bs_log_entry['timestamp'] = bs_log_entry['timestamp'] * 1000
               log.append(bs_log_entry)
          except IndexError:
               if not thread_exit.is_set():
                    time.sleep(1)

     return(0)

def sigint_handler(signal, frame):
     bs_logger('binary-search.py: CTRL+C detected and ignored')

def process_options ():
    parser = argparse.ArgumentParser(usage=""" 
    Conduct a binary search to find the maximum packet rate within acceptable loss percent
    """);

    parser.add_argument('--output-dir',
                        dest='output_dir',
                        help='Directory where the output should be stored',
                        default="./"
                        )
    parser.add_argument('--frame-size', 
                        dest='frame_size',
                        help='L2 frame size in bytes or IMIX',
                        default="64"
                        )
    parser.add_argument('--num-flows', 
                        dest='num_flows',
                        help='number of unique network flows',
                        default=1024,
                        type = int,
                        )
    parser.add_argument('--use-src-ip-flows', 
                        dest='use_src_ip_flows',
                        help='implement flows by source IP',
                        default=1,
                        type = int,
                        )
    parser.add_argument('--use-dst-ip-flows', 
                        dest='use_dst_ip_flows',
                        help='implement flows by destination IP',
                        default=1,
                        type = int,
                        )
    parser.add_argument('--use-src-mac-flows', 
                        dest='use_src_mac_flows',
                        help='implement flows by source MAC',
                        default=1,
                        type = int,
                        )
    parser.add_argument('--use-dst-mac-flows', 
                        dest='use_dst_mac_flows',
                        help='implement flows by destination MAC',
                        default=1,
                        type = int,
                        )
    parser.add_argument('--use-src-port-flows',
                        dest='use_src_port_flows',
                        help='implement flows by source port',
                        default=0,
                        type = int,
                        )
    parser.add_argument('--use-dst-port-flows',
                        dest='use_dst_port_flows',
                        help='implement flows by destination port',
                        default=0,
                        type = int,
                        )
    parser.add_argument('--use-protocol-flows',
                        dest='use_protocol_flows',
                        help='implement flows by IP protocol',
                        default=0,
                        type = int,
                        )
    parser.add_argument('--use-encap-src-ip-flows', 
                        dest='use_encap_src_ip_flows',
                        help='implement flows by source IP in the encapsulated packet',
                        default=0,
                        type = int,
                        )
    parser.add_argument('--use-encap-dst-ip-flows', 
                        dest='use_encap_dst_ip_flows',
                        help='implement flows by destination IP in the encapsulated packet',
                        default=0,
                        type = int,
                        )
    parser.add_argument('--use-encap-src-mac-flows', 
                        dest="use_encap_src_mac_flows",
                        help='implement flows by source MAC in the encapsulated packet',
                        default=0,
                        type = int,
                        )
    parser.add_argument('--use-encap-dst-mac-flows', 
                        dest="use_encap_dst_mac_flows",
                        help='implement flows by destination MAC in the encapsulated packet',
                        default=0,
                        type = int,
                        )
    parser.add_argument('--one-shot', 
                        dest='one_shot',
                        help='0 = run regular binary seach, 1 = run single trial',
                        default=0,
                        type = int,
                        )
    parser.add_argument('--traffic-direction',
                        dest='traffic_direction',
                        help='What direction is the traffic flow?',
                        default = 'bidirectional',
                        choices = ['bidirectional', 'unidirectional', 'revunidirectional']
                        )
    parser.add_argument('--validation-runtime', 
                        dest='validation_runtime',
                        help='trial period in seconds during final validation',
                        default=30,
                        type = int,
                        )
    parser.add_argument('--search-runtime', 
                        dest='search_runtime',
                        help='trial period in seconds during binary search',
                        default=30,
                        type = int,
                        )
    parser.add_argument('--uniform-trial-runtime',
                        dest='uniform_trial_runtime',
                        help='When set, use this duration for ALL trial phases (search and '
                             'validation). Eliminates duration-based bias between search '
                             'and validation trials. Default 0 = disabled (use separate '
                             'search-runtime and validation-runtime).',
                        default=0,
                        type = int,
                        )
    parser.add_argument('--sniff-runtime',
                        dest='sniff_runtime',
                        help='trial period in seconds during sniff search',
                        default = 0,
                        type = int,
                        )
    parser.add_argument('--rate', 
                        dest='rate',
                        help='rate per device',
                        default = 0.0,
                        type = float
                        )
    parser.add_argument('--min-rate',
                        dest='min_rate',
                        help='minimum rate per device',
                        default = 0.0,
                        type = float
                        )
    parser.add_argument('--rate-unit',
                        dest='rate_unit',
                        help='rate unit per device; use cps-mult or cps for trex-astf',
                        default = "mpps",
                        choices = [ '%', 'mpps', 'cps-mult', 'cps' ]
                        )
    parser.add_argument('--packet-protocol',
                        dest='packet_protocol',
                        help='IP protocol to use when constructing packets',
                        default = "UDP",
                        choices = [ 'UDP', 'TCP' ]
                        )
    parser.add_argument('--rate-tolerance',
                        dest='rate_tolerance',
                        help='percentage that TX rate is allowed to vary from requested rate and still be considered valid',
                        default = 5,
                        type = float
                        )
    parser.add_argument('--duplicate-packet-failure',
                        dest='duplicate_packet_failure_mode',
                        help='What to do when a duplicate packet failure is encountered',
                        default = 'quit',
                        choices = [ 'fail', 'quit', 'retry-to-fail', 'retry-to-quit' ]
                        )
    parser.add_argument('--rate-tolerance-failure',
                        dest='rate_tolerance_failure',
                        help='What to do when a rate tolerance failure is encountered',
                        default = 'quit',
                        choices = [ 'fail', 'quit' ]
                        )
    parser.add_argument('--runtime-tolerance',
                        dest='runtime_tolerance',
                        help='percentage that runtime is allowed to vary from requested runtime and still be considered valid',
                        default = 5,
                        type = float
                        )
    parser.add_argument('--negative-packet-loss',
                        dest='negative_packet_loss_mode',
                        help='What to do when negative packet loss is encountered',
                        default = 'quit',
                        choices = [ 'fail', 'quit', 'retry-to-fail', 'retry-to-quit' ]
                        )
    parser.add_argument('--search-granularity',
                        dest='search_granularity',
                        help='the binary search will stop once the percent throughput difference between the most recent passing and failing trial is lower than this',
                        default = 0.1,
                        type = float
                        )
    parser.add_argument('--max-loss-pct', 
                        dest='max_loss_pct',
                        help='maximum percentage of packet loss',
                        default=0.002,
                        type = float
                        )
    parser.add_argument('--src-ports',
                        dest='src_ports',
                        help='comma separated list of source ports, 1 per device',
                        default=""
                        )
    parser.add_argument('--dst-ports',
                        dest='dst_ports',
                        help='comma separated list of destination ports, 1 per device',
                        default=""
                        )
    parser.add_argument('--dst-macs', 
                        dest='dst_macs',
                        help='comma separated list of destination MACs, 1 per device',
                        default=""
                        )
    parser.add_argument('--src-macs', 
                        dest='src_macs',
                        help='comma separated list of src MACs, 1 per device',
                        default=""
                        )
    parser.add_argument('--encap-dst-macs', 
                        dest='encap_dst_macs',
                        help='comma separated list of destination MACs for encapulsated network, 1 per device',
                        default=""
                        )
    parser.add_argument('--encap-src-macs', 
                        dest='encap_src_macs',
                        help='comma separated list of src MACs for encapulsated network, 1 per device',
                        default=""
                        )
    parser.add_argument('--dst-ips', 
                        dest='dst_ips',
                        help='comma separated list of destination IPs 1 per device',
                        default=""
                        )
    parser.add_argument('--src-ips', 
                        dest='src_ips',
                        help='comma separated list of src IPs, 1 per device',
                        default=""
                        )
    parser.add_argument('--vxlan-ids', 
                        dest='vxlan_ids',
                        help='comma separated list of VxLAN IDs, 1 per device',
                        default=""
                        )
    parser.add_argument('--vlan-ids', 
                        dest='vlan_ids',
                        help='comma separated list of VLAN IDs, 1 per device',
                        default=""
                        )
    parser.add_argument('--encap-dst-ips', 
                        dest='encap_dst_ips',
                        help='comma separated list of destination IPs for excapsulated network, 1 per device',
                        default=""
                        )
    parser.add_argument('--encap-src-ips', 
                        dest='encap_src_ips',
                        help='comma separated list of src IPs for excapsulated network,, 1 per device',
                        default=""
                        )
    parser.add_argument('--traffic-generator', 
                        dest='traffic_generator',
                        help='name of traffic generator: trex-txrx or trex-txrx-profile or trex-astf or Valkyrie2544 or null-txrx',
                        default = "trex-txrx",
                        choices = [ 'trex-txrx', 'trex-txrx-profile', 'trex-astf', 'valkyrie2544', 'null-txrx' ]
                        )
    # ASTF-specific options (only used when --traffic-generator=trex-astf)
    parser.add_argument('--astf-protocol',
                        dest='astf_protocol',
                        help='ASTF protocol: tcp, udp, or mixed',
                        default='tcp',
                        choices=['tcp', 'udp', 'mixed']
                        )
    parser.add_argument('--astf-tcp-port',
                        dest='astf_tcp_port',
                        help='Destination port for TCP template',
                        default=8080, type=int
                        )
    parser.add_argument('--astf-udp-port',
                        dest='astf_udp_port',
                        help='Destination port for UDP template',
                        default=5353, type=int
                        )
    parser.add_argument('--astf-udp-percent',
                        dest='astf_udp_percent',
                        help='UDP percentage in mixed mode (0.0-100.0)',
                        default=1.0, type=float
                        )
    parser.add_argument('--astf-message-size',
                        dest='astf_message_size',
                        help='Payload size in bytes per message',
                        default=64, type=int
                        )
    parser.add_argument('--astf-num-messages',
                        dest='astf_num_messages',
                        help='Number of request/response pairs per connection',
                        default=1, type=int
                        )
    parser.add_argument('--astf-server-wait-ms',
                        dest='astf_server_wait_ms',
                        help='Server response delay in milliseconds',
                        default=0, type=int
                        )
    parser.add_argument('--astf-tcp-mss',
                        dest='astf_tcp_mss',
                        help='TCP Maximum Segment Size in bytes',
                        default=1400, type=int
                        )
    parser.add_argument('--astf-client-ip-start',
                        dest='astf_client_ip_start',
                        help='First client IP address',
                        default='16.0.0.0'
                        )
    parser.add_argument('--astf-client-ip-end',
                        dest='astf_client_ip_end',
                        help='Last client IP address',
                        default='16.0.255.255'
                        )
    parser.add_argument('--astf-server-ip-start',
                        dest='astf_server_ip_start',
                        help='First server IP address',
                        default='48.0.0.0'
                        )
    parser.add_argument('--astf-server-ip-end',
                        dest='astf_server_ip_end',
                        help='Last server IP address',
                        default='48.0.255.255'
                        )
    parser.add_argument('--astf-ip-offset',
                        dest='astf_ip_offset',
                        help='Global IP offset for dual-port pair isolation',
                        default='1.0.0.0'
                        )
    parser.add_argument('--astf-ip-offset-server',
                        dest='astf_ip_offset_server',
                        help='Server-side IP offset per dual-port pair (default: same as --astf-ip-offset)',
                        default=''
                        )
    parser.add_argument('--astf-per-core-distribution',
                        dest='astf_per_core_distribution',
                        help='IP distribution across TRex DP cores: seq (exclusive subsets) or default (shared)',
                        default='seq',
                        choices=['default', 'seq']
                        )
    parser.add_argument('--astf-use-subprocess',
                        dest='astf_use_subprocess',
                        help='Use legacy subprocess-per-trial model instead of '
                             'persistent in-process connection (default: in-process)',
                        default=False, action='store_true'
                        )
    parser.add_argument('--astf-flush-on-pass',
                        dest='astf_flush_on_pass',
                        help='Stop traffic and flush conntrack after passing trials instead of '
                             'hot-update (slower but provides per-trial isolation for '
                             'conntrack-sensitive DUTs like OVS-DPDK)',
                        default=False, action='store_true'
                        )
    parser.add_argument('--astf-max-cps-deviation-pct',
                        dest='astf_max_cps_deviation_pct',
                        help='Maximum allowed CPS under-delivery percentage. Fails trial if '
                             'actual CPS < target * (1 - deviation/100). Default 50 means fail '
                             'if actual CPS is less than half the target. Set 0 to disable.',
                        default=50.0, type=float
                        )
    parser.add_argument('--astf-max-udp-drop-pct',
                        dest='astf_max_udp_drop_pct',
                        help='Maximum UDP packet drop percentage for Phase 5 evaluation. '
                             'Default 0 means use --astf-max-error-pct as the threshold. '
                             'Set explicitly for mixed-mode profiles where a small UDP '
                             'percentage should tolerate higher drop rates.',
                        default=0.0, type=float
                        )
    parser.add_argument('--astf-max-flows',
                        dest='astf_max_flows',
                        help='Max concurrent flows per template (0=unlimited)',
                        default=0, type=int
                        )
    parser.add_argument('--astf-ramp-time',
                        dest='astf_ramp_time',
                        help='Seconds to wait for CPS to stabilize before sampling',
                        default=5, type=int
                        )
    parser.add_argument('--astf-vlan-id',
                        dest='astf_vlan_id',
                        help='VLAN ID for tagged traffic (0=no VLAN)',
                        default=0, type=int
                        )
    parser.add_argument('--astf-ipv6',
                        dest='astf_ipv6',
                        nargs='?',
                        const='ON',
                        default='OFF',
                        help='Enable IPv6 mode (ON/OFF)'
                        )
    parser.add_argument('--astf-ipv6-client-msb',
                        dest='astf_ipv6_client_msb',
                        help='IPv6 MSB for client addresses',
                        default='ff02::'
                        )
    parser.add_argument('--astf-ipv6-server-msb',
                        dest='astf_ipv6_server_msb',
                        help='IPv6 MSB for server addresses',
                        default='ff03::'
                        )
    parser.add_argument('--astf-profile',
                        dest='astf_profile',
                        help='Path to external ASTF .py profile file (overrides built-in)',
                        default=''
                        )
    parser.add_argument('--astf-max-error-pct',
                        dest='astf_max_error_pct',
                        help='Maximum connection error percentage for ASTF pass/fail',
                        default=0.1, type=float
                        )
    parser.add_argument('--astf-max-retransmit-pct',
                        dest='astf_max_retransmit_pct',
                        help='Maximum TCP retransmit percentage (0.0=disabled)',
                        default=0.0, type=float
                        )
    parser.add_argument('--astf-max-latency-us',
                        dest='astf_max_latency_us',
                        help='Maximum SYN-ACK latency in microseconds (0=disabled)',
                        default=0, type=int
                        )
    parser.add_argument('--astf-ignore-errors',
                        dest='astf_ignore_errors',
                        help='Comma-separated ASTF error counters to treat as non-critical (e.g. err_cwf,err_s_nf_throttled)',
                        default='',
                        type=str
                        )
    parser.add_argument('--astf-e-duration',
                        dest='astf_e_duration',
                        help='Max seconds for ASTF flow establishment timeout (0=disabled)',
                        default=0, type=float
                        )
    parser.add_argument('--astf-t-duration',
                        dest='astf_t_duration',
                        help='Max seconds for ASTF graceful teardown after stop (0=disabled)',
                        default=0, type=float
                        )
    parser.add_argument('--astf-latency-pps',
                        dest='astf_latency_pps',
                        help='ICMP latency probe rate in pps alongside ASTF traffic (0=disabled)',
                        default=0, type=int
                        )
    parser.add_argument('--measure-latency',
                        dest='measure_latency',
                        help='Collect latency statistics or not',
                        default = 1,
                        type = int
                        )
    parser.add_argument('--latency-rate',
                        dest='latency_rate',
                        help='Rate to send latency packets per second',
                        default = 1000,
                        type = int
                   )
    parser.add_argument('--trial-gap',
                        dest='trial_gap',
                        help='Time to sleep between trial attempts',
                        default = 0,
                        type = int
                        )
    parser.add_argument('--max-retries',
                        dest='max_retries',
                        help='Maximum number of trial retries before aborting',
                        default = 1,
                        type = int
                        )
    parser.add_argument('--loss-granularity',
                        dest='loss_granularity',
                        help='Test for packet loss at a granularity of direction, device, or segment',
                        default = "direction",
                        choices = [ 'direction', 'device', 'segment' ]
                        )
    parser.add_argument('--stream-mode',
                        dest='stream_mode',
                        help='How the packet streams are constructed',
                        default = "continuous",
                        choices = [ 'continuous', 'segmented' ]
                        )
    parser.add_argument('--use-device-stats',
                        dest='use_device_stats',
                        help='Should device stats be used instead of stream stats',
                        action = 'store_true',
                        )
    parser.add_argument('--disable-device-stats-unwrap',
                        dest='unwrap_device_stats',
                        help='Do not correct 32-bit wrap in TRex device-stat packet counters (use-device-stats only). Unwrap is on by default for all frame sizes.',
                        action = 'store_false',
                        )
    parser.add_argument('--disable-tx-ceiling-detection',
                        dest='tx_ceiling_detection',
                        help='Do not auto-detect and cap the search at the NIC TX rate ceiling. When enabled (the default), binary-search detects NIC saturation (queue_full + timeout + rate tolerance failure) and automatically lowers the search upper bound to the observed maximum TX rate.',
                        action = 'store_false',
                        )
    parser.add_argument('--negative-packet-loss-tolerance',
                        dest='negative_packet_loss_tolerance',
                        help='Maximum excess RX packets per direction/device tolerated before triggering a negative loss failure (absorbs constant hardware counter biases such as i40e +2/port from LLDP/FDIR control packets)',
                        default = 0,
                        type = int
                        )
    parser.add_argument('--enable-segment-monitor',
                        dest='enable_segment_monitor',
                        help='Should individual segments be monitored for pass/fail status relative to --max-loss-pct in order to short circuit trials',
                        action = 'store_true',
                        )
    parser.add_argument('--enable-segment-monitor-noop',
                        dest='enable_segment_monitor_noop',
                        help='Should individual segments be monitored for pass/fail status relative to --max-loss-pct but no action is taken',
                        action = 'store_true',
                        )
    parser.add_argument('--device-pairs',
                        dest='device_pairs',
                        help='List of device pairs in the form A:B[,C:D][,E:F][,...]',
                        default="0:1",
                        )
    parser.add_argument('--active-device-pairs',
                        dest='active_device_pairs',
                        help='List of active device pairs in the form A:B[,C:D][,E:F][,...]',
                        default='--',
                        )
    parser.add_argument('--latency-device-pair',
                        dest='latency_device_pair',
                        help='Latency interface pair in the form IFACE_A:IFACE_B',
                        default='--',
                        )
    parser.add_argument('--latency-probe-rate',
                        dest='latency_probe_rate',
                        help='Latency probe packets per second (0=max rate)',
                        default=1000,
                        type=int
                        )
    parser.add_argument('--latency-warmup-packets',
                        dest='latency_warmup_packets',
                        help='Number of warmup probes before latency measurement',
                        default=10,
                        type=int
                        )
    parser.add_argument('--latency-fwd-dst-mac',
                        dest='latency_fwd_dst_mac',
                        help='Destination MAC for forward latency probes',
                        default='--',
                        )
    parser.add_argument('--latency-rev-dst-mac',
                        dest='latency_rev_dst_mac',
                        help='Destination MAC for reverse latency probes',
                        default='--',
                        )
    parser.add_argument('--latency-packet-size',
                        dest='latency_packet_size',
                        help='Latency probe frame size in bytes (raw format only)',
                        default=0,
                        type=int
                        )
    parser.add_argument('--latency-max-latency',
                        dest='latency_max_latency',
                        help='Latency probe RX timeout in milliseconds',
                        default=5,
                        type=int
                        )
    parser.add_argument('--latency-cpu',
                        dest='latency_cpu',
                        help='Pin ptp-latency process to this CPU',
                        default=None,
                        type=int
                        )
    parser.add_argument('--latency-busy-poll',
                        dest='latency_busy_poll',
                        help='SO_BUSY_POLL timeout in microseconds (0 to disable)',
                        default=0,
                        type=int
                        )
    parser.add_argument('--latency-realtime',
                        dest='latency_realtime',
                        help='Use SCHED_FIFO realtime priority for ptp-latency',
                        action='store_true',
                        )
    parser.add_argument('--latency-pin-irqs',
                        dest='latency_pin_irqs',
                        help='Pin NIC IRQs to the latency CPU',
                        action='store_true',
                        )
    parser.add_argument('--disable-flow-cache',
                        dest='enable_flow_cache',
                        help='Force disablement of the TRex flow cache',
                        action = 'store_false',
                        )
    parser.add_argument('--send-teaching-warmup',
                        dest='send_teaching_warmup',
                        help='Send teaching packets from the receiving port during a warmup phase',
                        action = 'store_true',
                        )
    parser.add_argument('--send-teaching-measurement',
                        dest='send_teaching_measurement',
                        help='Send teaching packets from the receiving port during the measurement phase',
                        action = 'store_true',
                        )
    parser.add_argument('--teaching-measurement-interval',
                        dest='teaching_measurement_interval',
                        help='Interval to send teaching packets on from the receiving port during the measurement phase in seconds',
                        default = 10.0,
                        type = float
                        )
    parser.add_argument('--teaching-warmup-packet-rate',
                        dest='teaching_warmup_packet_rate',
                        help='Rate to send teaching packets at from the receiving port in packets per second (pps) during the warmup',
                        default = 1000,
                        type = int
                        )
    parser.add_argument('--teaching-measurement-packet-rate',
                        dest='teaching_measurement_packet_rate',
                        help='Rate to send teaching packets at from the receiving port in packets per second (pps) during the measurement phase',
                        default = 1000,
                        type = int
                        )
    parser.add_argument('--teaching-warmup-packet-type',
                        dest='teaching_warmup_packet_type',
                        help='Type of packet to send for the teaching warmup from the receiving port',
                        default = '',
                        choices = ['garp', 'icmp', 'generic']
                        )
    parser.add_argument('--teaching-measurement-packet-type',
                        dest='teaching_measurement_packet_type',
                        help='Type of packet to send for the teaching measurement from the receiving port',
                        default = '',
                        choices = ['garp', 'icmp', 'generic']
                        )
    parser.add_argument('--traffic-profile',
                        dest='traffic_profile',
                        help='Name of the file containing traffic profiles to load',
                        default = '',
                        type = str
                        )
    parser.add_argument('--random-seed',
                        dest='random_seed',
                        help='Specify a fixed random seed for repeatable results (defaults to not repeatable)',
                        default = random.random(),
                        type = float
                        )
    parser.add_argument('--pre-trial-cmd',
                        dest='pre_trial_cmd',
                        help='Command or script to execute prior to each trial. '
                             'Can be a local executable path or a shell command string '
                             '(e.g., "ssh host ovs-appctl dpctl/flush-conntrack")',
                        default = '',
                        type = str
                        )
    parser.add_argument('--disable-trex-profiler',
                        dest='enable_trex_profiler',
                        help='Force disablement of the TRex profiler',
                        action = 'store_false'
                        )
    parser.add_argument('--trex-profiler-interval',
                        dest='trex_profiler_interval',
                        help='Interval to collect samples on when using the TRex profiler',
                        default = 3.0,
                        type = float
                        )
    parser.add_argument('--process-all-profiler-data',
                        dest = 'process_all_profiler_data',
                        help = 'Force processing of profiler data for all trials instead of just the last one',
                        action = 'store_true',
                        )
    parser.add_argument('--repeat-final-validation',
                        dest = 'repeat_final_validation',
                        help = 'Repeat the final validation trial (if passed) to allow more invasive performance tools to be used',
                        action = 'store_true',
                        )
    parser.add_argument('--warmup-trial',
                        dest = 'warmup_trial',
                        help = 'Perform a warmup trial prior to performing the binary search.  The warmup trial results are ignored.',
                        action = 'store_true',
                        )
    parser.add_argument('--warmup-trial-runtime',
                        dest='warmup_trial_runtime',
                        help='trial period in seconds during warmup',
                        default=30,
                        type = int,
                        )
    parser.add_argument('--warmup-traffic-profile',
                        dest='warmup_traffic_profile',
                        help='Name of the file containing traffic profiles to load for the warmup trial',
                        default = '',
                        type = str
                        )
    parser.add_argument('--traffic-profile-name',
                        dest='traffic_profile_name',
                        help='When the traffic profile file contains multiple named profiles, select which profile to load (trex-txrx-profile only)',
                        default = '',
                        type = str
                        )
    parser.add_argument('--warmup-traffic-profile-name',
                        dest='warmup_traffic_profile_name',
                        help='Named profile to use with --warmup-traffic-profile during a warmup trial (trex-txrx-profile only)',
                        default = '',
                        type = str
                        )
    parser.add_argument('--disable-upward-search',
                        dest = 'disable_upward_search',
                        help = 'Do not allow binary search to increase beyond the initial rate if it passes final validation',
                        action = 'store_true',
                        )
    parser.add_argument('--trex-host',
                        dest = 'trex_host',
                        help = 'Hostname/IP address of the server where TRex is running',
                        default = 'localhost',
                        type = str
                        )
    parser.add_argument('--no-promisc',
                        dest='no_promisc',
                        help='Do not use promiscuous mode for interfaces (usually needed for virtual functions)',
                        action = 'store_true',
                        )
    parser.add_argument('--result-output',
                        dest='result_output',
                        help='What type of result output to produce',
                        default='device',
                        choices = ['none', 'device']
                        )

    parser.add_argument('--compress-files',
                        dest='compress_files',
                        help='Should the output files be compressed',
                        action = 'store_true'
                        )

    t_global.args = parser.parse_args();
    if t_global.args.frame_size == "IMIX":
         t_global.args.frame_size = "imix"
    if t_global.args.active_device_pairs == '--':
         t_global.args.active_device_pairs = t_global.args.device_pairs

def execute_pre_trial_cmd(trial_params):
     cmd = trial_params['pre_trial_cmd']

     previous_sig_handler = signal.signal(signal.SIGINT, sigint_handler)

     bs_logger("Executing pre-trial-cmd [%s]" % (cmd))

     the_process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
     exit_event = threading.Event()

     io_thread = threading.Thread(target = handle_pre_trial_cmd_io, args = (the_process, trial_params, exit_event))

     io_thread.start()

     exit_event.wait()

     retval = the_process.wait()

     io_thread.join()

     signal.signal(signal.SIGINT, previous_sig_handler)

     bs_logger('return code: %d' % (retval))
     return(retval)

def handle_pre_trial_cmd_io(process, trial_params, exit_event):
     output_file = None
     close_file = False
     trial_params['pre_trial_cmd_output_file'] = "binary-search.trial-%03d.pre-trial-cmd.txt" % (trial_params['trial'])
     try:
          (trial_params['pre_trial_cmd_output_file'], output_file) = file_open(trial_params['pre_trial_cmd_output_file'], "w")
          close_file = True
     except IOError:
          bs_logger("Could not open %s for writing" % (filename))

     capture_output = True
     do_loop = True
     while do_loop:
          lines = handle_process_output(process, process.stdout, capture_output)

          for line in lines:
               if line == "--END--":
                    exit_event.set()
                    do_loop = False
                    continue
               else:
                    if close_file:
                         output_file.write(line)
                    else:
                         bs_logger('Pre Trial CMD: %s' % (line.rstrip('\n')))

     if close_file:
          output_file.close()

     return(0)

def get_trex_port_info(trial_params, dev_pairs):
     devices = dict()
     device_string = ""

     trial_params['max_port'] = 0

     for dev_pair in dev_pairs:
          for direction in [ 'tx', 'rx' ]:
               if not dev_pair[direction] in devices:
                    devices[dev_pair[direction]] = 1
                    device_string = device_string + ' --device ' + str(dev_pair[direction])
                    if dev_pair[direction] > trial_params['max_port']:
                         trial_params['max_port'] = dev_pair[direction]
               else:
                    devices[dev_pair[direction]] += 1

     if trial_params.get('traffic_generator') == 'trex-astf':
          query_script = '/trex-astf-query.py'
     else:
          query_script = '/trex-query.py'
     cmd = 'python3 -u ' + t_global.trafficgen_dir + query_script
     cmd = cmd + ' --trex-host=' + str(trial_params['trex_host'])
     cmd = cmd + ' --mirrored-log'
     cmd = cmd + device_string

     previous_sig_handler = signal.signal(signal.SIGINT, sigint_handler)

     port_info = { 'json': None }

     bs_logger('querying TRex...')
     bs_logger('cmd: %s' % (cmd))
     query_process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
     stdout_exit_event = threading.Event()
     stderr_exit_event = threading.Event()

     stdout_thread = threading.Thread(target = handle_query_process_stdout, args = (query_process, stdout_exit_event))
     stderr_thread = threading.Thread(target = handle_query_process_stderr, args = (query_process, trial_params, port_info, stderr_exit_event))

     stdout_thread.start()
     stderr_thread.start()

     stdout_exit_event.wait()
     stderr_exit_event.wait()
     retval = query_process.wait()

     stdout_thread.join()
     stderr_thread.join()

     signal.signal(signal.SIGINT, previous_sig_handler)

     bs_logger('return code: %d' % (retval))
     if retval:
          return { 'retval': retval }
     else:
          return port_info['json']

def handle_query_process_stdout(process, exit_event):
     capture_output = True
     do_loop = True
     while do_loop:
          stdout_lines = handle_process_output(process, process.stdout, capture_output)

          for line in stdout_lines:
               if line == "--END--":
                    exit_event.set()
                    do_loop = False
                    continue

def handle_query_process_stderr(process, trial_params, port_info, exit_event):
     primary_output_file = None
     primary_close_file = False
     trial_params['port_primary_info_file'] = "binary-search.port-info.txt"
     try:
          (trial_params['port_primary_info_file'], primary_output_file) = file_open(trial_params['port_primary_info_file'], "w")
          primary_close_file = True
     except IOError:
          bs_logger(error("Could not open %s for writing" % (filename)))

     secondary_output_file = None
     secondary_close_file = False
     trial_params['port_secondary_info_file'] = "binary-search.port-info.extra.txt"
     try:
          (trial_params['port_secondary_info_file'], secondary_output_file) = file_open(trial_params['port_secondary_info_file'], "w")
          secondary_close_file = True
     except IOError:
          bs_logger(error("Could not open %s for writing" % (filename)))

     capture_output = True
     do_loop = True
     while do_loop:
          stderr_lines = handle_process_output(process, process.stderr, capture_output)

          for line in stderr_lines:
               if line == "--END--":
                    exit_event.set()
                    do_loop = False
                    continue

               m = re.search(r"PARSABLE PORT INFO:\s+(.*)$", line)
               if m:
                    if secondary_close_file:
                         secondary_output_file.write(line)
                    else:
                         print(line.rstrip('\n'))

                    port_info['json'] = json.loads(m.group(1))

                    continue

               bs_logger(line.rstrip('\n'), bso = False, prefix = "PQO")
               if primary_close_file:
                    primary_output_file.write(line)

               if line.rstrip('\n') == "Connection severed":
                    capture_output = False
                    exit_event.set()

     if primary_close_file:
          primary_output_file.close()

     if secondary_close_file:
          secondary_output_file.close()

def calculate_tx_pps_target(trial_params, streams, tmp_stats):
     stream_types = [ 'default', 'latency' ]

     rate_target = 0.0

     # packet overhead is (7 byte preamable + 1 byte SFD -- Start of Frame Delimiter -- + 12 byte IFG -- Inter Frame Gap)
     packet_overhead_bytes = 20
     bits_per_byte = 8
     crc_bytes = 4

     default_packet_avg_bytes = 0.0
     latency_packet_avg_bytes = 0.0

     target_latency_bytes = 0.0
     target_default_bytes = 0.0
     target_default_rate = 0.0
     if trial_params['rate_unit'] == "%":
          if trial_params['traffic_generator'] == 'trex-txrx':
               total_target_bytes = (tmp_stats['tx_available_bandwidth'] / bits_per_byte) * (trial_params['rate'] / 100)
          elif trial_params['traffic_generator'] == 'trex-txrx-profile':
               total_target_bytes = 0

               for stream_type in stream_types:
                    for stream_frame_size, stream_pps in zip(streams[stream_type]['frame_sizes'], streams[stream_type]['pps']):
                         total_target_bytes += (stream_frame_size + packet_overhead_bytes) * stream_pps
     else:
          if trial_params['frame_size'] < 64:
               frame_size = 64
          else:
               frame_size = trial_params['frame_size']
          total_target_bytes = (frame_size + packet_overhead_bytes) * trial_params['rate'] * 1000000

     if trial_params['traffic_generator'] == 'trex-txrx-profile':
          for stream_type in stream_types:
               for stream_pps, stream_runtime in zip(streams[stream_type]['pps'], streams[stream_type]['runtime']):
                    rate_target += (stream_pps * stream_runtime)

          rate_target = rate_target / trial_params['runtime']
     else:
          for frame_size, traffic_shares in zip(streams['default']['frame_sizes'], streams['default']['traffic_shares']):
               default_packet_avg_bytes += (frame_size * traffic_shares)

          if trial_params['measure_latency']:
               for frame_size, traffic_shares in zip(streams['latency']['frame_sizes'], streams['latency']['traffic_shares']):
                    latency_packet_avg_bytes += (frame_size * traffic_shares)

               target_latency_bytes = (latency_packet_avg_bytes + packet_overhead_bytes) * trial_params['latency_rate']

          target_default_bytes = total_target_bytes - target_latency_bytes

          target_default_rate = target_default_bytes / (default_packet_avg_bytes + packet_overhead_bytes)

          rate_target = target_default_rate
          if trial_params['measure_latency']:
               rate_target += trial_params['latency_rate']

     tmp_stats['packet_overhead_bytes'] = packet_overhead_bytes
     tmp_stats['bits_per_byte'] = bits_per_byte
     tmp_stats['crc_bytes'] = crc_bytes

     return rate_target

def stats_error_append_pg_id(stats, action, pg_id):
     action += "_error"
     if action in stats:
          stats[action] += "," + str(pg_id)
     else:
          stats[action] = str(pg_id)
     return

def run_trial (trial_params, port_info, stream_info, detailed_stats):
    stats = dict()
    tmp_stats = dict()
    streams = dict()

    stats['latency'] = dict()

    if trial_params['traffic_generator'] == 'null-txrx':
         stats[0] = dict()
         stats[0]['tx_packets'] = 0
         stats[0]['rx_packets'] = 0
         stats[1] = dict()
         stats[1]['tx_packets'] = 0
         stats[1]['rx_packets'] = 0
    elif trial_params['traffic_generator'] in ('trex-txrx', 'trex-txrx-profile', 'trex-astf'):
         stats['directional'] = dict()
         stats['directional']['->'] = dict()
         stats['directional']['->']['active'] = False
         stats['directional']['->']['tx_packets'] = 0
         stats['directional']['->']['rx_packets'] = 0
         stats['directional']['->']['rx_lost_packets'] = 0
         stats['directional']['->']['rx_lost_packets_pct'] = 0
         stats['directional']['<-'] = dict()
         stats['directional']['<-']['active'] = False
         stats['directional']['<-']['tx_packets'] = 0
         stats['directional']['<-']['rx_packets'] = 0
         stats['directional']['<-']['rx_lost_packets'] = 0
         stats['directional']['<-']['rx_lost_packets_pct'] = 0

         for dev_pair in trial_params['test_dev_pairs']:
              for port in [ 'tx', 'rx' ]:
                   if not dev_pair[port] in stats:
                        stats[dev_pair[port]] = copy.deepcopy(trial_params['null_stats'])
                        tmp_stats[dev_pair[port]]= { 'tx_available_bandwidth': 0.0 }
                        streams[dev_pair[port]] = {}

    cmd = ""
    latency_cmd = ""

    trial_params['trial_profiler_file'] = "N/A"
    trial_params['trial_fwd_latency_histogram_file'] = "N/A"
    trial_params['trial_rev_latency_histogram_file'] = "N/A"
    trial_params['trial_latency_output_file'] = "N/A"
    trial_params['trial_latency_debug_file'] = "N/A"

    if 'latency_device_pair' in trial_params and trial_params['latency_device_pair'] != '--':
         latency_ifaces = trial_params['latency_device_pair'].split(':')
         if len(latency_ifaces) != 2:
              raise ValueError("--latency-device-pair must be in the form IFACE_A:IFACE_B")
         latency_if_a = latency_ifaces[0]
         latency_if_b = latency_ifaces[1]

         trial_params['trial_fwd_latency_histogram_file'] = "binary-search.trial-%03d.latency-fwd.csv" % (trial_params['trial'])
         trial_params['trial_rev_latency_histogram_file'] = "binary-search.trial-%03d.latency-rev.csv" % (trial_params['trial'])

         latency_cmd = 'ptp-latency'
         latency_cmd += ' --if-a ' + latency_if_a
         latency_cmd += ' --if-b ' + latency_if_b
         latency_cmd += ' --binarysearch'
         latency_cmd += ' --time ' + str(trial_params['runtime'])
         latency_cmd += ' --output ' + trial_params['output_dir']
         latency_cmd += ' --fwdfile ' + trial_params['trial_fwd_latency_histogram_file']
         latency_cmd += ' --revfile ' + trial_params['trial_rev_latency_histogram_file']
         latency_cmd += ' --probe-rate ' + str(trial_params.get('latency_probe_rate', 1000))
         latency_cmd += ' --warmup-packets ' + str(trial_params.get('latency_warmup_packets', 10))

         if 'latency_fwd_dst_mac' in trial_params and trial_params['latency_fwd_dst_mac'] != '--':
              latency_cmd += ' --fwd-dst-mac ' + trial_params['latency_fwd_dst_mac']
         if 'latency_rev_dst_mac' in trial_params and trial_params['latency_rev_dst_mac'] != '--':
              latency_cmd += ' --rev-dst-mac ' + trial_params['latency_rev_dst_mac']

         latency_cmd += ' --max-latency ' + str(trial_params.get('latency_max_latency', 5))

         latency_packet_size = trial_params.get('latency_packet_size', 0)
         if latency_packet_size > 0:
              latency_cmd += ' --packet-size ' + str(latency_packet_size)

         if 'traffic_direction' in trial_params:
              direction_map = {'bidirectional': 'bi', 'unidirectional': 'uni', 'revunidirectional': 'revuni'}
              latency_cmd += ' --traffic-direction ' + direction_map.get(trial_params['traffic_direction'], 'bi')

         latency_cpu = trial_params.get('latency_cpu', None)
         if latency_cpu is not None:
              latency_cmd += ' --cpu ' + str(latency_cpu)
              if trial_params.get('latency_pin_irqs', False):
                   latency_cmd += ' --pin-irqs'

         if trial_params.get('latency_busy_poll', 0) > 0:
              latency_cmd += ' --busy-poll ' + str(trial_params['latency_busy_poll'])

         if trial_params.get('latency_realtime', False):
              latency_cmd += ' --realtime'

    if trial_params['traffic_generator'] == 'null-txrx':
         cmd = 'python3 -u ' + t_global.trafficgen_dir + '/null-txrx.py'
         cmd = cmd + ' --mirrored-log'
         cmd = cmd + ' --rate=' + str(trial_params['rate'])
    elif trial_params['traffic_generator'] == 'trex-txrx-profile':
        for tmp_stats_index, tmp_stats_id in enumerate(tmp_stats):
             tmp_stats[tmp_stats_id]['tx_available_bandwidth'] = port_info[tmp_stats_id]['speed'] * 1000 * 1000 * 1000

        cmd = 'python3 -u ' + t_global.trafficgen_dir + '/trex-txrx-profile.py'
        if 'latency_device_pair' in trial_params and trial_params['latency_device_pair'] != '--':
             cmd = cmd + ' --binary-search-synchronize'
        cmd = cmd + ' --trex-host=' + str(trial_params['trex_host'])
        cmd = cmd + ' --mirrored-log'
        cmd = cmd + ' --random-seed=' + str(trial_params['random_seed'])
        cmd = cmd + ' --device-pairs=' + str(trial_params['device_pairs'])
        cmd = cmd + ' --active-device-pairs=' + str(trial_params['active_device_pairs'])
        cmd = cmd + ' --runtime=' + str(trial_params['runtime'])
        cmd = cmd + ' --runtime-tolerance=' + str(trial_params['runtime_tolerance'])
        cmd = cmd + ' --rate-modifier=' + str(trial_params['rate'])
        if trial_params['measure_latency']:
             cmd = cmd + ' --measure-latency'
        cmd = cmd + ' --latency-rate=' + str(trial_params['latency_rate'])
        cmd = cmd + ' --max-loss-pct=' + str(trial_params['max_loss_pct'])
        if trial_params['enable_trex_profiler']:
             cmd = cmd + ' --enable-profiler'
             cmd = cmd + ' --profiler-interval=' + str(trial_params['trex_profiler_interval'])
             trial_params['trial_profiler_file'] = "binary-search.trial-%03d.profiler.ndjson.xz" % (trial_params['trial'])
             cmd = cmd + ' --profiler-logfile=' + trial_params['output_dir'] + '/' + trial_params['trial_profiler_file']
        if not trial_params['enable_flow_cache']:
             cmd = cmd + ' --disable-flow-cache'
        if trial_params['teaching_measurement_interval']:
             cmd = cmd + ' --teaching-measurement-interval=' + str(trial_params['teaching_measurement_interval'])
        if trial_params['teaching_warmup_packet_rate']:
             cmd = cmd + ' --teaching-warmup-packet-rate=' + str(trial_params['teaching_warmup_packet_rate'])
        if trial_params['teaching_measurement_packet_rate']:
             cmd = cmd + ' --teaching-measurement-packet-rate=' + str(trial_params['teaching_measurement_packet_rate'])
        if trial_params['trial_mode'] == 'warmup' and len(trial_params['warmup_traffic_profile']):
             cmd = cmd + ' --traffic-profile=' + trial_params['warmup_traffic_profile']
             if len(trial_params.get('warmup_traffic_profile_name', '')):
                  cmd = cmd + ' --traffic-profile-name=' + trial_params['warmup_traffic_profile_name']
        else:
             cmd = cmd + ' --traffic-profile=' + trial_params['traffic_profile']
             if len(trial_params.get('traffic_profile_name', '')):
                  cmd = cmd + ' --traffic-profile-name=' + trial_params['traffic_profile_name']
        if trial_params['no_promisc']:
             cmd = cmd + ' --no-promisc'

    elif trial_params['traffic_generator'] == 'trex-txrx':
        for tmp_stats_index, tmp_stats_id in enumerate(tmp_stats):
             tmp_stats[tmp_stats_id]['tx_available_bandwidth'] = port_info[tmp_stats_id]['speed'] * 1000 * 1000 * 1000

        cmd = 'python3 -u ' + t_global.trafficgen_dir + '/trex-txrx.py'
        if 'latency_device_pair' in trial_params and trial_params['latency_device_pair'] != '--':
             cmd = cmd + ' --binary-search-synchronize'
        cmd = cmd + ' --trex-host=' + str(trial_params['trex_host'])
        cmd = cmd + ' --device-pairs=' + str(trial_params['device_pairs'])
        cmd = cmd + ' --active-device-pairs=' + str(trial_params['active_device_pairs'])
        cmd = cmd + ' --mirrored-log'
        cmd = cmd + ' --measure-latency=' + str(trial_params['measure_latency'])
        cmd = cmd + ' --latency-rate=' + str(trial_params['latency_rate'])
        cmd = cmd + ' --rate=' + str(trial_params['rate'])
        cmd = cmd + ' --rate-unit=' + str(trial_params['rate_unit'])
        cmd = cmd + ' --size=' + str(trial_params['frame_size'])
        cmd = cmd + ' --runtime=' + str(trial_params['runtime'])
        cmd = cmd + ' --runtime-tolerance=' + str(trial_params['runtime_tolerance'])

        if trial_params['traffic_direction'] == 'bidirectional':
             cmd = cmd + ' --run-bidirec=1'
             cmd = cmd + ' --run-revunidirec=0'
        elif trial_params['traffic_direction'] == 'unidirectional':
             cmd = cmd + ' --run-bidirec=0'
             cmd = cmd + ' --run-revunidirec=0'
        elif trial_params['traffic_direction'] == 'revunidirectional':
             cmd = cmd + ' --run-bidirec=0'
             cmd = cmd + ' --run-revunidirec=1'

        cmd = cmd + ' --num-flows=' + str(trial_params['num_flows'])
        if trial_params['src_ports'] != '':
             cmd = cmd + ' --src-ports=' + str(trial_params['src_ports'])
        if trial_params['dst_ports'] != '':
             cmd = cmd + ' --dst-ports=' + str(trial_params['dst_ports'])
        if trial_params['src_ips'] != '':
             cmd = cmd + ' --src-ips=' + str(trial_params['src_ips'])
        if trial_params['dst_ips'] != '':
             cmd = cmd + ' --dst-ips=' + str(trial_params['dst_ips'])
        if trial_params['src_macs'] != '':
             cmd = cmd + ' --src-macs=' + str(trial_params['src_macs'])
        if trial_params['dst_macs'] != '':
             cmd = cmd + ' --dst-macs=' + str(trial_params['dst_macs'])
        if trial_params['vlan_ids'] != '':
             cmd = cmd + ' --vlan-ids=' + str(trial_params['vlan_ids'])
        cmd = cmd + ' --use-src-ip-flows=' + str(trial_params['use_src_ip_flows'])
        cmd = cmd + ' --use-dst-ip-flows=' + str(trial_params['use_dst_ip_flows'])
        cmd = cmd + ' --use-src-mac-flows=' + str(trial_params['use_src_mac_flows'])
        cmd = cmd + ' --use-dst-mac-flows=' + str(trial_params['use_dst_mac_flows'])
        cmd = cmd + ' --use-src-port-flows=' + str(trial_params['use_src_port_flows'])
        cmd = cmd + ' --use-dst-port-flows=' + str(trial_params['use_dst_port_flows'])
        cmd = cmd + ' --use-protocol-flows=' + str(trial_params['use_protocol_flows'])
        cmd = cmd + ' --packet-protocol=' + str(trial_params['packet_protocol'])
        cmd = cmd + ' --stream-mode=' + trial_params['stream_mode']
        cmd = cmd + ' --max-loss-pct=' + str(trial_params['max_loss_pct'])
        if trial_params['stream_mode'] == "segmented" and ( trial_params['enable_segment_monitor'] or trial_params['enable_segment_monitor_noop'] ):
             if trial_params['trial_mode'] == "warmup" or trial_params['enable_segment_monitor_noop']:
                  cmd = cmd + ' --enable-segment-monitor-noop'
             else:
                  cmd = cmd + ' --enable-segment-monitor'
        if trial_params['use_device_stats']:
             cmd = cmd + ' --skip-hw-flow-stats'
        if not trial_params['enable_flow_cache']:
             cmd = cmd + ' --disable-flow-cache'
        if trial_params['send_teaching_warmup']:
             cmd = cmd + ' --send-teaching-warmup'
        if trial_params['send_teaching_measurement']:
             cmd = cmd + ' --send-teaching-measurement'
        if trial_params['teaching_measurement_interval']:
             cmd = cmd + ' --teaching-measurement-interval=' + str(trial_params['teaching_measurement_interval'])
        if trial_params['teaching_warmup_packet_rate']:
             cmd = cmd + ' --teaching-warmup-packet-rate=' + str(trial_params['teaching_warmup_packet_rate'])
        if trial_params['teaching_measurement_packet_rate']:
             cmd = cmd + ' --teaching-measurement-packet-rate=' + str(trial_params['teaching_measurement_packet_rate'])
        if trial_params['teaching_warmup_packet_type']:
             cmd = cmd + ' --teaching-warmup-packet-type=' + str(trial_params['teaching_warmup_packet_type'])
        if trial_params['teaching_measurement_packet_type']:
             cmd = cmd + ' --teaching-measurement-packet-type=' + str(trial_params['teaching_measurement_packet_type'])
        if trial_params['no_promisc']:
             cmd = cmd + ' --no-promisc'

    elif trial_params['traffic_generator'] == 'trex-astf':
        cmd = 'python3 -u ' + t_global.trafficgen_dir + '/trex-astf.py'
        cmd = cmd + ' --trex-host=' + str(trial_params['trex_host'])
        cmd = cmd + ' --device-pairs=' + str(trial_params['device_pairs'])
        cmd = cmd + ' --active-device-pairs=' + str(trial_params['active_device_pairs'])
        cmd = cmd + ' --mult=' + str(trial_params['rate'])
        cmd = cmd + ' --rate-unit=' + str(trial_params['rate_unit'])
        cmd = cmd + ' --runtime=' + str(trial_params['runtime'])
        cmd = cmd + ' --runtime-tolerance=' + str(trial_params['runtime_tolerance'])
        cmd = cmd + ' --astf-protocol=' + str(trial_params['astf_protocol'])
        cmd = cmd + ' --astf-message-size=' + str(trial_params['astf_message_size'])
        cmd = cmd + ' --astf-num-messages=' + str(trial_params['astf_num_messages'])
        cmd = cmd + ' --astf-server-wait-ms=' + str(trial_params['astf_server_wait_ms'])
        cmd = cmd + ' --astf-tcp-mss=' + str(trial_params['astf_tcp_mss'])
        cmd = cmd + ' --astf-tcp-port=' + str(trial_params['astf_tcp_port'])
        cmd = cmd + ' --astf-udp-port=' + str(trial_params['astf_udp_port'])
        cmd = cmd + ' --astf-udp-percent=' + str(trial_params['astf_udp_percent'])
        cmd = cmd + ' --astf-client-ip-start=' + str(trial_params['astf_client_ip_start'])
        cmd = cmd + ' --astf-client-ip-end=' + str(trial_params['astf_client_ip_end'])
        cmd = cmd + ' --astf-server-ip-start=' + str(trial_params['astf_server_ip_start'])
        cmd = cmd + ' --astf-server-ip-end=' + str(trial_params['astf_server_ip_end'])
        cmd = cmd + ' --astf-ip-offset=' + str(trial_params['astf_ip_offset'])
        if trial_params.get('astf_ip_offset_server', ''):
             cmd = cmd + ' --astf-ip-offset-server=' + str(trial_params['astf_ip_offset_server'])
        if trial_params.get('astf_per_core_distribution', 'seq') != 'seq':
             cmd = cmd + ' --astf-per-core-distribution=' + str(trial_params['astf_per_core_distribution'])
        cmd = cmd + ' --astf-max-flows=' + str(trial_params['astf_max_flows'])
        cmd = cmd + ' --astf-ramp-time=' + str(trial_params['astf_ramp_time'])
        if trial_params.get('astf_latency_pps', 0) > 0:
             cmd = cmd + ' --astf-latency-pps=' + str(trial_params['astf_latency_pps'])
        if trial_params.get('astf_e_duration', 0) > 0:
             cmd = cmd + ' --astf-e-duration=' + str(trial_params['astf_e_duration'])
        if trial_params.get('astf_t_duration', 0) > 0:
             cmd = cmd + ' --astf-t-duration=' + str(trial_params['astf_t_duration'])
        if trial_params['astf_vlan_id'] > 0:
             cmd = cmd + ' --astf-vlan-id=' + str(trial_params['astf_vlan_id'])
        if str(trial_params['astf_ipv6']).upper() == 'ON':
             cmd = cmd + ' --astf-ipv6'
             cmd = cmd + ' --astf-ipv6-client-msb=' + str(trial_params['astf_ipv6_client_msb'])
             cmd = cmd + ' --astf-ipv6-server-msb=' + str(trial_params['astf_ipv6_server_msb'])
        if len(trial_params['astf_profile']):
             cmd = cmd + ' --astf-profile=' + str(trial_params['astf_profile'])
        if 'dst_macs' in trial_params and trial_params['dst_macs'] != '':
             cmd = cmd + ' --dst-macs=' + str(trial_params['dst_macs'])
        if 'src_macs' in trial_params and trial_params['src_macs'] != '':
             cmd = cmd + ' --src-macs=' + str(trial_params['src_macs'])
        cmd = cmd + ' --mirrored-log'
        if trial_params['no_promisc']:
             cmd = cmd + ' --no-promisc'

    previous_sig_handler = signal.signal(signal.SIGINT, sigint_handler)

    bs_logger('cmd: %s' % (cmd))
    tg_process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    child_launch_sem = None
    child_go_sem = None

    if latency_cmd != '':
         bs_logger('latency cmd: %s' % (latency_cmd))
         latency_process = subprocess.Popen(latency_cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

         child_launch_sem = posix_ipc.Semaphore("trafficgen_child_launch", flags = posix_ipc.O_CREX, initial_value = 0)
         child_go_sem = posix_ipc.Semaphore("trafficgen_child_go", flags = posix_ipc.O_CREX, initial_value = 0)

    tg_stdout_exit_event = threading.Event()
    tg_stderr_exit_event = threading.Event()

    if latency_cmd != '':
         latency_stdout_exit_event = threading.Event()
         latency_stderr_exit_event = threading.Event()

    tg_stdout_thread = threading.Thread(target = handle_trial_process_stdout, args = (tg_process, trial_params, stats, tg_stdout_exit_event))
    tg_stderr_thread = threading.Thread(target = handle_trial_process_stderr, args = (tg_process, trial_params, stats, tmp_stats, streams, detailed_stats, tg_stderr_exit_event))

    if latency_cmd != '':
         latency_stdout_thread = threading.Thread(target = handle_trial_process_latency_stdout, args = (latency_process, trial_params, stats, latency_stdout_exit_event))
         latency_stderr_thread = threading.Thread(target = handle_trial_process_latency_stderr, args = (latency_process, trial_params, stats, latency_stderr_exit_event))

    trial_start_time = time.time() * 1000

    tg_stdout_thread.start()
    tg_stderr_thread.start()

    if latency_cmd != '':
         latency_stdout_thread.start()
         latency_stderr_thread.start()

    if latency_cmd != '':
         bs_logger("Waiting for children to launch")
         launches_remaining = 2
         launch_deadline = time.time() + 120
         while launches_remaining > 0:
              try:
                   child_launch_sem.acquire(timeout = 2)
                   launches_remaining -= 1
              except posix_ipc.BusyError:
                   if latency_process.poll() is not None:
                        bs_logger(error("ptp-latency exited prematurely (rc=%d) before signaling ready" % (latency_process.returncode)))
                        stats['retval'] = 1
                        tg_process.terminate()
                        child_launch_sem.unlink()
                        child_go_sem.unlink()
                        child_launch_sem.close()
                        child_go_sem.close()
                        return stats
                   if tg_process.poll() is not None:
                        bs_logger(error("traffic generator exited prematurely (rc=%d) before signaling ready" % (tg_process.returncode)))
                        stats['retval'] = 1
                        latency_process.terminate()
                        child_launch_sem.unlink()
                        child_go_sem.unlink()
                        child_launch_sem.close()
                        child_go_sem.close()
                        return stats
                   if time.time() > launch_deadline:
                        bs_logger(error("timed out waiting for children to signal ready after 120 seconds"))
                        stats['retval'] = 1
                        tg_process.terminate()
                        latency_process.terminate()
                        child_launch_sem.unlink()
                        child_go_sem.unlink()
                        child_launch_sem.close()
                        child_go_sem.close()
                        return stats
         bs_logger("Children have launched")

         bs_logger("Telling children to go")
         child_go_sem.release()
         child_go_sem.release()

         bs_logger("Synchronization services complete")

    tg_stdout_exit_event.wait()
    tg_stderr_exit_event.wait()

    if latency_cmd != '':
         latency_stdout_exit_event.wait()
         latency_stderr_exit_event.wait()

    tg_retval = tg_process.wait()
    if latency_cmd != '':
         latency_retval = latency_process.wait()

    tg_stdout_thread.join()
    tg_stderr_thread.join()

    if latency_cmd != '':
         latency_stdout_thread.join()
         latency_stderr_thread.join()

    trial_stop_time = time.time() * 1000

    signal.signal(signal.SIGINT, previous_sig_handler)

    bs_logger('tg return code: %s' % (tg_retval))
    if latency_cmd != '':
         bs_logger('latency return code: %s' % (latency_retval))
         stats['retval'] = tg_retval + latency_retval

         child_launch_sem.unlink()
         child_go_sem.unlink()

         child_launch_sem.close()
         child_go_sem.close()

         if t_global.args.compress_files:
              for csv_key in ['trial_fwd_latency_histogram_file', 'trial_rev_latency_histogram_file']:
                   csv_path = "%s/%s" % (trial_params['output_dir'], trial_params[csv_key])
                   if os.path.isfile(csv_path):
                        xz_path = csv_path + ".xz"
                        bs_logger("Compressing %s" % (csv_path))
                        with open(csv_path, 'rb') as f_in:
                             with lzma.open(xz_path, 'wb') as f_out:
                                  while True:
                                       chunk = f_in.read(1024 * 1024)
                                       if not chunk:
                                            break
                                       f_out.write(chunk)
                        os.remove(csv_path)
                        trial_params[csv_key] += ".xz"
    else:
         stats['retval'] = tg_retval

    if not 'trial_start' in stats:
         bs_logger("Binary search is setting trial start time")
         stats['trial_start'] = trial_start_time
    else:
         bs_logger("Traffic generator set trial start time")

    if not 'trial_stop' in stats:
         bs_logger("Binary search is setting trial stop time")
         stats['trial_stop'] = trial_stop_time
    else:
         bs_logger("Traffic generator set trial stop time")

    if latency_cmd != '':
         # fixup the directional stats to include the latency stats since they come from different places

         if trial_params['latency_traffic_direction'] == 'bidirectional' or trial_params['latency_traffic_direction'] == 'unidirectional':
              stats['directional']['->']['active'] = True
              stats['directional']['->']['tx_packets'] += stats['latency']['Forward']['TX Samples']
              stats['directional']['->']['rx_packets'] += stats['latency']['Forward']['RX Samples']
              stats['directional']['->']['rx_lost_packets'] += (stats['latency']['Forward']['TX Samples'] - stats['latency']['Forward']['RX Samples'])
              stats['directional']['->']['rx_lost_packets_pct'] = 100.0 * stats['directional']['->']['rx_lost_packets'] / stats['directional']['->']['tx_packets']

         if trial_params['latency_traffic_direction'] == 'bidirectional' or trial_params['latency_traffic_direction'] == 'revunidirectional':
              stats['directional']['<-']['active'] = True
              stats['directional']['<-']['tx_packets'] += stats['latency']['Reverse']['TX Samples']
              stats['directional']['<-']['rx_packets'] += stats['latency']['Reverse']['RX Samples']
              stats['directional']['<-']['rx_lost_packets'] += (stats['latency']['Reverse']['TX Samples'] - stats['latency']['Reverse']['RX Samples'])
              stats['directional']['<-']['rx_lost_packets_pct'] = 100.0 * stats['directional']['<-']['rx_lost_packets'] / stats['directional']['<-']['tx_packets']

    stream_info['streams'] = streams
    return stats


def setup_astf_client(trial_params, log_fn=None):
    """
    One-time ASTF client setup: connect, configure ports, load profile.
    Returns an astf_client_state dict for use across trials.
    """
    if log_fn is None:
        log_fn = bs_logger

    sys.path.append('/opt/trex/current/automation/trex_control_plane/interactive')
    from trex.astf.api import ASTFClient
    from trex_astf_lib import (configure_astf_ports, wait_for_cps_stable,
                                build_tcp_profile, build_udp_profile,
                                build_mixed_profile, load_astf_profile_file,
                                validate_ip_ranges, ASTF_MULTIPLIER)

    state = {
        'client': None,
        'connected': False,
        'traffic_running': False,
        'profile_loaded': False,
        'all_ports': [],
        'current_mult': 0,
    }

    log_fn("ASTF in-process: connecting to TRex at %s" % trial_params['trex_host'])
    c = ASTFClient(server=trial_params['trex_host'])
    c.connect()
    state['client'] = c
    state['connected'] = True
    c.reset()

    state['all_ports'] = configure_astf_ports(
        c, trial_params['device_pairs'],
        trial_params.get('dst_macs', ''),
        trial_params.get('no_promisc', False),
        log_fn=log_fn)

    # Build profile
    profile_path = trial_params.get('astf_profile', '')
    if profile_path:
        log_fn("ASTF in-process: loading external profile from %s" % profile_path)
        profile = load_astf_profile_file(profile_path)
    else:
        validate_ip_ranges(trial_params['astf_client_ip_start'],
                           trial_params['astf_client_ip_end'],
                           trial_params['astf_server_ip_start'],
                           trial_params['astf_server_ip_end'])

        common_kwargs = dict(
            message_size      = trial_params['astf_message_size'],
            num_messages      = trial_params['astf_num_messages'],
            server_wait_ms    = trial_params['astf_server_wait_ms'],
            max_flows         = trial_params['astf_max_flows'],
            client_ip_start   = trial_params['astf_client_ip_start'],
            client_ip_end     = trial_params['astf_client_ip_end'],
            server_ip_start   = trial_params['astf_server_ip_start'],
            server_ip_end     = trial_params['astf_server_ip_end'],
            ip_offset         = trial_params['astf_ip_offset'],
            ip_offset_server  = trial_params.get('astf_ip_offset_server') or None,
            per_core_distribution = trial_params.get('astf_per_core_distribution', 'seq'),
            rampup_sec        = trial_params['astf_ramp_time'],
            enable_ipv6       = str(trial_params.get('astf_ipv6', 'OFF')).upper() == 'ON',
            ipv6_client_msb   = trial_params.get('astf_ipv6_client_msb', 'ff02::'),
            ipv6_server_msb   = trial_params.get('astf_ipv6_server_msb', 'ff03::'),
        )

        proto = trial_params.get('astf_protocol', 'tcp')
        if proto == 'tcp':
            profile = build_tcp_profile(
                tcp_port=trial_params.get('astf_tcp_port', 8080),
                tcp_mss=trial_params.get('astf_tcp_mss', 1400),
                **common_kwargs)
        elif proto == 'udp':
            profile = build_udp_profile(
                udp_port=trial_params.get('astf_udp_port', 5353),
                **common_kwargs)
        else:
            udp_ratio = trial_params.get('astf_udp_percent', 1.0) / 100.0
            tcp_ratio = 1.0 - udp_ratio
            profile = build_mixed_profile(
                tcp_cps_base=max(1, int(ASTF_MULTIPLIER * tcp_ratio)),
                udp_cps_base=max(1, int(ASTF_MULTIPLIER * udp_ratio)),
                tcp_port=trial_params.get('astf_tcp_port', 8080),
                udp_port=trial_params.get('astf_udp_port', 5353),
                tcp_mss=trial_params.get('astf_tcp_mss', 1400),
                **common_kwargs)

    log_fn("ASTF in-process: loading profile into TRex")
    c.load_profile(profile)
    state['profile_loaded'] = True
    state['profile'] = profile

    return state


def cleanup_astf_client(state, log_fn=None):
    """Graceful shutdown: stop traffic if running, disconnect."""
    if log_fn is None:
        log_fn = bs_logger

    c = state.get('client')
    if c is None:
        return

    if state.get('traffic_running'):
        try:
            log_fn("ASTF in-process: stopping traffic")
            c.stop()
            state['traffic_running'] = False
        except Exception as e:
            log_fn("WARNING: client.stop() failed during cleanup: %s" % str(e))

    if state.get('connected'):
        try:
            log_fn("ASTF in-process: disconnecting")
            c.disconnect()
            state['connected'] = False
        except Exception as e:
            log_fn("WARNING: client.disconnect() failed: %s" % str(e))


def run_astf_trial_inprocess(trial_params, astf_state, detailed_stats):
    """
    Execute one ASTF trial using a persistent ASTFClient connection.
    Returns the same stats dict shape as run_trial() for compatibility.
    """
    import datetime
    from trex_astf_lib import (ASTF_MULTIPLIER, extract_astf_stats,
                                wait_for_cps_stable, sample_astf_trial,
                                assemble_astf_result)

    c = astf_state['client']
    all_ports = astf_state['all_ports']

    stats = dict()
    stats['latency'] = dict()
    stats['directional'] = dict()
    stats['directional']['->'] = {'active': False, 'tx_packets': 0, 'rx_packets': 0,
                                   'rx_lost_packets': 0, 'rx_lost_packets_pct': 0}
    stats['directional']['<-'] = {'active': False, 'tx_packets': 0, 'rx_packets': 0,
                                   'rx_lost_packets': 0, 'rx_lost_packets_pct': 0}

    from trex_astf_lib import astf_null_stats as _null
    for dev_pair in trial_params['test_dev_pairs']:
        for port_key in ['tx', 'rx']:
            if dev_pair[port_key] not in stats:
                stats[dev_pair[port_key]] = copy.deepcopy(_null())

    trial_start_ms = time.time() * 1000
    start_wall = time.time()

    # Compute mult from rate
    mult = trial_params['rate']
    if trial_params.get('rate_unit') == 'cps':
        mult = mult / ASTF_MULTIPLIER

    protocol = trial_params.get('astf_protocol', 'tcp')
    runtime = trial_params['runtime']

    # Adaptive dump_interval for TCP flow info
    if protocol in ('tcp', 'mixed'):
        dump_iv = min(5.0, max(1.0, float(runtime) / 4.0))
    else:
        dump_iv = 0

    # Trial log file setup
    trial_primary_file = "binary-search.trial-%03d.txt" % trial_params['trial']
    trial_extra_file   = "binary-search.trial-%03d.extra.txt" % trial_params['trial']
    trial_params['trial_primary_output_file'] = trial_primary_file
    trial_params['trial_secondary_output_file'] = trial_extra_file

    log_lines = []
    def trial_log(msg):
        bs_logger(msg)
        log_lines.append(msg + "\n")

    try:
        if not astf_state.get('traffic_running'):
            trial_log("ASTF in-process: starting traffic at mult=%.4f (target CPS=%.0f)" % (
                mult, mult * ASTF_MULTIPLIER))
            c.clear_stats()
            c.start(mult=mult, dump_interval=dump_iv, nc=True)
            astf_state['traffic_running'] = True
            astf_state['current_mult'] = mult

            wait_for_cps_stable(c, trial_params.get('astf_ramp_time', 5),
                                log_fn=trial_log,
                                e_duration=trial_params.get('astf_e_duration', 0))
        else:
            trial_log("ASTF in-process: traffic already running at mult=%.4f, sampling" % (
                astf_state['current_mult']))

        raw_stats, tcp_rtt_info = sample_astf_trial(
            c, runtime, protocol=protocol,
            latency_pps=trial_params.get('astf_latency_pps', 0),
            client_ip_start=trial_params.get('astf_client_ip_start', '16.0.0.0'),
            server_ip_start=trial_params.get('astf_server_ip_start', '48.0.0.0'),
            ip_offset=trial_params.get('astf_ip_offset', '1.0.0.0'),
            log_fn=trial_log)

        measured_runtime = time.time() - start_wall
        result = assemble_astf_result(c, raw_stats, all_ports, trial_start_ms,
                                      measured_runtime, tcp_rtt_info, log_fn=trial_log)

        stats['trial_start'] = result['trial_start']
        stats['trial_stop']  = result['trial_stop']
        stats['global'] = {
            'runtime':      result['global']['runtime'],
            'timeout':      result['global'].get('timeout', False),
            'early_exit':   result['global'].get('early_exit', False),
            'force_quit':   result['global'].get('force_quit', False),
            'tx_cps':       result['global'].get('tx_cps', 0.0),
            'active_flows': result['global'].get('active_flows', 0),
        }
        stats['astf'] = extract_astf_stats(result)

        detailed_stats['stats'] = copy.deepcopy(result)
        stats['retval'] = 0

        trial_log("ASTF in-process trial complete: CPS=%.0f active=%d err%%=%.4f%% retx%%=%.4f%%" % (
            stats['astf']['cps'], stats['astf']['active_flows'],
            stats['astf']['connection_error_pct'], stats['astf']['retransmit_pct']))

        if stats['astf']['has_astf_errors']:
            trial_log("ASTF error counters: %s" % str(stats['astf']['astf_error_detail']))

    except Exception as e:
        bs_logger("ASTF in-process trial exception: %s" % str(e))
        stats['trial_start'] = trial_start_ms
        stats['trial_stop'] = time.time() * 1000
        stats['global'] = {
            'runtime': 0.0, 'timeout': False, 'early_exit': False,
            'force_quit': True, 'tx_cps': 0.0, 'active_flows': 0,
        }
        from trex_astf_lib import astf_null_stats
        stats['astf'] = astf_null_stats()
        stats['astf']['has_astf_errors'] = True
        stats['astf']['astf_error_detail'] = {'exception': str(e)}
        stats['retval'] = 1
        astf_state['traffic_running'] = False

    # Write trial log files
    try:
        from tg_lib import dump_json_parsable
        (primary_fn, primary_fp) = file_open(trial_primary_file, "w")
        trial_params['trial_primary_output_file'] = primary_fn
        for line in log_lines:
            primary_fp.write(line)
        primary_fp.close()

        (extra_fn, extra_fp) = file_open(trial_extra_file, "w")
        trial_params['trial_secondary_output_file'] = extra_fn
        if detailed_stats.get('stats'):
            extra_fp.write("PARSABLE RESULT: %s\n" % dump_json_parsable(detailed_stats['stats']))
        extra_fp.close()
    except Exception as e:
        bs_logger("WARNING: failed to write trial log files: %s" % str(e))

    trial_params['trial_profiler_file'] = "N/A"

    return stats


def handle_process_output(process, process_stream, capture):
     lines = []
     if process.poll() is None:
          process_stream.flush()
          ready_streams = select.select([process_stream], [], [], 1)
          if process_stream in ready_streams[0]:
               line = process_stream.readline()
               if capture:
                    lines.append(line.decode())
     if process.poll() is not None:
          for line in process_stream:
               if capture:
                    lines.append(line.decode())
          lines.append("--END--")
     return lines

def handle_trial_process_latency_stdout(process, trial_params, stats, exit_event):
    latency_output_file = None
    latency_close_file = False
    trial_params['trial_latency_output_file'] = "binary-search.trial-%03d.latency.output.txt" % (trial_params['trial'])
    try:
         (trial_params['trial_latency_output_file'], latency_output_file) = file_open(trial_params['trial_latency_output_file'], "w")
         latency_close_file = True
    except IOError:
         bs_logger(error("Could not open %s for writing" % (filename)))

    capture_output = True
    do_loop = True
    while do_loop:
         stdout_lines = handle_process_output(process, process.stdout, capture_output)

         for line in stdout_lines:
              if line == "--END--":
                   exit_event.set()
                   do_loop = False
                   continue

              if latency_close_file:
                   latency_output_file.write(line)
              else:
                   print(line.rstrip('\n'))

    if latency_close_file:
         latency_output_file.close()

    return(0)

def handle_trial_process_latency_stderr(process, trial_params, stats, exit_event):
    prefix = "LAT"

    latency_debug_file = None
    latency_close_file = False
    trial_params['trial_latency_debug_file'] = "binary-search.trial-%03d.latency.debug.txt" % (trial_params['trial'])
    try:
         (trial_params['trial_latency_debug_file'], latency_debug_file) = file_open(trial_params['trial_latency_debug_file'], "w")
         latency_close_file = True
    except IOError:
         bs_logger(error("Could not open %s for writing" % (filename)))

    capture_output = True
    do_loop = True
    while do_loop:
         stdout_lines = handle_process_output(process, process.stderr, capture_output)

         for line in stdout_lines:
              if line == "--END--":
                   exit_event.set()
                   do_loop = False
                   continue

              if latency_close_file:
                   latency_debug_file.write(line)
              else:
                   print(line.rstrip('\n'))

              m = re.search(r"^\[BS\]\s(.*)$", line)
              if m:
                   bs_logger(m.group(1), bso = False, prefix = prefix)

                   r = re.search(r"\[([a-zA-Z]+) Latency: ([^\]]+)->([^\]]+)\]\s+(.*):\s+(.*)", m.group(1))
                   if r:
                        if not r.group(1) in stats['latency']:
                             stats['latency'][r.group(1)] = dict()
                             stats['latency'][r.group(1)]['tx_device'] = r.group(2)
                             stats['latency'][r.group(1)]['rx_device'] = r.group(3)
                             stats['latency'][r.group(1)]['percentiles'] = dict()

                        f = re.search(r"(.*)th Percentile", r.group(4))
                        if f:
                             stats['latency'][r.group(1)]['percentiles'][f.group(1)] = float(r.group(5))
                        else:
                             stats['latency'][r.group(1)][r.group(4)] = float(r.group(5))
              elif not latency_close_file:
                   bs_logger(line.rstrip('\n'), bso = False, prefix = prefix + 'DBG')

    if latency_close_file:
         latency_debug_file.close()

    return(0)

def handle_trial_process_stdout(process, trial_params, stats, exit_event):
    prefix = "%03d" % trial_params['trial']

    capture_output = True
    do_loop = True
    while do_loop:
        stdout_lines = handle_process_output(process, process.stdout, capture_output)

        for line in stdout_lines:
             if line == "--END--":
                  exit_event.set()
                  do_loop = False
                  continue

             bs_logger(line.rstrip('\n'), bso = False, prefix = prefix)

             if trial_params['traffic_generator'] == 'null-txrx':
                  if line.rstrip('\n') == "exiting":
                       capture_output = False
                       exit_event.set()
                  m = re.search(r"result=(.*)$", line)
                  if m:
                       bs_logger("trial result: %s" % m.group(1))

                       total_packets = 1000000
                       max_lost_packets = total_packets * (trial_params['max_loss_pct'] / 100)
                       pass_packets = total_packets - random.randint(0, max_lost_packets - 1)
                       fail_packets = total_packets - random.randint(max_lost_packets + 1, total_packets)

                       if m.group(1) == "pass":
                            if trial_params['traffic_direction'] != 'revunidirectional':
                                 stats[0]['tx_packets'] = total_packets
                                 stats[0]['tx_pps'] = float(total_packets) / float(trial_params['runtime'])
                                 stats[1]['rx_packets'] = pass_packets
                                 stats[1]['rx_pps'] = float(pass_packets) / float(trial_params['runtime'])
                                 stats[1]['rx_lost_packets'] = total_packets - pass_packets
                                 stats[1]['rx_lost_packets_pct'] = float(stats[1]['rx_lost_packets']) / float(total_packets)
                            if trial_params['traffic_direction'] == 'bidirectional' or trial_params['traffic_direction'] == 'revunidirectional':
                                 stats[1]['tx_packets'] = total_packets
                                 stats[1]['tx_pps'] = float(total_packets) / float(trial_params['runtime'])
                                 stats[0]['rx_packets'] = pass_packets
                                 stats[0]['rx_pps'] = float(pass_packets) / float(trial_params['runtime'])
                                 stats[0]['rx_lost_packets'] = total_packets - pass_packets
                                 stats[0]['rx_lost_packets_pct'] = float(stats[0]['rx_lost_packets']) / float(total_packets)
                       elif m.group(1) == "fail":
                            if trial_params['traffic_direction'] != 'revunidirectional':
                                 stats[0]['tx_packets'] = total_packets
                                 stats[0]['tx_pps'] = float(total_packets) / float(trial_params['runtime'])
                                 stats[1]['rx_packets'] = fail_packets
                                 stats[1]['rx_pps'] = float(fail_packets) / float(trial_params['runtime'])
                                 stats[1]['rx_lost_packets'] = total_packets - fail_packets
                                 stats[1]['rx_lost_packets_pct'] = float(stats[1]['rx_lost_packets']) / float(total_packets)
                            if trial_params['traffic_direction'] == 'bidirectional' or trial_params['traffic_direction'] == 'revunidirectional':
                                 stats[1]['tx_packets'] = total_packets
                                 stats[1]['tx_pps'] = float(total_packets) / float(trial_params['runtime'])
                                 stats[0]['rx_packets'] = fail_packets
                                 stats[0]['rx_pps'] = float(fail_packets) / float(trial_params['runtime'])
                                 stats[0]['rx_lost_packets'] = total_packets - fail_packets
                                 stats[0]['rx_lost_packets_pct'] = float(stats[0]['rx_lost_packets']) / float(total_packets)
             elif trial_params['traffic_generator'] in ('trex-txrx', 'trex-txrx-profile'):
                  if line.rstrip('\n') == "Connection severed":
                       capture_output = False
                       exit_event.set()

def handle_trial_process_stderr(process, trial_params, stats, tmp_stats, streams, detailed_stats, exit_event):
    primary_output_file = None
    primary_close_file = False
    trial_params['trial_primary_output_file'] = "binary-search.trial-%03d.txt" % (trial_params['trial'])
    try:
         (trial_params['trial_primary_output_file'], primary_output_file) = file_open(trial_params['trial_primary_output_file'], "w")
         primary_close_file = True
    except IOError:
         bs_logger(error("Could not open %s for writing" % (filename)))

    secondary_output_file = None
    secondary_close_file = False
    trial_params['trial_secondary_output_file'] = "binary-search.trial-%03d.extra.txt" % (trial_params['trial'])
    try:
         (trial_params['trial_secondary_output_file'], secondary_output_file) = file_open(trial_params['trial_secondary_output_file'], "w")
         secondary_close_file = True
    except IOError:
         bs_logger(error("Could not open %s for writing" % (filename)))

    tertiary_output_file = None
    tertiary_close_file = False
    filename = "binary-search.trial-%03d.json-port-profiles.txt" % (trial_params['trial'])
    try:
         (filename, tertiary_output_file) = file_open(filename, "w")
         tertiary_close_file = True
    except IOError:
         bs_logger(error("Could not open %s for writing" % (filename)))

    capture_output = True
    do_loop = True
    while do_loop:
        stderr_lines = handle_process_output(process, process.stderr, capture_output)

        for line in stderr_lines:
             if line == "--END--":
                  exit_event.set()
                  do_loop = False
                  continue

             if trial_params['traffic_generator'] == 'trex-txrx' or trial_params['traffic_generator'] == 'trex-txrx-profile':
                  m = re.search(r"DEVICE PAIR ([0-9]+:[0-9]+) \| PARSABLE JSON STREAM PROFILE FOR DIRECTION '([0-9]+[-><]{2}[0-9]+)':\s+(.*)$", line)
                  if m:
                       dev_pair = m.group(1)
                       path = m.group(2)
                       json_data = json.loads(m.group(3))
                       if tertiary_close_file:
                            tertiary_output_file.write("Device Pair %s | Direction '%s':\n" % (dev_pair, path))
                            tertiary_output_file.write("%s\n\n" % (dump_json_readable(json_data)))
                       else:
                            print("Device Pair %s | Direction '%s':" % (dev_pair, path))
                            print("%s\n" % (dump_json_readable(json_data)))
                       continue

                  m = re.search(r"DEVICE PAIR ([0-9]+:[0-9]+) \| PARSABLE STREAMS FOR DIRECTION '([0-9]+[-><]{2}[0-9]+)':\s+(.*)$", line)
                  if m:
                       if secondary_close_file:
                            secondary_output_file.write(line)
                       else:
                            print(line.rstrip('\n'))

                       dev_pair = m.group(1)
                       path = m.group(2)
                       json_data = m.group(3)
                       for device_pair in trial_params['test_dev_pairs']:
                            if dev_pair == device_pair['dev_pair']:
                                 if path == device_pair['path']:
                                      streams[device_pair['tx']] = json.loads(json_data)
                                      stats[device_pair['tx']]['tx_pps_target'] = calculate_tx_pps_target(trial_params, streams[device_pair['tx']], tmp_stats[device_pair['tx']])
                       continue

             if trial_params['traffic_generator'] == 'trex-txrx':
                  m = re.search(r"PARSABLE RESULT:\s+(.*)$", line)
                  if m:
                       if secondary_close_file:
                            secondary_output_file.write(line)
                       else:
                            print(line.rstrip('\n'))

                       results = json.loads(m.group(1))
                       detailed_stats['stats'] = copy.deepcopy(results)

                       stats['global'] = dict()

                       if 'trial_start' in results:
                            stats['trial_start'] = results['trial_start']
                       if 'trial_stop' in results:
                            stats['trial_stop'] = results['trial_stop']
                       stats['global']['runtime'] = results['global']['runtime']
                       stats['global']['timeout'] = results['global']['timeout']
                       stats['global']['early_exit'] = results['global']['early_exit']
                       stats['global']['force_quit'] = results['global']['force_quit']
                       stats['global']['queue_full'] = results['global'].get('queue_full', 0)

                       for device_pair in trial_params['test_dev_pairs']:
                            stream_types = []

                            if trial_params['use_device_stats']:
                                 stats[device_pair['tx']]['tx_active'] = True
                                 stats[device_pair['rx']]['rx_active'] = True
                                 stats['directional'][device_pair['direction']]['active'] = True

                                 runtime = float(results['global']['runtime'])
                                 tx_port = results[str(device_pair['tx'])]
                                 rx_port = results[str(device_pair['rx'])]
                                 tx_raw = int(tx_port['opackets'])
                                 rx_raw = int(rx_port['ipackets'])

                                 if trial_params.get('unwrap_device_stats', True):
                                      # Compute expected packet counts for unwrap magnet.
                                      # Use the measured pps snapshot as the primary
                                      # estimate. For TX, fall back to target_pps only
                                      # if the snapshot is missing. For RX, always use
                                      # the snapshot since RX can be legitimately lower
                                      # than the TX target due to real DUT loss.
                                      # unwrap_u32_counter only needs expected within
                                      # +/-2^31 of truth for round() to select the
                                      # correct k. The tolerable pps error scales as
                                      # 2^31/runtime: +/-23.8 Mpps at 90s, ~0.6 Mpps
                                      # at 1h, ~25 kpps at 24h, so long trials
                                      # tolerate less rate-field error. On
                                      # fixed-frame-size streams the 64-bit
                                      # obytes/ibytes counters can cross-check a
                                      # suspected wrap.
                                      tx_pps_snap = float(tx_port.get('tx_pps', 0) or 0)
                                      rx_pps_snap = float(rx_port.get('rx_pps', 0) or 0)
                                      target_pps = float(stats[device_pair['tx']].get('tx_pps_target', 0.0) or 0.0)

                                      tx_expected = (tx_pps_snap * runtime) if tx_pps_snap > 0 else (target_pps * runtime)
                                      rx_expected = rx_pps_snap * runtime

                                      tx_result = unwrap_u32_counter(tx_raw, tx_expected)
                                      rx_result = unwrap_u32_counter(rx_raw, rx_expected)
                                      if tx_result['k'] or tx_result['signed_steps']:
                                           bs_logger("Device Pair: %s | Device stats unwrap TX | raw=%s expected=%s k=%s signed_steps=%s unwrapped=%s" % (device_pair['path'], commify(tx_result['raw']), commify(tx_result['expected']), tx_result['k'], tx_result['signed_steps'], commify(tx_result['unwrapped'])))
                                      if rx_result['k'] or rx_result['signed_steps']:
                                           bs_logger("Device Pair: %s | Device stats unwrap RX | raw=%s expected=%s k=%s signed_steps=%s unwrapped=%s" % (device_pair['path'], commify(rx_result['raw']), commify(rx_result['expected']), rx_result['k'], rx_result['signed_steps'], commify(rx_result['unwrapped'])))
                                      tx_pkts = tx_result['unwrapped']
                                      rx_pkts = rx_result['unwrapped']
                                 else:
                                      tx_pkts = tx_raw
                                      rx_pkts = rx_raw

                                 stats[device_pair['tx']]['tx_packets'] += tx_pkts
                                 stats['directional'][device_pair['direction']]['tx_packets'] += tx_pkts

                                 stats[device_pair['rx']]['rx_packets'] += rx_pkts
                                 stats['directional'][device_pair['direction']]['rx_packets'] += rx_pkts

                                 stats[device_pair['rx']]['rx_lost_packets'] = stats[device_pair['tx']]['tx_packets'] - stats[device_pair['rx']]['rx_packets']
                                 stats[device_pair['rx']]['rx_lost_packets_pct'] = 100.0 * stats[device_pair['rx']]['rx_lost_packets'] / stats[device_pair['tx']]['tx_packets']

                                 stats[device_pair['tx']]['tx_pps'] = float(stats[device_pair['tx']]['tx_packets']) / runtime
                                 stats[device_pair['rx']]['rx_pps'] = float(stats[device_pair['rx']]['rx_packets']) / runtime

                                 stats[device_pair['rx']]['rx_lost_pps'] = float(stats[device_pair['rx']]['rx_lost_packets']) / runtime

                                 stats[device_pair['tx']]['tx_l1_bps'] += (tx_pkts * tmp_stats[device_pair['tx']]['packet_overhead_bytes']) + int(tx_port['obytes'])
                                 stats[device_pair['rx']]['rx_l1_bps'] += (rx_pkts * tmp_stats[device_pair['tx']]['packet_overhead_bytes']) + int(rx_port['ibytes'])

                                 stats[device_pair['tx']]['tx_l2_bps'] += int(tx_port['obytes']) - (tx_pkts * tmp_stats[device_pair['tx']]['crc_bytes'])
                                 stats[device_pair['rx']]['rx_l2_bps'] += int(rx_port['ibytes']) - (rx_pkts * tmp_stats[device_pair['tx']]['crc_bytes'])

                                 stats[device_pair['tx']]['tx_l1_bps'] = float(stats[device_pair['tx']]['tx_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_l1_bps'] = float(stats[device_pair['rx']]['rx_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 stats[device_pair['tx']]['tx_l2_bps'] = float(stats[device_pair['tx']]['tx_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_l2_bps'] = float(stats[device_pair['rx']]['rx_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 bs_logger("Device Pair: %s |   All TX   | packets=%s rate=%s l1_bps=%s l2_bps=%s" % (device_pair['path'], commify(stats[device_pair['tx']]['tx_packets']), commify(stats[device_pair['tx']]['tx_pps']), commify(stats[device_pair['tx']]['tx_l1_bps']), commify(stats[device_pair['tx']]['tx_l2_bps'])))
                                 bs_logger("Device Pair: %s |   All RX   | packets=%s rate=%s l1_bps=%s l2_bps=%s" % (device_pair['path'], commify(stats[device_pair['rx']]['rx_packets']), commify(stats[device_pair['rx']]['rx_pps']), commify(stats[device_pair['rx']]['rx_l1_bps']), commify(stats[device_pair['rx']]['rx_l2_bps'])))

                                 if trial_params['measure_latency']:
                                      stream_types.append('latency')
                            else:
                                 stream_types.append('default')
                                 if trial_params['measure_latency']:
                                      stream_types.append('latency')

                            for stream_type in stream_types:
                                 if device_pair['tx'] in streams and stream_type in streams[device_pair['tx']]:
                                      for pg_id, frame_size in zip(streams[device_pair['tx']][stream_type]['pg_ids'], streams[device_pair['tx']][stream_type]['frame_sizes']):
                                           if str(device_pair['tx']) in results['flow_stats'][str(pg_id)]['rx_pkts'] and int(results['flow_stats'][str(pg_id)]['rx_pkts'][str(device_pair['tx'])]):
                                                stats_error_append_pg_id(stats[device_pair['tx']], 'rx_invalid', pg_id)

                                           if str(device_pair['rx']) in results['flow_stats'][str(pg_id)]['tx_pkts'] and int(results['flow_stats'][str(pg_id)]['tx_pkts'][str(device_pair['rx'])]):
                                                stats_error_append_pg_id(stats[device_pair['rx']], 'tx_invalid', pg_id)

                                           if str(device_pair['tx']) in results['flow_stats'][str(pg_id)]['tx_pkts']:
                                                if not trial_params['use_device_stats']:
                                                     stats[device_pair['tx']]['tx_packets'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])])
                                                     stats['directional'][device_pair['direction']]['tx_packets'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])])
                                                     stats['directional'][device_pair['direction']]['active'] = True

                                                if stream_type == "latency":
                                                     stats[device_pair['tx']]['tx_latency_packets'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])])
                                           else:
                                                stats_error_append_pg_id(stats[device_pair['tx']], 'tx_missing', pg_id)

                                           if str(device_pair['rx']) in results["flow_stats"][str(pg_id)]["rx_pkts"]:
                                                if not trial_params['use_device_stats']:
                                                     stats[device_pair['rx']]['rx_packets'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])])
                                                     stats['directional'][device_pair['direction']]['rx_packets'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])])
                                                     stats['directional'][device_pair['direction']]['active'] = True

                                                if stream_type == "latency":
                                                     stats[device_pair['rx']]['rx_latency_packets'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])])

                                                     stats[device_pair['rx']]['rx_latency_average'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * float(results["latency"][str(pg_id)]["latency"]["average"])

                                                     if int(results["latency"][str(pg_id)]["err_cntrs"]["dup"]):
                                                          stats_error_append_pg_id(stats[device_pair['rx']], "latency_duplicate", pg_id)

                                                     if float(results["latency"][str(pg_id)]["latency"]["total_max"]) > stats[device_pair['rx']]['rx_latency_maximum']:
                                                          stats[device_pair['rx']]['rx_latency_maximum'] = float(results["latency"][str(pg_id)]["latency"]["total_max"])

                                                     if results["latency"][str(pg_id)]["latency"]["total_min"] != "N/A":
                                                          if stats[device_pair['rx']]['rx_latency_minimum'] == 0.0 or float(results["latency"][str(pg_id)]["latency"]["total_min"]) < stats[device_pair['rx']]['rx_latency_minimum']:
                                                               stats[device_pair['rx']]['rx_latency_minimum'] = float(results["latency"][str(pg_id)]["latency"]["total_min"])
                                           else:
                                                stats_error_append_pg_id(stats[device_pair['rx']], 'rx_missing', pg_id)

                                           if str(device_pair['tx']) in results["flow_stats"][str(pg_id)]["tx_pkts"] and str(device_pair['rx']) in results["flow_stats"][str(pg_id)]["rx_pkts"]:
                                                if not trial_params['use_device_stats']:
                                                     stats[device_pair['tx']]['tx_l1_bps'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])]) * (frame_size + tmp_stats[device_pair['tx']]['packet_overhead_bytes'])
                                                     stats[device_pair['rx']]['rx_l1_bps'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * (frame_size + tmp_stats[device_pair['tx']]['packet_overhead_bytes'])

                                                     stats[device_pair['tx']]['tx_l2_bps'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])]) * (frame_size - tmp_stats[device_pair['tx']]['crc_bytes'])
                                                     stats[device_pair['rx']]['rx_l2_bps'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * (frame_size - tmp_stats[device_pair['tx']]['crc_bytes'])

                                                if stream_type == "latency":
                                                     stats[device_pair['tx']]['tx_latency_l1_bps'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])]) * (frame_size + tmp_stats[device_pair['tx']]['packet_overhead_bytes'])
                                                     stats[device_pair['rx']]['rx_latency_l1_bps'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * (frame_size + tmp_stats[device_pair['tx']]['packet_overhead_bytes'])

                                                     stats[device_pair['tx']]['tx_latency_l2_bps'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])]) * (frame_size - tmp_stats[device_pair['tx']]['crc_bytes'])
                                                     stats[device_pair['rx']]['rx_latency_l2_bps'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * (frame_size - tmp_stats[device_pair['tx']]['crc_bytes'])

                                           if results["flow_stats"][str(pg_id)]["loss"]["pct"][device_pair['path']] != "N/A":
                                                stream_loss_pct = float(results["flow_stats"][str(pg_id)]["loss"]["pct"][device_pair['path']])
                                                if stream_loss_pct < 0:
                                                     tx_stream_packets = int(results["flow_stats"][str(pg_id)].get("tx_pkts", {}).get(str(device_pair['tx']), 0))
                                                     rx_stream_packets = int(results["flow_stats"][str(pg_id)].get("rx_pkts", {}).get(str(device_pair['rx']), 0))
                                                     if negative_packet_exceeds_tolerance(tx_stream_packets, rx_stream_packets, trial_params['negative_packet_loss_tolerance']):
                                                          stats_error_append_pg_id(stats[device_pair['rx']], 'rx_negative_loss', pg_id)
                                                elif stream_loss_pct == 100.0:
                                                     stats_error_append_pg_id(stats[device_pair['rx']], 'rx_total_loss', pg_id)
                                                elif stream_loss_pct > trial_params["max_loss_pct"]:
                                                     stats_error_append_pg_id(stats[device_pair['rx']], 'rx_loss', pg_id)


                            if not trial_params['use_device_stats'] and 'bits_per_byte' in tmp_stats[device_pair['tx']]:
                                 stats[device_pair['tx']]['tx_active'] = True
                                 stats[device_pair['rx']]['rx_active'] = True

                                 stats[device_pair['rx']]['rx_lost_packets'] = stats[device_pair['tx']]['tx_packets'] - stats[device_pair['rx']]['rx_packets']
                                 if stats[device_pair['tx']]['tx_packets']:
                                      stats[device_pair['rx']]['rx_lost_packets_pct'] = 100.0 * stats[device_pair['rx']]['rx_lost_packets'] / stats[device_pair['tx']]['tx_packets']

                                 stats[device_pair['tx']]['tx_pps'] = float(stats[device_pair['tx']]['tx_packets']) / float(results['global']['runtime'])
                                 stats[device_pair['rx']]['rx_pps'] = float(stats[device_pair['rx']]['rx_packets']) / float(results['global']['runtime'])

                                 stats[device_pair['rx']]['rx_lost_pps'] = float(stats[device_pair['rx']]['rx_lost_packets']) / float(results['global']['runtime'])

                                 stats[device_pair['tx']]['tx_l1_bps'] = float(stats[device_pair['tx']]['tx_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_l1_bps'] = float(stats[device_pair['rx']]['rx_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 stats[device_pair['tx']]['tx_l2_bps'] = float(stats[device_pair['tx']]['tx_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_l2_bps'] = float(stats[device_pair['rx']]['rx_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 bs_logger("Device Pair: %s |   All TX   | packets=%s rate=%s l1_bps=%s l2_bps=%s" % (device_pair['path'], commify(stats[device_pair['tx']]['tx_packets']), commify(stats[device_pair['tx']]['tx_pps']), commify(stats[device_pair['tx']]['tx_l1_bps']), commify(stats[device_pair['tx']]['tx_l2_bps'])))
                                 bs_logger("Device Pair: %s |   All RX   | packets=%s rate=%s l1_bps=%s l2_bps=%s" % (device_pair['path'], commify(stats[device_pair['rx']]['rx_packets']), commify(stats[device_pair['rx']]['rx_pps']), commify(stats[device_pair['rx']]['rx_l1_bps']), commify(stats[device_pair['rx']]['rx_l2_bps'])))

                            if trial_params['measure_latency'] and 'bits_per_byte' in tmp_stats[device_pair['tx']]:
                                 stats[device_pair['tx']]['tx_active'] = True
                                 stats[device_pair['rx']]['rx_active'] = True

                                 stats[device_pair['rx']]['rx_latency_lost_packets'] = stats[device_pair['tx']]['tx_latency_packets'] - stats[device_pair['rx']]['rx_latency_packets']
                                 stats[device_pair['rx']]['rx_latency_lost_packets_pct'] = 100.0 * stats[device_pair['rx']]['rx_latency_lost_packets'] / stats[device_pair['tx']]['tx_latency_packets']

                                 stats[device_pair['tx']]['tx_latency_pps'] = float(stats[device_pair['tx']]['tx_latency_packets']) / float(results['global']['runtime'])
                                 stats[device_pair['rx']]['rx_latency_pps'] = float(stats[device_pair['rx']]['rx_latency_packets']) / float(results['global']['runtime'])

                                 stats[device_pair['rx']]['rx_latency_lost_pps'] = float(stats[device_pair['rx']]['rx_latency_lost_packets']) / float(results['global']['runtime'])

                                 stats[device_pair['tx']]['tx_latency_l1_bps'] = float(stats[device_pair['tx']]['tx_latency_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_latency_l1_bps'] = float(stats[device_pair['rx']]['rx_latency_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 stats[device_pair['tx']]['tx_latency_l2_bps'] = float(stats[device_pair['tx']]['tx_latency_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_latency_l2_bps'] = float(stats[device_pair['rx']]['rx_latency_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 if float(stats[device_pair['rx']]['rx_latency_packets']):
                                      stats[device_pair['rx']]['rx_latency_average'] = stats[device_pair['rx']]['rx_latency_average'] / float(stats[device_pair['rx']]['rx_latency_packets'])
                                 else:
                                      # ERROR?
                                      stats[device_pair['rx']]['rx_latency_average'] = -1.0

                                 bs_logger("Device Pair: %s | Latency TX | packets=%s rate=%s l1_bps=%s l2_bps=%s" % (device_pair['path'], commify(stats[device_pair['tx']]['tx_latency_packets']), commify(stats[device_pair['tx']]['tx_latency_pps']), commify(stats[device_pair['tx']]['tx_latency_l1_bps']), commify(stats[device_pair['tx']]['tx_latency_l2_bps'])))
                                 bs_logger("Device Pair: %s | Latency RX | packets=%s rate=%s l1_bps=%s l2_bps=%s average=%s minimum=%s maximum=%s" % (device_pair['path'], commify(stats[device_pair['rx']]['rx_latency_packets']), commify(stats[device_pair['rx']]['rx_latency_pps']), commify(stats[device_pair['rx']]['rx_latency_l1_bps']), commify(stats[device_pair['rx']]['rx_latency_l2_bps']), commify(stats[device_pair['rx']]['rx_latency_average']), commify(stats[device_pair['rx']]['rx_latency_minimum']), commify(stats[device_pair['rx']]['rx_latency_maximum'])))

                       for direction in stats['directional']:
                            if stats['directional'][direction]['active']:
                                 stats['directional'][direction]['rx_lost_packets'] = stats['directional'][direction]['tx_packets'] - stats['directional'][direction]['rx_packets']
                                 if stats['directional'][direction]['tx_packets']:
                                      stats['directional'][direction]['rx_lost_packets_pct'] = 100.0 * stats['directional'][direction]['rx_lost_packets'] / stats['directional'][direction]['tx_packets']

                       continue

             elif trial_params['traffic_generator'] == 'trex-txrx-profile':
                  m = re.search(r"PARSABLE RESULT:\s+(.*)$", line)
                  if m:
                       if secondary_close_file:
                            secondary_output_file.write(line)
                       else:
                            print(line.rstrip('\n'))

                       results = json.loads(m.group(1))
                       detailed_stats['stats'] = copy.deepcopy(results)

                       stats['global'] = dict()

                       if 'trial_start' in results:
                            stats['trial_start'] = results['trial_start']
                       if 'trial_stop' in results:
                            stats['trial_stop'] = results['trial_stop']
                       stats['global']['runtime'] = results['global']['runtime']
                       stats['global']['timeout'] = results['global']['timeout']
                       stats['global']['early_exit'] = results['global']['early_exit']
                       stats['global']['force_quit'] = results['global']['force_quit']
                       stats['global']['queue_full'] = results['global'].get('queue_full', 0)

                       stream_types = []
                       stream_types.append('default')
                       if trial_params['measure_latency']:
                            stream_types.append('latency')

                       for device_pair in trial_params['test_dev_pairs']:
                            examined_pg_ids = []

                            for stream_type in stream_types:
                                 if device_pair['tx'] in streams and stream_type in streams[device_pair['tx']]:
                                      for pg_id, frame_size, traffic_type in zip(streams[device_pair['tx']][stream_type]['pg_ids'], streams[device_pair['tx']][stream_type]['frame_sizes'], streams[device_pair['tx']][stream_type]['traffic_type']):
                                           if pg_id in examined_pg_ids:
                                                continue
                                           else:
                                                examined_pg_ids.append(pg_id)

                                           if str(device_pair['tx']) in results['flow_stats'][str(pg_id)]['rx_pkts'] and int(results['flow_stats'][str(pg_id)]['rx_pkts'][str(device_pair['tx'])]):
                                                stats_error_append_pg_id(stats[device_pair['tx']], 'rx_invalid', pg_id)

                                           if str(device_pair['rx']) in results['flow_stats'][str(pg_id)]['tx_pkts'] and int(results['flow_stats'][str(pg_id)]['tx_pkts'][str(device_pair['rx'])]):
                                                stats_error_append_pg_id(stats[device_pair['rx']], 'tx_invalid', pg_id)

                                           if str(device_pair['tx']) in results['flow_stats'][str(pg_id)]['tx_pkts']:
                                                stats[device_pair['tx']]['tx_packets'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])])
                                                if traffic_type == 'measurement':
                                                     stats['directional'][device_pair['direction']]['tx_packets'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])])
                                                     stats['directional'][device_pair['direction']]['active'] = True

                                                if stream_type == "latency":
                                                     stats[device_pair['tx']]['tx_latency_packets'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])])
                                                     if traffic_type == 'measurement':
                                                          stats['directional'][device_pair['direction']]['tx_packets'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])])
                                                          stats['directional'][device_pair['direction']]['active'] = True
                                           else:
                                                stats_error_append_pg_id(stats[device_pair['tx']], 'tx_missing', pg_id)

                                           if str(device_pair['rx']) in results["flow_stats"][str(pg_id)]["rx_pkts"]:
                                                stats[device_pair['rx']]['rx_packets'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])])
                                                if traffic_type == 'measurement':
                                                     stats['directional'][device_pair['direction']]['rx_packets'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])])
                                                     stats['directional'][device_pair['direction']]['active'] = True

                                                if stream_type == "latency":
                                                     stats[device_pair['rx']]['rx_latency_packets'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])])
                                                     if traffic_type == 'measurement':
                                                          stats['directional'][device_pair['direction']]['rx_packets'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])])
                                                          stats['directional'][device_pair['direction']]['active'] = True

                                                     stats[device_pair['rx']]['rx_latency_average'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * float(results["latency"][str(pg_id)]["latency"]["average"])

                                                     if int(results["latency"][str(pg_id)]["err_cntrs"]["dup"]):
                                                          stats_error_append_pg_id(stats[device_pair['rx']], "latency_duplicate", pg_id)

                                                     if float(results["latency"][str(pg_id)]["latency"]["total_max"]) > stats[device_pair['rx']]['rx_latency_maximum']:
                                                          stats[device_pair['rx']]['rx_latency_maximum'] = float(results["latency"][str(pg_id)]["latency"]["total_max"])

                                                     if results["latency"][str(pg_id)]["latency"]["total_min"] != "N/A":
                                                          if stats[device_pair['rx']]['rx_latency_minimum'] == 0.0 or float(results["latency"][str(pg_id)]["latency"]["total_min"]) < stats[device_pair['rx']]['rx_latency_minimum']:
                                                               stats[device_pair['rx']]['rx_latency_minimum'] = float(results["latency"][str(pg_id)]["latency"]["total_min"])
                                           else:
                                                stats_error_append_pg_id(stats[device_pair['rx']], 'rx_missing', pg_id)

                                           if str(device_pair['tx']) in results["flow_stats"][str(pg_id)]["tx_pkts"] and str(device_pair['rx']) in results["flow_stats"][str(pg_id)]["rx_pkts"]:
                                                stats[device_pair['tx']]['tx_l1_bps'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])]) * (frame_size + tmp_stats[device_pair['tx']]['packet_overhead_bytes'])
                                                stats[device_pair['rx']]['rx_l1_bps'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * (frame_size + tmp_stats[device_pair['tx']]['packet_overhead_bytes'])

                                                stats[device_pair['tx']]['tx_l2_bps'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])]) * (frame_size - tmp_stats[device_pair['tx']]['crc_bytes'])
                                                stats[device_pair['rx']]['rx_l2_bps'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * (frame_size - tmp_stats[device_pair['tx']]['crc_bytes'])

                                                if stream_type == "latency":
                                                     stats[device_pair['tx']]['tx_latency_l1_bps'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])]) * (frame_size + tmp_stats[device_pair['tx']]['packet_overhead_bytes'])
                                                     stats[device_pair['rx']]['rx_latency_l1_bps'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * (frame_size + tmp_stats[device_pair['tx']]['packet_overhead_bytes'])

                                                     stats[device_pair['tx']]['tx_latency_l2_bps'] += int(results["flow_stats"][str(pg_id)]["tx_pkts"][str(device_pair['tx'])]) * (frame_size - tmp_stats[device_pair['tx']]['crc_bytes'])
                                                     stats[device_pair['rx']]['rx_latency_l2_bps'] += int(results["flow_stats"][str(pg_id)]["rx_pkts"][str(device_pair['rx'])]) * (frame_size - tmp_stats[device_pair['tx']]['crc_bytes'])

                                           if results["flow_stats"][str(pg_id)]["loss"]["pct"][device_pair['path']] != "N/A":
                                                stream_loss_pct = float(results["flow_stats"][str(pg_id)]["loss"]["pct"][device_pair['path']])
                                                if stream_loss_pct < 0:
                                                     tx_stream_packets = int(results["flow_stats"][str(pg_id)].get("tx_pkts", {}).get(str(device_pair['tx']), 0))
                                                     rx_stream_packets = int(results["flow_stats"][str(pg_id)].get("rx_pkts", {}).get(str(device_pair['rx']), 0))
                                                     if negative_packet_exceeds_tolerance(tx_stream_packets, rx_stream_packets, trial_params['negative_packet_loss_tolerance']):
                                                          stats_error_append_pg_id(stats[device_pair['rx']], 'rx_negative_loss', pg_id)
                                                elif traffic_type == 'measurement':
                                                     if stream_loss_pct == 100.0:
                                                          stats_error_append_pg_id(stats[device_pair['rx']], 'rx_total_loss', pg_id)
                                                     elif stream_loss_pct > trial_params["max_loss_pct"]:
                                                          stats_error_append_pg_id(stats[device_pair['rx']], 'rx_loss', pg_id)
                                                elif traffic_type == 'ddos':
                                                     if stream_loss_pct != 100.0:
                                                          stats_error_append_pg_id(stats[device_pair['rx']], 'ddos_rx', pg_id)

                            if 'bits_per_byte' in tmp_stats[device_pair['tx']]:
                                 stats[device_pair['tx']]['tx_active'] = True
                                 stats[device_pair['rx']]['rx_active'] = True

                                 stats[device_pair['rx']]['rx_lost_packets'] = stats[device_pair['tx']]['tx_packets'] - stats[device_pair['rx']]['rx_packets']
                                 if stats[device_pair['tx']]['tx_packets']:
                                      stats[device_pair['rx']]['rx_lost_packets_pct'] = 100.0 * stats[device_pair['rx']]['rx_lost_packets'] / stats[device_pair['tx']]['tx_packets']

                                 stats[device_pair['tx']]['tx_pps'] = float(stats[device_pair['tx']]['tx_packets']) / float(results['global']['runtime'])
                                 stats[device_pair['rx']]['rx_pps'] = float(stats[device_pair['rx']]['rx_packets']) / float(results['global']['runtime'])

                                 stats[device_pair['rx']]['rx_lost_pps'] = float(stats[device_pair['rx']]['rx_lost_packets']) / float(results['global']['runtime'])

                                 stats[device_pair['tx']]['tx_l1_bps'] = float(stats[device_pair['tx']]['tx_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_l1_bps'] = float(stats[device_pair['rx']]['rx_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 stats[device_pair['tx']]['tx_l2_bps'] = float(stats[device_pair['tx']]['tx_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_l2_bps'] = float(stats[device_pair['rx']]['rx_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 bs_logger("Device Pair: %s |   All TX   | packets=%s rate=%s l1_bps=%s l2_bps=%s" % (device_pair['path'], commify(stats[device_pair['tx']]['tx_packets']), commify(stats[device_pair['tx']]['tx_pps']), commify(stats[device_pair['tx']]['tx_l1_bps']), commify(stats[device_pair['tx']]['tx_l2_bps'])))
                                 bs_logger("Device Pair: %s |   All RX   | packets=%s rate=%s l1_bps=%s l2_bps=%s" % (device_pair['path'], commify(stats[device_pair['rx']]['rx_packets']), commify(stats[device_pair['rx']]['rx_pps']), commify(stats[device_pair['rx']]['rx_l1_bps']), commify(stats[device_pair['rx']]['rx_l2_bps'])))

                            if trial_params['measure_latency'] and 'bits_per_byte' in tmp_stats[device_pair['tx']]:
                                 stats[device_pair['tx']]['tx_active'] = True
                                 stats[device_pair['rx']]['rx_active'] = True

                                 stats[device_pair['rx']]['rx_latency_lost_packets'] = stats[device_pair['tx']]['tx_latency_packets'] - stats[device_pair['rx']]['rx_latency_packets']
                                 if stats[device_pair['tx']]['tx_latency_packets']:
                                      stats[device_pair['rx']]['rx_latency_lost_packets_pct'] = 100.0 * stats[device_pair['rx']]['rx_latency_lost_packets'] / stats[device_pair['tx']]['tx_latency_packets']
                                 else:
                                      stats[device_pair['rx']]['rx_latency_lost_packets_pct'] = 0.0

                                 stats[device_pair['tx']]['tx_latency_pps'] = float(stats[device_pair['tx']]['tx_latency_packets']) / float(results['global']['runtime'])
                                 stats[device_pair['rx']]['rx_latency_pps'] = float(stats[device_pair['rx']]['rx_latency_packets']) / float(results['global']['runtime'])

                                 stats[device_pair['rx']]['rx_latency_lost_pps'] = float(stats[device_pair['rx']]['rx_latency_lost_packets']) / float(results['global']['runtime'])

                                 stats[device_pair['tx']]['tx_latency_l1_bps'] = float(stats[device_pair['tx']]['tx_latency_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_latency_l1_bps'] = float(stats[device_pair['rx']]['rx_latency_l1_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 stats[device_pair['tx']]['tx_latency_l2_bps'] = float(stats[device_pair['tx']]['tx_latency_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']
                                 stats[device_pair['rx']]['rx_latency_l2_bps'] = float(stats[device_pair['rx']]['rx_latency_l2_bps']) / float(results['global']['runtime']) * tmp_stats[device_pair['tx']]['bits_per_byte']

                                 if float(stats[device_pair['rx']]['rx_latency_packets']):
                                      stats[device_pair['rx']]['rx_latency_average'] = stats[device_pair['rx']]['rx_latency_average'] / float(stats[device_pair['rx']]['rx_latency_packets'])
                                 else:
                                      # ERROR?
                                      stats[device_pair['rx']]['rx_latency_average'] = -1.0

                                 bs_logger("Device Pair: %s | Latency TX | packets=%s rate=%s l1_bps=%s l2_bps=%s" % (device_pair['path'], commify(stats[device_pair['tx']]['tx_latency_packets']), commify(stats[device_pair['tx']]['tx_latency_pps']), commify(stats[device_pair['tx']]['tx_latency_l1_bps']), commify(stats[device_pair['tx']]['tx_latency_l2_bps'])))
                                 bs_logger("Device Pair: %s | Latency RX | packets=%s rate=%s l1_bps=%s l2_bps=%s average=%s minimum=%s maximum=%s" % (device_pair['path'], commify(stats[device_pair['rx']]['rx_latency_packets']), commify(stats[device_pair['rx']]['rx_latency_pps']), commify(stats[device_pair['rx']]['rx_latency_l1_bps']), commify(stats[device_pair['rx']]['rx_latency_l2_bps']), commify(stats[device_pair['rx']]['rx_latency_average']), commify(stats[device_pair['rx']]['rx_latency_minimum']), commify(stats[device_pair['rx']]['rx_latency_maximum'])))

                       for direction in stats['directional']:
                            if stats['directional'][direction]['active']:
                                 stats['directional'][direction]['rx_lost_packets'] = stats['directional'][direction]['tx_packets'] - stats['directional'][direction]['rx_packets']
                                 if stats['directional'][direction]['tx_packets']:
                                      stats['directional'][direction]['rx_lost_packets_pct'] = 100.0 * stats['directional'][direction]['rx_lost_packets'] / stats['directional'][direction]['tx_packets']

                       continue

             elif trial_params['traffic_generator'] == 'trex-astf':
                  if line.rstrip('\n') == "Connection severed":
                       exit_event.set()
                       do_loop = False
                       continue

                  # Echo key trex-astf.py milestones to the main log for visibility
                  stripped = line.rstrip('\n')
                  if 'CPS stable' in stripped or 'ramp-up' in stripped or 'ERROR:' in stripped or 'WARNING:' in stripped:
                       bs_logger(stripped, prefix="%03d" % trial_params['trial'])

                  m = re.search(r"PARSABLE RESULT:\s+(.*)$", line)
                  if m:
                       if secondary_close_file:
                            secondary_output_file.write(line)
                       else:
                            print(line.rstrip('\n'))

                       results = json.loads(m.group(1))
                       detailed_stats['stats'] = copy.deepcopy(results)

                       if 'trial_start' in results:
                            stats['trial_start'] = results['trial_start']
                       if 'trial_stop' in results:
                            stats['trial_stop'] = results['trial_stop']

                       stats['global'] = dict()
                       stats['global']['runtime']    = results['global']['runtime']
                       stats['global']['timeout']    = results['global'].get('timeout', False)
                       stats['global']['early_exit'] = results['global'].get('early_exit', False)
                       stats['global']['force_quit'] = results['global'].get('force_quit', False)
                       stats['global']['tx_cps']     = results['global'].get('tx_cps', 0.0)
                       stats['global']['active_flows']= results['global'].get('active_flows', 0)

                       # Extract and normalize ASTF-specific stats using shared library
                       from trex_astf_lib import extract_astf_stats
                       stats['astf'] = extract_astf_stats(results)

                       bs_logger("ASTF trial stats: CPS=%.0f active_flows=%d error_pct=%.4f%% retransmit_pct=%.4f%%" % (
                            stats['astf']['cps'],
                            stats['astf']['active_flows'],
                            stats['astf']['connection_error_pct'],
                            stats['astf']['retransmit_pct']))

                       if stats['astf']['has_astf_errors']:
                            bs_logger("ASTF error counters detected: %s" % str(stats['astf']['astf_error_detail']))

                       continue

             if primary_close_file:
                  primary_output_file.write(line)
             else:
                  print(line.rstrip('\n'))

    if primary_close_file:
         primary_output_file.close()

    if secondary_close_file:
         secondary_output_file.close()

    if tertiary_close_file:
         tertiary_output_file.close()

    return(0)

def print_stats(trial_params, stats):
     if t_global.args.traffic_generator == 'null-txrx':
          string = ""

          string += '[\n'
          string += dump_json_readable(stats[0])
          string += '\n,\n'
          string += dump_json_readable(stats[1])
          string += '\n]\n'

          bs_logger(string)
     elif t_global.args.traffic_generator in ('trex-txrx', 'trex-txrx-profile'):
          string = ""

          string += '[\n'
          port = 0
          while port <= trial_params['max_port']:
               if port in stats:
                    string += dump_json_readable(stats[port])
               else:
                    string += dump_json_readable(trial_params['null_stats'])
               if port < trial_params['max_port']:
                    string += '\n,\n'
               port += 1
          string += '\n]\n'

          bs_logger(string)

     elif t_global.args.traffic_generator == 'trex-astf':
          astf = stats.get('astf', {})
          from trex_astf_lib import ASTF_MULTIPLIER as _ASTF_MULT
          target_cps = trial_params.get('rate', 0) * _ASTF_MULT
          bs_logger("ASTF Trial: CPS=%s (target=%s)" % (
               commify(astf.get('cps', 0.0)), commify(target_cps)))
          bs_logger("ASTF Trial: active_flows=%s  established=%s" % (
               commify(astf.get('active_flows', 0)),
               commify(astf.get('established_flows', 0))))
          bs_logger("ASTF Trial: TX: packets=%s  pps=%s  l7_bps=%s  l2_bps=%s" % (
               commify(astf.get('tx_packets', 0)),
               commify(astf.get('tx_pps', 0.0)),
               commify(astf.get('tx_l7_bps', 0.0)),
               commify(astf.get('tx_bps', 0.0))))
          bs_logger("ASTF Trial: RX: packets=%s  pps=%s  l7_bps=%s  l2_bps=%s" % (
               commify(astf.get('rx_packets', 0)),
               commify(astf.get('rx_pps', 0.0)),
               commify(astf.get('rx_l7_bps', 0.0)),
               commify(astf.get('rx_bps', 0.0))))
          bs_logger("ASTF Trial: TCP: attempts=%s  connects=%s  drops=%s  retransmits=%s" % (
               commify(astf.get('connections_attempted', 0)),
               commify(astf.get('connections_established', 0)),
               commify(astf.get('connections_dropped', 0)),
               commify(astf.get('tcp_retransmit_packets', 0))))
          bs_logger("ASTF Trial: UDP: tx_pkts=%s  rx_pkts=%s" % (
               commify(astf.get('udp_tx_packets', 0)),
               commify(astf.get('udp_rx_packets', 0))))
          bs_logger("ASTF Trial: Server: accepts=%s  connects=%s  drops=%s" % (
               commify(astf.get('server_accepts', 0)),
               commify(astf.get('server_connects', 0)),
               commify(astf.get('server_drops', 0))))
          bs_logger("ASTF Trial: error_pct=%.4f%%  retransmit_pct=%.4f%%  out_of_order_pct=%.4f%%  tcp_overhead=%.1f%%" % (
               astf.get('connection_error_pct', 0.0),
               astf.get('retransmit_pct', 0.0),
               astf.get('out_of_order_pct', 0.0),
               astf.get('tcp_overhead_pct', 0.0)))
          # TCP wire-level detail
          if astf.get('tcp_snd_total', 0) > 0:
               bs_logger("ASTF Trial: TCP wire: total_pkts=%s  data=%s  ctrl(SYN/FIN)=%s  acks=%s  payload_bytes=%s" % (
                    commify(astf.get('tcp_snd_total', 0)),
                    commify(astf.get('tcp_retransmit_packets', 0) + astf.get('connections_established', 0)),
                    commify(astf.get('tcp_snd_ctrl', 0)),
                    commify(astf.get('tcp_snd_acks', 0)),
                    commify(astf.get('tcp_snd_bytes', 0))))
          # TCP RTT/RTO from get_flow_info() sampling
          if astf.get('tcp_rtt_avg_usec', 0) > 0:
               bs_logger("ASTF Trial: TCP RTT: avg=%.1f min=%.1f max=%.1f usec  RTO: avg=%.1f usec" % (
                    astf.get('tcp_rtt_avg_usec', 0.0),
                    astf.get('tcp_rtt_min_usec', 0.0),
                    astf.get('tcp_rtt_max_usec', 0.0),
                    astf.get('tcp_rto_avg_usec', 0.0)))
          # Error-scenario counters (only log if non-zero)
          err_counters = []
          if astf.get('tcp_keepalive_drops', 0) > 0:
               err_counters.append("keepalive_drops=%s" % commify(astf['tcp_keepalive_drops']))
          if astf.get('tcp_persist_drops', 0) > 0:
               err_counters.append("persist_drops=%s" % commify(astf['tcp_persist_drops']))
          if astf.get('tcp_retransmit_timeouts', 0) > 0:
               err_counters.append("retx_timeouts=%s" % commify(astf['tcp_retransmit_timeouts']))
          if astf.get('tcp_syn_retransmit_timeouts', 0) > 0:
               err_counters.append("syn_retx_timeouts=%s" % commify(astf['tcp_syn_retransmit_timeouts']))
          if astf.get('tcp_conn_drops', 0) > 0:
               err_counters.append("conn_drops=%s" % commify(astf['tcp_conn_drops']))
          if err_counters:
               bs_logger("ASTF Trial: TCP errors: %s" % "  ".join(err_counters))
          # ICMP Latency (if latency_pps > 0)
          if astf.get('latency_avg_usec', 0) > 0:
               bs_logger("ASTF Trial: Latency: avg=%sus  min=%sus  max=%sus  jitter=%sus" % (
                    commify(astf.get('latency_avg_usec', 0.0)),
                    commify(astf.get('latency_min_usec', 0.0)),
                    commify(astf.get('latency_max_usec', 0.0)),
                    commify(astf.get('latency_jitter_usec', 0.0))))
          # Per-port stats (if available)
          for ps in astf.get('port_stats', []):
               if isinstance(ps, dict) and ps.get('opackets', 0) > 0:
                    bs_logger("ASTF Trial: Port %d: TX=%s pkts (%s bytes)  RX=%s pkts (%s bytes)" % (
                         ps.get('port', -1),
                         commify(ps.get('opackets', 0)), commify(ps.get('obytes', 0)),
                         commify(ps.get('ipackets', 0)), commify(ps.get('ibytes', 0))))
          # Per-template stats (if available)
          for tg_name, tg in astf.get('template_stats', {}).items():
               if isinstance(tg, dict):
                    tcp_a = tg.get('tcps_connattempt', 0)
                    udp_c = tg.get('udps_connects', 0)
                    if tcp_a > 0 or udp_c > 0:
                         bs_logger("ASTF Trial: Template '%s': tcp_attempts=%s tcp_connects=%s tcp_drops=%s udp_connects=%s" % (
                              tg_name, commify(tcp_a), commify(tg.get('tcps_connects', 0)),
                              commify(tg.get('tcps_drops', 0)), commify(udp_c)))

def setup_config_var(variable, value, trial_params, config_tag = True, silent = False):
     trial_params[variable] = value

     if config_tag:
          bs_logger("CONFIG | %s=%s" % (variable, value))
     else:
          if not silent:
               bs_logger("%s=%s" % (variable, value))

def evaluate_trial_astf(trial_params, trial_stats):
     """
     Pass/fail evaluation for TRex ASTF (stateful) trials.

     Phase 1: Zero traffic abort -- no connections were attempted.
     Phase 2: ASTF internal error counters -- any non-zero = definitive problem.
     Phase 3: Connection error rate exceeds threshold.
     Phase 4: TCP retransmit rate exceeds threshold (optional).
     Phase 5: UDP packet drop rate exceeds threshold (optional, mixed mode).
     Phase 6: CPS rate info -- logged but NOT enforced (ASTF CPS is imprecise).
     Phase 7: Global timeout, early_exit, force_quit.
     """
     from trex_astf_lib import ASTF_MULTIPLIER

     trial_result = 'pass'
     astf = trial_stats.get('astf', {})
     global_stats = trial_stats.get('global', {})

     # Phase 1: Hard abort -- no traffic at all (TCP or UDP)
     # connections_attempted combines tcps_connattempt + udps_connects;
     # tx_packets is a fallback check for any packet activity
     total_activity = astf.get('connections_attempted', 0) + astf.get('tx_packets', 0)
     if total_activity == 0:
          trial_result = 'abort'
          bs_logger("\t(ASTF Phase 1: zero traffic (no connections and no packets), trial result: %s)" % trial_result)

     # Phase 1b: Traffic collapse detection -- CPS near zero with no connections
     # This catches the case where traffic started during ramp-up but collapsed
     # before the measurement window (e.g., DUT overloaded). After clear_stats(),
     # the measurement window sees only ICMP probes (tx_packets > 0) but zero
     # ASTF connections. Without this check, the trial would falsely pass.
     elif astf.get('cps', 0) < 1.0 and astf.get('connections_attempted', 0) == 0:
          trial_result = 'fail'
          bs_logger("\t(ASTF Phase 1b: CPS=%.1f with zero connections during measurement -- traffic collapsed, trial result: %s)" % (
               astf.get('cps', 0), trial_result))

     # Phase 1c: Flow table saturation detection
     # When active_flows reaches astf-max-flows, TRex cannot create new connections.
     # The CPS measurement becomes unreliable (throttled by flow table, not DUT).
     # This is critical for UDP where flows don't close actively.
     if trial_result == 'pass' and trial_params.get('astf_max_flows', 0) > 0:
          saturation_threshold = trial_params['astf_max_flows'] * 0.95
          if astf.get('active_flows', 0) >= saturation_threshold:
               trial_result = 'fail'
               bs_logger("\t(ASTF Phase 1c: flow table saturated: active=%s >= 95%% of max=%s, "
                         "CPS measurement unreliable, trial result: %s)" % (
                         commify(astf.get('active_flows', 0)),
                         commify(trial_params['astf_max_flows']),
                         trial_result))

     # Phase 2: Catastrophic ASTF errors only (flow overflow, throttling, routing)
     # Non-catastrophic counters (SYN retransmits, keepalive drops) are normal
     # operational behavior in OVS-DPDK/NAT/firewall deployments and are evaluated
     # by their percentage impact in Phases 3-4 instead of hard-failing here.
     # Counters listed in --astf-ignore-errors are excluded from the catastrophic set.
     if trial_result == 'pass' and astf.get('has_astf_errors', False):
          ignore_list = trial_params.get('astf_ignore_errors', '')
          ignore_set = set(x.strip() for x in ignore_list.split(',') if x.strip())
          catastrophic = {'err_flow_overflow', 'err_cwf', 'err_s_nf_throttled',
                          'err_no_memory', 'err_dport_map'} - ignore_set
          err_detail = astf.get('astf_error_detail', {})
          has_catastrophic = bool(catastrophic & set(err_detail.keys()))
          if has_catastrophic:
               trial_result = 'fail'
               bs_logger("\t(ASTF Phase 2: catastrophic error counters: %s, trial result: %s)" % (
                    str({k: v for k, v in err_detail.items() if k in catastrophic}), trial_result))
          else:
               ignored_found = set(err_detail.keys()) & ignore_set
               if ignored_found:
                    bs_logger("\t(ASTF Phase 2: ignored counters per --astf-ignore-errors: %s)" % str(ignored_found))
               bs_logger("\t(ASTF Phase 2: non-critical error counters (evaluated in Phase 3/4): %s)" % (
                    str(err_detail)))

     # Phase 3: Connection error rate
     if trial_result == 'pass' and astf.get('connection_error_pct', 0.0) > trial_params['astf_max_error_pct']:
          trial_result = 'fail'
          bs_logger("\t(ASTF Phase 3: connection error pct %.4f%% > max %.4f%%, drops=%s/%s attempts, trial result: %s)" % (
               astf['connection_error_pct'],
               trial_params['astf_max_error_pct'],
               commify(astf.get('connections_dropped', 0)),
               commify(astf.get('connections_attempted', 0)),
               trial_result))

     # Phase 4: TCP retransmit rate (only if threshold configured)
     if trial_result == 'pass' and trial_params.get('astf_max_retransmit_pct', 0.0) > 0.0:
          if astf.get('retransmit_pct', 0.0) > trial_params['astf_max_retransmit_pct']:
               trial_result = 'fail'
               bs_logger("\t(ASTF Phase 4: retransmit pct %.4f%% > max %.4f%%, retransmits=%s packets, trial result: %s)" % (
                    astf['retransmit_pct'],
                    trial_params['astf_max_retransmit_pct'],
                    commify(astf.get('tcp_retransmit_packets', 0)),
                    trial_result))

     # Phase 5: UDP packet drop rate (pure UDP and mixed mode)
     if trial_result == 'pass' and trial_params.get('astf_protocol', 'tcp') in ('udp', 'mixed'):
          udp_drop = astf.get('udp_drop_pct', 0.0)
          udp_threshold = trial_params.get('astf_max_udp_drop_pct', 0.0)
          if udp_threshold <= 0:
               udp_threshold = trial_params['astf_max_error_pct']
          if udp_drop > udp_threshold:
               trial_result = 'fail'
               bs_logger("\t(ASTF Phase 5: UDP drop pct %.4f%% > max %.4f%%, udp_tx=%s udp_rx=%s, trial result: %s)" % (
                    udp_drop, udp_threshold,
                    commify(astf.get('udp_tx_packets', 0)),
                    commify(astf.get('udp_rx_packets', 0)),
                    trial_result))

     # Phase 6: CPS under-delivery detection
     # Fails if actual CPS is far below target (indicates flow saturation, DUT collapse,
     # or other systemic issue). The default 50% threshold catches catastrophic
     # under-delivery while allowing the normal 5-10% TCP scheduling variance.
     if trial_result == 'pass':
          actual_cps = astf.get('cps', 0.0)
          if trial_params.get('rate_unit') == 'cps':
               target_cps = trial_params['rate']
          else:
               target_cps = trial_params['rate'] * ASTF_MULTIPLIER
          max_deviation = trial_params.get('astf_max_cps_deviation_pct', 50.0)
          if target_cps > 0:
               deviation_pct = (target_cps - actual_cps) / target_cps * 100.0
               if max_deviation > 0 and deviation_pct > max_deviation:
                    trial_result = 'fail'
                    bs_logger("\t(ASTF Phase 6: CPS under-delivery %.1f%% > max %.1f%% "
                              "(target=%s actual=%s), trial result: %s)" % (
                              deviation_pct, max_deviation,
                              commify(target_cps), commify(actual_cps), trial_result))
               else:
                    bs_logger("\t(ASTF Phase 6: CPS rate info: target=%.0f actual=%.0f "
                              "deviation=%.2f%% (max allowed=%.0f%%))" % (
                              target_cps, actual_cps, deviation_pct, max_deviation))

     # Phase 7: Global timeout / early_exit / force_quit
     if global_stats.get('force_quit', False):
          trial_result = 'quit'
          bs_logger("\t(ASTF Phase 7: force_quit received, trial result: %s)" % trial_result)
          return trial_result
     if global_stats.get('timeout', False):
          if trial_result == 'pass':
               trial_result = 'retry-to-fail'
               bs_logger("\t(ASTF Phase 7: trial timed out, trial result: %s)" % trial_result)
     if global_stats.get('early_exit', False):
          if trial_result == 'pass':
               trial_result = 'fail'
               bs_logger("\t(ASTF Phase 7: early_exit received, trial result: %s)" % trial_result)

     # Convert abort to quit (matching STL evaluate_trial behavior at lines 2688+).
     # Without this, 'abort' falls through the main loop without adjusting rate,
     # causing an infinite retry at zero-traffic conditions.
     if trial_result == 'abort':
          if trial_params['trial_mode'] == 'warmup':
               trial_result = 'pass'
               bs_logger("\t(ASTF: abort during warmup overridden to pass)")
          else:
               trial_result = 'quit'
               bs_logger(error("(ASTF: aborting binary search due to zero traffic, trial result: %s)" % trial_result))

     # Warmup override
     if trial_params['trial_mode'] == 'warmup':
          trial_result = 'pass'
          bs_logger("\t(ASTF warmup trial: results ignored, trial result: %s)" % trial_result)

     bs_logger("\t(ASTF evaluation complete: CPS=%.0f active_flows=%d error_pct=%.4f%% retransmit_pct=%.4f%% trial_result: %s)" % (
          astf.get('cps', 0.0),
          astf.get('active_flows', 0),
          astf.get('connection_error_pct', 0.0),
          astf.get('retransmit_pct', 0.0),
          trial_result))

     return trial_result


def evaluate_trial(trial_params, trial_stats):
     bs_logger("(Evaluating trial)")

     # ASTF evaluation uses a completely separate logic path from STL.
     # It returns early so no STL-specific code runs.
     if trial_params['traffic_generator'] == 'trex-astf':
          return evaluate_trial_astf(trial_params, trial_stats)

     trial_result = 'pass'
     total_tx_packets = 0
     total_rx_packets = 0

     for dev_pair in trial_params['test_dev_pairs']:
          if trial_stats[dev_pair['tx']]['tx_active'] and trial_stats[dev_pair['tx']]['tx_packets'] == 0:
               trial_result = 'abort'
               bs_logger("\t(critical requirement failure, no packets were transmitted between device pair: %d -> %d, trial result: %s)" %
                         (dev_pair['tx'],
                          dev_pair['rx'],
                          trial_result))

          if trial_stats[dev_pair['rx']]['rx_active'] and trial_stats[dev_pair['rx']]['rx_packets'] == 0:
               trial_result = 'abort'
               bs_logger("\t(critical requirement failure, no packets were received between device pair: %d -> %d, trial result: %s)" %
                         (dev_pair['tx'],
                          dev_pair['rx'],
                          trial_result))

          if 'tx_invalid_error' in trial_stats[dev_pair['rx']]:
               trial_result = 'abort'
               bs_logger("\t(critical requirement failure, packets were transmitted on an incorrect port between device pair: %d -> %d, pg_ids: [%s], trial result: %s)" %
                         (dev_pair['tx'],
                          dev_pair['rx'],
                          trial_stats[dev_pair['rx']]['tx_invalid_error'],
                          trial_result))

          if 'rx_invalid_error' in trial_stats[dev_pair['tx']]:
               trial_result = 'abort'
               bs_logger("\t(critical requirement failure, packets were received on an incorrect port between device pair: %d -> %d, pg_ids: [%s], trial result: %s)" %
                         (dev_pair['tx'],
                          dev_pair['rx'],
                          trial_stats[dev_pair['tx']]['rx_invalid_error'],
                          trial_result))

          if 'latency_duplicate_error' in trial_stats[dev_pair['rx']]:
               if trial_params['duplicate_packet_failure_mode'] == 'quit':
                    trial_result = 'abort'
                    bs_logger("\t(critical requirement failure, duplicate latency packets detected, device pair: %d -> %d, pg_ids: [%s], trial result: %s)" %
                              (dev_pair['tx'],
                               dev_pair['rx'],
                               trial_stats[dev_pair['rx']]['latency_duplicate_error'],
                               trial_result))
               else:
                    bs_logger("\t(trial information, duplicate latency packets detected, device pair: %d -> %d, pg_ids: [%s])" %
                              (dev_pair['tx'],
                               dev_pair['rx'],
                               trial_stats[dev_pair['rx']]['latency_duplicate_error']))

          if 'rx_total_loss_error' in trial_stats[dev_pair['rx']]:
               if trial_params['loss_granularity'] == 'segment':
                    trial_result = 'abort'
                    bs_logger("\t(critical requirement failure, individual stream 100%% RX packet loss , device pair: %d -> %d, pg_ids: [%s], trial result: %s)" %
                              (dev_pair['tx'],
                               dev_pair['rx'],
                               trial_stats[dev_pair['rx']]['rx_total_loss_error'],
                               trial_result))
               elif trial_params['loss_granularity'] == 'direction':
                    bs_logger("\t(trial information, individual stream 100%% RX packet loss , device pair: %d -> %d, pg_ids: [%s])" %
                              (dev_pair['tx'],
                               dev_pair['rx'],
                               trial_stats[dev_pair['rx']]['rx_total_loss_error']))

          if 'rx_negative_loss_error' in trial_stats[dev_pair['rx']]:
               if trial_params['negative_packet_loss_mode'] == 'quit':
                    trial_result = 'abort'
                    bs_logger("\t(critical requirement failure, negative individual stream RX packet loss, device pair: %d -> %d, pg_ids: [%s], trial result: %s)" %
                              (dev_pair['tx'],
                               dev_pair['rx'],
                               trial_stats[dev_pair['rx']]['rx_negative_loss_error'],
                               trial_result))
               else:
                    bs_logger("\t(trial information, negative individual stream RX packet loss, device pair: %d -> %d, pg_ids: [%s])" %
                              (dev_pair['tx'],
                               dev_pair['rx'],
                               trial_stats[dev_pair['rx']]['rx_negative_loss_error']))

          if trial_params['loss_granularity'] == 'device' and trial_stats[dev_pair['rx']]['rx_active']:
               if trial_stats[dev_pair['rx']]['rx_lost_packets'] < -trial_params['negative_packet_loss_tolerance']:
                    if trial_params['negative_packet_loss_mode'] == 'quit':
                         trial_result = 'abort'
                         bs_logger("\t(critical requirement failure, negative device packet loss, device pair: %d -> %d, excess_rx: %d, tolerance: %d, trial result: %s)" %
                                   (dev_pair['tx'],
                                    dev_pair['rx'],
                                    abs(trial_stats[dev_pair['rx']]['rx_lost_packets']),
                                    trial_params['negative_packet_loss_tolerance'],
                                    trial_result))
                    else:
                         bs_logger("\t(trial information, negative device packet loss, device pair: %d -> %d, excess_rx: %d, tolerance: %d)" %
                                   (dev_pair['tx'],
                                    dev_pair['rx'],
                                    abs(trial_stats[dev_pair['rx']]['rx_lost_packets']),
                                    trial_params['negative_packet_loss_tolerance']))

     if trial_params['loss_granularity'] == 'direction':
          for direction in trial_stats['directional']:
               if trial_stats['directional'][direction]['active']:
                    if trial_stats['directional'][direction]['rx_lost_packets'] < -trial_params['negative_packet_loss_tolerance']:
                         if trial_params['negative_packet_loss_mode'] == 'quit':
                              trial_result = 'abort'
                              bs_logger("\t(critical requirement failure, negative direction packet loss, direction: %s, excess_rx: %d, tolerance: %d, trial result: %s)" %
                                        (direction,
                                         abs(trial_stats['directional'][direction]['rx_lost_packets']),
                                         trial_params['negative_packet_loss_tolerance'],
                                         trial_result))
                         else:
                              bs_logger("\t(trial information, negative direction packet loss, direction: %s, excess_rx: %d, tolerance: %d)" %
                                        (direction,
                                         abs(trial_stats['directional'][direction]['rx_lost_packets']),
                                         trial_params['negative_packet_loss_tolerance']))
                    elif trial_stats['directional'][direction]['rx_lost_packets_pct'] == 100.00:
                         trial_result = 'abort'
                         bs_logger("\t(critical requirement failure, 100%% RX packet loss, direction: %s, trial result: %s)" %
                                   (direction,
                                    trial_result))

     if 'latency_device_pair' in trial_params and trial_params['latency_device_pair'] != '--':
          latency_device_pair = trial_params['latency_device_pair'].split(':')

          if trial_params['latency_traffic_direction'] == 'bidirectional' or trial_params['latency_traffic_direction'] == 'unidirectional':
               if trial_stats['latency']['Forward']['TX Samples'] == 0:
                    trial_result = 'abort'
                    bs_logger("\t(critical requirement failure, no forward packets were transmitted between latency device pair: %s -> %s, trial result: %s)" %
                              (latency_device_pair[0],
                               latency_device_pair[1],
                               trial_result))

               if trial_stats['latency']['Forward']['RX Samples'] == 0:
                    trial_result = 'abort'
                    bs_logger("\t(critical requirement failure, no forward packets were received between latency device pair: %s -> %s, trial result: %s)" %
                              (latency_device_pair[0],
                               latency_device_pair[1],
                               trial_result))

          if trial_params['latency_traffic_direction'] == 'bidirectional' or trial_params['latency_traffic_direction'] == 'revunidirectional':
               if trial_stats['latency']['Reverse']['TX Samples'] == 0:
                    trial_result = 'abort'
                    bs_logger("\t(critical requirement failure, no reverse packets were transmitted between latency device pair: %s -> %s, trial result: %s)" %
                              (latency_device_pair[1],
                               latency_device_pair[0],
                               trial_result))

               if trial_stats['latency']['Reverse']['RX Samples'] == 0:
                    trial_result = 'abort'
                    bs_logger("\t(critical requirement failure, no reverse packets were received between latency device pair: %s -> %s, trial result: %s)" %
                              (latency_device_pair[1],
                               latency_device_pair[0],
                               trial_result))

          if trial_params['loss_granularity'] == 'device' and trial_params['negative_packet_loss_mode'] == 'quit':
               if trial_params['latency_traffic_direction'] == 'bidirectional' or trial_params['latency_traffic_direction'] == 'unidirectional':
                    if trial_stats['latency']['Forward']['Loss Ratio'] < 0:
                         trial_result = 'abort'
                         bs_logger("\t(critical requirement failure, negative device packet loss, forward latency device pair: %s -> %s, trial result: %s)" %
                                   (latency_device_pair[0],
                                    latency_device_pair[1],
                                    trial_result))

               if trial_params['latency_traffic_direction'] == 'bidirectional' or trial_params['latency_traffic_direction'] == 'revunidirectional':
                    if trial_stats['latency']['Reverse']['Loss Ratio'] < 0:
                         trial_result = 'abort'
                         bs_logger("\t(critical requirement failure, negative device packet loss, reverse latency device pair: %s -> %s, trial result: %s)" %
                                   (latency_device_pair[1],
                                    latency_device_pair[0],
                                    trial_result))


     if trial_result == 'abort':
          if trial_params['trial_mode'] == 'warmup':
               # when in warmup we want to ignore the results of the
               # validations, but it is potentially helpful to see the test
               # output so rather than short circuit we do all the tests but
               # then just report a passing result
               trial_result = 'pass'
               bs_logger("\t(since this was a warmup trial the actual results do not matter and are ignored, trial result status: modified, trial result: %s)" %
                         (trial_result))
          else:
               trial_result = 'quit'
               bs_logger(error("(binary search aborting due to critical error, trial result: %s)" %
                               (trial_result)))
               return(trial_result)

     for dev_pair in trial_params['test_dev_pairs']:
          if t_global.args.traffic_generator != 'null-txrx' and trial_stats[dev_pair['tx']]['tx_active']:
               requirement_msg = "passed"
               result_msg = "unmodified"
               tx_rate = trial_stats[dev_pair['tx']]['tx_pps'] / 1000000.0
               tolerance_min = 0.0
               tolerance_max = 0.0
               if t_global.args.traffic_generator == 'trex-txrx' or t_global.args.traffic_generator == 'trex-txrx-profile':
                    tolerance_min = (trial_stats[dev_pair['tx']]['tx_pps_target'] / 1000000) * ((100.0 - trial_params['rate_tolerance']) / 100)
                    tolerance_max = (trial_stats[dev_pair['tx']]['tx_pps_target'] / 1000000) * ((100.0 + trial_params['rate_tolerance']) / 100)
                    if tx_rate_outside_tolerance(tx_rate, trial_stats[dev_pair['tx']]['tx_pps_target'] / 1000000, trial_params['rate_tolerance']):
                         trial_stats['global']['tx_rate_tolerance_failed'] = True
                         requirement_msg = "failed"
                         result_msg = "modified"
                         trial_result = "retry-to-%s" % trial_params['rate_tolerance_failure']
                    tolerance_min *= 1000000
                    tolerance_max *= 1000000
               trial_stats[dev_pair['tx']]['tx_tolerance_min'] = tolerance_min
               trial_stats[dev_pair['tx']]['tx_tolerance_max'] = tolerance_max
               bs_logger("\t(trial %s requirement, TX rate tolerance, device pair: %d -> %d, unit: mpps, tolerance: %s - %s, achieved: %s, trial result status: %s, trial result: %s)" %
                         (requirement_msg,
                          dev_pair['tx'],
                          dev_pair['rx'],
                          commify(tolerance_min/1000000),
                          commify(tolerance_max/1000000),
                          commify(tx_rate),
                          result_msg,
                          trial_result))

     for dev_pair in trial_params['test_dev_pairs']:
          if 'latency_duplicate_error' in trial_stats[dev_pair['rx']]:
               trial_result = trial_params['duplicate_packet_failure_mode']
               bs_logger("\t(trial failed requirement, duplicate latency packets detected, device pair: %d -> %d, pg_ids: [%s], trial result status: modified, trial result: %s)" %
                         (dev_pair['tx'],
                          dev_pair['rx'],
                          trial_stats[dev_pair['rx']]['latency_duplicate_error'],
                          trial_result) )

          if 'rx_negative_loss_error' in trial_stats[dev_pair['rx']]:
               trial_result = trial_params['negative_packet_loss_mode']
               bs_logger("\t(trial failed requirement, negative individual stream RX packet loss, device pair: %d -> %d, pg_ids: [%s], trial result status: modified, trial result: %s)" %
                         (dev_pair['tx'],
                          dev_pair['rx'],
                          trial_stats[dev_pair['rx']]['rx_negative_loss_error'],
                          trial_result))

          if 'tx_missing_error' in trial_stats[dev_pair['tx']]:
               trial_result = 'fail'
               bs_logger("\t(trial failed requirement, missing TX results, device pair: %d -> %d, pg_ids: [%s], trial result status: modified, trial result: %s)" %
                         (dev_pair['tx'],
                          dev_pair['rx'],
                          trial_stats[dev_pair['tx']]['tx_missing_error'],
                          trial_result))

          if 'rx_missing_error' in trial_stats[dev_pair['rx']]:
               trial_result = 'fail'
               bs_logger("\t(trial failed requirement, missing RX results, device pair: %d -> %d, pg_ids: [%s], trail result status: modified, trial result: %s)" %
                         (dev_pair['tx'],
                          dev_pair['rx'],
                          trial_stats[dev_pair['rx']]['rx_missing_error'],
                          trial_result))

          if 'ddos_rx_error' in trial_stats[dev_pair['rx']]:
               trial_result = 'fail'
               bs_logger("\t(trial failed requirement, individual DDoS stream RX packets received, device pair: %d -> %d, pg_ids: [%s], trial result status: modified, trial result: %s)" %
                         (dev_pair['tx'],
                          dev_pair['rx'],
                          trial_stats[dev_pair['rx']]['ddos_rx_error'],
                          trial_result))

     if trial_params['loss_granularity'] == 'direction':
          for direction in trial_stats['directional']:
               if trial_stats['directional'][direction]['active']:
                    if trial_stats['directional'][direction]['rx_lost_packets'] < -trial_params['negative_packet_loss_tolerance']:
                         trial_result = trial_params['negative_packet_loss_mode']
                         bs_logger("\t(trial failed requirement, negative direction packet loss, direction: %s, excess_rx: %d, tolerance: %d, trial result status: modified, trial result: %s)" %
                                   (direction,
                                    abs(trial_stats['directional'][direction]['rx_lost_packets']),
                                    trial_params['negative_packet_loss_tolerance'],
                                    trial_result))

                    requirement_msg = "passed"
                    result_msg = "unmodified"
                    if trial_stats['directional'][direction]['rx_lost_packets_pct'] > t_global.args.max_loss_pct:
                         requirement_msg = "failed"
                         result_msg = "modified"
                         trial_result = 'fail'
                    bs_logger("\t(trial %s requirement, percent loss, direction: %s, requested: %s%%, achieved: %s%%, lost packets: %s, trial result status: %s, trial result: %s)" %
                              (requirement_msg,
                               direction,
                               commify(t_global.args.max_loss_pct),
                               commify(trial_stats['directional'][direction]['rx_lost_packets_pct']),
                               commify(trial_stats['directional'][direction]['rx_lost_packets']),
                               result_msg,
                               trial_result))
     else:
          if 'latency_device_pair' in trial_params and trial_params['latency_device_pair'] != '--':
               # for the latency device pair, trial_params['loss_granularity'] == 'segment' == 'device'
               latency_device_pair = trial_params['latency_device_pair'].split(':')

               if trial_params['latency_traffic_direction'] == 'bidirectional' or trial_params['latency_traffic_direction'] == 'unidirectional':
                    fwd_loss = trial_stats['latency'].get('Forward', {}).get('Loss Ratio', 0)
                    if fwd_loss > trial_params["max_loss_pct"]:
                         trial_result = 'fail'
                         bs_logger("\t(trial failed requirement, latency RX packet loss, forward latency device pair: %s -> %s, trial result status: modified, trial result: %s)" %
                                   (latency_device_pair[0],
                                    latency_device_pair[1],
                                    trial_result))

               if trial_params['latency_traffic_direction'] == 'bidirectional' or trial_params['latency_traffic_direction'] == 'revunidirectional':
                    rev_loss = trial_stats['latency'].get('Reverse', {}).get('Loss Ratio', 0)
                    if rev_loss > trial_params["max_loss_pct"]:
                         trial_result = 'fail'
                         bs_logger("\t(trial failed requirement, latency RX packet loss, reverse latency device pair: %s -> %s, trial result status: modified, trial result: %s)" %
                                   (latency_device_pair[1],
                                    latency_device_pair[0],
                                    trial_result))

          for dev_pair in trial_params['test_dev_pairs']:
               if trial_params['loss_granularity'] == 'segment':
                    if 'rx_loss_error' in trial_stats[dev_pair['rx']]:
                         trial_result = 'fail'
                         bs_logger("\t(trial failed requirement, individual stream RX packet loss, device pair: %d -> %d, pg_ids: [%s], trial result status: modified, trial result: %s)" %
                                   (dev_pair['tx'],
                                    dev_pair['rx'],
                                    trial_stats[dev_pair['rx']]['rx_loss_error'],
                                    trial_result))
               elif trial_params['loss_granularity'] == 'device':
                    if trial_stats[dev_pair['rx']]['rx_active']:
                         if trial_stats[dev_pair['rx']]['rx_lost_packets'] < -trial_params['negative_packet_loss_tolerance']:
                              trial_result = trial_params['negative_packet_loss_mode']
                              bs_logger("\t(trial failed requirement, negative device packet loss, device pair: %d -> %d, excess_rx: %d, tolerance: %d, trial result status: modified, trial result: %s)" %
                                        (dev_pair['tx'],
                                         dev_pair['rx'],
                                         abs(trial_stats[dev_pair['rx']]['rx_lost_packets']),
                                         trial_params['negative_packet_loss_tolerance'],
                                         trial_result))

                         requirement_msg = "passed"
                         result_msg = "unmodified"
                         if trial_stats[dev_pair['rx']]['rx_lost_packets_pct'] > t_global.args.max_loss_pct:
                              requirement_msg = "failed"
                              result_msg = "modified"
                              trial_result = 'fail'
                         bs_logger("\t(trial %s requirement, percent loss, device pair: %d -> %d, requested: %s%%, achieved: %s%%, lost packets: %s, trial result status: %s, trial result: %s)" %
                                   (requirement_msg,
                                    dev_pair['tx'],
                                    dev_pair['rx'],
                                    commify(t_global.args.max_loss_pct),
                                    commify(trial_stats[dev_pair['rx']]['rx_lost_packets_pct']),
                                    commify(trial_stats[dev_pair['rx']]['rx_lost_packets']),
                                    result_msg,
                                    trial_result))

                         if t_global.args.measure_latency:
                              requirement_msg = "passed"
                              result_msg = "unmodified"
                              if trial_stats[dev_pair['rx']]['rx_latency_lost_packets_pct'] > t_global.args.max_loss_pct:
                                   requirement_msg = "failed"
                                   result_msg = "modified"
                                   trial_result = 'fail'
                              bs_logger("\t(trial %s requirement, latency percent loss, device pair: %d -> %d, requested: %s%%, achieved: %s%%, lost packets: %s, trial result status: %s, trial result: %s)" %
                                        (requirement_msg,
                                         dev_pair['tx'],
                                         dev_pair['rx'],
                                         commify(t_global.args.max_loss_pct),
                                         commify(trial_stats[dev_pair['rx']]['rx_latency_lost_packets_pct']),
                                         commify(trial_stats[dev_pair['rx']]['rx_latency_lost_packets']),
                                         result_msg,
                                         trial_result))

     if 'global' in trial_stats:
          tolerance_min = float(trial_params['runtime']) * (1 - (float(trial_params['runtime_tolerance']) / 100))
          tolerance_max = float(trial_params['runtime']) * (1 + (float(trial_params['runtime_tolerance']) / 100))
          trial_stats['global']['runtime_tolerance_min'] = tolerance_min
          trial_stats['global']['runtime_tolerance_max'] = tolerance_max

          if trial_stats['global']['timeout']:
               trial_result = "retry-to-fail"
               bs_logger("\t(trial timeout, forcing a retry, timeouts can cause inconclusive trial results, trial result status: modified, trial result: %s)" %
                         (trial_result))
          else:
               if trial_stats['global']['runtime'] < tolerance_min or trial_stats['global']['runtime'] > tolerance_max:
                    result_msg = "unmodified"
                    if trial_result == "pass":
                         trial_result = "retry-to-fail"
                         result_msg = "modified"
                    bs_logger("\t(trial failed requirement, runtime tolerance test, forcing retry, tolerance: %s - %s, achieved: %s, trial result status: %s, trial result: %s)" %
                              (commify(tolerance_min),
                               commify(tolerance_max),
                               commify(trial_stats['global']['runtime']),
                               result_msg,
                               trial_result))

          if trial_stats['global']['early_exit']:
               trial_result = 'fail'
               bs_logger("\t(trial failed due to early exit, trial result status: modified, trial result: %s)" %
                         (trial_result))

          if trial_stats['global']['force_quit']:
               trial_result = 'quit'
               bs_logger("\t(received force quit, trial result status: modified, trial result: %s" %
                         (trial_result))
               return(trial_result)

     if trial_params['trial_mode'] == 'warmup':
          # when in warmup we want to ignore the results of the
          # validations, but it is potentially helpful to see the test
          # output so rather than short circuit we do all the tests but
          # then just report a passing result
          trial_result = 'pass'
          bs_logger("\t(since this was a warmup trial the actual results do not matter and are ignored, trial result status: modified, trial result: %s)" %
                    (trial_result))
          return(trial_result)
     else:
          return(trial_result)

def main():
    trial_results = { 'trials': [],
                      'log':    [] }

    bs_logger_exit = threading.Event()
    bs_logger_thread = threading.Thread(target = bs_logger_worker, args = (trial_results['log'], bs_logger_exit))
    bs_logger_thread.start()

    final_validation = t_global.args.one_shot == 1
    rate = t_global.args.rate

    if t_global.args.traffic_generator == 'null-txrx':
         random.seed()

    if t_global.args.traffic_generator == 'trex-txrx' and t_global.args.rate_unit == "%" and rate > 100.0:
         bs_logger(error("The trex-txrx traffic generator does not support a rate larger than 100.0 when --rate-unit=% since that equates to line rate"))
         bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
         return(1)

    if t_global.args.traffic_generator == 'null-txrx' and t_global.args.rate_unit == "mpps":
         bs_logger(error("The null-txrx traffic generator does not support --rate-unit=mpps"))
         bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
         return(1)

    if t_global.args.traffic_generator == 'trex-txrx-profile' and t_global.args.rate_unit == "mpps":
         bs_logger(error("The trex-txrx-profile traffic generator does not support --rate-unit=mpps"))
         bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
         return(1)

    if t_global.args.traffic_generator == 'trex-astf' and t_global.args.rate_unit == "mpps":
         bs_logger(error("The trex-astf traffic generator does not support --rate-unit=mpps; use cps-mult or cps"))
         bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
         return(1)

    if t_global.args.traffic_generator == 'trex-txrx' and (len(t_global.args.traffic_profile_name) or len(t_global.args.warmup_traffic_profile_name)):
         bs_logger(error("The trex-txrx traffic generator does not support --traffic-profile-name or --warmup-traffic-profile-name"))
         bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
         return(1)

    if t_global.args.traffic_generator == 'null-txrx' and t_global.args.measure_latency:
         bs_logger(error("The null-txrx traffic generator does not support latency measurements"))
         bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
         return(1)

    if t_global.args.frame_size == "imix":
         if t_global.args.rate_unit == "mpps":
              bs_logger(error("When --frame-size=imix then --rate-unit must be set to %"))
              bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
              return(1)
    else:
         t_global.args.frame_size = int(t_global.args.frame_size)

    # the packet rate in millions/sec is based on 10Gbps, update for other Ethernet speeds
    if rate == 0:
        if t_global.args.traffic_generator == "null-txrx" or t_global.args.traffic_generator == "trex-txrx-profile" or t_global.args.traffic_generator == "trex-astf" or (t_global.args.traffic_generator == "trex-txrx" and t_global.args.rate_unit == "%"):
             rate = 100.0
        else:
             rate = 9999 / ((t_global.args.frame_size) * 8 + 64 + 96.0)
    initial_rate = rate
    prev_rate = 0
    prev_pass_rate = [0]
    prev_fail_rate = rate

    trial_params = {} 

    # option handling
    setup_config_var("output_dir", t_global.args.output_dir, trial_params, config_tag = False)

    # make sure that the output directory exists
    if not os.path.isdir(trial_params['output_dir']):
         bs_logger(error("The specified output directory '%s' does not exist" % (trial_params['output_dir'])))
         bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
         return(1)
    else:
         # make sure that the output directory can be written to
         try:
              (fn, pt) = file_open("perm.test", "w")
              pt.write("testing permissions")
              pt.close()
              os.unlink("%s/%s" % (trial_params['output_dir'], fn))
         except IOError:
              bs_logger(error("Permissions test to output directory '%s' failed" % (trial_params['output_dir'])))
              bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
              return(1)

    setup_config_var("traffic_generator", t_global.args.traffic_generator, trial_params)
    setup_config_var("rate", rate, trial_params)
    setup_config_var("runtime_tolerance", t_global.args.runtime_tolerance, trial_params)
    setup_config_var("rate_tolerance_failure", t_global.args.rate_tolerance_failure, trial_params)
    setup_config_var("rate_tolerance", t_global.args.rate_tolerance, trial_params)
    setup_config_var("negative_packet_loss_mode", t_global.args.negative_packet_loss_mode, trial_params)
    setup_config_var("unwrap_device_stats", t_global.args.unwrap_device_stats, trial_params)
    setup_config_var("tx_ceiling_detection", t_global.args.tx_ceiling_detection, trial_params)
    setup_config_var("negative_packet_loss_tolerance", t_global.args.negative_packet_loss_tolerance, trial_params)
    setup_config_var("duplicate_packet_failure_mode", t_global.args.duplicate_packet_failure_mode, trial_params)
    setup_config_var("one_shot", t_global.args.one_shot, trial_params)
    setup_config_var("min_rate", t_global.args.min_rate, trial_params)
    setup_config_var("max_loss_pct", t_global.args.max_loss_pct, trial_params)
    setup_config_var("trial_gap", t_global.args.trial_gap, trial_params)
    if t_global.args.uniform_trial_runtime > 0:
         bs_logger("Uniform trial runtime enabled: using %ds for both search and validation" % t_global.args.uniform_trial_runtime)
         t_global.args.search_runtime = t_global.args.uniform_trial_runtime
         t_global.args.validation_runtime = t_global.args.uniform_trial_runtime
         setup_config_var("search_runtime", t_global.args.uniform_trial_runtime, trial_params)
         setup_config_var("validation_runtime", t_global.args.uniform_trial_runtime, trial_params)
    else:
         setup_config_var("search_runtime", t_global.args.search_runtime, trial_params)
         setup_config_var("validation_runtime", t_global.args.validation_runtime, trial_params)
    setup_config_var("sniff_runtime", t_global.args.sniff_runtime, trial_params)
    setup_config_var("search_granularity", t_global.args.search_granularity, trial_params)
    setup_config_var("max_retries", t_global.args.max_retries, trial_params)
    setup_config_var("loss_granularity", t_global.args.loss_granularity, trial_params)
    setup_config_var("pre_trial_cmd", t_global.args.pre_trial_cmd, trial_params)
    setup_config_var("repeat_final_validation", t_global.args.repeat_final_validation, trial_params)
    setup_config_var('warmup_trial', t_global.args.warmup_trial, trial_params)
    setup_config_var('warmup_trial_runtime', t_global.args.warmup_trial_runtime, trial_params)
    setup_config_var('disable_upward_search', t_global.args.disable_upward_search, trial_params)
    setup_config_var('result_output', t_global.args.result_output, trial_params)
    setup_config_var('compress_files', t_global.args.compress_files, trial_params)

    # set configuration from the argument parser
    if t_global.args.traffic_generator == "trex-txrx":
         setup_config_var("traffic_direction", t_global.args.traffic_direction, trial_params)
         setup_config_var("latency_traffic_direction", t_global.args.traffic_direction, trial_params)
         setup_config_var("num_flows", t_global.args.num_flows, trial_params)
         setup_config_var("frame_size", t_global.args.frame_size, trial_params)
         setup_config_var("use_src_mac_flows", t_global.args.use_src_mac_flows, trial_params)
         setup_config_var("use_dst_mac_flows", t_global.args.use_dst_mac_flows, trial_params)
         setup_config_var("use_src_ip_flows", t_global.args.use_src_ip_flows, trial_params)
         setup_config_var("use_dst_ip_flows", t_global.args.use_dst_ip_flows, trial_params)
         setup_config_var("use_src_port_flows", t_global.args.use_src_port_flows, trial_params)
         setup_config_var("use_dst_port_flows", t_global.args.use_dst_port_flows, trial_params)
         setup_config_var("src_macs", t_global.args.src_macs, trial_params)
         setup_config_var("dst_macs", t_global.args.dst_macs, trial_params)
         setup_config_var("src_ips", t_global.args.src_ips, trial_params)
         setup_config_var("dst_ips", t_global.args.dst_ips, trial_params)
         setup_config_var("src_ports", t_global.args.src_ports, trial_params)
         setup_config_var("dst_ports", t_global.args.dst_ports, trial_params)
         setup_config_var("vlan_ids", t_global.args.vlan_ids, trial_params)
         setup_config_var("use_protocol_flows", t_global.args.use_protocol_flows, trial_params)
         setup_config_var("packet_protocol", t_global.args.packet_protocol, trial_params)
         setup_config_var("stream_mode", t_global.args.stream_mode, trial_params)
         setup_config_var("enable_segment_monitor", t_global.args.enable_segment_monitor, trial_params)
         setup_config_var("enable_segment_monitor_noop", t_global.args.enable_segment_monitor_noop, trial_params)
         setup_config_var('teaching_warmup_packet_type', t_global.args.teaching_warmup_packet_type, trial_params)
         setup_config_var('teaching_measurement_packet_type', t_global.args.teaching_measurement_packet_type, trial_params)
         setup_config_var("use_device_stats", t_global.args.use_device_stats, trial_params)
         setup_config_var('send_teaching_warmup', t_global.args.send_teaching_warmup, trial_params)
         setup_config_var('send_teaching_measurement', t_global.args.send_teaching_measurement, trial_params)

    if t_global.args.traffic_generator == "trex-txrx" or t_global.args.traffic_generator == "trex-txrx-profile":
         setup_config_var("trex_host", t_global.args.trex_host, trial_params)
         setup_config_var("device_pairs", t_global.args.device_pairs, trial_params)
         setup_config_var('active_device_pairs', t_global.args.active_device_pairs, trial_params)
         setup_config_var("rate_unit", t_global.args.rate_unit, trial_params)
         setup_config_var("measure_latency", t_global.args.measure_latency, trial_params)
         setup_config_var("latency_rate", t_global.args.latency_rate, trial_params)
         setup_config_var('enable_flow_cache', t_global.args.enable_flow_cache, trial_params)
         setup_config_var('teaching_measurement_interval', t_global.args.teaching_measurement_interval, trial_params)
         setup_config_var('teaching_warmup_packet_rate', t_global.args.teaching_warmup_packet_rate, trial_params)
         setup_config_var('teaching_measurement_packet_rate', t_global.args.teaching_measurement_packet_rate, trial_params)
         setup_config_var('no_promisc', t_global.args.no_promisc, trial_params)
         setup_config_var('latency_device_pair', t_global.args.latency_device_pair, trial_params)
         setup_config_var('latency_probe_rate', t_global.args.latency_probe_rate, trial_params)
         setup_config_var('latency_warmup_packets', t_global.args.latency_warmup_packets, trial_params)
         setup_config_var('latency_fwd_dst_mac', t_global.args.latency_fwd_dst_mac, trial_params)
         setup_config_var('latency_rev_dst_mac', t_global.args.latency_rev_dst_mac, trial_params)
         setup_config_var('latency_cpu', t_global.args.latency_cpu, trial_params)
         setup_config_var('latency_busy_poll', t_global.args.latency_busy_poll, trial_params)
         setup_config_var('latency_realtime', t_global.args.latency_realtime, trial_params)
         setup_config_var('latency_pin_irqs', t_global.args.latency_pin_irqs, trial_params)
         setup_config_var('latency_packet_size', t_global.args.latency_packet_size, trial_params)
         setup_config_var('latency_max_latency', t_global.args.latency_max_latency, trial_params)

         if t_global.args.latency_pin_irqs and t_global.args.latency_cpu is None:
              bs_logger(error("--latency-pin-irqs requires --latency-cpu"))
              bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
              return(1)

    if t_global.args.traffic_generator == "null-txrx":
         # empty for now
         foo = None

    if t_global.args.traffic_generator == "trex-txrx-profile":
         setup_config_var('random_seed', t_global.args.random_seed, trial_params)
         setup_config_var('traffic_profile', t_global.args.traffic_profile, trial_params)
         setup_config_var('warmup_traffic_profile', t_global.args.warmup_traffic_profile, trial_params)
         setup_config_var('traffic_profile_name', t_global.args.traffic_profile_name, trial_params)
         setup_config_var('warmup_traffic_profile_name', t_global.args.warmup_traffic_profile_name, trial_params)
         setup_config_var("enable_trex_profiler", t_global.args.enable_trex_profiler, trial_params)
         setup_config_var("trex_profiler_interval", t_global.args.trex_profiler_interval, trial_params)
         setup_config_var('process_all_profiler_data', t_global.args.process_all_profiler_data, trial_params)

         setup_config_var('traffic_direction', 'bidirectional', trial_params, config_tag = False, silent = True)

    if t_global.args.traffic_generator == "trex-astf":
         from trex_astf_lib import astf_null_stats as _astf_null_stats
         setup_config_var('trex_host',              t_global.args.trex_host,              trial_params)
         setup_config_var('device_pairs',           t_global.args.device_pairs,           trial_params)
         setup_config_var('active_device_pairs',    t_global.args.active_device_pairs,    trial_params)
         setup_config_var('no_promisc',             t_global.args.no_promisc,             trial_params)
         setup_config_var('rate_unit',              t_global.args.rate_unit,              trial_params)
         setup_config_var('astf_protocol',          t_global.args.astf_protocol,          trial_params)
         setup_config_var('astf_tcp_port',          t_global.args.astf_tcp_port,          trial_params)
         setup_config_var('astf_udp_port',          t_global.args.astf_udp_port,          trial_params)
         setup_config_var('astf_udp_percent',       t_global.args.astf_udp_percent,       trial_params)
         setup_config_var('astf_message_size',      t_global.args.astf_message_size,      trial_params)
         setup_config_var('astf_num_messages',      t_global.args.astf_num_messages,      trial_params)
         setup_config_var('astf_server_wait_ms',    t_global.args.astf_server_wait_ms,    trial_params)
         setup_config_var('astf_tcp_mss',           t_global.args.astf_tcp_mss,           trial_params)
         setup_config_var('astf_client_ip_start',   t_global.args.astf_client_ip_start,   trial_params)
         setup_config_var('astf_client_ip_end',     t_global.args.astf_client_ip_end,     trial_params)
         setup_config_var('astf_server_ip_start',   t_global.args.astf_server_ip_start,   trial_params)
         setup_config_var('astf_server_ip_end',     t_global.args.astf_server_ip_end,     trial_params)
         setup_config_var('astf_ip_offset',         t_global.args.astf_ip_offset,         trial_params)
         setup_config_var('astf_ip_offset_server',  t_global.args.astf_ip_offset_server,  trial_params)
         setup_config_var('astf_per_core_distribution', t_global.args.astf_per_core_distribution, trial_params)
         setup_config_var('astf_use_subprocess', t_global.args.astf_use_subprocess, trial_params)
         setup_config_var('astf_flush_on_pass', t_global.args.astf_flush_on_pass, trial_params)
         setup_config_var('astf_max_cps_deviation_pct', t_global.args.astf_max_cps_deviation_pct, trial_params)
         setup_config_var('astf_max_udp_drop_pct', t_global.args.astf_max_udp_drop_pct, trial_params)
         setup_config_var('astf_max_flows',         t_global.args.astf_max_flows,         trial_params)
         setup_config_var('astf_ramp_time',         t_global.args.astf_ramp_time,         trial_params)
         setup_config_var('astf_vlan_id',           t_global.args.astf_vlan_id,           trial_params)
         setup_config_var('astf_ipv6',              t_global.args.astf_ipv6,              trial_params)
         setup_config_var('astf_ipv6_client_msb',  t_global.args.astf_ipv6_client_msb,   trial_params)
         setup_config_var('astf_ipv6_server_msb',  t_global.args.astf_ipv6_server_msb,   trial_params)
         setup_config_var('astf_profile',           t_global.args.astf_profile,           trial_params)
         setup_config_var('astf_max_error_pct',     t_global.args.astf_max_error_pct,     trial_params)
         setup_config_var('astf_max_retransmit_pct',t_global.args.astf_max_retransmit_pct,trial_params)
         setup_config_var('astf_max_latency_us',    t_global.args.astf_max_latency_us,    trial_params)
         setup_config_var('astf_ignore_errors',     t_global.args.astf_ignore_errors,     trial_params)
         setup_config_var('astf_e_duration',        t_global.args.astf_e_duration,        trial_params)
         setup_config_var('astf_t_duration',        t_global.args.astf_t_duration,        trial_params)
         setup_config_var('astf_latency_pps',      t_global.args.astf_latency_pps,      trial_params)
         setup_config_var('dst_macs',               t_global.args.dst_macs,               trial_params)
         setup_config_var('src_macs',               t_global.args.src_macs,               trial_params)
         setup_config_var('traffic_direction',      'bidirectional',                       trial_params, config_tag=False, silent=True)
         trial_params['null_stats'] = _astf_null_stats()

    if t_global.args.traffic_generator == "trex-txrx" and t_global.args.rate_unit == "%" and rate == 100.0:
         bs_logger("Disabling upward binary searching since the traffic generator is trex-txrx and the rate is 100% which is line rate")
         trial_params['disable_upward_search'] = True

    if t_global.args.traffic_generator == 'trex-txrx-profile':
         _tpn = str(trial_params.get('traffic_profile_name', '') or '').strip()
         trial_params['loaded_traffic_profile'] = load_traffic_profile(traffic_profile = trial_params['traffic_profile'],
                                                                       rate_modifier = 100.0,
                                                                       log_function = bs_logger,
                                                                       profile_name = _tpn if len(_tpn) else None)
         if trial_params['loaded_traffic_profile'] == 1:
              bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
              return(1)

         write_resolved_traffic_profile(trial_params['loaded_traffic_profile'],
                                        trial_params['output_dir'],
                                        "traffic-profile-active.json",
                                        log_function = bs_logger)

         tmp_latency_traffic_direction = trial_params["loaded_traffic_profile"]["streams"][0]["traffic_direction"]
         if tmp_latency_traffic_direction != "bidirectional":
              for stream in trial_params['loaded_traffic_profile']['streams']:
                   if stream["traffic_direction"] != tmp_latency_traffic_direction:
                        tmp_latency_traffic_direction = "bidirectional"
                        break
         bs_logger("Configured via traffic profile introspection:")
         setup_config_var("latency_traffic_direction", tmp_latency_traffic_direction, trial_params)

         trial_params['loaded_warmup_traffic_profile'] = None
         if t_global.args.warmup_trial and len(t_global.args.warmup_traffic_profile):
              _wtpn = str(trial_params.get('warmup_traffic_profile_name', '') or '').strip()
              trial_params['loaded_warmup_traffic_profile'] = load_traffic_profile(traffic_profile = trial_params['warmup_traffic_profile'],
                                                                                   rate_modifier = 100.0,
                                                                                   log_function = bs_logger,
                                                                                   profile_name = _wtpn if len(_wtpn) else None)
              if trial_params['loaded_warmup_traffic_profile'] == 1:
                   bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
                   return(1)

              write_resolved_traffic_profile(trial_params['loaded_warmup_traffic_profile'],
                                             trial_params['output_dir'],
                                             "warmup-traffic-profile-active.json",
                                             log_function = bs_logger)

              bs_logger("Loaded warmup traffic profile from %s:" % (trial_params['warmup_traffic_profile']))
              bs_logger(dump_json_readable(trial_params['loaded_warmup_traffic_profile']))

         bs_logger("Loaded traffic profile from %s:" % (trial_params['traffic_profile']))
         bs_logger(dump_json_readable(trial_params['loaded_traffic_profile']))

    if t_global.args.traffic_generator == "trex-txrx" or t_global.args.traffic_generator == 'trex-txrx-profile':
         trial_params['null_stats'] = { 'rx_l1_bps':                   0.0,
                                        'rx_l2_bps':                   0.0,
                                        'rx_packets':                  0,
                                        'rx_lost_packets':             0,
                                        'rx_lost_packets_pct':         0.0,
                                        'rx_pps':                      0.0,
                                        'rx_lost_pps':                 0.0,
                                        'rx_latency_average':          0.0,
                                        'rx_latency_packets':          0,
                                        'rx_latency_lost_packets':     0,
                                        'rx_latency_lost_packets_pct': 0.0,
                                        'rx_latency_maximum':          0.0,
                                        'rx_latency_minimum':          0.0,
                                        'rx_latency_l1_bps':           0.0,
                                        'rx_latency_l2_bps':           0.0,
                                        'rx_latency_pps':              0.0,
                                        'rx_latency_lost_pps':         0.0,
                                        'rx_active':                   False,
                                        'tx_l1_bps':                   0.0,
                                        'tx_l2_bps':                   0.0,
                                        'tx_packets':                  0,
                                        'tx_pps':                      0.0,
                                        'tx_pps_target':               0.0,
                                        'tx_latency_packets':          0,
                                        'tx_latency_l1_bps':           0.0,
                                        'tx_latency_l2_bps':           0.0,
                                        'tx_latency_pps':              0.0,
                                        'tx_active':                   False }

    trial_params['claimed_dev_pairs'] = []
    for device_pair in trial_params['device_pairs'].split(','):
         ports = device_pair.split(':')
         claimed_dev_pair_obj = { 'tx': None,
                                  'rx': None,
                                  'dev_pair': device_pair }
         if trial_params['traffic_direction'] == 'revunidirectional':
              claimed_dev_pair_obj['tx'] = int(ports[1])
              claimed_dev_pair_obj['rx'] = int(ports[0])
              trial_params['claimed_dev_pairs'].append(claimed_dev_pair_obj)
         else:
              claimed_dev_pair_obj['tx'] = int(ports[0])
              claimed_dev_pair_obj['rx'] = int(ports[1])
              trial_params['claimed_dev_pairs'].append(claimed_dev_pair_obj)

              if trial_params['traffic_direction'] == 'bidirectional':
                   claimed_dev_pair_obj = copy.deepcopy(claimed_dev_pair_obj)
                   claimed_dev_pair_obj['tx'] = int(ports[1])
                   claimed_dev_pair_obj['rx'] = int(ports[0])
                   trial_params['claimed_dev_pairs'].append(claimed_dev_pair_obj)

          

    trial_params['test_dev_pairs'] = []
    for device_pair in trial_params['active_device_pairs'].split(','):
         ports = device_pair.split(':')
         test_dev_pair_obj = { 'tx': None,
                               'rx': None,
                               'path': None,
                               'direction': None,
                               'dev_pair': device_pair }
         if trial_params['traffic_direction'] == 'revunidirectional':
              test_dev_pair_obj['tx'] = int(ports[1])
              test_dev_pair_obj['rx'] = int(ports[0])
              test_dev_pair_obj['direction'] = "<-"

              if t_global.args.traffic_generator == 'trex-txrx-profile':
                   test_dev_pair_obj['path'] = "%d<-%d" % (test_dev_pair_obj['rx'], test_dev_pair_obj['tx'])
              else:
                   test_dev_pair_obj['path'] = "%d->%d" % (test_dev_pair_obj['tx'], test_dev_pair_obj['rx'])

              trial_params['test_dev_pairs'].append(test_dev_pair_obj)
         else:
              test_dev_pair_obj['tx'] = int(ports[0])
              test_dev_pair_obj['rx'] = int(ports[1])
              test_dev_pair_obj['path'] = "%d->%d" % (test_dev_pair_obj['tx'], test_dev_pair_obj['rx'])
              test_dev_pair_obj['direction'] = "->"
              trial_params['test_dev_pairs'].append(test_dev_pair_obj)

              if trial_params['traffic_direction'] == 'bidirectional':
                   test_dev_pair_obj = copy.deepcopy(test_dev_pair_obj)
                   test_dev_pair_obj['tx'] = int(ports[1])
                   test_dev_pair_obj['rx'] = int(ports[0])
                   test_dev_pair_obj['direction'] = "<-"

                   if t_global.args.traffic_generator == 'trex-txrx-profile':
                        test_dev_pair_obj['path'] = "%d<-%d" % (test_dev_pair_obj['rx'], test_dev_pair_obj['tx'])
                   else:
                        test_dev_pair_obj['path'] = "%d->%d" % (test_dev_pair_obj['tx'], test_dev_pair_obj['rx'])

                   trial_params['test_dev_pairs'].append(test_dev_pair_obj)

    port_speed_verification_fail = False

    port_info = None
    if t_global.args.traffic_generator in ("trex-txrx", "trex-txrx-profile", "trex-astf"):
         port_info = get_trex_port_info(trial_params, trial_params['claimed_dev_pairs'])

         if not isinstance(port_info, list) and 'retval' in port_info:
              bs_logger(error("Acquiring trex port info exited with a non-zero return value"))
              bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
              return(1)

         trial_results['port_info'] = port_info

         for port in port_info:
              if port['speed'] == 0:
                   port_speed_verification_fail = True
                   bs_logger(error("Port with HW MAC %s failed speed verification test" % (port['hw_mac'])))
              else:
                   if port['driver'] == "net_ixgbe" and not trial_params['use_device_stats']:
                        bs_logger("WARNING: Forcing use of device stats instead of stream stats due to issue with Intel 82599/Niantic flow programming")
                        trial_params['use_device_stats'] = True

    if port_speed_verification_fail:
         bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
         return(1)

    if len(trial_params['pre_trial_cmd']):
         cmd = trial_params['pre_trial_cmd']
         cmd_executable = cmd.split()[0]
         if os.path.isfile(cmd_executable):
              if not os.access(cmd_executable, os.X_OK):
                   bs_logger(error("The pre-trial-cmd file is not executable [%s]" % cmd_executable))
                   bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
                   return(1)
         else:
              bs_logger("pre-trial-cmd is not a local file; will execute as shell command [%s]" % cmd)

    in_repeat_validation = False
    perform_sniffs = False
    do_sniff = False
    do_search = True
    do_warmup = False
    if t_global.args.sniff_runtime:
         perform_sniffs = True
         do_sniff = True
         do_search = False
    if t_global.args.warmup_trial:
         do_warmup = True
         final_validation = False
         do_sniff = False
         do_search = False

    trial_params['trial'] = 0
    trial_params['prev_trial_result'] = None

    # ASTF in-process persistent connection setup
    astf_client_state = None
    consecutive_false_positives = 0
    force_next_flush = False
    astf_inprocess = (trial_params.get('traffic_generator') == 'trex-astf' and
                      not trial_params.get('astf_use_subprocess', False))
    if astf_inprocess:
         bs_logger("ASTF mode: in-process persistent connection (use --astf-use-subprocess for legacy mode)")
         try:
              astf_client_state = setup_astf_client(trial_params, log_fn=bs_logger)
         except Exception as e:
              bs_logger(error("ASTF in-process setup failed: %s" % str(e)))
              bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
              return(1)
    elif trial_params.get('traffic_generator') == 'trex-astf':
         bs_logger("ASTF mode: subprocess per trial (legacy)")

    if astf_inprocess and astf_client_state:
         max_flows = trial_params.get('astf_max_flows', 0)
         ramp_time = trial_params.get('astf_ramp_time', 5)
         start_rate = trial_params.get('rate', 0)
         if max_flows > 0 and start_rate * ramp_time > max_flows:
              bs_logger("WARNING: initial rate (%s CPS) x ramp_time (%ds) = %s potential flows, "
                        "exceeds astf-max-flows (%s). Flow table may saturate -- "
                        "consider reducing rate or increasing astf-max-flows." % (
                        commify(start_rate), ramp_time,
                        commify(start_rate * ramp_time), commify(max_flows)))

    minimum_rate = initial_rate * trial_params['search_granularity'] / 100
    if trial_params['min_rate'] != 0:
         minimum_rate = trial_params['min_rate']

    tx_ceiling_mpps = None
    tx_ceiling_observations = 0
    # Once the NIC TX ceiling is confirmed, this holds the cap expressed in
    # the search's rate unit (% or mpps). It persists across trials and is
    # applied as an upper bound when the search picks the next rate.
    tx_ceiling_cap_rate = None

    bs_logger("Starting binary-search") # this message triggers pbench to start default tools
    try:
         retries = 0
         # the actual binary search to find the maximum packet rate
         while final_validation or do_sniff or do_search or do_warmup:
              # support a longer measurement for the last trial, AKA "final validation"
              if final_validation:
                   trial_params['runtime'] = t_global.args.validation_runtime
                   trial_params['trial_mode'] = 'validation'
                   if in_repeat_validation:
                        bs_logger('\nTrial Mode: Repeat Final Validation')
                   else:
                        bs_logger('\nTrial Mode: Final Validation')
              elif do_search:
                   trial_params['runtime'] = t_global.args.search_runtime
                   trial_params['trial_mode'] = 'search'
                   bs_logger('\nTrial Mode: Search')
              elif do_sniff:
                   trial_params['runtime'] = t_global.args.sniff_runtime
                   trial_params['trial_mode'] = 'sniff'
                   bs_logger('\nTrial Mode: Sniff')
              elif do_warmup:
                   trial_params['runtime'] = t_global.args.warmup_trial_runtime
                   trial_params['trial_mode'] = 'warmup'
                   bs_logger('\nTrial Mode: Warmup')

              trial_params['rate'] = rate
              # run the actual trial
              trial_params['trial'] += 1
              stream_info = { 'streams': None }
              detailed_stats = { 'stats': None }

              if trial_params.get('traffic_generator') == 'trex-astf':
                   from trex_astf_lib import ASTF_MULTIPLIER as _MULT
                   _target_cps = trial_params['rate'] if trial_params.get('rate_unit') == 'cps' else trial_params['rate'] * _MULT
                   bs_logger('running trial %03d, rate %s%s (target CPS=%s)' % (trial_params['trial'], commify(trial_params['rate']), trial_params['rate_unit'], commify(_target_cps)))
              else:
                   bs_logger('running trial %03d, rate %s%s' % (trial_params['trial'], commify(trial_params['rate']), trial_params['rate_unit']))

              trial_params['pre_trial_cmd_output_file'] = None

              if astf_inprocess and astf_client_state and astf_client_state.get('traffic_running'):
                   if trial_params.get('trial_mode') == 'validation':
                        bs_logger("ASTF in-process: stopping traffic before validation (clean conntrack)")
                        try:
                             astf_client_state['client'].stop()
                             astf_client_state['traffic_running'] = False
                             if trial_params.get('astf_protocol', 'tcp') in ('udp', 'mixed'):
                                  astf_client_state['client'].reset()
                                  astf_client_state['client'].load_profile(astf_client_state.get('profile'))
                             t_dur = trial_params.get('astf_t_duration', 0)
                             if t_dur > 0:
                                  bs_logger("ASTF in-process: waiting %ds for teardown before validation" % t_dur)
                                  time.sleep(t_dur)
                        except Exception as e:
                             bs_logger("WARNING: client.stop() failed before validation: %s" % str(e))
                             astf_client_state['traffic_running'] = False

              if len(trial_params['pre_trial_cmd']):
                   is_first_trial = (trial_params['trial'] == 1)
                   is_validation = (trial_params.get('trial_mode') == 'validation')
                   prev_failed = (trial_params.get('prev_trial_result') in ('fail', 'abort'))
                   flush_on_pass_stopped = (trial_params.get('astf_flush_on_pass', False) and
                                            astf_inprocess and astf_client_state and
                                            not astf_client_state.get('traffic_running', True))
                   should_flush = is_first_trial or is_validation or prev_failed or flush_on_pass_stopped or force_next_flush

                   if should_flush:
                        if force_next_flush:
                             reason = "false-positive recovery"
                             force_next_flush = False
                        elif flush_on_pass_stopped:
                             reason = "flush-on-pass (traffic stopped)"
                        else:
                             reason = "first trial" if is_first_trial else ("validation" if is_validation else "previous trial failed")
                        bs_logger("Running pre-trial-cmd (%s)" % reason)
                        if execute_pre_trial_cmd(trial_params):
                             bs_logger(error("pre trial command exited with a non-zero return value"))
                             bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
                             return(1)
                   else:
                        bs_logger("Skipping pre-trial-cmd (conntrack warm, previous trial passed)")

              if astf_inprocess and astf_client_state:
                   trial_stats = run_astf_trial_inprocess(trial_params, astf_client_state, detailed_stats)
              else:
                   trial_stats = run_trial(trial_params, port_info, stream_info, detailed_stats)
              if trial_stats['retval']:
                   bs_logger(error("run trial command exited with a non-zero return value"))
                   bs_logger_cleanup(bs_logger_exit, bs_logger_thread)
                   return(1)

              trial_result = evaluate_trial(trial_params, trial_stats)
              trial_params['prev_trial_result'] = trial_result
              if trial_result == 'quit':
                   return(1)

              if not in_repeat_validation:
                   trial_results['trials'].append({ 'trial': trial_params['trial'],
                                                    'rate': trial_params['rate'],
                                                    'rate_unit': trial_params['rate_unit'],
                                                    'result': trial_result,
                                                    'logfile': trial_params['trial_primary_output_file'],
                                                    'extra-logfile': trial_params['trial_secondary_output_file'],
                                                    'profiler-logfile': trial_params['trial_profiler_file'],
                                                    'pre-trial-cmd-logfile': trial_params['pre_trial_cmd_output_file'],
                                                    'profiler-data': None,
                                                    'stats': trial_stats,
                                                    'trial_params': copy.deepcopy(trial_params),
                                                    'stream_info': copy.deepcopy(stream_info['streams']),
                                                    'detailed_stats': copy.deepcopy(detailed_stats['stats']) })
              else:
                   bs_logger("Not appending stats because this is a repeat of the final validation")

              if trial_result == "pass":
                   if not do_warmup:
                        bs_logger('(trial passed all requirements)')
                   else:
                        bs_logger('(trial results are ignored since this is a warmup run)')
              elif trial_result == "retry-to-fail" or trial_result == "retry-to-quit":
                   if final_validation and in_repeat_validation:
                        bs_logger("Finished repeat final validation for debug collection") # this message triggers pbench to stop debug tools
                        break

                   bs_logger('(trial must be repeated because one or more requirements did not pass, but allow a retry)')

                   if retries >= trial_params['max_retries']:
                        if trial_result == "retry-to-quit":
                             bs_logger("\tEXCEPTION: The retry limit for a trial has been reached with quiting being the configured behavior.")
                             return(1)
                        elif trial_result == "retry-to-fail":
                             bs_logger("\tEXCEPTION: The retry limit for a trial has been reached with failing and continuing being the configured behavior.")
                             retries = 0
                             trial_result = "fail"
                   else:
                        # if trial_result is retry, then don't adjust anything and repeat
                        retries = retries + 1
              else:
                   bs_logger('(trial failed one or more requirements)')

              # TX ceiling detection: when the NIC cannot sustain the
              # requested rate (queue_full + timeout), record the observed
              # maximum TX rate as a cap. The cap is enforced below when the
              # search picks the next rate, so it stops probing unreachable
              # rates. Skip once a cap is already established.
              if (trial_params.get('tx_ceiling_detection', True) and
                  tx_ceiling_cap_rate is None and
                  not do_warmup and
                  trial_result in ('fail', 'retry-to-fail') and
                  'global' in trial_stats and
                  trial_stats['global'].get('tx_rate_tolerance_failed', False) and
                  trial_stats['global'].get('queue_full', 0) > 0 and
                  trial_stats['global'].get('timeout', False)):
                   # Find the max achieved TX rate across all active device pairs
                   observed_max_mpps = 0.0
                   for dev_pair in trial_params['test_dev_pairs']:
                        if trial_stats[dev_pair['tx']]['tx_active']:
                             achieved = trial_stats[dev_pair['tx']]['tx_pps'] / 1000000.0
                             if achieved > observed_max_mpps:
                                  observed_max_mpps = achieved
                   if observed_max_mpps > 0:
                        tx_ceiling_mpps, tx_ceiling_observations = detect_tx_ceiling(
                             observed_max_mpps, tx_ceiling_mpps, tx_ceiling_observations)

                        if tx_ceiling_observations >= TX_CEILING_MIN_OBSERVATIONS:
                             if trial_params.get('rate_unit') == '%':
                                  # Convert the Mpps ceiling to a percentage of
                                  # line rate using this trial's target as the
                                  # reference.
                                  target_mpps = 0.0
                                  for dev_pair in trial_params['test_dev_pairs']:
                                       if trial_stats[dev_pair['tx']]['tx_active']:
                                            target_mpps = trial_stats[dev_pair['tx']]['tx_pps_target'] / 1000000.0
                                            break
                                  cap_rate = ceiling_to_rate_pct(tx_ceiling_mpps, target_mpps, rate)
                                  cap_unit = '%'
                             else:
                                  cap_rate = tx_ceiling_mpps
                                  cap_unit = ' Mpps'

                             if cap_rate is not None and cap_rate < prev_fail_rate:
                                  tx_ceiling_cap_rate = cap_rate
                                  bs_logger("TX ceiling detected: NIC saturates at %s Mpps. Capping search upper bound at %s%s." %
                                            (commify(tx_ceiling_mpps), commify(cap_rate), cap_unit))
                                  # A saturated trial can never satisfy its
                                  # requirements, so stop burning retries on it.
                                  if trial_result == 'retry-to-fail':
                                       retries = 0
                                       trial_result = 'fail'
                             else:
                                  if cap_rate is not None:
                                       bs_logger("TX ceiling observed at %s Mpps but not applied as a cap (cap candidate: %s%s, previous fail rate: %s%s)" %
                                                 (commify(tx_ceiling_mpps),
                                                  commify(cap_rate),
                                                  cap_unit,
                                                  commify(prev_fail_rate),
                                                  cap_unit))
                                  else:
                                       bs_logger("TX ceiling observed at %s Mpps but not applied as a cap (no active TX target to convert the ceiling to the current rate unit)" %
                                                 (commify(tx_ceiling_mpps),))

              if t_global.args.one_shot == 1 and not do_warmup:
                   bs_logger("Finished binary-search") # this message triggers pbench to stop default tools
                   break

              if trial_result == "fail":
                   if final_validation:
                        if in_repeat_validation:
                             bs_logger("Finished repeat final validation for debug collection") # this message triggers pbench to stop debug tools
                             break
                        else:
                             final_validation = False
                             next_rate = rate - (trial_params['search_granularity'] * rate / 100) # subtracting by at least search_granularity percent avoids very small reductions in rate
                   else:
                        if len(prev_pass_rate) > 1 and rate < prev_pass_rate[len(prev_pass_rate)-1]:
                             # if the attempted rate drops below the most recent passing rate then that
                             # passing rate is considered a false positive and should be removed; ensure
                             # that at least the original passing rate (which is a special rate of 0) is never
                             # removed from the stack
                             bs_logger("Removing false positive passing result: %s" % (commify(prev_pass_rate.pop())))
                             consecutive_false_positives += 1

                             if (consecutive_false_positives >= 2 and
                                 astf_inprocess and astf_client_state and
                                 astf_client_state.get('traffic_running')):
                                  bs_logger("ASTF in-process: false-positive collapse detected (%d consecutive), forcing full reset" %
                                            consecutive_false_positives)
                                  try:
                                       astf_client_state['client'].stop()
                                       astf_client_state['traffic_running'] = False
                                       t_dur = trial_params.get('astf_t_duration', 0)
                                       if t_dur > 0:
                                            bs_logger("ASTF in-process: waiting %ds for teardown" % t_dur)
                                            time.sleep(t_dur)
                                  except Exception as e:
                                       bs_logger("WARNING: client.stop() failed during collapse recovery: %s" % str(e))
                                       astf_client_state['traffic_running'] = False
                                  force_next_flush = True
                                  consecutive_false_positives = 0
                        else:
                             consecutive_false_positives = 0
                        next_rate = (prev_pass_rate[len(prev_pass_rate)-1] + rate) / 2 # use the most recently added passing rate present in stack to calculate the next rate
                        if abs(rate - next_rate) < (trial_params['search_granularity'] * rate / 100):
                             next_rate = rate - (trial_params['search_granularity'] * rate / 100) # subtracting by at least search_granularity percent avoids very small reductions in rate
                   if perform_sniffs:
                        do_sniff = True
                        do_search = False
                   else:
                        do_search = True
                        do_sniff = False
                   # Never probe above a confirmed NIC TX ceiling: cap both
                   # the next rate and the upper bound used for pass jumps.
                   if tx_ceiling_cap_rate is not None:
                        if next_rate > tx_ceiling_cap_rate:
                             next_rate = tx_ceiling_cap_rate
                        if rate > tx_ceiling_cap_rate:
                             prev_fail_rate = tx_ceiling_cap_rate
                        else:
                             prev_fail_rate = rate
                   else:
                        prev_fail_rate = rate
                   prev_rate = rate
                   rate = next_rate
                   retries = 0
              elif trial_result == "pass":
                   if in_repeat_validation or do_warmup:
                        debug_stats = trial_stats
                   else:
                        passed_stats = trial_stats

                   if final_validation: # no longer necessary to continue searching
                        if initial_rate == rate and not trial_params['disable_upward_search']:
                             bs_logger("Detected requested rate is too low, doubling rate and restarting search")

                             final_validation = False

                             if perform_sniffs:
                                  do_sniff = True
                                  do_search = False
                             else:
                                  do_sniff = False
                                  do_search = True

                             rate = 2 * initial_rate
                             if t_global.args.traffic_generator == "trex-txrx" and t_global.args.rate_unit == "%" and rate >= 100.0:
                                  bs_logger("Limiting upward search to maximum of 100% when traffic generator is trex-txrx (line rate)")
                                  rate = 100.0
                                  bs_logger("Disabling upward binary searching since the traffic generator is trex-txrx and the rate is 100% which is line rate")
                                  trial_params['disable_upward_search'] = True
                             if tx_ceiling_cap_rate is not None and rate > tx_ceiling_cap_rate:
                                  if t_global.args.rate_unit == '%':
                                       cap_unit = '%'
                                  else:
                                       cap_unit = ' Mpps'
                                  bs_logger("Limiting upward search restart to the detected TX ceiling of %s%s" %
                                            (commify(tx_ceiling_cap_rate), cap_unit))
                                  rate = tx_ceiling_cap_rate
                                  if rate <= initial_rate:
                                       bs_logger("Disabling upward search since the detected TX ceiling is not above the current rate")
                                       trial_params['disable_upward_search'] = True
                             initial_rate = rate
                             prev_rate = 0
                             prev_pass_rate = [0]
                             prev_fail_rate = rate
                             retries = 0
                        else:
                             if trial_params['repeat_final_validation']:
                                  if in_repeat_validation:     
                                       # the repeat of the final validation is done, so stop running trials
                                       bs_logger("Finished repeat final validation for debug collection") # this message triggers pbench to stop debug tools
                                       break
                                  else:    
                                       # normally we would be done, but user wants to rerun final validation trial to collect invasive tool or debug information
                                       # when running in this mode, ignore pass/fail logic after the trial by setting in_repeat_validation = True
                                       in_repeat_validation = True      
                                       bs_logger("Finished binary-search") # this message triggers pbench to stop default tools
                                       bs_logger("Starting repeat final validation for debug collection") # this message triggers pbench to stop debug tools
                             else:
                                  bs_logger("Finished binary-search") # this message triggers pbench to stop default tools
                                  break
                   else:
                        if do_warmup:
                             do_warmup = False
                             if t_global.args.one_shot == 1:
                                  final_validation = True
                             else:
                                  if perform_sniffs:
                                       do_sniff = True
                                  else:
                                       do_search = True
                             next_rate = rate # since this was only the warmup, keep the current rate
                        elif do_sniff:
                             do_sniff = False
                             do_search = True
                             next_rate = rate # since this was only the sniff test, keep the current rate
                        else:
                             prev_pass_rate.append(rate) # add the newly passed rate to the stack of passed rates; this will become the new reference for passed rates
                             consecutive_false_positives = 0
                             next_rate = (prev_fail_rate + rate) / 2
                             if abs(rate - next_rate)/rate * 100 < trial_params['search_granularity']: # trigger final validation
                                  final_validation = True
                                  do_search = False
                             else:
                                  if perform_sniffs:
                                       do_sniff = True
                                       do_search = False
                        prev_rate = rate
                        rate = next_rate
                        retries = 0

              if rate < minimum_rate and prev_rate > minimum_rate:
                   bs_logger("Setting the rate to the minimum allowed by the search granularity as a last attempt at passing.")
                   prev_rate = rate
                   rate = minimum_rate
              elif (rate == minimum_rate or prev_rate <= minimum_rate) and trial_result == 'fail':
                   bs_logger(error("Binary search ended at a rate which is below the minimum allowed"))
                   bs_logger(error("There is no trial which passed"))
                   failed_stats = []

                   if t_global.args.traffic_generator == 'null-txrx':
                        failed_stats.append(copy.deepcopy(trial_params['null_stats']))
                        failed_stats.append(copy.deepcopy(trial_params['null_stats']))
                   elif t_global.args.traffic_generator == 'trex-txrx' or t_global.args.traffic_generator == 'trex-txrx-profile':
                        port = 0
                        while port <= trial_params['max_port']:
                             failed_stats.append(copy.deepcopy(trial_params['null_stats']))
                             port += 1

                   if t_global.args.result_output == 'device':
                        bs_logger("RESULT:")
                        print_stats(trial_params, failed_stats)

                   return(1)

              if t_global.args.trial_gap:
                   bs_logger("Sleeping for %s seconds between trial attempts" % (commify(t_global.args.trial_gap)))
                   time.sleep(t_global.args.trial_gap)

              # ASTF in-process: update rate for next trial
              if astf_inprocess and astf_client_state and astf_client_state.get('traffic_running'):
                   from trex_astf_lib import ASTF_MULTIPLIER as _MULT, wait_for_cps_stable
                   new_mult = rate
                   if trial_params.get('rate_unit') == 'cps':
                        new_mult = rate / _MULT

                   if trial_result == 'pass' and not final_validation:
                        if trial_params.get('astf_flush_on_pass', False):
                             bs_logger("ASTF in-process: stopping traffic after pass (flush-on-pass enabled)")
                             try:
                                  astf_client_state['client'].stop()
                                  astf_client_state['traffic_running'] = False
                                  if trial_params.get('astf_protocol', 'tcp') in ('udp', 'mixed'):
                                       astf_client_state['client'].reset()
                                       astf_client_state['client'].load_profile(astf_client_state.get('profile'))
                                  t_dur = trial_params.get('astf_t_duration', 0)
                                  if t_dur > 0:
                                       time.sleep(t_dur)
                             except Exception as e:
                                  bs_logger("WARNING: client.stop() failed: %s" % str(e))
                                  astf_client_state['traffic_running'] = False
                        else:
                             try:
                                  bs_logger("ASTF in-process: hot-update rate to mult=%.4f (CPS=%.0f)" % (new_mult, new_mult * _MULT))
                                  astf_client_state['client'].update(new_mult)
                                  astf_client_state['current_mult'] = new_mult
                             except Exception as e:
                                  bs_logger("WARNING: client.update() failed (%s), falling back to stop/start" % str(e))
                                  try:
                                       astf_client_state['client'].stop()
                                       astf_client_state['traffic_running'] = False
                                  except Exception:
                                       pass
                   elif trial_result in ('fail', 'abort'):
                        bs_logger("ASTF in-process: stopping traffic for rate change (trial %s)" % trial_result)
                        try:
                             astf_client_state['client'].stop()
                             astf_client_state['traffic_running'] = False
                             if trial_params.get('astf_protocol', 'tcp') in ('udp', 'mixed'):
                                  astf_client_state['client'].reset()
                                  astf_client_state['client'].load_profile(astf_client_state.get('profile'))
                             t_dur = trial_params.get('astf_t_duration', 0)
                             if t_dur > 0:
                                  bs_logger("ASTF in-process: waiting %ds for teardown" % t_dur)
                                  time.sleep(t_dur)
                        except Exception as e:
                             bs_logger("WARNING: client.stop() failed: %s" % str(e))
                             astf_client_state['traffic_running'] = False

         if t_global.args.result_output == 'device':
              bs_logger("RESULT:")
              if prev_pass_rate[len(prev_pass_rate)-1] != 0: # show the stats for the most recent passing trial
                   print_stats(trial_params, passed_stats)
              else:
                   if t_global.args.one_shot == 1:
                        print_stats(trial_params, trial_stats)
                   else:
                        bs_logger("There is no trial which passed")

    finally:
         if astf_client_state:
              cleanup_astf_client(astf_client_state, log_fn=bs_logger)

         if trial_params['traffic_generator'] == 'trex-txrx-profile' and trial_params['enable_trex_profiler'] and len(trial_results['trials']):
              bs_logger("Processing profiler data")
              for trial_result_idx in range(0, len(trial_results['trials'])):
                   # unless told otherwise, only the last trial's profiler data will be processed
                   # this serves to conserve processing time and storage space in frameworks where the data will not be used
                   if (not trial_params['process_all_profiler_data']) and (trial_result_idx != (len(trial_results['trials']) - 1)):
                        bs_logger("\tSkipping processing of profiler data for trial %d" % (trial_results['trials'][trial_result_idx]['trial']))
                        continue

                   profile_file = "%s/%s" % (trial_params['output_dir'], trial_results['trials'][trial_result_idx]['profiler-logfile'])
                   if os.path.isfile(profile_file):
                        bs_logger("\tProcessing profiler data for trial %d from %s" % (trial_results['trials'][trial_result_idx]['trial'], profile_file))

                        trial_results['trials'][trial_result_idx]['profiler-data'] = trex_profiler_postprocess_file(profile_file)

                        bs_logger("\t\tProfiler data processing complete")
                   else:
                        bs_logger("\t%s" % (error("Could not open trial %d's profiler data file (%s) for processing because it does not exist" % (trial_results['trials'][trial_result_idx]['trial'], profiler_file))))

         try:
              # drain the log prior to writing out the file
              bs_logger_cleanup(bs_logger_exit, bs_logger_thread)

              (fn, fp) = file_open("binary-search.json", "w")
              fp.write(dump_json_readable(trial_results))
              fp.close()
         except IOError:
              bs_logger(error("Could not open %s for writing" % (trial_json_filename)))
              bs_logger("TRIALS:")
              bs_logger(dump_json_readable(trial_results))

              bs_logger_cleanup(bs_logger_exit, bs_logger_thread)

if __name__ == "__main__":
    process_options()
    bs_logger(str(t_global.args))

    # only import the posix_ipc library if traffic generator
    # synchronization needs to be managed.
    # imports must be done at the module level which is why this is
    # done here instead of in main()
    if t_global.args.latency_device_pair != '--':
         bs_logger("Enabling traffic generator synchronization")
         import posix_ipc

    exit(main())

