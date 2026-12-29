#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Exercise device_status, descriptor handling and pedalboard mappings without hardware."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

try:
    from tornado import gen
    from tornado.ioloop import IOLoop
except ImportError:
    raise unittest.SkipTest("requires Tornado 4.3")

# These cases use bypass controls. No LV2 scanner or native library is needed.
with mock.patch.dict(sys.modules, {'modtools.utils': mock.Mock()}):
    from mod.addressings import Addressings
    from mod.control_chain import ControlChainDeviceListener

URI = 'https://example.org/switch'
PREFIX = URI + '#1:1:'


class TestControlChain(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(ControlChainDeviceListener, 'socket_path', ''):
            self.a = a = Addressings()
        self.cc = a.cchain
        self.cc.process_read_queue = mock.Mock()
        self.descriptor = dict(uri=URI, label='Switch', version='1.0', protocol='0.7', chain_id=1,
                               actuators=[dict(id=i, name=str(i), supported_modes=1, max_assignments=1)
                                          for i in range(4)], actuatorgroups=[])
        self.cc.send_request = lambda name, data, cb: cb(self.descriptor)
        self.sent = []
        self.values = [0.0] * 4

        def send(atype, hw_id, data, callback):
            self.sent.append((hw_id, data['value']))
            callback(True)

        a._task_addressing = send
        a._task_get_port_value = lambda inst, port: self.values[inst]
        for task in ('hw_added', 'hw_removed', 'hw_connected', 'hw_disconnected',
                     'act_added', 'act_removed', 'unaddressing', 'store_address_data'):
            setattr(a, '_task_' + task, mock.Mock())

    def status(self, device_id, online):
        packet = dict(event='device_status', data=dict(device_id=device_id, status=int(online)))
        data = json.dumps(packet).encode('utf-8') + b'\0'
        IOLoop.instance().run_sync(lambda: self.cc.check_read_response(data), timeout=2)

    def bind(self, i, prefix=PREFIX):
        return self.a.add(i, 'urn:test', ':bypass', prefix + str(i), 'FX', 0, 1, 1, self.values[i], momentary=0)

    def test_four_switches_new_ids_and_live_values(self):
        self.status(0, True)
        for i in range(4):
            self.assertIsNotNone(self.bind(i))
        for old_id, new_id in ((0, 2), (2, 0)):
            self.status(old_id, False)
            self.values = [1.0 - v for v in self.values]
            self.status(new_id, True)
            self.assertEqual(self.sent, [((new_id, i), self.values[i]) for i in range(4)])
            self.sent.clear()
            self.status(new_id, True)
            self.assertEqual(self.sent, [])
            self.assertEqual(len(self.a.cc_metadata), 4)

    def test_unassign_and_clear_while_disconnected(self):
        self.status(0, True)
        first = self.bind(0)
        self.bind(1)
        self.status(0, False)
        self.a.remove(first.copy())
        self.status(1, True)
        self.assertEqual(self.sent, [((1, 1), 0.0)])
        self.status(1, False)
        self.sent.clear()
        self.a.clear()
        self.status(1, True)
        self.assertEqual(self.sent, [])

    def test_late_descriptor_after_board_load(self):
        self.a.first_load = False
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'addressings.json'), 'w') as f:
                json.dump({PREFIX + '0': [dict(instance='/graph/fx', port=':bypass', label='FX',
                                               minimum=0, maximum=1, steps=1, momentary=1)]}, f)
            instances = {'fx': (0, 'urn:test')}
            IOLoop.instance().run_sync(lambda: self.a.load(folder, instances, [], {}), timeout=2)
        self.assertFalse(self.sent)
        self.values[0] = 1.0
        self.status(1, True)
        self.assertEqual(self.sent, [((1, 0), 1.0)])
        self.assertEqual(self.a.cc_addressings[PREFIX + '0'][0]['momentary'], 1)

    def test_offline_save_keeps_only_live_mappings(self):
        self.status(0, True)
        self.bind(0)
        second = self.bind(1)
        self.status(0, False)
        self.a.remove(second.copy())
        with tempfile.TemporaryDirectory() as folder:
            self.a.save(folder, {0: '/graph/first', 1: '/graph/second'})
            with open(os.path.join(folder, 'addressings.json')) as f:
                saved = json.load(f)
        self.assertEqual(saved[PREFIX + '0'][0]['instance'], '/graph/first')
        self.assertFalse(saved.get(PREFIX + '1'))
        self.assertEqual(self.a._task_unaddressing.call_count, 2)
        for args, kwargs in self.a._task_unaddressing.call_args_list:
            self.assertFalse(kwargs['modified'])

    def test_socket_loss(self):
        self.status(0, True)
        self.bind(2)
        with mock.patch.object(IOLoop.instance(), 'call_later'):
            self.cc.connection_closed()
        self.status(1, True)
        self.assertEqual(self.sent, [((1, 2), 0.0)])

    def test_other_chain_id_keeps_its_own_slot(self):
        self.status(0, True)
        self.bind(0)
        self.descriptor['chain_id'] = 2
        self.status(1, True)
        self.bind(1, URI + '#2:2:')
        self.status(0, False)
        self.descriptor['chain_id'] = 1
        self.status(2, True)
        self.assertEqual(self.sent, [((2, 0), 0.0)])
        self.assertEqual(len(self.a.cc_metadata), 8)
        self.status(1, False)
        self.descriptor['chain_id'] = 2
        self.status(0, True)
        self.assertEqual(self.sent[-1], ((0, 1), 0.0))

    def test_pre_feedback_removal_still_forgets_mappings(self):
        self.descriptor['protocol'] = '0.5'
        self.status(0, True)
        self.bind(1, URI + ':0:')
        self.status(0, False)
        self.status(0, True)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.a._task_act_removed.call_count, 4)

    def test_feedback_without_chain_id_reuses_hole(self):
        self.descriptor['protocol'] = '0.6'
        del self.descriptor['chain_id']
        for device_id in range(3):
            self.status(device_id, True)
        self.assertEqual(len(self.a.cc_metadata), 12)
        self.bind(0, URI + '#2:2:')
        self.status(1, False)
        self.status(4, True)
        self.assertEqual(self.sent, [((4, 0), 0.0)])
        self.assertEqual(len(self.a.cc_metadata), 12)

    def test_interrupt_pending_replay(self):
        self.descriptor['actuators'][0]['max_assignments'] = 2
        self.status(1, True)
        self.bind(0)
        self.a.add(1, 'urn:test', ':bypass', PREFIX + '0', 'FX2', 0, 1, 1, 0.0)
        self.status(1, False)
        pending = []
        self.a._task_addressing = lambda kind, hw, data, callback: pending.append(callback)
        self.status(1, True)
        self.assertEqual(len(pending), 1)
        self.status(1, False)
        self.status(1, True)
        self.assertEqual(len(pending), 2)
        pending[0](True)
        IOLoop.instance().run_sync(lambda: gen.sleep(0))
        self.assertEqual(len(pending), 2)
        self.a.clear()
        pending[1](True)
        IOLoop.instance().run_sync(lambda: gen.sleep(0))
        self.assertEqual(len(pending), 2)
