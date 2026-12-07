from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from service.application import Application
from service.domain import strategy, workflow
from service.scenario import load_steps, play
from tests import FIXTURE_DIRECTORY


class OperatorSetup:
    def start(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / 'online.db'
        self.app = Application(self.database, workflow.configure, workflow.ACTIONS, workflow.REPLAY_ACTIONS)
        fixtures = json.loads((FIXTURE_DIRECTORY / 'operator-inputs.json').read_text())
        self.stage, self.request, self.frames = fixtures['edition'], fixtures['request'], fixtures['observations']
        self.base, self.alternate = (item['key'] for item in self.stage['entries'] if item.get('label'))

    def invoke(self, action, data):
        return self.app.dispatch(strategy.ACTIONS.get(action, action), data)[0]

    def prepare(self):
        self.invoke('stage', self.stage)
        self.invoke('publish', {'edition': 1, 'epoch': 0, 'at': 80})

    def feed(self, scope=None):
        for frame in self.frames:
            current = {**frame, 'scope': frame['scope'] if scope is None else scope}
            self.invoke('bind', {'scope': current['scope'], 'key': frame['key'], 'expected_generation': 0, 'at': 90})
            self.invoke('observe', current)

    def preview_data(self):
        chosen = deepcopy(self.stage['entries'][:2])
        for item, frame in zip(chosen, self.frames, strict=True):
            item['frame'] = {key: frame[key] for key in ('schema', 'payload')}
        return {'entries': chosen, 'baseline': self.base, 'context': self.request, 'budget': 200,
                'holdout_bp': self.stage['holdout_bp']}


class OperatorTests(OperatorSetup, unittest.TestCase):
    def setUp(self):
        self.start()

    def test_complete_fixture_retains_audit_and_expected_results(self):
        steps = load_steps(FIXTURE_DIRECTORY / 'demo.json')
        self.assertEqual(play(self.app, steps)['passed'], len(steps))
        self.assertEqual(len(self.app.recent_actions(100)), sum(step.error is None for step in steps))

    def test_cross_module_versions_persist_after_restart(self):
        self.prepare()
        self.feed()
        issued = self.invoke('decide', self.request)
        self.app = Application(self.database, workflow.configure, workflow.ACTIONS, workflow.REPLAY_ACTIONS)
        review = self.invoke('read-decision-receipt', {'receipt': self.request['receipt']})
        actual = review['receipt']
        self.assertTrue(review['is_active_epoch'])
        self.assertEqual((actual['edition'], actual['epoch']), (1, 1))
        self.assertEqual(actual['sources'][self.alternate]['generation'], 1)
        self.assertEqual(actual['selected'], issued['selected'])

    def test_preview_cannot_allocate_exposures(self):
        self.prepare()
        selected = self.invoke('decision-preview', self.preview_data())
        self.assertEqual(selected['results'][0]['key'], self.alternate)
        rows = self.invoke('sample-outcomes', {'scope': self.request['scope'], 'epoch': 1, 'at': 140})
        self.assertEqual(rows['items'], [])

    def test_source_changes_invalidate_comparison_before_promotion(self):
        from service.errors import ServiceError

        self.prepare()
        self.feed()
        self.invoke('stage', {**self.stage, 'name': 'new-index'})
        self.invoke('mirror-search-query', {**self.request, 'edition': 2, 'receipt': 'mirror-1'})
        self.invoke('observe', {**self.frames[1], 'sequence': 2, 'at': 111})
        with self.assertRaises(ServiceError) as rejected:
            self.invoke('publish', {'edition': 2, 'epoch': 1, 'at': 120})
        self.assertEqual(rejected.exception.code, 'insufficient_shadow_evidence')
        self.invoke('mirror-search-query', {**self.request, 'at': 115, 'edition': 2, 'receipt': 'mirror-2'})
        final = self.invoke('publish', {'edition': 2, 'epoch': 1, 'at': 120})
        self.assertEqual(final['epoch'], 2)
