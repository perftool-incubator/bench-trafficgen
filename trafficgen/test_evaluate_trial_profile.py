#!/usr/bin/python3
# Runnable without pytest: python3 trafficgen/test_evaluate_trial_profile.py
#
# Regression test: evaluate_trial() must work for trex-txrx-profile runs.
# binary-search.py used to set unwrap_device_stats, tx_ceiling_detection and
# negative_packet_loss_tolerance only in the trex-txrx setup block, but
# evaluate_trial() reads them with direct subscripts for every STL traffic
# generator, so trex-txrx-profile runs crashed with a KeyError on the first
# trial.  The keys now live in the generator-independent setup section.
#
# This test imports the real binary-search.py (TRex modules stubbed, so no
# TRex install is needed), builds a trex-txrx-profile trial_params the same
# way main() does, and calls the real evaluate_trial().

from __future__ import print_function

import importlib.util
import os
import sys
import types


def _load_binary_search():
     """Import trafficgen/binary-search.py without TRex installed.

     binary-search.py does "from trex_tg_lib import *" at module level;
     trex_tg_lib does "from trex.stl.api import *" and
     "from jsonschema import validate" at module level.  Stub both so the
     import works on any host.  evaluate_trial() itself only needs helpers
     from tg_lib, which trex_tg_lib still defines itself.
     """
     for name in ('trex', 'trex.stl', 'trex.stl.api'):
          if name not in sys.modules:
               sys.modules[name] = types.ModuleType(name)
     sys.modules['trex'].stl = sys.modules['trex.stl']
     sys.modules['trex.stl'].api = sys.modules['trex.stl.api']
     try:
          import jsonschema  # noqa: F401
     except ImportError:
          sys.modules['jsonschema'] = types.ModuleType('jsonschema')
          sys.modules['jsonschema'].validate = lambda *args, **kwargs: None

     trafficgen_dir = os.path.dirname(os.path.abspath(__file__))
     sys.path.insert(0, trafficgen_dir)
     spec = importlib.util.spec_from_file_location(
          'binary_search', os.path.join(trafficgen_dir, 'binary-search.py'))
     module = importlib.util.module_from_spec(spec)
     spec.loader.exec_module(module)
     return module


bs = _load_binary_search()

# evaluate_trial() reads these from t_global.args; main() fills them in via
# process_options(), and the module-level __main__ guard keeps them unset on
# import.
bs.t_global.args = types.SimpleNamespace(
     traffic_generator='trex-txrx-profile',
     max_loss_pct=0.0,
     measure_latency=False,
)


def _check(name, cond, detail=""):
     if cond:
          print("PASS: %s" % (name))
          return 0
     print("FAIL: %s %s" % (name, detail))
     return 1


def _trial_params(loss_granularity, negative_packet_loss_mode,
                  negative_packet_loss_tolerance):
     """trial_params as main() builds it for trex-txrx-profile.

     Before the fix this exact dict raised KeyError in evaluate_trial()
     because negative_packet_loss_tolerance was only set for trex-txrx.
     """
     return {
          'traffic_generator': 'trex-txrx-profile',
          'loss_granularity': loss_granularity,
          'negative_packet_loss_mode': negative_packet_loss_mode,
          'negative_packet_loss_tolerance': negative_packet_loss_tolerance,
          'duplicate_packet_failure_mode': 'quit',
          'max_loss_pct': 0.0,
          'latency_device_pair': '--',
          'rate_tolerance': 5.0,
          'rate_tolerance_failure': 'fail',
          'runtime': 30,
          'runtime_tolerance': 10,
          'trial_mode': 'measurement',
          'test_dev_pairs': [{'tx': 0, 'rx': 1}],
     }


def _trial_stats(rx_lost_packets):
     """trial_stats shaped like a trex-txrx-profile stats result."""
     tx_packets = 1000000
     rx_packets = tx_packets - rx_lost_packets
     rx_lost_packets_pct = rx_lost_packets * 100.0 / tx_packets
     return {
          0: {'tx_active': True,
              'tx_packets': tx_packets,
              'tx_pps': 1000000,
              'tx_pps_target': 1000000},
          1: {'rx_active': True,
              'rx_packets': rx_packets,
              'rx_lost_packets': rx_lost_packets,
              'rx_lost_packets_pct': rx_lost_packets_pct},
          'directional': {'->': {'active': True,
                                 'tx_packets': tx_packets,
                                 'rx_packets': rx_packets,
                                 'rx_lost_packets': rx_lost_packets,
                                 'rx_lost_packets_pct': rx_lost_packets_pct}},
          'global': {'runtime': 30,
                     'timeout': False,
                     'early_exit': False,
                     'force_quit': False},
     }


def test_direction_clean_pass():
     """Direction granularity, no loss: evaluate_trial() returns pass.

     Pre-fix this raised KeyError('negative_packet_loss_tolerance') at the
     direction negative-loss check, before any evaluation happened.
     """
     result = bs.evaluate_trial(_trial_params('direction', 'quit', 2),
                                _trial_stats(0))
     return _check("direction clean pass", result == 'pass',
                   "got %s" % (result,))


def test_direction_negative_over_tolerance_quits():
     """Direction negative loss beyond tolerance with mode=quit aborts."""
     result = bs.evaluate_trial(_trial_params('direction', 'quit', 2),
                                _trial_stats(-3))
     return _check("direction negative over tolerance quits",
                   result == 'quit', "got %s" % (result,))


def test_direction_negative_within_tolerance_passes():
     """Direction negative loss within tolerance is not a failure."""
     result = bs.evaluate_trial(_trial_params('direction', 'quit', 2),
                                _trial_stats(-2))
     return _check("direction negative within tolerance passes",
                   result == 'pass', "got %s" % (result,))


def test_device_negative_over_tolerance_fails():
     """Device granularity negative loss beyond tolerance sets the mode result."""
     result = bs.evaluate_trial(_trial_params('device', 'fail', 2),
                                _trial_stats(-3))
     return _check("device negative over tolerance fails",
                   result == 'fail', "got %s" % (result,))


def test_device_negative_within_tolerance_passes():
     """Device granularity negative loss within tolerance is not a failure.

     Pre-fix the device fail path fired on any negative percentage, so this
     returned 'fail' even when the loss was within tolerance.
     """
     result = bs.evaluate_trial(_trial_params('device', 'fail', 2),
                                _trial_stats(-2))
     return _check("device negative within tolerance passes",
                   result == 'pass', "got %s" % (result,))


if __name__ == "__main__":
     total_failures = 0
     total_failures += test_direction_clean_pass()
     total_failures += test_direction_negative_over_tolerance_quits()
     total_failures += test_direction_negative_within_tolerance_passes()
     total_failures += test_device_negative_over_tolerance_fails()
     total_failures += test_device_negative_within_tolerance_passes()
     print("\n%d total failures" % total_failures)
     sys.exit(0 if total_failures == 0 else 1)
